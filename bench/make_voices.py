#!/usr/bin/env python
"""Voice pool for the interpretation: one reference clip per preset voice and language, spoken
by Qwen3-TTS CustomVoice (synthetic voices, nobody's recording) -> src/dragoman/assets/voices/.
The live path clones from these with the Base model, so pace control and trimming apply as usual.
  python make_voices.py          # then listen to src/dragoman/assets/voices/*.wav
"""
import os

import numpy as np
import soundfile as sf

from dragoman.config import ASSETS, TTS_MODEL_PRESET
from dragoman.langs import PAIRS
from dragoman.voices import POOL

TEXT = {
    "zh": "大家好，欢迎收听今天的节目。接下来我会用平稳自然的语速，为大家介绍几条最近的消息，请留意其中提到的时间和地点。",
    "en": "Hello everyone, and welcome to today's program. Over the next few minutes I will walk you through "
          "the latest updates, so please pay attention to the times and places that I mention.",
    "es": "Hola a todos, y bienvenidos al programa de hoy. Durante los próximos minutos voy a repasar con ustedes "
          "las últimas novedades, así que presten atención a las horas y a los lugares que menciono.",
}


PACE_TEXT = {
    "en": ["Today, we're going to discuss the overall plan for the new product launch,",
           "First, the R&D team has confirmed that the core features will be ready",
           "of which 60% will be allocated to online channels,", "We'll meet again next Monday to finalize the plan.",
           "The testing cycle is expected to take three weeks.", "Secondly, the budget requested by the marketing department"],
    "zh": ["近期出现的人工智能技术，包括符号法与神经网络法，", "人工智能引发了各种各样的反应", "数学家们可以自主选择是否以及怎样在研究中运用人工智能。",
           "并提出了针对个人、机构及政府与产业界的建议。", "技术的发展不断改变着数学的实践方式。", "他们也有责任确保该学科的持续繁荣发展。"],
    "es": ["Hoy vamos a hablar del plan general para el lanzamiento del nuevo producto,",
           "En primer lugar, el equipo de desarrollo ha confirmado que las funciones principales estarán listas",
           "de los cuales el sesenta por ciento se destinará a los canales en línea,",
           "Nos reuniremos de nuevo el próximo lunes para cerrar el plan.",
           "Se espera que el ciclo de pruebas dure tres semanas.",
           "En segundo lugar, el presupuesto solicitado por el departamento de marketing"],
}

# A clone copies its reference's pace. The presets read English at 2.4-2.9 words a second, and
# cloned from that the interpretation came out at 2.7-3.2 against 3.3 for the old fixture voice:
# zh->en speech lag 4.5 -> 6.4s, EVS p90 over the gate. So the English references are
# time-stretched to this pace before they are saved (Chinese ones already give 4.7-5.6 chars/s).
REF_PACE = {"en": 3.0, "es": 3.0}   # Spanish: FLEURS speakers run at English's word rate (2.05 against 2.06 a second)


def says(pcm, sr, text, lang, max_sec_per_token=0.6):
    """Whether a synthesized clip says `text`: the live recognizer hears at least 80% of its words
    (characters, unspaced) and the clip is not drawn out. The preset voices are not steady in every
    language: asked for Spanish, one of four came back as 38 s of noise for an 11 s text, and
    cloning from that never ended."""
    from scipy.signal import resample_poly
    from dragoman.asr_worker import asr_events
    from latency import tokens
    want = tokens(text.lower(), lang)
    if len(pcm) / sr > max_sec_per_token * len(want):
        return False
    x = resample_poly(pcm, 16000, sr).astype(np.float32)
    heard = " ".join(ev[2] for ev in asr_events((x[i:i + 1600] for i in range(0, len(x), 1600)), lang)
                     if ev[0] == "final")
    got = set(tokens(heard.lower(), lang))
    return sum(w in got for w in want) >= 0.8 * len(want)


def main():
    import argparse
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lang", nargs="+", choices=sorted(TEXT), default=sorted(TEXT),
                    help="only these languages; the other voices and their measured paces are kept")
    langs = ap.parse_args().lang
    from latency import tokens
    from dragoman.speakers import pitch_hz, voiced
    from dragoman.tempo import Wsola
    from dragoman.tts_worker import InProcessTTS
    from scipy.signal import resample_poly
    out = os.path.join(ASSETS, "voices")
    os.makedirs(out, exist_ok=True)
    for name in POOL["f"] + POOL["m"]:
        tts = InProcessTTS(TTS_MODEL_PRESET, voice_zh=name, voice_en=name, temperature=0.2, trim_head=True)
        for lang, text in TEXT.items():
            if lang not in langs:
                continue
            for attempt in range(6):
                got = []
                tts.synth(0, lang, text, lambda _s, pcm, _f: got.append(pcm))
                pcm = np.concatenate(got)
                if says(pcm, tts.sr, text, lang):
                    break
                print(f"{name}.{lang}: attempt {attempt + 1} does not say the text ({len(pcm) / tts.sr:.1f}s), again")
            else:
                raise SystemExit(f"{name}.{lang}: no usable clip in 6 attempts")
            pace = len(tokens(text, lang)) / (len(pcm) / tts.sr)
            tempo = min(1.35, max(1.0, REF_PACE.get(lang, 0) / pace))
            if tempo > 1.01:
                w = Wsola(tts.sr, tempo)
                pcm = np.concatenate([w.feed(pcm), w.flush()])
            sf.write(f"{out}/{name}.{lang}.wav", pcm, tts.sr, subtype="PCM_16")
            with open(f"{out}/{name}.{lang}.txt", "w", encoding="utf-8") as f:
                f.write(text + "\n")
            f0 = pitch_hz(voiced(resample_poly(pcm, 2, 3).astype(np.float32), 16000), 16000)
            print(f"{name}.{lang}: {len(pcm) / tts.sr:.1f}s (read at {pace:.2f} tokens/s, saved at {tempo:.2f}x), pitch {f0:.0f} Hz")
        del tts
    # how fast each voice talks once cloned, with the product's TTS settings
    import json
    from dragoman.config import TTS_MODEL, clone_ref, product
    pace = {}
    if os.path.exists(f"{out}/pace.json"):
        with open(f"{out}/pace.json") as f:
            pace = json.load(f)
    for lang in langs:
        p, ref = product(next(d for d in PAIRS if d[1] == lang)), clone_ref(lang)
        tts = InProcessTTS(TTS_MODEL, clone_audio=ref[0], clone_text=ref[1], temperature=p["tts_temperature"],
                           rep_penalty=p["tts_rep_penalty"], ref_max_tempo=p["tts_ref_max_tempo"], trim_head=True)
        for name in POOL["f"] + POOL["m"]:
            dur = n = 0
            for i, text in enumerate(PACE_TEXT[lang]):
                got = []
                tts.synth(i, lang, text, lambda _s, pcm, _f: got.append(len(pcm)), 1.0, (f"{out}/{name}.{lang}.wav", TEXT[lang]))
                dur += sum(got) / tts.sr
                n += len(tokens(text, lang))
            pace[f"{name}.{lang}"] = round(n / dur, 2)
            print(f"{name}.{lang}: cloned, {n / dur:.2f} tokens/s")
        del tts
    with open(f"{out}/pace.json", "w") as f:
        json.dump(pace, f, indent=1)


if __name__ == "__main__":
    main()
