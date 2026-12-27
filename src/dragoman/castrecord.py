"""What a broadcast started from the page leaves behind: a finished entry in the page's file list
(the same folder a file job fills, see jobs.py), so that it is played and downloaded there.

While the broadcast runs the folder holds source.wav, interp.wav and events.jsonl, written as they
come: a service that dies keeps what it had, and finish() - at the broadcast's end, or when the
service next starts - turns them into source.m4a, interp.m4a, two .srt and meta.json.

Both tracks are on one clock, the source's samples. A track that has fallen more than SLACK behind
the other (the microphone's page was away; the service stalled) is padded with silence first.
"""
import json
import os
import time

import numpy as np
import soundfile as sf

SR_IN, SR_OUT = 16000, 24000
SLACK = 0.5
LEAD = 0.5       # a stretch's first word began about this long before the recognizer's first partial places it
LONGEST = 6.0    # how long the last piece of a sentence's interpretation stays on as a subtitle
KIND = "cast"


def sentences(events):
    """[{"at", "src", "kind": partial|final|interp, "text"}] in the order they happened -> [{"a", "b",
    "src", "start", "end", "text"}]: one row for each stretch the recognizer closed (in a live session
    that is what was said between two pauses, often several sentences) with what was said for it.
    Paired by order, not by time: the interpreter emits a stretch's units before its final and right
    after it, before anything of the next one. Two clocks, both in the source's samples: `src` is
    where in the sound the words are (a, b: where a click on the row goes); `at` is how much sound
    had come in when the event happened, 3-4 s later (start, end: when the interpretation said it)."""
    rows, cur = [], None

    def flush():
        nonlocal cur
        if cur and (cur["src"] or cur["units"]):
            rows.append(cur)
        cur = None

    for ev in events:
        kind, at, text = ev.get("kind"), float(ev.get("at", 0)), str(ev.get("text", ""))
        heard = float(ev["src"]) if isinstance(ev.get("src"), (int, float)) else at
        if kind in ("partial", "final") and (cur is None or cur["closed"]):
            flush()
            cur = dict(first=heard, b=heard, said=at, src="", units=[], closed=False)
        if kind == "final":
            cur.update(src=text, b=heard, said=at, closed=True)
        elif kind == "interp":
            if cur is None:
                cur = dict(first=heard, b=heard, said=at, src="", units=[], closed=True)
            cur["units"].append((at, text))
    flush()
    out, floor = [], 0.0
    for i, r in enumerate(rows):
        a = max(floor, r["first"] - LEAD)
        floor = b = max(a, r["b"])
        units = r["units"]
        start = units[0][0] if units else r["said"]
        nxt = next((x["units"][0][0] for x in rows[i + 1:] if x["units"]), float("inf"))
        end = min(nxt, (units[-1][0] if units else r["said"]) + LONGEST)
        joined = ""
        for _, piece in units:   # as the listeners' page joins them: a space between pieces unless Chinese
            joined += ("" if not joined or "一" <= piece[:1] <= "鿿" or "一" <= joined[-1] <= "鿿" else " ") + piece
        out.append(dict(a=round(a, 2), b=round(b, 2), src=r["src"], start=round(start, 2), end=round(max(start, end), 2), text=joined))
    return out


