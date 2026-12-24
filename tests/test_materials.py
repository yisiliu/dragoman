"""Text out of a meeting's materials. The files are made here, small; nothing is unpacked to disk."""
import io
import json
import os
import tempfile
import unittest
import zipfile

from dragoman import materials
from dragoman.materials import Limits, read_all

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
NL = chr(10)
A = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"'


def docx(*paragraphs, extra=None):
    body = "".join("<w:p>" + "".join(f"<w:r><w:t>{run}</w:t></w:r>" for run in p) + "</w:p>" for p in paragraphs)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("word/document.xml", f'<?xml version="1.0"?><w:document {W}><w:body>{body}</w:body></w:document>')
        for name, data in (extra or {}).items():
            z.writestr(name, data)
    return buf.getvalue()


def slide(*paragraphs):
    return f'<?xml version="1.0"?><p:sld {A}><p:cSld><p:spTree>' + "".join(
        "<p:sp><p:txBody>" + "".join(f"<a:p><a:r><a:t>{t}</a:t></a:r></a:p>" for t in paragraphs) + "</p:txBody></p:sp>") + "</p:spTree></p:cSld></p:sld>"


def pptx(slides, notes=None):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for i, paragraphs in enumerate(slides, 1):
            z.writestr(f"ppt/slides/slide{i}.xml", slide(*paragraphs))
        for i, text in (notes or {}).items():
            z.writestr(f"ppt/notesSlides/notesSlide{i}.xml", slide(text))
    return buf.getvalue()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def put(self, name, data):
        path = os.path.join(self.tmp.name, f"f{len(os.listdir(self.tmp.name))}")
        with open(path, "wb") as f:
            f.write(data if isinstance(data, bytes) else data.encode("utf-8"))
        return name, path

    def read(self, *files, limits=None):
        return read_all(list(files), limits or Limits())


