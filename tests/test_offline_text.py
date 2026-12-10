import unittest

import numpy as np

from dragoman.offline import split_sentences, stretch


class SplitSentencesTest(unittest.TestCase):
    def test_english_splits_at_sentence_punctuation_and_keeps_it(self):
        self.assertEqual(split_sentences("Good afternoon, everyone. Today we start. Really?", "en"),
                         ["Good afternoon, everyone.", "Today we start.", "Really?"])

    def test_chinese_splits_at_full_stops_and_question_marks(self):
        self.assertEqual(split_sentences("各位同事，下午好。今天我们讨论方案？好的", "zh"),
                         ["各位同事，下午好。", "今天我们讨论方案？", "好的"])

    def test_decimal_points_do_not_split(self):
        self.assertEqual(split_sentences("The budget is 2.8 million. Next.", "en"), ["The budget is 2.8 million.", "Next."])

    def test_empty_text_gives_no_sentences(self):
        self.assertEqual(split_sentences("  ", "en"), [])


class StretchTest(unittest.TestCase):
    def test_speed_1_returns_the_audio_unchanged(self):
        pcm = np.random.default_rng(0).normal(0, 0.1, 24000).astype(np.float32)
        self.assertIs(stretch(pcm, 24000, 1.0), pcm)

    def test_speeding_up_shortens_the_audio_by_the_factor(self):
        pcm = np.sin(np.linspace(0, 440 * 2 * np.pi * 2, 48000)).astype(np.float32)  # 2s tone
        out = stretch(pcm, 24000, 1.25)
        self.assertAlmostEqual(len(out) / 24000, 1.6, delta=0.05)


if __name__ == "__main__":
    unittest.main()
