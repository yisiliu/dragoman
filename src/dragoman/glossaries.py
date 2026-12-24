"""Glossaries kept by name ("this meeting's terms"): what the page edits and `dragoman glossary`
reads and writes. No asyncio, no models.

One file a glossary, <folder>/<id>.json:
    {"version": 1, "name": ..., "updated": ms, "terms": [{"en": ..., "zh": ...}, ...]}

A term says how the thing is called in each language, not "source -> target": the same glossary
serves both directions, and pairs() gives the engine the [(source, target)] it has always taken
(glossary.py). A term with one side helps only where that side is the language being heard.

The id is random and is the only thing a request can name; the name is shown, never a path.
"""
import json
import os
import re
import secrets
import tempfile
import time
import unicodedata
from urllib.parse import parse_qs, urlparse

ID = re.compile(r"[0-9a-f]{32}")
LANGS = ("en", "zh")
# measured with 46 terms (en_acl) and 116 (zh_realsi) only: what more of them do to the recognizer's
# false triggers is not known (TECH-STACK). Raise after a termbench run with that many distractors.
MOST = 200
LONGEST = 80
NAME = 80


class Refused(ValueError):
    """code: "name", "terms", "many", "side" (a side that is too long or not one line), "gone",
    "stale" (somebody else saved it since it was read), "failed" (the disk said no: detail)."""

    def __init__(self, code, detail=""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code, self.detail = code, detail


def folder():
    """Not derived from the models folder. Every test sets DRAGOMAN_GLOSSARIES."""
    return os.environ.get("DRAGOMAN_GLOSSARIES") or os.path.expanduser("~/Library/Application Support/Dragoman/glossaries")


def _side(value):
    if value is None:
        return ""
    if not isinstance(value, str):
        raise Refused("side", repr(value)[:40])
    value = value.strip()
    # one line, nothing a prompt or a tab-separated file could be forged with
    if len(value) > LONGEST or any(unicodedata.category(c) in ("Cc", "Zl", "Zp") for c in value):
        raise Refused("side", value[:40])
    return value


def clean(terms, kept=False):
    """What came from a page or a file -> [{"en", "zh"}]: sides trimmed, empty rows and repeats
    dropped, the order kept (it is the order of importance: the recognizer's prompt takes the
    first that fit). kept: it is already on the disk - a row that is no term is left out and
    the number is not judged, so a limit lowered one day does not make a glossary disappear."""
    if not isinstance(terms, list):
        raise Refused("terms")
    out, seen = [], set()
    for row in terms:
        try:
            if not isinstance(row, dict):
                raise Refused("terms")
            en, zh = _side(row.get("en")), _side(row.get("zh"))
        except Refused:
            if kept:
                continue
            raise
        if (en or zh) and (en, zh) not in seen:
            seen.add((en, zh))
            out.append({"en": en, "zh": zh})
    if len(out) > MOST and not kept:
        raise Refused("many", str(len(out)))
    return out


def pairs(terms, source, target):
    """-> [(source term, its translation or "")] for one direction, as glossary.load() returns
    them. A term with nothing on the source side has nothing to be heard as. Into a language the
    glossary does not have (en -> es), the source side still helps the recognizer."""
    if source not in LANGS or source == target:
        return []
    return [(row[source], row.get(target) or "") for row in terms if row.get(source)]


def from_pairs(rows, source, target):
    """The other way: a `source<TAB>target` file read by glossary.load()."""
    return clean([{source: s, target: t} for s, t in rows])


def usable(terms):
    """For the page: per language heard, how many terms that direction can use and how many of
    them fit the offline recognizer's prompt."""
    from dragoman.glossary import prompted
    out = {}
    for source, target in (("en", "zh"), ("zh", "en")):
        rows = pairs(terms, source, target)
        out[source] = {"terms": len(rows), "prompt": len(prompted(rows))}
    return out


def tsv(rows):
    return "".join(f"{s}\t{t}\n" for s, t in rows)


def _path(root, gid):
    if not isinstance(gid, str) or not ID.fullmatch(gid):
        return None
    return os.path.join(root, gid + ".json")


def read(root, gid):
    """-> {"id", "name", "updated", "terms"} or None."""
    path = _path(root, gid)
    if path is None:
        return None
    try:
        with open(path, encoding="utf-8") as f:
            value = json.load(f)
        name, updated = value.get("name"), value.get("updated")
        if not isinstance(name, str) or not isinstance(updated, int):
            return None
        return dict(id=gid, name=name, updated=updated, terms=clean(value.get("terms", []), kept=True))
    except (OSError, ValueError, AttributeError):   # unreadable, not JSON or not terms, not an object
        return None


def listing(root):
    """-> [{"id", "name", "terms": how many, "updated", "usable": usable()}], the most recently changed first."""
    try:
        names = os.listdir(root)
    except OSError:
        return []
    found = [read(root, name[:-5]) for name in names if name.endswith(".json")]
    return sorted((dict(id=g["id"], name=g["name"], terms=len(g["terms"]), updated=g["updated"], usable=usable(g["terms"])) for g in found if g),
                  key=lambda g: g["updated"], reverse=True)


def save(root, name, terms, gid=None, based=None, now=time.time):
    """A new glossary (gid None) or the whole of an existing one. based: the `updated` the edit
    started from; another save in between is not written over. -> (id, updated)."""
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > NAME or any(ord(c) < 32 for c in name):
        raise Refused("name")
    terms = clean(terms)
    updated = int(now() * 1000)
    if gid is None:
        gid = secrets.token_hex(16)
    else:
        have = read(root, gid)
        if have is None:
            raise Refused("gone")
        if based is not None and based != have["updated"]:
            raise Refused("stale")
        updated = max(updated, have["updated"] + 1)   # two saves within a millisecond are still two versions
    try:
        os.makedirs(root, mode=0o700, exist_ok=True)
        fd, part = tempfile.mkstemp(dir=root, suffix=".part")   # a name of its own: two saves at once do not share one
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(dict(version=1, name=name.strip(), updated=updated, terms=terms), f, ensure_ascii=False)
        os.replace(part, _path(root, gid))
    except OSError as e:
        raise Refused("failed", str(e)) from None
    return gid, updated


def delete(root, gid):
    path = _path(root, gid)
    try:
        os.remove(path)
        return True
    except (OSError, TypeError):
        return False


def held(glossary, root=None):
    """Whatever a caller names as its glossary, read once -> what of() serves every direction
    from: the path of a `source<TAB>target` file, the id of a kept glossary, its terms
    ([{"en", "zh"}]), or pairs. A session reads it at its start and never again: one edited or
    deleted meanwhile must not change, or end, an interpretation under way. ValueError with
    words for a person when it names nothing."""
    from dragoman.glossary import given
    from dragoman.i18n import t
    if not glossary:
        return []
    if isinstance(glossary, str):
        if ID.fullmatch(glossary) and not os.path.exists(glossary):
            found = read(root or folder(), glossary)
            if found is None:
                raise ValueError(t(f"没有 id 为 {glossary} 的术语本（dragoman glossary list）", f"no glossary with the id {glossary} (dragoman glossary list)"))
            return found["terms"]
        try:
            return given(glossary)
        except (OSError, UnicodeDecodeError) as e:
            raise ValueError(t(f"读不了术语表 {glossary}：{e}", f"the glossary {glossary} could not be read: {e}")) from None
    return list(glossary) if isinstance(glossary[0], dict) else given(glossary)


def of(held_terms, source, target):
    """held() -> [(source term, translation)] for this direction. A kept glossary gives its side;
    a file or pairs apply as written."""
    if held_terms and isinstance(held_terms[0], dict):
        return pairs(held_terms, source, target)
    return list(held_terms)


def resolve(glossary, source, target, root=None):
    return of(held(glossary, root), source, target)


def asked(path, root):
    """The glossary a session's request path names (`...?glossary=<id>`) -> (glossary or None, None),
    or (None, "glossary") when it names one that is not there."""
    ids = parse_qs(urlparse(path).query).get("glossary")
    if not ids:
        return None, None
    found = read(root, ids[0])
    return (found, None) if found else (None, "glossary")


def command(root, raw):
    """One message of the page's glossary socket -> (reply, whether the list changed).
      {"do": "list"}                                    {"kind": "list", "glossaries": listing()}
      {"do": "get", "id"}                               {"kind": "glossary", "id", "name", "updated", "terms", "usable"}
      {"do": "put", "name", "terms", "id"?, "based"?}   {"kind": "saved", "id", "updated", "usable"}
      {"do": "delete", "id"}                            {"kind": "deleted", "id"}
    What cannot be done: {"kind": "refused", "code", "detail"} (Refused's codes, and "what")."""
    try:
        msg = json.loads(raw)
        if not isinstance(msg, dict):
            raise ValueError
    except (TypeError, ValueError):
        return dict(kind="refused", code="what", detail=""), False
    do, gid = msg.get("do"), msg.get("id")
    try:
        if do == "list":
            return dict(kind="list", glossaries=listing(root)), False
        if do == "get":
            found = read(root, gid)
            if found is None:
                raise Refused("gone")
            return dict(found, kind="glossary", usable=usable(found["terms"])), False
        if do == "put":
            based = msg.get("based")
            gid, updated = save(root, msg.get("name"), msg.get("terms"), gid, based if isinstance(based, int) else None)
            return dict(kind="saved", id=gid, updated=updated, usable=usable(read(root, gid)["terms"])), True
        if do == "delete":
            if not delete(root, gid):
                raise Refused("gone")
            return dict(kind="deleted", id=gid), True
    except Refused as e:
        return dict(kind="refused", code=e.code, detail=e.detail, do=do), False
    except OSError as e:
        return dict(kind="refused", code="failed", detail=str(e), do=do), False
    return dict(kind="refused", code="what", detail=str(do)[:40]), False
