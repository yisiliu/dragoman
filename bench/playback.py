"""Playback timeline: when synthesized audio is actually heard, not when it was generated.

Audio plays in order with no overlap, so a chunk ready at `ready` starts at
max(ready, end of what is already queued). File replay uses this as a virtual
speaker; the bench pipeline uses it to read the backlog (seconds still waiting to play).
"""


class PlaybackClock:
    def __init__(self):
        self.end = 0.0

    def push(self, ready, dur):
        start = max(ready, self.end)
        self.end = start + dur
        return start

    def backlog(self, now):
        return max(0.0, self.end - now)


class VirtualTts:
    """Stand-in for the TTS worker and the speaker in policy simulations: one unit at a time,
    first audio `first` seconds after synthesis starts, `lead + per_token * n` seconds of
    audio (stretched by the backlog rule), played back to back. Calibrated on the product
    TTS with the leading silence trimmed, 20 units per language, 2026-12-08:
    zh -0.14 + 0.21/char, first sound after 0.55s; en 0.21 + 0.29/word, first sound after
    0.44s (in process 0.49 / 0.38, the worker adds ~0.06); generation at 0.33x.
    es 0.12 + 0.35/word, first sound after 0.59s: 39 units of one bench.py run (en-es on the
    English fixture, 2026-12-11) - fewer than the other two and never repeated."""

    CAL = {"zh": (-0.14, 0.21, 0.55), "en": (0.21, 0.29, 0.44), "es": (0.12, 0.35, 0.59)}

    def __init__(self, lang, first=None, rtf=0.33, max_tempo=1.3):
        self.lead, self.per_token, cal_first = self.CAL[lang]
        self.first, self.rtf, self.max_tempo = first or cal_first, rtf, max_tempo
        self.clock = PlaybackClock()
        self.free = 0.0  # when the synthesizer can take the next unit

    def busy_until(self):
        """When everything handed over so far will have been heard."""
        return max(self.clock.end, self.free)

    def say(self, now, n_tokens):
        """-> (play_start, seconds of audio) for a unit handed over at `now`."""
        from dragoman.tempo import tempo_for
        start = max(now, self.free)
        dur = max(0.2, self.lead + self.per_token * n_tokens) / tempo_for(self.clock.backlog(now), self.max_tempo)
        self.free = start + max(self.first, dur * self.rtf)
        return self.clock.push(start + self.first, dur), dur


def backlog_slope(points):
    """Least-squares slope (backlog seconds per second) over (t, backlog) samples."""
    n = len(points)
    if n < 2:
        return 0.0
    mt = sum(t for t, _ in points) / n
    mb = sum(b for _, b in points) / n
    var = sum((t - mt) ** 2 for t, _ in points)
    return sum((t - mt) * (b - mb) for t, b in points) / var if var else 0.0
