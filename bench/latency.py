"""Simultaneous-translation metrics comparable with published numbers.

LAAL (Length-Adaptive Average Lagging, Papi et al. 2022): how far, on average, the
translation trails an ideal interpreter who spreads the output evenly over the
source. `delays[i]` is when target token i was emitted, in seconds from the start
of its source utterance (computation-aware when taken from the wall clock).
chrF (Popovic 2015): character n-gram F2, n=1..6, no external dependency.
"""
import re
from collections import Counter

from dragoman.langs import spaced

_PUNCT = re.compile(r"[\s，。！？、；：,.!?;:\"'“”‘’（）()\[\]《》\-—…·]+")


def tokens(text, lang):
    """Latency is counted in characters for zh and in words for en."""
    return text.split() if spaced(lang) else list(_PUNCT.sub("", text))


def laal(delays, src_dur, ref_len):
    if not delays:
        return None
    pace = src_dur / max(len(delays), ref_len)
    tau = next((i for i, d in enumerate(delays) if d >= src_dur), len(delays) - 1) + 1
    return sum(d - i * pace for i, d in enumerate(delays[:tau])) / tau


def yaal(delays, src_dur, ref_len):
    """LongYAAL's per-segment term (Polák et al. 2025): LAAL without the cut at the source's end. LAAL stops counting
    at the first token emitted after the sentence is over, so the later a sentence's tail comes the less of it is
    measured; here every token the sentence got counts. Needs the tokens attributed by content (reseg.py)."""
    if not delays:
        return None
    pace = src_dur / max(len(delays), ref_len)
    return sum(d - i * pace for i, d in enumerate(delays)) / len(delays)


def chrf(hyp, ref, max_n=6, beta=2.0):
    hyp, ref = re.sub(r"\s+", "", hyp), re.sub(r"\s+", "", ref)
    precisions, recalls = [], []
    for n in range(1, max_n + 1):
        h = Counter(hyp[i:i + n] for i in range(len(hyp) - n + 1))
        r = Counter(ref[i:i + n] for i in range(len(ref) - n + 1))
        if not h or not r:
            continue
        match = sum((h & r).values())
        precisions.append(match / sum(h.values()))
        recalls.append(match / sum(r.values()))
    if not precisions:
        return 0.0
    p, r = sum(precisions) / len(precisions), sum(recalls) / len(recalls)
    if p + r == 0:
        return 0.0
    return 100 * (1 + beta ** 2) * p * r / (beta ** 2 * p + r)
