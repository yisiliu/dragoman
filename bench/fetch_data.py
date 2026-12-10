#!/usr/bin/env python
"""Download the public data the benchmarks read, into bench/bench-data/ (not in git).

    python fetch_data.py fleurs en zh        FLEURS test splits (simbench.py, numbench.py, spkbench.py)
    python fetch_data.py acl                 ACL 60/60 dev audio (termbench.py --set en_acl)
    python fetch_data.py --list              what is there and what is missing

Sizes are asked from Hugging Face, files resume and are skipped when complete (the same
downloader as `dragoman setup`; HF_ENDPOINT selects a mirror). Two things are still fetched by
hand, because their layout is not something to guess at: the term-tagged ACL 60/60 texts
(ACL Anthology, the ACL 60/60 release package -> bench-data/acl6060/ACL.6060.dev.tagged.en-xx.{en,zh}.txt)
and RealSI (github.com/byteresearchcla/RealSI, the zh2en wav + json files -> bench-data/realsi/).
"""
import argparse
import json
import os
import urllib.request

from dragoman.setup_models import HF, fetch

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bench-data")
# language code -> FLEURS config (google/fleurs). es_419 is Latin American Spanish, the only Spanish there.
FLEURS = {"en": "en_us", "zh": "cmn_hans_cn", "es": "es_419", "de": "de_de", "fr": "fr_fr", "ja": "ja_jp", "ko": "ko_kr"}


def _tree(repo, path):
    req = urllib.request.Request(f"{HF}/api/datasets/{repo}/tree/main/{path}", headers={"User-Agent": "dragoman-bench"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return {e["path"]: e["size"] for e in json.load(r) if e["type"] == "file"}


def fleurs_files(lang):
    cfg = FLEURS[lang]
    sizes = dict(_tree("google/fleurs", f"data/{cfg}"), **_tree("google/fleurs", f"data/{cfg}/audio"))
    return [(f"{HF}/datasets/google/fleurs/resolve/main/{p}", f"{DATA}/fleurs/{p}", sizes[p])
            for p in (f"data/{cfg}/test.tsv", f"data/{cfg}/audio/test.tar.gz")]


def acl_files():
    path = "data/dev-00000-of-00001.parquet"
    return [(f"{HF}/datasets/ymoslem/acl-6060/resolve/main/{path}", f"{DATA}/acl6060/dev.parquet",
             _tree("ymoslem/acl-6060", "data")[path])]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", nargs="*", help="fleurs <lang>... | acl")
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args()
    if args.list or not args.what:
        for lang, cfg in FLEURS.items():
            ok = os.path.exists(f"{DATA}/fleurs/data/{cfg}/audio/test.tar.gz")
            print(f"  {'✓' if ok else '✗'} fleurs {lang}  ({cfg})")
        for name, path in (("acl", "acl6060/dev.parquet"), ("acl tagged texts (by hand)", "acl6060/ACL.6060.dev.tagged.en-xx.en.txt"),
                           ("realsi (by hand)", "realsi")):
            print(f"  {'✓' if os.path.exists(f'{DATA}/{path}') else '✗'} {name}")
        return
    todo = []
    if args.what[0] == "fleurs":
        for lang in args.what[1:] or ["en", "zh"]:
            todo += fleurs_files(lang)
    elif args.what[0] == "acl":
        todo += acl_files()
    else:
        ap.error("fleurs <lang>... or acl")
    for url, path, size in todo:
        if os.path.exists(path):
            print(f"  ✓ {os.path.relpath(path, DATA)}")
            continue
        print(f"  ↓ {os.path.relpath(path, DATA)} ({size / 1e6:.0f} MB)")
        fetch(url, path, size)


if __name__ == "__main__":
    main()
