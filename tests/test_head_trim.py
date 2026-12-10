import unittest

import numpy as np

from dragoman.tts_worker import HeadTrim

SR = 24000


def speech(sec, amp=0.3):
    return (amp * np.sin(2 * np.pi * 200 * np.arange(int(sec * SR)) / SR)).astype(np.float32)


def silence(sec):
    return np.zeros(int(sec * SR), np.float32)


class HeadTrimTest(unittest.TestCase):
    def test_leading_silence_is_dropped_but_a_short_run_up_is_kept(self):
        h = HeadTrim(SR, keep=0.05)
        out = h.feed(np.concatenate([silence(0.6), speech(0.4)]))
        self.assertAlmostEqual(len(out) / SR, 0.45, delta=0.011)

    def test_a_silent_first_chunk_yields_nothing_and_the_run_up_spans_chunks(self):
        h = HeadTrim(SR, keep=0.05)
        self.assertEqual(len(h.feed(silence(0.48))), 0)
        out = h.feed(np.concatenate([silence(0.02), speech(0.46)]))
        self.assertAlmostEqual(len(out) / SR, 0.51, delta=0.011)   # 0.05 run-up: 0.03 from the chunk before

    def test_once_speech_has_started_everything_passes_including_pauses(self):
        h = HeadTrim(SR)
        h.feed(speech(0.2))
        pause = silence(0.3)
        self.assertEqual(len(h.feed(pause)), len(pause))

    def test_audio_that_starts_at_once_is_untouched(self):
        x = speech(0.3)
        np.testing.assert_array_equal(HeadTrim(SR).feed(x), x)




class LeadInTest(unittest.TestCase):
    """After the head trim a unit opens with ~0.1s of speech and the next streamed chunk is
    not there yet: 0.1s of voice, a hole, then the rest."""

    def test_a_short_opening_waits_for_the_audio_that_follows_it(self):
        from dragoman.tts_worker import LeadIn
        lead = LeadIn(SR, 0.3)
        self.assertEqual(len(lead.feed(speech(0.12))), 0)
        self.assertAlmostEqual(len(lead.feed(speech(0.5))) / SR, 0.62, places=3)

    def test_once_open_audio_passes_straight_through(self):
        from dragoman.tts_worker import LeadIn
        lead = LeadIn(SR, 0.3)
        lead.feed(speech(0.4))
        self.assertAlmostEqual(len(lead.feed(speech(0.05))) / SR, 0.05, places=3)

    def test_a_unit_shorter_than_the_lead_is_released_at_its_end(self):
        from dragoman.tts_worker import LeadIn
        lead = LeadIn(SR, 0.3)
        self.assertEqual(len(lead.feed(speech(0.1))), 0)
        self.assertAlmostEqual(len(lead.feed(speech(0.1), last=True)) / SR, 0.2, places=3)


class TrimTailTest(unittest.TestCase):
    """The tail trim is for the hiss after the last syllable, not for the syllable's decay."""

    def test_a_soft_final_syllable_is_kept(self):
        from dragoman.tts_worker import _trim_tail
        # a neutral-tone 了 / 的 at a fifth of the level of what came before it
        pcm = np.concatenate([speech(0.2, 0.07), speech(0.15, 0.014)])
        self.assertEqual(len(_trim_tail(pcm, SR)), len(pcm))

    def test_hiss_after_the_last_syllable_is_dropped(self):
        from dragoman.tts_worker import _trim_tail
        pcm = np.concatenate([speech(0.2, 0.07), speech(0.15, 0.001)])
        self.assertAlmostEqual(len(_trim_tail(pcm, SR)) / SR, 0.22, delta=0.011)

    def test_a_quiet_voice_is_judged_against_its_own_level(self):
        from dragoman.tts_worker import _trim_tail
        pcm = np.concatenate([speech(0.2, 0.02), speech(0.15, 0.005)])
        self.assertEqual(len(_trim_tail(pcm, SR)), len(pcm))


if __name__ == "__main__":
    unittest.main()
