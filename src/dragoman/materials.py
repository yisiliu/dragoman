"""The text of a meeting's materials, for finding its terms: plain text, Word, PowerPoint, PDF,
and a zip of those. A child of the service, `python -m dragoman.materials <folder>`: what is read
here was written by strangers, parsing it can take a while, and the service may be interpreting.
The parent ends it by closing its stdin or by terminate().

<folder> holds the uploads as 0, 1, 2... and names.json, the list of what they were called.
stdout, a JSON line each: {"file": name, "chars": n} as each upload is done, then
    {"ok": true, "docs": [{"name", "text"}], "notes": [{"name", "why"}], "cut": bool}
or  {"ok": false, "error": text}.
why: "kind" (not something read here), "old" (.doc/.ppt/.xls: save it in the new format),
"damaged", "empty" (no text in it: a scan), "big", "many" (an archive of more files than are
read), "nested" (an archive inside an archive), "locked", "pdf" (no PDF reader is installed),
"budget" (enough text was read before its turn). cut: text was left out for the budget.

Nothing is unpacked to disk: a member is read in memory, and its size is what comes out of it,
not what its header says. Word and PowerPoint files are zips of XML, read with the standard
library; the order of the text is the file's, which for text boxes and tables may not be the
order on the page - the words are all there, which is what finding terms needs.
"""
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import zipfile
from dataclasses import dataclass
from xml.parsers import expat

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
PLAIN = ("txt", "md", "srt", "text", "markdown")
OLD = ("doc", "ppt", "xls", "rtf")


@dataclass
class Limits:
    chars: int = 200_000       # of text in all: about 70 requests to the model that reads it
    member: int = 50 << 20     # one text or XML part, unpacked
    total: int = 300 << 20     # everything unpacked for one request
    members: int = 200         # files read out of one archive
    pages: int = 2000          # of one PDF


class Skip(Exception):
    def __init__(self, why):
        super().__init__(why)
        self.why = why


class _Meter:
    """Counts what is really read."""

    def __init__(self, limits):
        self.limits, self.unpacked = limits, 0

    def take(self, stream, cap=None):
        cap = cap or self.limits.member
        got = bytearray()
        while chunk := stream.read(1 << 16):
            got += chunk
            self.unpacked += len(chunk)
            if len(got) > cap or self.unpacked > self.limits.total:
                raise Skip("big")
        return bytes(got)


def kind_of(name):
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def _plain(data):
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", "replace")
    for encoding in ("utf-8-sig", "gb18030", "cp1252"):   # cp1252: what is neither is most often Western text from Windows
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            pass
    return data.decode("utf-8", "replace")


class _Enough(Exception):
    pass


def _xml_text(data, para, text, breaks=(), most=None):
    """The text of an Office XML part, a line a paragraph, at most about `most` characters. Read as
    a stream: nothing is built from the markup, so a part of nothing but tags costs nothing, and a
    DOCTYPE is refused wherever it stands and in whatever encoding - no Office file declares
    entities, and a few bytes of them unfold into gigabytes."""
    para, text, breaks = para[1:], text[1:], {b[1:] for b in breaks}   # expat's names: "namespace}local"
    out, state = [], dict(inside=False, chars=0)

    def refuse(*_):
        raise Skip("damaged")

    def start(name, _attrs):
        if name == text:
            state["inside"] = True

    def end(name):
        if name == text:
            state["inside"] = False
        elif name in breaks:
            out.append(" ")
        elif name == para:
            out.append("\n")

    def chars(s):
        if state["inside"]:
            out.append(s)
            state["chars"] += len(s)
            if most and state["chars"] > most:
                raise _Enough()
    parser = expat.ParserCreate(namespace_separator="}")
    parser.buffer_text = True
    parser.StartDoctypeDeclHandler = parser.EntityDeclHandler = refuse
    parser.StartElementHandler, parser.EndElementHandler, parser.CharacterDataHandler = start, end, chars
    try:
        parser.Parse(data, True)
    except _Enough:
        pass
    except expat.ExpatError:
        raise Skip("damaged") from None
    return "".join(out)


DOCX_PARTS = re.compile(r"word/(footnotes|endnotes|comments|header\d*|footer\d*)\.xml")


def _docx(z, meter, note):
    """The body, then what stands around it: a name may only be in a footnote or a header."""
    names = z.namelist()
    if "word/document.xml" not in names:
        raise Skip("damaged")
    parts = ["word/document.xml"] + sorted(n for n in names if DOCX_PARTS.fullmatch(n))[:meter.limits.members]
    return "".join(_xml_text(meter.take(z.open(part)), W + "p", W + "t", (W + "tab", W + "br"), meter.limits.chars) for part in parts)


def _pptx(z, meter, note):
    """Each slide, then the notes with the same number (nearly always that slide's)."""
    names = set(z.namelist())
    slides = sorted(int(m.group(1)) for n in names if (m := re.fullmatch(r"ppt/slides/slide(\d+)\.xml", n)))
    if not slides:
        raise Skip("damaged")
    if len(slides) > meter.limits.members:
        note("many")
    out = []
    for i in slides[:meter.limits.members]:
        for part in (f"ppt/slides/slide{i}.xml", f"ppt/notesSlides/notesSlide{i}.xml"):
            if part in names:
                out.append(_xml_text(meter.take(z.open(part)), A + "p", A + "t", (A + "br",), meter.limits.chars))
    return "".join(out)


