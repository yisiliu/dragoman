"""Recognition candidates, second sieve: an offline model made to stream by recognizing the utterance so far again
every `--step` seconds. Writes a trace simbench can replay:

  python asr_window.py en parakeet-v2            ->  bench-data/en_30_0.win-parakeet-v2.trace.jsonl
  python simbench.py run --direction en --policy la --asr win-parakeet-v2 ...

Times are on the source sample clock, as if run live: a hypothesis is stamped with the audio position it was asked at
plus the wall time the model took, and no new pass starts while one is running. Utterances end on the product's rule
(asr_worker.asr_events: VAD silence 0.9s, or 0.3s once the utterance is over `rule3` seconds long).
"""
import argparse
import json
import re
import time

import numpy as np
import soundfile as sf

import judge
from asr_offline import load
from dragoman.asr_worker import _build_vad

SR = 16000
TAIL = re.compile(r"[\s.,!?;:。，！？；：、…]+$")


def partial_text(text, drop):
    """A hypothesis for audio cut mid-word: without the closing punctuation the model puts on anything it is given
    (the policy would take the full stop for the sentence's end), and without its last `drop` words."""
    text = TAIL.sub("", text)
    if drop and " " in text:
        text = " ".join(text.split(" ")[:-drop])
    elif drop:
        text = text[:-drop]
    return TAIL.sub("", text)


def agreed(prev, text):
    """The words two consecutive passes agree on, from the start (compared without case or punctuation)."""
    key = lambda w: re.sub(r"\W", "", w).lower()
    a, b = prev.split(), text.split()
    n = 0
    while n < min(len(a), len(b)) and key(a[n]) == key(b[n]):
        n += 1
    return " ".join(b[:n])


