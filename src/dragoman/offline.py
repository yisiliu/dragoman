"""Offline interpretation: audio file in, aligned interpretation (audio + SRT) out.

Nothing has to be realtime here, so the pieces are the accurate ones (profiles.py
"offline"): R2T2 transcribes the file utterance by utterance, each sentence is
translated whole with the previous sentence as context, synthesized in the cloned
voice, then placed on the timeline by align.schedule(): a translation starts with its
source sentence, is sped up (ffmpeg atempo, up to max_speed) when it would run into the
next one, and pushes later segments rather than overlapping them.
"""
import io
import os
import re
import subprocess

import numpy as np
import soundfile as sf
from scipy.signal import resample_poly

from dragoman.align import schedule, split_long, srt, times_from_partials
from dragoman.asr_worker import asr_events
from dragoman.config import clone_ref, clone_setup
from dragoman.mt_client import MtClient
from dragoman.langs import pair, spaced
from dragoman.profiles import profile

SR_IN, SR_OUT = 16000, 24000
_SPLIT = {True: re.compile(r"(?<=[.?!])\s+(?=\S)"), False: re.compile(r"(?<=[。？！])")}   # by langs.spaced


def split_sentences(text, direction):
    return [s.strip() for s in _SPLIT[spaced(direction)].split(text) if s.strip()]


_ALT = re.compile(r"^([^/]{4,})(?<!\d)/(?!\d)([^/]{4,})$")


def pick_one_alternative(text):
    """Hy-MT2 answers a short clause with two renderings joined by '/'; keep the first.
    Slashes inside real content (3/4, A/B) have short sides and are left alone."""
    m = _ALT.match(text.strip())
    return m.group(1).strip() if m else text


def stretch(pcm, sr, speed):
    """Time-stretch (pitch-preserving) with ffmpeg's atempo; speed 1.0 is a no-op."""
    if abs(speed - 1.0) < 1e-3:
        return pcm
    src = io.BytesIO()
    sf.write(src, pcm, sr, format="WAV", subtype="FLOAT")
    out = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", "pipe:0", "-filter:a", f"atempo={speed:.4f}",
                          "-f", "wav", "-c:a", "pcm_f32le", "pipe:1"], input=src.getvalue(),
                         capture_output=True, check=True).stdout
    y, _ = sf.read(io.BytesIO(out), dtype="float32")
    return y


def transcribe(x16k, direction, asr_dir, max_sec=8.0, min_sec=3.0):
    """-> [(start, end, text)] sentences on the file's clock, timed by when their words
    first appeared in the recognizer's partials; sentences longer than max_sec are cut at
    clause punctuation so each placed segment stays close to its own source."""
    chunks = (x16k[i:i + 1600] for i in range(0, len(x16k), 1600))
    out, partials = [], []
    for ev in asr_events(chunks, direction, model_dir=asr_dir):
        if ev[0] == "partial":
            partials.append((ev[1], ev[2]))
        elif ev[0] == "final":
            span = ((partials[0][0] - 0.5) if partials else ev[3] - 1.0, ev[3])
            sents = times_from_partials(partials, split_sentences(ev[2], direction), span=span) if partials \
                else [(span[0], span[1], ev[2])]
            out += split_long(sents, max_sec=max_sec, min_sec=min_sec)
            partials = []
    return out


def interpret_file(wav_in, direction, out_wav, layout="stereo", clone_audio=None, clone_text=None,
                   max_speed=1.3, write_srt=True, log=print, glossary=None, clone_lang=None):
    lp = pair(direction)
    direction, target = lp
    p = profile("offline", lp)
    x, sr = sf.read(wav_in, dtype="float32")
    if x.ndim > 1:
        x = x.mean(axis=1)
    if sr != SR_IN:
        x = resample_poly(x, SR_IN, sr).astype(np.float32)

    log(f"[1/4] transcribing with {os.path.basename(p['asr_dir'])}")
    sentences = transcribe(x, direction, p["asr_dir"])
    log(f"      {len(sentences)} sentences")

    from dragoman import mt_server
    mt_server.ensure()
    from dragoman.glossary import load
    mt = MtClient(f"http://127.0.0.1:{p['mt_port']}/v1/chat/completions", style=p["mt_style"],
                  glossary=load(glossary) if glossary else ())  # R2T2 has no hotwords: translation side only
    log("[2/4] translating")
    translations, history = [], ""
    for _, _, text in sentences:
        t = pick_one_alternative(mt.translate_prefix(lp, history, "", text, "", True))
        translations.append(t)
        history = text

    log("[3/4] synthesizing")
    from dragoman.tts_worker import InProcessTTS
    ref_audio, ref_text = (clone_setup(clone_audio, clone_text, target, clone_lang) if clone_audio else clone_ref(target))
    tts = InProcessTTS(p["tts_model"], clone_audio=ref_audio, clone_text=ref_text,
                       temperature=p["tts_temperature"], rep_penalty=p["tts_rep_penalty"], context_chain=False)
    speech = []
    for i, t in enumerate(translations):
        chunks = []
        if t.strip():
            tts.synth(i, target, t, lambda _s, pcm, _f: chunks.append(pcm))
        speech.append(np.concatenate(chunks) if chunks else np.zeros(0, np.float32))

    log("[4/4] aligning")
    places = schedule([(a, b, len(s) / SR_OUT) for (a, b, _), s in zip(sentences, speech)], max_speed=max_speed)
    end = max([pl.start + pl.duration for pl in places] + [len(x) / SR_IN]) + 0.5
    right = np.zeros(int(end * SR_OUT), np.float32)
    cues_src, cues_tgt = [], []
    for (a, b, text), t, s, pl in zip(sentences, translations, speech, places):
        y = stretch(s, SR_OUT, pl.speed) if len(s) else s
        at = int(pl.start * SR_OUT)
        right[at:at + len(y)] += y[:len(right) - at]
        cues_src.append((a, b, text))
        cues_tgt.append((pl.start, pl.start + pl.duration, t))
        if pl.speed > 1.001 or pl.start > a + 0.05:
            log(f"      {a:6.1f}s  speed x{pl.speed:.2f}  start +{pl.start - a:.1f}s  {t[:40]}")

    left = resample_poly(x, 3, 2).astype(np.float32)
    left = np.pad(left, (0, max(0, len(right) - len(left))))[:len(right)]
    if layout == "stereo":
        out = np.stack([left, right], axis=1)
    elif layout == "dual":
        out = np.stack([right, right], axis=1)
    else:
        out = right
    sf.write(out_wav, out, SR_OUT, subtype="PCM_16")
    base = os.path.splitext(out_wav)[0]
    if write_srt:
        with open(base + f".{direction}.srt", "w", encoding="utf-8") as f:
            f.write(srt(cues_src))
        with open(base + f".{target}.srt", "w", encoding="utf-8") as f:
            f.write(srt(cues_tgt))
    return dict(sentences=sentences, translations=translations, placements=places, out=out_wav)
