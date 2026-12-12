"""The demo page's data (bench/demo_site.py): what demo.py recorded, on the clock of the recording."""
import unittest

import benchpath  # noqa: F401
from demo_site import DEMOS, tidy, timeline


class TidyTest(unittest.TestCase):
    def test_spaces_next_to_chinese_go_and_those_between_latin_words_stay(self):
        self.assertEqual(tidy("口罩。 N G not resistant to oil 的简称， 其"), "口罩。N G not resistant to oil的简称，其")
        self.assertEqual(tidy("we choose to go"), "we choose to go")


class TimelineTest(unittest.TestCase):
    EVENTS = [
        {"event": "start", "t": 99.0},
        {"event": "feed_start", "t": 100.0},
        {"event": "partial", "text": "we choose", "t": 101.5},
        {"event": "mt_done", "seq": 1, "text": "我们选择", "src_start": 0.4, "src_end": 1.2, "t": 101.9},
        {"event": "play_start", "seq": 1, "t": 102.0, "backlog": 0.0},
        {"event": "audio", "seq": 1, "t": 102.0, "dur": 0.5},
        {"event": "audio", "seq": 1, "t": 102.5, "dur": 0.25},
        {"event": "final", "text": "we choose to go", "t": 103.0},
    ]

    def test_times_count_from_the_first_sample_fed(self):
        heard, units = timeline(self.EVENTS)
        self.assertEqual(heard, [[1.5, 0, "we choose"], [3.0, 1, "we choose to go"]])
        self.assertEqual(units, [dict(a=2.0, b=2.75, s0=0.4, s1=1.2, text="我们选择")])

    def test_a_phrase_with_no_audio_recorded_still_gets_a_length(self):
        events = [e for e in self.EVENTS if e["event"] != "audio"]
        self.assertEqual(timeline(events)[1][0]["b"], 3.0)


class DemosTest(unittest.TestCase):
    def test_every_demo_says_where_it_comes_from_in_both_languages(self):
        for d in DEMOS:
            self.assertTrue(d["link"].startswith("https://"), d["id"])
            for field in ("title", "sub", "credit", "note", "voice"):
                self.assertEqual(set(d[field]), {"en", "zh"}, (d["id"], field))


if __name__ == "__main__":
    unittest.main()
