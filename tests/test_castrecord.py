import json
import os
import tempfile
import unittest

import numpy as np

from dragoman import castrecord, jobs
from dragoman.castrecord import Record, finish, recover, sentences


def ev(at, kind, text):
    return dict(at=at, kind=kind, text=text)


class SentencesTest(unittest.TestCase):
    def test_units_before_and_right_after_a_final_belong_to_its_sentence(self):
        rows = sentences([ev(2.0, "partial", "good"), ev(3.0, "interp", "各位"), ev(4.0, "partial", "good afternoon everyone"),
                          ev(4.5, "final", "Good afternoon, everyone."), ev(4.5, "interp", "下午好。"),
                          ev(6.0, "partial", "today"), ev(8.0, "final", "Today we begin."), ev(8.1, "interp", "今天我们开始。")])
        self.assertEqual([(r["src"], r["text"]) for r in rows],
                         [("Good afternoon, everyone.", "各位下午好。"), ("Today we begin.", "今天我们开始。")])
        self.assertEqual((rows[0]["a"], rows[0]["b"], rows[0]["start"]), (1.5, 4.5, 3.0))   # heard a little before the first partial
        self.assertEqual(rows[0]["end"], 8.1)                    # until the next sentence is being said
        self.assertEqual(rows[1]["end"], 14.1)                   # the last one: a while
        self.assertGreaterEqual(rows[1]["a"], rows[0]["b"])      # a click on a sentence never lands inside the one before

    def test_a_click_goes_to_where_the_words_are_in_the_sound_not_to_when_they_were_recognized(self):
        rows = sentences([dict(at=4.7, src=1.0, kind="partial", text="Tech"), dict(at=9.9, src=1.0, kind="interp", text="技术的发展"),
                          dict(at=19.8, src=16.1, kind="final", text="Technological developments."),
                          dict(at=20.9, src=17.2, kind="partial", text="Already"), dict(at=26.6, src=17.2, kind="interp", text="已经"),
                          dict(at=42.8, src=39.1, kind="final", text="Already.")])
        self.assertEqual([(r["a"], r["b"], r["start"]) for r in rows], [(0.5, 16.1, 9.9), (16.7, 39.1, 26.6)])
        self.assertEqual(rows[0]["end"], 15.9)   # 6 s after its last piece, the next stretch not yet being said

    def test_english_pieces_are_joined_with_spaces(self):
        rows = sentences([ev(1, "partial", "大家"), ev(2, "interp", "Good afternoon"), ev(3, "final", "大家下午好。"), ev(3, "interp", "everyone.")])
        self.assertEqual(rows[0]["text"], "Good afternoon everyone.")

    def test_a_final_without_partials_and_a_sentence_nobody_interpreted(self):
        rows = sentences([ev(1.0, "final", "Yes."), ev(1.0, "interp", "是的。"), ev(5.0, "final", "Hm.")])
        self.assertEqual([(r["src"], r["text"]) for r in rows], [("Yes.", "是的。"), ("Hm.", "")])
        self.assertEqual(sentences([]), [])
        self.assertEqual(sentences([ev(1, "partial", "uh")]), [])   # nothing was settled


class RecordTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name

    def record(self, speak=True):
        job, folder = jobs.new(self.root)
        rec = Record(folder, "Broadcast 12-24 15:30", "en", "zh")
        tone = (0.3 * np.sin(np.arange(1600) * 0.2)).astype(np.float32)
        for tenth in range(40):   # as a broadcast does it: 100 ms of microphone, five 20 ms pieces of interpretation
            rec.source(tone)
            if speak and tenth == 15:
                rec.text({"kind": "partial", "text": "hello"})
                rec.text({"kind": "interp", "text": "你好", "src": 1.0})
                rec.text({"kind": "final", "text": "Hello."})
            for _ in range(5):
                rec.interp(np.zeros(480, np.float32))
        rec.close()
        return job, folder

    def test_a_broadcast_becomes_a_finished_entry_of_the_file_list(self):
        job, folder = self.record()
        self.assertEqual(jobs.scan(self.root, busy=job)[0]["state"], "running")
        self.assertEqual(jobs.scan(self.root), [])                # until it is finished it is not a file job to retry
        meta = finish(folder)
        self.assertEqual((meta["kind"], meta["direction"], meta["target"]), ("cast", "en", "zh"))
        self.assertAlmostEqual(meta["source_duration"], 4.0, places=1)
        self.assertAlmostEqual(meta["duration"], 4.0, places=1)
        self.assertEqual([(s["src"], s["text"]) for s in meta["sentences"]], [("Hello.", "你好")])
        self.assertEqual(sorted(os.listdir(folder)), ["interp.m4a", "interp.srt", "job.json", "meta.json", "source.m4a", "source.srt"])
        listed = jobs.scan(self.root)[0]
        self.assertEqual((listed["id"], listed["state"], listed["name"], listed["kind"]), (job, "done", "Broadcast 12-24 15:30", "cast"))
        for name in ("interp.m4a", "source.srt", "meta.json"):
            self.assertIsNotNone(jobs.served(self.root, f"/files/{job}/{name}"))
        self.assertIn("你好", open(os.path.join(folder, "interp.srt"), encoding="utf-8").read())

    def test_a_broadcast_in_which_nothing_was_said_leaves_nothing(self):
        _, folder = self.record(speak=False)
        self.assertIsNone(finish(folder))
        self.assertFalse(os.path.exists(folder))

    def test_what_a_dead_service_left_is_finished_at_the_next_start(self):
        job, folder = self.record()
        with open(os.path.join(folder, "events.jsonl"), "a", encoding="utf-8") as f:
            f.write('{"at": 3.9, "kind": "fin')   # cut off in the middle of a line
        self.assertEqual(recover(self.root), 1)
        self.assertEqual(jobs.scan(self.root)[0]["state"], "done")
        self.assertEqual(recover(self.root), 0)

    def test_a_track_that_fell_behind_is_padded_onto_the_other_ones_clock(self):
        _, folder = jobs.new(self.root)
        rec = Record(folder, "x", "en", "zh")
        rec.source(np.zeros(16000 * 3, np.float32))     # three seconds heard, nothing said yet
        rec.interp(np.zeros(480, np.float32))
        self.assertAlmostEqual(rec._said / 24000, 3.02, places=2)
        for _ in range(100):                             # two seconds said while the microphone was away
            rec.interp(np.zeros(480, np.float32))
        rec.source(np.zeros(1600, np.float32))
        self.assertAlmostEqual(rec._fed / 16000, 5.1, places=1)
        rec.close()



class TurnedTest(unittest.TestCase):
    def test_a_change_of_direction_is_remembered_and_the_sound_it_dropped_is_counted(self):
        import tempfile
        import numpy as np
        from dragoman import castrecord, jobs
        with tempfile.TemporaryDirectory() as root:
            job, folder = jobs.new(root)
            rec = castrecord.Record(folder, "x", "en", "zh")
            rec.source(np.zeros(16000 * 4, np.float32))
            rec.text({"kind": "final", "text": "one", "src": 3.0})
            mark = rec.mark()
            rec.source(np.zeros(16000 * 2, np.float32))   # the interpreter drops these two seconds: its clock stays at 4
            rec.turned(mark)
            rec.source(np.zeros(16000 * 3, np.float32))
            rec.text({"kind": "partial", "text": "er", "src": 5.0})
            rec.text({"kind": "final", "text": "二", "src": 6.0})   # 6 s on its clock is 8 s into the sound
            rec.interp(np.zeros(24000, np.float32))
            rec.close()
            meta = castrecord.finish(folder)
            self.assertTrue(meta["turned"])
            self.assertEqual([round(r["b"]) for r in meta["sentences"]], [3, 8])
            self.assertIsNone(jobs.again(root, job, " again"))


if __name__ == "__main__":
    unittest.main()
