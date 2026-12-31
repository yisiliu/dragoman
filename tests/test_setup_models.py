import contextlib
import io
import json
import os
import tempfile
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

    def test_the_small_set_is_what_the_small_config_asks_for(self):
        """In a child process: config reads DRAGOMAN_SIZE when it is imported."""
        import subprocess
        import sys
        code = ("import os\nfrom dragoman import config as c, setup_models as sm\nfrom dragoman.cli import check_items\n"
                "have = {os.path.join(c.MODELS, rel) for it in sm.select(dev=False) for rel in it.provides}\n"
                "seen = lambda p: not p.startswith(c.MODELS) or any(h == p or h.startswith(p + '/') for h in have)\n"
                "print([h for n, ok, h in check_items(exists=seen, which=str, has=lambda m: 1) if not ok and '可选' not in n])\n"
                "print(os.path.basename(c.MT_MODEL), os.path.basename(c.TTS_MODEL), c.MT_MODEL in have)")
        out = subprocess.run([sys.executable, "-c", code], env=dict(os.environ, DRAGOMAN_SIZE="small"), capture_output=True, text=True)
        self.assertEqual(out.stdout.splitlines(), ["[]", "Hy-MT2-7B-Q4_K_M.gguf tts-0.6b True"], out.stderr)
        self.assertLess(sum(size for it in sm.select(False, small=True) for _, _, size in it.files), 12.5e9)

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


class NeedTest(unittest.TestCase):
    def test_what_a_download_already_holds_is_not_needed_again(self):
        it = sm.Item("x", ("x", "x"), [("http://h/a", "a.bin", 100), ("http://h/b", "b.bin", 50)])
        with tempfile.TemporaryDirectory() as root:
            self.assertEqual(sm.need([it], root), 150)
            with open(os.path.join(root, "a.bin.part"), "wb") as f:
                f.write(b"x" * 60)
            self.assertEqual(sm.need([it], root), 90)
            os.rename(os.path.join(root, "a.bin.part"), os.path.join(root, "a.bin"))
            self.assertEqual(sm.need([it], root), 50)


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


class EventsTest(unittest.TestCase):
    def setUp(self):
        self.it = sm.Item("x", ("甲", "X"), files=[("u/a", "d/a", 10), ("u/b", "d/b", 20)])

    def run_with(self, fetch):
        got = []
        with tempfile.TemporaryDirectory() as root, mock.patch.object(sm, "select", return_value=[self.it]), \
                mock.patch.object(sm, "fetch", fetch):
            sm.run(root, log=lambda *a: None, events=got.append)
        return got

    def test_a_run_reports_its_plan_each_file_and_the_end(self):
        def fetch(url, path, size, tries=8, log=print, progress=None, retry=None):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(b"0" * size)
            progress(size)

        got = self.run_with(fetch)
        self.assertEqual([e["kind"] for e in got], ["plan", "progress", "progress", "done"])
        self.assertEqual(got[0], {"kind": "plan", "files": 2, "bytes": 30})
        self.assertEqual(got[1], {"kind": "progress", "path": "d/a", "done": 10, "size": 10, "total_done": 10})
        self.assertEqual(got[2]["total_done"], 30)

    def test_an_interruption_is_reported_with_its_file(self):
        def fetch(url, path, size, tries=8, log=print, progress=None, retry=None):
            retry("timed out")
            raise sm.Failed("download failed", path)

        with self.assertRaises(sm.Failed) as failed:
            self.run_with(fetch)
        self.assertTrue(failed.exception.path.endswith("d/a"))

    def test_without_events_nothing_changes(self):
        seen = []

        def fetch(url, path, size, tries=8, log=print, progress=None, retry=None):
            seen.append((progress, retry))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(b"0" * size)

        with tempfile.TemporaryDirectory() as root, mock.patch.object(sm, "select", return_value=[self.it]), \
                mock.patch.object(sm, "fetch", fetch):
            sm.run(root, log=lambda *a: None)
        self.assertEqual(seen, [(None, None), (None, None)])


class SetupJsonTest(unittest.TestCase):
    def call(self, run):
        from dragoman.cli import cmd_setup
        out = io.StringIO()
        args = build_parser().parse_args(["setup", "--json"])
        with mock.patch.object(sm, "run", run), contextlib.redirect_stdout(out):
            code = cmd_setup(args)
        return code, [json.loads(line) for line in out.getvalue().splitlines()]

    def test_stdout_is_json_lines_only_and_check_does_not_follow(self):
        def run(root, dev=False, log=print, langs=(), events=None):
            log("text that must not reach stdout")
            events({"kind": "plan", "files": 0, "bytes": 0})
            events({"kind": "done"})

        code, lines = self.call(run)
        self.assertEqual((code, [e["kind"] for e in lines]), (0, ["plan", "done"]))

    def test_a_failure_is_one_failed_line_and_a_non_zero_exit(self):
        def run(root, dev=False, log=print, langs=(), events=None):
            raise sm.Failed("磁盘空间不够", "")

        code, lines = self.call(run)
        self.assertEqual((code, lines), (1, [{"kind": "failed", "path": "", "reason": "磁盘空间不够"}]))

    def test_the_file_a_failure_names_is_relative_like_every_other_path(self):
        def run(root, dev=False, log=print, langs=(), events=None):
            raise sm.Failed("download failed", os.path.join(MODELS, "d", "a"))

        self.assertEqual(self.call(run)[1][0]["path"], "d/a")

    def test_a_broken_archive_or_a_full_disk_is_a_failed_line_too(self):
        def run(root, dev=False, log=print, langs=(), events=None):
            raise OSError("No space left on device")

        code, lines = self.call(run)
        self.assertEqual((code, lines[0]["kind"], lines[0]["reason"]), (1, "failed", "No space left on device"))


if __name__ == "__main__":
    unittest.main()
