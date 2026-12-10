#!/usr/bin/env python
"""Offline interpretation: audio file -> aligned interpretation audio (+ SRT subtitles).

  dragoman file talk.wav --direction en --out talk.interp.wav
  dragoman file talk.m4a --direction zh --out out.wav --layout dual --clone-audio me.wav --clone-text "..."
"""
import argparse
import os
import subprocess
import tempfile

from dragoman.offline import interpret_file


def main():
    ap = argparse.ArgumentParser(description="离线同传：音频文件 → 对齐时间轴的译文语音 + SRT")
    ap.add_argument("audio", help="any format ffmpeg reads")
    ap.add_argument("--direction", choices=["zh", "en"], required=True, help="source language")
    ap.add_argument("--out", required=True, help="output .wav")
    ap.add_argument("--layout", choices=["stereo", "dual", "mono"], default="stereo",
                    help="stereo = L source / R interpretation; dual = interpretation on both; mono = interpretation only")
    ap.add_argument("--clone-audio", default=None, help="voice reference (8-15s, one speaker)")
    ap.add_argument("--clone-text", default=None, help="its transcript")
    ap.add_argument("--max-speed", type=float, default=1.3, help="atempo ceiling when a translation overruns its slot")
    ap.add_argument("--no-srt", action="store_true")
    ap.add_argument("--glossary", default=None, help="source term<TAB>translation per line")
    args = ap.parse_args()

    with tempfile.TemporaryDirectory() as tmp:
        wav16 = os.path.join(tmp, "in16k.wav")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", args.audio, "-ac", "1", "-ar", "16000",
                        "-sample_fmt", "s16", wav16], check=True)
        res = interpret_file(wav16, args.direction, args.out, layout=args.layout, clone_audio=args.clone_audio,
                             clone_text=args.clone_text, max_speed=args.max_speed, write_srt=not args.no_srt,
                             glossary=args.glossary)
    sped = sum(1 for p in res["placements"] if p.speed > 1.001)
    pushed = sum(1 for (a, _, _), p in zip(res["sentences"], res["placements"]) if p.start > a + 0.05)
    print(f"-> {args.out}  ({len(res['sentences'])} sentences, {sped} sped up, {pushed} pushed later)")


if __name__ == "__main__":
    main()
