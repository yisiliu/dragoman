import io
import json
import os
import tempfile
import types
import unittest
from collections import namedtuple

import numpy as np

from dragoman import filejob
from dragoman.media import MediaError, decode
from dragoman.offline import InterpretError

Placement = namedtuple("Placement", "start duration speed")


def tone(seconds, sr):
    return (0.3 * np.sin(2 * np.pi * 440 * np.arange(int(seconds * sr)) / sr)).astype(np.float32)


def fake_result():
    return dict(sentences=[(0.5, 1.5, "hello."), (2.0, 3.0, "bye.")], translations=["你好。", "再见。"],
                placements=[Placement(0.5, 1.0, 1.0), Placement(2.0, 0.8, 1.25)],
                track=np.concatenate([np.zeros(12000, np.float32), tone(1.0, 24000), np.zeros(60000, np.float32)]),
                cues=[(0.5, 1.5, "你好。"), (2.0, 2.8, "再见。")], silent=[1], timings={"transcribe": 1.0})


class JobTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        with open(os.path.join(self.dir, "job.json"), "w", encoding="utf-8") as f:
            json.dump({"name": "讲话 talk.mp4", "direction": "en"}, f)

    def run_job(self, interpret, decode=lambda path, sr: tone(4.0, 16000)):
        out = io.StringIO()
        code = filejob.run(types.SimpleNamespace(job=self.dir, max_speed=1.3), interpret=interpret,
                           decode=decode, out=out, watch_stdin=False)
        return code, [json.loads(line) for line in out.getvalue().splitlines()]

    def test_a_finished_job_has_every_output_and_says_ok_last(self):
        def interpret(x, direction, progress=None, saved=None, **kw):
            self.assertEqual(direction, "en")
            self.assertFalse(kw["ensure_mt"])
            progress("translate", 2, 2, "再见。")
            return fake_result()
        code, lines = self.run_job(interpret)
        self.assertEqual(code, 0)
        self.assertEqual(lines[-1], {"ok": True, "sentences": 2, "seconds": 4.0, "silent": 1})
        self.assertIn({"stage": "translate", "done": 2, "total": 2, "text": "再见。"}, lines)
        for name in filejob.OUTPUTS:
            self.assertTrue(os.path.exists(os.path.join(self.dir, name)), name)
        self.assertFalse([n for n in os.listdir(self.dir) if n.endswith(".part")])
        with open(os.path.join(self.dir, "meta.json"), encoding="utf-8") as f:
            meta = json.load(f)
        self.assertEqual(meta["name"], "讲话 talk.mp4")
        self.assertEqual((meta["direction"], meta["target"], meta["version"]), ("en", "zh", 1))
        self.assertEqual(meta["sentences"][1], {"a": 2.0, "b": 3.0, "src": "bye.", "start": 2.0, "end": 2.8,
                                                "text": "再见。", "speed": 1.25})
        self.assertEqual(meta["silent"], [1])
        self.assertAlmostEqual(len(decode(os.path.join(self.dir, "interp.m4a"), 24000)) / 24000, 4.0, delta=0.1)
        self.assertAlmostEqual(len(decode(os.path.join(self.dir, "source.m4a"), 16000)) / 16000, 4.0, delta=0.1)
        with open(os.path.join(self.dir, "interp.srt"), encoding="utf-8") as f:
            self.assertIn("你好。", f.read())

    def test_the_terms_kept_with_the_job_reach_the_recognizer_and_the_translator(self):
        from dragoman import jobs
        jobs.seal(self.dir, {"name": "talk.mp4", "direction": "en", "glossary": "ab" * 16}, [("#MeToo", "我也是"), ("KinyaBERT", "")])
        seen = {}

        def interpret(x, direction, **kw):
            seen.update(kw)
            return fake_result()
        self.assertEqual(self.run_job(interpret)[0], 0)
        self.assertEqual(seen["glossary"], [("#MeToo", "我也是"), ("KinyaBERT", "")])   # as they were when it was uploaded
        os.remove(os.path.join(self.dir, "glossary.json"))
        self.run_job(interpret)
        self.assertIsNone(seen["glossary"])

    def test_a_failure_is_a_code_and_leaves_no_meta(self):
        def interpret(*a, **kw):
            raise InterpretError("no-speech")
        code, lines = self.run_job(interpret)
        self.assertEqual(code, 1)
        self.assertEqual((lines[-1]["ok"], lines[-1]["error"]), (False, "no-speech"))
        self.assertFalse(os.path.exists(os.path.join(self.dir, "meta.json")))

    def test_a_file_without_sound(self):
        def no_audio(path, sr):
            raise MediaError("no-audio")
        code, lines = self.run_job(lambda *a, **kw: fake_result(), decode=no_audio)
        self.assertEqual(lines[-1]["error"], "no-audio")

    def test_anything_unforeseen_is_crashed_with_the_traceback(self):
        def interpret(*a, **kw):
            raise ZeroDivisionError("boom")
        code, lines = self.run_job(interpret)
        self.assertEqual(lines[-1]["error"], "crashed")
        self.assertIn("boom", lines[-1]["detail"])

    def test_a_full_disk_is_disk(self):
        self.assertEqual(filejob.code_of(OSError(28, "No space left on device"))[0], "disk")

    def test_the_store_keeps_what_it_is_given(self):
        store = filejob.Store(self.dir)
        self.assertIsNone(store.get("sentences"))
        store.put("sentences", [[0.0, 1.0, "一"]])
        self.assertEqual(filejob.Store(self.dir).get("sentences"), [[0.0, 1.0, "一"]])


if __name__ == "__main__":
    unittest.main()


class ExportTest(unittest.TestCase):
    def test_a_finished_video_job_becomes_a_video_in_the_downloads_folder_and_never_writes_over_one(self):
        import av
        from dragoman.filejob import export, free_stem
        from dragoman.media import write_m4a
        from tests.test_media import film, tone
        with tempfile.TemporaryDirectory() as tmp:
            folder, dest = os.path.join(tmp, "job"), os.path.join(tmp, "Downloads")
            os.makedirs(folder)
            film(os.path.join(tmp, "talk.mp4"))
            os.rename(os.path.join(tmp, "talk.mp4"), os.path.join(folder, "source"))   # as an upload is kept: no extension
            write_m4a(os.path.join(folder, "interp.m4a"), tone(4, 24000, hz=300.0), 24000)
            with open(os.path.join(folder, "meta.json"), "w", encoding="utf-8") as f:
                json.dump(dict(name="../Talk: one.mp4", direction="en", target="zh",
                               sentences=[dict(a=0.4, b=1.4, src="Good afternoon.", start=0.5, end=1.5, text="下午好。")]), f)
            first = export(folder, dest, source=0.0, interp=1.0)
            second = export(folder, dest)
            self.assertEqual([os.path.basename(p) for p in (first, second)], ["Talk one.dragoman.mp4", "Talk one.dragoman 2.mp4"])
            with av.open(first) as c:
                self.assertEqual([(s.type, s.metadata.get("language")) for s in c.streams][2:], [("subtitle", "zho"), ("subtitle", "eng")])
            self.assertEqual(os.path.dirname(free_stem(dest, "/etc/passwd")), dest)
            self.assertTrue(free_stem(dest, "..").endswith("dragoman.dragoman"))
