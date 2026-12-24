import fractions
import unittest

import numpy as np

from dragoman import rtc


def tone(rate, ticks, hz=330.0):
    t = np.arange(rate // 50 * ticks) / rate
    return (0.3 * np.sin(2 * np.pi * hz * t)).astype(np.float32)


class EncoderTest(unittest.TestCase):
    def test_one_packet_a_tick_stamped_by_the_tick_not_by_the_encoder(self):
        for rate in (24000, 16000):
            enc, wave, n = rtc.Encoder(rate), tone(rate, 50), rate // 50
            packets = [enc.encode(wave[i * n:(i + 1) * n], tick=100 + i) for i in range(50)]
            got = [p for p in packets if p is not None]
            self.assertGreaterEqual(len(got), 49)   # the codec may hold the first one back
            self.assertEqual({p.time_base for p in got}, {fractions.Fraction(1, 48000)})
            stamps = [p.pts for p in got]
            self.assertEqual(stamps, sorted(stamps))
            self.assertEqual({b - a for a, b in zip(stamps, stamps[1:])}, {960})
            self.assertEqual(stamps[-1], 149 * 960)   # two channels pumped by one clock share their timestamps

    def test_sound_survives_and_silence_is_small(self):
        import av
        enc, dec = rtc.Encoder(24000), av.CodecContext.create("libopus", "r")
        loud = [enc.encode(tone(24000, 1), tick=i) for i in range(40)]
        heard = np.concatenate([f.to_ndarray().ravel() for p in loud if p for f in dec.decode(av.Packet(bytes(p)))])
        self.assertGreater(float(np.abs(heard).max()), 0.1)
        quiet = [enc.encode(np.zeros(480, np.float32), tick=40 + i) for i in range(50)]
        self.assertLess(sum(p.size for p in quiet[10:]) / 40, 20)   # bytes a packet: nothing like the 60 of speech
        self.assertGreater(sum(p.size for p in loud if p) / 40, 30)

    def test_a_short_or_long_piece_is_made_one_tick_long(self):
        enc = rtc.Encoder(16000)
        for i, n in enumerate((100, 320, 700)):
            enc.encode(np.ones(n, np.float32) * 0.1, tick=i)   # does not raise: libopus takes whole frames only


class SdpTest(unittest.TestCase):
    SDP = "\r\n".join(["v=0", "m=audio 5000 UDP/TLS/RTP/SAVPF 96", "c=IN IP4 192.168.1.5",
                       "a=candidate:1 1 udp 2130706431 192.168.1.5 5000 typ host",
                       "a=candidate:2 1 udp 2130706431 10.8.0.2 5001 typ host",
                       "a=candidate:3 1 udp 2130706431 fd00::1 5002 typ host", "a=end-of-candidates", ""])

    def test_only_the_address_the_door_is_on_is_told(self):
        out = rtc.local_only(self.SDP, "192.168.1.5")
        self.assertIn("192.168.1.5 5000", out)
        self.assertNotIn("10.8.0.2", out)
        self.assertNotIn("fd00::1", out)
        self.assertIn("a=end-of-candidates", out)

    def test_an_address_nothing_matches_leaves_it_alone(self):
        self.assertEqual(rtc.local_only(self.SDP, "172.16.0.1"), self.SDP)


class FifoTest(unittest.TestCase):
    def test_silence_until_primed_then_in_order_then_silence_again(self):
        f = rtc.Fifo(16000, prime=0.2, cap=1.0)
        f.put(np.arange(1600, dtype=np.float32))
        self.assertFalse(f.take(320).any())            # 100 ms is not enough to start on
        f.put(np.arange(1600, 3200, dtype=np.float32))
        self.assertEqual(list(f.take(320)[:3]), [0.0, 1.0, 2.0])
        for _ in range(9):
            last = f.take(320)
        self.assertEqual(last[-1], 3199.0)
        self.assertFalse(f.take(320).any())            # ran dry
        f.put(np.ones(320, np.float32))
        self.assertFalse(f.take(320).any())            # and waits to be primed again

    def test_what_nobody_took_for_a_second_is_dropped_oldest_first(self):
        f = rtc.Fifo(16000)
        f.put(np.arange(48000, dtype=np.float32))
        self.assertEqual(f.take(1)[0], 32000.0)


class OfferTest(unittest.TestCase):
    AUDIO = "v=0\r\no=- 1 2 IN IP4 127.0.0.1\r\nm=audio 9 UDP/TLS/RTP/SAVPF 111\r\na=rtpmap:111 opus/48000/2\r\na=candidate:1 1 udp 1 10.0.0.9 5000 typ host\r\na=candidate:2 1 udp 1 abc.local 5000 typ host\r\na=end-of-candidates\r\na=recvonly\r\n"

    def test_the_listeners_candidates_are_not_taken(self):
        out = rtc.screen_offer(self.AUDIO)
        self.assertNotIn("candidate", out)
        self.assertIn("m=audio 9", out)
        self.assertIn("a=recvonly", out)

    def test_anything_but_one_audio_stream_is_refused(self):
        for bad in (self.AUDIO + "m=application 9 UDP/DTLS/SCTP webrtc-datachannel\r\n", self.AUDIO.replace("m=audio", "m=video"),
                    self.AUDIO + "m=audio 9 UDP/TLS/RTP/SAVPF 111\r\n", "v=0\r\n", self.AUDIO + "a=x:" + "y" * 8000, None, 5):
            with self.assertRaises(ValueError):
                rtc.screen_offer(bad)


class ConfigTest(unittest.TestCase):
    def test_this_machine_opens_a_port_on_the_doors_address_only(self):
        import aioice.ice
        was = aioice.ice.get_host_addresses
        try:
            rtc.bind_only("192.168.1.5")
            self.assertEqual(aioice.ice.get_host_addresses(True, True), ["192.168.1.5"])
            self.assertEqual(aioice.ice.get_host_addresses(False, True), [])
        finally:
            aioice.ice.get_host_addresses = was

    def test_a_feed_keeps_the_newest(self):
        import asyncio

        async def go():
            f = rtc.feed()
            for i in range(25):
                f.put(i)
            return [await f.recv() for _ in range(10)]
        self.assertEqual(asyncio.run(go()), list(range(15, 25)))

    def test_no_server_outside_is_asked_anything(self):
        self.assertEqual(rtc.configuration().iceServers, [])   # aiortc's default is stun.l.google.com


if __name__ == "__main__":
    unittest.main()
