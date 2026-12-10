"""Confucius4-R2T2 (NetEase Youdao; Qwen3-ASR-1.7B fine-tune) as a streaming recognizer with the
same duck-typed surface asr_events() drives sherpa's OnlineRecognizer through.

R2T2's streaming (r2t2/r2t2_asr.py in the official repo): every chunk, re-encode ALL audio of
the current utterance, prompt with the previous output minus its last k tokens as an assistant
prefix, greedy-decode a few new tokens; the new output minus k tokens is committed text. The
model is trained so that this prefix stays stable (append-only output). Runs on mlx-audio's
Qwen3-ASR implementation; mlx is imported lazily so importing this module in a parent process
stays mlx-free.
"""
import numpy as np

from dragoman.langs import spaced

LANGUAGE = {"en": "English", "zh": "Chinese"}
SR = 16000


def rollback(tok, text, k):
    """`text` minus its last k tokens, widening the cut so it never lands inside a character."""
    ids = tok.encode(text)
    while True:
        cut = max(0, len(ids) - k)
        out = tok.decode(ids[:cut]) if cut else ""
        if "\ufffd" not in out or cut == 0:
            return out
        k += 1


def whole_words(text, direction, finished):
    """The committed text can end inside an English word (the rollback is in tokens):
    'Techn', 'formal'. Hold the last word back until a space or the end shows it is whole."""
    if finished or not spaced(direction) or not text or text[-1] in " ,.;:?!":
        return text
    return text[:text.rfind(" ") + 1].rstrip() if " " in text else ""


class _Stream:
    def __init__(self, chunk_samples):
        self.chunk = chunk_samples
        self.buf = np.zeros(0, np.float32)
        self.audio = np.zeros(0, np.float32)
        self.raw = ""     # decoded text; the last k tokens may still change
        self.fixed = ""   # committed text
        self.finished = False

    def accept_waveform(self, sr, audio):
        assert sr == SR
        self.buf = np.concatenate([self.buf, np.asarray(audio, np.float32)])

    def input_finished(self):
        self.finished = True


class R2T2Recognizer:
    def __init__(self, model_dir, direction, chunk_sec=0.16, unfixed_tokens=1, context="",
                 max_new=2, window_sec=None):
        from mlx_audio.stt.utils import load_model
        self.m = load_model(model_dir)
        self.tok = self.m._tokenizer
        self.eos = self.m._eos_token_ids()
        self.direction = direction
        self.language = LANGUAGE[direction]
        self.context = context
        self.chunk = int(chunk_sec * SR)
        self.k = unfixed_tokens
        self.max_new = max_new
        self.window = int(window_sec * SR) if window_sec else None  # re-encode only the last N s

    def create_stream(self):
        return _Stream(self.chunk)

    def is_ready(self, s):
        return len(s.buf) >= s.chunk or (s.finished and len(s.buf) > 0)

    def decode_stream(self, s):
        n = s.chunk if len(s.buf) >= s.chunk else len(s.buf)
        s.audio = np.concatenate([s.audio, s.buf[:n]])
        s.buf = s.buf[n:]
        self._step(s, self.max_new if not s.finished else 64)
        if s.finished and not len(s.buf):
            s.fixed = s.raw  # nothing more is coming: everything is final

    def get_result(self, s):
        return whole_words(s.fixed, self.direction, s.finished and not len(s.buf))

    def final_result(self, s):
        """The utterance ended: decode whatever is buffered plus the held-back tail."""
        if len(s.buf) or not s.raw:
            s.audio = np.concatenate([s.audio, s.buf]); s.buf = s.buf[:0]
        if len(s.audio):
            self._step(s, 64)
        return s.raw

    def is_endpoint(self, s):
        return False  # utterance ends come from the VAD (asr_events)

    def reset(self, s):
        s.__init__(s.chunk)

    def _prompt_ids(self, n_audio, prefix):
        import mlx.core as mx
        p = (f"<|im_start|>system\n{self.context}<|im_end|>\n"
             f"<|im_start|>user\n<|audio_start|>{'<|audio_pad|>' * n_audio}<|audio_end|><|im_end|>\n"
             f"<|im_start|>assistant\nlanguage {self.language}<asr_text>{prefix}")
        return mx.array(self.tok.encode(p, return_tensors="np"))

    def _step(self, s, max_new):
        import mlx.core as mx
        audio = s.audio[-self.window:] if self.window and len(s.audio) > self.window else s.audio
        feats, mask, n_audio = self.m._preprocess_audio(audio)
        prefix = rollback(self.tok, s.raw, self.k)
        emb = self.m._build_inputs_embeds(self._prompt_ids(n_audio, prefix),
                                          self.m.get_audio_features(feats, mask))
        cache = self.m.make_cache()
        logits = self.m._forward_with_embeds(emb, cache)
        gen = []
        for _ in range(max_new):
            tok = int(mx.argmax(logits[:, -1, :], axis=-1).item())
            if tok in self.eos:
                break
            gen.append(tok)
            logits = self.m._forward_with_embeds(self.m.model.embed_tokens(mx.array([[tok]])), cache)
        s.raw = (prefix + self.tok.decode(gen, skip_special_tokens=True)).split("|")[0]
        s.fixed = rollback(self.tok, s.raw, self.k)
