import unittest

from dragoman.langs import Pair, choices, pair, spaced, tag


class PairTest(unittest.TestCase):
    def test_a_source_named_alone_means_one_of_the_two_original_directions(self):
        self.assertEqual(pair("en"), Pair("en", "zh"))
        self.assertEqual(pair("zh"), Pair("zh", "en"))

    def test_source_and_target_are_written_with_a_hyphen(self):
        self.assertEqual(pair("zh-en"), ("zh", "en"))
        self.assertEqual(str(pair("en-zh")), "en-zh")

    def test_a_pair_or_a_tuple_passes_through(self):
        self.assertEqual(pair(pair("en")), ("en", "zh"))
        self.assertEqual(pair(("zh", "en")).target, "en")

    def test_the_target_can_be_given_separately(self):
        self.assertEqual(pair("en", "zh"), ("en", "zh"))
        with self.assertRaises(ValueError):
            pair(("en", "zh"), "en")

    def test_a_direction_that_was_not_built_is_an_error_naming_the_ones_that_were(self):
        with self.assertRaisesRegex(ValueError, "en-zh"):
            pair("en-xx")
        with self.assertRaisesRegex(ValueError, "'xx'"):
            pair("xx")
        with self.assertRaises(ValueError):
            pair("en-en")

    def test_choices_lists_every_accepted_spelling(self):
        for c in choices():
            pair(c)
        self.assertIn("en", choices())
        self.assertIn("zh-en", choices())

    def test_the_original_pairs_keep_their_short_tag_so_recorded_data_still_matches(self):
        self.assertEqual(tag("en-zh"), "en")
        self.assertEqual(tag(("zh", "en")), "zh")

    def test_spaced(self):
        self.assertTrue(spaced("en"))
        self.assertFalse(spaced("zh"))


class EveryPairIsConfiguredTest(unittest.TestCase):
    def test_each_pair_has_a_product_config_a_recognizer_and_a_policy(self):
        from dragoman.config import LIVE_ASR, product
        from dragoman.la_policy import LocalAgreement
        from dragoman.langs import PAIRS
        from dragoman.profiles import profile
        for src, tgt in PAIRS:
            d = f"{src}-{tgt}"
            cfg = product(d)
            self.assertEqual(profile("live", d)["asr_dir"], LIVE_ASR[src], d)
            self.assertEqual(len(cfg["speak_eager"]), 2, d)
            LocalAgreement(lambda *_: "", pair(d), cfg["holdback"])


if __name__ == "__main__":
    unittest.main()
