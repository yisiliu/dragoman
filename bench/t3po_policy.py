"""Confucius4-T3PO (NetEase Youdao, Apache-2.0) as the read/write policy AND the translator:
the model sees the committed source-target pairs and the uncommitted source buffer, and
answers with nothing (wait) or with the next target segment, which is never revised.
One call per ASR update, like LocalAgreement, but no re-translation and no agreement lag.

The prompt, the history format and the forcing rules follow the official runner
(github.com/netease-youdao/Confucius4-T3PO, inference/prompts.py, translation.py,
latency.py, glossary.py): they are the model's interface, not ours to reword.

Same surface as LocalAgreement (update / idle), so simbench and LaSession can swap it in.
"""
import json
import urllib.request

from dragoman.controller import Utterance
from dragoman.la_policy import LocalAgreement

_PROMPT = """### Role
You are a professional {role} simultaneous interpreter for live streaming and ASR speech translation, with strict requirements for low latency, high coherence, and natural fluency.

### Context Format
- The conversation history is provided in <STREAMING_HISTORY>, structured as:
  source_text¦translated_text§source_text¦translated_text§...
- The last segment of <STREAMING_HISTORY> is the latest input awaiting translation.

### Input
- The latest chunk from a live ASR speech stream.
- ASR artifacts (fillers, stutters, repetitions) should be ignored.

### Rules
- Output nothing if the available context is still ambiguous.
- Otherwise, output the translation of what has become sufficiently clear.
  Do not assume linear or word-by-word correspondence — reorder and restructure
  as needed for a natural output.
- The new translation must read smoothly as a continuation of the preceding
  translated text.
- Output the translation directly, with no prefix, suffix, or extra markers."""
_ROLE = {"zh": "Chinese-to-English", "en": "English-to-Chinese"}

_GLOSSARY_HEAD = (
    "### Terminology (reference only)\n"
    "If any of the following terms occurs in the CURRENT source input, render it with the "
    "specified translation for consistency. This list is a glossary reference, NOT source "
    "text to translate and NOT already-delivered history.\n"
    "Use a term ONLY where it genuinely occurs in the input you are translating, and keep the "
    "rest of the sentence in {keep}. This list only chooses the wording "
    "of an existing term — never let it add, drop, repeat, or restructure content, {extra}and never "
    "let it replace a non-term phrase that happens to contain the term's wording.\n"
    "⚠️ Caution: A term's source form may coincidentally appear as a substring of a longer "
    "word or phrase. Only apply the specified translation when the term is used independently "
    "with its intended meaning — do NOT force-apply it to unrelated substrings or different "
    "senses:")
_GLOSSARY_FILL = {
    "zh": dict(keep="its original natural English", extra=""),
    "en": dict(keep="natural Chinese word order",
               extra="never let it change the meaning of the surrounding sentence, "),
}


def user_message(direction, history, current, terms=()):
    """The glossary block sits after the history, and only when a term occurs in the buffer,
    so the request stays byte-identical up to there and the prompt cache keeps working."""
    squeezed = current.replace(" ", "")
    hits = [(s, t) for s, t in terms
            if (s.replace(" ", "") in squeezed if len(s.replace(" ", "")) >= 3 else s in current)]
    block = ""
    if hits:
        lines = "\n".join(f"- {s} -> {t}" for s, t in hits)
        block = f"\n{_GLOSSARY_HEAD.format(**_GLOSSARY_FILL[direction])}\n{lines}\n"
    return (f"{_PROMPT.format(role=_ROLE[direction])}\n\n<STREAMING_HISTORY>\n{history}\n{block}\n"
            f"<CURRENT_INPUT>\n{current}")


