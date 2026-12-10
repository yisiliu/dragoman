"""The shipped configuration. The live path (api.py via profiles.py), cli.py and bench/bench.py all
read this, so the gate always measures the system that actually runs."""
import os

# where the models live (layout in docs/DEVELOPMENT.md); DRAGOMAN_MODELS overrides
MODELS = os.environ.get("DRAGOMAN_MODELS") or os.path.expanduser("~/Workspace/models/dragoman")
TTS_MODEL = f"{MODELS}/tts"          # Qwen3-TTS Base: cloned voice (needs a reference)
TTS_MODEL_PRESET = f"{MODELS}/tts-cv"  # CustomVoice: preset voices, no reference
# MT: Hy-MT2 (Tencent, Apache-2.0, official GGUF). LocalAgreement calls MT on every ASR update,
# so per-call cost decides the lag. 30B-A3B (MoE, 3B active): 0.23s per call and the best
# translations (LLM-judge on gold transcripts 99.0 zh / 97.5 en; the 7B 93.8 / 96.8 at 0.3s,
# the 1.8B 0.09s but it invents predicates). Qwen3.5-35B-A3B: 0.4-1.0s.
MT_MODEL = f"{MODELS}/mt/hy-mt2-official/Hy-MT2-30B-A3B-Q4_K_M.gguf"
# its hy_v3 architecture needs llama.cpp >= b11064; brew's b8230 cannot load it
_LLAMA_BUILD = f"{MODELS}/tools/llama-b11064/llama-server"
LLAMA_SERVER = _LLAMA_BUILD if os.path.exists(_LLAMA_BUILD) else "llama-server"
MT_STYLE = "hymt"
MT_PORT = 8090
MT_URL = f"http://127.0.0.1:{MT_PORT}"
# the clause-level and WRITE/WAIT policies (kept for A/B) need an instructable chat model
LEGACY_MT = dict(mt_url="http://127.0.0.1:8089", mt_style="qwen")

# default reference voices and the voice pool, shipped inside the package
ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
# the realtime recognizers, by source language: read by profiles.py (live) and asr_worker.py (bench)
LIVE_ASR = {"en": f"{MODELS}/asr/nemotron-560ms", "zh": f"{MODELS}/asr/x-asr-480ms"}

