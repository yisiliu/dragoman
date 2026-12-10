import os
import unittest

os.environ["DRAGOMAN_LANG"] = "zh"   # the names below are the Chinese ones
from unittest import mock

from dragoman import setup_models as sm
from dragoman.cli import build_parser, check_items, missing_required
from dragoman.config import MODELS, MT_MODEL, TTS_MODEL, TTS_MODEL_PRESET


class ManifestTest(unittest.TestCase):
    def test_default_set_covers_every_model_path_check_requires(self):
        have = {os.path.join(MODELS, rel) for it in sm.select(dev=False) for rel in it.provides}

        def exists(p):
            return p in have or any(h.startswith(p + "/") for h in have) or not p.startswith(MODELS)

        missing = [n for n, ok, _ in check_items(exists=exists, which=lambda n: n, has=lambda m: object()) if not ok]
        self.assertEqual(missing, ["实时 ASR·es Nemotron-3.5-560ms（西班牙语才需要，可选）", "TTS 预置音色（生成 fixtures 用，可选）"])
        self.assertEqual(missing_required([(n, False, "") for n in missing]), [])

    def test_a_language_adds_its_recognizer_where_the_config_expects_it(self):
        from dragoman.config import LIVE_ASR
        extra = [it for it in sm.select(dev=False, langs=("es",)) if it not in sm.select(dev=False)]
        self.assertEqual([it.key for it in extra], ["asr-multi"])
        self.assertTrue(os.path.join(MODELS, extra[0].provides[0]).startswith(LIVE_ASR["es"] + "/"))
        self.assertEqual(os.path.join(MODELS, extra[0].unpack, extra[0].rename[1]), LIVE_ASR["es"])

    def test_paths_match_the_config(self):
        paths = {os.path.join(MODELS, rel) for it in sm.select(dev=True) for rel in it.provides}
        self.assertIn(MT_MODEL, paths)
        self.assertIn(TTS_MODEL + "/model.safetensors", paths)
        self.assertIn(TTS_MODEL_PRESET + "/model.safetensors", paths)
        self.assertIn(MODELS + "/tools/llama-b11064/llama-server", paths)

    def test_dev_adds_only_the_preset_voice_model(self):
        extra = {it.key for it in sm.select(dev=True)} - {it.key for it in sm.select(dev=False)}
        self.assertEqual(extra, {"tts-cv"})

    def test_huggingface_urls_are_pinned_to_a_commit(self):
        for it in sm.ITEMS:
            for url, _, _ in it.files:
                if "/resolve/" in url:
                    self.assertRegex(url, r"/resolve/[0-9a-f]{40}/", url)

    def test_x_asr_files_land_flat_in_the_asr_folder(self):
        it = next(i for i in sm.ITEMS if i.key == "asr-zh")
        self.assertIn("asr/x-asr-480ms/encoder-480ms.onnx", [rel for _, rel, _ in it.files])


class PendingTest(unittest.TestCase):
    def setUp(self):
        self.it = sm.Item("x", "X", files=[("u/a", "d/a", 10), ("u/b", "d/b", 20)])

    def test_a_file_that_exists_is_never_fetched_again(self):
        self.assertEqual(sm.pending([self.it], "/m", {"/m/d/a"}.__contains__), [("u/b", "/m/d/b", 20)])

    def test_a_partial_download_does_not_count_as_the_file(self):
        self.assertEqual(len(sm.pending([self.it], "/m", {"/m/d/a.part", "/m/d/b"}.__contains__)), 1)

    def test_an_archive_that_was_fetched_but_not_unpacked_still_needs_unpacking(self):
        it = sm.Item("t", "T", files=[("u/t.tgz", "tools/t.tgz", 5)], unpack="tools", provides=("tools/t/bin",))
        have = {"/m/tools/t.tgz"}
        self.assertEqual(sm.pending([it], "/m", exists=have.__contains__), [])
        self.assertTrue(sm.to_unpack(it, "/m", exists=have.__contains__))
        self.assertFalse(sm.to_unpack(it, "/m", exists={"/m/tools/t/bin"}.__contains__))

    def test_an_unpacked_archive_is_not_fetched_again(self):
        it = sm.Item("t", "T", files=[("u/t.tgz", "tools/t.tgz", 5)], unpack="tools", provides=("tools/t/bin",))
        self.assertEqual(sm.pending([it], "/m", {"/m/tools/t/bin"}.__contains__), [])
        self.assertEqual(sm.pending([it], "/m", set().__contains__), [("u/t.tgz", "/m/tools/t.tgz", 5)])


class CheckOptionalTest(unittest.TestCase):
    def test_the_fixture_only_model_does_not_count_as_missing(self):
        items = check_items(exists=lambda p: p != TTS_MODEL_PRESET, which=lambda n: n, has=lambda m: object())
        self.assertEqual(missing_required(items), [])

    def test_a_missing_translation_model_counts(self):
        items = check_items(exists=lambda p: p != MT_MODEL, which=lambda n: n, has=lambda m: object())
        self.assertEqual(missing_required(items), ["翻译模型 Hy-MT2-30B-A3B"])


    def test_llama_installed_after_the_config_was_imported_is_seen(self):
        # config.LLAMA_SERVER is resolved at import; setup installs the build afterwards
        with mock.patch("dragoman.config.LLAMA_SERVER", "llama-server"):
            items = dict((n, ok) for n, ok, _ in check_items(exists=lambda p: True, which=lambda n: n, has=lambda m: object()))
        self.assertTrue(items["llama.cpp ≥ b11064"])
        items = dict((n, ok) for n, ok, _ in check_items(exists=lambda p: "llama-b11064" not in p, which=lambda n: n, has=lambda m: object()))
        self.assertFalse(items["llama.cpp ≥ b11064"])


class ParserTest(unittest.TestCase):
    def test_setup_flags(self):
        a = build_parser().parse_args(["setup"])
        self.assertEqual((a.cmd, a.dev, a.list), ("setup", False, False))


if __name__ == "__main__":
    unittest.main()
