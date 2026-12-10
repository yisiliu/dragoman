"""The scoring helpers of the benchmark scripts (bench/simbench.py, bench/judge.py)."""
import unittest

import benchpath  # noqa: F401
from judge import passages
from simbench import asr_error, without_numbers


class WithoutNumbersTest(unittest.TestCase):
    def test_digits_and_number_words_both_go(self):
        self.assertEqual(without_numbers("doused the fire by 1135 pm", "en"), "doused the fire by pm")
        self.assertEqual(without_numbers("doused the fire by eleven thirty five pm", "en"), "doused the fire by pm")

    def test_a_number_said_in_words_is_no_error_once_numbers_are_left_out(self):
        plain, bare = asr_error("doused the fire by 11:35 pm", "doused the fire by eleven thirty five p.m.", "en")
        self.assertGreater(plain, 0.4)
        self.assertEqual(bare, 0.0)

    def test_a_misheard_word_still_counts(self):
        _, bare = asr_error("the fire by 11:35 pm", "the tire by eleven thirty five pm", "en")
        self.assertGreater(bare, 0)

    def test_chinese_numerals_and_digits_go_by_the_character(self):
        self.assertEqual(without_numbers("在2017年有三十人", "zh"), "在年有人")

    def test_spanish_number_words(self):
        self.assertEqual(without_numbers("más de cien años", "es"), "más de años")

    def test_words_that_only_look_like_numbers_stay(self):
        self.assertEqual(without_numbers("una casa y un libro", "es"), "una casa y un libro")
        self.assertEqual(without_numbers("我们一起去", "zh"), "我们一起去")
        self.assertEqual(without_numbers("三个人在二零一七年", "zh"), "个人在年")


class PassagesTest(unittest.TestCase):
    ROWS = [{"id": 1, "hyp": "a b"}, {"id": 2, "hyp": ""}, {"id": 3, "hyp": "c"}]
    GOLD = {1: "一。", 2: "二。", 3: "三。"}

    def test_a_window_of_one_is_the_rows_themselves(self):
        self.assertEqual([p["hyp"] for p in passages(self.ROWS, self.GOLD, 1, True)], ["a b", "", "c"])

    def test_neighbours_are_joined_so_misattributed_output_is_judged_with_its_source(self):
        first, last = passages(self.ROWS, self.GOLD, 2, True)
        self.assertEqual((first["src"], first["hyp"], first["id"]), ("一。 二。", "a b", "1+2"))
        self.assertEqual((last["src"], last["hyp"]), ("三。", "c"))

    def test_an_unspaced_target_is_joined_without_spaces(self):
        rows = [{"id": 1, "hyp": "你好"}, {"id": 2, "hyp": "世界"}]
        self.assertEqual(passages(rows, {1: "hello", 2: "world"}, 2, False)[0]["hyp"], "你好世界")


if __name__ == "__main__":
    unittest.main()
