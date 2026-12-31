#!/usr/bin/env python
"""How stable is the cloned voice across the short segments an interpreter speaks?

Synthesizes one realistic run of interpretation units under several cloning setups and
scores every segment against the reference recording with an INDEPENDENT speaker-
verification model (3D-Speaker CAM++ zh-en, via sherpa-onnx) - the TTS model's own
speaker encoder is reported too, but it is the thing being conditioned on.

  sim_ref   cosine(segment, reference): does it sound like the person          (higher = better)
  min       the worst segment                                                   (higher = better)
  spread    std of sim_ref over segments: does the voice wander                 (lower = better)
  drift     slope of sim_ref per segment: does it get worse as the talk goes on (0 = none)
  pairwise  mean cosine between segments: are the segments the same voice       (higher = better)
  err       round-trip ASR error of the audio vs the text: did we break the words

  python tts_bench.py --target zh [--ref my.wav --ref-text "逐字稿"] [--only icl_fixed xvector]
"""
import argparse
import json
import os
import re
import statistics
import time

import numpy as np
import sherpa_onnx
import soundfile as sf
from scipy.signal import resample_poly

from dragoman.config import MODELS, TTS_MODEL, clone_ref
from dragoman.tts_worker import InProcessTTS

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "demo-out", "tts-bench")
UNITS = {  # interpretation units exactly as the pipeline produced them (demo-out/*.txt)
    "zh": ["技术的发展不断改变着数学的实践方式。", "近期出现的人工智能技术，", "包括用于生成和形式化数学内容的符号法与",
           "神经网络方法，", "已然在这段漫长历史中掀开了重要的一页", "在研究人员当中。", "人工智能引发了各种各样的反应",
           "对其有望带来新发现的潜力充满热情，", "又对发展的迅猛势头感到畏惧，", "对这些快速变化则漠不关心。",
           "对其对数学领域产生的影响以及对更广泛社会的影响的担忧。", "数学家们可以自主选择是否以及怎样", "在研究中运用人工智能。",
           "他们也有责任确保该学科的持续繁荣发展。", "本宣言呼吁数学家们履行这一责任，", "并提出了针对个人、机构及政府与产业界的建议。"],
    "en": ["Good afternoon, everyone.", "Today, we're going to discuss the overall plan for the new product",
           "launch, including timelines and budget allocation,", "as well as specific marketing arrangements.",
           "First, the R&D team has confirmed that the core features will be ready", "on November 15th at the latest.",
           "The testing phase is expected to take three weeks.",
           "Secondly, the budget requested by the Marketing Department is 2.8 million yuan,",
           "of which 60% will be allocated to online channels,", "and the remainder to offline events and media collaborations.",
           "If there are delays in progress,", "we won't postpone the release date.",
           "Rather, priority is given to ensuring the quality of core features,",
           "while secondary features are deferred to the next version.",
           "Finally, please have all departments submit their respective risk lists by this Friday.",
           "We'll meet again next Monday to finalize the plan."],
}
SETUPS = {  # name -> (InProcessTTS kwargs, use ref_text?, fixed seed?)
    "icl_chain (old default)": (dict(context_chain=True, rep_penalty=1.8), True, False),
    "icl_fixed": (dict(context_chain=False, rep_penalty=1.8), True, False),
    "icl_fixed_rep1.3": (dict(context_chain=False, rep_penalty=1.3), True, False),
    "icl_fixed_seed": (dict(context_chain=False, rep_penalty=1.8), True, True),
    "xvector": (dict(context_chain=False, rep_penalty=1.8), False, False),
    "xvector_rep1.3": (dict(context_chain=False, rep_penalty=1.3), False, False),
}
_NORM = re.compile(r"[^\w\s]|_")


def cos(a, b):
    a, b = np.asarray(a, dtype=np.float64).ravel(), np.asarray(b, dtype=np.float64).ravel()
    return float(a @ b / (np.linalg.norm(a) * np.linalg.norm(b)))


def slope(ys):
    xs = np.arange(len(ys))
    return float(np.polyfit(xs, ys, 1)[0]) if len(ys) > 1 else 0.0


class Verifier:
    def __init__(self):
        cfg = sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=f"{MODELS}/spk/campplus_zh_en.onnx", num_threads=2)
        self.ex = sherpa_onnx.SpeakerEmbeddingExtractor(cfg)

    def embed(self, pcm, sr):
        s = self.ex.create_stream()
        s.accept_waveform(sr, pcm)
        s.input_finished()
        return self.ex.compute(s)


