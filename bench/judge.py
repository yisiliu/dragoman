#!/usr/bin/env python
"""LLM-as-judge translation quality (GEMBA-DA style, Kocmi & Federmann 2023) for simbench runs.

The judge is the resident Qwen3.5-35B-A3B (:8089): a different model family from the MT
under test (Hy-MT2), reference-free, scoring against the GOLD source transcript - so ASR
errors count against the system, as they would for a listener. Scores are cached by
(source, translation), so re-judging a run is free.

  python judge.py bench-data/runs/<run>.json [...]
  python judge.py --window 5 bench-data/runs/<run>.json     # passages of 5 utterances

Per-utterance scores assume each translation lands inside its own utterance's window. On
continuous speech (zh_realsi) and with the offline policy it does not: output attributed to the
neighbour makes one sentence look empty and the next one padded. --window N joins N consecutive
utterances and their translations into one passage before judging, so only the two edges of a
passage can be misattributed; the mean is then weighted by the length of the source.
"""
import argparse
import hashlib
import json
import os
import statistics
import sys
import urllib.request
from collections import Counter

from dragoman.config import JUDGE_URL
from dragoman.langs import LANGS, pair

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bench-data")
CACHE = f"{DATA}/judge_cache.json"
URL = JUDGE_URL + "/v1/chat/completions"
SYSTEM = (
    "You evaluate live interpreting. You get a SOURCE sentence in {src} and its TRANSLATION into {tgt}, "
    "as transcribed from an interpreter. Judge meaning, completeness and naturalness. Ignore punctuation, "
    "casing and number formatting ('11:35 pm' = 'eleven thirty five pm'). Score 0-100: 100 = all meaning "
    "conveyed in natural {tgt}; 75 = meaning conveyed with minor slips; 50 = a main point lost or distorted; "
    "25 = mostly wrong; 0 = unrelated or empty. List each error with a type from "
    "[omission, addition, mistranslation, number_or_name, fluency] and a severity from [minor, major]. "
    'Answer with JSON only: {{"score": <int>, "errors": [{{"type": "...", "severity": "...", "what": "..."}}]}}')


def _ask(src_lang, source, hyp):
    body = {"model": "x", "temperature": 0, "max_tokens": 800,
            "chat_template_kwargs": {"enable_thinking": False},
            "messages": [{"role": "system", "content": SYSTEM.format(src=LANGS[pair(src_lang).source].name,
                                                                      tgt=LANGS[pair(src_lang).target].name)},
                         {"role": "user", "content": f"SOURCE: {source}\nTRANSLATION: {hyp or '(nothing)'}"}]}
    req = urllib.request.Request(URL, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    text = json.load(urllib.request.urlopen(req, timeout=120))["choices"][0]["message"]["content"]
    obj = json.loads(text[text.index("{"):text.rindex("}") + 1])
    return {"score": max(0, min(100, int(obj["score"]))), "errors": obj.get("errors", [])}


def passages(rows, gold, size, target_spaced):
    """Consecutive runs of `size` utterances -> [{"id", "src", "hyp", "weight"}]; size 1 = the rows."""
    out = []
    for i in range(0, len(rows), size):
        part = rows[i:i + size]
        src = " ".join(gold[r["id"]] for r in part)
        hyp = (" " if target_spaced else "").join(r["hyp"] for r in part if r["hyp"])
        out.append({"id": "+".join(str(r["id"]) for r in part), "src": src, "hyp": hyp, "weight": len(src)})
    return out


def judge_run(path, window=1):
    cache = json.load(open(CACHE)) if os.path.exists(CACHE) else {}
    rows = json.load(open(path))
    stem = os.path.basename(path).split(".")[0]          # e.g. en_60_0
    direction = stem.split("_")[0]
    gold = {u["id"]: u["src_raw"] for u in json.load(open(f"{DATA}/{stem}.json"))}
    out = []
    for r in passages(rows, gold, window, LANGS[pair(direction).target].spaced):
        key = hashlib.sha1(f"{direction}|{r['src']}|{r['hyp']}".encode()).hexdigest()
        if key not in cache:
            try:
                cache[key] = _ask(direction, r["src"], r["hyp"])
            except (ValueError, KeyError, OSError) as e:   # unparsable verdict: leave it out, say so
                print(f"  judge failed on {r['id']}: {e!r}", file=sys.stderr)
                continue
            json.dump(cache, open(CACHE, "w"), ensure_ascii=False)
        out.append(dict(r, **cache[key]))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("runs", nargs="+")
    ap.add_argument("--window", type=int, default=1, help="utterances judged together as one passage (default 1)")
    args = ap.parse_args()
    if args.window < 1:
        ap.error("--window must be at least 1")
    for path in args.runs:
        rows = judge_run(path, args.window)
        major = Counter(e.get("type", "?") for r in rows for e in r["errors"] if e.get("severity") == "major")
        scores = [r["score"] for r in rows]
        if not scores:
            sys.exit(f"no verdicts for {path}: is the judge model serving at {URL}?")
        mean = (statistics.mean(scores) if args.window == 1 else
                sum(r["score"] * r["weight"] for r in rows) / sum(r["weight"] for r in rows))
        label = os.path.basename(path)[:-5] + (f" [window {args.window}]" if args.window > 1 else "")
        print(f"{label:50s} judge {mean:5.1f} "
              f"(median {statistics.median(scores):.0f}, <50: {sum(s < 50 for s in scores)}/{len(scores)})  "
              f"major errors: {dict(major.most_common())}")


if __name__ == "__main__":
    main()
