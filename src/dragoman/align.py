"""Offline time alignment: where each translated sentence's speech goes on the timeline.

Each translation starts with its source sentence. If it does not fit before the next
source sentence starts (minus a gap), it is sped up, up to `max_speed`; whatever still
does not fit pushes the following segments later - segments never overlap, and a pushed
segment snaps back to its own source time as soon as the backlog clears.
"""
import re
from dataclasses import dataclass


def sentence_times(start, end, sentences):
    """Split an utterance's [start, end) over its sentences in proportion to their length
    (the streaming ASR gives no word timestamps). -> [(start, end, text)]"""
    weights = [max(1, len(s.strip())) for s in sentences]
    total = sum(weights)
    out, t = [], start
    for s, w in zip(sentences, weights):
        t_next = t + (end - start) * w / total
        out.append((t, t_next, s))
        t = t_next
    if out:
        out[-1] = (out[-1][0], end, out[-1][2])
    return out


def times_from_partials(partials, sentences, lag=0.5, span=None):
    """Sentence times from the ASR's partial history [(src_time, text_so_far)]: a sentence
    starts when its first words first showed up and ends when its last words did, each
    minus the recognizer's lag. Falls back to `span` for text the partials do not contain.
    -> [(start, end, text)]"""
    out = []
    span = span or (partials[0][0] - lag, partials[-1][0] - lag)
    for sent in sentences:
        words = sent.split()
        head, tail = (words[0], words[-1]) if len(words) > 1 else (sent[:2], sent[-2:])
        t0 = next((t for t, txt in partials if head in txt), None)
        t1 = next((t for t, txt in partials if tail in txt), None)
        a = t0 - lag if t0 is not None else (out[-1][1] if out else span[0])
        b = max(t1 - lag, a + 0.3) if t1 is not None else span[1]
        out.append((a, b, sent))
    return out


_CLAUSE = re.compile(r"(?<=[,;，；])\s*")


def split_long(sentences, max_sec=8.0, min_sec=2.5):
    """Cut sentences longer than max_sec at clause punctuation, timing the parts in
    proportion to their length, so each placed segment stays close to its own source.
    Parts shorter than min_sec are merged into their neighbour: a two-word clause on
    its own made the MT print dictionary alternatives ("政府/政权")."""
    out = []
    for a, b, text in sentences:
        parts = [p for p in _CLAUSE.split(text) if p.strip()]
        if b - a <= max_sec or len(parts) < 2:
            out.append((a, b, text))
            continue
        timed = sentence_times(a, b, parts)
        groups, cur = [], None  # greedy: accumulate clauses until a group is at least min_sec long
        for pa, pb, pt in timed:
            cur = (pa, pb, pt) if cur is None else (cur[0], pb, _join(cur[2], pt))
            if pb - cur[0] >= min_sec:
                groups.append(cur)
                cur = None
        if cur is not None:  # leftover too short: onto the previous group
            if groups:
                ga, _, gt = groups[-1]
                groups[-1] = (ga, cur[1], _join(gt, cur[2]))
            else:
                groups.append(cur)
        out += groups
    return out


def _join(left, right):
    cjk = left and ("\u4e00" <= left[-1] <= "\u9fff" or left[-1] in "，。；：！？")
    return left + ("" if cjk else " ") + right


@dataclass(frozen=True)
class Placement:
    start: float
    duration: float  # after speed change
    speed: float     # atempo factor, 1.0 = unchanged


def schedule(segments, max_speed=1.3, gap=0.2):
    """segments: [(src_start, src_end, speech_duration)] in source order -> [Placement]."""
    out, cursor = [], 0.0  # cursor: when the previous translation finishes playing
    for i, (src_start, _, dur) in enumerate(segments):
        start = max(src_start, cursor + gap if out else src_start)
        if dur <= 0:
            out.append(Placement(start, 0.0, 1.0))
            continue
        nxt = segments[i + 1][0] if i + 1 < len(segments) else None
        available = (nxt - gap - start) if nxt is not None else None
        speed = 1.0
        if available is not None and available > 0 and dur > available:
            speed = min(max_speed, dur / available)
        elif available is not None and available <= 0:
            speed = max_speed
        out.append(Placement(start, dur / speed, speed))
        cursor = start + dur / speed
    return out


def _ts(t):
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def srt(cues):
    """cues: [(start, end, text)] -> SubRip text."""
    return "\n".join(f"{i}\n{_ts(a)} --> {_ts(b)}\n{text}\n" for i, (a, b, text) in enumerate(cues, 1))
