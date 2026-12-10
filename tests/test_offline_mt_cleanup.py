import unittest

from dragoman.offline import pick_one_alternative


class PickOneAlternativeTest(unittest.TestCase):
    def test_slash_separated_alternatives_keep_the_first(self):
        self.assertEqual(pick_one_alternative("对这些快速变化漠不关心/毫无察觉"), "对这些快速变化漠不关心")
        self.assertEqual(pick_one_alternative("快速发展的势头带来的威慑感/让人感到压力的巨大发展速度"), "快速发展的势头带来的威慑感")

    def test_real_slashes_are_kept(self):
        self.assertEqual(pick_one_alternative("速度为 3/4 英寸"), "速度为 3/4 英寸")
        self.assertEqual(pick_one_alternative("A/B testing is common"), "A/B testing is common")
