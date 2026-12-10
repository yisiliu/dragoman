import unittest

from dragoman.controller import Interpreter


class FakeMT:
    def __init__(self):
        self.calls = []

    def translate_segment(self, direction, H, Y, S):
        self.calls.append({"H": H, "Y": Y, "S": S})
        return f"<{S}>"

    def interpret(self, *a, **k):
        raise AssertionError("local decision must not ask MT whether to speak")


def local(direction="en", **kw):
    mt = FakeMT()
    return mt, Interpreter(mt, direction, decision="local", **kw)


class LocalDecisionTest(unittest.TestCase):
    def test_waits_without_calling_mt_while_no_clause_has_closed(self):
        mt, it = local(write_min=10)
        it.add_commit("Technological developments have repeatedly")
        self.assertIsNone(it.flush())
        self.assertEqual(mt.calls, [])

    def test_speaks_up_to_the_last_closed_clause_and_keeps_the_tail(self):
        mt, it = local(write_min=10)
        it.add_commit("transformed the practice of mathematics. Recent artificial")
        utt = it.flush()
        self.assertEqual(mt.calls[0]["S"], "transformed the practice of mathematics.")
        self.assertEqual(utt.text, "<transformed the practice of mathematics.>")
        self.assertEqual(it.pending, "Recent artificial")

    def test_clause_closed_by_punctuation_is_spoken_without_waiting_for_the_next_word(self):
        mt, it = local(write_min=10)
        it.add_commit("transformed the practice of mathematics.")
        it.flush()
        self.assertEqual(mt.calls[0]["S"], "transformed the practice of mathematics.")

    def test_trailing_decimal_point_is_not_a_clause_end(self):
        mt, it = local(write_min=10)
        it.add_commit("the requested budget is 2.")
        self.assertIsNone(it.flush())

    def test_kept_tail_is_translated_together_with_what_follows(self):
        mt, it = local(write_min=10)
        it.add_commit("the practice of mathematics. Recent artificial")
        it.flush()
        it.add_commit("intelligence technologies, including")
        it.flush()
        self.assertEqual(mt.calls[1]["S"], "Recent artificial intelligence technologies,")

    def test_clause_shorter_than_write_min_is_not_spoken_alone(self):
        mt, it = local(write_min=25)
        it.add_commit("Among researchers, artificial")
        self.assertIsNone(it.flush())

    def test_pause_speaks_everything_pending(self):
        mt, it = local(write_min=10)
        it.add_commit("in the conduct of their research")
        it.flush(boundary=True)
        self.assertEqual(mt.calls[0]["S"], "in the conduct of their research")
        self.assertEqual(it.pending, "")

    def test_unpunctuated_run_longer_than_max_s_is_spoken_to_bound_the_lag(self):
        mt, it = local(write_min=10, max_s=30)
        it.add_commit("symbolic and neural methods for the generation")
        it.flush()
        self.assertEqual(mt.calls[0]["S"], "symbolic and neural methods for the generation")

    def test_forced_cut_never_splits_a_number(self):
        mt, it = local("zh", write_min=4, max_s=12)
        it.add_commit("市场部申请的预算是两百八")
        it.flush()
        self.assertEqual(mt.calls[0]["S"], "市场部申请的预算是")
        self.assertEqual(it.pending, "两百八")

    def test_chinese_without_punctuation_is_cut_before_a_connective(self):
        mt, it = local("zh", write_min=8)
        it.add_commit("今天我们讨论新产品发布的整体方案但是预算还没")
        it.flush()
        self.assertEqual(mt.calls[0]["S"], "今天我们讨论新产品发布的整体方案")
        self.assertEqual(it.pending, "但是预算还没")

    def test_source_stays_pending_when_mt_is_unreachable(self):
        class DownMT:
            def translate_segment(self, *a):
                raise TimeoutError("timed out")
        it = Interpreter(DownMT(), "en", decision="local", write_min=5)
        it.add_commit("First sentence. Second")
        self.assertIsNone(it.flush())
        self.assertEqual(it.pending, "First sentence. Second")

    def test_mt_gets_recent_source_and_spoken_translation_as_context(self):
        mt, it = local(write_min=5)
        it.add_commit("First sentence. Second")
        it.flush()
        it.add_commit("sentence. Third")
        it.flush()
        self.assertEqual(mt.calls[1]["H"], "First sentence.")
        self.assertEqual(mt.calls[1]["Y"], "<First sentence.>")


if __name__ == "__main__":
    unittest.main()
