#!/usr/bin/env python
"""Speaker-tracking bench: FLEURS streams (simbench.py prep) have a new speaker per utterance
and a gender label per recording. Measures what the voice casting rests on:
  pitch    gender from the pitch of one window, against the label
  sims     CAM++ cosine between two windows of one utterance / of utterances of opposite gender
  track    SpeakerTracker over the stream, a window every `--step` seconds as the units come:
           wrong switches inside an utterance, speaker changes caught, voice gender right

  python spkbench.py --stem en_100_0 --direction en
"""
import argparse
import json

import numpy as np
import soundfile as sf

from dragoman.speakers import FEMALE_ABOVE_HZ, SpeakerTracker, pitch_hz, voiced
from dragoman.voices import SAME, OTHER, WINDOW_SEC, embedder
from simbench import DATA, _rows

SR = 16000


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stem", required=True)
    ap.add_argument("--direction", choices=["en", "zh"], required=True)
    ap.add_argument("--step", type=float, default=1.5)
    ap.add_argument("--same", type=float, default=SAME)
    ap.add_argument("--other", type=float, default=OTHER)
    args = ap.parse_args()
    x, _ = sf.read(f"{DATA}/{args.stem}.wav", dtype="float32")
    manifest = json.load(open(f"{DATA}/{args.stem}.json"))
    label = {}
    for r in _rows(args.direction):
        label.setdefault(r[0], "f" if r[-1].strip() == "FEMALE" else "m")   # prep takes the first recording too
    for u in manifest:
        u["gender"] = label[u["id"]]
    embed = embedder()
    use = int(2.5 * SR)   # seconds of speech the tracker judges on

    def unit(e):
        e = np.asarray(e)
        return e / np.linalg.norm(e)

    right = total = 0
    same, cross = [], []
    prev = None
    for u in manifest:
        a = int(u["start"] * SR)
        clip = x[a:a + int(u["dur"] * SR)]
        speech = voiced(clip, SR)
        f0 = pitch_hz(speech[:use], SR)
        if f0 is not None:
            total += 1
            right += ("f" if f0 >= FEMALE_ABOVE_HZ else "m") == u["gender"]
        e1 = unit(embed(speech[:use]))
        if len(speech) >= 2 * use:
            same.append(float(e1 @ unit(embed(speech[use:2 * use]))))
        if prev is not None and prev[1] != u["gender"]:
            cross.append(float(e1 @ prev[0]))
        prev = (e1, u["gender"])
    q = lambda v: " / ".join(f"{np.percentile(v, p):.2f}" for p in (5, 25, 50, 75, 95))
    print(f"[{args.stem}] pitch: gender right {right}/{total} (2.5s of speech)")
    print(f"  sims p5/25/50/75/95: same speaker {q(same)} (n={len(same)})   other gender {q(cross)} (n={len(cross)})")

    # every utterance is a new speaker here, so no cap on their number
    tracker = SpeakerTracker(embed, SR, same=args.same, other=args.other, max_speakers=10 ** 6)
    caught = changes = voice_ok = voiced_windows = 0
    seen = {}   # utterance index -> the speaker of each window that ends inside it
    final = {}  # utterance index -> speaker of its last window
    for end in np.arange(WINDOW_SEC, len(x) / SR, args.step):
        k = next((i for i, u in enumerate(manifest) if u["start"] + 1.0 <= end <= u["start"] + u["dur"] + 0.5), None)
        if k is None:
            continue   # the window ends in a gap: no unit is spoken there
        who = tracker.assign(x[int((end - WINDOW_SEC) * SR):int(end * SR)])
        voiced_windows += 1
        voice_ok += who.gender == manifest[k]["gender"]
        seen.setdefault(k, []).append(who.index)
        final[k] = who.index
    for k in range(1, len(manifest)):
        if k in final and k - 1 in final and manifest[k]["gender"] != manifest[k - 1]["gender"]:
            changes += 1
            caught += final[k] != final[k - 1]
    # one switch per utterance is the change itself arriving a window late; more is a voice flapping
    flaps = sum(max(0, sum(a != b for a, b in zip(v, v[1:])) - 1) for v in seen.values())
    late = sum(len(v) > 1 and v[0] != v[-1] for v in seen.values())
    print(f"  track (same {args.same}, other {args.other}): extra switches inside an utterance {flaps} "
          f"in {len(seen)} utterances ({late} changed one window late)   "
          f"changes caught {caught}/{changes} (opposite gender)   voice gender right {voice_ok}/{voiced_windows}   "
          f"speakers found {len(tracker.speakers)}")


if __name__ == "__main__":
    main()
