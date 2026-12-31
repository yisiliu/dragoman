#!/usr/bin/env python
"""Policy bench on FLEURS zh<->en, comparable with published simultaneous-S2T numbers.

  prep     sample N parallel utterances, join them into one continuous stream (1.5s gaps)
  record   run the streaming ASR over it once, faster than realtime -> partial/final trace
  run      replay the trace through a speaking policy with REAL MT calls on a virtual clock:
           an event is handled at max(its source time, when the controller got free), and
           the controller is busy for the measured MT wall time. Partials that pile up
           while it is busy are superseded by the newest one.
Metrics per utterance, then averaged: LAAL (text, computation-aware for MT; ASR compute is
not charged) and the same with MT time zeroed ('policy-only': this machine's GPU is shared and
MT wall time swings 2x between runs, the policy-only figure does not), speech LAAL and EVS (la policy:
the committed text goes through the real SpeechChunker into a virtual TTS and speaker, playback.VirtualTts,
so the delay ends when a word would be HEARD; cutting units smaller cannot fake it), chrF vs the FLEURS reference translation (over the whole stream: robust to output that
lands in a neighbouring utterance's window; the per-utterance mean is not), ASR WER (en) / CER (zh).
"""
import argparse
import csv
import json
import os
import random
import re
import statistics
import tarfile
import time

import numpy as np
import soundfile as sf

import mt_candidates
from dragoman.config import ASR_TUNING, MT_URL, PRODUCT, by_direction
from dragoman.langs import choices, pair, spaced, tag
from latency import chrf, laal, tokens, yaal

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bench-data")
FLEURS = {"en": "en_us", "zh": "cmn_hans_cn", "es": "es_419"}
GAP = 1.5
_NORM = re.compile(r"[^\w\s]|_")
_NUMBER_WORDS = {
    "en": set("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
              "sixteen seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety "
              "hundred thousand million billion".split()),
    "es": set("cero uno dos tres cuatro cinco seis siete ocho nueve diez once doce trece catorce quince "
              "dieciséis diecisiete dieciocho diecinueve veinte treinta cuarenta cincuenta sesenta setenta "
              "ochenta noventa cien ciento mil millón millones".split()),
}
# as numbench.figures: a run of numerals, or one numeral before a measure word. 一起 stays; 万一 ("in case")
# still goes, on both sides alike
_ZH_NUMERALS = re.compile(r"\d+|[零〇一二两三四五六七八九十百千万亿点]{2,}|[一二两三四五六七八九十](?=[公点分年月日个岁%亿万名人次位米])")


def without_numbers(text, lang):
    """`text` (already lower-case, no punctuation) with its numbers taken out, written as digits or
    as words. The reference writes "11:35", the recognizer may say "eleven thirty five": both are
    right and a word error rate counts three errors. Turning one form into the other reliably is a
    project of its own ("eleven thirty five" is 1135, not 46), so the rate is also reported with
    the numbers left out of both sides; whether the numbers are right is numbench's question."""
    if not spaced(lang):
        return _ZH_NUMERALS.sub("", text)
    words = _NUMBER_WORDS.get(lang, set())
    return " ".join(w for w in text.split() if w not in words and not any(c.isdigit() for c in w))


def asr_error(src, asr, lang):
    """-> (error rate, error rate with numbers left out): words, or characters for an unspaced language."""
    import jiwer
    src, asr = (_NORM.sub("", s).lower() for s in (src, asr))
    rate = jiwer.wer if spaced(lang) else lambda a, b: jiwer.cer(a.replace(" ", ""), b.replace(" ", ""))
    return rate(src, asr), rate(without_numbers(src, lang), without_numbers(asr, lang))


def _rows(lang):
    with open(f"{DATA}/fleurs/data/{FLEURS[lang]}/test.tsv", encoding="utf-8") as f:
        return list(csv.reader(f, delimiter="\t", quoting=csv.QUOTE_NONE))


