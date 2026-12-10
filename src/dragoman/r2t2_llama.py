"""Confucius4-R2T2 on the CPU through llama.cpp, with the same recognizer surface as r2t2_asr.

Same algorithm as dragoman/r2t2_asr.py (re-transcribe the utterance, force the previous output
minus k tokens, decode a few new tokens), but the audio goes to llama-server as FIXED 1s pieces
plus a growing tail (1-2s). The audio encoder is piece-local (whole-8s and 4x2s gave identical text),
so every completed piece hashes the same on the next step and llama.cpp's prompt cache reuses
its KV: a step costs ~0.13s on the CPU (168 cached / 26 new tokens) instead of 0.6s. Zero GPU.

Server: llama-server -m <R2T2 gguf> --mmproj <mmproj gguf> -ngl 0 --no-mmproj-offload -np 1
"""
import base64
import io
import json
import urllib.request

import numpy as np
import soundfile as sf

from dragoman.r2t2_asr import LANGUAGE, SR, _Stream, rollback, whole_words

_EOS_MARK = "<|im_end|>"


class ServerTokenizer:
    """The model's tokenizer through llama-server's /tokenize and /detokenize, so the
    rollback is exact in tokens as in r2t2_asr (a whole-word rollback made the model spend
    its 2-token budget re-emitting the word and never advance)."""

    def __init__(self, base):
        self.base = base

    def _post(self, path, payload):
        req = urllib.request.Request(self.base + path, data=json.dumps(payload).encode(),
                                     headers={"Content-Type": "application/json"})
        return json.load(urllib.request.urlopen(req, timeout=10))

    def encode(self, text):
        return self._post("/tokenize", {"content": text})["tokens"]

    def decode(self, ids):
        return self._post("/detokenize", {"tokens": ids})["content"]


class R2T2LlamaRecognizer:
    def __init__(self, url, direction, chunk_sec=0.24, unfixed_tokens=1, context="", max_new=3,
                 window_sec=8.0, piece_sec=1.0):
        self.url = url.rstrip("/") + "/v1/chat/completions"
        self.tok = ServerTokenizer(url.rstrip("/"))
        self.piece = int(piece_sec * SR)
        self.direction = direction
        self.language = LANGUAGE[direction]
        self.context = context
        self.chunk = int(chunk_sec * SR)
        self.k = unfixed_tokens
        self.max_new = max_new
        self.window = int(window_sec * SR)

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
            s.fixed = s.raw

    def get_result(self, s):
        return whole_words(s.fixed, self.direction, s.finished and not len(s.buf))

    def final_result(self, s):
        if len(s.buf) or not s.raw:
            s.audio = np.concatenate([s.audio, s.buf]); s.buf = s.buf[:0]
        if len(s.audio):
            self._step(s, 64)
        return s.raw

    def is_endpoint(self, s):
        return False

    def reset(self, s):
        s.__init__(s.chunk)

    @staticmethod
    def _wav(a):
        buf = io.BytesIO()
        sf.write(buf, a, SR, format="WAV", subtype="PCM_16")
        return base64.b64encode(buf.getvalue()).decode()

    def _pieces(self, audio):
        """Fixed pieces (cache-stable) + a tail of 1-2 pieces, over the last `window` seconds.
        The tail must never be a lone fragment: the encoder is piece-local, so a 240ms piece
        on its own has no context and its features are garbage (FLEURS WER 55% when it was)."""
        P = self.piece
        if len(audio) > self.window:
            # drop whole pieces from the front so the boundaries of the kept pieces do not move
            drop = ((len(audio) - self.window) // P + 1) * P
            audio = audio[drop:]
        n_fixed = max(0, (len(audio) - 1) // P - 1) if len(audio) > P else 0
        pieces = [audio[i * P:(i + 1) * P] for i in range(n_fixed)]
        pieces.append(audio[n_fixed * P:])
        return [p for p in pieces if len(p) >= SR // 10]  # llama.cpp rejects very short audio

    def _step(self, s, max_new):
        prefix = rollback(self.tok, s.raw, self.k)
        content = [{"type": "input_audio", "input_audio": {"data": self._wav(p), "format": "wav"}}
                   for p in self._pieces(s.audio)]
        if not content:
            return
        messages = [{"role": "system", "content": self.context},
                    {"role": "user", "content": content},
                    {"role": "assistant", "content": f"language {self.language}<asr_text>{prefix}"}]
        body = {"model": "x", "messages": messages, "temperature": 0, "max_tokens": max_new}
        req = urllib.request.Request(self.url, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        out = json.load(urllib.request.urlopen(req, timeout=60))["choices"][0]["message"]["content"]
        out = out.split("<asr_text>")[-1] if "<asr_text>" in out else out  # server may echo the prefill
        if not out.startswith(prefix):
            out = prefix + out
        s.raw = out.replace(_EOS_MARK, "").split("|")[0]
        s.fixed = rollback(self.tok, s.raw, self.k)
