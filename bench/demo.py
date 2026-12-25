#!/usr/bin/env python
"""Listenable demo: left channel = the source speech, right channel = the interpretation,
placed where the system would actually have played it (virtual speaker timeline).

  python demo.py fixtures/en_declaration.wav --direction en
  python demo.py bench-data/zh_30_0.wav --direction zh --seconds 60
"""
import argparse
import os

import numpy as np
import soundfile as sf
from scipy.signal import resample_poly

from dragoman import mt_server
from dragoman.config import TTS_MODEL, clone_ref, clone_setup, product
from dragoman.langs import pair
from pipeline import run_pipeline

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "demo-out")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("wav")
    ap.add_argument("--direction", choices=["zh", "en"], required=True, help="source language")
    ap.add_argument("--seconds", type=float, default=None, help="use only the first N seconds")
    ap.add_argument("--clone-audio", default=None, help="voice reference (8-15s, one speaker)")
    ap.add_argument("--clone-text", default=None, help="its exact transcript")
    ap.add_argument("--tag", default="", help="suffix for the output files")
    args = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)
    name = os.path.splitext(os.path.basename(args.wav))[0] + (f".{args.tag}" if args.tag else "")

    src, sr = sf.read(args.wav, dtype="float32")
    assert sr == 16000 and src.ndim == 1, "expected 16k mono"
    if args.seconds:
        src = src[:int(args.seconds * sr)]
    clip = os.path.join(OUT, f"{name}.src16k.wav")
    sf.write(clip, src, sr, subtype="PCM_16")

    mt_server.ensure()
    target = pair(args.direction).target
    ref_audio, ref_text = (clone_setup(args.clone_audio, args.clone_text, target) if args.clone_audio
                           else clone_ref(target))
    segments = {}
    log = run_pipeline(clip, args.direction, TTS_MODEL, os.path.join(OUT, f"{name}.mono.wav"),
                       os.path.join(OUT, f"{name}.events.jsonl"), segments=segments,
                       tts_clone_audio=ref_audio, tts_clone_text=ref_text,
                       # a reference given on the command line is the voice: without "fixed" the voice pool
                       # (the default since 2026-12-09) replaced it and --clone-audio did nothing
                       **(product(args.direction) | ({"voices": "fixed"} if args.clone_audio else {})))

    out_sr = 24000
    t0 = next(e["t"] for e in log if e["event"] == "feed_start")
    starts = {e["seq"]: e["t"] - t0 for e in log if e["event"] == "play_start"}
    texts = {e["seq"]: e for e in log if e["event"] == "mt_done"}
    for j in (e for e in log if e["event"] == "joined"):   # one piece of sound for several units: under the first, with all their words
        inside = [texts[s] for s in range(j["first"], j["seq"] + 1) if s in texts]
        texts[j["first"]] = dict(inside[0], text=("" if "\u4e00" <= inside[0]["text"][:1] <= "\u9fff" else " ").join(x["text"] for x in inside), src_end=inside[-1]["src_end"])
        segments[j["first"]] = segments.pop(j["seq"])
    left = resample_poly(src, 3, 2).astype(np.float32)
    end = max((starts[s] + sum(len(c) for c in segments[s]) / out_sr for s in starts), default=0)
    right = np.zeros(int(max(len(left) / out_sr, end) * out_sr) + out_sr, dtype=np.float32)
    lines = []
    for seq in sorted(starts):
        pcm = np.concatenate(segments[seq])
        at = int(starts[seq] * out_sr)
        right[at:at + len(pcm)] = pcm[:len(right) - at]
        lines.append(f"{starts[seq]:6.1f}s  (heard source up to {texts[seq]['src_end']:5.1f}s)  {texts[seq]['text']}")
    left = np.pad(left, (0, len(right) - len(left)))
    stereo = os.path.join(OUT, f"{name}.stereo.wav")
    sf.write(stereo, np.stack([left, right], axis=1), out_sr, subtype="PCM_16")
    with open(os.path.join(OUT, f"{name}.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    print(f"\n-> {stereo}   (left: source, right: interpretation)")


if __name__ == "__main__":
    main()
