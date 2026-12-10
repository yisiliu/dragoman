import unittest

from dragoman.la_policy import SpeechChunker


class SpeechChunkerTest(unittest.TestCase):
    def test_a_few_characters_are_held_until_there_is_enough_to_say(self):
        ch = SpeechChunker("zh", min_units=4, max_units=12)
        self.assertEqual(ch.push("不幸"), [])

    def test_text_is_released_at_punctuation_once_long_enough(self):
        ch = SpeechChunker("zh", min_units=4, max_units=12)
        ch.push("不幸的是")
        self.assertEqual(ch.push("，研究"), ["不幸的是，"])

    def test_the_rest_stays_for_the_next_unit(self):
        ch = SpeechChunker("zh", min_units=4, max_units=12)
        ch.push("不幸的是，研究")
        self.assertEqual(ch.push("交通流很难。"), ["研究交通流很难。"])

    def test_a_long_run_without_punctuation_is_released_rather_than_held(self):
        ch = SpeechChunker("zh", min_units=4, max_units=8)
        self.assertEqual(ch.push("研究交通流是困难的因为"), ["研究交通流是困难的因为"])

    def test_a_decimal_point_is_not_a_place_to_break(self):
        ch = SpeechChunker("en", min_units=3, max_units=20)
        self.assertEqual(ch.push("the marketing budget is 2."), [])
        self.assertEqual(ch.push("8 million yuan, of which"), ["the marketing budget is 2.8 million yuan,"])

    def test_a_unit_never_starts_with_punctuation(self):
        ch = SpeechChunker("zh", min_units=4, max_units=7)
        ch.push("技术发展改变了数学实践")
        self.assertEqual(ch.push("。最近，人工智能"), ["最近，人工智能"])

    def test_closing_the_sentence_releases_everything(self):
        ch = SpeechChunker("zh", min_units=4, max_units=12)
        ch.push("好的")
        self.assertEqual(ch.close(), ["好的"])

    def test_english_units_are_words_and_increments_are_joined_as_they_came(self):
        ch = SpeechChunker("en", min_units=3, max_units=10)
        ch.push("Trump and")
        self.assertEqual(ch.push(" Turkish President Erdogan, after"), ["Trump and Turkish President Erdogan,"])
        self.assertEqual(ch.close(), ["after"])


class EagerTest(unittest.TestCase):
    def test_text_waits_for_punctuation_while_the_listener_has_audio(self):
        c = SpeechChunker("zh", 4, 16, eager_units=5)
        self.assertEqual(c.push("技术的发展不断"), [])

    def test_text_goes_out_at_once_when_the_listener_would_hear_silence(self):
        c = SpeechChunker("zh", 4, 16, eager_units=5)
        self.assertEqual(c.push("技术的", starving=True), [])
        self.assertEqual(c.push("发展不断", starving=True), ["技术的发展不断"])
        self.assertEqual(c.push("改变着数学的实践方式。"), ["改变着数学的实践方式。"])

    def test_eager_release_never_cuts_a_number(self):
        c = SpeechChunker("en", 3, 12, eager_units=3)
        self.assertEqual(c.push("the budget is 2.", starving=True), [])
        self.assertEqual(c.push("8 million yuan", starving=True), ["the budget is 2.8 million yuan"])

    def test_a_unit_never_starts_with_the_pause_mark_the_eager_cut_left_behind(self):
        c = SpeechChunker("zh", 4, 16, eager_units=5)
        self.assertEqual(c.push("并提出了针对个人", starving=True), ["并提出了针对个人"])
        self.assertEqual(c.push("、机构及政府的建议。"), ["机构及政府的建议。"])

    def test_an_eager_unit_stops_at_the_pause_inside_it(self):
        c = SpeechChunker("zh", 4, 16, eager_units=4)
        self.assertEqual(c.push("方式。近期", starving=True), ["方式。"])    # not "方式。近期"
        self.assertEqual(c.push("出现的", starving=True), ["近期出现的"])
        c = SpeechChunker("en", 3, 12, eager_units=3)
        self.assertEqual(c.push("Friday. We’ll meet again next", starving=True), ["Friday."])

    def test_a_comma_too_close_to_the_start_does_not_make_a_two_character_unit(self):
        c = SpeechChunker("zh", 4, 16, eager_units=4)
        self.assertEqual(c.push("热情，又对发展的", starving=True), ["热情，又对发展的"])   # not "热情，"

    def test_off_by_default(self):
        self.assertEqual(SpeechChunker("zh", 4, 16).push("技术的发展不断", starving=True), [])


if __name__ == "__main__":
    unittest.main()