def prep(direction, n, seed, coherent=False):
    src, tgt = pair(direction)
    ref = {r[0]: r[2] for r in _rows(tgt)}
    first = {}
    for r in _rows(src):
        if r[0] in ref:
            first.setdefault(r[0], r)  # one recording per sentence
    ids = sorted(first, key=int)
    if coherent:  # a run of neighbouring ids; measured: neighbours are NOT consecutive sentences of one article
        at = random.Random(seed).randrange(len(ids) - n)
        ids = ids[at:at + n]
    else:
        random.Random(seed).shuffle(ids)
    chosen = [first[i] for i in ids[:n]]
    names = {r[1] for r in chosen}
    audio = {}
    with tarfile.open(f"{DATA}/fleurs/data/{FLEURS[src]}/audio/test.tar.gz") as tar:
        for m in tar:
            if os.path.basename(m.name) in names:
                x, sr = sf.read(tar.extractfile(m), dtype="float32")
                assert sr == 16000
                audio[os.path.basename(m.name)] = x
    stream, manifest, t = [], [], 0.0
    gap = np.zeros(int(GAP * 16000), dtype=np.float32)
    for r in chosen:
        x = audio[r[1]]
        manifest.append(dict(id=r[0], start=t, dur=len(x) / 16000, src=r[3], src_raw=r[2], ref=ref[r[0]]))
        stream += [x, gap]
        t += (len(x) + len(gap)) / 16000
    out = f"{DATA}/{tag(direction)}_{n}_{seed}" + ("c" if coherent else "")
    sf.write(out + ".wav", np.concatenate(stream), 16000, subtype="PCM_16")
    json.dump(manifest, open(out + ".json", "w"), ensure_ascii=False, indent=1)
    print(f"{out}.wav: {len(manifest)} utterances, {t / 60:.1f} min "
          f"(sampled from {len(ids)} parallel sentences, seed {seed})")


def record(direction, stem, asr_dir, out_stem, rule3=15.0, glossary=None):
    from dragoman.asr_worker import asr_events
    x, _ = sf.read(f"{DATA}/{stem}.wav", dtype="float32")
    chunks = (x[i:i + 1600] for i in range(0, len(x), 1600))
    t0 = time.perf_counter()
    with open(f"{DATA}/{out_stem}.trace.jsonl", "w") as f:
        for ev in asr_events(chunks, pair(direction).source, rule3=rule3, model_dir=asr_dir, glossary=glossary):
            f.write(json.dumps(ev, ensure_ascii=False) + "\n")
    print(f"trace recorded in {time.perf_counter() - t0:.0f}s for {len(x) / 16000:.0f}s of audio")


class CachedMt:
    """Replays MT answers AND the seconds they took from bench-data/mt_cache.json, so two
    policy variants are compared on identical translations and timings (this machine's MT
    wall time swings 2x between runs) and a variant that asks nothing new runs in seconds."""

    def __init__(self, mt, name):
        self.mt, self.name, self.path = mt, name, f"{DATA}/mt_cache.json"
        self.glossary = mt.glossary
        self.cache = json.load(open(self.path)) if os.path.exists(self.path) else {}
        self.owed = 0.0   # cached seconds not yet charged to the controller
        self.new = 0

    def _get(self, key, call):
        key = json.dumps([self.name] + key, ensure_ascii=False)
        if key not in self.cache:
            t0 = time.perf_counter()
            self.cache[key] = [call(), time.perf_counter() - t0]
            self.new += 1
        else:
            self.owed += self.cache[key][1]
        return self.cache[key][0]

    def translate_prefix(self, direction, H, Y, source, committed, final, **kw):
        terms = [list(p) for p in self.glossary]
        if self.mt.keep_acronyms:  # they change the prompt: without them in the key a stale answer is replayed
            from dragoman.glossary import acronyms
            terms += acronyms(source)
        return self._get(["prefix", tag(direction), H[-240:] if self.mt.context else "", source, committed, final, kw, terms],
                         lambda: self.mt.translate_prefix(direction, H, Y, source, committed, final, **kw))

    def pieces(self, text):
        return self._get(["pieces", text], lambda: self.mt.pieces(text))

    def stop_prob(self, source):
        return self._get(["stop", source], lambda: self.mt.stop_prob(source))

    def save(self):
        if self.new:
            json.dump(self.cache, open(self.path, "w"), ensure_ascii=False)


