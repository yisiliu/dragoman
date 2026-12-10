"""LocalAgreement-2 policy (Liu et al. 2020; the black-box policy of the CUNI-KIT IWSLT
systems): re-translate the growing source prefix on every ASR update and speak only
the target prefix two consecutive hypotheses agree on. What was spoken is forced as
the prefix of every later hypothesis, so nothing is ever retracted.

Unlike the clause-level Interpreter this can start speaking mid-clause; the price is
one MT call per ASR update. `holdback` drops the last tokens of each hypothesis from
the agreement: an LLM tends to "finish" an unfinished source, and that guess lives
in the tail.
"""
import re

from dragoman.controller import Utterance
from dragoman.langs import pair, spaced


class LocalAgreement:
    def __init__(self, mt, direction, holdback=2, min_growth=0):
        self.mt = mt
        self.min_growth = min_growth  # source characters that must arrive before MT is asked again
        self.direction = pair(direction)
        self.source_spaced = spaced(self.direction.source)   # the two families of rules below:
        self.target_spaced = spaced(self.direction.target)   # space-separated words, or characters
        self.holdback = holdback
        self.history_src = ""   # H: finished utterances
        self.spoken = ""        # Y: everything spoken so far
        self._reset_utterance()

    def _reset_utterance(self):
        self.last_text = ""
        self.offset = 0         # chars of the ASR utterance text already closed as sentences
        self._reset_sentence()

    def _reset_sentence(self):
        self.committed = ""     # spoken part of the current sentence's translation
        self.committed_fresh = True  # nothing of this sentence spoken yet
        self.prev_hyp = None
        self.last_source = None
        self.sent_start = None

    def update(self, text, now, final=False):
        """`text` is the full ASR hypothesis of the current ASR utterance so far; `final`
        means the recognizer ended that utterance (the next one starts from scratch)."""
        text = self._clean(text)
        self.last_text = text
        # punctuation at the start of a sentence closes the one before: the recognizer prints the
        # full stop once the next sentence begins, and the idle rule may have closed it by then
        while self.offset < len(text) and text[self.offset] in self._LEADING:
            self.offset += 1
        spoken = []
        while True:  # sentences that closed inside the source: speak each in full, in order
            end = self._first_sentence_end(text[self.offset:])
            if end is None:
                break
            start = self.offset
            spoken.append(self._advance(text[start:start + end].strip(), now, True, start + end))
            if self.offset == start:  # MT was unreachable; retry on the next update
                break
        spoken.append(self._advance(text[self.offset:].strip(), now, final, len(text)))
        if final:
            self._reset_utterance()
        spoken = [u for u in spoken if u]
        if len(spoken) <= 1:
            return spoken[0] if spoken else None
        raw = "".join(u.raw for u in spoken)
        return Utterance(raw.strip(), spoken[0].src_start, now, raw=raw)

    def skip(self):
        """Give up on what was heard so far: the next update translates only what follows it."""
        self.offset = len(self.last_text)
        self._reset_sentence()

    def idle(self, now):
        """The speaker went quiet: say whatever is still unspoken."""
        if not self.last_source:
            return None
        return self._advance(self.last_source, now, True, len(self.last_text))

    # by whether the source is written with spaces
    _SENTENCE_END = {True: re.compile(r"(?<!\d)[.?!][\"')]?\s+(?=[A-ZÁÉÍÓÚÑÜ¿¡])"), False: re.compile(r"[。？！]")}

    def _first_sentence_end(self, rest):
        m = self._SENTENCE_END[self.source_spaced].search(rest, 8)
        return m.end() if m and rest[m.end():].strip() else None

    @staticmethod
    def _clean(text):
        """Drop punctuation that belongs to the previous utterance (a streaming punctuator
        emits the full stop once the next sentence starts) and the spaces some recognizers
        put after Chinese punctuation."""
        text = re.sub(r"([，。？！；：、])\s+", r"\1", text)
        return text.lstrip(LocalAgreement._LEADING)

    _LEADING = "，。？！；：、,.?!;: "

    def _advance(self, source, now, close, consumed):
        close = close or self._sentence_closed(source)
        if not source or (source == self.last_source and not close):
            return None
        if (not close and self.last_source is not None
                and len(source) - len(self.last_source) < self.min_growth
                and source.startswith(self.last_source)):
            return None  # too little new source to change the translation: save the MT call
        if self.sent_start is None:
            self.sent_start = now
        try:
            hyp = self.mt.translate_prefix(self.direction, self.history_src, self.spoken,
                                           source, self.committed, close)
        except OSError:  # MT down / timed out: try again on the next update
            return None
        self.last_source = source
        if not hyp.startswith(self.committed):
            hyp = self.committed + hyp
        agreed = hyp if close else self._agreement(self.prev_hyp, hyp)
        self.prev_hyp = hyp
        new = agreed[len(self.committed):]
        self.committed = agreed
        utt = self._speak(new, now) if new.strip() else None
        if close:  # rotate: the finished sentence becomes context for the next one
            self.history_src = (self.history_src + " " + source).strip()
            self.offset = consumed
            self._reset_sentence()
        return utt

    def _sentence_closed(self, source):
        if len(source) < 8:
            return False
        if not self.source_spaced:
            return source[-1] in "。？！"
        return source[-1] in ".?!" and not source[-2].isdigit()

    def _speak(self, new, now):
        # keep the increment exactly as it sits in the hypothesis: "2." + "8 million" and
        # "afternoon" + ", colleagues" must join without a space, "and" + " Turkish" with one
        raw = new if self.spoken and not self.committed_fresh else new.lstrip()
        if self.committed_fresh and self.spoken and self.target_spaced:
            raw = " " + raw
        self.committed_fresh = False
        self.spoken += raw
        return Utterance(new.strip(), self.sent_start, now, raw=raw)

    def _agreement(self, a, b):
        if a is None:
            return self.committed
        ta, whole = self._units(a), self._units(b)
        tb = whole
        if self.holdback:
            ta, tb = ta[:-self.holdback], tb[:-self.holdback]
        n = 0
        while n < len(ta) and n < len(tb) and ta[n] == tb[n]:
            n += 1
        agreed = "".join(tb[:n])
        # `whole`, not `tb`: the unit that continues the word may be the held-back one ("201" + "7")
        if self.target_spaced and n < len(whole) and not whole[n][:1].isspace():
            agreed = agreed[:agreed.rfind(" ") + 1]  # the next unit continues this word
        agreed = agreed.rstrip()
        if not b.startswith(agreed):  # pieces that split a character do not re-join cleanly
            return self.committed
        return agreed if len(agreed) > len(self.committed) else self.committed

    def _units(self, text):
        """Agreement units: the MT model's own tokens when it can tell us (the forced
        prefix then always ends on a token boundary - a cut inside 困难 made the model
        continue with 困的), else characters (zh) / space-led words (en)."""
        if hasattr(self.mt, "pieces"):
            return self.mt.pieces(text)
        if not self.target_spaced:
            return list(text)
        words = text.split(" ")
        return words[:1] + [" " + w for w in words[1:]]


