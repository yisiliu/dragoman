"""Which models and policy each use (live / offline) and direction runs with.

live    = the shipped realtime config (CPU recognizers so the GPU stays with MT and TTS,
          LocalAgreement policy). Measured in docs/TECH-STACK.md.
offline = nothing has to be realtime, so the most accurate pieces: R2T2 on the GPU
          (en WER 10.8% vs 16.7%), whole-sentence translation.
Override any key per call. DRAGOMAN_ASR_DIR replaces the live recognizer (config.ASR_TUNING then
applies its tuning). mt_model / mt_port are what mt_server.ensure() is asked to start.
"""
import os

from dragoman.langs import pair
from dragoman.config import LIVE_ASR, MODELS, MT_MODEL, MT_PORT, MT_STYLE, TTS_MODEL, product

ASR = os.path.join(MODELS, "asr")

_MODES = {
    "live": dict(
        asr_dir=LIVE_ASR,
    ),
    "offline": dict(
        # R2T2 was fine-tuned for Chinese and English; other languages keep their live recognizer
        asr_dir=dict(LIVE_ASR, en=f"{ASR}/r2t2-8bit", zh=f"{ASR}/r2t2-8bit"),
        decision="sentence",
    ),
}


def profile(mode, direction):
    spec = _MODES[mode]  # KeyError for an unknown mode is the right error
    p = product(direction)
    p.update(mt_model=MT_MODEL, mt_port=MT_PORT, mt_style=MT_STYLE, tts_model=TTS_MODEL,
             asr_dir=spec["asr_dir"][pair(direction).source])
    p.update({k: v for k, v in spec.items() if k != "asr_dir"})
    if mode == "live" and os.environ.get("DRAGOMAN_ASR_DIR"):
        p["asr_dir"] = os.environ["DRAGOMAN_ASR_DIR"]
    return p
