import json
import os
import tempfile
import unittest

from dragoman import jobs

A, B, C = "a" * 32, "b" * 32, "c" * 32


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name

    def job(self, name, head=None, meta=None, source=b"x" * 10):
        folder = os.path.join(self.root, name)
        os.makedirs(folder)
        with open(os.path.join(folder, "source"), "wb") as f:
            f.write(source)
        if head is not None:
            jobs.seal(folder, head)
        if meta is not None:
            with open(os.path.join(folder, "meta.json"), "w") as f:
                json.dump(meta, f)
        return folder


class HeaderTest(unittest.TestCase):
    def test_a_good_header(self):
        self.assertEqual(jobs.header('{"name": "讲话.mp4", "size": 5, "direction": "zh", "x": 1}'),
                         ({"name": "讲话.mp4", "size": 5, "direction": "zh"}, None))

    def test_a_header_may_name_a_glossary(self):
        head, _ = jobs.header(json.dumps({"name": "a.mp4", "size": 5, "direction": "en", "glossary": "ab" * 16}))
        self.assertEqual(head["glossary"], "ab" * 16)
        for bad in ("../x", "", 5, "AB" * 16):
            self.assertEqual(jobs.header(json.dumps({"name": "a", "size": 5, "direction": "en", "glossary": bad})), (None, "glossary"))

    def test_what_is_refused(self):
        for raw in ("no", "[]", '{"name": "", "size": 5, "direction": "en"}', '{"name": "a", "size": 0, "direction": "en"}',
                    '{"name": "a", "size": "5", "direction": "en"}', '{"name": "a", "size": true, "direction": "en"}',
                    '{"name": "a", "size": 5, "direction": "es"}', json.dumps({"name": "a" * 256, "size": 5, "direction": "en"}),
                    '{"name": 3, "size": 5, "direction": "en"}', None):
            self.assertIsNone(jobs.header(raw)[0], raw)

    def test_room_keeps_a_margin(self):
        self.assertTrue(jobs.room(100, 100 + jobs.MARGIN))
        self.assertFalse(jobs.room(100, 99 + jobs.MARGIN))


class FolderTest(Base):
    def test_a_new_job_is_a_private_folder_with_a_random_id(self):
        a, fa = jobs.new(self.root)
        b, _ = jobs.new(self.root)
        self.assertNotEqual(a, b)
        self.assertTrue(jobs.ID.fullmatch(a))
        self.assertEqual(os.stat(fa).st_mode & 0o777, 0o700)

    def test_only_an_id_names_a_folder(self):
        self.assertEqual(jobs.folder_of(self.root, A), os.path.join(self.root, A))
        for bad in ("..", "a" * 31, "A" * 32, "a" * 32 + "/..", "", None, 3, "a" * 32 + "\n"):
            self.assertIsNone(jobs.folder_of(self.root, bad), bad)


class ScanTest(Base):
    def test_done_interrupted_and_running(self):
        self.job(A, {"name": "a.mp4", "direction": "en"}, {"source_duration": 61.5, "finished": 300, "silent": [2]})
        self.job(B, {"name": "b.wav", "direction": "zh"})
        self.job(C, {"name": "c.wav", "direction": "zh"})
        got = {j["id"]: j for j in jobs.scan(self.root, busy=C)}
        self.assertEqual((got[A]["state"], got[A]["seconds"], got[A]["silent"], got[A]["name"]), ("done", 61.5, 1, "a.mp4"))
        self.assertEqual(got[B]["state"], "interrupted")
        self.assertEqual(got[C]["state"], "running")
        self.assertGreater(got[A]["bytes"], 10)

    def test_an_upload_that_never_finished_is_removed_unless_it_is_the_one_under_way(self):
        gone, kept = self.job(A), self.job(B)
        self.assertEqual(jobs.scan(self.root, busy=B), [])
        self.assertFalse(os.path.exists(gone))
        self.assertTrue(os.path.exists(kept))

    def test_an_upload_arriving_and_a_job_under_way_are_both_kept(self):
        up, _ = jobs.new(self.root)                      # no job.json yet: its bytes are still coming
        job, folder = jobs.new(self.root)
        jobs.seal(folder, dict(name="a.wav", direction="en", size=0))
        self.assertEqual([(j["id"], j["state"]) for j in jobs.scan(self.root, busy={up, job})], [(job, "running")])
        self.assertTrue(os.path.isdir(os.path.join(self.root, up)))
        self.assertFalse(jobs.delete(self.root, up, busy={up, job}))

    def test_what_is_not_a_job_folder_is_left_alone(self):
        os.makedirs(os.path.join(self.root, "notes"))
        self.assertEqual(jobs.scan(self.root), [])
        self.assertTrue(os.path.exists(os.path.join(self.root, "notes")))

    def test_newest_first_and_no_folder_is_no_jobs(self):
        self.job(A, {"name": "a", "direction": "en"}, {"finished": 100})
        self.job(B, {"name": "b", "direction": "en"}, {"finished": 200})
        self.assertEqual([j["id"] for j in jobs.scan(self.root)], [B, A])
        self.assertEqual(jobs.scan(os.path.join(self.root, "nothing")), [])

    def test_delete_takes_an_id_and_not_the_running_one(self):
        folder = self.job(A, {"name": "a", "direction": "en"})
        self.assertFalse(jobs.delete(self.root, A, busy=A))
        self.assertFalse(jobs.delete(self.root, "../" + A))
        self.assertFalse(jobs.delete(self.root, B))
        self.assertTrue(jobs.delete(self.root, A))
        self.assertFalse(os.path.exists(folder))


