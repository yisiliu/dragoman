"""dragoman live --record: what a session leaves on disk. No model, no audio device."""
import os
import pathlib
import tempfile
import unittest

import numpy as np
import soundfile as sf

from dragoman.recorder import Recorder, cues, srt


class CuesTest(unittest.TestCase):
    def test_a_source_cue_runs_from_the_first_partial_to_the_final(self):
        evs = [(1.0, "partial", "hel"), (2.0, "partial", "hello wor"), (3.5, "final", "Hello world.")]
        self.assertEqual(cues(evs, "final"), [(1.0, 3.5, "Hello world.")])

    def test_a_final_without_partials_gets_a_short_cue_ending_at_it(self):
        self.assertEqual(cues([(5.0, "final", "Hi.")], "final"), [(4.0, 5.0, "Hi.")])

    def test_an_interpretation_cue_lasts_until_the_next_one_but_not_for_ever(self):
        evs = [(1.0, "interp", "你好"), (2.5, "interp", "世界"), (60.0, "interp", "再见")]
        self.assertEqual(cues(evs, "interp"), [(1.0, 2.5, "你好"), (2.5, 8.5, "世界"), (60.0, 66.0, "再见")])

    def test_srt_text(self):
        self.assertEqual(srt([(1.0, 3.5, "Hello."), (3661.25, 3662.0, "Bye.")]),
                         "1\n00:00:01,000 --> 00:00:03,500\nHello.\n\n2\n01:01:01,250 --> 01:01:02,000\nBye.\n")


class RecorderTest(unittest.TestCase):
    def test_a_session_leaves_both_sounds_and_the_text_stamped_on_the_microphone_clock(self):
        with tempfile.TemporaryDirectory() as d:
            rec = Recorder(d, name="s")
            rec.source(np.full(16000, 0.1, np.float32))
            rec.text({"kind": "partial", "text": "hel"})
            rec.source(np.full(8000, 0.1, np.float32))
            rec.text({"kind": "final", "text": "Hello."})
            rec.text({"kind": "interp", "text": "你好。"})
            rec.played(np.stack([np.zeros(2400, np.float32), np.full(2400, 0.2, np.float32)], axis=1))
            folder = rec.close()
            self.assertEqual(folder, os.path.join(d, "s"))
            self.assertEqual(sorted(os.listdir(folder)),
                             ["interp.srt", "interp.wav", "source.srt", "source.wav", "transcript.txt"])
            x, sr = sf.read(os.path.join(folder, "source.wav"))
            self.assertEqual((len(x), sr), (24000, 16000))
            y, sr = sf.read(os.path.join(folder, "interp.wav"), dtype="float32")
            self.assertEqual((len(y), sr, y.ndim), (2400, 24000, 1))
            self.assertAlmostEqual(float(y[0]), 0.2, places=3)   # the interpretation's channel, not the source's
            self.assertEqual(pathlib.Path(folder, "transcript.txt").read_text(encoding="utf-8"),
                             "00:00:01.5\tsrc\tHello.\n00:00:01.5\tout\t你好。\n")
            self.assertIn("00:00:01,000 --> 00:00:01,500\nHello.", pathlib.Path(folder, "source.srt").read_text(encoding="utf-8"))

    def test_a_folder_that_is_there_is_not_written_over(self):
        with tempfile.TemporaryDirectory() as d:
            Recorder(d, name="s").close()
            with self.assertRaises(FileExistsError):
                Recorder(d, name="s")


if __name__ == "__main__":
    unittest.main()
