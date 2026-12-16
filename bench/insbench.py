"""Scenario set from talks published on caa-ins.org: four-minute excerpts, one per speaking situation.

  python insbench.py draft            two offline recognizers over every clip in bench-data/ins/clips/  (slow; cached)
  python insbench.py prep             -> bench-data/{en,zh}_ins.{wav,json}: the clips of one language end to end
  python insbench.py show <run.json>  per-clip judge means of a judged simbench run on en_ins / zh_ins

There is no human transcript. The reference is SILVER: an offline recognizer that is not the product's (Parakeet TDT v2
for English, Fun-ASR Nano for Chinese), cut into windows at the quietest point between 12 and 22 s, with the names and
terms corrected by hand where a second recognizer (Qwen3-ASR) disagreed and the context decides (FIXES). What is left
wrong in it is counted against whatever system is measured, and a system that errs like the reference errs is favoured:
compare configurations on this set, do not quote its absolute scores. English times are the recognizer's word times;
Fun-ASR's are interpolated, so Chinese words are spread over the voiced frames of their window instead.

YouTube serves machine-dubbed audio tracks next to the original; a clip must come from the track marked "original".
"""
import glob
import json
import os
import re
import statistics
import sys

import numpy as np
import soundfile as sf

from dragoman.langs import spaced

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bench-data")
CLIPS = f"{DATA}/ins/clips"
BASE = {"en": "parakeet-v2", "zh": "funasr-fp16"}
SECOND = "qwen3-asr"
# what the clip is in the set for
WHY = {
    "en_arora": "fast fluent English (150 words/min), Indian accent, many 'right?'",
    "en_bifo": "slow English (71 words/min), strong Italian accent, long pauses inside sentences",
    "en_felsenstein": "older native speaker, narrative, restarts",
    "en_kahle": "walking tour: short remarks, asides to the camera, long gaps",
    "en_manovich": "Russian accent, dense terminology, read partly from slides",
    "en_montfort": "native speaker: reads a text aloud, then lists works (names, years, titles), fillers",
    "en_moll": "Spanish accent, fast (142 words/min), talks to the room in between",
    "en_stalder": "German accent, measured lecture",
    "en_stilgoe_qa": "British native, answering a question: long unplanned sentences",
    "zh_chen": "fast fluent Mandarin (271 chars/min), English names",
    "zh_chenjieren": "a film plays for the first minutes, then slow hesitant Mandarin (Taiwan)",
    "zh_huang": "Mandarin (Taiwan) with English words in every other sentence",
    "zh_luoxiao": "very fast Mandarin (312 chars/min), colloquial",
    "zh_xia": "older speaker, slow Mandarin (Taiwan, 180 chars/min), anecdote with foreign names",
    "zh_uki_panel": "panel after a screening: several speakers, questions, Mandarin and English mixed",
}
# speech starts here: before it the recognizers transcribe a film's soundtrack into loops
SKIP_UNTIL = {"zh_chenjieren": None}   # None: found from the drafts (where the two recognizers start to agree)
FIXES = {
    "en_bifo": [(r"called Byung Chul An", "called Byung-Chul Han"), (r"storm of fragments of nodding", "storm of fragments of nothing"),
                (r"sheet storm", "shitstorm"), (r"bumping of the human", "bombing of the human")],
    "en_moll": [(r"Chicaco", "Chicago"), (r"post-panoptican", "post-panopticon"), (r"pre-racist", "pretty racist"),
                (r"thanks to ad tech that extraction", "thanks to ad tech, data extraction")],
    "en_arora": [(r"Nick Coldry", "Nick Couldry")],
    "en_manovich": [(r"dishibits", "distributes them"), (r"how to betray generative AI", "how to train generative AI"),
                    (r"Barrard", "Baran"), (r"into pockets", "into packets"), (r"pocket switching", "packet switching"),
                    (r"quick switching", "packet switching"), (r"the celebrated power of mathematical film communication from nineteen fortress",
                                                               "the celebrated father of mathematical theory of communication from the nineteen forties"),
                    (r"ChangeNet Protocols", "Internet protocols"), (r"for an corporation", "for the RAND Corporation")],
    "en_kahle": [(r"Aaron Schwartz", "Aaron Swartz"), (r"So this is Endy\. ", "")],
    "zh_huang": [(r"HACKSOME|HAXON|HACKSOUL", "Hackathon"), (r"国博少时研究", "搞博士研究"), (r"快媒体学院", "跨媒体学院"),
                 (r"VVR", "VR"), (r"P ?C ?C的平台", "PCC的平台"), (r"黑熊", "Hackathon")],
    "zh_chenjieren": [(r"书包铸造", "粗暴粗糙")],
    "en_montfort": [(r"Lily and Avan and I", "Lillian-Yvonne and I"), (r"Alexandre Gethin", "Alexandre Gefen"), (r"people Will say", "people will say"),
                    (r"Tristan Parrich's one-bit symphony", "Tristan Perich's 1-Bit Symphony"), (r"Linus Akasson's", "Linus Akesson's")],
    "zh_xia": [(r"列斐福尔", "列斐伏尔"), (r"涂汉", "杜汉"), (r"文人你相亲", "文人相轻"), (r"一九六八的学院", "一九六八的学运"), (r"恶国人", "俄国人")],
}
_END = {True: ".?!", False: "。？！"}