class FormatsTest(Base):
    def test_plain_text_in_the_encodings_people_have(self):
        docs, notes, cut = self.read(self.put("a.txt", "KinyaBERT 是一个模型。\n"), self.put("b.md", "﻿# 标题".encode("utf-8")),
                                     self.put("c.srt", "命名实体识别".encode("gb18030")))
        self.assertEqual([(d["name"], d["text"]) for d in docs], [("a.txt", "KinyaBERT 是一个模型。\n"), ("b.md", "# 标题"), ("c.srt", "命名实体识别")])
        self.assertEqual((notes, cut), ([], False))

    def test_a_word_document_gives_its_paragraphs(self):
        docs, notes, _ = self.read(self.put("讲稿.docx", docx(["We use ", "KinyaBERT", "."], ["第二段 &amp; more"])))
        self.assertEqual(docs, [{"name": "讲稿.docx", "text": "We use KinyaBERT.\n第二段 & more\n"}])
        self.assertEqual(notes, [])

    def test_slides_in_their_order_with_their_notes(self):
        deck = pptx([["Title"], ["Second"], *[[f"s{i}"] for i in range(3, 11)]], notes={2: "say BiLSTM-CRF here"})
        text = self.read(self.put("deck.pptx", deck))[0][0]["text"]
        self.assertEqual(text.split("\n")[:3], ["Title", "Second", "say BiLSTM-CRF here"])
        self.assertLess(text.index("s9"), text.index("s10"))   # slide10 does not come before slide2

    def test_an_archive_is_read_one_level_deep_without_touching_the_disk(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("notes/a.txt", "alpha")
            z.writestr("b.docx", docx(["beta"]))
            z.writestr("__MACOSX/._a.txt", "junk")
            z.writestr("inner.zip", b"PK\x05\x06" + b"\0" * 18)
            z.writestr("photo.png", b"\x89PNG")
            z.writestr("../../evil.txt", "gamma")
        before = sorted(os.listdir(self.tmp.name))
        docs, notes, _ = self.read(self.put("材料.zip", buf.getvalue()))
        self.assertEqual([(d["name"], d["text"]) for d in docs], [("材料.zip/notes/a.txt", "alpha"), ("材料.zip/b.docx", "beta\n"), ("材料.zip/../../evil.txt", "gamma")])
        self.assertEqual(sorted((n["name"], n["why"]) for n in notes), [("材料.zip/inner.zip", "nested"), ("材料.zip/photo.png", "kind")])
        self.assertEqual(len(os.listdir(self.tmp.name)), len(before) + 1)   # the upload itself, nothing unpacked beside it
        self.assertFalse(os.path.exists(os.path.join(os.path.dirname(self.tmp.name), "evil.txt")))

    def test_what_cannot_be_read_is_said_per_file_and_the_rest_goes_on(self):
        docs, notes, _ = self.read(self.put("old.doc", b"\xd0\xcf\x11\xe0"), self.put("x.docx", b"not a zip"), self.put("empty.docx", docx()),
                                   self.put("ok.txt", "fine"), self.put("sheet.xlsx", b"PK"), self.put("scan.pdf", b"%PDF-1.4"))
        self.assertEqual([d["name"] for d in docs], ["ok.txt"])
        why = {n["name"]: n["why"] for n in notes}
        self.assertEqual((why["old.doc"], why["x.docx"], why["empty.docx"], why["sheet.xlsx"]), ("old", "damaged", "empty", "kind"))
        self.assertEqual(why["scan.pdf"], "damaged")


def pdf(*lines):
    """A one-page PDF saying `lines` in Helvetica, written by hand: objects, a cross-reference table, a trailer."""
    text = "BT /F1 12 Tf 72 720 Td 14 TL " + " ".join(f"({line}) Tj T*" for line in lines) + " ET"
    objects = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
               f"<< /Length {len(text)} >>{NL}stream{NL}{text}{NL}endstream", "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, at = "%PDF-1.4" + NL, []
    for i, body in enumerate(objects, 1):
        at.append(len(out))
        out += f"{i} 0 obj{NL}{body}{NL}endobj{NL}"
    xref = len(out)
    out += f"xref{NL}0 {len(objects) + 1}{NL}0000000000 65535 f {NL}" + "".join(f"{n:010d} 00000 n {NL}" for n in at)
    return (out + f"trailer{NL}<< /Size {len(objects) + 1} /Root 1 0 R >>{NL}startxref{NL}{xref}{NL}%%EOF{NL}").encode("latin-1")


class PdfTest(Base):
    def test_the_text_of_a_pdf(self):
        docs, notes, _ = self.read(self.put("paper.pdf", pdf("We present KinyaBERT.", "It uses BPE.")))
        self.assertEqual(notes, [])
        self.assertEqual([d["name"] for d in docs], ["paper.pdf"])
        self.assertIn("We present KinyaBERT.", docs[0]["text"])
        self.assertLess(docs[0]["text"].index("KinyaBERT"), docs[0]["text"].index("BPE"))

    def test_a_pdf_inside_an_archive_and_one_that_is_none(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("a/paper.pdf", pdf("KinyaBERT"))
            z.writestr("broken.pdf", b"%PDF-1.4 and then nothing")
            z.writestr("blank.pdf", pdf())
        docs, notes, _ = self.read(self.put("m.zip", buf.getvalue()))
        self.assertEqual([d["name"] for d in docs], ["m.zip/a/paper.pdf"])
        self.assertEqual(sorted((n["name"], n["why"]) for n in notes), [("m.zip/blank.pdf", "empty"), ("m.zip/broken.pdf", "damaged")])

    def test_no_more_pages_than_the_limit(self):
        self.assertEqual(len(self.read(self.put("p.pdf", pdf("KinyaBERT")), limits=Limits(pages=0))[0]), 0)


class LimitsTest(Base):
    def test_text_beyond_the_budget_is_not_read_and_that_is_said(self):
        docs, notes, cut = self.read(self.put("a.txt", "x" * 70), self.put("b.txt", "y" * 70), self.put("c.txt", "z"), limits=Limits(chars=100))
        self.assertEqual([(d["name"], len(d["text"])) for d in docs], [("a.txt", 70), ("b.txt", 30)])
        self.assertTrue(cut)
        self.assertEqual([(n["name"], n["why"]) for n in notes], [("c.txt", "budget")])

    def test_a_member_is_measured_by_what_comes_out_of_it_not_by_its_header(self):
        bomb = docx(["x" * 200000])   # 200 kB of text in a few hundred bytes
        self.assertLess(len(bomb), 2000)
        docs, notes, _ = self.read(self.put("bomb.docx", bomb), self.put("ok.txt", "fine"), limits=Limits(member=50000))
        self.assertEqual(([d["name"] for d in docs], [(n["name"], n["why"]) for n in notes]), (["ok.txt"], [("bomb.docx", "big")]))

    def test_everything_unpacked_counts_towards_one_total(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for i in range(5):
                z.writestr(f"{i}.txt", "x" * 30000)
        docs, notes, _ = self.read(self.put("many.zip", buf.getvalue()), limits=Limits(total=70000))
        self.assertEqual(len(docs), 2)
        self.assertEqual({n["why"] for n in notes}, {"big"})

    def test_an_archive_of_too_many_files(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for i in range(6):
                z.writestr(f"{i}.txt", "x")
        docs, notes, _ = self.read(self.put("many.zip", buf.getvalue()), limits=Limits(members=4))
        self.assertEqual((len(docs), [n["why"] for n in notes]), (4, ["many"]))

    def test_a_document_that_declares_entities_is_refused(self):
        evil = f'<?xml version="1.0"?><!DOCTYPE d [<!ENTITY a "aaaa">]><w:document {W}><w:body><w:p><w:r><w:t>&a;</w:t></w:r></w:p></w:body></w:document>'
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("word/document.xml", evil)
        _, notes, _ = self.read(self.put("evil.docx", buf.getvalue()))
        self.assertEqual([n["why"] for n in notes], ["damaged"])

    def test_a_locked_member_is_skipped(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("a.txt", "alpha")
        data = bytearray(buf.getvalue())
        for sig, at in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):   # the "encrypted" bit, in the local and the central header
            data[data.index(sig) + at] |= 1
        _, notes, _ = self.read(self.put("locked.zip", bytes(data)))
        self.assertEqual([n["why"] for n in notes], ["locked"])


class ReviewTest(Base):
    """What an independent review found (2026-12-24)."""

    def test_entities_are_refused_wherever_and_however_they_are_declared(self):
        body = f'<!DOCTYPE d [<!ENTITY a "aaaa">]><w:document {W}><w:body><w:p><w:r><w:t>&a;</w:t></w:r></w:p></w:body></w:document>'
        late = '<?xml version="1.0"?><!--' + "x" * 5000 + "-->" + body
        wide = ('<?xml version="1.0" encoding="UTF-16"?>' + body).encode("utf-16")
        for name, xml in (("late.docx", late), ("wide.docx", wide)):
            docs, notes, _ = self.read(self.put(name, self.only(xml)))
            self.assertEqual((docs, notes), ([], [{"name": name, "why": "damaged"}]), name)

    @staticmethod
    def only(xml):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("word/document.xml", xml)
        return buf.getvalue()

    def test_a_document_of_nothing_but_markup_is_not_held_in_memory(self):
        import tracemalloc
        xml = (f'<?xml version="1.0"?><w:document {W}><w:body>' + "<w:r/>" * 400_000 + "</w:body></w:document>").encode()
        tracemalloc.start()
        try:
            self.assertEqual(materials._xml_text(xml, materials.W + "p", materials.W + "t"), "")
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertLess(peak, 2 * len(xml))   # 2.4 MB of markup; as a tree it was many times that

    def test_no_more_text_is_collected_than_will_be_read(self):
        xml = (f'<?xml version="1.0"?><w:document {W}><w:body>' + "<w:p><w:r><w:t>word </w:t></w:r></w:p>" * 50_000 + "</w:body></w:document>").encode()
        self.assertLess(len(materials._xml_text(xml, materials.W + "p", materials.W + "t", most=1000)), 1300)   # and the line ends

    def test_a_word_documents_notes_headers_and_comments_are_read_too(self):
        def part(root, text):
            return f'<?xml version="1.0"?><w:{root} {W}><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:{root}>'
        data = docx(["Body."], extra={"word/footnotes.xml": part("footnotes", "KinyaBERT"), "word/endnotes.xml": part("endnotes", "BETO"),
                                      "word/comments.xml": part("comments", "Maguire"), "word/header1.xml": part("hdr", "Acme Corp"),
                                      "word/footer2.xml": part("ftr", "Confidential"), "word/styles.xml": part("styles", "NOT TEXT")})
        text = self.read(self.put("a.docx", data))[0][0]["text"]
        for word in ("Body.", "KinyaBERT", "BETO", "Maguire", "Acme Corp", "Confidential"):
            self.assertIn(word, text)
        self.assertNotIn("NOT TEXT", text)
        self.assertTrue(text.startswith("Body."))

    def test_no_more_slides_than_files_out_of_an_archive(self):
        docs, notes, _ = self.read(self.put("d.pptx", pptx([["one"], ["two"], ["three"]])), limits=Limits(members=2))
        self.assertEqual((docs[0]["text"].split(), notes), (["one", "two"], [{"name": "d.pptx", "why": "many"}]))

    def test_western_text_that_is_not_utf8_keeps_its_letters(self):
        docs, _, _ = self.read(self.put("a.txt", "Café Müller, São Paulo".encode("cp1252")))
        self.assertEqual(docs[0]["text"], "Café Müller, São Paulo")


class ChildTest(Base):
    def test_the_child_reads_the_folder_it_is_given_and_answers_in_json_lines(self):
        os.mkdir(os.path.join(self.tmp.name, "up"))
        folder = os.path.join(self.tmp.name, "up")
        for i, (name, data) in enumerate((("a.txt", b"alpha"), ("b.docx", docx(["beta"])))):
            with open(os.path.join(folder, str(i)), "wb") as f:
                f.write(data)
        with open(os.path.join(folder, "names.json"), "w", encoding="utf-8") as f:
            json.dump(["a.txt", "b.docx"], f)
        out = io.StringIO()
        self.assertEqual(materials.run(folder, out=out, watch_stdin=False), 0)
        lines = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual(lines[-1], {"ok": True, "docs": [{"name": "a.txt", "text": "alpha"}, {"name": "b.docx", "text": "beta\n"}], "notes": [], "cut": False})
        self.assertEqual([line["file"] for line in lines[:-1]], ["a.txt", "b.docx"])

    def test_a_folder_that_is_not_one_ends_with_a_reason(self):
        out = io.StringIO()
        self.assertEqual(materials.run(os.path.join(self.tmp.name, "nowhere"), out=out, watch_stdin=False), 1)
        self.assertFalse(json.loads(out.getvalue().splitlines()[-1])["ok"])


if __name__ == "__main__":
    unittest.main()