class SpeechChunker:
    """Groups the policy's small text increments into units worth synthesizing: TTS on
    two-word fragments sounds choppy and drifts. Release at punctuation once there are
    `min_units` (zh characters / en words), or unconditionally at `max_units`.
    With `eager_units`, also release whatever has piled up to that size when the caller says
    the listener is about to hear silence (`starving`): waiting for the comma then only adds
    delay - the committed text sat in here for 3s of a 6s ear-voice span."""

    _BREAK = "，。；：？！,.;:?!"

    def __init__(self, lang, min_units, max_units, eager_units=0):
        self.lang = lang
        self.min_units = min_units
        self.max_units = max_units
        self.eager_units = eager_units
        self.buf = ""

    def push(self, text, starving=False):
        """`text` is appended as is: the caller keeps or omits the leading space."""
        self.buf = (self.buf + text) if self.buf else text.lstrip(self._BREAK + "、 ")
        cut = max((i + 1 for i, c in enumerate(self.buf) if self._breaks_at(i)
                   and self._units(self.buf[:i + 1]) >= self.min_units), default=0)
        size = self._units(self.buf)
        eager = starving and self.eager_units and size >= self.eager_units
        if not cut and eager:  # the end of a sentence is the place to stop, however short; a comma is not:
            # "热情，" and "技术，" as units of their own made the interpretation sound chopped
            cut = max((i + 1 for i in range(len(self.buf)) if self.buf[i] in "。？！.?!" and self._breaks_at(i)),
                      default=0)
        if not cut and (size >= self.max_units or eager) \
                and not self.buf[-1].isdigit() and not self._inside_number(len(self.buf) - 1):
            cut = len(self.buf)
        if not cut:
            return []
        unit, rest = self.buf[:cut].strip(), self.buf[cut:]
        self.buf = rest.lstrip(self._BREAK + "、 ")
        return [unit]

    def _breaks_at(self, i):
        return self.buf[i] in self._BREAK and not self._inside_number(i)

    def _inside_number(self, i):
        """'.' / ',' right after a digit and before a digit - or before nothing yet: "2." may
        still become "2.8"."""
        return (self.buf[i] in ".," and i > 0 and self.buf[i - 1].isdigit()
                and (i + 1 == len(self.buf) or self.buf[i + 1].isdigit()))

    def close(self):
        unit, self.buf = self.buf.strip(), ""
        return [unit] if unit else []

    def _units(self, text):
        return len(text.split()) if spaced(self.lang) else len(text)


