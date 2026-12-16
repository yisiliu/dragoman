"""Give each source sentence the part of the translated stream that renders it, by content instead of by clock.

simbench attributes output to a sentence when it was triggered inside the sentence's time window. On continuous speech
the end of a translation arrives after the next sentence has begun, and is then scored as an omission here and an
addition there. This is the mwerSegmenter idea (Matusov et al. 2005): align the whole stream to per-sentence anchor
texts in the same language and cut the stream where the anchors are cut. The anchors are the same MT model's
translations of the gold transcript (`simbench.py run --policy oracle`); they are used for the cuts only, never as the
reference a score is computed against.

  python reseg.py bench-data/runs/<la run>.json --anchor bench-data/runs/<oracle run>.json   ->  <la run>.reseg.json
"""
import argparse
import json
import re

from rapidfuzz.distance import Levenshtein

STOPS = "。！？.!?"
WORD = re.compile(r"[A-Za-z0-9À-ɏ]+(?:['’][A-Za-z]+)?|[一-鿿]")


def tokens(text, spaced):
    """-> [(token for matching, start, end)]: words (lowercased) or single characters; punctuation matches nothing."""
    if spaced:
        return [(m.group().lower(), m.start(), m.end()) for m in WORD.finditer(text)]
    return [(c, i, i + 1) for i, c in enumerate(text) if c.isalnum()]


def resegment(stream, anchors, spaced, reach=4, marks=()):
    """`stream` cut into len(anchors) consecutive pieces. A cut lands where the alignment puts the anchor's boundary,
    then moves to the nearest place the stream itself offers, in this order: right after a sentence-final mark within
    `reach` tokens (or anywhere in a stretch the alignment leaves open: text the anchors do not have); after a comma
    in such an open stretch ("…F1分数为八十六，不过…" where the anchor wrote "86"); at one of `marks`, character offsets
    where the stream was cut before (by the clock), within `reach`."""
    hyp = tokens(stream, spaced)
    ref, bounds = [], []
    for a in anchors:
        ref += [t for t, _, _ in tokens(a, spaced)]
        bounds.append(len(ref))
    if not hyp:
        return ["" for _ in anchors]
    ops = Levenshtein.opcodes(ref, [t for t, _, _ in hyp])

    def span(b):
        """Hyp token positions the ref boundary `b` may map to: (lowest, highest, sure). Sure = the next sentence
        opens with at least two tokens both texts share, with nothing of the stream's own before them. (One shared
        token is not evidence: "这都不行" met the 行 of "流行".)"""
        lo = hi = None
        right = ""
        for op in ops:
            i1, i2, j1, j2 = op.src_start, op.src_end, op.dest_start, op.dest_end
            if i1 < b < i2:   # inside a block: proportional for a replacement of unequal lengths
                j = j1 + round((b - i1) * (j2 - j1) / (i2 - i1))
                return j, j, op.tag == "equal"
            if i2 == b and i2 > i1:
                lo = j2
            if i2 == b and i1 == i2 and lo is not None:   # an insertion sitting on the boundary
                hi = j2
            if i1 == b and i2 > i1:
                hi, right = (j1 if hi is None else hi), op.tag if i2 - i1 >= 2 else ""
                break
        lo = 0 if lo is None else lo
        hi = lo if hi is None else max(hi, lo)
        return lo, hi, lo == hi and right == "equal"

    def gap(j):
        """The characters between hyp tokens j-1 and j: where a cut before token j would fall."""
        if j <= 0 or j > len(hyp):
            return "", 0
        return stream[hyp[j - 1][2]:hyp[j][1] if j < len(hyp) else len(stream)], hyp[j - 1][2]

    def after(j, chars):
        return any(c in chars for c in gap(j)[0])

    def marked(j):
        text, at = gap(j)
        return any(at <= m <= at + len(text) for m in marks) if j > 0 else False

    def nearest(cands, lo, hi):
        return min(cands, key=lambda j: min(abs(j - lo), abs(j - hi)))

    cuts, floor = [], 0
    for b in bounds[:-1]:
        lo, hi, sure = span(b)
        lo, hi = max(lo, floor), max(hi, floor)
        if sure:
            cuts.append(lo)
            floor = lo
            continue
        wide = range(max(floor, lo - reach), min(len(hyp), hi + reach) + 1)
        stops = [j for j in range(lo, hi + 1) if after(j, STOPS)] or ([j for j in wide if after(j, STOPS)] if lo > floor else [])
        commas = [j for j in range(lo + 1, hi + 1) if after(j, "，,；;")] if hi > lo else []
        old = [j for j in wide if marked(j)] if lo > floor else []
        j = nearest(stops, lo, hi) if stops else commas[-1] if commas else nearest(old, lo, hi) if old else lo
        cuts.append(j)
        floor = j
    out, start = [], 0
    for j in cuts + [len(hyp)]:
        end = len(stream) if j >= len(hyp) else hyp[j][1]
        if j == len(hyp) and len(out) < len(anchors) - 1:
            end = len(stream)
        out.append(stream[start:end].strip() if spaced else stream[start:end])
        start = end
    return out


def regroup(events, anchors, spaced):
    """[(emit time, trigger time, text)] in stream order -> one such list per anchor, by content. An event whose text
    crosses a cut is split there; both parts keep its times."""
    stream, spans = "", []
    for ev in events:
        if not ev[2]:
            continue
        stream += " " if spaced and stream else ""
        spans.append((len(stream), len(stream) + len(ev[2]), ev))
        stream += ev[2]
    pieces = resegment(stream, anchors, spaced, marks=[b for _, b, _ in spans])
    out, pos = [], 0
    for piece in pieces:
        if spaced:   # resegment() strips the pieces of a spaced stream: find where this one starts
            pos = stream.index(piece, pos) if piece else pos
        end = pos + len(piece)
        group = []
        for a, b, ev in spans:
            lo, hi = max(a, pos), min(b, end)
            text = stream[lo:hi].strip() if spaced else stream[lo:hi]
            if lo < hi and text:
                group.append((ev[0], ev[1], text))
        out.append(group)
        pos = end
    return out


def main():
    from dragoman.langs import LANGS, pair
    from latency import chrf
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("runs", nargs="+")
    ap.add_argument("--anchor", required=True, help="the oracle run of the same stream and MT model")
    args = ap.parse_args()
    anchor = {r["id"]: r["hyp"] for r in json.load(open(args.anchor))}
    for path in args.runs:
        rows = json.load(open(path))
        direction = path.split("/")[-1].split(".")[0].split("_")[0]
        spaced = LANGS[pair(direction).target].spaced
        stream, marks = "", []
        for r in rows:
            if r["hyp"]:
                stream += (" " if spaced and stream else "") + r["hyp"]
                marks.append(len(stream))
        pieces = resegment(stream, [anchor[r["id"]] for r in rows], spaced, marks=marks)
        moved = sum(a.strip() != r["hyp"].strip() for a, r in zip(pieces, rows))
        for r, p in zip(rows, pieces):
            r["hyp_by_time"], r["hyp"] = r["hyp"], p
            r["chrf"] = chrf(p, r["ref"])
        out = path[:-5] + ".reseg.json"
        json.dump(rows, open(out, "w"), ensure_ascii=False)
        print(f"{out}: {moved}/{len(rows)} sentences changed")


if __name__ == "__main__":
    main()
