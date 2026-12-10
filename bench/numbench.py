"""Numbers through the interpreter: a FLEURS stream of sentences that contain figures, and a
count of how many of the source's figures reach the translation. chrF barely moves when
"11:35" becomes "about 11:30"; a listener does. Human interpreters get about one figure in
five wrong (docs/working-notes/si-human-standards-2026-12.md) - this is where a machine
should be better, and where committing early hurts first.

    numbench.py prep --direction en            -> bench-data/en_num.{wav,json}
    simbench.py record|run --stem en_num ...   (as any other stream)
    numbench.py score --direction en bench-data/runs/<run>.json [--show]
"""
import argparse
import json
import random
import re

import simbench
from dragoman.langs import pair

_CN = "零一二三四五六七八九"
_EN = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen "
                                  "fourteen fifteen sixteen seventeen eighteen nineteen".split())}
_EN.update({w: 10 * i for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)})
_EN_SCALE = {"hundred": 100, "thousand": 1000, "million": 10 ** 6, "billion": 10 ** 9}


def _cn_value(s):
    if len(s) > 1 and all(c in _CN + "〇两点" for c in s):  # read out digit by digit: 二零一七, 二点四
        return "".join("." if c == "点" else "0" if c == "〇" else "2" if c == "两" else str(_CN.index(c)) for c in s)
    total = sec = num = 0
    for c in s:
        if c in _CN:
            num = _CN.index(c)
        elif c == "两":
            num = 2
        elif c in "十百千":
            sec += (num or 1) * {"十": 10, "百": 100, "千": 1000}[c]
            num = 0
        elif c == "万":
            total += (sec + num) * 10000
            sec = num = 0
        else:
            return s
    return str(total + sec + num)


def _en_digits(text):
    """English number words -> digits ("twenty-nine" -> 29, "a hundred" -> 100)."""
    out, cur, seen = [], 0, False
    for w in re.findall(r"[A-Za-z]+|\d+(?:[.,]\d+)*|\S", text.replace("-", " ")):
        lw = w.lower()
        if lw in _EN:
            cur, seen = cur + _EN[lw], True
        elif lw in _EN_SCALE and (seen or (out and out[-1].lower() == "a")):
            cur, seen = (cur or 1) * _EN_SCALE[lw], True
        else:
            if seen:
                out.append(str(cur))
                cur, seen = 0, False
            out.append(w)
    if seen:
        out.append(str(cur))
    return " ".join(out)


def figures(text, lang=None):
    """The figures in `text` as digit strings; with `lang`, spelled-out numbers count too."""
    if lang == "zh":
        text = re.sub(r"[零〇一二两三四五六七八九十百千万点]{2,}|[一二两三四五六七八九十](?=[公点分年月日个岁%亿万名人次位米])",
                      lambda m: _cn_value(m.group(0)), text)
    elif lang == "en":
        text = _en_digits(text)
    return [f.replace(",", "") for f in re.findall(r"\d+(?:[.,]\d+)*", text)]


def wanted(src_raw):
    """Figures the translation must carry. A Chinese month ("9 月") becomes a word in English."""
    return figures(re.sub(r"\d+\s*月", "", src_raw))


def prep(direction, n, seed):
    """As simbench.prep, over the sentences whose source has a figure."""
    rows = simbench._rows
    simbench._rows = lambda lang: [r for r in rows(lang)] if lang != direction else \
        [r for r in rows(lang) if wanted(r[2])]
    try:
        simbench.prep(direction, n, seed)
    finally:
        simbench._rows = rows
    for ext in ("wav", "json"):
        import os
        os.replace(f"{simbench.DATA}/{direction}_{n}_{seed}.{ext}", f"{simbench.DATA}/{direction}_num.{ext}")
    print(f"-> {simbench.DATA}/{direction}_num.wav")


def score(direction, run, show=False):
    man = {x["id"]: x for x in json.load(open(f"{simbench.DATA}/{direction}_num.json"))}
    tgt = pair(direction).target
    hit = tot = bad = 0
    for r in json.load(open(run)):
        want = wanted(man[r["id"]]["src_raw"])
        got = figures(r["hyp"]) + figures(r["hyp"], tgt)
        miss = [w for w in want if w not in got]
        hit, tot, bad = hit + len(want) - len(miss), tot + len(want), bad + bool(miss)
        if show and miss:
            print(f"  {miss} | {man[r['id']]['src_raw']}\n      => {r['hyp']}")
    print(f"{run.rsplit('/', 1)[-1]}: figures {hit}/{tot} ({100 * hit / tot:.1f}%), sentences with a miss {bad}/{len(man)}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["prep", "score"])
    ap.add_argument("run", nargs="?")
    ap.add_argument("--direction", choices=["zh", "en"], required=True)
    ap.add_argument("-n", type=int, default=80)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--show", action="store_true")
    a = ap.parse_args()
    prep(a.direction, a.n, a.seed) if a.cmd == "prep" else score(a.direction, a.run, a.show)
