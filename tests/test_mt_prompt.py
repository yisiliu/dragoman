import unittest

from dragoman.mt_client import HYMT_PLAIN, MtClient, join_prefill, strip_unfinished_mark, unfinished


class UnfinishedMarkTest(unittest.TestCase):
    def test_english_source_is_marked_with_an_ellipsis(self):
        self.assertEqual(unfinished("Fire rescue crews eventually", "en"), "Fire rescue crews eventually ...")

    def test_chinese_source_is_marked_with_a_chinese_ellipsis(self):
        self.assertEqual(unfinished("如果进度出现延误", "zh"), "如果进度出现延误……")

    def test_the_echoed_ellipsis_is_removed_from_the_translation(self):
        self.assertEqual(strip_unfinished_mark("消防救援人员最终……"), "消防救援人员最终")
        self.assertEqual(strip_unfinished_mark("we’ll give priority to…"), "we’ll give priority to")
        self.assertEqual(strip_unfinished_mark("we will give priority to ..."), "we will give priority to")

    def test_text_after_an_ellipsis_inside_the_translation_is_dropped(self):
        # what follows the gap was reordered around source that has not been heard yet
        self.assertEqual(strip_unfinished_mark("对数学以及……的影响的担忧"), "对数学以及")

    def test_a_translation_without_the_mark_is_untouched(self):
        self.assertEqual(strip_unfinished_mark("消防救援人员最终扑灭了大火。"), "消防救援人员最终扑灭了大火。")


class PrefillTest(unittest.TestCase):
    def test_server_that_returns_only_the_continuation(self):
        self.assertEqual(join_prefill("消防救援人员", "最终扑灭了大火"), "消防救援人员最终扑灭了大火")

    def test_server_that_echoes_the_forced_prefix(self):
        # llama.cpp b11064 returns prefix + continuation; b8230 returned the continuation only
        self.assertEqual(join_prefill("消防救援人员", "消防救援人员最终扑灭了大火"), "消防救援人员最终扑灭了大火")


class GlossaryPromptTest(unittest.TestCase):
    def ask(self, source, glossary):
        mt, seen = MtClient(style="hymt", glossary=glossary), []
        mt._stream = lambda messages, **kw: (seen.append(messages), ("x", 0, 0))[1]
        mt.translate_prefix("zh", "", "", source, "", True)
        return seen[0][0]["content"]

    def test_terms_in_the_source_go_into_the_models_terminology_template(self):
        prompt = self.ask("京多安传给福登", [("京多安", "Gundogan"), ("C罗", "Ronaldo")])
        self.assertTrue(prompt.startswith("Reference the following translations:\n京多安 translates to Gundogan\n\n"))
        self.assertNotIn("Ronaldo", prompt)
        self.assertTrue(prompt.endswith("\n\n京多安传给福登"))

    def test_acronyms_are_kept_as_they_are_unless_the_glossary_says_otherwise(self):
        mt, seen = MtClient(style="hymt", glossary=[("IMF", "国际货币基金组织")]), []
        mt._stream = lambda messages, **kw: (seen.append(messages), ("x", 0, 0))[1]
        mt.translate_prefix("en", "", "", "He left MIT for the IMF", "", True)
        self.assertTrue(seen[0][0]["content"].startswith(
            "Reference the following translations:\nIMF translates to 国际货币基金组织\nMIT translates to MIT\n\n"))

    def test_without_a_term_in_the_source_the_prompt_is_the_plain_one(self):
        self.assertEqual(self.ask("今天天气很好", [("京多安", "Gundogan")]),
                         HYMT_PLAIN.format(lang="English", src="今天天气很好"))


if __name__ == "__main__":
    unittest.main()
