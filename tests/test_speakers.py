import unittest

import numpy as np

from dragoman.speakers import SpeakerTracker, gender_of, pitch_hz, voiced

SR = 16000


def tone(hz, sec=1.0, amp=0.3):
    t = np.arange(int(sec * SR)) / SR
    # a few harmonics, like a voice: the pitch is the fundamental, not the strongest partial
    return (amp * (np.sin(2 * np.pi * hz * t) + 0.6 * np.sin(4 * np.pi * hz * t) + 0.3 * np.sin(6 * np.pi * hz * t))).astype(np.float32)


class PitchTest(unittest.TestCase):
    def test_a_low_and_a_high_voice(self):
        self.assertAlmostEqual(pitch_hz(tone(110), SR), 110, delta=3)
        self.assertAlmostEqual(pitch_hz(tone(220), SR), 220, delta=5)

    def test_silence_and_noise_have_no_pitch(self):
        self.assertIsNone(pitch_hz(np.zeros(SR, np.float32), SR))
        self.assertIsNone(pitch_hz(np.random.default_rng(0).normal(0, 0.1, SR).astype(np.float32), SR))

    def test_voiced_drops_the_pauses(self):
        x = np.concatenate([tone(120, 0.5), np.zeros(SR, np.float32), tone(120, 0.5)])
        self.assertAlmostEqual(len(voiced(x, SR)) / SR, 1.0, delta=0.1)


    def test_voiced_drops_pauses_filled_with_background_noise(self):
        x = np.concatenate([tone(120, 0.5), np.zeros(SR, np.float32), tone(120, 0.5)])
        x = x + np.random.default_rng(0).normal(0, 0.1, len(x)).astype(np.float32)   # 10 dB under the voice
        self.assertAlmostEqual(len(voiced(x, SR)) / SR, 1.0, delta=0.1)


class GenderTest(unittest.TestCase):
    def test_by_pitch(self):
        self.assertEqual(gender_of(tone(120, 2.0), SR), "m")
        self.assertEqual(gender_of(tone(220, 2.0), SR), "f")

    def test_a_sentence_starts_high_so_a_short_clip_needs_a_higher_pitch_to_be_a_woman(self):
        self.assertEqual(gender_of(tone(175, 1.0), SR), "m")
        self.assertEqual(gender_of(tone(175, 2.0), SR), "f")

    def test_undecided_on_too_little_speech_or_none(self):
        self.assertIsNone(gender_of(tone(220, 0.5), SR))
        self.assertIsNone(gender_of(np.random.default_rng(0).normal(0, 0.1, 2 * SR).astype(np.float32), SR))


class Embedder:
    """Stand-in for the speaker model: the first sample of a clip says who is talking."""
    VOICES = {1: [1, 0, 0], 2: [0, 1, 0], 3: [0.5, 0.5, 0.707], 4: [0, 0, 1],   # 3: 0.5 to both 1 and 2
              5: [0.45, 0, 0.893]}                    # 5: 0.45 to 1, nothing like 2

    def __call__(self, pcm):
        return np.array(self.VOICES[int(pcm[0])], np.float32)


def clip(who, sec=2.0):
    x = tone(120 if who != 2 else 220, sec)
    x[0] = who
    return x


class SpeakerTrackerTest(unittest.TestCase):
    def tracker(self):
        return SpeakerTracker(Embedder(), SR, same=0.6, other=0.3, min_sec=1.0)

    def test_the_first_voice_is_speaker_zero_and_stays_so(self):
        t = self.tracker()
        self.assertEqual([t.assign(clip(1)).index, t.assign(clip(1)).index], [0, 0])

    def test_a_clearly_different_voice_is_a_new_speaker_and_a_returning_one_is_recognized(self):
        t = self.tracker()
        self.assertEqual([t.assign(clip(w)).index for w in (1, 2, 1, 4, 2)], [0, 1, 0, 2, 1])

    def test_an_in_between_voice_changes_nothing(self):
        t = self.tracker()
        t.assign(clip(1))
        t.assign(clip(2))
        self.assertEqual(t.assign(clip(3)).index, 1)   # like neither enough, unlike neither enough: keep talking

    def test_a_voice_that_is_clearly_not_the_current_one_goes_to_whoever_it_resembles(self):
        t = self.tracker()
        t.assign(clip(1))
        t.assign(clip(2))
        self.assertEqual(t.assign(clip(5)).index, 0)   # not speaker 1 for sure; 0.45 to speaker 0, too close for a new one
        self.assertEqual(len(t.speakers), 2)

    def test_too_little_speech_changes_nothing(self):
        t = self.tracker()
        t.assign(clip(1))
        self.assertEqual(t.assign(clip(2, sec=0.5)).index, 0)

    def test_nothing_heard_yet_is_still_a_speaker(self):
        self.assertEqual(self.tracker().assign(np.zeros(SR, np.float32)).index, 0)

    def test_gender_comes_from_the_pitch_at_first_hearing(self):
        t = self.tracker()
        self.assertEqual([t.assign(clip(1)).gender, t.assign(clip(2)).gender], ["m", "f"])

    def test_a_first_impression_of_the_gender_is_corrected_by_what_follows_then_settles(self):
        t = self.tracker()
        high = clip(1)
        high[1:] = tone(230, 2.0)[1:]             # a clip that caught the tail of a woman talking
        self.assertEqual(t.assign(high).gender, "f")
        t.assign(clip(1))
        self.assertEqual(t.assign(clip(1)).gender, "m")
        for _ in range(4):
            t.assign(high)
        self.assertEqual(t.assign(high).gender, "m")   # settled after three clips: the voice no longer changes

    def test_a_speaker_collects_their_own_audio(self):
        t = self.tracker()
        t.assign(clip(1, 2.0))
        t.assign(clip(2, 2.0))
        s = t.assign(clip(1, 1.5))
        self.assertAlmostEqual(len(s.audio()) / SR, 3.5, delta=0.2)


if __name__ == "__main__":
    unittest.main()
