"""`dragoman file`: a recording in any format ffmpeg reads -> interpretation audio aligned to its
timeline (+ SRT subtitles). The arguments are parsed by dragoman/cli.py."""
import os
import subprocess
import tempfile

from dragoman.i18n import t
from dragoman.offline import interpret_file


def run(args):
    with tempfile.TemporaryDirectory() as tmp:
        wav16 = os.path.join(tmp, "in16k.wav")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", args.audio, "-ac", "1", "-ar", "16000",
                        "-sample_fmt", "s16", wav16], check=True)
        res = interpret_file(wav16, args.direction, args.out, layout=args.layout, clone_audio=args.clone_audio,
                             clone_text=args.clone_text, max_speed=args.max_speed, write_srt=not args.no_srt,
                             glossary=args.glossary, clone_lang=args.clone_lang)
    sped = sum(1 for p in res["placements"] if p.speed > 1.001)
    pushed = sum(1 for (a, _, _), p in zip(res["sentences"], res["placements"]) if p.start > a + 0.05)
    print(t(f"-> {args.out}  （{len(res['sentences'])} 句，{sped} 句提速，{pushed} 句顺延）",
            f"-> {args.out}  ({len(res['sentences'])} sentences, {sped} sped up, {pushed} pushed later)"))
    return 0