def windows(x, lo=12, hi=22, sr=16000):
    f = int(0.02 * sr)
    e = np.sqrt(np.convolve(x ** 2, np.ones(f * 15) / (f * 15), "same"))
    out, a = [], 0
    while len(x) - a > hi * sr:
        b = a + lo * sr + int(np.argmin(e[a + lo * sr:a + hi * sr]))
        out.append((a, b))
        a = b
    return out + [(a, len(x))]


def draft():
    from asr_offline import load
    for lang in ("en", "zh"):
        for model in (BASE[lang], SECOND):
            todo = [w for w in sorted(glob.glob(f"{CLIPS}/{lang}_*.wav")) if not os.path.exists(w.replace(".wav", f".{model}.json"))]
            rec = load(model, "", 6) if todo else None
            for wav in todo:
                x, _ = sf.read(wav, dtype="float32")
                rows = []
                for a, b in windows(x):
                    s = rec.create_stream()
                    s.accept_waveform(16000, x[a:b])
                    rec.decode_stream(s)
                    rows.append(dict(a=a / 16000, b=b / 16000, text=s.result.text.strip(), tokens=list(s.result.tokens),
                                     times=[round(a / 16000 + t, 2) for t in s.result.timestamps]))
                json.dump(rows, open(wav.replace(".wav", f".{model}.json"), "w"), ensure_ascii=False, indent=0)
                print("drafted", os.path.basename(wav), model, flush=True)


