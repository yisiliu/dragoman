"""Who is talking: an online speaker tracker for picking the interpretation's voice.
No model in here: the speaker-embedding function is handed in (CAM++ in production)."""
import numpy as np

FEMALE_ABOVE_HZ = 165.0
# A sentence starts high and falls: on its first second men read 131-141 Hz (median; p95 178) against
# 111-131 (p95 133-160) over 2.5 s. Boundary that splits FLEURS best (100 speakers per language,
# en / zh right): 0.75 s of speech 185 Hz 98 / 96 (165 Hz: 94 / 89); 1 s 96 / 98; 2.5 s 165 Hz 100 / 99.
FEMALE_ABOVE_HZ_ONSET = 185.0
ONSET_SEC = 1.5
GENDER_MIN_SEC = 0.75   # half a second: 93 / 92 at best


def _frames(pcm, sr, win=0.04, hop=0.02):
    n, h = int(win * sr), int(hop * sr)
    if len(pcm) < n:
        return np.zeros((0, n), np.float32)
    idx = np.arange(0, len(pcm) - n + 1, h)[:, None] + np.arange(n)[None, :]
    return pcm[idx]


def voiced(pcm, sr, floor=1e-4):
    """`pcm` without its pauses: 20 ms frames quieter than a tenth of the loudest one, or within
    1.5x of the background (the quietest tenth). The level is relative because recordings differ
    by 40 dB (FLEURS peaks at 0.004 RMS, a web video at 0.2). The background term is for noise
    and music under the speech: without it noise 10 dB below the voice passed as speech and the
    gender after 1 s of FLEURS speech was right for 64/100 en, 38/100 zh; with it 95 / 97
    (clean 96 / 98 either way; music 5 dB below, 2.5 s: 91 / 98 -> 96 / 100)."""
    n = int(0.02 * sr)
    f = pcm[:len(pcm) // n * n].reshape(-1, n)
    if not len(f):
        return pcm[:0]
    rms = np.sqrt((f * f).mean(axis=1))
    # capped at half the loudest: a clip that is speech throughout has no background to measure
    return f[rms > max(floor, 0.1 * rms.max(), min(1.5 * np.percentile(rms, 10), 0.5 * rms.max()))].ravel()


def gender_of(speech, sr):
    """"f" / "m" from the pitch of `speech` (pauses already removed), None when there is too little."""
    if len(speech) < GENDER_MIN_SEC * sr:
        return None
    f0 = pitch_hz(speech, sr)
    if f0 is None:
        return None
    return "f" if f0 >= (FEMALE_ABOVE_HZ if len(speech) >= ONSET_SEC * sr else FEMALE_ABOVE_HZ_ONSET) else "m"


def pitch_hz(pcm, sr, lo=70.0, hi=400.0, clarity=0.5):
    """Median fundamental of the voiced frames (autocorrelation), None if there are none."""
    f = _frames(pcm, sr)
    if not len(f):
        return None
    f = f - f.mean(axis=1, keepdims=True)
    spec = np.fft.rfft(f, 2 * f.shape[1], axis=1)
    ac = np.fft.irfft(spec * np.conj(spec), axis=1)[:, :f.shape[1]]
    a, b = int(sr / hi), int(sr / lo)
    energy = ac[:, 0]
    # normalise for the shrinking overlap, or short lags always win
    norm = ac[:, a:b] / (energy[:, None] * (1 - np.arange(a, b) / f.shape[1]) + 1e-9)
    peak = norm.max(axis=1)
    ok = (peak > clarity) & (energy > max(1e-9, 0.02 * energy.max()))
    if ok.sum() < 5:
        return None
    hz = []
    for row, top in zip(norm[ok], peak[ok]):
        # the first hump nearly as high as the best one is the period; later ones are its multiples
        good = row >= 0.9 * top
        start = int(np.argmax(good))
        end = start + int(np.argmin(good[start:])) if not good[start:].all() else len(row)
        at = start + int(np.argmax(row[start:end]))
        if at > 0:   # a maximum at the shortest lag is a slope, not a period
            hz.append(sr / (a + at))
    return float(np.median(hz)) if len(hz) >= 5 else None


class Speaker:
    def __init__(self, index):
        self.index = index
        self.gender = None
        self.pitches = []     # of the first clips: the gender is their median, then it is settled
        self.sum = None       # sum of unit-length embeddings
        self.clips = []

    def audio(self):
        return np.concatenate(self.clips) if self.clips else np.zeros(0, np.float32)


class SpeakerTracker:
    """assign(clip) -> the Speaker talking in it. Cosine to a speaker's mean embedding:
    >= `same` is that speaker, < `other` is not. The current speaker keeps talking unless the
    clip is clearly someone else (a wrong switch changes the voice in mid-sentence, a late one
    costs a phrase); then it goes to the known speaker it resembles most, and only a voice
    unlike everybody (all < `other`) is a new speaker. Less than `min_sec` of speech decides
    nothing. CAM++ on 2.5 s of FLEURS speech: same speaker 0.56-0.85 (p5-p95), speakers of
    opposite gender -0.05-0.21."""

    def __init__(self, embed, sr, same, other, min_sec=1.5, use_sec=2.5, max_speakers=8, keep_sec=12.0):
        self.embed, self.sr, self.use = embed, sr, int(use_sec * sr)
        self.same, self.other, self.min_sec = same, other, min_sec
        self.max_speakers, self.keep = max_speakers, int(keep_sec * sr)
        self.speakers = []
        self.current = None

    def assign(self, pcm):
        # the newest 2.5 s of actual speech: enough for the pitch to tell the gender (FLEURS, 100
        # speakers per language: 100/100 en, 99/100 zh; 1.5 s: 99 / 96), short enough to follow a change
        speech = voiced(pcm, self.sr)[-self.use:]
        if len(speech) < self.min_sec * self.sr:
            return self.current or self._new()
        e = np.asarray(self.embed(speech), np.float32)
        e = e / (np.linalg.norm(e) + 1e-9)
        sims = {s.index: float(e @ s.sum / np.linalg.norm(s.sum)) for s in self.speakers if s.sum is not None}
        best = max(sims, key=sims.get, default=None)
        now = sims.get(self.current.index) if self.current else None
        if best is None:                                  # the first speech heard
            who = self.current or self._new()
        elif now is not None and now >= self.same:
            who = self.current
        elif sims[best] >= self.same:
            who = self.speakers[best]
        elif now is not None and now >= self.other:
            return self.current                           # could still be them
        elif sims[best] >= self.other or len(self.speakers) >= self.max_speakers:
            self.current = self.speakers[best]            # resembles them: their voice, but do not
            return self.current                           # let a doubtful clip shift their mean
        else:
            who = self._new()
        who.sum = e if who.sum is None else who.sum + e
        if len(who.pitches) < 3:
            # not from the first clip alone: a new speaker's first clip often still holds the
            # end of the previous one (a man was cast as a woman for 81 units that way)
            f0 = pitch_hz(speech, self.sr)
            if f0 is not None:
                who.pitches.append(f0)
                who.gender = "f" if np.median(who.pitches) >= FEMALE_ABOVE_HZ else "m"
        if sum(map(len, who.clips)) < self.keep:
            who.clips.append(speech)
        self.current = who
        return who

    def _new(self):
        self.speakers.append(Speaker(len(self.speakers)))
        self.current = self.speakers[-1]
        return self.current
