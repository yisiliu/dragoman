"""`dragoman glossary`: the glossaries the page keeps (glossaries.py), for a terminal and for other
programs - a meeting system writes this meeting's terms with `put` before it starts. It reads and
writes the same folder as the page, whether or not `dragoman app` is running."""
import json
import sys

from dragoman import glossaries
from dragoman.glossaries import Refused
from dragoman.i18n import t

WHY = {"name": ("术语本要有一个名字（最长 80 个字符）。", "A glossary needs a name (at most 80 characters)."),
       "terms": ("读不懂这些术语：要么是 JSON [{\"en\": ..., \"zh\": ...}]，要么每行 源语言术语<TAB>译法。",
                 "The terms could not be read: either JSON [{\"en\": ..., \"zh\": ...}] or `source term<TAB>translation` a line."),
       "many": (f"一本最多 {glossaries.MOST} 条术语：再多对识别的影响没有量过。日常词不要放进来。",
                f"A glossary holds at most {glossaries.MOST} terms: what more of them do to the recognizer was never measured. Leave everyday words out."),
       "side": (f"有一条术语太长（最长 {glossaries.LONGEST} 个字符）或者不是一行。", f"A term is too long (at most {glossaries.LONGEST} characters) or is not one line."),
       "gone": ("没有这个 id 的术语本（dragoman glossary list）。", "No glossary has that id (dragoman glossary list)."),
       "stale": ("它在这期间被改过了。", "It was changed in the meantime.")}


def parse(text, source):
    """What `put` is given -> terms: JSON, or lines of `source<TAB>target` whose first column is
    in the language `source`."""
    if text.lstrip()[:1] in ("[", "{"):   # a list of terms, or what `show --json` prints
        try:
            value = json.loads(text)
        except ValueError:
            raise Refused("terms") from None
        return value.get("terms") if isinstance(value, dict) else value
    target = "zh" if source == "en" else "en"
    rows = []
    for line in text.split("\n"):
        cells = [c.strip() for c in line.split("\t")]   # the first two columns; an empty first one is an empty side
        if any(cells) and not cells[0].startswith("#"):
            rows.append({source: cells[0], target: cells[1] if len(cells) > 1 else ""})
    return rows


