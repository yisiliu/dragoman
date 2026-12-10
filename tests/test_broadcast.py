import json
import unittest

import numpy as np

from dragoman.broadcast import Hub, is_loopback, key_ok, ulaw_decode, ulaw_encode


class UlawTest(unittest.TestCase):
    def test_speech_survives_the_round_trip(self):
        x = (0.3 * np.sin(2 * np.pi * 220 * np.arange(2400) / 24000)).astype(np.float32)
        y = ulaw_decode(ulaw_encode(x))
        snr = 10 * np.log10((x ** 2).mean() / ((x - y) ** 2).mean())
        self.assertGreater(snr, 30)

    def test_one_byte_per_sample(self):
        self.assertEqual(len(ulaw_encode(np.zeros(2400, np.float32))), 2400)

    def test_quiet_speech_is_not_flattened(self):
        x = (0.004 * np.sin(2 * np.pi * 220 * np.arange(2400) / 24000)).astype(np.float32)
        y = ulaw_decode(ulaw_encode(x))
        self.assertGreater(10 * np.log10((x ** 2).mean() / ((x - y) ** 2).mean()), 20)


class AccessTest(unittest.TestCase):
    def test_without_a_key_everyone_may_listen(self):
        self.assertTrue(key_ok("ch=interp", None))

    def test_with_a_key_only_a_request_that_carries_it_may(self):
        self.assertTrue(key_ok("ch=interp&key=room%2042", "room 42"))
        self.assertFalse(key_ok("ch=interp", "room 42"))
        self.assertFalse(key_ok("key=room", "room 42"))
        self.assertFalse(key_ok("key=", "room 42"))

    def test_the_audio_may_only_be_brought_from_this_machine(self):
        self.assertTrue(is_loopback("127.0.0.1"))
        self.assertTrue(is_loopback("::1"))
        self.assertFalse(is_loopback("192.168.1.20"))


class HubTest(unittest.TestCase):
    def test_a_listener_gets_the_audio_of_its_channel_only(self):
        hub = Hub()
        a, b = hub.join("interp"), hub.join("source")
        hub.audio("interp", b"i")
        hub.audio("source", b"s")
        self.assertEqual((a.take(), b.take()), ([b"i"], [b"s"]))

    def test_text_goes_to_everyone_whatever_they_listen_to(self):
        hub = Hub()
        a, b = hub.join("interp"), hub.join("none")
        hub.text({"kind": "interp", "text": "你好"})
        self.assertEqual(json.loads(a.take()[0])["text"], "你好")
        self.assertEqual(json.loads(b.take()[0])["text"], "你好")

    def test_a_stalled_listener_loses_its_oldest_audio_and_holds_nobody_up(self):
        hub = Hub(backlog=3)
        slow, ok = hub.join("interp"), hub.join("interp")
        for i in range(5):
            hub.audio("interp", bytes([i]))
            ok.take()
        self.assertEqual(slow.take(), [b"\x02", b"\x03", b"\x04"])
        self.assertEqual(slow.dropped, 2)

    def test_text_is_never_dropped_for_a_stalled_listener(self):
        hub = Hub(backlog=2)
        slow = hub.join("interp")
        hub.text({"kind": "interp", "text": "一"})
        for i in range(5):
            hub.audio("interp", bytes([i]))
        self.assertEqual(json.loads(slow.take()[0])["text"], "一")

    def test_someone_joining_late_is_given_the_recent_subtitles(self):
        hub = Hub(history=2)
        for t in "一二三":
            hub.text({"kind": "interp", "text": t})
        hub.text({"kind": "partial", "text": "半句"})   # passing state: not worth replaying
        self.assertEqual([e["text"] for e in hub.recent()], ["二", "三"])

    def test_a_listener_can_switch_channel_and_leave(self):
        hub = Hub()
        a = hub.join("interp")
        a.channel = "source"
        hub.audio("interp", b"i")
        hub.audio("source", b"s")
        self.assertEqual(a.take(), [b"s"])
        hub.leave(a)
        hub.audio("source", b"s")
        self.assertEqual(a.take(), [])
        self.assertEqual(hub.count(), 0)

    def test_silence_is_not_sent(self):
        hub = Hub()
        a = hub.join("interp")
        hub.pcm("interp", np.zeros(2400, np.float32))
        hub.pcm("interp", np.full(2400, 0.2, np.float32))
        self.assertEqual(len(a.take()), 1)

    def test_the_frame_after_speech_is_sent_even_if_silent(self):
        # a unit's last frame may end in the fade-out; one frame of hangover keeps the tail whole
        hub = Hub()
        a = hub.join("interp")
        hub.pcm("interp", np.full(2400, 0.2, np.float32))
        hub.pcm("interp", np.zeros(2400, np.float32))
        hub.pcm("interp", np.zeros(2400, np.float32))
        self.assertEqual(len(a.take()), 2)


class SourceOriginTest(unittest.TestCase):
    def test_a_program_or_the_extension_may_bring_the_audio(self):
        from dragoman.broadcast import source_origin_ok
        self.assertTrue(source_origin_ok(None))
        self.assertTrue(source_origin_ok("chrome-extension://abcdefghijklmnop"))

    def test_a_web_page_open_on_the_host_may_not(self):
        from dragoman.broadcast import source_origin_ok
        self.assertFalse(source_origin_ok("https://example.com"))
        self.assertFalse(source_origin_ok("http://127.0.0.1:8770"))


if __name__ == "__main__":
    unittest.main()
