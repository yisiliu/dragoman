"""Acoustic echo cancellation for the live path: take the interpretation that is being played
out of the microphone signal, so that a loudspeaker near the microphone is not interpreted again.

EXPERIMENTAL. Verified in simulation only (tests/test_aec.py, bench/aecbench.py: a synthetic
room, the recognizer fed the cleaned signal); never on a real loudspeaker and microphone, whose
clocks drift apart and whose path is not linear. Headphones remain the supported set-up.

    aec = EchoCanceller()
    aec.far(pcm16k)            # what was just handed to the loudspeaker, every sample of it
    clean = aec.near(mic16k)   # the microphone, minus its echo

The two streams are aligned by counting samples, not by the wall clock (the callbacks arrive in
bursts). Their counters start at different moments and the devices add latency, so the bulk
delay is unknown: it is found by cross-correlation (GCC-PHAT) and found again when cancellation
stops working. Around it, a partitioned frequency-domain adaptive filter (MDF, Soo & Pang 1990)
models the room.

An interpreter talks while the speaker talks: double-talk is the normal case here, and it is
what ruins a filter adapted at a fixed rate (with the speaker 9 dB over the echo, a step of 0.4
cancelled nothing at all in simulation, and a step small enough to be safe takes minutes).
So the step is set per frequency bin from an estimate of how much of the error still is echo
(Valin, "On adjusting the learning rate in frequency domain echo cancellation with
double-talk", 2007): large when the error is echo, close to zero when it is the speaker.
And there are two filters (Ochiai et al. 1977): a background one that always adapts, and a
foreground one that makes the output and only takes over the background's coefficients when
those have cancelled more for a while.

Measured with bench/aecbench.py (2026-12-11, one run): 30 FLEURS English utterances as the
speaker, a Chinese stream as the interpretation coming back through a synthetic 80 ms room.
Word error rate of the live recognizer, 16.7% on the speaker alone:

    echo vs speaker   microphone   after cancellation
        +10 dB           73.8%          22.5%
          0 dB           65.0%          20.8%
        -10 dB           55.4%          17.9%

12-13 dB of the echo's energy goes over the whole stream, 19-30 dB once converged (10 s in).
On stationary noise shaped like speech (tests/test_aec.py) with both talking all the time it is
much slower: echo 9 dB under the speaker, 10 dB removed after 20 s; 18 dB under, nothing (the
foreground never takes over: by design it would rather do nothing than guess).

What went wrong on the way, so it is not tried again: a fixed step (nothing cancelled in
double-talk); normalising by the smoothed far power alone (diverges at every onset after a
pause); searching the delay again whenever the output was not quieter than the microphone
(always the case while the speaker talks; locks onto false peaks); a quick take-over rule
(6 blocks, no minimum gain: 3 dB instead of 19 dB at one echo level, 30 dB at the next).
"""
import threading

import numpy as np
from scipy.signal import resample_poly

SR = 16000


