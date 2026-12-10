import unittest

from dragoman.align import Placement, schedule, sentence_times, srt


class SentenceTimesTest(unittest.TestCase):
    def test_sentences_split_the_utterance_time_in_proportion_to_their_length(self):
        # utterance 0-10s, two sentences of 30 and 10 characters
        out = sentence_times(0.0, 10.0, ["a" * 30, "b" * 10])
        self.assertEqual([(round(a, 2), round(b, 2)) for a, b, _ in out], [(0.0, 7.5), (7.5, 10.0)])

    def test_single_sentence_takes_the_whole_utterance(self):
        self.assertEqual(sentence_times(2.0, 5.0, ["x"]), [(2.0, 5.0, "x")])


class ScheduleTest(unittest.TestCase):
    def test_translation_that_fits_starts_with_its_source(self):
        out = schedule([(0.0, 4.0, 3.0), (5.0, 8.0, 2.0)], max_speed=1.3)
        self.assertEqual(out, [Placement(0.0, 3.0, 1.0), Placement(5.0, 2.0, 1.0)])

    def test_translation_too_long_for_its_slot_is_sped_up_within_the_limit(self):
        # slot = until the next source start (5.0) minus the gap: 4.8s available, 6.0s of speech
        out = schedule([(0.0, 4.0, 6.0), (5.0, 8.0, 2.0)], max_speed=1.3, gap=0.2)
        self.assertEqual(out[0].start, 0.0)
        self.assertAlmostEqual(out[0].speed, 1.25)
        self.assertAlmostEqual(out[0].duration, 4.8)

    def test_speed_is_capped_and_the_rest_pushes_later_segments(self):
        out = schedule([(0.0, 4.0, 8.0), (5.0, 8.0, 2.0)], max_speed=1.3, gap=0.2)
        self.assertAlmostEqual(out[0].speed, 1.3)
        self.assertAlmostEqual(out[0].duration, 8.0 / 1.3)
        self.assertAlmostEqual(out[1].start, 8.0 / 1.3 + 0.2)  # pushed, never overlapping

    def test_a_pushed_segment_may_recover_by_starting_at_its_own_source_time(self):
        out = schedule([(0.0, 4.0, 8.0), (5.0, 8.0, 1.0), (20.0, 22.0, 1.0)], max_speed=1.3, gap=0.2)
        self.assertEqual(out[2].start, 20.0)

    def test_last_segment_has_no_slot_limit(self):
        out = schedule([(0.0, 4.0, 9.0)], max_speed=1.3)
        self.assertEqual(out, [Placement(0.0, 9.0, 1.0)])

    def test_zero_length_audio_is_skipped_in_place(self):
        out = schedule([(0.0, 4.0, 0.0), (5.0, 8.0, 2.0)], max_speed=1.3)
        self.assertEqual(out[0], Placement(0.0, 0.0, 1.0))
        self.assertEqual(out[1].start, 5.0)


class SrtTest(unittest.TestCase):
    def test_srt_blocks_are_numbered_with_comma_milliseconds(self):
        text = srt([(0.0, 1.5, "Hello."), (61.25, 63.0, "World")])
        self.assertEqual(text, "1\n00:00:00,000 --> 00:00:01,500\nHello.\n\n2\n00:01:01,250 --> 00:01:03,000\nWorld\n")




from dragoman.align import split_long, times_from_partials


class TimesFromPartialsTest(unittest.TestCase):
    PARTIALS = [(1.0, "Fire"), (1.5, "Fire rescue"), (2.0, "Fire rescue crews"), (3.0, "Fire rescue crews eventually doused"),
                (4.0, "Fire rescue crews eventually doused the fire."), (4.5, "Fire rescue crews eventually doused the fire. Six"),
                (5.5, "Fire rescue crews eventually doused the fire. Six hostages were")]

    def test_a_sentence_starts_when_its_first_words_appeared_and_ends_when_its_last_did(self):
        out = times_from_partials(self.PARTIALS, ["Fire rescue crews eventually doused the fire.", "Six hostages were"], lag=0.5)
        self.assertEqual([(round(a, 2), round(b, 2)) for a, b, _ in out], [(0.5, 3.5), (4.0, 5.0)])

    def test_sentence_text_not_in_the_partials_falls_back_to_the_utterance_span(self):
        out = times_from_partials(self.PARTIALS, ["Totally different text"], lag=0.5, span=(0.0, 6.0))
        self.assertEqual(out, [(0.0, 6.0, "Totally different text")])


class SplitLongTest(unittest.TestCase):
    def test_short_sentences_are_left_alone(self):
        self.assertEqual(split_long([(0.0, 5.0, "Short one, with a comma.")], max_sec=8), [(0.0, 5.0, "Short one, with a comma.")])

    def test_long_sentences_are_cut_at_clause_punctuation_and_timed_in_proportion(self):
        out = split_long([(0.0, 20.0, "aaaa aaaa, bbbb bbbb; cccc cccc")], max_sec=8)
        self.assertEqual([t for _, _, t in out], ["aaaa aaaa,", "bbbb bbbb;", "cccc cccc"])
        self.assertEqual(out[0][0], 0.0)
        self.assertEqual(out[-1][1], 20.0)

    def test_chinese_commas_count_too(self):
        out = split_long([(0.0, 12.0, "各位同事下午好，今天我们讨论一下新产品发布的整体方案，包括时间节点")], max_sec=8, min_sec=0)
        self.assertEqual([t for _, _, t in out], ["各位同事下午好，", "今天我们讨论一下新产品发布的整体方案，", "包括时间节点"])


class SplitLongMinTest(unittest.TestCase):
    def test_parts_shorter_than_min_sec_are_merged_into_their_neighbour(self):
        # 12s sentence, four clauses; the last three are tiny and merge together
        out = split_long([(0.0, 12.0, "This declaration provides recommendations for individuals, institutions, government, and industry.")],
                         max_sec=8, min_sec=2.5)
        self.assertEqual([t for _, _, t in out],
                         ["This declaration provides recommendations for individuals,", "institutions, government, and industry."])

    def test_tiny_parts_are_grouped_until_each_group_is_long_enough(self):
        out = split_long([(0.0, 9.0, "aa, bb, cc, dd, ee, ff")], max_sec=8, min_sec=2.5)
        self.assertEqual([t for _, _, t in out], ["aa, bb,", "cc, dd,", "ee, ff"])  # each group >= 2.5s

    def test_chinese_parts_are_joined_without_a_space(self):
        out = split_long([(0.0, 12.0, "各位同事下午好，今天我们讨论一下新产品发布的整体方案，包括时间节点")], max_sec=8, min_sec=2.5)
        self.assertEqual([t for _, _, t in out], ["各位同事下午好，", "今天我们讨论一下新产品发布的整体方案，包括时间节点"])


class FallbackChainingTest(unittest.TestCase):
    def test_a_sentence_missing_from_the_partials_starts_where_the_previous_one_ended(self):
        partials = [(1.0, "First"), (2.0, "First sentence."), (3.0, "First sentence. Zzz")]
        out = times_from_partials(partials, ["First sentence.", "Second sentence here"], lag=0.5, span=(0.0, 6.0))
        self.assertEqual(out[1][0], out[0][1])
        self.assertEqual(out[1][1], 6.0)


if __name__ == "__main__":
    unittest.main()
