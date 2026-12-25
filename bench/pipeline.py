"""Orchestrator: file-replay pipeline, ASR(proc) -> controller -> MT(llama-server) -> TTS.

The controller loop owns commit->MT and hands text to TTS: in-process (synth blocks
the loop) or, with tts_process=True, a spawn worker that synthesizes while the loop
moves on. This module must not import mlx, or that worker hangs (see tts_worker).
Background threads only feed audio (realtime-paced) and drain ASR events, so slow
MT/TTS never backpressures the ASR worker or the realtime feed. Playback is a
virtual speaker (PlaybackClock): latencies end when audio would be heard.
"""
import json
import multiprocessing as mp
import os
import queue
import threading
import time
import wave

import numpy as np

from dragoman.asr_worker import run_asr_worker
from dragoman.config import MT_STYLE, MT_URL, product
from dragoman.controller import Interpreter
from dragoman.la_policy import LaSession, supersede
from dragoman.langs import pair, tag
from dragoman.mt_client import MtClient
from playback import PlaybackClock
from dragoman.tempo import tempo_for
from dragoman.tts_worker import InProcessTTS, TtsProcess

SR_ASR = 16000
CHUNK = 1600  # 100 ms


def read_wav_16k(path):
    with wave.open(path, "rb") as w:
        sr = w.getframerate()
        nch = w.getnchannels()
        n = w.getnframes()
        raw = w.readframes(n)
    assert sr == SR_ASR, f"{path}: expected 16k mono, got {sr}Hz/{nch}ch"
    x = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if nch > 1:
        x = x.reshape(-1, nch).mean(axis=1)
    return x


def write_wav(path, pcm, sr):
    pcm16 = np.clip(pcm, -1, 1)
    data = (pcm16 * 32767.0).astype(np.int16)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(data.tobytes())


# the sentence-level path this project started with (bench.py --profile sentence): whole
# utterances, one-shot translation, preset voices, nothing of what was tuned since
LEGACY_SENTENCE = dict(
    tts_temperature=0.7, tts_context_chain=False, tts_rep_penalty=1.05, rule2=0.6, rule3=15.0, waitk=False,
    min_chars=12, interpret_mode=False, write_min=25, max_s=180, decision="mt", tts_process=False, holdback=2,
    idle_sec=1.5, speak_units=(4, 16), min_growth=0, tts_max_tempo=1.0, tts_ref_max_tempo=1.0,
    speak_eager=(0, 0.0), tts_trim_head=False, voices="", carry_max=0, gate=0.0, tts_join=1)