class Downsampler:
    """24 kHz -> 16 kHz in chunks that join up: each chunk is resampled with 10 ms of its
    neighbours on both sides, so the last 10 ms wait for the next chunk (the delay search absorbs it)."""
    CTX = 240

    def __init__(self):
        self.buf = np.zeros(self.CTX, np.float32)   # the last CTX samples emitted, then what is waiting

    def __call__(self, pcm24k):
        self.buf = np.concatenate([self.buf, np.asarray(pcm24k, np.float32).ravel()])
        n = (len(self.buf) - 2 * self.CTX) // 3 * 3   # whole 3-sample groups that have context on both sides
        if n <= 0:
            return np.zeros(0, np.float32)
        y = resample_poly(self.buf[:n + 2 * self.CTX], 2, 3)
        self.buf = self.buf[n:]
        lo = self.CTX * 2 // 3
        return y[lo:lo + n * 2 // 3].astype(np.float32)


class EchoCanceller:
    def __init__(self, block=256, tail_sec=0.256, mu=0.5, search_sec=1.0, margin_sec=0.02, smooth=0.97, gain=0.3, avg=0.85, rel=0.05,
                 hold=24):
        self.B = block
        self.K = max(1, int(round(tail_sec * SR / block)))     # partitions: the echo tail the filter covers
        self.mu, self.smooth, self.gain, self.hold, self.avg, self.rel = mu, smooth, gain, hold, avg, rel
        self.search = int(search_sec * SR)                       # bulk delays looked for: -search .. +search
        self.margin = int(margin_sec * SR)                       # the filter starts this much before the found delay
        nf = block + 1
        self.Wf = np.zeros((self.K, nf), np.complex128)          # foreground: makes the output
        self.Wb = np.zeros((self.K, nf), np.complex128)          # background: always adapting
        self.X = np.zeros((self.K, nf), np.complex128)           # spectra of the last K far blocks
        self.P = self.Pavg = np.full(nf, 1e-12)                  # far power per bin over the filter's window
        self.Pmax = 1e-12                                        # its largest mean so far: levels are relative to it
        self.prev_far = np.zeros(block)
        self.far_buf = np.zeros(0)       # far samples not yet dropped; far_buf[0] is far sample number far_base
        self.far_base = 0
        self.far_n = 0                   # far samples received
        self.near_pending = np.zeros(0)
        self.near_n = 0                  # near samples processed
        self.near_got = 0                # near samples received (hist_near ends here)
        self.delay = None                # near index - far index of the echo's start, once found
        self.hist_near = np.zeros(0)     # recent near samples, for the delay search
        self.ef = self.eb = 1e-9         # smoothed residual energies of the two filters
        self.yb = 1e-9                   # smoothed energy of the background's echo estimate
        # learning-rate control: how much of the echo leaks into the error, from how the two powers move together
        self.Ey_avg, self.Yy_avg = np.zeros(nf), np.zeros(nf)
        self.Pey, self.Pyy = 1.0, 1.0
        self.rate = np.zeros(nf)
        self.Se, self.Sy = np.full(nf, 1e-12), np.zeros(nf)
        self.adapted, self.sum_adapt = False, 0.0
        self.better = 0
        self.erle_db = 0.0               # smoothed: how much quieter the output is than the microphone while the far end plays
        self._mic_e = self._out_e = 1e-9
        self._since, self._candidate = 0, None
        self._lock = threading.Lock()    # far() comes from the playback callback, near() from the microphone's

    # ---- inputs ----
    def far(self, pcm):
        with self._lock:
            self._far(pcm)

    def near(self, pcm):
        """-> about the same number of samples (whole blocks; the rest comes with the next call),
        echo removed; the input itself until a delay is known."""
        with self._lock:
            return self._near(pcm)

    def _far(self, pcm):
        pcm = np.asarray(pcm, np.float64).ravel()
        self.far_buf = np.concatenate([self.far_buf, pcm])
        self.far_n += len(pcm)
        keep = 2 * self.search + 4 * SR   # enough for the search window and the filter
        if len(self.far_buf) > keep + SR:
            drop = len(self.far_buf) - keep
            self.far_buf = self.far_buf[drop:]
            self.far_base += drop

    def _near(self, pcm):
        pcm = np.asarray(pcm, np.float32).ravel()
        self.near_pending = np.concatenate([self.near_pending, pcm.astype(np.float64)])
        self.hist_near = np.concatenate([self.hist_near, pcm.astype(np.float64)])[-(self.search + 2 * SR):]
        self.near_got += len(pcm)
        out = []
        while len(self.near_pending) >= self.B:
            d, self.near_pending = self.near_pending[:self.B], self.near_pending[self.B:]
            out.append(self._block(d))
            self.near_n += self.B
        # whole blocks only: the remainder goes out with the next call, so the stream keeps its length
        # except for a constant lag of under one block (16 ms)
        return np.concatenate(out).astype(np.float32) if out else np.zeros(0, np.float32)

    # ---- internals ----
    def _far_at(self, start):
        """Far samples [start, start + B); zeros where there are none (yet, or any more)."""
        out = np.zeros(self.B)
        a = start - self.far_base
        lo, hi = max(0, a), min(len(self.far_buf), a + self.B)
        if hi > lo:
            out[lo - a:hi - a] = self.far_buf[lo:hi]
        return out

    def _find_delay(self):
        """GCC-PHAT between the recent microphone signal and the far signal around it."""
        n = min(len(self.hist_near), 2 * SR)
        if n < SR:
            return None
        near = self.hist_near[-n:]
        near_start = self.near_got - n              # index of near[0]
        far_start = near_start - self.search
        a = far_start - self.far_base
        span = n + 2 * self.search
        far = np.zeros(span)
        lo, hi = max(0, a), min(len(self.far_buf), a + span)
        if hi <= lo:
            return None
        far[lo - a:hi - a] = self.far_buf[lo:hi]
        if (far ** 2).mean() < 1e-7:                # nothing was playing: nothing to align to
            return None
        size = 1 << int(np.ceil(np.log2(span + n)))
        F, N = np.fft.rfft(far, size), np.fft.rfft(near, size)
        cross = F * np.conj(N)                      # peaks at the lag where far[lag + i] = near[i]
        freq = np.fft.rfftfreq(size, 1 / SR)
        # whitened (PHAT), but only where speech has energy: whitening an empty bin is pure noise
        cross = np.where((freq > 200) & (freq < 3600), cross / (np.abs(cross) + 1e-3 * np.abs(cross).max()), 0)
        cc = np.fft.irfft(cross, size)
        lags = np.concatenate([cc[:span - n + 1]])  # near[0] aligned with far[lag]
        peak = int(np.argmax(np.abs(lags)))
        if np.abs(lags[peak]) < 6 * np.abs(lags).std():   # no clear peak: the echo is not there or too weak
            return None
        return self.search - peak                   # near index - far index

    def _rate(self, E, Y, x, sey):
        """Step size per bin for this block (Valin 2007, as in Speex's mdf.c)."""
        Pe, Py = np.abs(E) ** 2, np.abs(Y) ** 2
        # sxx and sey carry a factor 2 against see and syy (a half-spectrum sum is B x the time-domain
        # energy): twice Valin's start-up rate and correlation floor. Tuned as it is; on one scale the
        # loud-echo case got worse (aecbench en, 30 utterances, +10 dB: WER 22.5% -> 25.8%; 0 and
        # -10 dB within 0.3), so it stays.
        see, syy, sxx = Pe.sum() + 1e-12, Py.sum() + 1e-12, 2 * self.B * float((x ** 2).sum()) + 1e-12
        ss = 0.35 / self.K
        Eh, Yh = Pe - self.Ey_avg, Py - self.Yy_avg
        self.Ey_avg += ss * Eh
        self.Yy_avg += ss * Yh
        beta0 = 2.0 * self.B / SR
        alpha = min(beta0 * syy / see, beta0 / 4)
        self.Pey = (1 - alpha) * self.Pey + alpha * float((Eh * Yh).sum())
        self.Pyy = (1 - alpha) * self.Pyy + alpha * float((Yh * Yh).sum())
        self.Pyy = max(self.Pyy, 1e-12)
        self.Pey = min(max(self.Pey, 0.005 * self.Pyy), self.Pyy)
        leak = self.Pey / self.Pyy                     # share of the echo still in the error
        if not self.adapted:
            self.sum_adapt += min(0.25 * sxx / see, 0.25)
            self.adapted = self.sum_adapt > self.K and leak > 0.03
            return min(0.25 * sxx / see, 0.25)         # a cautious fixed rate until the estimate can be trusted
        # powers smoothed over ~0.1 s before the ratio: the ratio of two single-block periodograms
        # is wild (its mean came out at 0.25 where leak x echo / error was 0.02)
        self.Se = self.avg * self.Se + (1 - self.avg) * Pe
        self.Sy = self.avg * self.Sy + (1 - self.avg) * Py
        # Over all bins: at least the squared correlation between the error and the echo estimate.
        # While the filter underestimates the echo, what is left of it in the error looks like the
        # estimate, and that is the moment to move fast; leak x estimate alone starts from nothing
        # and stays there (an empty filter has an empty estimate: on real speech, 70 s of no change).
        rer = min(max(3 * leak * syy / see, sey * sey / (see * syy)), self.mu)
        per_bin = np.minimum(leak * self.Sy / (self.Se + 1e-12), self.mu)
        self.rate = 0.7 * per_bin + 0.3 * rer
        return self.rate

    def _block(self, d):
        # Look for the delay every 0.25 s until there is one, then every 2 s in case it moved.
        # A new value is taken only when two searches in a row agree on it and the filter cannot
        # reach it from where it is. (It used to be searched again whenever the output was not
        # quieter than the microphone - which is all the time while the speaker talks: on real
        # speech it then locked onto a false peak and threw 13 dB of cancellation away.)
        self._since += 1
        if self._since >= (16 if self.delay is None else 125):
            self._since = 0
            found = self._find_delay()
            agrees = found is not None and self._candidate is not None and abs(found - self._candidate) <= 32
            self._candidate = found
            if agrees and (self.delay is None or abs(found - self.delay) > self.margin):
                self.delay = found
                self.Wf[:], self.Wb[:], self.X[:] = 0, 0, 0
                self.adapted, self.sum_adapt, self.rate[:] = False, 0.0, 0
                self.prev_far[:] = 0
        if self.delay is None:
            return d
        x = self._far_at(self.near_n - self.delay + self.margin)   # start a little early: the found delay is the peak, not the onset
        Xn = np.fft.rfft(np.concatenate([self.prev_far, x]))
        self.prev_far = x
        self.X = np.roll(self.X, 1, axis=0)
        self.X[0] = Xn
        # normalise by the power that is in the filter's window now, or its recent average if that
        # is larger: the average alone lags behind an onset after a pause, the step explodes and the
        # background filter diverges (real speech: its error 30x the microphone's within 2 s)
        now = (np.abs(self.X) ** 2).sum(axis=0)
        self.Pavg = 0.9 * self.Pavg + 0.1 * now
        self.P = np.maximum(now, self.Pavg)
        self.Pmax = max(self.Pmax, float(self.P.mean()))
        yf = np.fft.irfft((self.Wf * self.X).sum(axis=0))[self.B:]
        yb = np.fft.irfft((self.Wb * self.X).sum(axis=0))[self.B:]
        e_f, e_b = d - yf, d - yb
        far_active = (x ** 2).mean() > 1e-7
        if far_active:
            E = np.fft.rfft(np.concatenate([np.zeros(self.B), e_b]))
            self.Wb += self._rate(E, np.fft.rfft(np.concatenate([np.zeros(self.B), yb])), x, 2 * self.B * float(e_b @ yb)) * np.conj(self.X) * E / (self.P + 1e-3 * self.Pmax)
            k = (self.near_n // self.B) % self.K          # keep the filter causal, one partition a block
            w = np.fft.irfft(self.Wb[k])
            w[self.B:] = 0
            self.Wb[k] = np.fft.rfft(w)
            a = self.smooth
            self.ef = a * self.ef + (1 - a) * (e_f ** 2).mean()
            self.eb = a * self.eb + (1 - a) * (e_b ** 2).mean()
            self.yb = a * self.yb + (1 - a) * ((yb - yf) ** 2).mean()
            # The background has to beat the foreground by a share of what the two disagree about,
            # not by a share of the whole residual: while the speaker talks the residual is mostly
            # the speaker, and a 20%-of-everything rule never fired (echo 9 dB under the speech).
            self.better = self.better + 1 if self.ef - self.eb > max(self.gain * self.yb, self.rel * self.ef) else 0
            if self.better >= self.hold:                  # doing better for a while: the foreground takes over
                self.Wf[:] = self.Wb
                self.ef, self.yb, self.better = self.eb, 1e-9, 0
            elif self.eb > 2 * self.ef:                   # it is adding sound, not removing it: start again from the good one
                self.Wb[:] = self.Wf
                self.eb, self.yb = self.ef, 1e-9
            self._mic_e = 0.98 * self._mic_e + 0.02 * (d ** 2).mean()
            self._out_e = 0.98 * self._out_e + 0.02 * (e_f ** 2).mean()
            self.erle_db = 10 * np.log10(self._mic_e / self._out_e)
        return e_f
