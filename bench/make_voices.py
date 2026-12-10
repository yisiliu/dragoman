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
from dragoman.voices import POOL

TEXT = {
    "zh": "大家好，欢迎收听今天的节目。接下来我会用平稳自然的语速，为大家介绍几条最近的消息，请留意其中提到的时间和地点。",
    "en": "Hello everyone, and welcome to today's program. Over the next few minutes I will walk you through "
          "the latest updates, so please pay attention to the times and places that I mention.",
}


PACE_TEXT = {
    "en": ["Today, we're going to discuss the overall plan for the new product launch,",
           "First, the R&D team has confirmed that the core features will be ready",
           "of which 60% will be allocated to online channels,", "We'll meet again next Monday to finalize the plan.",
           "The testing cycle is expected to take three weeks.", "Secondly, the budget requested by the marketing department"],
    "zh": ["近期出现的人工智能技术，包括符号法与神经网络法，", "人工智能引发了各种各样的反应", "数学家们可以自主选择是否以及怎样在研究中运用人工智能。",
           "并提出了针对个人、机构及政府与产业界的建议。", "技术的发展不断改变着数学的实践方式。", "他们也有责任确保该学科的持续繁荣发展。"],
}

# A clone copies its reference's pace. The presets read English at 2.4-2.9 words a second, and
# cloned from that the interpretation came out at 2.7-3.2 against 3.3 for the old fixture voice:
# zh->en speech lag 4.5 -> 6.4s, EVS p90 over the gate. So the English references are
# time-stretched to this pace before they are saved (Chinese ones already give 4.7-5.6 chars/s).
REF_PACE = {"en": 3.0}


def main():
    from dragoman.latency import tokens
    from dragoman.speakers import pitch_hz, voiced
    from dragoman.tempo import Wsola
    from dragoman.tts_worker import InProcessTTS
    from scipy.signal import resample_poly
    out = os.path.join(ASSETS, "voices")
    os.makedirs(out, exist_ok=True)
    for name in POOL["f"] + POOL["m"]:
        tts = InProcessTTS(TTS_MODEL_PRESET, voice_zh=name, voice_en=name, temperature=0.2, trim_head=True)
        for lang, text in TEXT.items():
            got = []
            tts.synth(0, lang, text, lambda _s, pcm, _f: got.append(pcm))
            pcm = np.concatenate(got)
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
    for lang in TEXT:
        p, ref = product("zh" if lang == "en" else "en"), clone_ref(lang)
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
