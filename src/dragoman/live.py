"""LEGACY live loop (clause-level policy), kept only as a record: nothing in the CLI calls it.
The live path is api.LiveInterpreter (LocalAgreement), which live_cli.py wraps.

mic -> wait-k ASR -> clause-level interpreter -> cloned TTS -> speaker."""
import sys
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(line_buffering=True, write_through=True)
    sys.stderr.reconfigure(line_buffering=True, write_through=True)
import multiprocessing as mp
import queue
import threading
import time

import numpy as np
import sounddevice as sd

from dragoman.asr_worker import run_asr_worker
from dragoman.config import MT_STYLE, MT_URL, product
from dragoman.controller import Interpreter
from dragoman.la_policy import LaSession, supersede
from dragoman.mt_client import MtClient
from dragoman.tempo import tempo_for
from dragoman.tts_worker import InProcessTTS, TtsProcess


def run_live(direction, tts_model, clone_audio=None, clone_text=None, source_wav=None,
             input_device=None, output_device=None, verbose=True):
    cfg = product(direction)
    ctx = mp.get_context("spawn")
    asr_in = ctx.Queue(maxsize=64)
    asr_out = ctx.Queue()
    asr_p = ctx.Process(target=run_asr_worker,
                        args=(asr_in, asr_out, direction, cfg["rule2"], cfg["rule3"], None,
                              cfg["waitk"], cfg["min_chars"]))
    asr_p.start()

    mt = MtClient(MT_URL + "/v1/chat/completions", style=MT_STYLE)
    tts = (TtsProcess if cfg["tts_process"] else InProcessTTS)(
        tts_model, clone_audio=clone_audio, clone_text=clone_text,
        temperature=cfg["tts_temperature"], rep_penalty=cfg["tts_rep_penalty"],
        context_chain=cfg["tts_context_chain"], ref_max_tempo=cfg["tts_ref_max_tempo"],
        trim_head=cfg["tts_trim_head"])
    interp = Interpreter(mt, direction, write_min=cfg["write_min"], max_s=cfg["max_s"],
                         decision=cfg["decision"])
    session = (LaSession(mt, direction, cfg["holdback"], cfg["idle_sec"], cfg["speak_units"], cfg["min_growth"],
                         eager=cfg["speak_eager"],
                         queued=lambda: float("inf") if tts.busy() else max(0, queued - played) / out_sr)
               if cfg["decision"] == "la" else None)
    lang = "zh" if direction == "en" else "en"
    out_sr = tts.sr

    play_q = queue.Queue()
    stop = threading.Event()
    play_buf = None  # (array, position) incremental cursor over the current chunk
    queued = 0       # samples handed to the speaker
    played = 0       # samples the speaker callback has consumed

    def play_cb(outdata, frames, time_info, status):
        nonlocal play_buf, played
        written = 0
        while written < frames:
            if play_buf is None or play_buf[1] >= len(play_buf[0]):
                try:
                    play_buf = (play_q.get_nowait(), 0)
                except queue.Empty:
                    play_buf = None
                    break
            arr, pos = play_buf
            take = min(frames - written, len(arr) - pos)
            outdata[written:written + take, 0] = arr[pos:pos + take]
            play_buf = (arr, pos + take)
            written += take
        played += written
        if written < frames:
            outdata[written:, 0] = 0

    out_stream = sd.OutputStream(samplerate=out_sr, channels=1, dtype="float32",
                                 callback=play_cb, blocksize=2400, device=output_device)
    out_stream.start()

    seq = 0

    def speak(text):
        nonlocal seq
        seq += 1
        t0 = time.perf_counter()

        def on_chunk(_, pcm, is_first):
            nonlocal queued
            queued += len(pcm)
            play_q.put(pcm)  # chunk by chunk: playback starts at the first chunk, not the last
            if is_first and verbose:
                backlog = max(0, queued - played) / out_sr
                print(f"    [译] {text}  (首音 {time.perf_counter() - t0:.2f}s，待播 {backlog:.1f}s)",
                      flush=True)

        tts.synth(seq, lang, text, on_chunk, tempo_for(max(0, queued - played) / out_sr, cfg["tts_max_tempo"]))

    def flush_mt(force=False, boundary=False):
        utt = interp.flush(force=force, boundary=boundary)
        if utt:
            speak(utt.text)

    # ---- ASR reader ----
    local_events = queue.Queue()
    stop_reader = threading.Event()

    def handle_asr_event(ev):
        if ev["type"] == "partial" and verbose:
            print(f"    [asr] {ev['text']}", flush=True)
        if ev["type"] in ("partial", "final") and session:
            local_events.put(ev)
        elif ev["type"] == "commit" and not session:
            local_events.put(ev)
        elif ev["type"] == "asr_done":
            stop_reader.set()
            local_events.put(None)

    def reader():
        while not stop_reader.is_set():
            try:
                ev = asr_out.get(timeout=0.2)
            except queue.Empty:
                continue
            handle_asr_event(ev)

    threading.Thread(target=reader, daemon=True).start()

    # ---- capture: real mic OR a source wav (test mode) ----
    mic_q = queue.Queue()
    mic_start = time.perf_counter()
    in_stream = None

    def mic_cb(indata, frames, time_info, status):
        mic_q.put(indata.copy())

    def feeder():
        warned = False
        window = []
        w_start = time.perf_counter()
        while not stop.is_set():
            try:
                a = mic_q.get(timeout=0.2)
            except queue.Empty:
                continue
            x = a[:, 0]
            window.append(x)
            src_sec = time.perf_counter() - mic_start
            asr_in.put((x, src_sec))
            if time.perf_counter() - w_start >= 2.0:
                allx = np.concatenate(window) if window else np.zeros(0, np.float32)
                rms = float(np.sqrt((allx * allx).mean())) if len(allx) else 0.0
                window = []
                w_start = time.perf_counter()
                if verbose:
                    print(f"    [mic rms] {rms:.4f}" + ("  ⚠ 麦克风近乎静音" if rms < 0.005 else ""), flush=True)
                if rms < 0.005 and not warned:
                    warned = True
                    print("⚠ 麦克风无信号：检查 系统设置→声音→输入（音量/静音）、"
                          "`sudo killall coreaudiod`，或换用带麦的耳机作为输入设备。", flush=True)

    if source_wav:
        def file_feeder():
            import wave
            with wave.open(source_wav, "rb") as w:
                sr = w.getframerate()
                n = w.getnframes()
                raw = w.readframes(n)
            x16 = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
            nch = w.getnchannels()
            if nch > 1:
                x16 = x16.reshape(-1, nch).mean(axis=1)
            for i in range(0, len(x16), 1600):
                if stop.is_set():
                    break
                src_sec = i / 16000
                asr_in.put((x16[i:i + 1600], src_sec))
                time.sleep(0.01)  # ~10x realtime for test
            # trailing silence + EOF
            z = np.zeros(16000, np.float32)
            for i in range(0, len(z), 1600):
                asr_in.put((z[i:i + 1600], src_sec + i / 16000))
            asr_in.put(None)
        threading.Thread(target=file_feeder, daemon=True).start()
        print(f">>> 测试模式：喂入 {source_wav}（加速 16x）", flush=True)
    else:
        in_stream = sd.InputStream(samplerate=16000, channels=1, dtype="float32",
                                   callback=mic_cb, blocksize=1600, device=input_device)
        threading.Thread(target=feeder, daemon=True).start()
        in_stream.start()
        print(">>> 实时同传已启动。请戴上耳机，对着麦克风说话；Ctrl-C 停止。", flush=True)
    SILENCE = 1.5  # seconds of no new source before force-flushing what was said
    last_src = time.perf_counter()
    src_seen = (0.0, time.perf_counter())  # (source-clock time of the newest ASR event, wall time it arrived)

    def say(units):
        for u in units:
            speak(u.text)

    try:
        done = False
        while not done:
            try:
                batch = [local_events.get(timeout=0.2)]
            except queue.Empty:
                now = time.perf_counter()
                if session:
                    say(session.on_tick(src_seen[0] + now - src_seen[1]))
                elif interp.pending and now - last_src >= SILENCE:
                    flush_mt(force=True)
                    last_src = now
                continue
            while True:  # take everything that piled up while MT kept us busy
                try:
                    batch.append(local_events.get_nowait())
                except queue.Empty:
                    break
            if None in batch:
                done = True
                batch = [ev for ev in batch if ev is not None]
            for ev in (supersede(batch) if session else batch):
                last_src = time.perf_counter()
                if not session:
                    interp.add_commit(ev["text"], ev["src_start"], ev["src_end"])
                    flush_mt(boundary=(ev["reason"] in ("pause", "eof")))
                    continue
                src_seen = (ev["src"], last_src)
                if ev["type"] == "partial":
                    say(session.on_partial(ev["text"], ev["src"]))
                else:
                    say(session.on_final(ev["text"], ev["src"]))
    except KeyboardInterrupt:
        pass
    except Exception as e:
        print(f"\n[错误] {e}", flush=True)
    finally:
        stop.set()
        z = np.zeros(16000, np.float32)
        for i in range(0, len(z), 1600):
            asr_in.put((z[i:i + 1600], time.perf_counter() - mic_start))
        asr_in.put(None)
        if session:
            say(session.on_tick(float("inf")))
        elif interp.pending:
            flush_mt(force=True)
        tts.drain()
        while played < queued and out_stream.active:
            time.sleep(0.1)  # let the queued translation finish playing
        time.sleep(1.0)
        if in_stream is not None:
            in_stream.stop()
        out_stream.stop()
        asr_p.terminate()
        tts.close()
        # the worker is gone: don't let the queues' feeder threads block interpreter exit
        asr_in.cancel_join_thread()
        asr_out.cancel_join_thread()
        print(">>> 已停止。", flush=True)