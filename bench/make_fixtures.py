#!/usr/bin/env python
"""Generate persistent bench fixtures (synthetic speech, CustomVoice presets):
  fixtures/en_declaration.wav  ~60s English source, 16k mono
  fixtures/zh_talk.wav         ~45s Chinese source, 16k mono
  src/dragoman/assets/ref_{zh,en}.wav/.txt  cloned-voice references for each target language
"""
import os
import subprocess

import numpy as np
import soundfile as sf
from mlx_audio.tts.utils import load_model

from dragoman.config import ASSETS, TTS_MODEL_PRESET
from dragoman.langs import LANGS

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")

# TEXT_EN: the preamble of the Leiden Declaration on Artificial Intelligence and Mathematics
# (2026, arXiv:2609.35334, https://leidendeclaration.ai/), used as benchmark speech.
TEXT_EN = (
    "Technological developments have repeatedly transformed the practice of mathematics. "
    "Recent artificial intelligence technologies, including symbolic and neural methods for "
    "the generation and formalization of mathematics, may already have initiated a significant "
    "chapter in this long history. Among researchers, artificial intelligence has produced a "
    "wide range of reactions: enthusiasm for its potential to yield new discoveries; intimidation "
    "by the pace of developments; indifference to these rapid changes; and concern for the "
    "implications, both for mathematics and in wider society. "
    "Mathematicians have a choice about whether and how to adopt artificial intelligence in the "
    "conduct of their research. They also have a responsibility to ensure the continued flourishing "
    "of the discipline. This Declaration calls upon mathematicians to exercise this responsibility, "
    "and provides recommendations for individuals, institutions, government, and industry."
)
TEXT_ZH = (
    "各位同事，下午好。今天我们要讨论一下新产品发布的整体方案，包括时间节点、预算分配，以及市场推广的具体安排。"
    "首先，研发团队已经确认，核心功能会在十一月十五日之前全部完成，测试周期预计需要三周。"
    "其次，市场部申请的预算是两百八十万元，其中百分之六十用于线上渠道，剩下的部分用于线下活动和媒体合作。"
    "如果进度出现延误，我们不会推迟发布日期，而是优先保证核心功能的质量，把次要功能放到下一个版本。"
    "最后，请各部门在本周五之前提交各自的风险清单，我们下周一再开会确认最终方案。"
)
REF = {
    "zh": ("Vivian", "大家好，欢迎收听今天的节目。接下来我会用平稳清晰的语速，为大家介绍这次会议的主要内容。"),
    "en": ("Ryan", "Hello everyone, and welcome to today's session. I will walk you through the main points of this meeting in a calm and clear voice."),
    "es": ("Ryan", "Hola a todos, y bienvenidos a la sesión de hoy. Voy a repasar con ustedes los puntos principales de esta reunión, con una voz tranquila y clara."),
}


def synth(model, text, lang, voice):
    chunks = [np.asarray(r.audio, dtype=np.float32)
              for r in model.generate(text=text, lang_code=LANGS[lang].tts, voice=voice, stream=True,
                                      streaming_interval=0.5, streaming_context_size=25,
                                      temperature=0.7, verbose=False)]
    return np.concatenate(chunks)


def main():
    import argparse
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ref", nargs="+", choices=sorted(REF), metavar="LANG",
                    help="only (re)make the voice reference of these languages; the test recordings and the "
                         "other references stay as they are (every number measured with them stays valid)")
    args = ap.parse_args()
    os.makedirs(FIXTURES, exist_ok=True)
    model = load_model(TTS_MODEL_PRESET)
    sr = model.sample_rate
    for name, text, lang, voice in (() if args.ref else (("en_declaration", TEXT_EN, "en", "Ryan"),
                                                         ("zh_talk", TEXT_ZH, "zh", "Vivian"))):
        tmp = os.path.join(FIXTURES, f"{name}.24k.wav")
        sf.write(tmp, synth(model, text, lang, voice), sr)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", tmp, "-ar", "16000", "-ac", "1",
                        "-sample_fmt", "s16", os.path.join(FIXTURES, f"{name}.wav")], check=True)
        os.remove(tmp)
        with open(os.path.join(FIXTURES, f"{name}.txt"), "w", encoding="utf-8") as f:
            f.write(text)
    for lang, (voice, text) in REF.items():
        if args.ref and lang not in args.ref:
            continue
        from make_voices import says
        for _ in range(8):   # a reference is cloned at its own pace: one read at under 1.7 tokens a second is too slow
            pcm = synth(model, text, lang, voice)
            if says(pcm, sr, text, lang, max_sec_per_token=0.6 if lang in ("zh", "en") else 0.58):
                break
            print(f"ref_{lang}: {len(pcm) / sr:.1f}s, not usable, again")
        else:
            raise SystemExit(f"ref_{lang}: no usable clip in 8 attempts")
        sf.write(os.path.join(ASSETS, f"ref_{lang}.wav"), pcm, sr)
        with open(os.path.join(ASSETS, f"ref_{lang}.txt"), "w", encoding="utf-8") as f:
            f.write(text)


if __name__ == "__main__":
    main()
