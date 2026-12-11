"""What a live session leaves behind (`dragoman live --record`): the microphone, the interpretation
that was played, and the text, all on the microphone's sample clock.

    <folder>/<name>/source.wav       16 kHz, what the microphone heard
                    interp.wav       24 kHz mono, what was played as interpretation
                    transcript.txt   time <TAB> src|out <TAB> text  (recognized sentences, spoken units)
                    source.srt, interp.srt

The sound is written as it comes, so a session that dies keeps what it had. Text is stamped when
it is produced: an interpretation's line is a little ahead of its sound (synthesis and the queue).
"""
import os
import threading
import time

import numpy as np
import soundfile as sf

SR_IN, SR_OUT = 16000, 24000


def cues(events, kind, longest=6.0):
    """[(time, kind, text)] -> [(start, end, text)] for kind "final" (a recognized sentence: from its
    first partial to the final) or "interp" (a spoken unit: until the next one, `longest` at most)."""
    out, opened = [], None
    if kind == "final":
        for at, k, text in events:
            if k == "partial" and opened is None:
                opened = at
            elif k == "final":
                out.append((max(0.0, at - 1.0) if opened is None else opened, at, text))
                opened = None
        return out
    said = [(at, text) for at, k, text in events if k == "interp"]
    for i, (at, text) in enumerate(said):
        nxt = said[i + 1][0] if i + 1 < len(said) else float("inf")
        out.append((at, min(nxt, at + longest), text))
    return out


def _stamp(sec, sep=","):
    ms = round(sec * 1000)
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d}{sep}{ms % 1000:03d}"


def srt(rows):
    return "\n".join(f"{i}\n{_stamp(a)} --> {_stamp(b)}\n{text}\n" for i, (a, b, text) in enumerate(rows, 1))


class Recorder:
    def __init__(self, folder, name=None):
        self.folder = os.path.join(folder, name or time.strftime("%Y%m%d-%H%M%S"))
        os.makedirs(self.folder)   # an existing session is never written over
        self._src = sf.SoundFile(os.path.join(self.folder, "source.wav"), "w", SR_IN, 1, "PCM_16")
        self._out = sf.SoundFile(os.path.join(self.folder, "interp.wav"), "w", SR_OUT, 1, "PCM_16")
        self._fed = 0
        self._events, self._lock = [], threading.Lock()

    def source(self, pcm16k):
        self._src.write(np.asarray(pcm16k, np.float32))
        self._fed += len(pcm16k)

    def played(self, frames):
        """What LiveInterpreter.read() returned: the interpretation is the last channel in every layout."""
        self._out.write(np.asarray(frames, np.float32)[:, -1])

    def text(self, ev):
        if ev["kind"] in ("partial", "final", "interp"):
            with self._lock:
                self._events.append((self._fed / SR_IN, ev["kind"], ev["text"]))

    def close(self):
        self._src.close()
        self._out.close()
        with self._lock:
            evs = list(self._events)
        tag = {"final": "src", "interp": "out"}
        with open(os.path.join(self.folder, "transcript.txt"), "w", encoding="utf-8") as f:
            f.writelines(f"{_stamp(at, '.')[:-2]}\t{tag[k]}\t{text}\n" for at, k, text in evs if k in tag)
        for name, kind in (("source", "final"), ("interp", "interp")):
            with open(os.path.join(self.folder, f"{name}.srt"), "w", encoding="utf-8") as f:
                f.write(srt(cues(evs, kind)))
        return self.folder
