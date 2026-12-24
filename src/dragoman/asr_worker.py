"""ASR worker process: silero VAD + streaming recognizer + commit logic.

Two commit modes:
  - default (waitk=False): commit at pause endpoints / length cap (sentence-level).
  - waitk=True: wait-k stable-prefix commits — commit text only after it has
    stayed unchanged across one partial update (≈1-2s stability), at word
    boundaries for English. The un-committed tail stays in the live hypothesis,
    so nothing is duplicated or lost; `committed` tracks how much was sent.

Consumes (audio_chunk: np.float32, src_sec: float) tuples from in_q.
Emits events to out_q: ready / partial(text, src) / final(text, src) /
commit(text, seq, reason, src_start, src_end) / asr_done.
src* are seconds on the source sample clock (samples received / 16000).
Receives None in in_q => EOF: feed tail silence, flush, exit.
"""
import glob
import os
import time

import numpy as np
import sherpa_onnx

from dragoman.config import LIVE_ASR, MODELS
from dragoman.stable_prefix import StablePrefix

ASR_DIR = f"{MODELS}/asr"
VAD_MODEL = f"{MODELS}/vad/silero_vad.onnx"

# Product ASR runs on the CPU so the GPU stays with MT and TTS. Confucius4-R2T2 (asr/r2t2-8bit,
# NetEase Youdao's Qwen3-ASR-1.7B fine-tune on MLX) is more accurate - FLEURS en WER 11.0% vs
# 16.7%, zh lag 1.05s vs 1.95s, judge +3.7 en / +1.2..+9 zh - but it is an LLM on the GPU and its
# realtime margin depends on what else uses the GPU: end to end it fell 57s behind while the
# desktop was busy (CPU models: 0.1-0.3s). Opt in with DRAGOMAN_ASR_DIR=.../asr/r2t2-8bit; its tuning
# (8s re-encode window, min_growth) applies automatically. See docs/TECH-STACK.md.
BACKENDS = {
    "zh": ("xasr", LIVE_ASR["zh"]),        # 160ms: FLEURS sim 4.43 -> 3.87s (chrF 68.1 -> 66.7) but the fixture end to end got slower (4.36-4.46 -> 4.53-4.91s)
    "en": ("nemotron", LIVE_ASR["en"]),  # FLEURS 100: 4.69s speech LAAL / chrF 36.8; 160ms: 3.77s / 33.3, numbers read digit by digit
    "es": ("nemotron", LIVE_ASR["es"]),
}
# seconds a partial must survive before it counts as confirmed. Paraformer rewrites its
# hypothesis; Nemotron (greedy transducer) only appends: 0 revisions in 66 partials measured.
STABLE_SEC = {"paraformer": 1.0, "nemotron": 0.0, "zipformer": 1.0, "xasr": 0.0, "r2t2": 0.0, "parakeet-tdt": 1.0}


def _backend_of(model_dir, default):
    """Which loader a model directory needs, from its name (paraformer has no joiner file)."""
    name = os.path.basename(model_dir.rstrip("/"))
    for key in ("r2t2", "parakeet-tdt", "nemotron", "paraformer", "zipformer", "x-asr"):
        if key in name:
            return {"x-asr": "xasr"}.get(key, key)
    return default


# Hotword boost per token. On the term-dense sets (termbench.py) 1.5 took English term recall
# from 67/107 to 90/107 with 3 false insertions and Chinese from 140/163 to 150/163 with none;
# on FLEURS 3.0 inserted 61 terms nobody said and took WER from 16.7% to 26.1%.
HOTWORDS_SCORE = 1.5