def simulate(direction, trace, policy, params, mt, asr_name=None, slow=1.0):
    """-> [(emit_time, trigger_src_time, text)], [spoken unit: dict(src_start, play, dur, n, backlog)]"""
    from dragoman.controller import Interpreter
    from dragoman.la_policy import LocalAgreement
    from dragoman.stable_prefix import StablePrefix
    cfg = by_direction(direction)
    for key, per_dir in ASR_TUNING.items():
        if key in (asr_name or ""):
            cfg.update(per_dir[pair(direction).source])
    cfg.update(params)
    out, units, busy_until = [], [], 0.0
    tgt = pair(direction).target
    calls, waits = [], []  # MT seconds per handled event; seconds an event queued behind the controller

    def handle(src, fn, tick=False):
        nonlocal busy_until
        start = max(src, busy_until)
        t0 = time.perf_counter()
        utt = fn()
        took = (time.perf_counter() - t0 + getattr(mt, "owed", 0.0)) * slow
        if hasattr(mt, "owed"):
            mt.owed = 0.0
        if tick and not utt:
            return  # a controller tick that did nothing
        calls.append(took)
        waits.append(start - src)
        busy_until = start + took
        if utt:
            out.append((busy_until, src, utt.text))

    if policy == "offline":  # quality ceiling: translate each utterance once it has ended
        from dragoman.controller import Utterance
        for ev in trace:
            if ev[0] == "final":
                handle(ev[1], lambda: Utterance(mt.translate_prefix(direction, "", "", ev[2], "", True),
                                                ev[1], ev[1]))
    elif policy == "la":
        from dragoman.la_policy import LaSession
        from playback import VirtualTts
        if "max_tokens" in cfg:
            import functools
            mt.translate_prefix = functools.partial(mt.translate_prefix, max_tokens=cfg["max_tokens"])
        speak = (int(cfg.get("speak_min", cfg["speak_units"][0])), int(cfg.get("speak_max", cfg["speak_units"][1])))
        tts = VirtualTts(tgt, max_tempo=cfg.get("tts_max_tempo", PRODUCT["tts_max_tempo"]))
        tts.first, tts.rtf = tts.first * slow, cfg.get("tts_rtf", tts.rtf) * slow
        at = [0.0]  # when the controller started on the event being handled
        eager = (int(cfg.get("eager_units", cfg["speak_eager"][0])), cfg.get("eager_within", cfg["speak_eager"][1]))
        sess = LaSession(mt, direction, int(cfg["holdback"]), cfg["idle_sec"], speak, cfg.get("min_growth", 0),
                         eager=eager, queued=lambda: tts.busy_until() - at[0], carry_max=int(cfg.get("carry_max", 0)),
                         resume=bool(cfg.get("resume", 0)), gate=float(cfg.get("gate", 0)),
                         hold_sec=float(cfg.get("hold_sec", 0)), src_hold=int(cfg.get("src_hold", 0)))
        said, ready = [], []
        for name in ("update", "idle"):  # the text increments, for the text-level metrics
            inner = getattr(sess.la, name)
            setattr(sess.la, name, lambda *a, _f=inner, **k: (said.append(_f(*a, **k)), said[-1])[1])

        def step(src, call, tick=False):
            def fn():
                at[0] = max(src, busy_until)
                said.clear()
                ready[:] = call()
                return next((u for u in said if u), None)
            handle(src, fn, tick)
            for u in ready:
                n = len(tokens(u.text, tgt))
                backlog = tts.clock.backlog(busy_until)
                play, dur = tts.say(busy_until, n)
                units.append(dict(src_start=u.src_start, play=play, dur=dur, n=n, backlog=backlog, text=u.text))

        def ticks(since, until):  # the controller wakes every 0.2s while no ASR event is waiting
            t = max(since, busy_until) + 0.2
            while t < until:
                step(t, lambda: sess.on_tick(t), tick=True)
                t = max(t, busy_until) + 0.2

        prev = 0.0
        for i, ev in enumerate(trace):
            if ev[0] == "done":
                continue
            ticks(prev, ev[1])
            prev = ev[1]
            if ev[0] == "partial":
                nxt = trace[i + 1] if i + 1 < len(trace) else None
                if nxt and nxt[0] == "partial" and nxt[1] <= busy_until:
                    continue  # superseded while the controller was busy
                step(ev[1], lambda: sess.on_partial(ev[2], ev[1]))
            elif ev[0] == "final":
                step(ev[1], lambda: sess.on_final(ev[2], ev[1], soft=len(ev) > 4 and ev[4] == "pause"))
        ticks(prev, prev + 3.0)
    elif policy == "t3po":
        from t3po_policy import T3po
        la = T3po(mt, pair(direction).source, force_units=cfg.get("force_units", 20))
        idle_sec, last_partial = cfg["idle_sec"], None
        for i, ev in enumerate(trace):
            if ev[0] == "done":
                continue
            if last_partial is not None and ev[1] - last_partial > idle_sec:
                t_idle = last_partial + idle_sec  # ASR went quiet: speak what is left
                handle(t_idle, lambda: la.idle(t_idle))
                last_partial = None
            if ev[0] == "partial":
                last_partial = ev[1]
                nxt = trace[i + 1] if i + 1 < len(trace) else None
                if nxt and nxt[0] == "partial" and nxt[1] <= busy_until:
                    continue  # superseded while the controller was busy
                handle(ev[1], lambda: la.update(ev[2], ev[1]))
            elif ev[0] == "final":
                last_partial = None
                handle(ev[1], lambda: la.update(ev[2], ev[1], final=True))
    else:
        from dragoman.asr_worker import BACKENDS, STABLE_SEC
        source = pair(direction).source
        sp = StablePrefix(source, cfg["min_chars"],
                          cfg.get("stable_sec", STABLE_SEC[BACKENDS[source][0]]))
        it = Interpreter(mt, source, write_min=cfg["write_min"], max_s=cfg["max_s"], decision="local")

        def commit(c, boundary):
            it.add_commit(c.text, c.src_start, c.src_end)
            return it.flush(boundary=boundary)

        for ev in trace:
            if ev[0] == "partial":
                c = sp.update(ev[2], ev[1])
                if c:
                    handle(ev[1], lambda: commit(c, False))
            elif ev[0] == "final":
                c = sp.finalize(ev[2], ev[3])
                if c:
                    handle(ev[1], lambda: commit(c, True))
                elif it.pending:
                    handle(ev[1], lambda: it.flush(boundary=True))
    print(f"  controller: {len(calls)} events, {statistics.mean(calls):.2f}s mean / {max(calls):.2f}s max per event, "
          f"queued {statistics.mean(waits):.2f}s mean / {max(waits):.2f}s max")
    return out, units


