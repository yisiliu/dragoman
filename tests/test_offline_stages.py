"""The stages of offline interpretation with the models replaced by functions."""
import unittest

import numpy as np

from dragoman.offline import InterpretError, place, synthesize_all, translate_all

SENT = [(0.0, 2.0, "one."), (3.0, 5.0, "two."), (6.0, 8.0, "three.")]


class Store(dict):
    put = dict.__setitem__


class TranslateAllTest(unittest.TestCase):
    def test_each_sentence_is_translated_with_the_one_before_as_context(self):
        calls = []
        out = translate_all(SENT, lambda history, text: calls.append((history, text)) or text.upper())
        self.assertEqual(out, ["ONE.", "TWO.", "THREE."])
        self.assertEqual(calls, [("", "one."), ("one.", "two."), ("two.", "three.")])

    def test_progress_counts_sentences(self):
        seen = []
        translate_all(SENT, lambda h, x: x, progress=lambda *a: seen.append(a))
        self.assertEqual(seen[-1][:3], ("translate", 3, 3))

    def test_one_failure_is_tried_again(self):
        fails = iter([True, False])

        def flaky(history, text):
            if text == "two." and next(fails):
                raise OSError("timed out")
            return text.upper()
        self.assertEqual(translate_all(SENT, flaky), ["ONE.", "TWO.", "THREE."])

    def test_a_sentence_that_fails_twice_ends_the_job_as_mt(self):
        def dead(history, text):
            raise OSError("connection refused")
        with self.assertRaises(InterpretError) as e:
            translate_all(SENT, dead)
        self.assertEqual(e.exception.code, "mt")
        self.assertIn("connection refused", e.exception.detail)

    def test_what_was_saved_is_not_translated_again(self):
        store = Store()
        translate_all(SENT, lambda h, x: x.upper(), saved=store)
        self.assertEqual(store["translations"], ["ONE.", "TWO.", "THREE."])

        def never(history, text):
            raise AssertionError("translated again")
        self.assertEqual(translate_all(SENT, never, saved=store), ["ONE.", "TWO.", "THREE."])

    def test_a_save_for_other_sentences_is_not_used(self):
        store = Store(translations=["x"])
        self.assertEqual(translate_all(SENT, lambda h, x: x.upper(), saved=store), ["ONE.", "TWO.", "THREE."])


class SynthesizeAllTest(unittest.TestCase):
    def test_one_array_a_sentence(self):
        speech, silent = synthesize_all(["a", "b"], lambda i, text: np.ones(100 * (i + 1), np.float32))
        self.assertEqual([len(s) for s in speech], [100, 200])
        self.assertEqual(silent, [])

    def test_an_empty_translation_is_not_synthesized(self):
        speech, silent = synthesize_all(["a", " "], lambda i, text: np.ones(10, np.float32))
        self.assertEqual([len(s) for s in speech], [10, 0])
        self.assertEqual(silent, [])

    def test_a_sentence_that_fails_is_left_silent_and_named(self):
        def synth(i, text):
            if i == 1:
                raise RuntimeError("nan in the decoder")
            return np.ones(10, np.float32)
        speech, silent = synthesize_all(["a", "b", "c"], synth)
        self.assertEqual([len(s) for s in speech], [10, 0, 10])
        self.assertEqual(silent, [1])

    def test_when_nothing_can_be_said_the_job_fails(self):
        def synth(i, text):
            raise RuntimeError("model gone")
        with self.assertRaises(InterpretError) as e:
            synthesize_all(["a", "b"], synth)
        self.assertEqual(e.exception.code, "tts")

    def test_progress_counts_sentences(self):
        seen = []
        synthesize_all(["a", "b"], lambda i, text: np.ones(10, np.float32), progress=lambda *a: seen.append(a))
        self.assertEqual(seen[-1][:3], ("synthesize", 2, 2))


class PlaceTest(unittest.TestCase):
    def test_each_sentence_starts_with_its_source(self):
        speech = [np.full(24000, 0.5, np.float32)] * 3            # 1 s each: fits
        track, cues, places = place(9.0, SENT, ["一", "二", "三"], speech, stretch=lambda s, sr, v: s)
        self.assertAlmostEqual(len(track) / 24000, 9.5, delta=0.01)
        self.assertEqual([c[2] for c in cues], ["一", "二", "三"])
        self.assertAlmostEqual(cues[1][0], 3.0, delta=0.01)
        self.assertEqual(float(track[int(3.5 * 24000)]), 0.5)
        self.assertEqual(float(track[int(2.5 * 24000)]), 0.0)
        self.assertEqual(len(places), 3)

    def test_a_sentence_that_does_not_fit_is_sped_up(self):
        asked = []

        def stretch(s, sr, speed):
            asked.append(round(speed, 2))
            return s[:int(len(s) / speed)]
        speech = [np.full(int(3.6 * 24000), 0.5, np.float32), np.full(24000, 0.5, np.float32), np.zeros(0, np.float32)]
        place(9.0, SENT, ["一", "二", ""], speech, max_speed=1.3, stretch=stretch)
        self.assertTrue(asked and 1.0 < asked[0] <= 1.3)

    def test_the_track_is_as_long_as_the_last_sound(self):
        speech = [np.zeros(0, np.float32), np.zeros(0, np.float32), np.full(5 * 24000, 0.5, np.float32)]
        track, _, _ = place(9.0, SENT, ["", "", "三"], speech, max_speed=1.0, stretch=lambda s, sr, v: s)
        self.assertGreaterEqual(len(track) / 24000, 11.0)


if __name__ == "__main__":
    unittest.main()