def _pdf(data, limits):
    try:
        import pypdf
    except ImportError:
        raise Skip("pdf") from None
    try:
        reader = pypdf.PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise Skip("locked")
        return "\n".join(page.extract_text() or "" for page in reader.pages[:limits.pages])
    except Skip:
        raise
    except Exception:   # whatever a broken PDF makes the parser raise
        raise Skip("damaged") from None


def _text(kind, source, meter, note):
    """source: a path, or a stream out of an archive. note(why): something about it worth telling."""
    def whole(cap=None):
        if isinstance(source, str):
            with open(source, "rb") as f:
                return meter.take(f, cap)
        return meter.take(source, cap)
    if kind in PLAIN:
        return _plain(whole())
    if kind in ("docx", "pptx"):
        try:   # an uploaded deck may be 200 MB of pictures: opened where it lies; out of an archive, into memory
            with zipfile.ZipFile(source if isinstance(source, str) else io.BytesIO(whole(meter.limits.total))) as z:
                return (_docx if kind == "docx" else _pptx)(z, meter, note)
        except (zipfile.BadZipFile, KeyError, RuntimeError, NotImplementedError, OSError):
            raise Skip("damaged") from None
    if kind == "pdf":
        return _pdf(whole(meter.limits.total), meter.limits)
    raise Skip("old" if kind in OLD else "kind")


def read_all(files, limits=None, emit=None):
    """files: [(the name it was uploaded with, its path)] -> (docs, notes, cut)."""
    limits = limits or Limits()
    meter, docs, notes, state = _Meter(limits), [], [], dict(left=limits.chars, cut=False)

    def one(name, kind, source):
        if state["left"] <= 0:
            state["cut"] = True
            return notes.append(dict(name=name, why="budget"))
        try:
            text = _text(kind, source, meter, lambda why: notes.append(dict(name=name, why=why)))
            if not text.strip():
                raise Skip("empty")
        except Skip as e:
            return notes.append(dict(name=name, why=e.why))
        if len(text) > state["left"]:
            text, state["cut"] = text[:state["left"]], True
        state["left"] -= len(text)
        docs.append(dict(name=name, text=text))

    for name, path in files:
        before = limits.chars - state["left"]
        if kind_of(name) != "zip":
            one(name, kind_of(name), path)
        else:
            try:
                with zipfile.ZipFile(path) as z:
                    inside = [i for i in z.infolist() if not i.is_dir() and not i.filename.startswith("__MACOSX/")
                              and not os.path.basename(i.filename).startswith(".")]
                    for n, info in enumerate(inside):
                        inner = f"{name}/{info.filename}"
                        if n >= limits.members:
                            notes.append(dict(name=name, why="many"))
                            break
                        if info.flag_bits & 1:
                            notes.append(dict(name=inner, why="locked"))
                        elif kind_of(info.filename) == "zip":
                            notes.append(dict(name=inner, why="nested"))
                        else:
                            try:
                                with z.open(info) as stream:
                                    one(inner, kind_of(info.filename), stream)
                            except (zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError):
                                notes.append(dict(name=inner, why="damaged"))
            except (zipfile.BadZipFile, OSError):
                notes.append(dict(name=name, why="damaged"))
        if emit:
            emit(file=name, chars=limits.chars - state["left"] - before)
    return docs, notes, state["cut"]


def run(folder, out=None, watch_stdin=True, limits=None):
    if out is None:
        out = os.fdopen(os.dup(1), "w", encoding="utf-8")
        os.dup2(2, 1)   # a library that prints does not break the JSON lines
    if watch_stdin:
        def watch():   # as filejob: only the end of stdin matters, and the descriptor is read, not sys.stdin
            while os.read(0, 65536):
                pass
            os._exit(3)
        threading.Thread(target=watch, daemon=True).start()

    def emit(**line):
        out.write(json.dumps(line, ensure_ascii=False) + "\n")
        out.flush()
    try:
        with open(os.path.join(folder, "names.json"), encoding="utf-8") as f:
            names = json.load(f)
        docs, notes, cut = read_all([(str(name), os.path.join(folder, str(i))) for i, name in enumerate(names)], limits, emit)
        emit(ok=True, docs=docs, notes=notes, cut=cut)
        return 0
    except Exception as e:
        emit(ok=False, error=f"{type(e).__name__}: {e}"[:500])
        return 1


def read_apart(files, seconds=120):
    """read_all() for a caller that is not the service (dragoman glossary import): in a child as
    well, and for no longer than `seconds`. OSError when the child gives no answer."""
    folder = tempfile.mkdtemp(prefix="dragoman-materials-")
    try:
        for i, (_, path) in enumerate(files):
            os.symlink(os.path.abspath(path), os.path.join(folder, str(i)))
        with open(os.path.join(folder, "names.json"), "w", encoding="utf-8") as f:
            json.dump([name for name, _ in files], f, ensure_ascii=False)
        proc = subprocess.Popen([sys.executable, "-m", "dragoman.materials", folder], stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        clock = threading.Timer(seconds, proc.kill)
        clock.start()
        try:
            lines = proc.stdout.read().decode("utf-8", "replace").splitlines()
            proc.wait()
        finally:
            clock.cancel()
            proc.stdin.close()
            proc.stdout.close()
        try:
            last = json.loads(lines[-1]) if lines else {}
        except ValueError:
            last = {}
        if not last.get("ok"):
            raise OSError(last.get("error") or f"the materials could not be read in {seconds} s")
        return last["docs"], last["notes"], last["cut"]
    finally:
        shutil.rmtree(folder, True)


if __name__ == "__main__":   # started by dragoman app and dragoman glossary import, not a command for people
    raise SystemExit(run(sys.argv[1]))
