#!/usr/bin/env python
"""Glossary bench: term-dense streams for simbench, and how many terms survive each stage.

FLEURS has too few proper nouns to show what a glossary does, so two sets with annotated terms:
  zh_realsi  RealSI zh2en (CC BY 4.0): spontaneous Mandarin talk, term pairs per utterance
  en_acl     ACL 60/60 dev (CC BY 4.0): ACL talks, terms tagged in the transcript and in the
             Chinese reference
Each gets a glossary: the terms that occur in the stream, plus as many that do not (taken from
the unused part of the corpus) - a real glossary is prepared ahead and mostly does not come up.

  prep   bench-data/{realsi,acl6060}/ -> bench-data/<stem>.wav/.json (simbench manifest) and
         <stem>.terms.tsv (source<TAB>target, the file a user would write) + <stem>.terms.json
  score  term recall of an ASR trace and of a simbench run:
           asr     gold mentions of glossary source terms that the recognizer got
           mt      gold mentions whose glossary target shows up in the interpretation
           false   times a glossary source term was heard more often than it was said
"""
import argparse
import collections
import glob
import io
import json
import os
import re

import numpy as np
import soundfile as sf

from dragoman.glossary import count
from dragoman.langs import pair
from simbench import DATA, GAP

REALSI_CLIPS = ["zh2en-09-sport", "zh2en-07-ent", "zh2en-06-env"]
ACL_ROWS = 120

def _write(stem, stream, manifest, terms, distractors):
    sf.write(f"{DATA}/{stem}.wav", np.concatenate(stream), 16000, subtype="PCM_16")
    json.dump(manifest, open(f"{DATA}/{stem}.json", "w"), ensure_ascii=False, indent=1)
    json.dump(dict(terms=terms, distractors=distractors), open(f"{DATA}/{stem}.terms.json", "w"),
              ensure_ascii=False, indent=1)
    with open(f"{DATA}/{stem}.terms.tsv", "w", encoding="utf-8") as f:
        f.writelines(f"{s}\t{t}\n" for s, t in terms + distractors)
    print(f"{stem}: {len(manifest)} utterances, {sum(len(x) for x in stream) / 16000 / 60:.1f} min, "
          f"{len(terms)} terms + {len(distractors)} distractors")


def _realsi_terms(doc):
    return [(t["src"].strip(), t["trg"].strip()) for s in doc["segment"] for u in s["utterance"]
            for t in (u.get("term") or [])]


def prep_realsi():
    stream, manifest, terms, t0 = [], [], [], 0.0
    gap = np.zeros(int(GAP * 16000), dtype=np.float32)
    for clip in REALSI_CLIPS:
        x, sr = sf.read(f"{DATA}/realsi/{clip}.wav", dtype="float32", always_2d=True)
        assert sr == 16000
        doc = json.load(open(f"{DATA}/realsi/{clip}.json"))
        for k, s in enumerate(doc["segment"]):
            manifest.append(dict(id=f"{clip}/{k}", start=t0 + s["start_time"] / 1000,
                                 dur=(s["end_time"] - s["start_time"]) / 1000,
                                 src=s["src_text"], src_raw=s["src_text"], ref=s["trg_text"]))
        terms += _realsi_terms(doc)
        stream += [x.mean(axis=1), gap]
        t0 += (len(x) + len(gap)) / 16000
    terms = _one_target(terms)
    used = {s for s, _ in terms}
    other = [p for f in sorted(glob.glob(f"{DATA}/realsi/*.json")) if os.path.basename(f)[:-5] not in REALSI_CLIPS
             for p in _realsi_terms(json.load(open(f)))]
    gold = "".join(u["src_raw"] for u in manifest)
    distractors = [p for p in _one_target(other) if p[0] not in used and not count(p[0], gold, "zh")]
    _write("zh_realsi", stream, manifest, terms, distractors[:len(terms)])


def _one_target(pairs):
    """One target per source term: the one it was given most often."""
    votes = collections.defaultdict(collections.Counter)
    for s, t in pairs:
        votes[s][t] += 1
    return [(s, c.most_common(1)[0][0]) for s, c in votes.items()]


