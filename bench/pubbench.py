"""The numbers the literature reports, on the set it reports them on: ACL 60/60 dev, en->zh (IWSLT 2025 simultaneous).

  prep  --stem en_acldev [--gap 0.8]   all 468 dev sentences as one stream (bench-data/acl6060/dev.parquet)
  prep  --stem en_aclfull --full       the five unsegmented recordings, as the IWSLT 2025 track fed them
  cut   --stem S --run R               the emitted stream of bench-data/runs/R.events.json cut at the REFERENCE
                                       sentences; prints character-level LAAL per segment (non-computation-aware,
                                       computation-aware, spoken) and writes bench-data/pub/R.{hyp,ref,src}.txt
  score R [R ...]                      BLEU (sacrebleu, tokenizer zh), chrF, COMET (Unbabel/wmt22-comet-da) on those
                                       files. Needs sacrebleu + unbabel-comet: run it with the `mteval` env's python.

Not the official pipeline: the organisers cut with mwerSegmenter inside stream_laal.py and feed unsegmented talk
recordings; here the cut is reseg.py and the audio is the released sentence clips joined end to end.
"""
import argparse
import io
import json
import os
import statistics

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bench-data")
OUT = f"{DATA}/pub"


def chars(text):
    return [c for c in text if not c.isspace()]


def prep(stem, gap_s):
    import numpy as np
    import pyarrow.parquet as pq
    import soundfile as sf
    rows = pq.read_table(f"{DATA}/acl6060/dev.parquet", columns=["audio", "text_en", "text_zh"]).to_pylist()
    gap = np.zeros(int(gap_s * 16000), dtype=np.float32)
    stream, manifest, t0 = [], [], 0.0
    for i, r in enumerate(rows):
        x, sr = sf.read(io.BytesIO(r["audio"]["bytes"]), dtype="float32", always_2d=True)
        assert sr == 16000, sr
        x = x.mean(axis=1)
        manifest.append(dict(id=str(i), start=t0, dur=len(x) / 16000, src=r["text_en"], src_raw=r["text_en"],
                             ref=r["text_zh"]))
        stream += [x, gap]
        t0 += (len(x) + len(gap)) / 16000
    sf.write(f"{DATA}/{stem}.wav", np.concatenate(stream), 16000, subtype="PCM_16")
    json.dump(manifest, open(f"{DATA}/{stem}.json", "w"), ensure_ascii=False, indent=1)
    print(f"{stem}: {len(manifest)} sentences, {t0 / 60:.1f} min")


def prep_full(stem, gap_s=2.0):
    """The five unsegmented recordings one after another (bench-data/acl6060/full: the dataset zip of
    aclanthology.org/2023.iwslt-1.2 unpacked, plus the organisers' acl6060.yaml segment times)."""
    import xml.etree.ElementTree as ET
    import numpy as np
    import soundfile as sf
    import yaml
    root = f"{DATA}/acl6060/full"

    def segs(lang):
        docs = {d.attrib["docid"]: [x.text.strip().replace("\n", " ") for x in d.findall(".//seg")]
                for d in ET.parse(f"{root}/2/acl_6060/dev/text/xml/ACL.6060.dev.en-xx.{lang}.xml").getroot().findall(".//doc")}
        return [(doc, t) for doc in sorted(docs) for t in docs[doc]]
    en, zh, times = segs("en"), segs("zh"), yaml.safe_load(open(f"{root}/acl6060.yaml"))
    assert len(en) == len(zh) == len(times)
    stream, at, t0 = [], {}, 0.0
    for doc in sorted({d for d, _ in en}):
        x, sr = sf.read(f"{root}/2/acl_6060/dev/full_wavs/{doc}.wav", dtype="float32")
        assert sr == 16000 and x.ndim == 1
        at[doc] = t0
        stream += [x, np.zeros(int(gap_s * 16000), dtype=np.float32)]
        t0 += len(x) / 16000 + gap_s
    manifest = []
    for i, ((doc, e), (_, z), t) in enumerate(zip(en, zh, times)):
        assert t["wav"] == f"{doc}.wav"
        manifest.append(dict(id=str(i), start=at[doc] + t["offset"], dur=t["duration"], src=e, src_raw=e, ref=z))
    sf.write(f"{DATA}/{stem}.wav", np.concatenate(stream), 16000, subtype="PCM_16")
    json.dump(manifest, open(f"{DATA}/{stem}.json", "w"), ensure_ascii=False, indent=1)
    print(f"{stem}: {len(manifest)} sentences, {t0 / 60:.1f} min of unsegmented recordings")


