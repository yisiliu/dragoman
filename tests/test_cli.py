import os
import unittest

os.environ["DRAGOMAN_LANG"] = "zh"   # the names below are the Chinese ones

from dragoman.cli import build_parser, check_items, check_report, needed_by


class ParserTest(unittest.TestCase):
    def test_live_defaults(self):
        a = build_parser().parse_args(["live", "--direction", "en"])
        self.assertEqual((a.cmd, a.direction, a.layout), ("live", "en", "dual"))

    def test_file_requires_input_and_direction(self):
        a = build_parser().parse_args(["file", "talk.m4a", "--direction", "zh"])
        self.assertEqual((a.cmd, a.audio, a.direction, a.layout, a.max_speed), ("file", "talk.m4a", "zh", "stereo", 1.3))
        self.assertIsNone(a.out)

    def test_live_and_serve_take_a_voice_mode(self):
        for argv in (["live", "--direction", "en"], ["serve"]):
            self.assertEqual(build_parser().parse_args(argv + ["--voices", "speaker"]).voices, "speaker")
            self.assertIsNone(build_parser().parse_args(argv).voices)

    def test_every_mode_takes_a_glossary(self):
        for argv in (["live", "--direction", "en"], ["file", "a.wav", "--direction", "en"], ["serve"]):
            self.assertEqual(build_parser().parse_args(argv + ["--glossary", "g.tsv"]).glossary, "g.tsv")
            self.assertIsNone(build_parser().parse_args(argv).glossary)

    def test_broadcast_is_open_to_the_lan_and_waits_for_a_client_without_a_device(self):
        a = build_parser().parse_args(["broadcast", "--direction", "en"])
        self.assertEqual((a.host, a.port, a.input_device, a.list_devices), ("0.0.0.0", 8770, None, False))

    def test_serve_defaults_to_localhost(self):
        a = build_parser().parse_args(["serve"])
        self.assertEqual((a.host, a.port), ("127.0.0.1", 8765))

    def test_every_subcommand_has_examples_in_its_help(self):
        p = build_parser()
        for sub in p._subparsers._group_actions[0].choices.values():
            self.assertIn("示例", sub.format_help())


class CheckTest(unittest.TestCase):
    def test_check_reports_each_required_path_with_a_verdict(self):
        items = check_items(exists=lambda p: "r2t2" not in p, has=lambda m: None if m == "av" else object())
        names = {name for name, ok, _ in items}
        self.assertIn("翻译模型 Hy-MT2-30B-A3B", names)
        self.assertFalse(dict((n, ok) for n, ok, _ in items)["离线 ASR R2T2（dragoman file 用）"])
        self.assertFalse(dict((n, ok) for n, ok, _ in items)["Python 包 av（dragoman file 用）"])

    def test_check_reports_a_missing_python_package(self):
        items = dict((n, ok) for n, ok, _ in check_items(has=lambda m: None if m == "sherpa_onnx" else object()))
        self.assertFalse(items["Python 包 sherpa_onnx"])
        self.assertTrue(items["Python 包 numpy"])

    def test_check_hints_say_where_each_model_goes(self):
        hints = [h for n, ok, h in check_items(exists=lambda p: False) if "ASR" in n or "VAD" in n or "CAM++" in n or "llama" in n]
        from dragoman.config import MODELS
        self.assertTrue(hints and all(MODELS in h for h in hints), hints)


class CheckReportTest(unittest.TestCase):
    def setUp(self):
        self.all = check_items(exists=lambda p: True, which=lambda n: n, has=lambda m: object())

    def test_what_only_file_mode_uses_is_marked_file(self):
        marks = {n: needed_by(n) for n, _, _ in self.all}
        self.assertEqual(marks["Python 包 av（dragoman file 用）"], "file")
        self.assertNotIn("ffmpeg", marks)
        self.assertEqual([m for n, m in marks.items() if "R2T2" in n], ["file"])

    def test_optional_items_are_marked_optional_and_websockets_is_needed_live(self):
        marks = {n: needed_by(n) for n, _, _ in self.all}
        self.assertEqual(sorted(m for n, m in marks.items() if "可选" in n or "optional" in n), ["optional", "optional"])
        self.assertEqual([m for n, m in marks.items() if "websockets" in n], ["live"])

    def test_live_is_ready_without_what_only_files_need(self):
        items = check_items(exists=lambda p: "r2t2" not in p, has=lambda m: None if m == "av" else object())
        report = check_report(items, "start")
        self.assertTrue(report["live_ready"])
        self.assertFalse(report["file_ready"])
        self.assertEqual(report["mt"], "start")
        self.assertEqual(set(report["items"][0]), {"name", "ok", "hint", "needs"})

    def test_files_are_ready_when_live_is_and_their_own_two_items_are(self):
        self.assertTrue(check_report(self.all, "start")["file_ready"])
        no_vad = check_items(exists=lambda p: "vad" not in p, has=lambda m: object())
        self.assertFalse(check_report(no_vad, "start")["file_ready"])

    def test_live_is_not_ready_without_a_model_or_with_a_foreign_server_on_the_port(self):
        from dragoman.config import MT_MODEL
        items = check_items(exists=lambda p: p != MT_MODEL, which=lambda n: n, has=lambda m: object())
        self.assertFalse(check_report(items, "start")["live_ready"])
        self.assertFalse(check_report(self.all, "wrong")["live_ready"])


if __name__ == "__main__":
    unittest.main()
