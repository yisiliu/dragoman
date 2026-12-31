"""Qwen3-TTS (MLX) streaming synthesis: in-process, or in its own spawn process.

MLX generate() is only safe on the main thread of the process that initialised MLX.
A spawn child works as long as the PARENT never imports mlx (measured 2026-09-20:
first chunk 0.24s, back-to-back segments fine) - so this module imports mlx lazily,
and TtsProcess lets the controller hand off text and keep going while audio is made.
"""
import multiprocessing as mp
import queue
import threading

import numpy as np

from dragoman.langs import LANGS


def _trim_tail(pcm, sr, win=0.02, rel=0.08, max_trim=0.25, fade=0.05):
    """Remove trailing near-silent hiss from a TTS segment, keeping soft finals. Hiss is what
    stays under `rel` of the loudest window of this tail. The threshold was an absolute 0.018
    RMS, 40% of the level the pool voices speak at (0.035-0.06): 36 of 40 units lost 0.09s on
    average, up to 0.22s, and what went was the decay of the last syllable (cut RMS up to 0.012)
    - the user heard sentence-final words swallowed."""
    nw = int(win * sr)
    max_w = int(max_trim / win)
    if len(pcm) <= nw * 2:
        return pcm
    n = len(pcm) // nw
    thresh = rel * float(np.sqrt((pcm[:n * nw].reshape(n, nw) ** 2).mean(axis=1)).max())
    cut = len(pcm)
    removed = 0
    i = len(pcm) - nw
    while i >= 0 and removed < max_w:
        w = pcm[i:i + nw]
        rms = float(np.sqrt((w * w).mean()))
        if rms < thresh:
            cut = i
            removed += 1
            i -= nw
        else:
            break
    if removed >= 1 and cut + nw < len(pcm):
        end = cut + nw
        nf = int(fade * sr)
        if nf > 0 and nf < end:
            pcm = pcm.copy()
            ramp = np.linspace(1.0, 0.0, nf)
            pcm[end - nf:end] *= ramp  # fade-out so the cut doesn't sound abrupt
        return pcm[:end]
    return pcm


def _paced_ref(path, text, sr, max_tempo):
    """The reference recording, sped up to a talking pace if it is slower (tempo.ref_tempo)."""
    import soundfile as sf
    from dragoman.tempo import Wsola, ref_tempo
    pcm, ref_sr = sf.read(path, dtype="float32", always_2d=True)
    tempo = ref_tempo(text, len(pcm) / ref_sr, max_tempo)
    if tempo <= 1.001:
        return path
    import mlx.core as mx
    from scipy.signal import resample_poly
    pcm = pcm.mean(axis=1)
    if ref_sr != sr:
        pcm = resample_poly(pcm, sr, ref_sr).astype(np.float32)
    w = Wsola(sr, tempo)
    return mx.array(np.concatenate([w.feed(pcm), w.flush()]))


class HeadTrim:
    """Drops the silence a segment starts with, as its audio streams by. Qwen3-TTS opens every
    cloned segment with 0.3-0.8s of digital silence (-70 dB; measured on 16 units, mean 0.64s
    zh / 0.49s en): the whole first streamed chunk. Played as is, each unit is heard half a
    second later than it could be, and a fifth of the interpretation is dead air."""

    def __init__(self, sr, keep=0.05, thresh=0.01, win=0.01):
        self.nw = int(win * sr)
        self.keep = int(keep * sr)   # run-up left before the onset, so a soft consonant survives
        self.thresh = thresh
        self.open = False
        self.pre = np.zeros(0, np.float32)

    def feed(self, pcm):
        if self.open:
            return pcm
        n = len(pcm) // self.nw
        rms = np.sqrt((pcm[:n * self.nw].reshape(n, self.nw) ** 2).mean(axis=1)) if n else np.zeros(0)
        loud = np.nonzero(rms > self.thresh)[0]
        if not len(loud):
            self.pre = np.concatenate([self.pre, pcm])[-self.keep:]
            return np.zeros(0, np.float32)
        self.open = True
        return np.concatenate([self.pre, pcm])[max(0, len(self.pre) + loud[0] * self.nw - self.keep):]


class LeadIn:
    """Holds the opening of a segment until `sec` of it are in hand. What is left of the first
    streamed chunk after the head trim is ~0.13s of speech, and the next chunk is still being
    made: played as it came, 43 of 76 units of a lecture opened with a syllable, 0.17s of
    nothing (median; up to 0.31s), then the rest."""

    def __init__(self, sr, sec):
        self.need = int(sec * sr)
        self.held = np.zeros(0, np.float32)
        self.open = False

    def feed(self, pcm, last=False):
        if self.open:
            return pcm
        self.held = np.concatenate([self.held, pcm])
        if len(self.held) < self.need and not last:
            return np.zeros(0, np.float32)
        self.open = True
        return self.held


