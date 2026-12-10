"""What the echo canceller is worth to the recognizer, in a simulated room.

The microphone hears the speaker (a FLEURS stream) plus an "interpretation" coming back from a
loudspeaker (another stream, through a synthetic 80 ms room, 180 ms late). The live recognizer
transcribes three signals - the speaker alone, the microphone, the microphone after
dragoman.aec - and the word error rate of each against the reference says how much of the
damage the canceller undoes. A simulation: no loudspeaker non-linearity, no clock drift.

    python aecbench.py --direction en --echo-db 0 -10
"""
import argparse
import json

import numpy as np
import soundfile as sf

from dragoman.aec import EchoCanceller
from dragoman.asr_worker import asr_events
from dragoman.langs import pair
from simbench import asr_error


def wer(ref, hyp, lang):
    return asr_error(ref, hyp, lang)[0]


def rms_speech(x):
    """Level of the loud parts (FLEURS is ~40 dB under web audio: nothing absolute here)."""
    frames = np.sqrt((x[:len(x) // 400 * 400].reshape(-1, 400) ** 2).mean(axis=1))
    return float(np.sqrt((frames[frames > 0.3 * frames.max()] ** 2).mean()))


def transcribe(x, lang):
    return " ".join(ev[2] for ev in asr_events((x[i:i + 1600] for i in range(0, len(x), 1600)), lang)
                    if ev[0] == "final")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--direction", default="en")
    ap.add_argument("--stem", help="the speaker's stream; default <direction>_30_0")
    ap.add_argument("--far", help="16 kHz wav played back as the interpretation; default the reverse direction's stream")
    ap.add_argument("--echo-db", type=float, nargs="+", default=[0.0, -10.0],
                    help="level of the echo at the microphone relative to the speaker")
    args = ap.parse_args()
    p = pair(args.direction)
    stem = args.stem or f"{args.direction}_30_0"
    utts = json.load(open(f"bench-data/{stem}.json", encoding="utf-8"))
    near, _ = sf.read(f"bench-data/{stem}.wav", dtype="float32")
    far, _ = sf.read(args.far or f"bench-data/{p.target}_30_0.wav", dtype="float32")
    far = np.resize(far, len(near))
    rng = np.random.default_rng(1)
    h = rng.standard_normal(1280) * np.exp(-np.arange(1280) / 256)
    echo = np.concatenate([np.zeros(2880), np.convolve(far, h)])[:len(near)]
    ref = " ".join(u["src"] for u in utts)
    print(f"{args.direction}: {len(utts)} utterances, {len(near) / 16000:.0f}s; reference signal WER "
          f"{wer(ref, transcribe(near, p.source), p.source):.1%}")
    for level in args.echo_db:
        e = (echo * rms_speech(near) / rms_speech(echo) * 10 ** (level / 20)).astype(np.float32)
        mic = near + e
        aec, out = EchoCanceller(), []
        for i in range(0, len(mic), 1600):
            aec.far(far[i:i + 1600])
            out.append(aec.near(mic[i:i + 1600]))
        clean = np.concatenate(out)
        r = clean - near[:len(clean)]
        removed = 10 * np.log10((e[:len(clean)] ** 2).mean() / (r ** 2).mean())
        print(f"  echo {level:+.0f} dB: WER microphone {wer(ref, transcribe(mic, p.source), p.source):.1%}"
              f" -> cancelled {wer(ref, transcribe(clean, p.source), p.source):.1%}"
              f"   (echo removed {removed:.1f} dB over the whole stream)")


if __name__ == "__main__":
    main()
