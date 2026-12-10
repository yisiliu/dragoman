"""The echo canceller in a simulated room: a decaying random impulse response, speech-like
signals (noise shaped into syllables). What a real loudspeaker and microphone add - a
non-linear path, clocks that drift - is not in here."""
import unittest

import numpy as np

from dragoman.aec import SR, Downsampler, EchoCanceller


def speechlike(seconds, seed, rate=4.0):
    """Band-limited noise switched on and off at a syllable rate."""
    rng = np.random.default_rng(seed)
    n = int(seconds * SR)
    x = rng.standard_normal(n)
    spec = np.fft.rfft(x)
    f = np.fft.rfftfreq(n, 1 / SR)
    spec *= (f > 150) * (f < 3800) / (1 + (f / 800) ** 2)
    x = np.fft.irfft(spec, n)
    env = np.clip(np.sin(2 * np.pi * rate * np.arange(n) / SR + rng.uniform(0, 6)), 0, None) ** 0.5
    x = x * env
    return (0.1 * x / np.abs(x).max()).astype(np.float32)


def room(seed=1, ms=80, gain=0.5):
    rng = np.random.default_rng(seed)
    n = int(ms / 1000 * SR)
    h = rng.standard_normal(n) * np.exp(-np.arange(n) / (n / 5))
    return gain * h / np.sqrt((h ** 2).sum())


def run(far, near, delay, chunk=1600, **kw):
    """Microphone = near + far through the room, `delay` samples late. -> (output, canceller, echo)."""
    echo = np.convolve(far, room())[:len(far)]
    echo = np.concatenate([np.zeros(delay), echo])[:len(far)].astype(np.float32)
    mic = near + echo
    aec, out = EchoCanceller(**kw), []
    for i in range(0, len(mic), chunk):
        aec.far(far[i:i + chunk])
        out.append(aec.near(mic[i:i + chunk]))
    return np.concatenate(out), aec, echo


def db(x):
    return 10 * np.log10(float((np.asarray(x, np.float64) ** 2).mean()) + 1e-20)


class DownsamplerTest(unittest.TestCase):
    def test_chunks_join_up_into_what_resampling_the_whole_gives(self):
        from scipy.signal import resample_poly
        x = np.sin(2 * np.pi * 440 * np.arange(24000) / 24000).astype(np.float32)
        down, got = Downsampler(), []
        for n in (2400, 1000, 3333, 7, 2400, 14860):
            got.append(down(x[:n]))
            x_rest = x[n:]
            x = x_rest
        got = np.concatenate(got)
        whole = resample_poly(np.sin(2 * np.pi * 440 * np.arange(24000) / 24000), 2, 3)
        self.assertGreater(len(got), 15000)              # all but the last 10 ms, which waits for what follows
        self.assertLess(np.abs(got[200:] - whole[200:len(got)]).max(), 1e-3)


class EchoCancellerTest(unittest.TestCase):
    def test_the_echo_of_the_far_end_alone_is_cancelled(self):
        far = speechlike(12, 1)
        out, aec, echo = run(far, np.zeros_like(far), delay=int(0.18 * SR))
        tail = slice(8 * SR, len(out))
        self.assertGreater(db(echo[tail]) - db(out[tail]), 15)
        self.assertGreater(aec.erle_db, 12)

    def test_the_bulk_delay_between_the_two_streams_is_found(self):
        far = speechlike(6, 2)
        for delay_sec in (0.05, 0.4):
            _, aec, _ = run(far, np.zeros_like(far), delay=int(delay_sec * SR))
            self.assertLess(abs(aec.delay - int(delay_sec * SR)), 0.01 * SR, delay_sec)

    def test_while_both_talk_the_echo_goes_and_the_speaker_stays(self):
        far, near = speechlike(30, 3), speechlike(30, 4, rate=3.1)   # the echo is 9 dB under the speaker
        out, aec, echo = run(far, near, delay=int(0.18 * SR))
        lag = len(near) - len(out)                       # the canceller holds back under one block
        tail = slice(20 * SR, len(out))
        got = out[tail]
        want = near[:len(out)][tail]                     # block-aligned chunks: no lag inside the output
        residual = got - want
        self.assertLess(lag, 256)
        self.assertGreater(db(echo[:len(out)][tail]) - db(residual), 6)    # measured 8.5 dB; a fixed step gave 0
        self.assertLess(abs(db(got) - db(want)), 1.0)                      # and the speaker is not attenuated

    def test_with_nothing_playing_the_microphone_passes_untouched(self):
        near = speechlike(3, 5)
        out, _, _ = run(np.zeros_like(near), near, delay=0)
        self.assertTrue(np.array_equal(out, near[:len(out)]))

    def test_any_chunk_size_gives_the_same_number_of_samples_minus_under_a_block(self):
        far = speechlike(3, 6)
        out, _, _ = run(far, np.zeros_like(far), delay=800, chunk=1234)
        self.assertLess(len(far) - len(out), 256)


if __name__ == "__main__":
    unittest.main()
