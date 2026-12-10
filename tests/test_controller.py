import unittest

from dragoman.controller import Interpreter
from dragoman.mt_client import InterpretResult


class FakeMT:
    def __init__(self, results):
        self.results = list(results)
        self.calls = []

    def interpret(self, direction, H, Y, S, force=False):
        self.calls.append({"H": H, "Y": Y, "S": S, "force": force})
        return self.results.pop(0)


def write(text, consumed=0):
    return InterpretResult("WRITE", text, consumed)


class ConsumedEndTest(unittest.TestCase):
    def test_write_consumes_only_the_expressed_prefix(self):
        mt = FakeMT([write("数学家可以选择", consumed=29)])
        it = Interpreter(mt, "en", write_min=10)
        it.add_commit("Mathematicians have a choice about whether and how")
        utt = it.flush()
        self.assertEqual(utt.text, "数学家可以选择")
        self.assertEqual(it.pending, "about whether and how")

    def test_write_without_consumed_end_consumes_everything(self):
        mt = FakeMT([write("数学家可以选择", consumed=0)])
        it = Interpreter(mt, "en", write_min=10)
        it.add_commit("Mathematicians have a choice")
        it.flush()
        self.assertEqual(it.pending, "")

    def test_consumed_end_beyond_source_is_clamped(self):
        mt = FakeMT([write("数学家可以选择", consumed=9999)])
        it = Interpreter(mt, "en", write_min=10)
        it.add_commit("Mathematicians have a choice")
        it.flush()
        self.assertEqual(it.pending, "")

    def test_consumed_end_inside_english_word_snaps_back_to_word_start(self):
        mt = FakeMT([write("数学家", consumed=18)])  # lands inside "have"
        it = Interpreter(mt, "en", write_min=10)
        it.add_commit("Mathematicians have a choice")
        it.flush()
        self.assertEqual(it.pending, "have a choice")

    def test_forced_write_consumes_everything(self):
        mt = FakeMT([write("数学家可以选择", consumed=5)])
        it = Interpreter(mt, "en", write_min=10)
        it.add_commit("Mathematicians have a choice")
        it.flush(force=True)
        self.assertEqual(it.pending, "")


class DedupTest(unittest.TestCase):
    def test_new_sentence_sharing_common_characters_is_still_spoken(self):
        mt = FakeMT([write("我们的研究是在这里做的。"), write("这是我们做的新研究。")])
        it = Interpreter(mt, "en", write_min=5)
        it.add_commit("Our research was done here.")
        it.flush()
        it.add_commit("This is the new research we did.")
        utt = it.flush()
        self.assertIsNotNone(utt)
        self.assertEqual(utt.text, "这是我们做的新研究。")

    def test_verbatim_repeat_of_what_was_just_spoken_is_skipped(self):
        mt = FakeMT([write("我们的研究是在这里做的。"), write("研究是在这里做的。")])
        it = Interpreter(mt, "en", write_min=5)
        it.add_commit("Our research was done here.")
        it.flush()
        it.add_commit("done here")
        self.assertIsNone(it.flush())
        self.assertEqual(it.pending, "")


class GatingTest(unittest.TestCase):
    def test_short_source_is_accumulated_without_calling_mt(self):
        mt = FakeMT([])
        it = Interpreter(mt, "en", write_min=25)
        it.add_commit("Mathematicians")
        self.assertIsNone(it.flush())
        self.assertEqual(mt.calls, [])

    def test_wait_keeps_source_pending(self):
        mt = FakeMT([InterpretResult("WAIT")])
        it = Interpreter(mt, "en", write_min=5)
        it.add_commit("in the conduct of")
        self.assertIsNone(it.flush())
        self.assertEqual(it.pending, "in the conduct of")

    def test_source_longer_than_max_s_forces_a_write(self):
        mt = FakeMT([write("x")])
        it = Interpreter(mt, "en", write_min=5, max_s=20)
        it.add_commit("a" * 30)
        it.flush()
        self.assertTrue(mt.calls[0]["force"])

    def test_mt_sees_expressed_history_and_spoken_translation(self):
        mt = FakeMT([write("第一句。"), write("第二句。")])
        it = Interpreter(mt, "en", write_min=5)
        it.add_commit("First sentence.")
        it.flush()
        it.add_commit("Second sentence.")
        it.flush()
        self.assertEqual(mt.calls[1]["H"], "First sentence.")
        self.assertEqual(mt.calls[1]["Y"], "第一句。")


class JoinTest(unittest.TestCase):
    def test_english_commits_are_joined_with_a_space(self):
        it = Interpreter(FakeMT([]), "en", write_min=999)
        it.add_commit("Technological developments have")
        it.add_commit("repeatedly transformed")
        self.assertEqual(it.pending, "Technological developments have repeatedly transformed")

    def test_chinese_commits_are_joined_without_a_space(self):
        it = Interpreter(FakeMT([]), "zh", write_min=999)
        it.add_commit("各位同事")
        it.add_commit("下午好")
        self.assertEqual(it.pending, "各位同事下午好")


class SourceSpanTest(unittest.TestCase):
    def test_utterance_carries_the_source_time_span_it_covers(self):
        mt = FakeMT([write("译文")])
        it = Interpreter(mt, "en", write_min=5)
        it.add_commit("first chunk", src_start=1.0, src_end=2.5)
        it.add_commit("second chunk", src_start=2.5, src_end=4.0)
        utt = it.flush()
        self.assertEqual((utt.src_start, utt.src_end), (1.0, 4.0))

    def test_partially_consumed_utterance_ends_at_the_commit_holding_the_cut(self):
        mt = FakeMT([write("译文", consumed=11)])
        it = Interpreter(mt, "en", write_min=5)
        it.add_commit("first chunk", src_start=1.0, src_end=2.5)
        it.add_commit("second chunk", src_start=2.5, src_end=4.0)
        utt = it.flush()
        self.assertEqual((utt.src_start, utt.src_end), (1.0, 2.5))

    def test_cut_inside_a_commit_is_timed_by_its_position_in_that_commit(self):
        mt = FakeMT([write("译文", consumed=10)])
        it = Interpreter(mt, "zh", write_min=5)
        it.add_commit("一二三四五六七八九十一二三四五六七八九十", src_start=10.0, src_end=20.0)
        utt = it.flush()
        self.assertEqual((utt.src_start, utt.src_end), (10.0, 15.0))


if __name__ == "__main__":
    unittest.main()
