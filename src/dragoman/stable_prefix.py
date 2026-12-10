"""wait-k stable-prefix commit logic, stamped with the source sample clock.

Text counts as confirmed once it has survived `stable_sec` of source time: it is
the common prefix of a partial at least that old and every partial since. (A
partial count would not do: recognizers emit partials every 0.3s to 1.1s.) Each commit carries the source time its text first appeared in a
partial, so downstream latency is measured against when the words were heard,
not against wall-clock guesses.
"""
from dataclasses import dataclass
from typing import Optional

from dragoman.langs import spaced


@dataclass
class Commit:
    text: str
    src_start: float
    src_end: float


def _common_prefix(a: str, b: str) -> str:
    i = 0
    while i < len(a) and i < len(b) and a[i] == b[i]:
        i += 1
    return a[:i]


class StablePrefix:
    def __init__(self, direction, min_chars, stable_sec=1.0):
        self.direction = direction
        self.min_chars = min_chars
        self.stable_sec = stable_sec
        self.reset()

    def reset(self):
        self.committed = ""
        self.history = []     # (src_sec, text) of every partial in this utterance
        self.last_end = None  # src_end of the previous commit

    def update(self, text, now) -> Optional[Commit]:
        self.history.append((now, text))
        old = [i for i, (t, _) in enumerate(self.history) if t <= now - self.stable_sec]
        if not old:
            return None
        stable = text
        for _, t in self.history[old[-1]:]:
            stable = _common_prefix(stable, t)
        if spaced(self.direction) and not self._word_closed(text, len(stable)):
            stable = stable[:stable.rfind(" ") + 1]  # last word may still grow: keep whole words only
        if not text.startswith(self.committed):
            self.committed = _common_prefix(self.committed, text)  # accept rewrite
        new_part = stable[len(self.committed):]
        if len(new_part.strip()) < self.min_chars:
            return None
        self.committed = stable
        return self._commit(new_part, self._first_seen(stable))

    def finalize(self, text, speech_end) -> Optional[Commit]:
        remainder = text[len(self.committed):] if text.startswith(self.committed) else text
        commit = self._commit(remainder, speech_end) if remainder.strip() else None
        self.reset()
        return commit

    @staticmethod
    def _word_closed(text, pos):
        if pos < len(text):
            return text[pos].isspace()
        return text[-1:] in ".,;:?!"

    def _first_seen(self, prefix):
        return next(t for t, txt in self.history if txt.startswith(prefix))

    def _commit(self, text, src_end):
        start = self.last_end if self.last_end is not None else (
            self.history[0][0] if self.history else src_end)
        self.last_end = src_end
        return Commit(text.strip(), min(start, src_end), src_end)
