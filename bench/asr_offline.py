"""Recognition candidates, first sieve: each FLEURS sentence recognized whole (the model's ceiling), then translated whole.

  python asr_offline.py en|zh <model> [--hotwords a,b,c]   ->  bench-data/runs/<stem>.<model>.asrwhole.json, then judge.py on it
  python asr_offline.py en|zh current                      ->  the product's streaming finals, attributed per sentence (asr_whole.py)

Prints the error rate (same normalisation as simbench), for English the share of the gold transcript's capitalised
mid-sentence words that were recognized, and the time taken against the audio's length.
"""
import argparse
import glob
import json
import re
import time

import numpy as np
import soundfile as sf

import judge
from dragoman.langs import pair
from dragoman.mt_client import MtClient
from simbench import asr_error

CAND = "/Users/yisiliu/Workspace/models/dragoman/asr/candidates"


def one(pattern):
    hits = sorted(glob.glob(f"{CAND}/{pattern}"))
    assert hits, pattern
    return hits[0]


def load(model, hotwords, threads):
    import sherpa_onnx as so
    if model in ("parakeet-v2", "parakeet-ultra"):
        d = {"parakeet-v2": "sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8", "parakeet-ultra": "sherpa-onnx-nemo-parakeet-tdt-0.6b-ultra"}[model]
        return so.OfflineRecognizer.from_transducer(encoder=one(f"{d}/encoder*.onnx"), decoder=one(f"{d}/decoder*.onnx"),
                                                    joiner=one(f"{d}/joiner*.onnx"), tokens=one(f"{d}/tokens.txt"),
                                                    num_threads=threads, model_type="nemo_transducer")
    if model in ("qwen3-asr", "rumble"):
        d = {"qwen3-asr": "sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25", "rumble": "sherpa-onnx-rumble-2-flash-int8-2026-12-04"}[model]
        return so.OfflineRecognizer.from_qwen3_asr(conv_frontend=one(f"{d}/conv_frontend*.onnx"), encoder=one(f"{d}/encoder*.onnx"),
                                                   decoder=one(f"{d}/decoder*.onnx"), tokenizer=one(f"{d}/tokenizer"),
                                                   num_threads=threads, hotwords=hotwords)
    if model in ("funasr-int8", "funasr-fp16"):
        d = {"funasr-int8": "sherpa-onnx-funasr-nano-int8-2025-12-30", "funasr-fp16": "sherpa-onnx-funasr-nano-fp16-2025-12-30"}[model]
        return so.OfflineRecognizer.from_funasr_nano(encoder_adaptor=one(f"{d}/encoder_adaptor*.onnx"), llm=one(f"{d}/llm*.onnx"),
                                                     embedding=one(f"{d}/embedding*.onnx"), tokenizer=one(f"{d}/*[Qq]wen*"),
                                                     num_threads=threads, hotwords=hotwords)
    raise SystemExit(f"unknown model {model}")


def names(gold):
    """Capitalised words that do not open a sentence: mostly proper names."""
    out = []
    for sent in re.split(r"(?<=[.!?])\s+", gold):
        out += [w.lower() for w in re.findall(r"[A-Za-z][A-Za-z'-]+", sent)[1:] if w[0].isupper()]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("direction")
    ap.add_argument("model")
    ap.add_argument("--hotwords", default="")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--tag", default="")
    ap.add_argument("-n", default="30")
    ap.add_argument("--stem", default=None, help="a prepared stream other than FLEURS (termbench.py)")
    args = ap.parse_args()
    d, D = args.direction, judge.DATA
    stem = args.stem or f"{d}_{args.n}_0"
    man = json.load(open(f"{D}/{stem}.json"))
    if args.model == "current":
        asr = "nemotron-560ms" if d == "en" else "x-asr-480ms"
        texts = {r["id"]: r["asr"] for r in json.load(open(f"{D}/runs/{stem}.{asr}.asrwhole.base1214.json"))}
        rows, took, audio = [dict(id=u["id"], asr=texts[u["id"]], hyp=None) for u in man], 0, 1
    else:
        rec = load(args.model, args.hotwords, args.threads)
        wav, sr = sf.read(f"{D}/{stem}.wav", dtype="float32")
        rows, took, audio = [], 0.0, 0.0
        mt = MtClient("http://127.0.0.1:8090/v1/chat/completions", style="hymt")
        for u in man:
            a, b = int(float(u["start"]) * sr), int((float(u["start"]) + float(u["dur"])) * sr)
            t0 = time.perf_counter()
            st = rec.create_stream()
            st.accept_waveform(sr, np.ascontiguousarray(wav[a:b]))
            rec.decode_stream(st)
            took += time.perf_counter() - t0
            audio += (b - a) / sr
            text = st.result.text.strip()
            rows.append(dict(id=u["id"], asr=text, hyp=mt.translate_prefix(d, "", "", text, "", True) if text else ""))
        out = f"{D}/runs/{stem}.{args.model}{args.tag}.asrwhole.json"
        json.dump(rows, open(out, "w"), ensure_ascii=False)
    src = pair(d).source
    err, err_nonum = asr_error(" ".join(u["src"] for u in man), " ".join(r["asr"] for r in rows), src)
    line = f"[{stem}] {args.model}{args.tag}: error {err:.1%} ({err_nonum:.1%} without numbers)"
    if src == "en":
        got = [(w, w in re.findall(r"[a-z'-]+", r["asr"].lower())) for u, r in zip(man, rows) for w in names(u["src_raw"])]
        line += f"  names {sum(ok for _, ok in got)}/{len(got)}"
    print(line + (f"  {took:.0f}s for {audio:.0f}s of audio (x{took / audio:.2f}, {args.threads} threads)" if took else ""))


if __name__ == "__main__":
    main()
