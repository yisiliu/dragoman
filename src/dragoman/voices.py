"""Which voice says each unit: the source speaker is tracked (dragoman/speakers.py) and given
a voice of the same gender from a pool of synthetic references, or - `mode="speaker"` -
the speaker's own voice once enough of it has been heard."""
import os
import time

import numpy as np

from dragoman.config import ASSETS, MODELS

WINDOW_SEC = 4.0   # source audio handed to the tracker for each unit; it uses the last 2.5 s of speech in it
SAME, OTHER = 0.45, 0.25


def embedder():
    """CAM++ zh-en speaker embeddings on the CPU (sherpa-onnx): clip of 16 kHz speech -> vector."""
    import sherpa_onnx
    ex = sherpa_onnx.SpeakerEmbeddingExtractor(
        sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=f"{MODELS}/spk/campplus_zh_en.onnx", num_threads=2))

    def embed(pcm):
        s = ex.create_stream()
        s.accept_waveform(16000, pcm)
        s.input_finished()
        return ex.compute(s)
    return embed


# Qwen3-TTS CustomVoice presets, by gender; a speaker gets the next one of their gender.
# References: assets/voices/<name>.<lang>.wav (make_voices.py).
POOL = {"f": ["vivian", "serena"], "m": ["ryan", "aiden"]}
OWN_VOICE_SEC = 5.0   # mode "speaker": speech to collect before cloning the speaker
# A unit due before the speaker's gender can be told waits for up to this much more source
# audio. Without it the first unit of a stream fell back on a male voice: due 2 s in, the
# gender was right for 47/97 FLEURS speakers en, 67/98 zh.
HOLD_SEC = 1.0


# A clone speaks at its reference's pace, and how fast that comes out differs by voice: cloned
# from the pool, English ran at 3.05-3.19 words a second against 3.45 for the fixture voice
# (zh->en speech lag 5.3 s against 4.5). make_voices.py measures each voice as cloned
# (assets/voices/pace.json); slower ones are time-stretched to these paces as they are spoken.
TALKING_PACE = {"en": 3.45, "zh": 4.6, "es": 3.45}   # target tokens (latency.tokens) per second; es: English's
MAX_PACE_TEMPO = 1.2


def pace_tempo(measured, lang):
    if not measured:
        return 1.0
    return min(MAX_PACE_TEMPO, max(1.0, TALKING_PACE[lang] / measured))


_pace = None


def pool_ref(name, lang):
    """(audio path, transcript, tempo) of a pool voice speaking `lang`."""
    global _pace
    base = os.path.join(ASSETS, "voices", f"{name}.{lang}")
    if _pace is None:
        import json
        path = os.path.join(ASSETS, "voices", "pace.json")
        _pace = {}
        if os.path.exists(path):
            with open(path) as f:
                _pace = json.load(f)
    with open(base + ".txt", encoding="utf-8") as f:
        return base + ".wav", f.read().strip(), pace_tempo(_pace.get(f"{name}.{lang}"), lang)


class VoiceCaster:
    """feed() it the source audio as it arrives (any thread); voice() names the voice for the
    unit about to be spoken: (audio path, transcript or None[, tempo]), judged on the newest WINDOW_SEC
    seconds. It blocks for up to HOLD_SEC of source audio, once per speaker, while there is
    too little of them to tell the gender."""

    def __init__(self, lang, mode="pool", embed=None, sr=16000):
        from dragoman.speakers import SpeakerTracker
        self.lang, self.mode, self.sr = lang, mode, sr
        self.tracker = SpeakerTracker(embed or embedder(), sr, same=SAME, other=OTHER)
        self.recent = np.zeros(0, np.float32)
        self.fed = 0          # samples: the source clock
        self.held = set()     # speakers already waited for
        self.cast = {}    # speaker index -> (gender, pool voice name)
        self.own = {}     # speaker index -> wav of their own voice
        self._tmp = None  # folder holding those clips; close() removes it

    def _clip_dir(self):
        if self._tmp is None:
            import tempfile
            self._tmp = tempfile.TemporaryDirectory(prefix="dragoman-voice-")
        return self._tmp.name

    def close(self):
        """Delete the clips of the speakers' voices. Call it after the TTS has finished: it
        reads them for every unit."""
        if self._tmp is not None:
            self._tmp.cleanup()
            self._tmp = None
        self.own = {}

    def feed(self, pcm):
        self.recent = np.concatenate([self.recent, pcm])[-int(WINDOW_SEC * self.sr):]
        self.fed += len(pcm)

    def voice(self, wait=time.sleep):
        from dragoman.speakers import FEMALE_ABOVE_HZ_ONSET, gender_of, pitch_hz, voiced
        who = self.tracker.assign(self.recent)
        early = None   # the tracker wants 1.5 s of a speaker; the pitch can tell sooner
        if who.gender is None:
            early = gender_of(voiced(self.recent, self.sr), self.sr)
        if who.gender is None and early is None and who.index not in self.held:
            self.held.add(who.index)
            asked, polls = self.fed, 0
            # the cap on polls is for a stream that stopped: the source clock stands still then
            while who.gender is None and early is None and self.fed - asked < HOLD_SEC * self.sr \
                    and polls < 3 * HOLD_SEC / 0.05:
                wait(0.05)
                polls += 1
                who = self.tracker.assign(self.recent)
                early = gender_of(voiced(self.recent, self.sr), self.sr)
        if self.mode == "speaker":
            if who.index not in self.own and len(who.audio()) >= OWN_VOICE_SEC * self.sr:
                import soundfile as sf
                path = os.path.join(self._clip_dir(), f"speaker{who.index}.wav")
                sf.write(path, who.audio(), self.sr, subtype="PCM_16")
                self.own[who.index] = path
            if who.index in self.own:
                return self.own[who.index], None   # no transcript: speaker-embedding cloning, any language
        gender = who.gender or early
        if gender is None:   # waited and still under 0.75 s of speech: go by what there is
            f0 = pitch_hz(voiced(self.recent, self.sr), self.sr)
            gender = "f" if f0 is not None and f0 >= FEMALE_ABOVE_HZ_ONSET else "m"
        if self.cast.get(who.index, (None,))[0] != gender:
            taken = sum(g == gender for i, (g, _) in self.cast.items() if i != who.index)
            self.cast[who.index] = (gender, POOL[gender][taken % len(POOL[gender])])
        return pool_ref(self.cast[who.index][1], self.lang)
