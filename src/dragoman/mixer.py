"""Output mixer for the live interpreter: two queued tracks (source passthrough and
interpretation) read out in fixed frames by whoever drives the output clock.

layout: "stereo" = L source / R interpretation; "dual" = interpretation on both channels;
"mono" = one channel of interpretation. Underruns read as silence.
"""
import threading
from collections import deque

import numpy as np


class _Track:
    def __init__(self):
        self.q = deque()
        self.head = 0      # position inside q[0]
        self.queued = 0    # samples not yet read

    def add(self, pcm):
        pcm = np.asarray(pcm, np.float32).ravel()
        if len(pcm):
            self.q.append(pcm)
            self.queued += len(pcm)

    def read(self, n):
        out = np.zeros(n, np.float32)
        i = 0
        while i < n and self.q:
            chunk = self.q[0]
            take = min(n - i, len(chunk) - self.head)
            out[i:i + take] = chunk[self.head:self.head + take]
            i += take
            self.head += take
            if self.head >= len(chunk):
                self.q.popleft()
                self.head = 0
        self.queued -= i
        return out


class Mixer:
    def __init__(self, layout="stereo", sr=24000):
        assert layout in ("stereo", "dual", "mono")
        self.layout, self.sr = layout, sr
        self.channels = 1 if layout == "mono" else 2
        self.src, self.interp = _Track(), _Track()
        self.lock = threading.Lock()

    def add_source(self, pcm):
        with self.lock:
            self.src.add(pcm)

    def add_interp(self, pcm):
        with self.lock:
            self.interp.add(pcm)

    def clear_interp(self):
        """Drop the interpretation that has not been read yet; -> the seconds dropped."""
        with self.lock:
            dropped = self.interp.queued / self.sr
            self.interp = _Track()
        return dropped

    def backlog(self):
        """Seconds of interpretation queued but not yet read."""
        return self.interp.queued / self.sr

    def read(self, frames):
        with self.lock:
            interp = self.interp.read(frames)
            src = self.src.read(frames) if self.layout == "stereo" else None
        if self.layout == "stereo":
            return np.stack([src, interp], axis=1)
        if self.layout == "dual":
            return np.stack([interp, interp], axis=1)
        return interp[:, None]
