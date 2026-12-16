import unittest

import benchpath  # noqa: F401
from latency import laal, yaal
from reseg import regroup, resegment


class Resegment(unittest.TestCase):
    def test_a_stream_cut_where_the_anchors_are_cut_comes_back_as_it_was(self):
        anchors = ["The fire was put out at night.", "The team is also unique."]
        self.assertEqual(resegment(" ".join(anchors), anchors, spaced=True), anchors)

    def test_a_tail_that_arrived_with_the_next_sentence_goes_back_to_its_own(self):
        anchors = ["消防人员最终在晚上扑灭了大火。", "真正隐形团队的存在也是虚拟团队的独特组成部分。"]
        stream = "消防救援人员最终在晚上" + "扑灭了大火。真正的隐形团队的存在，也是虚拟团队的一个独特组成部分。"
        self.assertEqual(resegment(stream, anchors, spaced=False),
                         ["消防救援人员最终在晚上扑灭了大火。", "真正的隐形团队的存在，也是虚拟团队的一个独特组成部分。"])

    def test_the_cut_prefers_the_streams_own_full_stop(self):
        # the stream words its ending differently: the anchor's boundary falls a few words off, the full stop decides
        anchors = ["Alloys are a mixture of two or more metals.", "Do not forget the periodic table has many elements."]
        stream = "Alloys are basically a mixture of two or more metals, as you know. Don't forget there are many elements on the periodic table."
        got = resegment(stream, anchors, spaced=True)
        self.assertEqual(got[0], "Alloys are basically a mixture of two or more metals, as you know.")
        self.assertTrue(got[1].startswith("Don't forget"))

    def test_a_sentence_the_stream_never_said_stays_empty(self):
        anchors = ["First sentence here now.", "A second one that was dropped entirely.", "Third sentence comes last."]
        stream = "First sentence here now. Third sentence comes last."
        got = resegment(stream, anchors, spaced=True)
        self.assertEqual(got[0], "First sentence here now.")
        self.assertEqual(got[2], "Third sentence comes last.")
        self.assertEqual(got[1], "")

    def test_nothing_is_lost_or_repeated(self):
        anchors = ["甲乙丙丁戊。", "己庚辛壬癸。", "子丑寅卯辰。"]
        stream = "甲乙丙丁，戊己庚。辛壬癸子丑寅卯辰"
        got = resegment(stream, anchors, spaced=False)
        self.assertEqual("".join(got), stream)
        self.assertEqual(len(got), 3)

    def test_without_a_full_stop_the_clocks_own_cut_is_used_when_it_is_near(self):
        anchors = ["无论有无文化差异这都不行。", "热门运动包括足球和篮球。"]
        stream = "无论有无文化差异，这都不可取" + "流行的运动项目包括足球和篮球。"
        got = resegment(stream, anchors, spaced=False, marks=[len("无论有无文化差异，这都不可取")])
        self.assertEqual(got, ["无论有无文化差异，这都不可取", "流行的运动项目包括足球和篮球。"])

    def test_words_the_anchor_lacks_at_a_boundary_stay_with_the_clause_they_close(self):
        anchors = ["该模型的F1分数为86。", "不过数据集和建模方法都有局限。"]
        stream = "该模型取得了F1分数为八十六，不过无论是数据集还是建模方法都存在一些局限性。"
        got = resegment(stream, anchors, spaced=False, marks=[len("该模型取得了F1分数为")])
        self.assertEqual(got[0], "该模型取得了F1分数为八十六，")

    def test_an_empty_stream(self):
        self.assertEqual(resegment("", ["a b c.", "d e f."], spaced=True), ["", ""])


class Regroup(unittest.TestCase):
    def test_events_follow_their_text_and_keep_their_times(self):
        anchors = ["消防人员最终在晚上扑灭了大火。", "真正隐形团队的存在也是独特的。"]
        events = [(3.0, 2.5, "消防人员最终在晚上"), (9.5, 9.0, "扑灭了大火。"), (12.0, 11.5, "真正隐形团队的存在"), (15.0, 14.0, "也是独特的。")]
        self.assertEqual(regroup(events, anchors, spaced=False), [events[:2], events[2:]])

    def test_an_event_across_a_boundary_is_split_and_both_halves_keep_its_time(self):
        anchors = ["The fire was put out.", "The team is unique."]
        events = [(3.0, 2.5, "The fire was"), (9.5, 9.0, "put out. The team"), (12.0, 11.5, "is unique.")]
        self.assertEqual(regroup(events, anchors, spaced=True),
                         [[(3.0, 2.5, "The fire was"), (9.5, 9.0, "put out.")], [(9.5, 9.0, "The team"), (12.0, 11.5, "is unique.")]])


class Yaal(unittest.TestCase):
    def test_every_token_counts_where_laal_stops_at_the_sources_end(self):
        delays = [1.0, 2.0, 3.0, 12.0, 13.0]   # the last two came after the 4s sentence was over
        self.assertAlmostEqual(yaal(delays, 4.0, 5), sum(d - i * 0.8 for i, d in enumerate(delays)) / 5)
        self.assertLess(laal(delays, 4.0, 5), yaal(delays, 4.0, 5))

    def test_shifting_every_token_shifts_it_by_as_much(self):
        delays = [1.0, 2.5, 5.0]
        self.assertAlmostEqual(yaal([d + 0.7 for d in delays], 3.0, 4) - yaal(delays, 3.0, 4), 0.7)

    def test_nothing_said(self):
        self.assertIsNone(yaal([], 3.0, 4))


if __name__ == "__main__":
    unittest.main()
