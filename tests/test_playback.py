import unittest

import benchpath  # noqa: F401
from playback import PlaybackClock, VirtualTts, backlog_slope


class PlaybackClockTest(unittest.TestCase):
    def test_audio_starts_playing_when_ready_if_speaker_is_idle(self):
        clock = PlaybackClock()
        self.assertEqual(clock.push(ready=10.0, dur=2.0), 10.0)

    def test_audio_queues_behind_whatever_is_still_playing(self):
        clock = PlaybackClock()
        clock.push(ready=10.0, dur=5.0)
        self.assertEqual(clock.push(ready=11.0, dur=1.0), 15.0)

    def test_backlog_is_the_audio_still_waiting_to_be_heard(self):
        clock = PlaybackClock()
        clock.push(ready=10.0, dur=5.0)
        self.assertEqual(clock.backlog(now=12.0), 3.0)
        self.assertEqual(clock.backlog(now=20.0), 0.0)


class BacklogSlopeTest(unittest.TestCase):
    def test_steadily_growing_backlog_has_positive_slope(self):
        pts = [(0, 0.0), (10, 2.0), (20, 4.0), (30, 6.0)]
        self.assertAlmostEqual(backlog_slope(pts), 0.2)

    def test_bounded_backlog_has_no_slope(self):
        pts = [(0, 1.0), (10, 2.0), (20, 1.0), (30, 2.0), (40, 1.0)]
        self.assertAlmostEqual(backlog_slope(pts), 0.0, places=2)


class VirtualTtsTest(unittest.TestCase):
    def test_a_unit_is_heard_after_the_first_chunk_delay(self):
        tts = VirtualTts("zh", first=0.4, rtf=0.3, max_tempo=1.0)
        start, dur = tts.say(10.0, 10)
        self.assertAlmostEqual(start, 10.4)
        self.assertAlmostEqual(dur, -0.14 + 2.1)

    def test_units_play_back_to_back_and_synthesis_is_serial(self):
        tts = VirtualTts("zh", first=0.4, rtf=0.3, max_tempo=1.0)
        first_start, first_dur = tts.say(10.0, 10)
        start, _ = tts.say(10.1, 5)   # synthesizer busy until 10 + 0.3 * 1.96, then 0.4s to first audio
        self.assertAlmostEqual(start, first_start + first_dur)
        self.assertAlmostEqual(tts.busy_until(), start - 0.14 + 1.05)

    def test_queued_audio_is_stretched(self):
        tts = VirtualTts("en", first=0.4, rtf=0.3, max_tempo=1.3)
        tts.say(0.0, 30)                      # ~9s of audio queued
        _, dur = tts.say(1.0, 10)
        self.assertAlmostEqual(dur, (0.21 + 2.9) / 1.3)


if __name__ == "__main__":
    unittest.main()
