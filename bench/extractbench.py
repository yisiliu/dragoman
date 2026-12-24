"""Terms out of materials, measured: how much of a talk's annotated terminology the reader (materials.py)
keeps in each file format, and how much of it a model (extract.py) hands back.

    extractbench.py prep                      20 talks -> bench-data/materials/<talk>/{src,tgt}.txt, src.docx,
                                              src.pptx (pandoc), src.pdf, both.pdf (Chrome, two columns, hyphenated)
    extractbench.py read                      reference-term mentions each format keeps, against the .txt
    extractbench.py run --url U --tag T [--model M] [--both] [--only acl|realsi] [--form txt]
                                              -> bench-data/materials/runs/<tag>.json and a table

The talks: ACL 60-60 dev and eval (10 English talks on NLP, each with its abstract; terms are the
bracketed spans of the tagged transcript, everyday dictionary words left out as in termbench) and
RealSI (10 Chinese talks, ten fields; terms as annotated). The extraction prompt was written looking
at eleven of them; the nine in HELD were only ever seen as totals (--split held).
"""
import argparse
import html
import json
import os
import re
import subprocess
import sys
import time
import zipfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
from dragoman import extract  # noqa: E402
from dragoman.materials import read_all  # noqa: E402

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bench-data")
OUT = os.path.join(DATA, "materials")
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
FORMS = ("src.txt", "src.docx", "src.pptx", "src.pdf", "both.pdf")
# looked at only as totals while the prompt was being written; the other eleven were read miss by miss
HELD = {"2022.acl-long.367", "2022.acl-long.590", "2022.acl-long.110", "2022.acl-long.117",
        "zh2en-01-tech", "zh2en-02-health", "zh2en-03-edu", "zh2en-04-fin", "zh2en-05-law"}
_words = None


def everyday(term):
    """A lowercase or Titlecase dictionary word on its own: not what a glossary is for (termbench's rule)."""
    global _words
    if _words is None:
        _words = set(open("/usr/share/dict/words").read().lower().split())
    low = term.lower()
    return term.isalpha() and term.isascii() and (term.islower() or term.istitle()) and (low in _words or low.rstrip("s") in _words)


def talks():
    """-> [{"id", "set", "lang", "src", "tgt", "terms": [source-side term]}]"""
    out = []
    z = zipfile.ZipFile(f"{DATA}/acl6060/full/acl6060.zip")
    for part in ("dev", "eval"):
        root = f"2/acl_6060/{part}/text/"
        xml = z.read(f"{root}xml/ACL.6060.{part}.en-xx.en.xml").decode("utf-8")
        tagged = z.read(f"{root}tagged_terminology/ACL.6060.{part}.tagged.en-xx.en.txt").decode("utf-8").splitlines()
        zh = z.read(f"{root}txt/ACL.6060.{part}.en-xx.zh.txt").decode("utf-8").splitlines()
        at = 0
        for doc in re.findall(r"<doc docid=.*?</doc>", xml, re.S):
            n = doc.count("<seg")
            lines, at = tagged[at:at + n], at + n
            abstract = html.unescape(re.search(r"<abstract>(.*?)</abstract>", doc, re.S).group(1)).strip()
            terms = sorted({t for line in lines for t in re.findall(r"\[([^\]]+)\]", line) if len(t) > 2 and not everyday(t)})
            out.append(dict(id=re.search(r'docid="([^"]+)"', doc).group(1), set=f"acl-{part}", lang="en", terms=terms,
                            src=abstract + "\n\n" + "\n".join(re.sub(r"[\[\]]", "", line) for line in lines), tgt="\n".join(zh[at - n:at])))
    for name in sorted(os.listdir(f"{DATA}/realsi")):
        if name.endswith(".json"):
            d = json.load(open(f"{DATA}/realsi/{name}", encoding="utf-8"))
            terms = sorted({t["src"] for s in d["segment"] for u in s["utterance"] for t in u.get("term") or []})
            out.append(dict(id=d["vid"], set="realsi", lang="zh", terms=terms,
                            src="\n".join(s["src_text"] for s in d["segment"]), tgt="\n".join(s["trg_text"] for s in d["segment"])))
    return out


def prep():
    for t in talks():
        d = os.path.join(OUT, t["id"])
        os.makedirs(d, exist_ok=True)
        lines, other = t["src"].splitlines(), t["tgt"].splitlines()
        for name, text in (("src.txt", t["src"]), ("tgt.txt", t["tgt"])):
            open(os.path.join(d, name), "w", encoding="utf-8").write(text)
        md = os.path.join(d, "src.md")
        open(md, "w", encoding="utf-8").write(f"# {t['id']}\n\n" + "\n\n".join(lines))
        subprocess.run(["pandoc", md, "-o", os.path.join(d, "src.docx")], check=True)
        slides = [lines[i:i + 4] for i in range(0, len(lines), 4)]   # four sentences a slide, as bullets
        open(md, "w", encoding="utf-8").write("\n\n".join(f"# {t['id']} · {i + 1}\n\n" + "\n".join(f"- {x}" for x in s if x.strip())
                                                         for i, s in enumerate(slides)))
        subprocess.run(["pandoc", md, "-t", "pptx", "-o", os.path.join(d, "src.pptx")], check=True)
        os.remove(md)
        style = "body{font:10pt Georgia,'Songti SC';columns:2;text-align:justify;hyphens:auto} p{margin:0 0 .5em}"
        for name, paras in (("src", lines), ("both", [x for pair in zip(lines, other) for x in pair] if len(lines) == len(other) else lines + other)):
            page = os.path.join(d, name + ".html")
            open(page, "w", encoding="utf-8").write(f"<!DOCTYPE html><html lang={t['lang']}><meta charset=utf-8><style>{style}</style>"
                                                    + "".join(f"<p>{html.escape(x)}</p>" for x in paras))
            subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--no-pdf-header-footer", f"--print-to-pdf={os.path.join(d, name)}.pdf",
                            "file://" + page], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            os.remove(page)
        print(t["id"], t["set"], len(t["src"]), "chars,", len(t["terms"]), "terms")