def run_pipeline(wav, direction, tts_model, out_wav, event_log, mt_url=MT_URL, mt_style=MT_STYLE,
                 tts_voice_zh="Vivian", tts_voice_en="Ryan", tts_clone_audio=None, tts_clone_text=None,
                 tts_speed=1.0, segments=None, commit_interval=None, **overrides):
    """`overrides` are config keys laid over config.product(direction): called with none, this
    runs the shipped configuration. It used to carry defaults of its own (the legacy sentence
    path), so a caller that forgot to pass the product config measured another system."""
    lp = pair(direction)
    direction = lp.source   # below, `direction` is the language heard, as the recognizer wants it
    cfg = product(lp)
    unknown = sorted(set(overrides) - set(cfg))
    if unknown:
        raise TypeError(f"run_pipeline: not a config key: {', '.join(unknown)}")
    cfg.update(overrides)
    (tts_temperature, tts_context_chain, tts_rep_penalty, rule2, rule3, waitk, min_chars, interpret_mode,
     write_min, max_s, decision, tts_process, holdback, idle_sec, speak_units, min_growth, tts_max_tempo,
     tts_ref_max_tempo, speak_eager, tts_trim_head, voices, carry_max, gate, tts_join) = (cfg[k] for k in LEGACY_SENTENCE)
    ctx = mp.get_context("spawn")
    asr_in = ctx.Queue(maxsize=64)
    asr_out = ctx.Queue()
    asr_p = ctx.Process(target=run_asr_worker,
                        args=(asr_in, asr_out, direction, rule2, rule3, commit_interval, waitk, min_chars))
    asr_p.start()

    mt = MtClient(mt_url.rstrip("/") + "/v1/chat/completions", style=mt_style)
    tts = (TtsProcess if tts_process else InProcessTTS)(
        tts_model, voice_zh=tts_voice_zh, voice_en=tts_voice_en,
        clone_audio=tts_clone_audio, clone_text=tts_clone_text,
        speed=tts_speed, temperature=tts_temperature,
        context_chain=tts_context_chain, rep_penalty=tts_rep_penalty, ref_max_tempo=tts_ref_max_tempo,
        trim_head=tts_trim_head, **({"join": tts_join} if tts_process and tts_join > 1 else {}))   # joined units have no events of their own: the per-unit figures below assume 1
    log = []

    def emit(**kw):
        kw["t"] = time.perf_counter()
        log.append(kw)

    audio_chunks = []
    local_events = queue.Queue()
    stop_reader = threading.Event()

    def handle_asr_event(ev):
        if ev["type"] == "ready":
            emit(event="asr_ready")
        elif ev["type"] == "partial":
            emit(event="partial", text=ev["text"])
            if decision == "la":
                local_events.put(ev)
        elif ev["type"] == "final":
            emit(event="final", text=ev["text"])
            if decision == "la":
                local_events.put(ev)
        elif ev["type"] == "commit" and decision != "la":
            local_events.put(ev)
        elif ev["type"] == "asr_done":
            emit(event="asr_done", dec_sec=ev["dec_sec"])
            stop_reader.set()
            local_events.put(None)

    def reader():
        while not stop_reader.is_set():
            try:
                ev = asr_out.get(timeout=0.2)
            except queue.Empty:
                continue
            handle_asr_event(ev)

    interp = Interpreter(mt, direction, write_min=write_min, max_s=max_s, decision=decision)
    tts_seq = 0         # spoken-segment counter
    lang = lp.target
    speaker = PlaybackClock()  # virtual speaker: file replay has no audio device
    caster = None
    if voices and voices != "fixed":
        from dragoman.voices import VoiceCaster
        caster = VoiceCaster(lang, voices)

    def speak(text, src_start, src_end, **mt_info):
        nonlocal tts_seq
        if not text.strip():
            return
        tts_seq += 1
        tempo = tempo_for(speaker.backlog(time.perf_counter()), tts_max_tempo)
        voice = caster.voice() if caster else None
        emit(event="mt_done", seq=tts_seq, text=text, src_start=src_start, src_end=src_end, tempo=tempo,
             voice=os.path.basename(voice[0]) if voice else None, **mt_info)

        def on_chunk(seq_, pcm, first):
            now = time.perf_counter()
            if first:
                emit(event="tts_first_audio", seq=seq_)
            backlog = speaker.backlog(now)
            play_at = speaker.push(now, len(pcm) / tts.sr)
            if first and seq_ in getattr(tts, "joined", {}):
                log.append({"event": "joined", "seq": seq_, "first": tts.joined[seq_], "t": now})   # units first..seq_ are in this piece
            if first:   # a joined piece opens with its first unit's words: that unit's wait ends here (the others in it get no figure)
                log.append({"event": "play_start", "seq": getattr(tts, "joined", {}).get(seq_, seq_), "t": play_at, "backlog": backlog})
            log.append({"event": "audio", "seq": seq_, "t": play_at, "dur": len(pcm) / tts.sr})
            audio_chunks.append(pcm)
            if segments is not None:
                segments.setdefault(seq_, []).append(pcm)

        tts.synth(tts_seq, lang, text, on_chunk, tempo, voice)

    def flush_mt(force=False, boundary=False):
        t_mt = time.perf_counter()
        utt = interp.flush(force=force, boundary=boundary)
        if utt:
            speak(utt.text, utt.src_start, utt.src_end, mt_total=time.perf_counter() - t_mt)

    def handle_commit(ev):
        emit(event="commit", text=ev["text"], reason=ev["reason"], seq=ev["seq"],
             src_start=ev["src_start"], src_end=ev["src_end"])
        if interpret_mode:
            interp.add_commit(ev["text"], ev["src_start"], ev["src_end"])
            flush_mt(boundary=(ev["reason"] in ("pause", "eof")))
        else:
            # legacy one-shot path: translate each sentence-level commit as is
            text, ttft, total = mt.translate(direction, ev["text"])
            speak(text, ev["src_start"], ev["src_end"], ttft=ttft, mt_total=total)

    x = read_wav_16k(wav)
    dur = len(x) / SR_ASR
    t0 = time.perf_counter()
    emit(event="start", file=wav, direction=tag(lp), dur=dur)

    feed_t0 = [time.perf_counter()]

    def feeder():
        t_start = feed_t0[0] = time.perf_counter()
        emit(event="feed_start")  # wall time of source sample 0
        i = 0
        while i < len(x):
            chunk = x[i:i + CHUNK]
            src_sec = i / SR_ASR
            if caster:
                caster.feed(chunk)
            while True:  # bounded put: if the ASR child died, stop feeding instead of blocking forever
                try:
                    asr_in.put((chunk, src_sec), timeout=1.0)
                    break
                except queue.Full:
                    if not asr_p.is_alive():
                        emit(event="asr_died")
                        return
            i += CHUNK
            deadline = t_start + src_sec + len(chunk) / SR_ASR
            sleep = deadline - time.perf_counter()
            if sleep > 0:
                time.sleep(sleep)
        emit(event="feed_done", wall_total=time.perf_counter() - t0)
        # trailing silence: mimic continuous listening so the final utterance
        # commits via a real pause instead of a file-end EOF flush
        z = np.zeros(int(1.0 * SR_ASR), dtype=np.float32)
        i = 0
        while i < len(z):
            asr_in.put((z[i:i + CHUNK], 0.0))
            i += CHUNK
            deadline = t_start + dur + i / SR_ASR
            sleep = deadline - time.perf_counter()
            if sleep > 0:
                time.sleep(sleep)
        asr_in.put(None)

    reader_th = threading.Thread(target=reader, daemon=True)
    feeder_th = threading.Thread(target=feeder, daemon=True)
    reader_th.start()
    feeder_th.start()

    session = LaSession(
        mt, lp, holdback, idle_sec, speak_units, min_growth, eager=speak_eager,
        queued=lambda: float("inf") if tts.busy() else speaker.backlog(time.perf_counter()),
        carry_max=carry_max, gate=gate,
    ) if decision == "la" else None
    src_seen = (0.0, time.perf_counter())  # (source time of the newest ASR event, wall time it arrived)

    def say(units):
        for u in units:
            speak(u.text, u.src_start, u.src_end)

    try:
        # controller loop (main thread): ASR events -> policy -> MT -> TTS, in order
        done = False
        while not done:
            try:
                batch = [local_events.get(timeout=0.2)]
            except queue.Empty:
                if not asr_p.is_alive():
                    raise RuntimeError("ASR worker died; see its traceback above")
                if session:  # extrapolate the source clock from the last ASR event's arrival
                    say(session.on_tick(src_seen[0] + time.perf_counter() - src_seen[1]))
                continue
            while True:  # take everything that piled up while MT/TTS kept us busy
                try:
                    batch.append(local_events.get_nowait())
                except queue.Empty:
                    break
            if None in batch:
                done = True
                batch = [ev for ev in batch if ev is not None]
            if not session:
                for ev in batch:
                    handle_commit(ev)
                continue
            for ev in supersede(batch):
                src_seen = (ev["src"], time.perf_counter())
                if ev["type"] == "partial":
                    say(session.on_partial(ev["text"], ev["src"]))
                else:
                    say(session.on_final(ev["text"], ev["src"], soft=ev.get("soft", False)))

        # EOF: force-flush the remaining source
        if session:
            say(session.on_tick(float("inf")))
        elif interpret_mode and interp.pending:
            flush_mt(force=True)
    except BaseException:
        asr_p.terminate()  # a live child would keep the interpreter from exiting
        tts.close()
        raise

    tts.drain()
    tts.close()
    if caster:
        caster.close()
    asr_p.join(timeout=10)
    if asr_p.is_alive():
        asr_p.terminate()

    emit(event="end", wall_total=time.perf_counter() - t0, out_samples=sum(len(c) for c in audio_chunks))

    if audio_chunks:
        write_wav(out_wav, np.concatenate(audio_chunks), tts.sr)

    with open(event_log, "w") as f:
        for e in log:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
    return log