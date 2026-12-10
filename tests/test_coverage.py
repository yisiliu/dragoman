import unittest

import benchpath  # noqa: F401
from metrics import coverage


class CoverageTest(unittest.TestCase):
    def test_one_missing_character_does_not_void_everything_after_it(self):
        ref = "其中百分之六十用于线上渠道，剩下的部分用于线下活动。"
        got = ["其中百六十用于线上渠道", "剩下的部分用于线下活动"]
        self.assertGreater(coverage(ref, got), 0.85)

    def test_identical_text_is_fully_covered(self):
        self.assertEqual(coverage("Good afternoon, everyone.", ["good afternoon everyone"]), 1.0)

    def test_unrelated_text_is_not_covered(self):
        self.assertLess(coverage("今天的天气很好", ["ABCDEFG"]), 0.1)


if __name__ == "__main__":
    unittest.main()