def mentions(terms, docs):
    hays = [extract.both(d["text"]) for d in docs]
    return {term: sum(extract.mentions(term, h) for h in hays) for term in terms}


def read(extra=()):
    forms = FORMS + tuple(extra)
    total = {f: [0, 0, 0, 0] for f in forms}   # kept mentions, of, terms lost entirely, files that gave notes
    for t in talks():
        d = os.path.join(OUT, t["id"])
        want = mentions(t["terms"], [dict(text=open(os.path.join(d, "src.txt"), encoding="utf-8").read())])
        for f in forms:
            if not os.path.exists(os.path.join(d, f)):
                continue
            docs, notes, _ = read_all([(f, os.path.join(d, f))])
            got = mentions(t["terms"], docs)
            total[f][0] += sum(min(got[k], want[k]) for k in want)
            total[f][1] += sum(want.values())
            lost = [k for k in want if want[k] and not got[k]]
            total[f][2] += len(lost)
            total[f][3] += bool(notes)
            if lost or notes:
                print(f"  {t['id']} {f}: lost {lost[:6]} notes {notes}")
    for f, (kept, of, lost, noted) in total.items():
        if of:
            print(f"{f:10} mentions kept {kept}/{of} ({100 * kept / of:.1f}%)  terms lost entirely {lost}  files with notes {noted}")


def run(args):
    ask0 = extract.ask_at(args.url, args.model)
    rows = []
    for t in talks():
        if args.only and not t["set"].startswith(args.only) or args.split and (t["id"] in HELD) != (args.split == "held"):
            continue
        d = os.path.join(OUT, t["id"])
        files = [(f"src.{args.form}", os.path.join(d, f"src.{args.form}"))] + ([("tgt.txt", os.path.join(d, "tgt.txt"))] if args.both else [])
        docs, notes, _ = read_all(files)
        took = []

        def ask(text, how=ask0):
            t0 = time.time()
            try:
                return how(text)
            finally:
                took.append(time.time() - t0)
        found, failed = extract.run(docs, ask, again=None if args.no_second else lambda lines: ask(lines, ask0.again))
        side = t["lang"]
        got = {extract.tidy(c[side]).lower() for c in found if c[side]}
        present = [k for k, n in mentions(t["terms"], docs[:1]).items() if n]
        hit = [k for k in present if extract.tidy(k).lower() in got]
        rows.append(dict(id=t["id"], set=t["set"], requests=len(took), failed=failed, seconds=round(sum(took), 1), candidates=len(found),
                         everyday=sum(1 for c in found if c["en"] and everyday(c["en"])), safe=sum(1 for c in found if extract.from_materials(c)),
                         translated=sum(1 for c in found if c["en"] and c["zh"]), guessed=sum(1 for c in found if c.get("guess")), names=sum(1 for c in found if c["en"] and c["en"] != c["zh"] and c["zh"]), ref=len(present), hit=len(hit),
                         missed=[k for k in present if k not in hit], found=found))
        r = rows[-1]
        print(f"{r['id']:20} req {r['requests']:2} fail {r['failed']} {r['seconds']:6.1f}s  cand {r['candidates']:3}  everyday {r['everyday']:2}  "
              f"all-sides-seen {r['safe']:3}  ref {r['hit']}/{r['ref']}", flush=True)
    os.makedirs(os.path.join(OUT, "runs"), exist_ok=True)
    json.dump(rows, open(os.path.join(OUT, "runs", args.tag + ".json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    for name in sorted({r["set"] for r in rows}) + ["all"]:
        rs = [r for r in rows if name in ("all", r["set"])]
        s = lambda k: sum(r[k] for r in rs)   # noqa: E731
        print(f"== {args.tag} {name}: talks {len(rs)}  requests {s('requests')} (failed {s('failed')})  {s('seconds'):.0f}s  candidates {s('candidates')}  "
              f"everyday {s('everyday')}  all-sides-seen {s('safe')}  English on a second ask {s('guessed')}  reference terms {s('hit')}/{s('ref')}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("prep")
    r = sub.add_parser("read")
    r.add_argument("--extra", nargs="*", default=[], help="more file names to read from each talk's folder, where they exist")
    x = sub.add_parser("run")
    x.add_argument("--url", required=True)
    x.add_argument("--model", default="")
    x.add_argument("--tag", required=True)
    x.add_argument("--both", action="store_true", help="hand over the other language's text too")
    x.add_argument("--only")
    x.add_argument("--split", choices=("tune", "held"), help="held: the nine talks nobody looked at while the prompt was written")
    x.add_argument("--form", default="txt")
    x.add_argument("--no-second", action="store_true", help="do not ask again for the English of the Chinese terms left without one")
    a = ap.parse_args()
    prep() if a.cmd == "prep" else read(a.extra) if a.cmd == "read" else run(a)