def events(x, rec, step, drop, rule3=15.0, agree=False):
    vad = _build_vad()
    raw = ""

    def decode(a, b):
        t0 = time.perf_counter()
        st = rec.create_stream()
        st.accept_waveform(SR, np.ascontiguousarray(x[a:b]))
        rec.decode_stream(st)
        return st.result.text.strip(), time.perf_counter() - t0

    begin, speech_start, silence_start, in_speech = 0, None, None, False
    busy_until, next_at, last, spent = 0.0, step, "", 0.0
    for i in range(0, len(x), 1600):
        chunk = x[i:i + 1600]
        fed = i + len(chunk)
        now = fed / SR
        vad.accept_waveform(chunk)
        end = False
        if vad.is_speech_detected():
            if not in_speech:
                speech_start = now
            in_speech, silence_start = True, None
        elif in_speech:
            if silence_start is None:
                silence_start = now
            else:
                silence = now - silence_start
                end = silence >= 0.9 or (now - speech_start >= rule3 and silence >= 0.3)
        if end:
            text, dt = decode(begin, fed)
            spent += dt
            if text:
                yield ["final", round(max(now, busy_until) + dt, 3), text, silence_start, "pause"]
            busy_until = max(now, busy_until) + dt
            begin, in_speech, speech_start, silence_start, last = fed, False, None, None, ""
            raw = ""
            next_at = now + step
        elif now >= next_at and now >= busy_until:
            # the VAD is not asked whether anyone is speaking: on FLEURS it misses sentence openings, and the
            # product's streaming recognizer hears everything too. The model's own empty answer trims the silence.
            text, dt = decode(begin, fed)
            spent += dt
            busy_until, next_at = now + dt, now + step
            if not text:
                begin = max(begin, fed - SR // 2)
            if in_speech and silence_start is not None:
                # the speaker has paused: the audio is not cut mid-word, so the last word can be believed. Not the full
                # stop: the model closes whatever it is given, and a breath after "11:35" ended the sentence before "p.m."
                text = partial_text(text, 0)
            else:
                both = agreed(raw, text) if agree else text
                raw = text
                text = partial_text(both, 0 if agree else drop)
                if agree and len(text) < len(last):
                    continue   # the passes disagree further back than what was already given out: wait
            if text and text != last:
                last = text
                yield ["partial", round(now + dt, 3), text]
    if begin < len(x):
        text, dt = decode(begin, len(x))
        spent += dt
        if text:
            yield ["final", round(len(x) / SR + dt, 3), text, silence_start or len(x) / SR, "eof"]
    yield ["done", spent]


def sentence_end(tokens, at_least=2):
    """Index of the last token that closes a sentence the model has already gone past: a full stop, question or
    exclamation mark followed by `at_least` more words, the first one capitalised ("p.m." and "12.5" are not)."""
    best = None
    for i, tok in enumerate(tokens[:-1]):
        nxt = tokens[i + 1]
        if tok.strip() in (".", "?", "!", "。", "？", "！") and nxt[:1] == " " and nxt[1:2].isupper() \
                and sum(t[:1] == " " for t in tokens[i + 1:]) >= at_least:
            best = i
    return best


def events_model(x, rec, step, pause=1.0, stop_age=0.0, rule3=15.0, longest=25.0):
    """The model, not the VAD, says where utterances are cut. A sentence it has closed and moved past in two passes
    running is frozen: its text stays in front of every later hypothesis and its audio is dropped from the window,
    cut at the next word's own timestamp. The utterance ends when the last word is `pause` seconds old and two
    passes agree (or 0.4s once the utterance is over `rule3` seconds long)."""
    begin, opened, frozen, prev, last = 0, 0, "", "", ""
    busy_until, next_at, spent = 0.0, step, 0.0

    def decode(a, b):
        t0 = time.perf_counter()
        st = rec.create_stream()
        st.accept_waveform(SR, np.ascontiguousarray(x[a:b]))
        rec.decode_stream(st)
        return list(st.result.tokens), list(st.result.timestamps), time.perf_counter() - t0

    for i in range(0, len(x) + 1600, 1600):
        fed = min(i + 1600, len(x))
        now, eof = fed / SR, i >= len(x)
        if not eof and (now < next_at or now < busy_until):
            continue
        tokens, times, dt = decode(begin, fed)
        spent += dt
        at = max(now, busy_until) + dt
        busy_until, next_at = at, now + step
        text = "".join(tokens).strip()
        if not text:
            if not frozen:
                begin, opened = max(begin, fed - SR // 2), fed
            continue
        k = sentence_end(tokens)
        if k is not None:
            sent = "".join(tokens[:k + 1]).strip()
            if prev.startswith(sent):
                frozen += sent + " "
                begin += int(max(times[k] + 0.08, times[k + 1] - 0.3) * SR)
                tokens, times = tokens[k + 1:], times[k + 1:]
                text = "".join(tokens).strip()
        prev = text
        age = now - (begin / SR + times[-1]) if times else 0.0
        over = now - opened / SR >= rule3
        whole = (frozen + text).strip()
        if eof or ((age >= pause or (over and age >= 0.4)) and whole == last_whole(last, whole)) or now - opened / SR >= longest:
            yield ["final", round(at, 3), whole, round(now - age + 0.3, 3), "eof" if eof else "pause"]
            # keep what came after the last word: the next sentence may have begun without the model saying so yet
            begin = min(fed, begin + int((times[-1] + 0.3) * SR)) if times else fed
            opened, frozen, prev, last = begin, "", "", ""
            if eof:
                break
            continue
        # the model closes whatever it is given, so its last full stop means nothing while the speaker is mid-word; once
        # the last word is `stop_age` old it does, and the policy can finish the sentence without waiting for the final
        out = (frozen + (text if stop_age and age >= stop_age else partial_text(text, 0))).strip()
        if out and out != last:
            last = out
            yield ["partial", round(at, 3), out]
    yield ["done", spent]


def last_whole(last, whole):
    """True-ish comparison target: the previous partial with the closing punctuation the model adds put aside."""
    return whole if TAIL.sub("", whole) == TAIL.sub("", last) else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("direction")
    ap.add_argument("model")
    ap.add_argument("--step", type=float, default=0.56)
    ap.add_argument("--drop", type=int, default=1, help="words (characters, unspaced) left off the end of a partial")
    ap.add_argument("--cut", choices=["vad", "model"], default="model", help="who ends utterances")
    ap.add_argument("--pause", type=float, default=1.0)
    ap.add_argument("--stop-age", type=float, default=0.0, help="believe a closing full stop once the last word is this old (0: never)")
    ap.add_argument("--agree", action="store_true", help="a partial is the words two consecutive passes agree on")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--hotwords", default="")
    ap.add_argument("--tag", default="")
    ap.add_argument("-n", default="30")
    ap.add_argument("--stem", default=None, help="a prepared stream other than FLEURS (termbench.py)")
    args = ap.parse_args()
    stem = args.stem or f"{args.direction}_{args.n}_0"
    x, sr = sf.read(f"{judge.DATA}/{stem}.wav", dtype="float32")
    assert sr == SR
    rec = load(args.model, args.hotwords, args.threads)
    name = f"win-{args.model}{args.tag}"
    n = dict(partial=0, final=0)
    with open(f"{judge.DATA}/{stem}.{name}.trace.jsonl", "w") as f:
        for ev in (events_model(x, rec, args.step, args.pause, args.stop_age) if args.cut == "model" else
                   events(x, rec, args.step, args.drop, agree=args.agree)):
            f.write(json.dumps(ev, ensure_ascii=False) + "\n")
            if ev[0] in n:
                n[ev[0]] += 1
    print(f"[{stem}] {name}: {n['partial']} partials, {n['final']} finals, model time {ev[1]:.0f}s for {len(x) / SR:.0f}s of audio "
          f"(x{ev[1] / (len(x) / SR):.2f}, {args.threads} threads)")


if __name__ == "__main__":
    main()
