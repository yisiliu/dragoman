import unittest

from dragoman.r2t2_asr import rollback


class ByteTokenizer:
    """Tokens are UTF-8 bytes, so a cut can land inside a multi-byte character."""

    def encode(self, text):
        return list(text.encode("utf-8"))

    def decode(self, ids):
        return bytes(ids).decode("utf-8", errors="replace")


class RollbackTest(unittest.TestCase):
    def test_drops_the_last_k_tokens(self):
        self.assertEqual(rollback(ByteTokenizer(), "abcdef", 2), "abcd")

    def test_never_cuts_inside_a_character(self):
        # 3 bytes per Chinese character: dropping 1 byte would leave a broken character
        self.assertEqual(rollback(ByteTokenizer(), "同事", 1), "同")

    def test_empty_when_nothing_survives(self):
        self.assertEqual(rollback(ByteTokenizer(), "ab", 5), "")




from dragoman.r2t2_asr import whole_words


class WholeWordsTest(unittest.TestCase):
    def test_english_text_that_may_still_grow_is_cut_at_the_last_space(self):
        self.assertEqual(whole_words("Recent artificial intel", "en", finished=False), "Recent artificial")

    def test_english_text_ending_in_a_space_or_punctuation_is_kept(self):
        self.assertEqual(whole_words("Good afternoon, everyone.", "en", finished=False), "Good afternoon, everyone.")

    def test_finished_text_is_kept_whole(self):
        self.assertEqual(whole_words("Recent artificial intel", "en", finished=True), "Recent artificial intel")

    def test_chinese_is_not_cut(self):
        self.assertEqual(whole_words("各位同事下午", "zh", finished=False), "各位同事下午")


if __name__ == "__main__":
    unittest.main()
