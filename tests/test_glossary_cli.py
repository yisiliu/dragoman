import io
import json
import os
import tempfile
import unittest

from dragoman import glossaries, glossary_cli
from dragoman.cli import build_parser


class GlossaryCommandTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.join(self.tmp.name, "glossaries")

    def run_it(self, *argv, stdin=""):
        out = io.StringIO()
        code = glossary_cli.run(build_parser().parse_args(["glossary", *argv]), root=self.root, out=out, stdin=io.StringIO(stdin))
        return code, out.getvalue()

    def test_another_program_writes_a_meetings_terms_and_reads_them_back(self):
        self.assertEqual(json.loads(self.run_it("list", "--json")[1]), [])
        _, gid = self.run_it("put", "--name", "ACL", stdin='[{"en": "KinyaBERT", "zh": ""}, {"en": "BERT", "zh": "BERT"}]')
        gid = gid.strip()
        self.assertRegex(gid, r"^[0-9a-f]{32}$")
        listed = json.loads(self.run_it("list", "--json")[1])
        self.assertEqual([(g["id"], g["name"], g["terms"]) for g in listed], [(gid, "ACL", 2)])
        self.assertEqual(json.loads(self.run_it("show", gid, "--json")[1])["terms"][0], {"en": "KinyaBERT", "zh": ""})
        self.assertEqual(self.run_it("export", gid, "--direction", "zh")[1], "BERT\tBERT\n")   # only what can be heard in Chinese
        self.assertEqual(self.run_it("put", "--name", "ACL 2", "--id", gid, stdin="[]")[1].strip(), gid)
        self.assertEqual(glossaries.read(self.root, gid)["name"], "ACL 2")
        self.run_it("delete", gid)
        self.assertEqual(glossaries.listing(self.root), [])

    def test_a_tsv_is_read_with_its_first_column_in_the_named_language(self):
        path = os.path.join(self.tmp.name, "t.tsv")
        with open(path, "w", encoding="utf-8") as f:
            f.write("# names\n周家伟\tZhou Jiawei\n嵌入\n")
        gid = self.run_it("put", path, "--name", "x", "--direction", "zh")[1].strip()
        self.assertEqual(glossaries.read(self.root, gid)["terms"], [{"en": "Zhou Jiawei", "zh": "周家伟"}, {"en": "", "zh": "嵌入"}])
        self.assertIn("Zhou Jiawei\t周家伟", self.run_it("show", gid)[1])

    def test_what_show_prints_can_be_put_back_and_a_table_is_read_by_its_columns(self):
        gid = self.run_it("put", "--name", "x", stdin='[{"en": "KinyaBERT", "zh": ""}]')[1].strip()
        shown = self.run_it("show", gid, "--json")[1]
        again = self.run_it("put", "--name", "y", stdin=shown)[1].strip()
        self.assertEqual(glossaries.read(self.root, again)["terms"], [{"en": "KinyaBERT", "zh": ""}])
        third = self.run_it("put", "--name", "z", stdin="\t周家伟\nBPE\t字节对编码\t备注\n  \n")[1].strip()
        self.assertEqual(glossaries.read(self.root, third)["terms"], [{"en": "", "zh": "周家伟"}, {"en": "BPE", "zh": "字节对编码"}])

    def test_terms_out_of_materials_with_the_persons_model(self):
        from unittest import mock

        from dragoman import extract
        paper = os.path.join(self.tmp.name, "paper.txt")
        with open(paper, "w", encoding="utf-8") as f:
            f.write("We present KinyaBERT for Kinyarwanda (卢旺达语), with BPE.")
        answer = '[{"en": "KinyaBERT", "zh": ""}, {"en": "Kinyarwanda", "zh": "卢旺达语"}, {"en": "BPE", "zh": "字节对编码"}, {"en": "Made Up", "zh": "编的"}]'
        asked = []

        def ask_at(url, model, timeout=180):
            asked.append((url, model))
            return lambda text: answer
        os.environ["DRAGOMAN_SETTINGS"] = os.path.join(self.tmp.name, "settings.json")
        self.addCleanup(os.environ.pop, "DRAGOMAN_SETTINGS", None)
        with mock.patch.object(extract, "ask_at", ask_at):
            with self.assertRaises(SystemExit):   # no address anywhere
                self.run_it("import", paper, "--name", "ACL")
            lines = self.run_it("import", paper, "--name", "ACL", "--llm-url", "http://127.0.0.1:9", "--llm-model", "m")[1].splitlines()
            gid = lines[-1]
            self.assertEqual(asked, [("http://127.0.0.1:9", "m")])
            self.assertEqual([line[0] for line in lines[:-1]], ["+", "+", " "])   # BPE's Chinese is the model's own: shown, not taken
            self.assertEqual(glossaries.read(self.root, gid)["terms"], [{"en": "KinyaBERT", "zh": ""}, {"en": "Kinyarwanda", "zh": "卢旺达语"}])
            extract.settings.write(llm_url="http://127.0.0.1:9")   # as the page would have
            self.run_it("import", paper, "--id", gid, "--accept", "all")
            self.assertEqual(glossaries.read(self.root, gid)["terms"][-1], {"en": "BPE", "zh": "字节对编码"})
            self.assertEqual(len(glossaries.read(self.root, gid)["terms"]), 3)   # what was there is not doubled

    def test_importing_into_a_glossary_fills_it_in_and_stops_when_it_is_full(self):
        from unittest import mock

        from dragoman import extract
        words = [f"Term{i:03d}" for i in range(glossaries.MOST + 5)]
        paper = os.path.join(self.tmp.name, "paper.txt")
        with open(paper, "w", encoding="utf-8") as f:
            f.write("BPE (字节对编码) is used. " + " ".join(f"{w} {w}" if i < 3 else w for i, w in enumerate(words)))
        answers = iter([json.dumps([{"term": "BPE", "translation": "字节对编码"}])] +
                       [json.dumps([{"term": w, "translation": ""} for w in words[i:i + 30]]) for i in range(0, len(words), 30)])
        gid, _ = glossaries.save(self.root, "ACL", [{"en": "BPE", "zh": ""}, {"en": "Kept", "zh": "留着"}])
        with mock.patch.object(extract, "ask_at", lambda url, model, timeout=180: lambda text: next(answers, "[]")), \
                mock.patch.object(extract, "chunks", lambda docs, size=3000: [("paper.txt", "x")] * 8):
            self.run_it("import", paper, "--id", gid, "--llm-url", "http://127.0.0.1:9")
        terms = glossaries.read(self.root, gid)["terms"]
        self.assertEqual(terms[:2], [{"en": "BPE", "zh": "字节对编码"}, {"en": "Kept", "zh": "留着"}])   # filled in, not doubled
        self.assertEqual(len(terms), glossaries.MOST)   # full, and saved all the same
        self.assertEqual([row["en"] for row in terms[2:5]], words[:3])   # the most mentioned went in first

    def test_what_cannot_be_done_ends_with_words(self):
        for argv, stdin in ((("show", "ab" * 16), ""), (("delete", "nonsense"), ""), (("put", "--name", "x"), "[{"),
                            (("put", "--name", " "), "[]"), (("put", "--name", "x", "--id", "ab" * 16), "[]")):
            with self.assertRaises(SystemExit) as e:
                self.run_it(*argv, stdin=stdin)
            self.assertIsInstance(e.exception.code, str, argv)
        self.assertFalse(os.path.exists(self.root) and os.listdir(self.root))


if __name__ == "__main__":
    unittest.main()