def supersede(events):
    """Of ASR events that piled up while the controller was busy, keep what still matters:
    every final, and a partial only if nothing newer follows it in the same utterance."""
    kept = []
    for ev in events:
        if kept and kept[-1]["type"] == "partial":
            kept.pop()
        kept.append(ev)
    return kept


class LaSession:
    """ASR events in, speakable units out: LocalAgreement + SpeechChunker + the idle rule.
    Shared by the file-replay pipeline and the live loop. Times are source-clock seconds."""

    def __init__(self, mt, direction, holdback, idle_sec, speak_units, min_growth=0, eager=(0, 0.0),
                 queued=lambda: 0.0):
        """`eager` = (units, seconds): hand over that many units without waiting for
        punctuation when no more than `seconds` of audio are still to be heard; `queued()`
        tells how many seconds that is right now."""
        self.la = LocalAgreement(mt, direction, holdback=holdback, min_growth=min_growth)
        self.chunker = SpeechChunker(pair(direction).target, *speak_units, eager_units=eager[0])
        self.eager_within = eager[1]
        self.queued = queued
        self.idle_sec = idle_sec
        self.last_partial = None
        self.unit_start = None
        self.last_emit = None

    def on_partial(self, text, src):
        self.last_partial = src
        was_open = self.la.last_source is not None or bool(text.strip())
        utt = self.la.update(text, src)
        return self._units(utt, src, closed=was_open and self.la.last_source is None)

    def on_final(self, text, src):
        self.last_partial = None
        return self._units(self.la.update(text, src, final=True), src, closed=True)

    def skip(self):
        """Cancel: drop what is held for the next unit and what was heard of the current sentence."""
        self.la.skip()
        self.chunker.buf = ""
        self.last_partial = self.unit_start = None

    def on_tick(self, src_now):
        if self.last_partial is None:
            return self._units(None, src_now, closed=False)
        if src_now - self.last_partial < self.idle_sec:
            return self._units(None, src_now, closed=False)
        self.last_partial = None
        return self._units(self.la.idle(src_now), src_now, closed=True)

    def _units(self, utt, src, closed):
        texts = self.chunker.push(utt.raw if utt else "", starving=self.queued() <= self.eager_within)
        if utt and self.unit_start is None:
            # source heard since the previous emission (or since the sentence began)
            self.unit_start = max(utt.src_start, self.last_emit) if self.last_emit else utt.src_start
        if utt:
            self.last_emit = src
        if closed:
            texts += self.chunker.close()
        out = [Utterance(t, self.unit_start if self.unit_start is not None else src, src) for t in texts]
        if out:  # whatever is still held back was heard about now
            self.unit_start = src if self.chunker.buf else None
        return out
