"""Live interpretation as a library: feed 16 kHz mono PCM in, read interpreted audio out.

    li = LiveInterpreter("en-zh", layout="stereo", on_text=print)   # you speak English, hear Chinese
    li.start()
    li.feed(pcm16k_float32)        # from a microphone callback, a socket, a file...
    frames = li.read(2400)         # [frames, channels] float32 at 24 kHz, driven by YOUR output clock
    li.close()

direction: "source-target" ("en-zh"), or anything else dragoman.langs.pair() takes.
layout: "stereo" = left the source as it came in, right the interpretation;
        "dual"   = interpretation on both channels; "mono" = one channel.
on_text gets {"kind": "partial"|"final"|"interp", "text": ..., "src": seconds} as they happen.
glossary: path of a `source term<TAB>translation` file (dragoman/glossary.py); the recognizer is
biased towards the source terms and the translator is told the translations.
          Or a kept glossary (dragoman/glossaries.py), by its id or as its terms
          [{"en": ..., "zh": ...}]: each direction then uses its own side, also after switch().
Everything model-related comes from profiles.profile("live", direction); `profile` is a dict
of the keys to change (`{"holdback": 2}`), laid over it.
cancel() drops everything not heard yet (queued audio, units being synthesized, the sentence in
progress); switch(direction) changes the languages without reloading the TTS or the translator.
When the voice starts taking long over each unit (something else is on the GPU) on_text gets
{"kind": "pace", "slow": True}, and False when it has caught up (pace.py); `slow` says which.
If the recognizer process dies, on_text gets {"kind": "error", "text": ...}, `error` is set and
feed() raises it.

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
from dragoman.glossaries import held as held_glossary, of as glossary_of
from dragoman.i18n import t
from dragoman.la_policy import LaSession, supersede
from dragoman.langs import pair
from dragoman.mixer import Mixer
from dragoman.mt_client import MtClient
from dragoman.profiles import profile as _profile
from dragoman.pace import Pace
from dragoman.tempo import tempo_for
from dragoman.tts_worker import InProcessTTS, TtsProcess

SR_IN, SR_OUT = 16000, 24000


class LiveInterpreter:
    def __init__(self, direction, layout="stereo", on_text=None, clone_audio=None, clone_text=None,
                 profile=None, idle_flush_sec=None, glossary=None, voices=None, clone_lang=None, aec=False):
        """`voices`: "pool" / "speaker" / "fixed", default config.PRODUCT["voices"]; with a
        reference recording that one voice says everything."""
        self._overrides = dict(profile or {}, **({"idle_sec": idle_flush_sec} if idle_flush_sec else {}))
        self.glossary = glossary
        self._held = held_glossary(glossary)   # read now, once: ValueError if it names nothing
        self._set_pair(direction)
        self.error = None
        self.layout = layout
        self.on_text = on_text or (lambda ev: None)
        self.mixer = Mixer(layout, SR_OUT)
        # a recording given by the caller, as (audio, None): cloned by its speaker embedding, in any language
        self._given_clone = (clone_audio, None) if clone_audio else None
        self.clone = (clone_setup(clone_audio, clone_text, self.target, clone_lang) if clone_audio else clone_ref(self.target))
        self.voices = "" if clone_audio or voices == "fixed" else voices or self.cfg["voices"]
        self._caster = None
        self._src_fed = 0.0
        self._cancel = threading.Event()
        self._switching = threading.Event()
        self._tts, self._seq = None, 0
        self._pace = Pace()
        self._play_lock = threading.Lock()   # cancel() against audio of a cancelled unit that is already on its way
        self._dropped = 0                    # units numbered up to this are not played
        self._aec = self._played = None
        if aec:   # experimental: see dragoman/aec.py
            from dragoman.aec import Downsampler, EchoCanceller
            self._aec, self._played = EchoCanceller(), Downsampler()
        self._fixed_voice = None   # after switch(): the reference for the new target, when one voice says everything

    def _set_pair(self, direction):
        self.pair = pair(direction)
        self.direction, self.target = self.pair   # the language heard, the language spoken
        self.cfg = dict(_profile("live", self.pair), **self._overrides)
        self.terms = glossary_of(self._held, self.direction, self.target)   # a kept glossary: this direction's side

    def _listen(self):
        """Start the recognizer of the source language, the policy and the controller thread."""
        cfg = self.cfg
        ctx = mp.get_context("spawn")
        asr_in, self._asr_out = ctx.Queue(maxsize=256), ctx.Queue()
        self._asr = ctx.Process(target=run_asr_worker, daemon=True,
                                args=(asr_in, self._asr_out, self.direction, cfg["rule2"], cfg["rule3"],
                                      None, cfg["waitk"], cfg["min_chars"], cfg["asr_dir"], self.terms))
        self._asr.start()
        self._asr_in = asr_in   # feed() writes here from now on
        self._session = LaSession(
            self._mt, self.pair, cfg["holdback"], cfg["idle_sec"], cfg["speak_units"], cfg["min_growth"],
            eager=cfg["speak_eager"],
            queued=lambda: float("inf") if self._tts.busy() else self.mixer.backlog(),
            carry_max=cfg["carry_max"], gate=cfg["gate"])
        self._quit = threading.Event()
        # the recognizer counts its own samples from 0: its times are shifted to where this session's clock is
        self._thread = threading.Thread(target=self._controller, daemon=True,
                                        args=(self._asr, self._asr_out, self._session, self._quit, self._src_fed))
        self._thread.start()

    def _hang_up(self):
        """End the recognizer: what it heard is interpreted first (the controller says it), then
        the process goes."""
        try:
            self._asr_in.put((np.zeros(SR_IN, np.float32), self._src_fed), timeout=1)  # a second of silence closes the utterance
            self._asr_in.put(None, timeout=1)
        except queue.Full:   # the recognizer is gone and its queue is full: nothing left to close
            pass
        self._thread.join(timeout=30)
        self._quit.set()   # a controller that never saw the end (the queue was full) must not outlive its recognizer
        self._asr.terminate()
        self._asr_in.cancel_join_thread()
        self._asr_out.cancel_join_thread()

    def switch(self, direction):
        """Change the direction while running ("zh-en"): what was heard so far is still said, then
        the other recognizer takes over (1-3 s; audio fed during the change-over is not interpreted). The TTS and the
        translation server stay loaded. A glossary file keeps applying as written (source terms first);
        a kept glossary (terms in both languages) follows the direction."""
        new = pair(direction)
        if new == self.pair:
            return
        wanted = dict(_profile("live", new), **self._overrides)["asr_dir"]
        if not os.path.exists(wanted):   # found out before the recognizer that works is given up
            raise ValueError(t(f"{new.source} 的识别模型不在 {wanted}（dragoman setup --lang {new.source}）",
                               f"no recognizer for {new.source} at {wanted} (dragoman setup --lang {new.source})"))
        self._switching.set()   # feed() drops audio meanwhile: there is no recognizer to give it to
        try:
            self._change(new)
        finally:
            self._switching.clear()

    def _change(self, new):
        self._hang_up()
        self._set_pair(new)
        if self._mt:
            self._mt.glossary = self.terms
        if self._caster:
            self._caster.lang = self.target
        else:   # one voice says everything: the default reference of the new target (a recording
            #     given by the caller keeps being used, through its speaker embedding)
            self._fixed_voice = self._given_clone or clone_ref(self.target)
        self._listen()

    # ---- lifecycle ----
    def start(self):
        from dragoman import mt_server
        cfg = self.cfg
        mt_server.ensure(cfg["mt_port"], cfg["mt_model"])
        self._mt = MtClient(f"http://127.0.0.1:{cfg['mt_port']}/v1/chat/completions", style=cfg["mt_style"],
                            glossary=self.terms)
        tts_kw = dict(clone_audio=self.clone[0], clone_text=self.clone[1], temperature=cfg["tts_temperature"],
                      rep_penalty=cfg["tts_rep_penalty"], context_chain=cfg["tts_context_chain"],
                      ref_max_tempo=cfg["tts_ref_max_tempo"], trim_head=cfg["tts_trim_head"])
        if cfg["tts_process"] and cfg["tts_join"] > 1:
            tts_kw["join"] = cfg["tts_join"]
        self._tts = (TtsProcess if cfg["tts_process"] else InProcessTTS)(cfg["tts_model"], **tts_kw)
        if cfg["tts_process"]:   # a unit that failed or made no sound is not waited for
            self._tts.on_done = lambda seq: self._paced(self._pace.forget(seq))
        if self.voices:
            from dragoman.voices import VoiceCaster
            self._caster = VoiceCaster(self.target, self.voices)
        self._listen()
        return self

    def close(self, drain=True):
        """Stop taking audio; with drain=True say what was already heard before returning."""
        self._hang_up()
        if drain:
            self._tts.drain()
        self._tts.close()
        if self._caster:
            self._caster.close()

    def cancel(self):
        """Stop saying what has not been heard yet and do not finish the sentence in progress;
        interpretation goes on with what is heard from now. -> seconds of queued audio dropped."""
        if self._tts is None:   # not started: nothing has been said
            return 0.0
        dropped = self._drop()
        self._cancel.set()   # the policy belongs to the controller thread: it skips at its next turn
        return dropped

    def _drop(self):
        with self._play_lock:
            self._dropped = self._seq
            turned = self._pace.forget(self._dropped)
            dropped = self.mixer.clear_interp()
        self._tts.cancel(self._dropped)
        self._paced(turned)
        return dropped

    def _play(self, seq, pcm):
        turned = None
        with self._play_lock:
            if seq > self._dropped:
                self.mixer.add_interp(pcm)
                turned = self._pace.sounded(seq, time.perf_counter())
        self._paced(turned)

    def _paced(self, turned):
        if turned is not None:   # the voice has fallen behind, or caught up: for whoever runs the session, not text
            self.on_text({"kind": "pace", "slow": turned})

    def _apply_cancel(self):
        if self._cancel.is_set():
            self._cancel.clear()
            self._session.skip()
            self._drop()   # units handed over between cancel() and now
            return True
        return False

    # ---- audio in / out ----
    def feed(self, pcm16k):
        pcm = np.asarray(pcm16k, np.float32).ravel()
        if self._aec:   # also during a change-over: its two clocks are aligned by counting samples, and a
            #             gap of seconds on one side put the echo outside the delay search for good
            pcm = self._aec.near(pcm)   # whole blocks: now and then nothing yet
        if self._switching.is_set() or not len(pcm):
            return
        if self._caster:
            self._caster.feed(pcm)
        while True:
            if self.error:
                raise self.error
            try:
                self._asr_in.put((pcm, self._src_fed), timeout=0.5)
                break
            except queue.Full:   # a live recognizer is only behind; a dead one never empties the queue
                if self._switching.is_set():   # it is being replaced: this audio belongs to nobody
                    return
                if not self._asr.is_alive():
                    self._fail("the recognizer process died")
        self._src_fed += len(pcm) / SR_IN
        if self.layout == "stereo":
            self.mixer.add_source(resample_poly(pcm, 3, 2).astype(np.float32))

    def read(self, frames):
        out = self.mixer.read(frames)
        if self._aec:   # everything the loudspeaker is about to play is what the microphone will hear back
            self._aec.far(self._played(out.sum(axis=1)))
        return out

    def backlog(self):
        return self.mixer.backlog()

    @property
    def slow(self):
        return self._pace.slow

    # ---- internals ----
    def _say(self, units):
        if self._apply_cancel():
            return   # these were translated from what was cancelled
        for u in units:
            self._seq += 1
            voice = self._caster.voice() if self._caster else self._fixed_voice
            self.on_text({"kind": "interp", "text": u.text, "src": u.src_start,
                          "voice": os.path.basename(voice[0]) if voice else None})
            self._pace.asked(self._seq, time.perf_counter())
            self._tts.synth(self._seq, self.target, u.text, lambda seq, pcm, _f: self._play(seq, pcm),
                            tempo_for(self.mixer.backlog(), self.cfg["tts_max_tempo"]), voice)

    def _fail(self, what):
        if not self.error:
            self.error = RuntimeError(what)
            self.on_text({"kind": "error", "text": what})

    def _controller(self, asr, asr_out, session, quit, base):
        src_seen = (base, time.perf_counter())
        done = False
        while not done and not quit.is_set():
            self._paced(self._pace.late(time.perf_counter()))   # a unit with no sound for seconds, or a talk that has stopped
            try:
                batch = [asr_out.get(timeout=0.2)]
            except queue.Empty:
                if not asr.is_alive() and asr_out.empty():
                    self._fail("the recognizer process died (a missing or unreadable model? see its traceback above)")
                    return
                self._say(session.on_tick(src_seen[0] + time.perf_counter() - src_seen[1]))
                continue
            while True:
                try:
                    batch.append(asr_out.get_nowait())
                except queue.Empty:
                    break
            evs = []
            for ev in batch:
                if ev["type"] == "asr_done":
                    done = True
                elif ev["type"] in ("partial", "final"):
                    evs.append(dict(ev, src=ev["src"] + base))
            for ev in supersede(evs):
                src_seen = (ev["src"], time.perf_counter())
                self.on_text({"kind": ev["type"], "text": ev["text"], "src": ev["src"]})
                if ev["type"] == "partial":
                    self._say(session.on_partial(ev["text"], ev["src"]))
                else:
                    self._say(session.on_final(ev["text"], ev["src"], soft=ev.get("soft", False)))
        if not quit.is_set():
            self._say(session.on_tick(float("inf")))
