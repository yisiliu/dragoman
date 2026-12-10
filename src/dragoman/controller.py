"""同传 controller state: confirmed-source buffer + expressed cursor + MT contract.

Pure logic (no audio / MLX imports) shared by the file-replay pipeline and the
live loop. ASR commits only advance the source buffer; `flush` decides what to
speak and advances the expressed cursor, so an unfinished tail stays pending and
is merged with the next commit.

decision="local": speak up to the last closed clause (punctuation / connective),
    decided here at zero cost; MT only translates. The tail is kept exactly.
decision="mt": ask MT to WRITE/WAIT and trust its consumed_end (an LLM's character
    count is unreliable: measured to re-translate overlapping source).
"""
import re
from dataclasses import dataclass
from typing import Optional

from dragoman.langs import spaced

_PUNCT = re.compile(r"[\s，。！？、；：,.!?;:\"'“”‘’（）()\-—…·]+")
# where a clause has closed: just after punctuation, or just before a zh connective
# (streaming zh ASR emits no punctuation)
_CLAUSE_END = {
    "en": re.compile(r"[,.;:?!][\"')]?(?=\s)|(?<!\d)[,.;:?!][\"')]?$"),  # "2." may still become "2.8"
    "zh": re.compile(r"[，。；：？！]|(?=但是|不过|而是|因为|所以|然后|而且|并且|以及|如果|同时|另外|首先|其次|最后|其中|包括)"),
}
_NUMERAL = "零一二三四五六七八九十百千万亿两点0123456789.%"


@dataclass
class Utterance:
    text: str
    src_start: Optional[float]
    src_end: Optional[float]
    raw: Optional[str] = None  # text exactly as cut from the hypothesis (keeps its leading space or not)


class Interpreter:
    def __init__(self, mt, direction, write_min=25, max_s=180, decision="mt"):
        self.mt = mt
        self.decision = decision
        self.direction = direction
        self.write_min = write_min
        self.max_s = max_s
        self.src_all = ""
        self.expr_pos = 0
        self.trans_out = ""
        self._spans = []  # (char_start, char_end, src_start, src_end) per commit

    @property
    def pending(self):
        return self.src_all[self.expr_pos:].strip()

    def add_commit(self, text, src_start=None, src_end=None):
        if spaced(self.direction) and self.src_all and not self.src_all.endswith(" "):
            self.src_all += " "
        start = len(self.src_all)
        self.src_all += text
        self._spans.append((start, len(self.src_all), src_start, src_end))

    def flush(self, force=False, boundary=False):
        S = self.src_all[self.expr_pos:]
        if not S.strip():
            return None
        if self.decision == "local":
            return self._flush_local(S, force or boundary)
        if not force and not boundary and len(S) < self.write_min:
            return None
        force = force or len(S) >= self.max_s
        res = self.mt.interpret(self.direction, self.src_all[:self.expr_pos],
                                self.trans_out, S, force=force)
        if res.action != "WRITE" or not res.spoken_text:
            return None
        a = self.expr_pos
        self.expr_pos += len(S) if force else self._consumed(S, res.consumed_end)
        if self._already_spoken(res.spoken_text):
            return None
        self.trans_out += res.spoken_text
        return Utterance(res.spoken_text, *self._src_span(a, self.expr_pos))

    def _flush_local(self, S, everything):
        if everything:
            cut = len(S)
        else:
            cut = self._last_clause_end(S)
            if not cut and len(S) >= self.max_s:  # bound the lag, but never split a number
                cut = len(S.rstrip(_NUMERAL)) if S[-1] in _NUMERAL else len(S)
        if not cut:
            return None
        unit = S[:cut].strip()
        try:
            text = self.mt.translate_segment(self.direction, self.src_all[:self.expr_pos].strip(),
                                             self.trans_out, unit)
        except OSError:  # MT down / timed out: keep the source pending, retry on the next flush
            return None
        a = self.expr_pos
        self.expr_pos += cut
        if not text:
            return None
        self.trans_out += text
        return Utterance(text, *self._src_span(a, self.expr_pos))

    def _last_clause_end(self, S):
        ends = [m.end() for m in _CLAUSE_END[self.direction].finditer(S)]
        ends = [e for e in ends if len(S[:e].strip()) >= self.write_min]
        return ends[-1] if ends else 0

    def _consumed(self, S, consumed_end):
        if consumed_end <= 0 or consumed_end >= len(S):
            return len(S)  # no usable cut point: consume all, never stall
        c = consumed_end
        if spaced(self.direction):
            while c > 0 and not S[c - 1].isspace() and not S[c].isspace():
                c -= 1
        return c or len(S)

    def _already_spoken(self, text):
        new = _PUNCT.sub("", text)
        return bool(new) and new in _PUNCT.sub("", self.trans_out[-80:])

    def _src_span(self, a, b):
        """Source time of characters [a, b), interpolated inside the commits at each end."""
        def at(pos, span):
            c0, c1, t0, t1 = span
            if t0 is None or t1 is None:
                return None
            return t0 + (t1 - t0) * (min(max(pos, c0), c1) - c0) / max(1, c1 - c0)

        covered = [s for s in self._spans if s[1] > a and s[0] < b]
        if not covered:
            return None, None
        return at(a, covered[0]), at(b, covered[-1])
