"""Latency metrics from a pipeline event log, on the source sample clock.

L_play = playback start - source time of the last word covered (the honest lag)
L_gen  = first audio *generated* - same (what the old gate measured; kept to show the gap)
EVS    = playback start - source time of the first word covered (ear-voice span)
speech lag = how far behind an ideal interpreter the whole stream is heard (see speech_lag)
"""
import re
from difflib import SequenceMatcher

from dragoman.latency import tokens

_PUNCT = re.compile(r"[\s，。！？、；：,\.!?;:\"'“”‘’（）()\[\]<>《》\-—…·]+")


def coverage(ref, commits):
    """Share of the reference's characters that appear, in order, in the ASR commits."""
    if not ref:
        return None
    ref = _PUNCT.sub("", ref).lower()
    got = _PUNCT.sub("", "".join(commits)).lower()
    blocks = SequenceMatcher(None, ref, got, autojunk=False).get_matching_blocks()
    return sum(b.size for b in blocks) / len(ref)


def segment_rows(events):
    t0 = next(e["t"] for e in events if e["event"] == "feed_start")
    gen = {e["seq"]: e["t"] for e in events if e["event"] == "tts_first_audio"}
    play = {e["seq"]: e for e in events if e["event"] == "play_start"}
    rows = []
    for e in events:
        if e["event"] != "mt_done" or e.get("src_end") is None or e["seq"] not in play:
            continue
        p = play[e["seq"]]
        rows.append({
            "seq": e["seq"], "text": e["text"], "t": p["t"] - t0,
            "L_play": p["t"] - (t0 + e["src_end"]),
            "L_gen": gen[e["seq"]] - (t0 + e["src_end"]),
            "EVS": p["t"] - (t0 + e["src_start"]),
            "backlog": p["backlog"],
        })
    return rows


def speech_lag(events, lang, src_dur):
    """Mean seconds by which each target token is heard later than an ideal interpreter would
    say it: one that spreads the same tokens evenly over the source audio (LAAL's oracle, over
    the whole stream). A token's time is the middle of its share of its unit's audio. Unlike
    EVS, which is per unit and falls when units are merely cut smaller, this only moves when
    words are heard earlier."""
    t0 = next(e["t"] for e in events if e["event"] == "feed_start")
    chunks = {}
    for e in events:
        if e["event"] == "audio":
            chunks.setdefault(e["seq"], []).append((e["t"] - t0, e["dur"]))
    heard = []
    for e in events:
        if e["event"] != "mt_done" or e["seq"] not in chunks:
            continue
        n = len(tokens(e["text"], lang))
        total = sum(d for _, d in chunks[e["seq"]])
        for j in range(n):
            at = (j + 0.5) / n * total   # seconds into the unit's audio
            for start, dur in chunks[e["seq"]]:
                if at <= dur:
                    heard.append(start + at)
                    break
                at -= dur
    if not heard:
        return None
    return sum(h - j * src_dur / len(heard) for j, h in enumerate(heard)) / len(heard)