def score(direction, manifest, trace, emitted, units=(), groups=None):
    """`groups`: the emitted events of each utterance, attributed by content (reseg.regroup). Without it they are
    attributed by the clock: an event belongs to the utterance in whose window it was triggered, which on continuous
    speech puts the end of a translation into the next sentence."""
    import jiwer
    tgt = pair(direction).target
    rows = []
    for k, u in enumerate(manifest):
        end = manifest[k + 1]["start"] if k + 1 < len(manifest) else float("inf")
        mine = groups[k] if groups is not None else [e for e in emitted if u["start"] <= e[1] < end]
        hyp = (" " if spaced(tgt) else "").join(e[2] for e in mine)
        delays = [e[0] - u["start"] for e in mine for _ in tokens(e[2], tgt)]
        ideal = [e[1] - u["start"] for e in mine for _ in tokens(e[2], tgt)]  # as if MT took no time
        heard = [x["play"] + (j + 0.5) / x["n"] * x["dur"] - u["start"]
                 for x in units if u["start"] <= x["src_start"] < end for j in range(x["n"])]
        rows.append(dict(id=u["id"], laal=laal(delays, u["dur"], len(tokens(u["ref"], tgt))),
                         slaal=laal(heard, u["dur"], len(tokens(u["ref"], tgt))),
                         laal_nca=laal(ideal, u["dur"], len(tokens(u["ref"], tgt))),
                         yaal=yaal(delays, u["dur"], len(tokens(u["ref"], tgt))),
                         chrf=chrf(hyp, u["ref"]), hyp=hyp, ref=u["ref"],
                         first=min(delays) if delays else None, dur=u["dur"]))
    # ASR error over the whole stream: utterance boundaries in the trace need not match the files'
    return rows, asr_error(" ".join(u["src"] for u in manifest), " ".join(ev[2] for ev in trace if ev[0] == "final"),
                           pair(direction).source)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["prep", "record", "run"])
    ap.add_argument("--direction", choices=choices(), required=True, help="source-target; en = en-zh, zh = zh-en")
    ap.add_argument("-n", type=int, default=30)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--coherent", action="store_true", help="a run of neighbouring FLEURS ids instead of a random sample (not running text)")
    ap.add_argument("--context", action="store_true", help="give the MT the preceding source sentences")
    ap.add_argument("--policy", choices=["la", "t3po", "local", "offline", "oracle"], default="la")
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VALUE")
    ap.add_argument("--rule3", type=float, default=15.0, help="record: end an utterance at the first short pause after this many seconds")
    ap.add_argument("--asr", default=None, help="ASR model dir name under <models dir>/asr "
                                                "(record: use it; run: replay the trace recorded with it)")
    ap.add_argument("--mt-url", default=MT_URL)
    ap.add_argument("--mt-style", choices=["qwen", "hymt"] + mt_candidates.STYLES, default="hymt",
                    help="hymt / qwen: MtClient's own; the rest are the candidates in mt_candidates.py")
    ap.add_argument("--tag", default="", help="label for this run's result file")
    ap.add_argument("--by-time", action="store_true", help="attribute output to utterances by the clock, as every run before "
                    "2026-12-14 did, instead of by content (reseg.py)")
    ap.add_argument("--mt-cache", action="store_true", help="reuse recorded MT answers and their timings (CachedMt)")
    ap.add_argument("--slow", type=float, default=1.0, help="pretend the GPU is this many times slower: every translation call and the "
                    "virtual voice take this much longer (an estimate of a smaller chip, not a measurement of one)")
    ap.add_argument("--glossary", default=None, help="source<TAB>target file (src/dragoman/glossary.py): record = hotwords for the recognizer, "
                                                     "written to <stem>.<asr>-hot.trace.jsonl; run = terminology for the MT")
    ap.add_argument("--stem", default=None, help="a prepared stream other than FLEURS (termbench.py): bench-data/<stem>.wav/.json")
    ap.add_argument("--show", type=int, default=0, help="print this many hypotheses")
    args = ap.parse_args()
    stem = args.stem or f"{tag(args.direction)}_{args.n}_{args.seed}" + ("c" if args.coherent else "")
    if args.cmd == "prep":
        return prep(args.direction, args.n, args.seed, args.coherent)
    tstem = stem + (f".{args.asr}" if args.asr else "")
    if args.cmd == "record":
        from dragoman.asr_worker import ASR_DIR
        return record(args.direction, stem, f"{ASR_DIR}/{args.asr}" if args.asr else None,
                      tstem + ("-hot" if args.glossary else ""), args.rule3, args.glossary)

    from dragoman.mt_client import MtClient
    manifest = json.load(open(f"{DATA}/{stem}.json"))
    trace = [json.loads(l) for l in open(f"{DATA}/{tstem}.trace.jsonl")]
    params = {k: float(v) if "." in v else int(v) for k, v in (kv.split("=", 1) for kv in args.set)}
    t0 = time.perf_counter()
    from dragoman.glossary import load
    mt = MtClient(args.mt_url + "/v1/chat/completions", style=args.mt_style, context=args.context,
                  glossary=load(args.glossary) if args.glossary else ())
    if args.mt_style in mt_candidates.STYLES:
        mt = mt_candidates.make(args.mt_style, args.mt_url + "/v1/chat/completions")
    if args.policy == "t3po":  # the model is policy and translator at once; --set tau=0.94 picks the operating point
        from t3po_policy import T3poClient
        mt = T3poClient(args.mt_url + "/v1/chat/completions", tau=float(params.get("tau", 0.0)))
    if args.mt_cache and args.policy == "la":
        mt = CachedMt(mt, f"{args.mt_style}:{args.mt_url.rsplit(':', 1)[-1]}")
    if args.policy == "oracle":  # MT ceiling: the gold transcript, translated offline
        units = ()
        emitted = [(u["start"] + u["dur"], u["start"] + 0.01,
                    mt.translate_prefix(args.direction, "", "", u["src_raw"], "", True)) for u in manifest]
    else:
        emitted, units = simulate(args.direction, trace, args.policy, params, mt, args.asr, args.slow)
    if hasattr(mt, "save"):
        mt.save()
    groups = None
    if args.policy != "oracle" and not args.by_time:
        from reseg import regroup
        # the same MT's translations of the gold transcript: where the stream is cut, never what it is scored against
        path = f"{DATA}/anchors/{stem}.{args.mt_style}.json"
        os.makedirs(os.path.dirname(path), exist_ok=True)
        anchors = json.load(open(path)) if os.path.exists(path) else {}
        todo = [u["src_raw"] for u in manifest if u["src_raw"] not in anchors]   # keyed by the text: a set can grow
        if todo:
            anchors.update({t: mt.translate_prefix(args.direction, "", "", t, "", True) for t in todo})
            json.dump(anchors, open(path, "w"), ensure_ascii=False)
        groups = regroup(emitted, [anchors[u["src_raw"]] for u in manifest], spaced(pair(args.direction).target))
    rows, asr_err = score(args.direction, manifest, trace, emitted, units if args.policy != "oracle" else (), groups)
    scored = [r for r in rows if r["laal"] is not None]
    label = f"{args.policy} {args.tag} {params or ''}".strip()
    print(f"[{tstem}] {label}: LAAL {statistics.mean(r['laal'] for r in scored):.2f}s "
          f"(median {statistics.median(r['laal'] for r in scored):.2f}, "
          f"policy-only {statistics.mean(r['laal_nca'] for r in scored):.2f}, "
          f"every word {statistics.mean(r['yaal'] for r in scored):.2f}, by {'time' if groups is None else 'content'})  "
          f"chrF {chrf(''.join(r['hyp'] for r in rows), ''.join(r['ref'] for r in rows)):.1f} "
          f"(per-utt {statistics.mean(r['chrf'] for r in rows):.1f})  "
          f"ASR {'WER' if spaced(pair(args.direction).source) else 'CER'} {100 * asr_err[0]:.1f}% ({100 * asr_err[1]:.1f}% without numbers)  "
          f"first-word {statistics.mean(r['first'] for r in scored):.2f}s  "
          f"empty {len(rows) - len(scored)}/{len(rows)}  [{time.perf_counter() - t0:.0f}s]")
    if args.policy == "la" and units:
        evs = sorted(x["play"] - x["src_start"] for x in units)
        small = by_direction(args.direction)["speak_units"][0]
        heard = [r["slaal"] for r in rows if r["slaal"] is not None]
        print(f"  speech: LAAL {statistics.mean(heard):.2f}s (median {statistics.median(heard):.2f})  "
              f"EVS median {statistics.median(evs):.2f}s p90 {evs[int(0.9 * len(evs))]:.2f}s  "
              f"units {len(units)} ({statistics.mean(x['n'] for x in units):.1f} tokens, "
              f"{sum(x['n'] < small for x in units) / len(units):.0%} under {small})  "
              f"backlog max {max(x['backlog'] for x in units):.1f}s  audio {sum(x['dur'] for x in units):.0f}s")
    for r in rows[:args.show]:
        print(f"  LAAL {r['laal'] or 0:.1f}s chrF {r['chrf']:.0f} | {r['hyp']}\n      ref: {r['ref']}")
    os.makedirs(f"{DATA}/runs", exist_ok=True)
    name = f"{tstem}.{args.policy}.{args.tag}." + "_".join(f"{k}{v}" for k, v in sorted(params.items()))
    json.dump(rows, open(f"{DATA}/runs/{name.rstrip('.')}.json", "w"), ensure_ascii=False, indent=1)
    # the stream itself, for scorers that cut it their own way: [emit time, trigger time, text], plus spoken units
    json.dump(dict(emitted=[list(e[:3]) for e in emitted], units=list(units)),
              open(f"{DATA}/runs/{name.rstrip('.')}.events.json", "w"), ensure_ascii=False)


if __name__ == "__main__":
    main()