class Record:
    def __init__(self, folder, name, direction, target):
        self.folder = folder
        self._src = sf.SoundFile(os.path.join(folder, "source.wav"), "w", SR_IN, 1, "PCM_16")
        self._out = sf.SoundFile(os.path.join(folder, "interp.wav"), "w", SR_OUT, 1, "PCM_16")
        self._events = open(os.path.join(folder, "events.jsonl"), "w", encoding="utf-8")
        self._fed = self._said = 0   # samples
        self._ahead = 0.0   # seconds of sound kept here that the interpreter did not count: it drops what comes while it changes direction
        tmp = os.path.join(folder, "job.json.part")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(dict(name=name, direction=direction, target=target, kind=KIND, created=int(time.time())), f, ensure_ascii=False)
        os.replace(tmp, os.path.join(folder, "job.json"))

    def source(self, pcm):
        gap = self._said / SR_OUT - self._fed / SR_IN
        if gap > SLACK:
            self._src.write(np.zeros(int(gap * SR_IN), np.float32))
            self._fed += int(gap * SR_IN)
        self._src.write(np.asarray(pcm, np.float32))
        self._fed += len(pcm)

    def interp(self, pcm):
        gap = self._fed / SR_IN - self._said / SR_OUT
        if gap > SLACK:
            self._out.write(np.zeros(int(gap * SR_OUT), np.float32))
            self._said += int(gap * SR_OUT)
        self._out.write(np.asarray(pcm, np.float32))
        self._said += len(pcm)

    def mark(self):
        """Before a change of direction; hand it to turned() after."""
        return self._fed

    def turned(self, mark):
        """The direction changed: the sound since mark() is here, but the interpreter's clock - the
        `src` of its events, where a subtitle of the original is put - did not move for it."""
        self._ahead += (self._fed - mark) / SR_IN
        if not self._events.closed:
            self._events.write(json.dumps(dict(at=round(self._fed / SR_IN, 2), kind="direction")) + "\n")
            self._events.flush()

    def text(self, ev):
        """Called from the interpreter's thread, which may still be saying something as the record closes."""
        if ev.get("kind") in ("partial", "final", "interp") and not self._events.closed:
            self._events.write(json.dumps(dict(at=round(self._fed / SR_IN, 2), kind=ev["kind"], text=ev.get("text", ""),
                                               src=ev["src"] + self._ahead if isinstance(ev.get("src"), (int, float)) else None), ensure_ascii=False) + "\n")
            if ev["kind"] != "partial":
                self._events.flush()

    def close(self):
        for f in (self._src, self._out, self._events):
            f.close()


def _blocks(path, seconds=10):
    with sf.SoundFile(path) as f:
        while True:
            x = f.read(f.samplerate * seconds, dtype="float32")
            if not len(x):
                return
            yield x


def finish(folder):
    """-> meta, the folder now a finished job; None (and the folder is gone) when nothing was said."""
    import shutil
    from dragoman.align import srt
    from dragoman.filejob import VERSION, atomic, write_json
    from dragoman.media import write_m4a
    try:
        with open(os.path.join(folder, "job.json"), encoding="utf-8") as f:
            job = json.load(f)
        events = []
        with open(os.path.join(folder, "events.jsonl"), encoding="utf-8") as f:
            for line in f:
                try:
                    events.append(json.loads(line))
                except ValueError:   # the line being written when the service died
                    pass
        rows = sentences(events)
        seconds = {name: sf.info(os.path.join(folder, f"{name}.wav")).duration for name in ("source", "interp")}
    except (OSError, ValueError, RuntimeError):
        rows = []
    if not rows:
        shutil.rmtree(folder, ignore_errors=True)
        return None
    atomic(os.path.join(folder, "source.m4a"), lambda p: write_m4a(p, _blocks(os.path.join(folder, "source.wav")), SR_IN, bitrate=48000))
    atomic(os.path.join(folder, "interp.m4a"), lambda p: write_m4a(p, _blocks(os.path.join(folder, "interp.wav")), SR_OUT))
    for name, cues in (("source.srt", [(r["a"], r["b"], r["src"]) for r in rows if r["src"]]),
                       ("interp.srt", [(r["start"], r["end"], r["text"]) for r in rows if r["text"]])):
        def write(tmp, cues=cues):
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(srt(cues))
        atomic(os.path.join(folder, name), write)
    meta = dict(version=VERSION, kind=KIND, name=job.get("name", ""), direction=job.get("direction"), target=job.get("target"),
                duration=round(seconds["interp"], 2), source_duration=round(seconds["source"], 2),
                finished=int(time.time()), silent=[], sentences=rows)
    if any(e.get("kind") == "direction" for e in events):
        meta["turned"] = True   # two languages in one recording: not something a file job can redo (jobs.again)
    write_json(os.path.join(folder, "meta.json"), meta)
    for name in ("source.wav", "interp.wav", "events.jsonl"):
        os.remove(os.path.join(folder, name))
    return meta


def recover(root):
    """Broadcasts a service that died left unfinished. -> how many were finished."""
    done = 0
    try:
        names = os.listdir(root)
    except OSError:
        return 0
    for name in names:
        folder = os.path.join(root, name)
        if os.path.isfile(os.path.join(folder, "events.jsonl")) and not os.path.exists(os.path.join(folder, "meta.json")):
            done += finish(folder) is not None
    return done
