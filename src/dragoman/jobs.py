"""File jobs of `dragoman app`: their folders, and what the service tells the page about them.
No asyncio, no models: webapp.py drives this, filejob.py (the child) fills the folders.

A job is a folder <files>/<id>/ with `source` (the upload) and `job.json` (written when the upload
is whole). meta.json, which the child writes last, means done; job.json without it and without a
process means interrupted (the service ended, the child crashed) and can be tried again; a folder
without job.json is an upload that never finished and is removed.

The id is random and is the only thing a request can name: the user's file name is shown, never
used as a path or a content type, and the upload itself is never served back (an .html would be
stored script on the origin that holds the microphone grant).
"""
import json
import os
import re
import secrets
import shutil
import time

ID = re.compile(r"[0-9a-f]{32}")
SRT = "text/plain; charset=utf-8"
SERVED = {"interp.m4a": "audio/mp4", "source.m4a": "audio/mp4", "source.srt": SRT, "interp.srt": SRT,
          "meta.json": "application/json"}
DIRECTIONS = ("en", "zh")
MARGIN = 1 << 30   # free space to keep beyond the upload: the outputs are small (about 50 MB an hour)
CHUNK = 1 << 20


def files_dir():
    """Not derived from the models folder, which may be a legacy place. The launcher exports
    DRAGOMAN_FILES for an install elsewhere; every test sets it."""
    return os.environ.get("DRAGOMAN_FILES") or os.path.expanduser("~/Library/Application Support/Dragoman/files")


def header(raw):
    """The first message of an upload -> ({"name", "size", "direction"}, None) or (None, why)."""
    try:
        msg = json.loads(raw)
    except (TypeError, ValueError):
        return None, "not JSON"
    if not isinstance(msg, dict):
        return None, "not an object"
    name, size, direction = msg.get("name"), msg.get("size"), msg.get("direction")
    if not isinstance(name, str) or not name.strip() or len(name) > 255:
        return None, "name"
    if not isinstance(size, int) or isinstance(size, bool) or size <= 0:
        return None, "size"
    if direction not in DIRECTIONS:
        return None, "direction"
    head = dict(name=name, size=size, direction=direction)
    if "glossary" in msg:   # the id of a kept glossary (glossaries.py); its terms are copied into the job by seal()
        if not isinstance(msg["glossary"], str) or not ID.fullmatch(msg["glossary"]):
            return None, "glossary"
        head["glossary"] = msg["glossary"]
    return head, None


def room(size, free):
    return free >= size + MARGIN


def new(root):
    """-> (id, folder), the folder made and private."""
    job = secrets.token_hex(16)
    folder = os.path.join(root, job)
    os.makedirs(folder, mode=0o700)
    return job, folder


def folder_of(root, job):
    """The folder of an id, or None for anything that is not one (a path, a name)."""
    if not isinstance(job, str) or not ID.fullmatch(job):
        return None
    return os.path.join(root, job)


def seal(folder, head, terms=None):
    """The upload is whole: from now on the folder is a job. terms: the [(source, target)] of the
    glossary it was uploaded with, kept beside it - a retry reuses the transcript and the
    translations it already has, so it must not see a glossary edited or deleted since."""
    keep_terms(folder, terms)
    tmp = os.path.join(folder, "job.json.part")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(dict(head, created=int(time.time())), f, ensure_ascii=False)
    os.replace(tmp, os.path.join(folder, "job.json"))


def keep_terms(folder, terms):
    if terms:
        with open(os.path.join(folder, "glossary.json"), "w", encoding="utf-8") as f:
            json.dump(terms, f, ensure_ascii=False)


def again(root, job, suffix, free=None, into=None):
    """A finished broadcast's original sound as a new file job -> (id, head), or None. The broadcast
    was interpreted as it was spoken; the file job hears each sentence whole before it translates
    (what that is worth on the same recording: docs/TECH-STACK.md, 2026-12-25). The record stays.
    into: an (id, folder) from new() that the caller already guards against scan()."""
    folder = folder_of(root, job)
    head = folder and _json(os.path.join(folder, "job.json"))
    sound = folder and os.path.join(folder, "source.m4a")
    other = {"en": "zh", "zh": "en"}   # a file job knows these two; a broadcast into a third language is not redone as one
    if not head or head.get("kind") != "cast" or head.get("target", other.get(head.get("direction"))) != other.get(head.get("direction")) \
            or not os.path.isfile(sound) or (_json(os.path.join(folder, "meta.json")) or {"turned": True}).get("turned"):
        return None   # also a record whose direction changed half-way: a file job hears one language
    size = os.path.getsize(sound)
    if not room(size, shutil.disk_usage(root).free if free is None else free):
        return None
    new_id, to = into or new(root)
    shutil.copyfile(sound, os.path.join(to, "source"))
    head = dict(name=str(head.get("name", "")) + suffix, size=size, direction=head["direction"])
    seal(to, head, terms(folder))
    return new_id, head


def terms(folder):
    """The glossary kept with a job by seal(), or None."""
    try:
        with open(os.path.join(folder, "glossary.json"), encoding="utf-8") as f:
            return [(str(s), str(t)) for s, t in json.load(f)] or None
    except (OSError, ValueError, TypeError):
        return None


def _json(path):
    try:
        with open(path, encoding="utf-8") as f:
            value = json.load(f)
        return value if isinstance(value, dict) else None
    except (OSError, ValueError):
        return None