class InProcessTTS:
    def __init__(self, model_path, voice_zh="Vivian", voice_en="Ryan", interval=0.5,
                 clone_audio=None, clone_text=None, speed=1.0, temperature=0.7,
                 context_chain=False, rep_penalty=1.05, ref_max_tempo=1.0, trim_head=False, lead_in=0.3):
        from mlx_audio.tts.utils import load_model
        self.model = load_model(model_path)
        self.sr = self.model.sample_rate
        self.ref_max_tempo = ref_max_tempo
        self._refs = {}   # (path, transcript) -> reference as handed to the model
        if clone_audio and ref_max_tempo > 1.001:
            clone_audio = _paced_ref(clone_audio, clone_text, self.sr, ref_max_tempo)
        self.voice = {"zh": voice_zh, "en": voice_en}
        self.interval = interval
        self.trim_head = trim_head
        self.lead_in = lead_in    # seconds of a trimmed segment held before its first audio leaves
        self.clone_audio = clone_audio
        self.clone_text = clone_text
        self.speed = speed
        self.temperature = temperature
        self.rep_penalty = rep_penalty
        self.context_chain = context_chain
        self.last_audio = None   # previous segment's PCM (context_chain ref)
        self.last_text = None

    def _ref(self, voice):
        voice = voice[:2]
        if voice not in self._refs:
            path, text = voice
            paced = text and self.ref_max_tempo > 1.001   # pace is words per second: needs the transcript
            self._refs[voice] = (_paced_ref(path, text, self.sr, self.ref_max_tempo) if paced else path, text)
        return self._refs[voice]

    def synth(self, seq, lang, text, on_chunk, tempo=1.0, voice=None):
        """`tempo` > 1 time-stretches the audio as it streams (the model has no speed control).
        `voice` = (reference wav, its transcript or None[, tempo of its own]) says this unit in
        another cloned voice."""
        if voice and len(voice) > 2:
            tempo *= voice[2]
        first = True
        stretch = None
        if tempo > 1.001:
            from dragoman.tempo import Wsola
            stretch = Wsola(self.sr, tempo)
        gen_kwargs = dict(
            text=text, lang_code=LANGS[lang].tts if lang in LANGS else lang, speed=self.speed, temperature=self.temperature,
            repetition_penalty=self.rep_penalty,
            stream=True, streaming_interval=self.interval,
            streaming_context_size=25, verbose=False,
        )
        if self.clone_audio is not None:
            if self.context_chain and self.last_audio is not None:
                import mlx.core as mx
                gen_kwargs.update(ref_audio=mx.array(self.last_audio), ref_text=self.last_text)
            else:
                ref_audio, ref_text = self._ref(voice) if voice else (self.clone_audio, self.clone_text)
                gen_kwargs.update(ref_audio=ref_audio, ref_text=ref_text)
        else:
            gen_kwargs["voice"] = self.voice.get(lang, self.voice["en"])
        gen = self.model.generate(**gen_kwargs)
        # hold back only as much as _trim_tail may cut (0.25s) plus its fade, not a whole chunk:
        # holding the chunk made every unit start one chunk (0.16s of synthesis) late
        hold = int(0.35 * self.sr)
        pending = None
        chunks = []

        head = HeadTrim(self.sr)
        lead = LeadIn(self.sr, self.lead_in)

        def out(pcm, last=False):
            nonlocal first
            chunks.append(pcm)  # as generated: context_chain clones from this
            if self.trim_head:
                pcm = lead.feed(head.feed(pcm), last)
            if stretch:
                pcm = np.concatenate([stretch.feed(pcm), stretch.flush()]) if last else stretch.feed(pcm)
            if len(pcm):
                on_chunk(seq, pcm, first)
                first = False

        for result in gen:
            pcm = np.asarray(result.audio, dtype=np.float32)
            if pending is not None:
                pcm = np.concatenate([pending, pcm])
            if len(pcm) > hold:
                out(pcm[:-hold])
            pending = pcm[-hold:]
        if pending is not None:
            out(_trim_tail(pending, self.sr), last=True)
        if self.context_chain and self.clone_audio is not None and chunks:
            self.last_audio = np.concatenate(chunks)
            self.last_text = text

    def busy(self):
        return False  # synth() is synchronous

    def cancel(self, upto):
        pass  # synchronous: nothing is ever waiting

    def drain(self):
        pass

    def close(self):
        pass


class _Cancelled(Exception):
    pass


def fold(first, more, most):
    """Units that were already waiting when the voice turned to `first` are said in one go: each
    start costs the voice about half a second (1.4-1.8 s when something else is on the GPU), and
    a voice that is behind pays it for every unit. Items are (seq, lang, text, tempo, voice);
    `more` is what waits behind `first`, in order, and may end in None (stop).
    -> (the item to make: the last number, the latest tempo, the texts joined; the numbers
    folded into it, which get no sound of their own; what is left waiting)."""
    seq, lang, text, tempo, voice = first
    folded, n = [], 0
    while n < len(more) and n + 1 < most and more[n] is not None and more[n][1] == lang and more[n][4] == voice:
        folded.append(seq)
        seq, _, add, tempo, _ = more[n]
        text += ("" if lang == "zh" else " ") + add
        n += 1
    return (seq, lang, text, tempo, voice), folded, list(more[n:])


