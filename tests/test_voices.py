import unittest

import numpy as np

from dragoman.voices import HOLD_SEC, VoiceCaster, pace_tempo

SR = 16000


def tone(hz, sec):
    t = np.arange(int(sec * SR)) / SR
    return (0.3 * (np.sin(2 * np.pi * hz * t) + 0.6 * np.sin(4 * np.pi * hz * t))).astype(np.float32)


def caster():
    return VoiceCaster("zh", "pool", embed=lambda pcm: [1.0, 0.0])


def is_female(voice):
    return any(n in voice[0] for n in ("vivian", "serena"))


class PaceTest(unittest.TestCase):
    def test_a_voice_slower_than_a_talking_pace_is_sped_up_to_it(self):
        self.assertAlmostEqual(pace_tempo(3.0, "en"), 3.45 / 3.0, places=3)

    def test_a_fast_voice_is_left_alone_and_a_very_slow_one_is_not_stretched_out_of_shape(self):
        self.assertEqual(pace_tempo(5.6, "zh"), 1.0)
        self.assertEqual(pace_tempo(2.0, "en"), 1.2)

    def test_a_voice_that_was_never_measured_is_left_alone(self):
        self.assertEqual(pace_tempo(None, "en"), 1.0)


class OwnVoiceClipsTest(unittest.TestCase):
    def test_close_deletes_the_clips_of_the_speakers_voices(self):
        import os
        c = VoiceCaster("zh", "speaker", embed=lambda pcm: [1.0, 0.0])
        folder = c._clip_dir()
        open(os.path.join(folder, "speaker0.wav"), "w").close()
        c.close()
        self.assertFalse(os.path.exists(folder))

    def test_close_without_any_clip_is_harmless(self):
        caster().close()


class HoldTest(unittest.TestCase):
    def test_a_unit_due_before_the_gender_is_known_waits_for_more_of_the_speaker(self):
        c = caster()
        c.feed(tone(230, 0.5))
        waits = []

        def wait(sec):
            waits.append(sec)
            c.feed(tone(230, 0.1))

        self.assertTrue(is_female(c.voice(wait)))
        self.assertGreaterEqual(len(waits), 2)   # until 0.75 s of her has been heard
        self.assertLessEqual(sum(waits), HOLD_SEC + 0.11)

    def test_the_wait_ends_after_a_second_of_source_audio_and_goes_by_what_was_heard(self):
        c = caster()
        c.feed(tone(230, 0.6))
        fed = []

        def wait(sec):
            fed.append(sec)
            c.feed(np.zeros(int(sec * SR), np.float32))   # the speaker stopped

        self.assertTrue(is_female(c.voice(wait)))
        self.assertAlmostEqual(sum(fed), HOLD_SEC, delta=0.11)

    def test_a_stream_that_stopped_does_not_hang_the_wait(self):
        c = caster()
        c.feed(tone(230, 0.3))
        calls = []
        c.voice(lambda sec: calls.append(sec))   # no more audio arrives
        self.assertLess(len(calls), 100)

    def test_a_speaker_is_waited_for_once(self):
        c = caster()
        c.feed(np.zeros(SR, np.float32))
        waits = []
        c.voice(lambda sec: (waits.append(sec), c.feed(np.zeros(1600, np.float32))))
        n = len(waits)
        c.voice(lambda sec: waits.append(sec))
        self.assertEqual(len(waits), n)

    def test_no_wait_once_the_gender_is_known(self):
        c = caster()
        c.feed(tone(230, 3.0))
        self.assertTrue(is_female(c.voice(lambda sec: self.fail("waited"))))


if __name__ == "__main__":
    unittest.main()
