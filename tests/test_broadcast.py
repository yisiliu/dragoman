import json
import unittest

import numpy as np

from dragoman.broadcast import Hub, is_loopback, key_ok, lan_choices, ulaw_decode, ulaw_encode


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


class LanChoicesTest(unittest.TestCase):
    WIFI, VPN = ("en0", "192.168.1.240"), ("utun4", "198.18.0.1")

    def test_a_vpn_that_took_the_default_route_is_not_where_the_listeners_are(self):
        self.assertEqual(lan_choices([("lo0", "127.0.0.1"), self.VPN, self.WIFI], "198.18.0.1"), ["192.168.1.240"])

    def test_the_interface_the_route_picks_comes_first(self):
        both = [self.WIFI, ("en7", "10.0.0.5")]
        self.assertEqual(lan_choices(both, "10.0.0.5"), ["10.0.0.5", "192.168.1.240"])
        self.assertEqual(lan_choices(both, "198.18.0.1"), ["192.168.1.240", "10.0.0.5"])

    def test_a_shared_connection_comes_after_the_network_itself(self):
        self.assertEqual(lan_choices([("bridge100", "192.168.2.1"), self.WIFI], None), ["192.168.1.240", "192.168.2.1"])

    def test_an_address_nobody_can_reach_is_no_choice(self):
        self.assertEqual(lan_choices([("en0", "169.254.3.4"), ("en5", "198.19.255.1"), ("lo0", "127.0.0.1"), self.VPN], "198.18.0.1"), [])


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

    def test_someone_coming_back_is_given_what_they_missed_and_nothing_twice(self):
        hub = Hub(history=2, kept=4)
        seen = []
        for t in "一二三四五六":
            hub.text({"kind": "interp", "text": t})
            seen.append(hub.recent()[-1]["n"])
        self.assertEqual(seen, sorted(set(seen)))                                             # numbered, rising
        self.assertEqual([e["text"] for e in hub.recent(after=seen[3])], ["五", "六"])         # away for two
        self.assertEqual(hub.recent(after=seen[5]), [])                                       # missed nothing
        self.assertEqual([e["text"] for e in hub.recent(after=seen[0])], ["三", "四", "五", "六"])   # away for longer than is kept
        self.assertEqual([e["text"] for e in hub.recent()], ["五", "六"])                      # new here: the last few
        self.assertEqual([e["text"] for e in hub.recent(after=10**15)], ["五", "六"])          # a number from another world

    def test_the_numbers_of_a_later_broadcast_are_all_higher(self):
        first, second = Hub(), Hub()
        first.text({"kind": "interp", "text": "一"})
        import time
        time.sleep(0.002)
        second = Hub()
        second.text({"kind": "interp", "text": "二"})
        self.assertGreater(second.recent()[0]["n"], first.recent()[0]["n"])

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


class HostTest(unittest.TestCase):
    def test_the_census_counts_listeners_by_what_they_hear_and_nobody_else(self):
        hub = Hub()
        for ch in ("interp", "interp", "source", "none", "pcm16", "host"):   # the last two: the audio source, the host page
            hub.join(ch)
        self.assertEqual(hub.census(), {"interp": 2, "source": 1, "none": 1})

    def test_the_host_page_is_sent_the_text_too(self):
        hub = Hub()
        host = hub.join("host")
        hub.text({"kind": "interp", "text": "你好"})
        hub.audio("interp", b"i")
        self.assertEqual([json.loads(x)["text"] for x in host.take()], ["你好"])

    def test_a_meter_reports_the_peak_since_it_was_last_read(self):
        from dragoman.broadcast import Meter
        m = Meter(16000)
        m.add(np.full(1600, 0.1, np.float32))
        m.add(np.full(1600, 0.5, np.float32))
        m.add(np.zeros(1600, np.float32))
        self.assertAlmostEqual(m.take()["db"], -6.0, places=1)
        self.assertEqual(m.take()["db"], -100.0)   # nothing since

    def test_a_meter_counts_how_long_the_signal_has_been_gone_in_its_own_samples(self):
        from dragoman.broadcast import Meter
        m = Meter(16000)
        m.add(np.full(1600, 0.2, np.float32))
        for _ in range(25):
            m.add(np.zeros(1600, np.float32))
        self.assertEqual(m.take()["quiet"], 2.5)
        m.add(np.full(1600, 0.2, np.float32))
        self.assertEqual(m.take()["quiet"], 0.0)

    def test_only_a_page_served_by_this_machine_may_watch(self):
        from dragoman.broadcast import host_origin_ok
        self.assertTrue(host_origin_ok(None))
        self.assertTrue(host_origin_ok("http://127.0.0.1:8770"))
        self.assertTrue(host_origin_ok("http://localhost:8770"))
        self.assertFalse(host_origin_ok("https://example.com"))
        self.assertFalse(host_origin_ok("http://192.168.1.20:8770"))

    def test_the_join_code_holds_the_address(self):
        from dragoman.broadcast import join_code
        svg, lines = join_code("http://192.168.1.20:8770/?key=room")
        self.assertTrue(svg.startswith("<svg"))
        self.assertGreater(len(lines.splitlines()), 10)


