import unittest

import benchpath  # noqa: F401
from metrics import speech_lag, segment_rows

LOG = [
    {"event": "feed_start", "t": 100.0},
    {"event": "mt_done", "seq": 1, "t": 104.0, "text": "译文", "src_start": 1.0, "src_end": 3.0},
    {"event": "tts_first_audio", "seq": 1, "t": 104.5},
    {"event": "play_start", "seq": 1, "t": 106.0, "backlog": 1.5},
]


class SegmentRowsTest(unittest.TestCase):
    def test_lag_is_measured_from_source_clock_to_playback_not_generation(self):
        row = segment_rows(LOG)[0]
        self.assertAlmostEqual(row["L_play"], 3.0)   # 106 - (100 + 3.0)
        self.assertAlmostEqual(row["L_gen"], 1.5)    # 104.5 - (100 + 3.0)

    def test_evs_is_measured_from_the_start_of_the_source_span(self):
        self.assertAlmostEqual(segment_rows(LOG)[0]["EVS"], 5.0)  # 106 - (100 + 1.0)

    def test_backlog_at_ready_time_is_reported(self):
        self.assertEqual(segment_rows(LOG)[0]["backlog"], 1.5)


class SpeechLagTest(unittest.TestCase):
    def _log(self, units):
        ev = [{"event": "feed_start", "t": 100.0}]
        for seq, (text, chunks) in enumerate(units, 1):
            ev.append({"event": "mt_done", "seq": seq, "text": text, "src_start": 0.0, "src_end": 1.0, "t": 100.0})
            ev += [{"event": "audio", "seq": seq, "t": 100.0 + t, "dur": d} for t, d in chunks]
        return ev

    def test_an_interpreter_that_keeps_pace_one_second_behind_lags_one_second(self):
        # 4 words over a 4s source, each heard for 1s starting 1s late: word j is centred at j + 1.5,
        # the ideal interpreter says it at j
        ev = self._log([("one two", [(1.0, 2.0)]), ("three four", [(3.0, 2.0)])])
        self.assertAlmostEqual(speech_lag(ev, "en", 4.0), 1.5)

    def test_cutting_the_same_audio_into_smaller_units_changes_nothing(self):
        whole = self._log([("one two three four", [(1.0, 4.0)])])
        cut = self._log([("one", [(1.0, 1.0)]), ("two", [(2.0, 1.0)]), ("three four", [(3.0, 1.0), (4.0, 1.0)])])
        self.assertAlmostEqual(speech_lag(whole, "en", 4.0), speech_lag(cut, "en", 4.0))

    def test_a_gap_between_chunks_delays_the_words_after_it(self):
        ev = self._log([("一二三四", [(1.0, 1.0), (5.0, 1.0)])])   # chars centred at 1.25 1.75 5.25 5.75
        self.assertAlmostEqual(speech_lag(ev, "zh", 4.0), (1.25 + 1.75 + 5.25 + 5.75 - 0 - 1 - 2 - 3) / 4)


if __name__ == "__main__":
    unittest.main()
