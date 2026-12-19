"""How much do level, noise and reverb cost the streaming recognisers, before any
preprocessing is considered. Degrades a prepared stream, quantises to int16 (as the WebSocket
path does), runs the product's recogniser + VAD loop, scores WER/CER over the whole stream.

  $PY prebench.py en|zh [-n 30] [--only gain,pink,...] [--pre none|norm|gtcrn]
"""
import argparse
import json
import os
import time
from collections import Counter

import numpy as np
import soundfile as sf

import simbench
from dragoman.asr_worker import asr_events
from dragoman.langs import pair

BENCH = os.path.dirname(os.path.abspath(__file__))
OUT = f"{BENCH}/bench-data/pre"


def speech_power(x):
    fr = x[:len(x) // 400 * 400].reshape(-1, 400)
    p = (fr ** 2).mean(1)
    return p[p > p.max() * 1e-4].mean()   # frames within 40 dB of the loudest


def pink(n, rng):
    f = np.fft.rfftfreq(n, 1 / 16000)
    spec = (rng.standard_normal(len(f)) + 1j * rng.standard_normal(len(f))) / np.sqrt(np.maximum(f, 20))
    return np.fft.irfft(spec, n).astype(np.float32)


def babble(n, lang, rng):
    src, _ = sf.read(f"{BENCH}/bench-data/{lang}_100_0.wav", dtype="float32")
    src = src[len(src) // 2:]             # the second half: other sentences than the 30-utterance set mostly
    out = np.zeros(n, dtype=np.float32)
    for _ in range(6):
        off = rng.integers(0, len(src))
        out += np.resize(np.roll(src, -off), n)
    return out


def at_snr(x, noise, snr_db):
    g = np.sqrt(speech_power(x) / (noise ** 2).mean() / 10 ** (snr_db / 10))
    return x + g * noise


def reverb(x, rt60, rng):
    n = int(rt60 * 16000)
    h = rng.standard_normal(n) * np.exp(-6.908 * np.arange(n) / n)   # -60 dB at rt60
    h[0] = 4.0                                                        # direct path: DRR about 0 dB at long rt60
    y = np.convolve(x, h.astype(np.float32))[:len(x)]
    return y * np.sqrt(speech_power(x) / speech_power(y))


def conditions(x, lang):
    rng = np.random.default_rng(0)
    yield "clean", x
    for db in (-50, -40, -30, -20, -10, 10, 20):
        yield f"gain{db:+d}dB", x * 10 ** (db / 20)
    pk = pink(len(x), rng)
    for snr in (20, 10, 5, 0):
        yield f"pink{snr}dB", at_snr(x, pk, snr)
    bb = babble(len(x), lang, rng)
    for snr in (20, 10, 5):
        yield f"babble{snr}dB", at_snr(x, bb, snr)
    for rt in (0.4, 0.8, 1.5):
        yield f"reverb{rt}s", reverb(x, rt, rng)


def levelled(x, manifest, target_db=-25.0):
    """Every utterance at the same speech level: FLEURS en comes in two heaps 35 dB apart, and
    noise mixed against the stream's mean power buries the quiet heap."""
    y = x.copy()
    for u in manifest:
        a, b = int(u["start"] * 16000), int((u["start"] + u["dur"]) * 16000)
        y[a:b] *= np.sqrt(10 ** (target_db / 10) / speech_power(x[a:b]))
    return y


def norm(x, target_db=-20.0):
    """Oracle level: the whole stream scaled so its speech sits at target_db. An upper bound for
    any causal gain control."""
    return x * np.sqrt(10 ** (target_db / 10) / speech_power(x))


def gtcrn(x, model):
    import sherpa_onnx
    cfg = sherpa_onnx.OfflineSpeechDenoiserConfig(
        model=sherpa_onnx.OfflineSpeechDenoiserModelConfig(
            gtcrn=sherpa_onnx.OfflineSpeechDenoiserGtcrnModelConfig(model=model), num_threads=2))
    d = sherpa_onnx.OfflineSpeechDenoiser(cfg)
    out = []
    for i in range(0, len(x), 16000 * 30):
        a = d(x[i:i + 16000 * 30], 16000)
        out.append(np.asarray(a.samples, dtype=np.float32))
    y = np.concatenate(out)
    return np.resize(y, len(x)) if abs(len(y) - len(x)) < 1600 else y


def quantise(x):
    return (np.clip(x, -1, 1) * 32767).astype(np.int16).astype(np.float32) / 32768


def run(lang, x, manifest):
    chunks = (x[i:i + 1600] for i in range(0, len(x), 1600))
    t0 = time.perf_counter()
    trace = list(asr_events(chunks, pair(lang).source, model_dir=None))
    finals = [ev for ev in trace if ev[0] == "final"]
    err = simbench.asr_error(" ".join(u["src"] for u in manifest), " ".join(ev[2] for ev in finals), pair(lang).source)
    return {"err": round(100 * err[0], 1), "err_nonum": round(100 * err[1], 1), "finals": len(finals),
            "reasons": dict(Counter(ev[4] for ev in finals)), "secs": round(time.perf_counter() - t0)}, trace


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("lang", choices=["en", "zh"])
    ap.add_argument("-n", type=int, default=30)
    ap.add_argument("--only", default="")
    ap.add_argument("--pre", default="none")
    ap.add_argument("--raw", action="store_true", help="the stream as recorded, not levelled per utterance")
    ap.add_argument("--gtcrn", default=f"{OUT}/gtcrn/gtcrn_simple.onnx")
    a = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)
    stem = f"{a.lang}_{a.n}_0"
    x, _ = sf.read(f"{BENCH}/bench-data/{stem}.wav", dtype="float32")
    manifest = json.load(open(f"{BENCH}/bench-data/{stem}.json"))
    if not a.raw:
        x, stem = levelled(x, manifest), stem + "L"
    res_path = f"{OUT}/results.json"
    res = json.load(open(res_path)) if os.path.exists(res_path) else {}
    for name, y in conditions(x, a.lang):
        if a.only and not any(name.startswith(p) for p in a.only.split(",")):
            continue
        y = quantise(y)                      # what arrives over the socket
        if a.pre == "norm":
            y = norm(y)
        elif a.pre == "gtcrn":
            y = gtcrn(y, a.gtcrn)
        r, trace = run(a.lang, y.astype(np.float32), manifest)
        key = f"{stem}/{name}/{a.pre}"
        res[key] = r
        json.dump(res, open(res_path, "w"), indent=1)
        json.dump(trace, open(f"{OUT}/{stem}.{name}.{a.pre}.trace.json", "w"), ensure_ascii=False)
        print(key, r, flush=True)