class HostCommandTest(unittest.TestCase):
    """What the host's page may ask for; anything else is dropped, not guessed at."""

    def ok(self, msg):
        from dragoman.broadcast import command
        return command(json.dumps(msg))

    def test_a_direction_must_be_one_the_interpreter_knows(self):
        self.assertEqual(self.ok({"set": "direction", "value": "zh-en"}), ("direction", "zh-en"))
        self.assertIsNone(self.ok({"set": "direction", "value": "xx-yy"}))

    def test_voices(self):
        self.assertEqual(self.ok({"set": "voices", "value": "speaker"}), ("voices", "speaker"))
        self.assertIsNone(self.ok({"set": "voices", "value": "mine"}))

    def test_a_glossary_is_a_file_that_exists_or_none(self):
        self.assertEqual(self.ok({"set": "glossary", "value": ""}), ("glossary", None))
        self.assertEqual(self.ok({"set": "glossary", "value": __file__}), ("glossary", __file__))
        self.assertIsNone(self.ok({"set": "glossary", "value": "/no/such/file.tsv"}))

    def test_the_source_is_a_device_number_or_whoever_brings_it(self):
        self.assertEqual(self.ok({"set": "device", "value": 2}), ("device", 2))
        self.assertEqual(self.ok({"set": "device", "value": None}), ("device", None))
        self.assertIsNone(self.ok({"set": "device", "value": "2; rm"}))
        self.assertIsNone(self.ok({"set": "device", "value": True}))

    def test_a_glossary_is_a_file_that_is_there_or_the_id_of_a_kept_one(self):
        self.assertEqual(self.ok({"set": "glossary", "value": "ab" * 16}), ("glossary", "ab" * 16))   # whether it is there is said when it is loaded
        self.assertEqual(self.ok({"set": "glossary", "value": __file__}), ("glossary", __file__))
        self.assertEqual(self.ok({"set": "glossary", "value": ""}), ("glossary", None))
        self.assertIsNone(self.ok({"set": "glossary", "value": "/nowhere/terms.tsv"}))

    def test_a_key_is_short_text_or_nothing(self):
        self.assertEqual(self.ok({"set": "key", "value": " room 42 "}), ("key", "room 42"))
        self.assertEqual(self.ok({"set": "key", "value": ""}), ("key", None))
        self.assertIsNone(self.ok({"set": "key", "value": "x" * 200}))

    def test_the_hall_screen(self):
        self.assertEqual(self.ok({"set": "stage", "value": {"both": True, "size": 1.2}}), ("stage", {"both": True, "size": 1.2}))
        self.assertIsNone(self.ok({"set": "stage", "value": {"both": "yes", "size": 1.2}}))
        self.assertIsNone(self.ok({"set": "stage", "value": {"both": True, "size": 40}}))

    def test_noise_is_dropped(self):
        from dragoman.broadcast import command
        for raw in ("", "not json", "[]", '{"set": "port", "value": 1}', '{"value": 1}'):
            self.assertIsNone(command(raw), raw)

    def test_a_notice_reaches_everyone_and_is_not_replayed_to_latecomers(self):
        hub = Hub()
        a = hub.join("interp")
        hub.notify({"kind": "stage", "both": True, "size": 1})
        self.assertEqual(json.loads(a.take()[0])["kind"], "stage")
        self.assertEqual(hub.recent(), [])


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