class ServedTest(Base):
    def test_the_five_results_and_nothing_else(self):
        folder = self.job(A, {"name": "a", "direction": "en"}, {"finished": 1})
        open(os.path.join(folder, "interp.m4a"), "wb").close()
        self.assertEqual(jobs.served(self.root, f"/files/{A}/interp.m4a"), (os.path.join(folder, "interp.m4a"), "audio/mp4"))
        self.assertEqual(jobs.served(self.root, f"/files/{A}/meta.json")[1], "application/json")
        for path in (f"/files/{A}/source", f"/files/{A}/job.json", f"/files/{A}/source.m4a", f"/files/{A}/../{A}/meta.json",
                     f"/files/../{A}/meta.json", f"/files/{B}/meta.json", f"/files/{A}/meta.json/", f"/files/{A}", "/files//meta.json",
                     f"/files/{A}/%2e%2e/meta.json", f"/x/{A}/meta.json"):
            self.assertIsNone(jobs.served(self.root, path), path)

    def test_another_site_may_not_fetch(self):
        self.assertTrue(jobs.same_site("same-origin"))
        self.assertTrue(jobs.same_site(None))
        self.assertTrue(jobs.same_site("none"))        # typed into the address bar
        self.assertFalse(jobs.same_site("cross-site"))
        self.assertFalse(jobs.same_site("same-site"))  # another port of this machine is another program


class CommandTest(unittest.TestCase):
    def test_verbs(self):
        self.assertEqual(jobs.file_command('{"do": "file-cancel"}'), ("file-cancel", None))
        self.assertEqual(jobs.file_command('{"do": "file-clear"}'), ("file-clear", None))
        self.assertEqual(jobs.file_command(json.dumps({"do": "file-delete", "id": A})), ("file-delete", A))
        self.assertEqual(jobs.file_command(json.dumps({"do": "file-retry", "id": A})), ("file-retry", A))
        for raw in ('{"do": "file-delete"}', '{"do": "file-delete", "id": "../x"}', '{"do": "quit"}', "x", "[]"):
            self.assertIsNone(jobs.file_command(raw), raw)


class JobTest(unittest.TestCase):
    def make(self):
        self.clock = [100.0]
        return jobs.Job(A, "a.mp4", "en", now=lambda: self.clock[0])

    def test_progress_lines_move_the_stage(self):
        j = self.make()
        self.assertEqual(j.snapshot()["stage"], "prepare")
        self.assertTrue(j.line('{"stage": "transcribe", "done": 12.5, "total": 60, "text": "hello"}'))
        self.clock[0] = 130.0
        self.assertTrue(j.line('{"stage": "translate", "done": 1, "total": 9, "text": "你好"}'))
        self.clock[0] = 134.0
        snap = j.snapshot()
        self.assertEqual((snap["stage"], snap["done"], snap["total"], snap["text"]), ("translate", 1, 9, "你好"))
        self.assertEqual((snap["elapsed"], snap["stage_elapsed"], snap["state"]), (34, 4, "running"))

    def test_noise_changes_nothing(self):
        j = self.make()
        for raw in ("", "Loaded speech tokenizer", "[1]", '{"stage": "rm -rf"}', b"\xff"):
            self.assertFalse(j.line(raw), raw)

    def test_ok_and_exit_0_is_done(self):
        j = self.make()
        j.line('{"ok": true, "sentences": 3, "seconds": 9.0, "silent": 0}')
        j.ended(0)
        self.assertEqual(j.snapshot()["state"], "done")

    def test_a_failure_carries_its_code(self):
        j = self.make()
        j.line('{"ok": false, "error": "no-speech", "detail": ""}')
        j.ended(1)
        self.assertEqual((j.snapshot()["state"], j.snapshot()["error"]), ("failed", "no-speech"))

    def test_gone_without_a_last_line_is_crashed_and_a_cancel_is_cancelled(self):
        j = self.make()
        j.ended(-9)
        self.assertEqual((j.snapshot()["error"], j.snapshot()["detail"]), ("crashed", "exit -9"))
        k = self.make()
        k.ended(-15, cancelled=True)
        self.assertEqual(k.snapshot()["error"], "cancelled")

    def test_ok_said_but_killed_before_exit_is_not_done(self):
        j = self.make()
        j.line('{"ok": true}')
        j.ended(-15)
        self.assertEqual(j.snapshot()["state"], "failed")