PRODUCT = dict(
    waitk=True, interpret_mode=True, decision="la", rule2=0.6, rule3=15.0,
    # context_chain (clone the previous segment instead of the reference) is OFF: it is a copy
    # of a copy. tts_bench.py, independent speaker verifier, 16 segments: similarity to the
    # reference 0.55 zh / 0.44 en and falling 0.015 per segment, against 0.83 / 0.85 and flat
    # when every segment is anchored on the original reference.
    tts_temperature=0.2, tts_rep_penalty=1.8, tts_context_chain=False, tts_process=True,
    # Two speed controls (dragoman/tempo.py; the TTS itself has none), 1.0 = off. A cloned voice
    # copies its reference's pace, and the fixture reference reads at 107 words a minute:
    # zh->en produced 64s of English for 52.7s of Chinese and the backlog ran to 14s (EVS 11.9s).
    #   tts_ref_max_tempo: ceiling of the speed-up that brings a slow reference to a talking pace
    #   tts_max_tempo: ceiling of the time-stretch applied while audio is queued up
    # Both on: 49-50s of English, backlog max 2.6-3.1s, EVS 4.7-4.9s (2 runs); en->zh unchanged
    # (EVS 5.99 -> 5.98-6.01s). Either alone is not enough or slower (stretch only: EVS 6.2s; reference
    # 1.25x only: backlog 8.2s). Cost on the speaker verifier (tts_bench, 16 segments): paced
    # reference 0.855 -> 0.816; a segment stretched at the full 1.3: 0.80 en / 0.79 zh.
    tts_max_tempo=1.3, tts_ref_max_tempo=1.5,
    # Qwen3-TTS opens every cloned segment with 0.3-0.8s of digital silence (mean 0.64s zh /
    # 0.49s en over 16 units); tts_trim_head drops it as the audio streams. bench.py, fixtures:
    # speech lag 5.10 -> 4.82s en->zh, 6.80 -> 6.52s zh->en.
    tts_trim_head=True,
    # whose voice speaks (dragoman/voices.py), when the caller names no reference recording:
    #   "pool"    the source speaker is tracked; each gets a synthetic voice of their gender
    #   "speaker" as pool, then the speaker's own voice once 5 s of it have been heard
    #   "fixed"   one voice, assets/ref_<lang>.wav
    voices="pool",
)
# thresholds are in source characters: English runs ~13 chars/s, Chinese ~4 chars/s
#   min_chars = smallest ASR commit, write_min = smallest spoken unit, max_s = forced cut
#   min_growth = source characters that must arrive before MT is asked again: R2T2 emits a
#   partial per word, and a one-word source ("adopt ...") made the MT print dictionary
#   alternatives ("采纳/采用"); holdback = target tokens withheld from agreement; speak_units = (min, max) size of a
#   synthesized unit in TARGET units (zh characters when translating en, en words for zh)
#   speak_eager = (units, seconds): committed text of at least that many units is spoken without
#   waiting for punctuation once no more than `seconds` of audio are left to be heard.
#   The chunker used to sit on committed text until a comma: "技术的发展" was committed at 3.8s
#   and spoken at 7.1s. simbench speech LAAL (virtual TTS, FLEURS 30): en 6.80 -> 4.97s,
#   zh 6.56 -> 4.54s, text unchanged; units 13.7 -> 8.0 zh chars, 7.3 -> 4.2 en words. Smaller
#   still is faster (2 units: 4.60 / 4.24s) but cuts every other word; the seconds barely matter.
#   holdback 2 -> 1 (FLEURS 100 per direction): speech LAAL 4.65 -> 4.40s en, 4.65 -> 4.43s zh,
#   chrF 37.1 -> 36.9 / 68.0 -> 68.1, judge +1.1 paired (n=197, 95% CI [-0.2, +2.6]). 0 is no faster
#   once spoken (4.47 / 4.78s). idle_sec 1.0: -0.1s en for -0.9 chrF, nothing zh: stays 1.5.
#   en->zh eager units 4 -> 6 after the user found the Chinese "a little chopped" (2026-12-08):
#   units 7.4 -> 8.7 chars, speech LAAL 4.39 -> 4.69s (FLEURS 100); 8 would be 10.2 chars / 5.00s.
#   6 -> 12 (2026-12-09): on a real lecture the user still heard it chopped and offered "a little
#   more delay". Chinese is shorter than the English it renders, so a unit is over before the next
#   is ready, and the wait lands inside the clause ("以人类的能量为 | 0.46s | 食"). bench.py on 3 min
#   of that lecture (demo-out/lecture_3min.wav): pauses inside a clause 27-34 -> 12-14, units
#   75 -> 60 (9.9 -> 12.5 chars), EVS median 3.76-4.21 -> 4.37-4.60s (2 runs each; the stream-level
#   speech lag swings 3.0-4.5s between identical runs there). 8: 20 pauses, 10: 16, 14: 13 but
#   4.92s; punctuation only: 10 and 4.77s. Committing later instead (holdback 2, min_growth 8)
#   costs 0.26-0.57s for +0.2 chrF and the same unit size.
BY_DIRECTION = {
    "en": dict(min_chars=15, write_min=25, max_s=120, holdback=1, idle_sec=1.5, speak_units=(4, 16), min_growth=0,
               speak_eager=(12, 1.0)),
    "zh": dict(min_chars=6, write_min=8, max_s=36, holdback=1, idle_sec=1.5, speak_units=(3, 12), min_growth=0,
               speak_eager=(3, 1.0)),
}
# R2T2 emits a partial per word; without a growth gate the MT saw one-word sources and
# printed dictionary alternatives ("采纳/采用"). Measured on R2T2 traces: zh judge 82.1 -> 90.0
# with min_growth 4 (+1.1s LAAL); en 10 keeps output whole (+0.5s LAAL). Not measured on the
# CPU models, whose partials already carry several words, so it applies only when opted in.
ASR_TUNING = {"r2t2": {"en": dict(min_growth=10), "zh": dict(min_growth=4)}}


def product(direction):
    cfg = dict(PRODUCT, **BY_DIRECTION[direction])
    for key, per_dir in ASR_TUNING.items():
        if key in os.environ.get("DRAGOMAN_ASR_DIR", ""):
            cfg.update(per_dir[direction])
    return cfg


def clone_ref(target_lang):
    """(audio_path, transcript) of the fixture voice reference for the target language."""
    wav = os.path.join(ASSETS, f"ref_{target_lang}.wav")
    with open(os.path.join(ASSETS, f"ref_{target_lang}.txt"), encoding="utf-8") as f:
        return wav, f.read().strip()


def clone_setup(ref_audio, ref_text, target_lang):
    """(ref_audio, ref_text) to hand the TTS. The transcript switches on in-context cloning,
    which sounds most like the speaker - when the reference is in the language being spoken.
    Across languages it is unsteady (real voice, zh reference -> en speech: worst segment 0.27,
    spread 0.09, against 0.51 / 0.03 for speaker-embedding-only cloning), so the transcript is
    dropped and only the speaker embedding is used."""
    if not ref_text:
        return ref_audio, None
    cjk = sum("一" <= c <= "鿿" for c in ref_text)
    ref_lang = "zh" if cjk > 0.3 * len(ref_text.replace(" ", "")) else "en"
    return ref_audio, (ref_text if ref_lang == target_lang else None)