class T3po:
    def __init__(self, complete, direction, force_units=20, history_window=30, terms=()):
        """`complete(user_message, force) -> str`; with `force` the reply must not be empty.
        `force_units`: source units (zh characters / en words) in the buffer at which the
        model is no longer allowed to wait (the official runner's default is 20)."""
        self.complete = complete
        self.direction = direction
        self.force_units = force_units
        self.history_window = history_window
        self.terms = terms
        self.history = []       # committed (source, target) pairs
        self.spoken = False
        self._reset_utterance()

    def _reset_utterance(self):
        self.consumed = 0       # chars of the ASR utterance text already committed
        self.text = ""
        self.asked = None       # the buffer the model last answered "wait" to
        self.buf_start = None   # source time the current buffer began

    def update(self, text, now, final=False):
        """`text` is the full ASR hypothesis of the current utterance so far."""
        self.text = LocalAgreement._clean(text)
        utt = self._step(now, final)
        if final:
            self._reset_utterance()
        return utt

    def idle(self, now):
        """The speaker went quiet: the buffer will not grow, so translate it."""
        return self._step(now, True)

    def _step(self, now, close):
        buf = self.text[self.consumed:].strip()
        if not close and self.direction == "en":
            # a streaming recognizer shows half a word ("dous" before "doused"); committing it
            # would leave the other half as the start of the next buffer
            buf = buf.rsplit(None, 1)[0] if " " in buf else ""
        if not buf or (buf == self.asked and not close):
            return None
        if self.buf_start is None:
            self.buf_start = now
        force = close or self._units(buf) >= self.force_units
        try:
            out = self.complete(user_message(self.direction, self._history_text(), buf, self.terms), force)
        except OSError:  # server down / timed out: try again on the next update
            return None
        out = out.replace("<|im_end|>", "").replace("¦", "｜").replace("§", "；").strip()
        if not out:
            self.asked = buf
            return None
        self.history.append((buf.replace("¦", "｜").replace("§", "；"), out))
        self.history = self.history[-self.history_window:] if self.history_window else []
        self.consumed += self.text[self.consumed:].index(buf) + len(buf)
        self.asked = None
        start, self.buf_start = self.buf_start, None
        raw = (" " if self.spoken and self.direction == "zh" else "") + out
        self.spoken = True
        return Utterance(out, start, now, raw=raw)

    def _history_text(self):
        return "".join(f"{s}¦{t}§" for s, t in self.history)

    def _units(self, buf):
        return len(buf.split()) if self.direction == "en" else sum(not c.isspace() for c in buf)


# Qwen2.5 <|endoftext|> / <|im_end|>: either one ends the reply, and an empty reply is "wait"
STOP_IDS = (151643, 151645)
# the operating points the model card reports; tau moves the wait/translate decision on the
# first token as a logit bias of -tau on the stop tokens (the second scaled by 1.05)
TAU = {"low": 0.9375009536743164, "native": 0.0, "high": -0.39}


class T3poClient:
    """`complete` for T3po over a llama-server chat endpoint."""

    def __init__(self, url, tau=0.0, max_tokens=128):
        self.url = url
        self.tau = tau
        self.max_tokens = max_tokens

    def __call__(self, message, force):
        messages = [{"role": "system", "content": "You are a helpful assistant."},
                    {"role": "user", "content": message}]
        bias = {} if not self.tau else {str(STOP_IDS[0]): -self.tau, str(STOP_IDS[1]): -self.tau * 1.05}
        out = self._ask(messages, self.max_tokens, bias)
        if out.strip() or not force:
            return out
        # llama-server has no min_tokens: take one token with the stop tokens ruled out,
        # then let the model continue from it unconstrained
        first = self._ask(messages, 1, {str(i): -100 for i in STOP_IDS})
        rest = self._ask(messages + [{"role": "assistant", "content": first}], self.max_tokens, {})
        return rest if rest.startswith(first) else first + rest

    def _ask(self, messages, max_tokens, bias):
        # repetition penalty 1.05 over the whole sequence is part of the published calibration
        body = {"messages": messages, "temperature": 0, "max_tokens": max_tokens, "cache_prompt": True,
                "repeat_penalty": 1.05, "repeat_last_n": 8192}
        if bias:
            body["logit_bias"] = bias
        req = urllib.request.Request(self.url, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.load(resp)["choices"][0]["message"]["content"] or ""
