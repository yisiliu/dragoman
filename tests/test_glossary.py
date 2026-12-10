import os
import tempfile
import unittest

from dragoman.glossary import acronyms, count, hotwords, load, present

VOCAB = {"▁B", "ER", "T", "▁BE", "R", "▁multi", "ling", "ual", "▁京", "▁多", "▁安", "▁C", "O", "P", "▁罗", "E"}


class GlossaryTest(unittest.TestCase):
    def test_load_reads_pairs_and_skips_blanks_and_comments(self):
        with tempfile.NamedTemporaryFile("w", suffix=".tsv", delete=False, encoding="utf-8") as f:
            f.write("# football\n京多安\tGundogan\n\nC罗\tRonaldo\nKinyaBERT\n")
        try:
            self.assertEqual(load(f.name), [("京多安", "Gundogan"), ("C罗", "Ronaldo"), ("KinyaBERT", "")])
        finally:
            os.unlink(f.name)

    def test_english_terms_match_whole_words_whatever_the_case(self):
        self.assertEqual(count("BERT", "we use Bert, and bert-base; not KinyaBERT.", "en"), 2)
        self.assertEqual(count("named entity recognition", "Named Entity Recognition is", "en"), 1)

    def test_chinese_terms_match_as_substrings_across_spaces(self):
        self.assertEqual(count("京多安", "传给京多 安，京多安射门", "zh"), 2)

    def test_present_keeps_only_terms_that_have_a_target_and_occur(self):
        terms = [("京多安", "Gundogan"), ("C罗", "Ronaldo"), ("福登", "")]
        self.assertEqual(present(terms, "京多安传给福登", "zh"), [("京多安", "Gundogan")])

    def test_present_prefers_the_longer_term_over_one_inside_it(self):
        terms = [("BERT", "BERT"), ("multilingual BERT", "多语言BERT")]
        self.assertEqual(present(terms, "a multilingual BERT model", "en"), [("multilingual BERT", "多语言BERT")])
        self.assertEqual(len(present(terms, "multilingual BERT beats BERT", "en")), 2)

    def test_hotwords_are_spelled_in_the_recognizers_pieces(self):
        self.assertEqual(hotwords([("京多安", "Gundogan")], VOCAB), ["▁京 ▁多 ▁安"])
        self.assertEqual(hotwords([("C罗", "Ronaldo")], VOCAB), ["▁C ▁罗"])
        self.assertEqual(hotwords([("京·多（安）", "")], VOCAB), ["▁京 ▁多 ▁安"])

    def test_a_word_with_several_spellings_gets_them_all_fewest_pieces_first(self):
        self.assertEqual(hotwords([("BERT", "")], VOCAB), ["▁B ER T", "▁BE R T", "▁B E R T"])

    def test_multi_word_terms_and_unspellable_ones(self):
        self.assertEqual(hotwords([("multilingual BERT", "")], VOCAB, per_word=1), ["▁multi ling ual ▁B ER T"])
        self.assertEqual(hotwords([("Zürich", "")], VOCAB), [])

    def test_a_single_common_piece_is_not_a_hotword(self):
        self.assertEqual(hotwords([("B", "")], VOCAB), [])


class AcronymTest(unittest.TestCase):
    def test_letter_names_are_found_once_each_in_order(self):
        self.assertEqual(acronyms("She left IBM for NASA, then IBM again; GPT-4 and AT&T too."),
                         ["IBM", "NASA", "GPT", "AT&T"])

    def test_states_clock_words_and_roman_numerals_are_not_names_to_keep(self):
        self.assertEqual(acronyms("The US and the EU met at 3 PM in the UK. World War II. OK, TV."), [])

    def test_ordinary_words_and_single_letters_are_left_alone(self):
        self.assertEqual(acronyms("I saw A Tale of Two Cities, Mr. X said."), [])

    def test_a_shouted_sentence_is_not_a_list_of_acronyms(self):
        self.assertEqual(acronyms("BREAKING NEWS FROM THE CAPITAL"), [])

    def test_latin_letters_inside_chinese(self):
        self.assertEqual(acronyms("他在IBM公司做AI研究"), ["IBM", "AI"])


if __name__ == "__main__":
    unittest.main()