def _hotwords_file(glossary, tokens):
    """The glossary's source terms as a sherpa-onnx hotwords file, or None if none can be written."""
    import tempfile
    from dragoman.glossary import given, hotwords
    with open(tokens, encoding="utf-8") as f:
        vocab = {line.rsplit(" ", 1)[0] for line in f.read().splitlines()}
    lines = hotwords(given(glossary), vocab)
    if not lines:
        return None
    with tempfile.NamedTemporaryFile("w", suffix=".hotwords.txt", delete=False, encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return f.name


def _build_recognizer(direction: str, rule2: float, rule3: float, endpointing: bool,
                      model_dir=None, glossary=None):
    """`endpointing` = let the recognizer's trailing-silence rules end utterances.
    Off in wait-k mode: a rule2 reset 0.6s after the last token lands before the
    encoder lookahead has drained, dropping/replaying characters ("百[分之]六十",
    "其中其中"). Utterance ends then come from the VAD alone."""
    backend, d = BACKENDS[direction]
    d = model_dir or os.environ.get("DRAGOMAN_ASR_DIR") or d  # DRAGOMAN_ASR_DIR: A/B another model end to end
    backend = _backend_of(d, backend)
    if backend == "r2t2" and d.endswith("-gguf"):  # llama.cpp on the CPU, see r2t2_llama
        from dragoman.r2t2_llama import R2T2LlamaRecognizer
        return R2T2LlamaRecognizer(os.environ.get("R2T2_LLAMA_URL", "http://127.0.0.1:8091"), direction,
                                   chunk_sec=float(os.environ.get("R2T2_CHUNK_SEC", "0.24")))
    if backend == "r2t2":  # LLM-based, append-only; not a sherpa model
        from dragoman.r2t2_asr import R2T2Recognizer
        # window: re-encode only the last 8s of the utterance. Per-step cost is then bounded
        # (~90ms) instead of growing with utterance length; FLEURS en WER 10.3% unbounded,
        # 10.8% at 8s, 12.0% at 5s. Without it, ASR fell 7-13s behind realtime end to end.
        from dragoman.glossary import context, given
        return R2T2Recognizer(d, direction, chunk_sec=float(os.environ.get("R2T2_CHUNK_SEC", "0.16")),
                              window_sec=float(os.environ.get("R2T2_WINDOW_SEC", "8")),
                              context=context(given(glossary)))
    if backend == "parakeet-tdt":  # experimental: an offline model recognizing the utterance again every 0.56s; English only
        from dragoman.window_asr import WindowRecognizer
        return WindowRecognizer(d, stop_age=float(os.environ.get("DRAGOMAN_WINDOW_STOP_AGE", "0")),
                                pause=float(os.environ.get("DRAGOMAN_WINDOW_PAUSE", "1.0")))
    common = dict(tokens=f"{d}/tokens.txt", num_threads=4, sample_rate=16000, feature_dim=80,
                  enable_endpoint_detection=endpointing, rule1_min_trailing_silence=0.8,
                  rule2_min_trailing_silence=rule2, rule3_min_utterance_length=rule3, provider="cpu")

    def part(name):  # fp32 when present: the int8 exports cost ~5 WER points
        found = sorted(glob.glob(f"{d}/{name}*.onnx"), key=lambda f: ("int8" in f, f))
        return found[0] if found else None

    if part("joiner"):  # transducer: Nemotron, Zipformer, X-ASR
        if "nemotron" in d:
            # Nemotron emits tokens in chunks; the gap between chunks looks like rule2
            # "trailing silence" and resets the stream mid-word. Utterance ends come from the VAD.
            common["enable_endpoint_detection"] = False
        hot = _hotwords_file(glossary, common["tokens"]) if glossary else None
        if hot or os.environ.get("DRAGOMAN_ASR_BEAM"):   # hotwords only exist under beam search
            common.update(decoding_method="modified_beam_search",
                          max_active_paths=int(os.environ.get("DRAGOMAN_ASR_BEAM", "4")))
        if hot:
            common.update(hotwords_file=hot,
                          hotwords_score=float(os.environ.get("DRAGOMAN_ASR_HOTWORDS_SCORE", HOTWORDS_SCORE)))
        return sherpa_onnx.OnlineRecognizer.from_transducer(
            encoder=part("encoder"), decoder=part("decoder"), joiner=part("joiner"), **common)
    return sherpa_onnx.OnlineRecognizer.from_paraformer(
        encoder=f"{d}/encoder.int8.onnx", decoder=f"{d}/decoder.int8.onnx", **common)


def _build_vad():
    config = sherpa_onnx.VadModelConfig(
        silero_vad=sherpa_onnx.SileroVadModelConfig(
            model=VAD_MODEL, threshold=0.5,
            min_silence_duration=0.25, min_speech_duration=0.25,
            window_size=512,
        ),
        sample_rate=16000,
        num_threads=2,
    )
    return sherpa_onnx.VoiceActivityDetector(config, buffer_size_in_seconds=30)


def asr_events(chunks, direction, rule2=0.6, rule3=15.0, endpointing=False, model_dir=None, glossary=None):
    """Recognizer + VAD over an iterable of 16k float32 chunks. Yields, on the source
    sample clock (seconds of audio received):
        ("partial", src, text)                     the live hypothesis changed
        ("final", src, text, speech_end, reason)   the utterance ended (pause / eof)
        ("done", decode_seconds)
    Runs as fast as the audio is supplied, so traces can be recorded faster than realtime.
    """
    recognizer = _build_recognizer(direction, rule2, rule3, endpointing, model_dir, glossary)
    vad = _build_vad()
    stream = recognizer.create_stream()
    if "nemotron35" in (model_dir or os.environ.get("DRAGOMAN_ASR_DIR") or BACKENDS[direction][1]):
        stream.set_option("language", direction)   # the multilingual model: named, not left to its detection
    # leading silence: streaming encoder needs left context before the first word
    stream.accept_waveform(16000, np.zeros(int(0.3 * 16000), dtype=np.float32))
    while recognizer.is_ready(stream):
        recognizer.decode_stream(stream)

    st = {"fed": 0, "in_speech": False, "speech_start": None, "silence_start": None,
          "last_partial": "", "dec": 0.0}

    def now_src():
        return st["fed"] / 16000

    def finalize(reason):
        text = getattr(recognizer, "final_result", recognizer.get_result)(stream).strip()
        speech_end = st["silence_start"] if st["silence_start"] is not None else now_src()
        st.update(last_partial="", in_speech=False, speech_start=None, silence_start=None)
        recognizer.reset(stream)
        if text:
            yield ("final", now_src(), text, speech_end, reason)

    def feed(audio):
        t0 = time.perf_counter()
        st["fed"] += len(audio)
        vad.accept_waveform(audio)
        stream.accept_waveform(16000, audio)
        while recognizer.is_ready(stream):
            recognizer.decode_stream(stream)
        st["dec"] += time.perf_counter() - t0

        if vad.is_speech_detected():
            if not st["in_speech"]:
                st["speech_start"] = now_src()
            st["in_speech"] = True
            st["silence_start"] = None
        elif st["in_speech"] and getattr(recognizer, "own_endpoints", False):
            st["silence_start"] = st["silence_start"] if st["silence_start"] is not None else now_src()
        elif st["in_speech"]:
            if st["silence_start"] is None:
                st["silence_start"] = now_src()
            else:
                silence = now_src() - st["silence_start"]
                overlong = (st["speech_start"] is not None
                            and now_src() - st["speech_start"] >= rule3)
                if silence >= 0.9 or (overlong and silence >= 0.3):
                    # VAD silence ends the utterance; an overlong one ends at the first short
                    # pause so the hypothesis (and the recognizer's context) stays bounded
                    yield from finalize("pause")
                    return

        text = recognizer.get_result(stream).strip()
        if text and text != st["last_partial"]:
            st["last_partial"] = text
            yield ("partial", now_src(), text)
        if recognizer.is_endpoint(stream):
            yield from finalize("pause")

    for audio in chunks:
        yield from feed(audio)

    # EOF: mark utterance end, feed tail silence so decoder finalizes, then flush.
    eof_speech_end = st["silence_start"] if st["silence_start"] is not None else now_src()
    for _ in range(8):
        yield from feed(np.zeros(1600, dtype=np.float32))
    stream.input_finished()
    while recognizer.is_ready(stream):
        recognizer.decode_stream(stream)
    if recognizer.get_result(stream).strip():
        st["silence_start"] = eof_speech_end
        yield from finalize("eof")
    yield ("done", st["dec"])


def run_asr_worker(in_q, out_q, direction: str, rule2=0.6, rule3=15.0,
                   commit_interval=None, waitk=False, min_chars=4, model_dir=None, glossary=None):
    """Process entry point: audio chunks in, partial / commit / asr_done events out.
    waitk=True commits stable prefixes as they settle; otherwise whole utterances."""
    sp = StablePrefix(direction, min_chars, STABLE_SEC[_backend_of(model_dir or "", BACKENDS[direction][0])])
    seq = 0

    def commit(text, reason, src_start, src_end):
        nonlocal seq
        seq += 1
        out_q.put({"t": time.perf_counter(), "type": "commit", "text": text.strip(), "seq": seq,
                   "reason": reason, "src_start": src_start, "src_end": src_end})

    chunks = (item[0] for item in iter(in_q.get, None))
    out_q.put({"t": time.perf_counter(), "type": "ready"})
    for ev in asr_events(chunks, direction, rule2, rule3, endpointing=not waitk, model_dir=model_dir,
                         glossary=glossary):
        if ev[0] == "partial":
            _, src, text = ev
            out_q.put({"t": time.perf_counter(), "type": "partial", "text": text, "src": src})
            c = sp.update(text, src) if waitk else None
            if c:
                commit(c.text, "prefix", c.src_start, c.src_end)
        elif ev[0] == "final":
            _, src, text, speech_end, reason = ev
            out_q.put({"t": time.perf_counter(), "type": "final", "text": text, "src": src,
                       "soft": reason == "pause"})   # ended on a pause: no evidence the sentence is over
            c = sp.finalize(text, speech_end)
            if c:
                commit(c.text, reason, c.src_start, c.src_end)
        elif ev[0] == "done":
            out_q.put({"t": time.perf_counter(), "type": "asr_done", "dec_sec": ev[1]})
