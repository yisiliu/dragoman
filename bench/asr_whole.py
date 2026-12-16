"""python asr_whole.py en|zh, then judge.py on the file it writes: each sentence's recognized final text, translated whole by Hy-MT2 (:8090), judged against the gold source.
Separates what recognition costs (this vs oracle) from what streaming costs (LA vs this)."""
import json
import sys

import judge
from dragoman.mt_client import MtClient
d = sys.argv[1]; asr = "nemotron-560ms" if d == "en" else "x-asr-480ms"; D = judge.DATA
man = json.load(open(f"{D}/{d}_30_0.json")); trace = [json.loads(l) for l in open(f"{D}/{d}_30_0.{asr}.trace.jsonl")]
segs, first = [], None
for ev in trace:
    if ev[0] == "partial" and first is None: first = ev[1]
    if ev[0] == "final": segs.append((first if first is not None else ev[1], ev[2])); first = None
texts = {u["id"]: [] for u in man}
for t0, text in segs:   # a final belongs to the sentence being spoken when its first partial arrived (partials lag ~1-2s)
    k = max((k for k, u in enumerate(man) if u["start"] <= t0), default=0)
    texts[man[k]["id"]].append(text)
mt = MtClient("http://127.0.0.1:8090/v1/chat/completions", style="hymt")
rows = []
for u in man:
    src = " ".join(texts[u["id"]]).strip()
    rows.append(dict(id=u["id"], asr=src, hyp=mt.translate_prefix(d, "", "", src, "", True) if src else ""))
json.dump(rows, open(f"{D}/runs/{d}_30_0.{asr}.asrwhole.base1214.json", "w"), ensure_ascii=False)
print(d, "sentences with no recognized text:", sum(not r["asr"] for r in rows), " with 2+ finals:", sum(len(v) > 1 for v in texts.values()))
