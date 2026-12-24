import json
import os
import tempfile
import unittest

from benchpath import BENCH  # tests/ is on the path when the suite runs
from dragoman import glossaries
from dragoman.glossaries import Refused, clean, from_pairs, pairs, save, usable
from dragoman.glossary import load

TERMS = [{"en": "named entity recognition", "zh": "命名实体识别"}, {"en": "KinyaBERT", "zh": ""}, {"en": "", "zh": "周家伟"}, {"en": "BERT", "zh": "BERT"}]


class TermsTest(unittest.TestCase):
    def test_one_glossary_serves_both_directions(self):
        self.assertEqual(pairs(TERMS, "en", "zh"), [("named entity recognition", "命名实体识别"), ("KinyaBERT", ""), ("BERT", "BERT")])
        self.assertEqual(pairs(TERMS, "zh", "en"), [("命名实体识别", "named entity recognition"), ("周家伟", ""), ("BERT", "BERT")])
        self.assertEqual(pairs(TERMS, "en", "en"), [])

    def test_what_a_page_sends_is_trimmed_and_emptied_of_repeats_in_its_order(self):
        got = clean([{"en": " BPE ", "zh": "BPE"}, {"en": "", "zh": " "}, {"en": "BPE", "zh": "BPE"}, {"zh": "嵌入"}, {"en": "x", "zh": None}])
        self.assertEqual(got, [{"en": "BPE", "zh": "BPE"}, {"en": "", "zh": "嵌入"}, {"en": "x", "zh": ""}])

    def test_a_side_is_one_short_line(self):
        for bad in ("a\tb", "a\nb", "x" * 81, "bell\x07", 5, ["a"]):
            with self.assertRaises(Refused, msg=repr(bad)) as e:
                clean([{"en": bad, "zh": "好"}])
            self.assertEqual(e.exception.code, "side")
        self.assertEqual(clean([{"en": "#MeToo", "zh": "x" * 80}])[0]["en"], "#MeToo")   # nothing a file format would eat
        for bad in (None, "terms", [["a", "b"]], {"en": "a"}):
            with self.assertRaises(Refused):
                clean(bad)

    def test_no_more_than_was_ever_measured_by_much(self):
        clean([{"en": f"term {i}", "zh": ""} for i in range(200)])
        with self.assertRaises(Refused) as e:
            clean([{"en": f"term {i}", "zh": ""} for i in range(201)])
        self.assertEqual(e.exception.code, "many")

    def test_a_direction_into_a_third_language_still_gets_the_recognizers_half(self):
        self.assertEqual(pairs(TERMS, "en", "es"), [("named entity recognition", ""), ("KinyaBERT", ""), ("BERT", "")])
        self.assertEqual(pairs(TERMS, "es", "en"), [])   # nothing to be heard as, and nothing to translate from
        self.assertEqual(pairs([{"en": "KinyaBERT"}], "en", "zh"), [("KinyaBERT", "")])   # a side left out is an empty one

    def test_a_line_is_one_line_in_every_sense(self):
        for bad in ("a\u2028b", "a\u2029b", "a\x85b"):
            with self.assertRaises(Refused, msg=repr(bad)):
                clean([{"en": bad, "zh": ""}])

    def test_how_much_of_it_each_direction_can_use(self):
        self.assertEqual(usable(TERMS), {"en": {"terms": 3, "prompt": 3}, "zh": {"terms": 3, "prompt": 3}})
        long = [{"en": f"a term that is fairly long, number {i:03d}", "zh": ""} for i in range(60)]
        got = usable(long)
        self.assertEqual(got["en"]["terms"], 60)
        self.assertTrue(20 < got["en"]["prompt"] < 40)       # the offline recognizer's prompt holds 1000 characters
        self.assertEqual(got["zh"], {"terms": 0, "prompt": 0})

    def test_the_bench_glossary_kept_here_gives_the_engine_the_same_pairs(self):
        path = os.path.join(BENCH, "bench-data", "en_acl.terms.tsv")
        if not os.path.exists(path):
            self.skipTest("bench-data is not in the repository")
        rows = load(path)
        self.assertEqual(pairs(from_pairs(rows, "en", "zh"), "en", "zh"), rows)
        with open(path, encoding="utf-8") as f:
            self.assertEqual(glossaries.tsv(rows), f.read())


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.join(self.tmp.name, "glossaries")
        self.clock = [1000.0]

    def save(self, *a, **k):
        self.clock[0] += 1
        return save(self.root, *a, now=lambda: self.clock[0], **k)

    def test_kept_listed_changed_and_removed(self):
        self.assertEqual(glossaries.listing(self.root), [])
        a, at = self.save(" ACL 讲座 ", TERMS)
        b, _ = self.save("Weekly", [])
        self.assertRegex(a, r"^[0-9a-f]{32}$")
        self.assertEqual([(g["name"], g["terms"]) for g in glossaries.listing(self.root)], [("Weekly", 0), ("ACL 讲座", 4)])
        self.assertEqual(glossaries.listing(self.root)[1]["usable"], usable(TERMS))
        self.assertEqual(glossaries.read(self.root, a), dict(id=a, name="ACL 讲座", updated=at, terms=TERMS))
        same, later = self.save("ACL talks", TERMS[:1], gid=a, based=at)
        self.assertEqual((same, later > at), (a, True))
        self.assertEqual(glossaries.listing(self.root)[0]["name"], "ACL talks")
        self.assertTrue(glossaries.delete(self.root, b))
        self.assertFalse(glossaries.delete(self.root, b))
        self.assertEqual(len(glossaries.listing(self.root)), 1)
        self.assertEqual(os.listdir(self.root), [a + ".json"])   # nothing half-written is left

    def test_an_edit_started_from_an_older_copy_does_not_write_over_a_newer_one(self):
        a, at = self.save("x", TERMS)
        self.save("x", TERMS[:2], gid=a, based=at)
        with self.assertRaises(Refused) as e:
            self.save("x", TERMS[:1], gid=a, based=at)
        self.assertEqual(e.exception.code, "stale")
        self.assertEqual(len(glossaries.read(self.root, a)["terms"]), 2)

    def test_what_is_refused(self):
        for name in ("", "  ", "x" * 81, "a\nb", None):
            with self.assertRaises(Refused) as e:
                self.save(name, [])
            self.assertEqual(e.exception.code, "name")
        with self.assertRaises(Refused) as e:
            self.save("x", [], gid="ab" * 16)
        self.assertEqual(e.exception.code, "gone")

    def test_only_an_id_names_a_glossary(self):
        self.save("x", TERMS)
        for bad in ("../x", "x", "", None, 5, "AB" * 16, "ab" * 16 + "/.."):
            self.assertIsNone(glossaries.read(self.root, bad))
            self.assertFalse(glossaries.delete(self.root, bad))

    def test_a_file_written_by_hand_cannot_stop_the_list(self):
        os.makedirs(self.root)
        for i, body in enumerate(('{"name": "x", "updated": null, "terms": []}', '{"name": null, "updated": 5, "terms": []}', '{"name": "x", "updated": [], "terms": []}',
                                  '[]', '{"name": "x", "updated": 5, "terms": 7}')):
            with open(os.path.join(self.root, f"{i:032x}.json"), "w") as f:
                f.write(body)
        self.assertEqual(glossaries.listing(self.root), [])

    def test_the_limits_are_for_what_is_saved_not_for_what_is_already_kept(self):
        os.makedirs(self.root)
        rows = [{"en": f"term {i}", "zh": ""} for i in range(250)] + [{"en": "x" * 500, "zh": ""}, {"en": "ok", "zh": 5}]
        with open(os.path.join(self.root, "cd" * 16 + ".json"), "w") as f:
            json.dump({"version": 1, "name": "big", "updated": 5, "terms": rows}, f)
        found = glossaries.read(self.root, "cd" * 16)
        self.assertEqual((found["name"], len(found["terms"])), ("big", 250))   # there, less the rows that are no terms
        self.assertEqual(glossaries.listing(self.root)[0]["terms"], 250)
        with self.assertRaises(Refused):
            self.save("big", found["terms"], gid="cd" * 16)                   # but it cannot be saved that long again

    def test_two_saves_at_once_do_not_share_a_half_written_file(self):
        import threading
        a, _ = self.save("x", [])
        errors = []

        def go(i):
            try:
                for _ in range(30):
                    save(self.root, f"x{i}", TERMS, gid=a)
            except Exception as e:
                errors.append(e)
        threads = [threading.Thread(target=go, args=(i,)) for i in range(4)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(errors, [])
        self.assertEqual(os.listdir(self.root), [a + ".json"])

    def test_a_damaged_file_is_not_a_glossary(self):
        os.makedirs(self.root)
        with open(os.path.join(self.root, "ab" * 16 + ".json"), "w") as f:
            f.write("{not json")
        with open(os.path.join(self.root, "notes.txt"), "w") as f:
            f.write("x")
        self.assertEqual(glossaries.listing(self.root), [])


class ResolveTest(unittest.TestCase):
    """What `--glossary` and LiveInterpreter(glossary=) are given -> this direction's pairs."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name

    def test_a_file_an_id_or_the_terms_themselves(self):
        gid, _ = save(self.root, "ACL", TERMS)
        path = os.path.join(self.root, "t.tsv")
        with open(path, "w", encoding="utf-8") as f:
            f.write("BPE\t字节对编码\n")
        self.assertEqual(glossaries.resolve(path, "en", "zh", self.root), [("BPE", "字节对编码")])
        self.assertEqual(glossaries.resolve(path, "zh", "en", self.root), [("BPE", "字节对编码")])   # a file applies as written
        self.assertEqual(glossaries.resolve(gid, "zh", "en", self.root), pairs(TERMS, "zh", "en"))
        self.assertEqual(glossaries.resolve(TERMS, "en", "zh", self.root), pairs(TERMS, "en", "zh"))
        self.assertEqual(glossaries.resolve([("a", "b")], "en", "zh", self.root), [("a", "b")])
        self.assertEqual(glossaries.resolve(None, "en", "zh", self.root), [])
        self.assertEqual(glossaries.resolve([], "en", "zh", self.root), [])

    def test_an_id_or_a_file_that_is_not_there_is_said_so(self):
        with self.assertRaises(ValueError) as e:
            glossaries.resolve("ab" * 16, "en", "zh", self.root)
        self.assertIn("ab" * 16, str(e.exception))
        with self.assertRaises(ValueError) as e:
            glossaries.resolve(os.path.join(self.root, "typo.tsv"), "en", "zh", self.root)
        self.assertIn("typo.tsv", str(e.exception))

    def test_it_is_read_once_and_then_serves_every_direction_from_memory(self):
        gid, _ = save(self.root, "ACL", TERMS)
        held = glossaries.held(gid, self.root)
        glossaries.delete(self.root, gid)   # deleted, or edited, while the session runs
        self.assertEqual(glossaries.of(held, "zh", "en"), pairs(TERMS, "zh", "en"))
        self.assertEqual(glossaries.of(held, "en", "zh"), pairs(TERMS, "en", "zh"))
        self.assertEqual(glossaries.of(glossaries.held(None), "en", "zh"), [])


class SocketTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name

    def do(self, **msg):
        return glossaries.command(self.root, json.dumps(msg))

    def test_a_page_makes_reads_changes_and_removes_a_glossary(self):
        self.assertEqual(self.do(do="list"), ({"kind": "list", "glossaries": []}, False))
        made, changed = self.do(do="put", name="ACL", terms=TERMS)
        self.assertEqual((made["kind"], changed, made["usable"]["en"]["terms"]), ("saved", True, 3))
        got, changed = self.do(do="get", id=made["id"])
        self.assertEqual((got["kind"], got["name"], got["terms"], got["updated"], changed), ("glossary", "ACL", TERMS, made["updated"], False))
        again, _ = self.do(do="put", id=made["id"], based=made["updated"], name="ACL 2", terms=TERMS[:1])
        self.assertEqual(again["kind"], "saved")
        stale, changed = self.do(do="put", id=made["id"], based=made["updated"], name="ACL 3", terms=[])
        self.assertEqual((stale["kind"], stale["code"], changed), ("refused", "stale", False))
        self.assertEqual(self.do(do="list")[0]["glossaries"][0]["name"], "ACL 2")
        self.assertEqual(self.do(do="delete", id=made["id"]), ({"kind": "deleted", "id": made["id"]}, True))
        self.assertEqual(self.do(do="get", id=made["id"])[0]["code"], "gone")
        self.assertEqual(self.do(do="delete", id=made["id"])[0]["code"], "gone")

    def test_what_is_not_a_command_changes_nothing(self):
        for raw in ("", "[]", "{", '{"do": "erase"}', '{"do": "put"}', '{"do": "put", "name": "x", "terms": [{"en": "a\\tb"}]}', '{"do": "get", "id": "../x"}'):
            reply, changed = glossaries.command(self.root, raw)
            self.assertEqual((reply["kind"], changed), ("refused", False), raw)
        self.assertEqual(glossaries.command(self.root, b"\x00")[0]["kind"], "refused")
        blocked = os.path.join(self.root, "a-file")
        with open(blocked, "w") as f:
            f.write("x")
        reply, changed = glossaries.command(os.path.join(blocked, "under"), '{"do": "put", "name": "x", "terms": []}')   # the folder cannot be made
        self.assertEqual((reply["kind"], reply["code"], changed), ("refused", "failed", False))
        os.remove(blocked)
        self.assertEqual(os.listdir(self.root), [])

    def test_a_session_names_its_glossary_by_id(self):
        made, _ = self.do(do="put", name="ACL", terms=TERMS)
        found, err = glossaries.asked(f"/live?direction=en-zh&glossary={made['id']}", self.root)
        self.assertEqual((found["terms"], err), (TERMS, None))
        self.assertEqual(glossaries.asked("/live?direction=en-zh", self.root), (None, None))
        self.assertEqual(glossaries.asked("/live?glossary=" + "ab" * 16, self.root), (None, "glossary"))
        self.assertEqual(glossaries.asked("/live?glossary=../x", self.root), (None, "glossary"))

if __name__ == "__main__":
    unittest.main()