if __name__ == "__main__":
    unittest.main()


class ExportCommandTest(unittest.TestCase):
    def test_an_export_names_a_job_and_its_balance_stays_in_range(self):
        job = "ab" * 16
        self.assertEqual(jobs.file_command(json.dumps({"do": "file-export", "id": job})), ("file-export", job))
        self.assertIsNone(jobs.file_command(json.dumps({"do": "file-export", "id": "../x"})))
        self.assertEqual(jobs.file_command(json.dumps({"do": "file-reveal", "id": "/etc"})), ("file-reveal", None))
        self.assertEqual(jobs.volumes(json.dumps({"source": 0.5, "interp": 3})), (0.5, 1.0))
        self.assertEqual(jobs.volumes(json.dumps({"source": "loud"})), (0.2, 1.0))
        self.assertEqual(jobs.volumes(json.dumps({"source": -1, "interp": float("nan")}).replace("NaN", "null")), (0.2, 1.0))
        self.assertEqual(jobs.volumes("[]"), (0.2, 1.0))


class AgainTest(Base):
    """A broadcast's record worked over once more as a file: the whole sound heard before translating."""

    def cast(self, name=A, meta=True, sound=b"m4a" * 5, terms=None):
        folder = os.path.join(self.root, name)
        os.makedirs(folder)
        with open(os.path.join(folder, "job.json"), "w", encoding="utf-8") as f:
            json.dump(dict(name="广播 12-25 10:00", direction="zh", target="en", kind="cast", created=5), f)
        if sound is not None:
            with open(os.path.join(folder, "source.m4a"), "wb") as f:
                f.write(sound)
        if meta:
            with open(os.path.join(folder, "meta.json"), "w") as f:
                json.dump(dict(source_duration=60, finished=9), f)
        if terms:
            jobs.keep_terms(folder, terms)
        return folder

    def test_its_original_sound_becomes_a_new_job_with_the_glossary_it_had(self):
        self.cast(terms=[("活字", "movable type")])
        job, head = jobs.again(self.root, A, " · second pass")
        folder = os.path.join(self.root, job)
        self.assertNotEqual(job, A)
        self.assertEqual(head, dict(name="广播 12-25 10:00 · second pass", size=15, direction="zh"))
        with open(os.path.join(folder, "source"), "rb") as f:
            self.assertEqual(f.read(), b"m4a" * 5)
        self.assertEqual(jobs.terms(folder), [("活字", "movable type")])
        listed = {j["id"]: (j["state"], j["kind"]) for j in jobs.scan(self.root)}
        self.assertEqual(listed, {A: ("done", "cast"), job: ("interrupted", "file")})   # a job like any other: it can be retried
        self.assertTrue(os.path.exists(os.path.join(self.root, A, "source.m4a")))

    def test_only_a_finished_broadcast_that_still_has_its_sound(self):
        self.job(B, dict(name="a.mp4", size=10, direction="en"), meta={})   # a file: the person has the original
        self.cast(C, meta=False)
        self.cast("f" * 32, sound=None)
        for job in (B, C, "f" * 32, "0" * 32, "../" + A, None):
            self.assertIsNone(jobs.again(self.root, job, "x"), job)
        self.assertEqual(len(os.listdir(self.root)), 3)

    def test_not_a_broadcast_into_a_third_language(self):
        folder = self.cast()
        with open(os.path.join(folder, "job.json"), "w") as f:
            json.dump(dict(name="x", direction="en", target="es", kind="cast"), f)
        self.assertIsNone(jobs.again(self.root, A, "x"))

    def test_into_a_folder_the_caller_made(self):
        self.cast()
        into = jobs.new(self.root)
        self.assertEqual(jobs.again(self.root, A, "x", into=into)[0], into[0])
        self.assertTrue(os.path.exists(os.path.join(into[1], "job.json")))

    def test_not_without_room_for_it(self):
        self.cast()
        self.assertIsNone(jobs.again(self.root, A, "x", free=jobs.MARGIN))
        self.assertEqual(os.listdir(self.root), [A])

    def test_the_verb(self):
        self.assertEqual(jobs.file_command(json.dumps({"do": "file-again", "id": A})), ("file-again", A))
        self.assertIsNone(jobs.file_command(json.dumps({"do": "file-again", "id": "../x"})))