def _serve(in_q, out_q, model_path, tts_kwargs, cancelled=None, join=1):
    """`cancelled` is a shared integer: units numbered up to it are not wanted any more.
    `join` > 1: up to that many units that are waiting are made as one (fold)."""
    def gone(seq):
        return cancelled is not None and seq <= cancelled.value

    try:
        # MLX keeps freed buffers for reuse without limit: this process peaked at 7.3 GB, 5.2 GB with the cache
        # held to 0.5 GB, at the same speed (six units, en, one run each, 2026-12-31)
        import mlx.core as mx
        mx.set_cache_limit(1 << 29)
        tts = InProcessTTS(model_path, **tts_kwargs)
    except Exception as e:
        out_q.put(("failed", repr(e)))
        return
    out_q.put(("ready", tts.sr))
    waiting = []   # taken off the queue to look at, not made yet
    while True:
        item = waiting.pop(0) if waiting else in_q.get()
        if item is None:
            break
        folded = []
        if join > 1:
            while True:
                try:
                    waiting.append(in_q.get_nowait())
                except queue.Empty:
                    break
            if not gone(item[0]):   # looked at after the queue: a unit cancelled meanwhile is not carried into the next
                item, folded, waiting = fold(item, waiting, join)
                if folded:
                    out_q.put(("joined", item[0], folded[0]))
        seq, lang, text, tempo, voice = item

        def send(s, pcm, first):
            if gone(s):   # cancelled while it was being made: stop making it
                raise _Cancelled
            out_q.put(("audio", s, pcm, first))

        try:
            if not gone(seq):
                tts.synth(seq, lang, text, send, tempo, voice)
        except _Cancelled:
            pass
        except Exception as e:  # keep serving: one bad segment must not silence the rest
            out_q.put(("error", seq, repr(e)))
        for s in folded + [seq]:
            out_q.put(("done", s))


def await_ready(out_q, proc, timeout=180.0, poll=0.5):
    """The sample rate once the child has loaded its model. A cold load takes 12 s (measured);
    a child that died or never reports is an error, not a wait without end."""
    import queue
    import time
    deadline = time.monotonic() + timeout
    while True:
        try:
            kind, value = out_q.get(timeout=poll)
        except queue.Empty:
            if not proc.is_alive():
                raise RuntimeError("the TTS process died while loading its model") from None
            if time.monotonic() > deadline:
                raise RuntimeError(f"the TTS process was not ready after {timeout:.0f} s") from None
            continue
        if kind == "ready":
            return value
        raise RuntimeError(f"the TTS process could not load its model: {value}")


class TtsProcess:
    """Same synth() surface as InProcessTTS, but asynchronous: on_chunk fires from a
    reader thread as audio arrives; drain() blocks until everything submitted is done."""

    on_done = None   # set by the owner: called with a unit's number when the voice is through with it, sound or none

    def __init__(self, model_path, join=1, **tts_kwargs):
        ctx = mp.get_context("spawn")
        self._in, self._out = ctx.Queue(), ctx.Queue()
        self._cancelled = ctx.Value("q", 0)
        self._proc = ctx.Process(target=_serve, args=(self._in, self._out, model_path, tts_kwargs, self._cancelled, join),
                                 daemon=True)
        self._proc.start()
        try:
            self.sr = await_ready(self._out, self._proc)
        except RuntimeError:
            self._proc.terminate()
            raise
        self._callbacks = {}
        self.joined = {}      # a piece's number -> the first unit said in it (bench: whose wait the piece's first sound ends)
        self._idle = threading.Event()
        self._idle.set()
        threading.Thread(target=self._read, daemon=True).start()

    def synth(self, seq, lang, text, on_chunk, tempo=1.0, voice=None):
        self._callbacks[seq] = on_chunk
        self._idle.clear()
        self._in.put((seq, lang, text, tempo, voice))

    def cancel(self, upto):
        """Units numbered up to `upto` are dropped: not synthesized if still waiting, cut short if
        under way, and whatever of them is already on its way here is not delivered."""
        with self._cancelled.get_lock():   # called from two threads: it must never go back
            self._cancelled.value = max(self._cancelled.value, upto)

    def _read(self):
        while True:
            self._handle(self._out.get())

    def _handle(self, ev):
        if ev[0] == "audio":
            _, seq, pcm, first = ev
            if seq > self._cancelled.value:
                self._callbacks[seq](seq, pcm, first)
        elif ev[0] == "error":
            print(f"[tts] seq{ev[1]} failed: {ev[2]}", flush=True)
        elif ev[0] == "joined":
            self.joined[ev[1]] = ev[2]
        elif ev[0] == "done":
            if self.on_done:
                self.on_done(ev[1])
            del self._callbacks[ev[1]]
            if not self._callbacks:
                self._idle.set()

    def busy(self):
        """A unit is still being synthesized: more audio is on its way to the speaker."""
        return not self._idle.is_set()

    def drain(self):
        self._idle.wait()

    def close(self):
        self._in.put(None)
        self._proc.join(timeout=5)
        if self._proc.is_alive():
            self._proc.terminate()
