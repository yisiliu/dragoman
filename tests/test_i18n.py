import os
import unittest
from unittest import mock

from dragoman.i18n import lang, t


def env(**kw):
    clean = {k: v for k, v in os.environ.items() if k not in ("DRAGOMAN_LANG", "LC_ALL", "LC_MESSAGES", "LANG")}
    return mock.patch.dict(os.environ, dict(clean, **kw), clear=True)


class LangTest(unittest.TestCase):
    def test_the_variable_decides(self):
        with env(DRAGOMAN_LANG="en", LANG="zh_CN.UTF-8"):
            self.assertEqual(t("就绪", "Ready"), "Ready")
        with env(DRAGOMAN_LANG="zh", LANG="en_US.UTF-8"):
            self.assertEqual(t("就绪", "Ready"), "就绪")

    def test_without_it_a_chinese_locale_gets_chinese_and_any_other_english(self):
        with env(LANG="zh_CN.UTF-8"):
            self.assertEqual(lang(), "zh")
        with env(LANG="es_ES.UTF-8"):
            self.assertEqual(lang(), "en")
        with env(LC_ALL="zh_TW.UTF-8", LANG="en_US.UTF-8"):
            self.assertEqual(lang(), "zh")

    def test_no_locale_at_all_is_english(self):
        with env():
            self.assertEqual(lang(), "en")

    def test_the_help_of_every_subcommand_exists_in_both_languages(self):
        from dragoman.cli import build_parser
        for code, word in (("zh", "示例"), ("en", "Examples")):
            with env(DRAGOMAN_LANG=code):
                parser = build_parser()
                subs = next(a for a in parser._actions if hasattr(a, "choices") and a.choices).choices
                for name, sub in subs.items():
                    self.assertIn(word, sub.format_help(), name)

    def test_english_help_has_no_chinese_left_in_it(self):
        import re
        from dragoman.cli import build_parser
        with env(DRAGOMAN_LANG="en"):
            parser = build_parser()
            subs = next(a for a in parser._actions if hasattr(a, "choices") and a.choices).choices
            for text in [parser.format_help()] + [s.format_help() for s in subs.values()]:
                self.assertIsNone(re.search(r"[一-鿿]", text), text[:200])

    def test_english_check_has_no_chinese_left_in_it(self):
        import re
        from dragoman.cli import check_items
        with env(DRAGOMAN_LANG="en"):
            for name, _, hint in check_items(exists=lambda p: False, which=lambda n: None, has=lambda m: None):
                self.assertIsNone(re.search(r"[一-鿿]", name + hint), name)


if __name__ == "__main__":
    unittest.main()
