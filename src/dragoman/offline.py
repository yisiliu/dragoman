"""Offline interpretation: audio file in, aligned interpretation (audio + SRT) out.

Nothing has to be realtime here, so the pieces are the accurate ones (profiles.py
"offline"): R2T2 transcribes the file utterance by utterance, each sentence is
translated whole with the previous sentence as context, synthesized in the cloned
voice, then placed on the timeline by align.schedule(): a translation starts with its
source sentence, is sped up (atempo, up to max_speed) when it would run into the
next one, and pushes later segments rather than overlapping them.
"""
import os
import re
import time

import numpy as np
import soundfile as sf
from scipy.signal import resample_poly

from dragoman.align import schedule, split_long, srt, times_from_partials
from dragoman.asr_worker import asr_events
from dragoman.config import clone_ref, clone_setup
from dragoman.mt_client import MtClient
from dragoman.langs import pair, spaced
from dragoman.media import decode, stretch
from dragoman.profiles import profile

SR_IN, SR_OUT = 16000, 24000


class InterpretError(Exception):
    """code: "no-speech", "mt" (the translation server), "tts" (nothing could be synthesized),
    "model-missing". A front end shows its own words for each; detail is for the log."""

    def __init__(self, code, detail=""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code, self.detail = code, detail

_SPLIT = {True: re.compile(r"(?<=[.?!])\s+(?=\S)"), False: re.compile(r"(?<=[。？！])")}   # by langs.spaced


def split_sentences(text, direction):
    return [s.strip() for s in _SPLIT[spaced(direction)].split(text) if s.strip()]


_ALT = re.compile(r"^([^/]{4,})(?<!\d)/(?!\d)([^/]{4,})$")


def pick_one_alternative(text):
    """Hy-MT2 answers a short clause with two renderings joined by '/'; keep the first.
    Slashes inside real content (3/4, A/B) have short sides and are left alone."""
    m = _ALT.match(text.strip())
    return m.group(1).strip() if m else text


def transcribe(x16k, direction, asr_dir, max_sec=8.0, min_sec=3.0, progress=None, glossary=None):
    """-> [(start, end, text)] sentences on the file's clock, timed by when their words
    first appeared in the recognizer's partials; sentences longer than max_sec are cut at
    clause punctuation so each placed segment stays close to its own source."""
    chunks = (x16k[i:i + 1600] for i in range(0, len(x16k), 1600))
    out, partials, total, told = [], [], len(x16k) / SR_IN, -1.0
    for ev in asr_events(chunks, direction, model_dir=asr_dir, glossary=glossary):
        if ev[0] == "partial":
            partials.append((ev[1], ev[2]))
        elif ev[0] == "final":
            span = ((partials[0][0] - 0.5) if partials else ev[3] - 1.0, ev[3])
            sents = times_from_partials(partials, split_sentences(ev[2], direction), span=span) if partials \
                else [(span[0], span[1], ev[2])]
            out += split_long(sents, max_sec=max_sec, min_sec=min_sec)
            partials = []
        if progress and ev[0] in ("partial", "final") and (ev[1] - told >= 1.0 or ev[0] == "final"):
            told = ev[1]
            progress("transcribe", round(min(ev[1], total), 1), round(total, 1), ev[2][-120:])
    return out


def translate_all(sentences, translate, progress=None, saved=None):
    """translate(previous source sentence, text) -> translation. One failure is tried again; a
    second ends the job (the transcript is saved by then, so a retry does not listen again).
    saved: get(name) / put(name, value), what a retried job already has."""
    texts = [text for _, _, text in sentences]
    kept = saved.get("translations") if saved is not None else None
    if kept and saved.get("translated") == texts:
        return kept
    out, history = [], ""
    for i, text in enumerate(texts):
        try:
            got = translate(history, text)
        except Exception:
            try:
                got = translate(history, text)
            except Exception as e:
                raise InterpretError("mt", f"sentence {i + 1}: {e}") from e
        out.append(got)
        history = text
        if progress:
            progress("translate", i + 1, len(texts), got[-120:])
    if saved is not None:
        saved.put("translated", texts)
        saved.put("translations", out)
    return out


def synthesize_all(translations, synth, progress=None, log=print):
    """synth(i, text) -> float32 audio. -> (one array a sentence, indexes left silent because
    their synthesis failed). A job is not lost to one bad sentence; it is when none can be said."""
    speech, silent = [], []
    t0, heard = time.perf_counter(), 0
    for i, text in enumerate(translations):
        audio = np.zeros(0, np.float32)
        if text.strip():
            try:
                audio = synth(i, text)
            except Exception as e:
                log(f"      sentence {i + 1} not synthesized: {e}")
                silent.append(i)
        speech.append(audio)
        heard += len(audio)
        if (i + 1) % 50 == 0 and heard:
            # the voice runs at half its speed for as long as another process works on the GPU (an embedding
            # model in LM Studio, 2026-12-25: 0.31 -> 0.54, our own CPU time unchanged): the log says when,
            # bench/gpuwho.py says who
            log(f"      {i + 1} sentences; the last 50 took {(time.perf_counter() - t0) / (heard / SR_OUT):.2f} s per second of speech")
            t0, heard = time.perf_counter(), 0
        if progress:
            progress("synthesize", i + 1, len(translations), "")
    said = sum(1 for text in translations if text.strip())
    if said and len(silent) == said:
        raise InterpretError("tts", "no sentence could be synthesized")
    return speech, silent


def place(duration, sentences, translations, speech, max_speed=1.3, stretch=stretch, log=None):
    """-> (the interpretation as one 24 kHz track on the source's timeline, its subtitle cues,
    the placements)."""
    places = schedule([(a, b, len(s) / SR_OUT) for (a, b, _), s in zip(sentences, speech)], max_speed=max_speed)
    end = max([pl.start + pl.duration for pl in places] + [duration]) + 0.5
    track = np.zeros(int(end * SR_OUT), np.float32)
    cues = []
    for (a, _, _), text, s, pl in zip(sentences, translations, speech, places):
        y = stretch(s, SR_OUT, pl.speed) if len(s) else s
        at = int(pl.start * SR_OUT)
        track[at:at + len(y)] += y[:len(track) - at]
        cues.append((pl.start, pl.start + pl.duration, text))
        if log and (pl.speed > 1.001 or pl.start > a + 0.05):
            log(f"      {a:6.1f}s  speed x{pl.speed:.2f}  start +{pl.start - a:.1f}s  {text[:40]}")
    return track, cues, places


def interpret(x, direction, max_speed=1.3, clone_audio=None, clone_text=None, clone_lang=None, glossary=None,
              log=print, progress=None, ensure_mt=True, saved=None):
    """x: the recording, mono 16 kHz. -> dict(sentences, translations, placements, track (24 kHz),
    cues, silent, timings). progress(stage, done, total, text): transcribe (seconds), translate
    and synthesize (sentences), align. ensure_mt=False: the caller owns the translation server,
    and a dead one is an error here rather than a server nobody will stop."""
    lp = pair(direction)
    direction, target = lp
    p = profile("offline", lp)
    for path in (p["asr_dir"], p["tts_model"]):
        if not os.path.exists(path):
            raise InterpretError("model-missing", path)
    # MLX keeps freed buffers for reuse without limit: the 53 s fixture peaked at 15.8 GB of process
    # memory, 5.3 GB with the cache held to 1 GB, at the same speed (60-69 s against 55-73 s, 3 runs each)
    import mlx.core as mx
    mx.set_cache_limit(1 << 30)
    timings, t0 = {}, time.perf_counter()

    def lap(stage):
        nonlocal t0
        timings[stage], t0 = round(time.perf_counter() - t0, 1), time.perf_counter()

    sentences = saved.get("sentences") if saved is not None else None
    if sentences:
        sentences = [tuple(s) for s in sentences]
    else:
        log(f"[1/4] transcribing with {os.path.basename(p['asr_dir'])}")
        sentences = transcribe(x, direction, p["asr_dir"], progress=progress, glossary=glossary)
        if not sentences:
            raise InterpretError("no-speech")
        if saved is not None:
            saved.put("sentences", sentences)
    log(f"      {len(sentences)} sentences")
    lap("transcribe")

    from dragoman import mt_server
    if ensure_mt:
        mt_server.ensure()
    elif not mt_server.alive(p["mt_port"], p["mt_model"]):
        raise InterpretError("mt", f"no translation server on port {p['mt_port']}")
    from dragoman.glossary import given
    mt = MtClient(f"http://127.0.0.1:{p['mt_port']}/v1/chat/completions", style=p["mt_style"],
                  glossary=given(glossary))  # the recognizer got the source terms as its prompt (glossary.context)
    log("[2/4] translating")
    translations = translate_all(
        sentences, lambda history, text: pick_one_alternative(mt.translate_prefix(lp, history, "", text, "", True)),
        progress=progress, saved=saved)
    lap("translate")

    log("[3/4] synthesizing")
    from dragoman.tts_worker import InProcessTTS
    ref_audio, ref_text = (clone_setup(clone_audio, clone_text, target, clone_lang) if clone_audio else clone_ref(target))
    tts = InProcessTTS(p["tts_model"], clone_audio=ref_audio, clone_text=ref_text,
                       temperature=p["tts_temperature"], rep_penalty=p["tts_rep_penalty"], context_chain=False)

    def synth(i, text):
        chunks = []
        tts.synth(i, target, text, lambda _s, pcm, _f: chunks.append(pcm))
        return np.concatenate(chunks) if chunks else np.zeros(0, np.float32)
    speech, silent = synthesize_all(translations, synth, progress=progress, log=log)
    lap("synthesize")

    log("[4/4] aligning")
    if progress:
        progress("align", 0, 1, "")
    track, cues, places = place(len(x) / SR_IN, sentences, translations, speech, max_speed=max_speed, log=log)
    lap("align")
    return dict(sentences=sentences, translations=translations, placements=places, track=track, cues=cues,
                silent=silent, timings=timings)


def interpret_file(src, direction, out_wav, layout="stereo", clone_audio=None, clone_text=None,
                   max_speed=1.3, write_srt=True, log=print, glossary=None, clone_lang=None):
    """`dragoman file`: any recording FFmpeg reads -> a wav (+ two srt) next to it."""
    direction, target = pair(direction)
    x = decode(src, SR_IN)
    res = interpret(x, direction, max_speed=max_speed, clone_audio=clone_audio, clone_text=clone_text,
                    clone_lang=clone_lang, glossary=glossary, log=log)
    right = res["track"]
    if layout == "stereo":
        left = resample_poly(x, 3, 2).astype(np.float32)
        left = np.pad(left, (0, max(0, len(right) - len(left))))[:len(right)]
        out = np.stack([left, right], axis=1)
    elif layout == "dual":
        out = np.stack([right, right], axis=1)
    else:
        out = right
    sf.write(out_wav, out, SR_OUT, subtype="PCM_16")
    base = os.path.splitext(out_wav)[0]
    if write_srt:
        with open(base + f".{direction}.srt", "w", encoding="utf-8") as f:
            f.write(srt(res["sentences"]))
        with open(base + f".{target}.srt", "w", encoding="utf-8") as f:
            f.write(srt(res["cues"]))
    return dict(res, out=out_wav)