def voiced_times(x, a, b, n, sr=16000):
    """n times spread evenly over the voiced 20 ms frames of x[a:b]; voiced = above a tenth of the window's loud level."""
    f = int(0.02 * sr)
    seg = x[int(a * sr):int(b * sr)]
    rms = np.sqrt(np.mean(seg[:len(seg) // f * f].reshape(-1, f) ** 2, axis=1))
    on = np.flatnonzero(rms > 0.1 * np.percentile(rms, 95))
    if not len(on) or not n:
        return [a] * n
    return [round(a + on[min(int(i * len(on) / n), len(on) - 1)] * f / sr, 2) for i in range(n)]


def joins(name, lang, rows, x):
    """Is the full stop at the end of window k real? A recognizer closes whatever it is given, so each join is decoded
    again as the 8 s around it: the stop stays only if that pass, which sees both sides, also puts one there. Cached."""
    path = f"{CLIPS}/{name}.{BASE[lang]}.joins.json"
    if not os.path.exists(path):
        from asr_offline import load
        rec, out = load(BASE[lang], "", 6), []
        for w in rows[:-1]:
            s = rec.create_stream()
            s.accept_waveform(16000, x[max(0, int((w["b"] - 4) * 16000)):int((w["b"] + 4) * 16000)])
            rec.decode_stream(s)
            out.append(s.result.text.strip())
        json.dump(out, open(path, "w"), ensure_ascii=False, indent=0)
    key = (lambda t: re.sub(r"[^\w]", "", t.lower()))
    real = []
    for w, around in zip(rows, json.load(open(path))):
        tail = key(w["text"])[-8:] if spaced(lang) else key(w["text"])[-4:]
        hits = [m.end() for m in re.finditer("[^\\w]*".join(map(re.escape, tail)), around.lower())] if tail else []
        real.append(bool(hits) and around[hits[-1]:hits[-1] + 1] in tuple(_END[spaced(lang)]))
    return real + [True]


def words(rows, lang, x, real):
    """-> [(time, word)] over the clip; a window-final full stop that joins() does not confirm is dropped."""
    out = []
    for k, w in enumerate(rows):
        toks, times = list(w["tokens"]), list(w["times"])
        if not spaced(lang):
            times = voiced_times(x, w["a"], w["b"], len(toks))
        if spaced(lang):   # a word takes the time of its first piece
            ws, at = [], 0
            flat = [(t, c) for tok, t in zip(toks, times) for c in tok.replace(" ", "")]
            for word in w["text"].split():
                ws.append((flat[min(at, len(flat) - 1)][0], word))
                at += len(word)
        else:
            ws = [(t, tok.strip()) for tok, t in zip(toks, times) if tok.strip()]
        if ws and not real[k] and ws[-1][1][-1] in _END[spaced(lang)]:
            bare = ws[-1][1].rstrip(_END[spaced(lang)])
            ws = ws[:-1] + ([(ws[-1][0], bare)] if bare else [])
        out += ws
    return out


def sentences(ws, lang):
    """-> [(start, end, text)] cut at sentence-final punctuation; a sentence under 3 words / 4 characters joins the next."""
    out, cur = [], []
    for k, (t, w) in enumerate(ws):
        cur.append((t, w))
        size = len(cur) if spaced(lang) else sum(len(c[1]) for c in cur)
        if w[-1] in _END[spaced(lang)] and size >= (3 if spaced(lang) else 4) or k == len(ws) - 1:
            out.append((cur[0][0], cur[-1][0] + 0.3, (" " if spaced(lang) else "").join(c[1] for c in cur)))
            cur = []
    return out


def speech_start(name, lang):
    """Where the two drafts first agree on five tokens in a row: before that it is a soundtrack, not the speaker."""
    from rapidfuzz.distance import Levenshtein
    a = json.load(open(f"{CLIPS}/{name}.{BASE[lang]}.json"))
    b = "".join(w["text"] for w in json.load(open(f"{CLIPS}/{name}.{SECOND}.json")))
    flat = [(t, tok) for w in a for t, tok in zip(w["times"], w["tokens"])]
    text, starts = "", []
    for t, tok in flat:
        starts += [t] * len(tok)
        text += tok
    for tag, a0, a1, _, _ in Levenshtein.opcodes(text, b):
        if tag == "equal" and a1 - a0 >= 5:
            return starts[a0]
    return 0.0


def prep():
    for lang in ("en", "zh"):
        audio, manifest, t0 = [], [], 0.0
        for wav in sorted(glob.glob(f"{CLIPS}/{lang}_*.wav")):
            name = os.path.basename(wav)[:-4]
            x, sr = sf.read(wav, dtype="float32")
            assert sr == 16000
            rows = json.load(open(f"{CLIPS}/{name}.{BASE[lang]}.json"))
            ws = words(rows, lang, x, joins(name, lang, rows, x))
            if name in SKIP_UNTIL:
                since = SKIP_UNTIL[name] if SKIP_UNTIL[name] is not None else speech_start(name, lang)
                ws = [w for w in ws if w[0] >= since]
            sents = sentences(ws, lang)
            for k, (a, b, text) in enumerate(sents):
                for pat, to in FIXES.get(name, ()):
                    text = re.sub(pat, to, text)
                manifest.append(dict(id=f"{name}/{k}", start=round(t0 + a, 2), dur=round(b - a, 2), src=text, src_raw=text, ref=""))
            print(f"{name}: {len(sents)} sentences, median {statistics.median(b - a for a, b, _ in sents):.1f}s, "
                  f"longest {max(b - a for a, b, _ in sents):.1f}s, first at {sents[0][0]:.1f}s")
            audio.append(x)
            t0 += len(x) / 16000
        sf.write(f"{DATA}/{lang}_ins.wav", np.concatenate(audio), 16000)
        json.dump(manifest, open(f"{DATA}/{lang}_ins.json", "w"), ensure_ascii=False, indent=1)
        print(f"{lang}_ins: {len(manifest)} sentences, {t0 / 60:.0f} min")


def show(path):
    import hashlib

    import judge
    stem = os.path.basename(path).split(".")[0]
    direction = stem.split("_")[0]
    gold = {u["id"]: u["src_raw"] for u in json.load(open(f"{DATA}/{stem}.json"))}
    cache = json.load(open(judge.CACHE))
    by = {}
    for r in json.load(open(path)):
        v = cache.get(hashlib.sha1(f"{direction}|{gold[r['id']]}|{r['hyp']}".encode()).hexdigest())
        if v:
            by.setdefault(r["id"].split("/")[0], []).append(v["score"])
    for name, s in by.items():
        print(f"{name:16} {statistics.mean(s):5.1f}  (n={len(s)}, under 50: {sum(v < 50 for v in s)})  {WHY.get(name, '')}")
    every = [v for s in by.values() for v in s]
    print(f"{'all':16} {statistics.mean(every):5.1f}  (n={len(every)})   mean of clips {statistics.mean(statistics.mean(s) for s in by.values()):.1f}")


if __name__ == "__main__":
    {"draft": draft, "prep": prep, "show": lambda: show(sys.argv[2])}[sys.argv[1]]()