def transcribe(recognizer_lang, pcm16k):
    from dragoman.asr_worker import asr_events
    chunks = (pcm16k[i:i + 1600] for i in range(0, len(pcm16k), 1600))
    return " ".join(ev[2] for ev in asr_events(chunks, recognizer_lang) if ev[0] == "final")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", choices=["zh", "en"], required=True, help="language being SPOKEN")
    ap.add_argument("--ref", default=None)
    ap.add_argument("--ref-text", default=None)
    ap.add_argument("--only", nargs="*", default=None)
    ap.add_argument("--tag", default="fixture")
    ap.add_argument("--ref-max-tempo", type=float, default=1.0,
                    help="bring a slow reference up to a talking pace before cloning (config tts_ref_max_tempo); "
                         "similarity is still scored against the recording as it is")
    ap.add_argument("--tempo", type=float, default=1.0, help="time-stretch every segment (the backlog stretch at full)")
    ap.add_argument("--join", type=int, default=1, help="say this many units as one piece (config tts_join, when the voice is behind)")
    ap.add_argument("--model", default=TTS_MODEL, help="folder of another Qwen3-TTS Base model")
    ap.add_argument("--cache-gb", type=float, default=None, help="MLX's buffer cache held to this much (its default: no limit to speak of)")
    args = ap.parse_args()
    ref, ref_text = (args.ref, args.ref_text) if args.ref else clone_ref(args.target)
    os.makedirs(OUT, exist_ok=True)
    import jiwer
    import mlx.core as mx

    from memwatch import GB, usage
    if args.cache_gb is not None:
        mx.set_cache_limit(int(args.cache_gb * GB))
    verifier = Verifier()
    ref_pcm, ref_sr = sf.read(ref, dtype="float32")
    if ref_pcm.ndim > 1:
        ref_pcm = ref_pcm.mean(axis=1)
    ref_emb = verifier.embed(ref_pcm, ref_sr)
    units = UNITS[args.target]
    if args.join > 1:
        from dragoman.tts_worker import fold
        items, units = [(i, args.target, u, 1.0, None) for i, u in enumerate(units)], []
        while items:
            piece, _, items = fold(items[0], items[1:], args.join)
            units.append(piece[2])
    print(f"target={args.target} ref={ref} ({len(ref_pcm) / ref_sr:.1f}s) units={len(units)}\n")
    print(f"{'setup':22s} {'sim_ref':>8s} {'min':>6s} {'spread':>7s} {'drift':>8s} {'pairwise':>9s} "
          f"{'own_enc':>8s} {'err':>6s} {'1st chunk':>10s} {'RTF':>5s} {'audio':>6s}")
    rows = {}
    for name, (kw, with_text, seeded) in SETUPS.items():
        if args.only and not any(o in name for o in args.only):
            continue
        tts = InProcessTTS(args.model, clone_audio=ref, clone_text=ref_text if with_text else None,
                           temperature=0.2, ref_max_tempo=args.ref_max_tempo, **kw)
        ref_own = np.array(tts.model.extract_speaker_embedding(
            mx.array(resample_poly(ref_pcm, 24000, ref_sr).astype(np.float32)), 24000))
        sims, owns, embs, firsts, synth_s, audio_s, pcm_all = [], [], [], [], 0.0, 0.0, []
        for i, text in enumerate(units):
            if seeded:
                mx.random.seed(1234)
            chunks, t0, first = [], time.perf_counter(), []
            tts.synth(i, args.target, text, lambda s, p, f: (chunks.append(p), first.append(time.perf_counter() - t0)),
                      args.tempo)
            synth_s += time.perf_counter() - t0
            pcm = np.concatenate(chunks)
            audio_s += len(pcm) / tts.sr
            firsts.append(first[0])
            pcm_all.append(pcm)
            e = verifier.embed(pcm, tts.sr)
            embs.append(e)
            sims.append(cos(e, ref_emb))
            owns.append(cos(np.array(tts.model.extract_speaker_embedding(mx.array(pcm), 24000)), ref_own))
        pair = [cos(embs[i], embs[j]) for i in range(len(embs)) for j in range(i + 1, len(embs))]
        full = np.concatenate(pcm_all)
        sf.write(os.path.join(OUT, f"{args.tag}.{args.target}.{name.split()[0]}.wav"), full, tts.sr)
        hyp = transcribe(args.target, resample_poly(full, 2, 3).astype(np.float32))
        a, b = (_NORM.sub("", s).lower() for s in (" ".join(units), hyp))
        err = jiwer.cer(a.replace(" ", ""), b.replace(" ", "")) if args.target == "zh" else jiwer.wer(a, b)
        rows[name] = dict(sims=sims, pairwise=statistics.mean(pair), err=err)
        print(f"{name:22s} {statistics.mean(sims):8.3f} {min(sims):6.3f} {statistics.pstdev(sims):7.3f} "
              f"{slope(sims):+8.4f} {statistics.mean(pair):9.3f} {statistics.mean(owns):8.3f} {100 * err:5.1f}% "
              f"{statistics.median(firsts):9.2f}s {synth_s / audio_s:5.2f} {audio_s:5.1f}s", flush=True)
        print(f"{'':22s} memory: process {usage(os.getpid()).footprint / GB:.2f} GB; MLX in use at most {mx.get_peak_memory() / GB:.2f} GB, "
              f"cached now {mx.get_cache_memory() / GB:.2f} GB", flush=True)
        del tts
    json.dump(rows, open(os.path.join(OUT, f"{args.tag}.{args.target}.json"), "w"), indent=1)
    print(f"\naudio per setup -> {OUT}/")


if __name__ == "__main__":
    main()
