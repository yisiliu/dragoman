#!/usr/bin/env python
"""LLM-as-judge translation quality (GEMBA-DA style, Kocmi & Federmann 2023) for simbench runs.

The judge is the resident Qwen3.5-35B-A3B (:8089): a different model family from the MT
under test (Hy-MT2), reference-free, scoring against the GOLD source transcript - so ASR
errors count against the system, as they would for a listener. Scores are cached by
(source, translation), so re-judging a run is free.

  python judge.py bench-data/runs/<run>.json [...]
"""
import hashlib
import json
import os
import statistics
import sys
import urllib.request
from collections import Counter

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bench-data")
CACHE = f"{DATA}/judge_cache.json"
URL = "http://127.0.0.1:8089/v1/chat/completions"
LANG = {"en": "English", "zh": "Chinese"}
SYSTEM = (
    "You evaluate live interpreting. You get a SOURCE sentence in {src} and its TRANSLATION into {tgt}, "
    "as transcribed from an interpreter. Judge meaning, completeness and naturalness. Ignore punctuation, "
    "casing and number formatting ('11:35 pm' = 'eleven thirty five pm'). Score 0-100: 100 = all meaning "
    "conveyed in natural {tgt}; 75 = meaning conveyed with minor slips; 50 = a main point lost or distorted; "
    "25 = mostly wrong; 0 = unrelated or empty. List each error with a type from "
    "[omission, addition, mistranslation, number_or_name, fluency] and a severity from [minor, major]. "
    'Answer with JSON only: {{"score": <int>, "errors": [{{"type": "...", "severity": "...", "what": "..."}}]}}')


def _ask(src_lang, source, hyp):
    body = {"model": "x", "temperature": 0, "max_tokens": 400,
            "chat_template_kwargs": {"enable_thinking": False},
            "messages": [{"role": "system", "content": SYSTEM.format(src=LANG[src_lang],
                                                                      tgt=LANG["zh" if src_lang == "en" else "en"])},
                         {"role": "user", "content": f"SOURCE: {source}\nTRANSLATION: {hyp or '(nothing)'}"}]}
    req = urllib.request.Request(URL, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    text = json.load(urllib.request.urlopen(req, timeout=120))["choices"][0]["message"]["content"]
    obj = json.loads(text[text.index("{"):text.rindex("}") + 1])
    return {"score": max(0, min(100, int(obj["score"]))), "errors": obj.get("errors", [])}


def judge_run(path):
    cache = json.load(open(CACHE)) if os.path.exists(CACHE) else {}
    rows = json.load(open(path))
    stem = os.path.basename(path).split(".")[0]          # e.g. en_60_0
    direction = stem.split("_")[0]
    gold = {u["id"]: u["src_raw"] for u in json.load(open(f"{DATA}/{stem}.json"))}
    out = []
    for r in rows:
        key = hashlib.sha1(f"{direction}|{gold[r['id']]}|{r['hyp']}".encode()).hexdigest()
        if key not in cache:
            try:
                cache[key] = _ask(direction, gold[r["id"]], r["hyp"])
            except (ValueError, KeyError, OSError) as e:   # unparsable verdict: leave it out, say so
                print(f"  judge failed on {r['id']}: {e!r}", file=sys.stderr)
                continue
            json.dump(cache, open(CACHE, "w"), ensure_ascii=False)
        out.append(dict(r, **cache[key]))
    return out


def main():
    for path in sys.argv[1:]:
        rows = judge_run(path)
        major = Counter(e.get("type", "?") for r in rows for e in r["errors"] if e.get("severity") == "major")
        scores = [r["score"] for r in rows]
        if not scores:
            sys.exit(f"no verdicts for {path}: is the judge model serving at {URL}?")
        print(f"{os.path.basename(path)[:-5]:50s} judge {statistics.mean(scores):5.1f} "
              f"(median {statistics.median(scores):.0f}, <50: {sum(s < 50 for s in scores)}/{len(scores)})  "
              f"major errors: {dict(major.most_common())}")


if __name__ == "__main__":
    main()