def _bytes(folder):
    total = 0
    for name in os.listdir(folder):
        try:
            total += os.path.getsize(os.path.join(folder, name))
        except OSError:
            pass
    return total


def _ids(busy):
    return {busy} if isinstance(busy, str) else set(busy or ())


def scan(root, busy=None):
    """-> what is on disk, newest first: [{"id", "name", "direction", "state": "done" |
    "interrupted" | "running", "seconds", "when", "bytes", "silent", "kind": "file" | "cast"}]. Removes what an upload that
    never finished left; `busy`: the id, or ids, being uploaded or worked on right now."""
    out, busy = [], _ids(busy)
    try:
        names = os.listdir(root)
    except OSError:
        return out
    for job in names:
        folder = os.path.join(root, job)
        if not ID.fullmatch(job) or not os.path.isdir(folder):
            continue
        head = _json(os.path.join(folder, "job.json"))
        if head is None:
            if job not in busy:
                shutil.rmtree(folder, ignore_errors=True)
            continue
        meta = _json(os.path.join(folder, "meta.json"))
        if head.get("kind") == "cast" and meta is None and job not in busy:
            continue   # a broadcast's record that its service did not live to finish: castrecord.recover's, not a job to retry
        state = "running" if job in busy else "done" if meta else "interrupted"
        out.append(dict(id=job, name=str(head.get("name", "")), direction=head.get("direction"), state=state,
                        seconds=(meta or {}).get("source_duration"), when=(meta or {}).get("finished") or head.get("created") or 0,
                        bytes=_bytes(folder), silent=len((meta or {}).get("silent") or []), kind=head.get("kind") or "file"))
    return sorted(out, key=lambda j: j["when"], reverse=True)


def delete(root, job, busy=None):
    folder = folder_of(root, job)
    if folder is None or job in _ids(busy) or not os.path.isdir(folder):
        return False
    shutil.rmtree(folder, ignore_errors=True)
    return True


def served(root, path):
    """GET /files/<id>/<name> -> (file, content type) or None. Only a fixed set of names under a
    well-formed id: nothing of the request becomes a path."""
    parts = path.split("/")
    if len(parts) != 4 or parts[0] != "" or parts[1] != "files" or parts[3] not in SERVED:
        return None
    folder = folder_of(root, parts[2])
    if folder is None:
        return None
    file = os.path.join(folder, parts[3])
    return (file, SERVED[parts[3]]) if os.path.isfile(file) else None


def same_site(fetch_site):
    """Sec-Fetch-Site of a request for a job's file: another site may neither embed nor read a
    transcript. Absent (an old browser, curl on this machine) is let through; the id is the secret."""
    return fetch_site in (None, "same-origin", "none")


def volumes(raw):
    """The balance a video is exported at, from a file-export message -> (source, interp), each 0..1."""
    try:
        msg = json.loads(raw)
        pair = [float(msg.get(k, d)) for k, d in (("source", 0.2), ("interp", 1.0))]
    except (TypeError, ValueError, AttributeError):
        return 0.2, 1.0
    return tuple(min(1.0, max(0.0, v)) if v == v else d for v, d in zip(pair, (0.2, 1.0)))


def file_command(raw):
    """A message on /control about files -> (verb, id or None) or None."""
    try:
        msg = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if not isinstance(msg, dict):
        return None
    what, job = msg.get("do"), msg.get("id")
    if what in ("file-cancel", "file-clear"):
        return what, None
    if what in ("file-delete", "file-retry", "file-export", "file-again") and isinstance(job, str) and ID.fullmatch(job):
        return what, job
    if what == "file-reveal":
        return what, None
    return None


class Job:
    """The job the service is on, as the page sees it."""

    def __init__(self, job, name, direction, now=time.time):
        self.id, self.name, self.direction = job, name, direction
        self.state = "running"          # running | done | failed
        self.stage, self.done, self.total, self.text = "prepare", 0, 0, ""
        self.error = self.detail = None
        self.started, self.stage_started, self.now = now(), now(), now
        self.result = None

    def line(self, raw):
        """One line of the child's stdout. -> True when it changed something."""
        try:
            ev = json.loads(raw)
        except (TypeError, ValueError):
            return False
        if not isinstance(ev, dict):
            return False
        if "ok" in ev:
            self.result = ev
            return True
        if ev.get("stage") in ("transcribe", "translate", "synthesize", "align"):
            if ev["stage"] != self.stage:
                self.stage, self.stage_started = ev["stage"], self.now()
            self.done, self.total = ev.get("done", 0), ev.get("total", 0)
            self.text = str(ev.get("text") or "")[:200]
            return True
        return False

    def ended(self, code, cancelled=False):
        """The child is gone."""
        if self.result and self.result.get("ok") and code == 0:
            self.state = "done"
        else:
            self.state = "failed"
            self.error = "cancelled" if cancelled else (self.result or {}).get("error") or "crashed"
            self.detail = (self.result or {}).get("detail") or (f"exit {code}" if not cancelled else "")

    def snapshot(self):
        return dict(id=self.id, name=self.name, direction=self.direction, state=self.state, stage=self.stage,
                    done=self.done, total=self.total, text=self.text, error=self.error, detail=self.detail,
                    elapsed=round(self.now() - self.started), stage_elapsed=round(self.now() - self.stage_started))
