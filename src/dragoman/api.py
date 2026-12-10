"""Live interpretation as a library: feed 16 kHz mono PCM in, read interpreted audio out.

    li = LiveInterpreter("en", layout="stereo", on_text=print)   # you speak English, hear Chinese
    li.start()
    li.feed(pcm16k_float32)        # from a microphone callback, a socket, a file...
    frames = li.read(2400)         # [frames, channels] float32 at 24 kHz, driven by YOUR output clock
    li.close()

layout: "stereo" = left the source as it came in, right the interpretation;
        "dual"   = interpretation on both channels; "mono" = one channel.
on_text gets {"kind": "partial"|"final"|"interp", "text": ..., "src": seconds} as they happen.
glossary: path of a `source term<TAB>translation` file (dragoman/glossary.py); the recognizer is
biased towards the source terms and the translator is told the translations.
Everything model-related comes from profiles.profile("live", direction); pass `profile`
as a complete dict to change it: start from profiles.profile("live", direction) and edit keys.

Process layout: ASR in a spawn child, TTS in another (both mlx-free in this process),
MT over HTTP; the controller runs on a thread started by start().
"""
import multiprocessing as mp
import os
import queue
import threading
import time

import numpy as np
from scipy.signal import resample_poly

from dragoman.asr_worker import run_asr_worker
from dragoman.config import clone_ref, clone_setup
from dragoman.glossary import load as load_glossary
from dragoman.la_policy import LaSession, supersede
from dragoman.mixer import Mixer
from dragoman.mt_client import MtClient
from dragoman.profiles import profile as _profile
from dragoman.tempo import tempo_for
from dragoman.tts_worker import InProcessTTS, TtsProcess

SR_IN, SR_OUT = 16000, 24000


class LiveInterpreter:
    def __init__(self, direction, layout="stereo", on_text=None, clone_audio=None, clone_text=None,
                 profile=None, idle_flush_sec=None, glossary=None, voices=None):
        """`voices`: "pool" / "speaker" / "fixed", default config.PRODUCT["voices"]; with a
        reference recording that one voice says everything."""
        self.direction = direction
        self.target = "zh" if direction == "en" else "en"
        self.cfg = profile or _profile("live", direction)
        self.layout = layout
        self.glossary = glossary
        self.on_text = on_text or (lambda ev: None)
        self.mixer = Mixer(layout, SR_OUT)
        self.clone = (clone_setup(clone_audio, clone_text, self.target) if clone_audio else clone_ref(self.target))
        self.voices = "" if clone_audio or voices == "fixed" else voices or self.cfg["voices"]
        self._caster = None
        self.idle_flush = idle_flush_sec or self.cfg["idle_sec"]
        self._src_fed = 0.0
        self._stop = threading.Event()

    # ---- lifecycle ----
    def start(self):
        from dragoman import mt_server
        mt_server.ensure()
        cfg = self.cfg
        ctx = mp.get_context("spawn")
        self._asr_in, self._asr_out = ctx.Queue(maxsize=256), ctx.Queue()
        self._asr = ctx.Process(target=run_asr_worker, daemon=True,
                                args=(self._asr_in, self._asr_out, self.direction, cfg["rule2"], cfg["rule3"],
                                      None, cfg["waitk"], cfg["min_chars"], cfg["asr_dir"], self.glossary))
        self._asr.start()
        mt = MtClient(f"http://127.0.0.1:{cfg['mt_port']}/v1/chat/completions", style=cfg["mt_style"],
                      glossary=load_glossary(self.glossary) if self.glossary else ())
        tts_kw = dict(clone_audio=self.clone[0], clone_text=self.clone[1], temperature=cfg["tts_temperature"],
                      rep_penalty=cfg["tts_rep_penalty"], context_chain=cfg["tts_context_chain"],
                      ref_max_tempo=cfg["tts_ref_max_tempo"], trim_head=cfg["tts_trim_head"])
        self._tts = (TtsProcess if cfg["tts_process"] else InProcessTTS)(cfg["tts_model"], **tts_kw)
        if self.voices:
            from dragoman.voices import VoiceCaster
            self._caster = VoiceCaster(self.target, self.voices)
        self._session = LaSession(
            mt, self.direction, cfg["holdback"], cfg["idle_sec"], cfg["speak_units"], cfg["min_growth"],
            eager=cfg["speak_eager"],
            queued=lambda: float("inf") if self._tts.busy() else self.mixer.backlog())
        self._seq = 0
        self._thread = threading.Thread(target=self._controller, daemon=True)
        self._thread.start()
        return self

    def close(self, drain=True):
        """Stop taking audio; with drain=True say what was already heard before returning."""
        self._asr_in.put((np.zeros(SR_IN, np.float32), self._src_fed))  # a second of silence closes the utterance
        self._asr_in.put(None)
        self._thread.join(timeout=30)
        if drain:
            self._tts.drain()
        self._tts.close()
        self._asr.terminate()
        self._asr_in.cancel_join_thread()
        self._asr_out.cancel_join_thread()

    # ---- audio in / out ----
    def feed(self, pcm16k):
        pcm = np.asarray(pcm16k, np.float32).ravel()
        if self._caster:
            self._caster.feed(pcm)
        self._asr_in.put((pcm, self._src_fed))
        self._src_fed += len(pcm) / SR_IN
        if self.layout == "stereo":
            self.mixer.add_source(resample_poly(pcm, 3, 2).astype(np.float32))

    def read(self, frames):
        return self.mixer.read(frames)

    def backlog(self):
        return self.mixer.backlog()

    # ---- internals ----
    def _say(self, units):
        for u in units:
            self._seq += 1
            voice = self._caster.voice() if self._caster else None
            self.on_text({"kind": "interp", "text": u.text, "src": u.src_start,
                          "voice": os.path.basename(voice[0]) if voice else None})
            self._tts.synth(self._seq, self.target, u.text, lambda _s, pcm, _f: self.mixer.add_interp(pcm),
                            tempo_for(self.mixer.backlog(), self.cfg["tts_max_tempo"]), voice)

    def _controller(self):
        src_seen = (0.0, time.perf_counter())
        done = False
        while not done:
            try:
                batch = [self._asr_out.get(timeout=0.2)]
            except queue.Empty:
                if not self._asr.is_alive():
                    return
                self._say(self._session.on_tick(src_seen[0] + time.perf_counter() - src_seen[1]))
                continue
            while True:
                try:
                    batch.append(self._asr_out.get_nowait())
                except queue.Empty:
                    break
            evs = []
            for ev in batch:
                if ev["type"] == "asr_done":
                    done = True
                elif ev["type"] in ("partial", "final"):
                    evs.append(ev)
            for ev in supersede(evs):
                src_seen = (ev["src"], time.perf_counter())
                self.on_text({"kind": ev["type"], "text": ev["text"], "src": ev["src"]})
                if ev["type"] == "partial":
                    self._say(self._session.on_partial(ev["text"], ev["src"]))
                else:
                    self._say(self._session.on_final(ev["text"], ev["src"]))
        self._say(self._session.on_tick(float("inf")))
