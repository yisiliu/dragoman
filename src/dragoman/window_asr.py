"""An offline recognizer made to stream: every `step` seconds the utterance so far is recognized again.

Experimental, opt in with DRAGOMAN_ASR_DIR=<a sherpa-onnx nemo-parakeet-tdt directory>; English only. Measured with
Parakeet TDT 0.6B v2 against the streaming Nemotron (docs/TECH-STACK.md, 2026-12-14): a pass costs a quarter of real
time on 4 threads and the end-to-end gates hold, but it is not a better product yet. FLEURS 100 (read sentences):
WER 5.6-5.9% against 13.1%, judge 85.0 against 79.1 only with `stop_age` 0.5, 76.8 without. A 16-minute lecture:
WER 12.5% against 12.1%, judge 79.0 against 77.9 (noise).

The model, not the VAD, says where the audio is cut:
- a sentence it has closed and gone past in two passes running is frozen: its text stays in front of every later
  hypothesis, its audio leaves the window, cut at the next word's own timestamp. Cut by the VAD instead (which misses
  pauses on quiet recordings) the same model scored 69 on FLEURS 30 where its whole-sentence ceiling is 91;
- the utterance ends when the last word is `pause` seconds old and two passes agree, and the audio after that word is
  kept: the next sentence may have begun without the model saying so yet;
- the model puts a full stop after whatever it is given, so the last one is dropped from a partial ("11:35." came a
  breath before "p.m."). `stop_age` lets it through once the last word is that old, so the policy can finish the
  sentence before the final: on FLEURS that took major omissions from 31 to 8 of 100, but a slow reader pauses half a
  second inside sentences and the fixture came out in 40 fragments ("责任/职责。") instead of 20 units. Off by default.

Same surface as a sherpa-onnx online recognizer, as r2t2_asr has; `own_endpoints` tells asr_events to leave the
utterance ends to `is_endpoint`.
"""
import glob
import re

import numpy as np

SR = 16000
TAIL = re.compile(r"[\s.,!?;:。，！？；：、…]+$")


def sentence_end(tokens, at_least=2):
    """Index of the last token that closes a sentence the model has already gone past: a full stop, question or
    exclamation mark followed by `at_least` more words, the first one capitalised ("p.m." and "12.5" are not)."""
    best = None
    for i, tok in enumerate(tokens[:-1]):
        nxt = tokens[i + 1]
        if tok.strip() in (".", "?", "!") and nxt[:1] == " " and nxt[1:2].isupper() \
                and sum(t[:1] == " " for t in tokens[i + 1:]) >= at_least:
            best = i
    return best


class _Stream:
    def __init__(self):
        self.audio = np.zeros(0, np.float32)   # the window: everything not yet frozen or ended
        self.base = 0          # stream position of audio[0], in samples
        self.fresh = 0         # samples received since the last pass
        self.opened = 0        # where this utterance began
        self.frozen = ""       # sentences already cut out of the window
        self.rest = ""         # the last pass's text for the window, with the model's closing punctuation
        self.agree = False     # the last two passes gave the same text
        self.last = None       # when the last word began, seconds into the window
        self.finished = False

    @property
    def fed(self):
        return self.base + len(self.audio)

    def accept_waveform(self, sr, audio):
        assert sr == SR
        audio = np.asarray(audio, np.float32)
        self.audio = np.concatenate([self.audio, audio])
        self.fresh += len(audio)

    def input_finished(self):
        self.finished = True

    def cut(self, n):
        n = max(0, min(len(self.audio), n))
        self.audio, self.base = self.audio[n:], self.base + n
        if self.last is not None:
            self.last -= n / SR


class WindowRecognizer:
    own_endpoints = True

    def __init__(self, model_dir, threads=4, **kw):
        import sherpa_onnx

        def part(name):  # fp32 when present
            return sorted(glob.glob(f"{model_dir}/{name}*.onnx"), key=lambda f: ("int8" in f, f))[0]

        self.model = sherpa_onnx.OfflineRecognizer.from_transducer(
            encoder=part("encoder"), decoder=part("decoder"), joiner=part("joiner"), tokens=f"{model_dir}/tokens.txt",
            num_threads=threads, model_type="nemo_transducer")
        self.setup(**kw)

    def setup(self, step=0.56, pause=1.0, stop_age=0.0, rule3=15.0, longest=25.0):
        self.step, self.pause, self.stop_age, self.rule3, self.longest = int(step * SR), pause, stop_age, rule3, longest

    def transcribe(self, audio, offset):
        """-> (tokens, seconds into `audio` at which each begins)"""
        st = self.model.create_stream()
        st.accept_waveform(SR, np.ascontiguousarray(audio))
        self.model.decode_stream(st)
        return list(st.result.tokens), list(st.result.timestamps)

    def create_stream(self):
        return _Stream()

    def is_ready(self, s):
        return s.fresh >= self.step or (s.finished and s.fresh > 0)

    def decode_stream(self, s):
        s.fresh = 0
        tokens, times = self.transcribe(s.audio, s.base)
        text = "".join(tokens).strip()
        if not text:
            if not s.frozen:   # nobody has spoken: the model's own empty answer trims the silence
                s.cut(len(s.audio) - SR // 2)
                s.opened = s.base
            s.rest, s.agree, s.last = "", False, None
            return
        k = sentence_end(tokens)
        if k is not None:
            sent = "".join(tokens[:k + 1]).strip()
            if s.rest.startswith(sent):
                n = int(max(times[k] + 0.08, times[k + 1] - 0.3) * SR)
                s.frozen += sent + " "
                tokens, times = tokens[k + 1:], [t - n / SR for t in times[k + 1:]]
                s.cut(n)
                s.rest = s.rest[len(sent):].strip()
                text = "".join(tokens).strip()
        s.agree, s.rest, s.last = text == s.rest, text, times[-1]

    def _age(self, s):
        """Seconds since the last word began."""
        return len(s.audio) / SR - s.last if s.last is not None else 0.0

    def get_result(self, s):
        rest = s.rest if self.stop_age and self._age(s) >= self.stop_age else TAIL.sub("", s.rest)
        return (s.frozen + rest).strip()

    def final_result(self, s):
        return (s.frozen + s.rest).strip()

    def is_endpoint(self, s):
        if not (s.frozen or s.rest):
            return False
        length = (s.fed - s.opened) / SR
        age = self._age(s)
        return length >= self.longest or (s.agree and (age >= self.pause or (length >= self.rule3 and age >= 0.4)))

    def reset(self, s):
        # what came after the last word stays: the next sentence may have begun without the model saying so yet
        s.cut(int((s.last + 0.3) * SR) if s.last is not None else len(s.audio))
        s.opened, s.frozen, s.rest, s.agree, s.last = s.base, "", "", False, None
