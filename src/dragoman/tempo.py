"""Speaking faster when the listener is falling behind: a pitch-preserving time-stretch
(WSOLA) that works on audio as it streams out of the TTS, and the rule that picks the tempo
from the seconds of interpretation still waiting to be heard.

The TTS has no usable speed control (mlx-audio ignores `speed`), and a cloned voice copies
the pace of its reference, so a slow reference makes every segment long.
"""
import numpy as np


def tempo_for(backlog, max_tempo, start=1.0, full=3.0):
    """1.0 while at most `start` seconds are queued, rising linearly to `max_tempo` at `full`.
    A second or two queued is normal between segments; a ramp from 0.5s to 2s stretched as
    many segments and harder (to 1.3 against 1.24) for the same backlog and EVS."""
    frac = min(1.0, max(0.0, (backlog - start) / (full - start)))
    return 1.0 + (max_tempo - 1.0) * frac


# a relaxed talking pace: 150 words a minute in English, 4 characters a second in Mandarin
TALKING_PACE = {"en": 2.5, "zh": 4.0}


def ref_tempo(ref_text, ref_seconds, max_tempo):
    """How much to speed up a voice reference so that speech cloned from it keeps a talking
    pace. In-context cloning copies the reference's pace, and people record references
    slowly and carefully (the fixture: 107 words a minute)."""
    if not ref_text or ref_seconds <= 0:
        return 1.0
    cjk = sum("\u4e00" <= c <= "\u9fff" for c in ref_text)
    rate = (cjk if cjk else len(ref_text.split())) / ref_seconds
    return min(max_tempo, max(1.0, TALKING_PACE["zh" if cjk else "en"] / rate)) if rate else 1.0


class Wsola:
    """feed(pcm) -> the stretched audio that is final so far; flush() -> the rest.
    Frames are cut every `hop * speed` input samples, each nudged by up to `tol` to where it
    best continues the previous frame, and overlap-added every `hop` output samples."""

    def __init__(self, sr, speed, frame_sec=0.03, tol_sec=0.008):
        self.speed = speed
        self.hop = int(frame_sec * sr) // 2
        self.n = 2 * self.hop
        self.tol = int(tol_sec * sr)
        self.win = np.hanning(self.n + 1)[:self.n].astype(np.float32)  # periodic: halves sum to 1
        self.buf = np.zeros(0, np.float32)
        self.base = 0       # input index of buf[0]
        self.pos = 0.0      # nominal input index of the next frame
        self.prev = None    # input index where the previous frame was actually cut
        self.tail = None    # second half of the previous frame, waiting for its overlap
        self.emitted = 0

    def feed(self, pcm):
        self.buf = np.concatenate([self.buf, np.asarray(pcm, np.float32).ravel()])
        out = self._run(self.base + len(self.buf))
        self.emitted += len(out)
        return out

    def flush(self):
        end = self.base + len(self.buf)
        self.buf = np.concatenate([self.buf, np.zeros(self.n + 2 * self.tol, np.float32)])
        out = [self._run(self.base + len(self.buf), stop=end)]
        if self.tail is not None:
            out.append(self.tail)
            self.tail = None
        # the last frame ran into the zero padding: stop where the input did
        return np.concatenate(out)[:max(0, int(round(end / self.speed)) - self.emitted)]

    def _run(self, avail, stop=None):
        out = []
        while True:
            p = int(round(self.pos))
            if p + self.tol + self.n > avail or (stop is not None and p >= stop):
                break
            start = self._best(p)
            frame = self.buf[start - self.base:start - self.base + self.n]
            if self.tail is None:
                out.append(frame[:self.hop].copy())  # nothing to fade in from
            else:
                out.append(self.tail + frame[:self.hop] * self.win[:self.hop])
            self.tail = frame[self.hop:] * self.win[self.hop:]
            self.prev = start
            self.pos += self.hop * self.speed
            keep = min(start + self.hop, int(round(self.pos)) - self.tol) - self.base
            if keep > 0:
                self.buf, self.base = self.buf[keep:], self.base + keep
        return np.concatenate(out) if out else np.zeros(0, np.float32)

    def _best(self, p):
        if self.prev is None:
            return p
        natural = self.prev + self.hop  # where the previous frame continues without a stretch
        lo = max(self.base, p - self.tol)
        if lo <= natural <= p + self.tol:
            return natural
        want = self.buf[natural - self.base:natural - self.base + self.n]
        region = self.buf[lo - self.base:p + self.tol + self.n - self.base]
        score = np.correlate(region, want, "valid")
        energy = np.convolve(region * region, np.ones(self.n, np.float32), "valid")
        return lo + int(np.argmax(score / np.sqrt(energy + 1e-9)))
