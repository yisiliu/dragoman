import unittest

from dragoman.pace import Pace
from dragoman.tts_worker import fold

A = ("ref.wav", "words")


class FoldTest(unittest.TestCase):
    def test_nothing_waiting_is_the_unit_itself(self):
        self.assertEqual(fold((1, "en", "one", 1.0, None), [], 3), ((1, "en", "one", 1.0, None), [], []))

    def test_what_waits_is_said_in_one_go_under_the_last_number_at_the_latest_tempo(self):
        item, folded, left = fold((1, "en", "the first part", 1.0, A), [(2, "en", "and the second", 1.1, A), (3, "en", "and more.", 1.2, A)], 3)
        self.assertEqual(item, (3, "en", "the first part and the second and more.", 1.2, A))
        self.assertEqual((folded, left), ([1, 2], []))

    def test_chinese_is_joined_without_a_space(self):
        self.assertEqual(fold((1, "zh", "技术发展", 1.0, None), [(2, "zh", "一再改变了", 1.0, None)], 3)[0][2], "技术发展一再改变了")

    def test_no_more_than_the_limit_and_the_rest_keeps_its_order(self):
        more = [(n, "en", str(n), 1.0, None) for n in (2, 3, 4)]
        item, folded, left = fold((1, "en", "1", 1.0, None), more, 2)
        self.assertEqual((item[0], item[2], folded, left), (2, "1 2", [1], more[1:]))

    def test_another_voice_or_language_is_not_folded_in_nor_anything_behind_it(self):
        b = (2, "en", "two", 1.0, ("other.wav", None))
        c = (3, "en", "three", 1.0, A)
        self.assertEqual(fold((1, "en", "one", 1.0, A), [b, c], 3), ((1, "en", "one", 1.0, A), [], [b, c]))
        z = (2, "zh", "二", 1.0, A)
        self.assertEqual(fold((1, "en", "one", 1.0, A), [z], 3)[2], [z])

    def test_the_word_to_stop_stays_where_it_is(self):
        self.assertEqual(fold((1, "en", "one", 1.0, None), [None], 3), ((1, "en", "one", 1.0, None), [], [None]))
        item, folded, left = fold((1, "en", "one", 1.0, None), [(2, "en", "two", 1.0, None), None], 3)
        self.assertEqual((item[0], folded, left), (2, [1], [None]))


class PaceOfFoldedUnitsTest(unittest.TestCase):
    def test_the_sound_of_a_later_unit_answers_the_ones_folded_into_it_and_the_wait_is_the_oldest(self):
        p = Pace()
        p.asked(1, 0.0)
        p.asked(2, 1.0)
        p.sounded(2, 2.5)
        self.assertEqual(p.waits, [2.5])
        self.assertIsNone(p.late(60.0))   # unit 1 is not still waited for


if __name__ == "__main__":
    unittest.main()