def prep_acl():
    import pyarrow.parquet as pq
    rows = pq.read_table(f"{DATA}/acl6060/dev.parquet", columns=["audio", "text_en", "text_zh"]).to_pylist()
    tagged = [open(f"{DATA}/acl6060/ACL.6060.dev.tagged.en-xx.{l}.txt", encoding="utf-8").read().splitlines()
              for l in ("en", "zh")]
    assert len(rows) == len(tagged[0]) == len(tagged[1])
    # a term's translation: the tagged Chinese span that shares the most sentences with it
    votes = collections.defaultdict(collections.Counter)
    where = collections.defaultdict(set)
    for i, (en, zh) in enumerate(zip(*tagged)):
        for e in set(re.findall(r"\[([^\]]+)\]", en)):
            where[e].add(i)
            votes[e].update(set(re.findall(r"\[([^\]]+)\]", zh)))
    words = set(open("/usr/share/dict/words").read().lower().split())
    pairs = {}
    for e, c in votes.items():
        if not c:
            continue
        (z, n), runner_up = c.most_common(1)[0], (c.most_common(2)[1][1] if len(c) > 1 else 0)
        # "task", "models", "linguistic": a lowercase dictionary word is not what a glossary is for
        low = e.lower()
        everyday = e.isalpha() and (e.islower() or e.istitle()) and (low in words or low.rstrip("s") in words)
        if n > runner_up and not everyday and len(e) > 2:  # a tie means we cannot tell which span it is
            pairs[e] = z
    stream, manifest, t0 = [], [], 0.0
    gap = np.zeros(int(GAP * 16000), dtype=np.float32)
    for i, r in enumerate(rows[:ACL_ROWS]):
        x, sr = sf.read(io.BytesIO(r["audio"]["bytes"]), dtype="float32", always_2d=True)
        assert sr == 16000, sr
        x = x.mean(axis=1)
        manifest.append(dict(id=str(i), start=t0, dur=len(x) / 16000, src=r["text_en"], src_raw=r["text_en"],
                             ref=r["text_zh"]))
        stream += [x, gap]
        t0 += (len(x) + len(gap)) / 16000
    inside = lambda e: any(i < ACL_ROWS for i in where[e])
    terms = [(e, z) for e, z in pairs.items() if inside(e)]
    distractors = [(e, z) for e, z in pairs.items() if not inside(e)]
    _write("en_acl", stream, manifest, terms, distractors[:len(terms)])


def score(direction, stem, trace_path, run_path=None):
    tgt = pair(direction).target
    manifest = json.load(open(f"{DATA}/{stem}.json"))
    spec = json.load(open(f"{DATA}/{stem}.terms.json"))
    trace = [json.loads(l) for l in open(trace_path)]
    heard = " ".join(ev[2] for ev in trace if ev[0] == "final")
    said = " ".join(u["src_raw"] for u in manifest)
    gold = {s: count(s, said, direction) for s, _ in spec["terms"]}
    got = {s: min(g, count(s, heard, direction)) for s, g in gold.items()}
    false = sum(max(0, count(s, heard, direction) - count(s, said, direction))
                for s, _ in spec["terms"] + spec["distractors"])
    line = f"asr {sum(got.values())}/{sum(gold.values())}  false {false}"
    if run_path:
        rows = json.load(open(run_path))
        hyp = " ".join(r["hyp"] for r in rows)
        due = hit = 0
        for s, t in spec["terms"]:
            # only mentions the reference itself renders with the glossary target
            n = sum(min(count(s, u["src_raw"], direction), count(t, u["ref"], tgt)) for u in manifest)
            due += n
            hit += min(n, count(t, hyp, tgt))
        line += f"  mt {hit}/{due}"
    print(f"[{os.path.basename(run_path or trace_path)}] terms: {line}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["prep", "score"])
    ap.add_argument("--set", choices=["zh_realsi", "en_acl"], required=True)
    ap.add_argument("--trace", help="score: ASR trace (.trace.jsonl)")
    ap.add_argument("--run", help="score: simbench result (bench-data/runs/*.json)")
    args = ap.parse_args()
    if args.cmd == "prep":
        return prep_realsi() if args.set == "zh_realsi" else prep_acl()
    score(args.set[:2], args.set, args.trace, args.run)


if __name__ == "__main__":
    main()