def find(args, root, out):
    """`import`: terms out of materials by the model the person runs, into a glossary."""
    import os

    from dragoman import extract, materials
    cfg = extract.settings.read()
    url, model = args.llm_url or cfg["llm_url"], args.llm_model or cfg["llm_model"]
    if not url:
        raise SystemExit(t("没有大模型的地址：用 --llm-url 给一个（本机上 OpenAI 兼容的接口），或先在网页的术语面板里填好。",
                           "No model address: give one with --llm-url (an OpenAI-compatible endpoint on this machine), or set it in the page's glossary editor first."))
    if extract.outside(url):
        print(t(f"注意：材料里的文字会发到 {extract.outside(url)}", f"mind: the text of the materials goes to {extract.outside(url)}"), file=sys.stderr)
    have = None
    if args.id:
        have = glossaries.read(root, args.id)
        if have is None:
            raise Refused("gone")
    for p in args.files:
        if not os.path.isfile(p):
            raise SystemExit(t(f"没有这个文件：{p}", f"no such file: {p}"))
    try:   # in a child, with a time limit: these files may come from anyone
        docs, notes, cut = materials.read_apart([(os.path.basename(p), p) for p in args.files])
    except OSError as e:
        raise SystemExit(t(f"材料没有读出来：{e}", f"the materials could not be read: {e}")) from None
    for n in notes:
        print(f"  {n['name']}: {n['why']}", file=sys.stderr)
    if not docs:
        raise SystemExit(t("这些文件里没有读到文字。", "No text could be read from those files."))
    try:
        asker = extract.ask_at(url, model)
        found, failed = extract.run(docs, asker, again=getattr(asker, "again", None),
                                    progress=lambda done, total: print(f"\r  {done} / {total}", end="", file=sys.stderr, flush=True))
    except extract.Unreachable as e:
        raise SystemExit(t(f"\n{url} 上的模型没有应答：{e}", f"\nthe model at {url} did not answer: {e}")) from None
    print(file=sys.stderr)
    # what is already in the glossary stays as it is, but a term that had no translation there may get one
    rows = [dict(row) for row in have["terms"]] if have else []
    known = {(row["en"].casefold() or row["zh"]): row for row in rows}
    taken = []
    for c in found:
        if not (args.accept == "all" or extract.from_materials(c)):
            continue
        old = known.get(c["en"].casefold() or c["zh"])
        if old is None and len(rows) >= glossaries.MOST:
            continue   # full: the candidates come most mentioned first, so these are the least
        taken.append(c)
        en = c["en"] or (c.get("guess", "") if args.accept == "all" else "")   # the English the model gave when asked again
        if old is None:
            rows.append({"en": en, "zh": c["zh"]})
            known[c["en"].casefold() or c["zh"]] = rows[-1]
        elif c["zh"] and not old["zh"]:
            old["zh"] = c["zh"]
        elif en and not old["en"]:
            old["en"] = en
    wanted = sum(1 for c in found if args.accept == "all" or extract.from_materials(c))
    for c in found:   # every candidate is shown; "+" marks what goes in
        print(f"{'+' if c in taken else ' '} {c['en'] or (c['guess'] + '?' if c.get('guess') else '—')}\t{c['zh'] or '—'}\t{c['count']}\t{'/'.join(c['seen'])}", file=out)
    if cut or failed:
        print(t(f"  （材料没读完：{cut}；模型没答上来的段数：{failed}）", f"  (materials cut short: {cut}; pieces the model did not answer: {failed})"), file=sys.stderr)
    if wanted > len(taken):
        print(t(f"  （一本最多 {glossaries.MOST} 条：最少提到的 {wanted - len(taken)} 条没有收）",
                f"  (a glossary holds {glossaries.MOST}: the {wanted - len(taken)} least mentioned were left out)"), file=sys.stderr)
    gid, _ = glossaries.save(root, args.name or (have["name"] if have else ""), rows, args.id)
    print(gid, file=out)
    return 0


def run(args, root=None, out=None, stdin=None):
    root, out = root or glossaries.folder(), out or sys.stdout
    try:
        if args.what == "list":
            found = glossaries.listing(root)
            if args.json:
                print(json.dumps(found, ensure_ascii=False), file=out)
            elif not found:
                print(t("还没有术语本。", "No glossary yet."), file=out)
            for g in found if not args.json else ():
                print(f"{g['id']}  {g['terms']:>3}  {g['name']}", file=out)
            return 0
        if args.what == "put":
            if args.file in (None, "-"):
                text = (stdin or sys.stdin).read()
            else:
                with open(args.file, encoding="utf-8") as f:
                    text = f.read()
            gid, _ = glossaries.save(root, args.name, parse(text, args.direction), args.id)
            print(gid, file=out)
            return 0
        if args.what == "import":
            return find(args, root, out)
        found = glossaries.read(root, args.id)
        if found is None:
            raise Refused("gone")
        if args.what == "show":
            if args.json:
                print(json.dumps(found, ensure_ascii=False), file=out)
            else:
                print(found["name"], file=out)
                for row in found["terms"]:
                    print(f"  {row['en'] or '—'}\t{row['zh'] or '—'}", file=out)
        elif args.what == "export":
            target = "zh" if args.direction == "en" else "en"
            out.write(glossaries.tsv(glossaries.pairs(found["terms"], args.direction, target)))
        elif args.what == "delete":
            glossaries.delete(root, args.id)
        return 0
    except Refused as e:
        raise SystemExit(t(*WHY[e.code]) + (f"\n  {e.detail}" if e.detail else "")) from None
    except OSError as e:
        raise SystemExit(str(e)) from None
