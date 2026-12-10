import unittest

import benchpath  # noqa: F401
from latency import chrf, laal, tokens


class LaalTest(unittest.TestCase):
    def test_translation_keeping_a_constant_two_second_lag(self):
        # 10s source, 5 reference tokens -> an ideal interpreter emits one token per 2s
        self.assertAlmostEqual(laal([2, 4, 6, 8, 10], src_dur=10, ref_len=5), 2.0)

    def test_everything_emitted_after_the_source_ended_lags_by_the_whole_wait(self):
        self.assertAlmostEqual(laal([12, 12, 12, 12, 12], src_dur=10, ref_len=5), 12.0)

    def test_only_tokens_up_to_the_first_one_after_source_end_count(self):
        # tokens 3.. arrive after the source ended; the first of them is the last one counted
        self.assertAlmostEqual(laal([2, 4, 11, 11, 11], src_dur=10, ref_len=5), (2 + 2 + 7) / 3)

    def test_over_long_translation_is_paced_by_its_own_length(self):
        # 10 hypothesis tokens vs 5 reference tokens -> ideal pace 1s per token
        delays = [float(i) for i in range(1, 11)]
        self.assertAlmostEqual(laal(delays, src_dur=10, ref_len=5), 1.0)

    def test_over_short_translation_is_not_rewarded(self):
        # 2 tokens against a 5-token reference are still paced at 2s per token
        self.assertAlmostEqual(laal([4, 6], src_dur=10, ref_len=5), (4 + 4) / 2)


class TokensTest(unittest.TestCase):
    def test_chinese_is_counted_in_characters_without_punctuation(self):
        self.assertEqual(tokens("你好，世界。", "zh"), ["你", "好", "世", "界"])

    def test_english_is_counted_in_words(self):
        self.assertEqual(tokens("Hello, world.", "en"), ["Hello,", "world."])


class ChrfTest(unittest.TestCase):
    def test_identical_text_scores_100(self):
        self.assertAlmostEqual(chrf("今天的天气很好", "今天的天气很好"), 100.0)

    def test_unrelated_text_scores_0(self):
        self.assertAlmostEqual(chrf("abcdef", "今天的天气很好"), 0.0)

    def test_closer_translation_scores_higher(self):
        ref = "The weather is nice today, let's go for a walk."
        good = "The weather is nice today; let us go for a walk."
        bad = "Today weather good."
        self.assertGreater(chrf(good, ref), chrf(bad, ref))
        self.assertGreater(chrf(bad, ref), 0)


if __name__ == "__main__":
    unittest.main()