def cut(stem, run):
    from latency import laal
    from reseg import regroup
    manifest = json.load(open(f"{DATA}/{stem}.json"))
    events = json.load(open(f"{DATA}/runs/{run}.events.json"))
    refs = [u["ref"] for u in manifest]
    groups = regroup([tuple(e) for e in events["emitted"]], refs, False)
    hyps, aware, unaware, spoken = [], [], [], []
    for u, g in zip(manifest, groups):
        hyps.append("".join(e[2] for e in g).replace("\n", " "))
        for k, into in ((0, aware), (1, unaware)):   # emitted = [emit time, trigger time, text]
            v = laal([e[k] - u["start"] for e in g for _ in chars(e[2])], u["dur"], len(chars(u["ref"])))
            if v is not None:
                into.append(v)
    units = events["units"]
    if units:   # a unit's characters are spread over the time it plays
        flat = [x["play"] + (j + 0.5) / len(chars(x["text"])) * x["dur"]
                for x in units for j in range(len(chars(x["text"])))]
        at = 0
        for u, g in zip(manifest, regroup([(x["play"], x["src_start"], x["text"]) for x in units], refs, False)):
            k = sum(len(chars(e[2])) for e in g)
            v = laal([t - u["start"] for t in flat[at:at + k]], u["dur"], len(chars(u["ref"])))
            at += k
            if v is not None:
                spoken.append(v)
    os.makedirs(OUT, exist_ok=True)
    for name, lines in (("hyp", hyps), ("ref", refs), ("src", [u["src_raw"] for u in manifest])):
        open(f"{OUT}/{run}.{name}.txt", "w", encoding="utf-8").write("\n".join(lines) + "\n")
    print(f"{run}: {len(manifest)} segments ({sum(not h for h in hyps)} empty)  LAAL by character: "
          f"{statistics.mean(unaware):.2f}s  computation-aware {statistics.mean(aware):.2f}s"
          + (f"  spoken {statistics.mean(spoken):.2f}s" if spoken else ""))


def score(runs):
    import sacrebleu
    from comet import download_model, load_from_checkpoint
    model = load_from_checkpoint(download_model("Unbabel/wmt22-comet-da"))
    for run in runs:
        h, r, s = ([l.rstrip("\n") for l in open(f"{OUT}/{run}.{n}.txt", encoding="utf-8")] for n in ("hyp", "ref", "src"))
        out = model.predict([dict(src=a, mt=b, ref=c) for a, b, c in zip(s, h, r)],
                            batch_size=16, gpus=0, num_workers=1, progress_bar=False)
        print(f"{run}: BLEU {sacrebleu.corpus_bleu(h, [r], tokenize='zh').score:.2f}  "
              f"chrF {sacrebleu.corpus_chrf(h, [r]).score:.1f}  COMET {out.system_score:.4f}", flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["prep", "cut", "score"])
    ap.add_argument("runs", nargs="*")
    ap.add_argument("--stem")
    ap.add_argument("--run")
    ap.add_argument("--gap", type=float, default=0.8)
    ap.add_argument("--full", action="store_true", help="prep: the unsegmented recordings instead of the sentence clips")
    args = ap.parse_args()
    if args.cmd == "prep":
        prep_full(args.stem) if args.full else prep(args.stem, args.gap)
    elif args.cmd == "cut":
        cut(args.stem, args.run)
    else:
        score(args.runs)
