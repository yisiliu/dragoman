import unittest

import numpy as np

from dragoman.tempo import Wsola, ref_tempo, tempo_for

SR = 24000


def tone(sec, hz=220.0):
    return np.sin(2 * np.pi * hz * np.arange(int(sec * SR)) / SR).astype(np.float32)


def run(x, speed, chunk=None):
    w = Wsola(SR, speed)
    parts = [w.feed(x[i:i + chunk]) for i in range(0, len(x), chunk)] if chunk else [w.feed(x)]
    return np.concatenate(parts + [w.flush()])


def pitch(y):
    spec = np.abs(np.fft.rfft(y * np.hanning(len(y))))
    return np.argmax(spec) * SR / len(y)


class WsolaTest(unittest.TestCase):
    def test_speed_one_returns_the_input(self):
        x = tone(1.0) * np.linspace(0.2, 1.0, SR).astype(np.float32)
        y = run(x, 1.0)
        self.assertEqual(len(y), len(x))
        np.testing.assert_allclose(y, x, atol=1e-5)

    def test_faster_is_shorter_at_the_same_pitch(self):
        x = tone(2.0)
        y = run(x, 1.3)
        self.assertAlmostEqual(len(y) / SR, 2.0 / 1.3, delta=0.03)
        self.assertAlmostEqual(pitch(y), 220.0, delta=2.0)

    def test_no_clicks_where_frames_join(self):
        y = run(tone(2.0), 1.3)
        self.assertLess(np.abs(np.diff(y)).max(), 1.5 * 2 * np.pi * 220.0 / SR)
        self.assertGreater(np.abs(y[2000:-2000]).max(), 0.9)

    def test_chunking_does_not_change_the_output(self):
        rng = np.random.default_rng(0)
        x = (tone(1.5) + 0.3 * rng.standard_normal(int(1.5 * SR))).astype(np.float32)
        np.testing.assert_allclose(run(x, 1.25, chunk=5000), run(x, 1.25), atol=1e-6)

    def test_a_chunk_shorter_than_a_frame_still_comes_out(self):
        y = run(tone(0.01), 1.3)
        self.assertGreater(len(y), 0)


class TempoForTest(unittest.TestCase):
    def test_natural_pace_until_audio_piles_up(self):
        self.assertEqual(tempo_for(0.0, 1.3), 1.0)
        self.assertEqual(tempo_for(1.0, 1.3), 1.0)

    def test_ramps_to_the_ceiling(self):
        self.assertAlmostEqual(tempo_for(2.0, 1.3), 1.15)
        self.assertEqual(tempo_for(3.0, 1.3), 1.3)
        self.assertEqual(tempo_for(30.0, 1.3), 1.3)

    def test_ceiling_of_one_switches_it_off(self):
        self.assertEqual(tempo_for(30.0, 1.0), 1.0)


class RefTempoTest(unittest.TestCase):
    def test_a_slow_english_reference_is_brought_up_to_talking_pace(self):
        text = " ".join(["word"] * 24)  # the fixture: 24 words in 13.5s = 107 wpm
        self.assertAlmostEqual(ref_tempo(text, 13.52, 1.5), 1.41, delta=0.01)

    def test_a_reference_at_talking_pace_is_left_alone(self):
        self.assertEqual(ref_tempo(" ".join(["word"] * 30), 10.0, 1.5), 1.0)
        self.assertEqual(ref_tempo("大家好，欢迎收听今天的节目。", 3.0, 1.5), 1.0)

    def test_chinese_is_counted_in_characters(self):
        self.assertAlmostEqual(ref_tempo("大家好欢迎收听今天", 3.0, 1.5), 4.0 / 3.0)

    def test_never_past_the_ceiling_and_off_without_a_transcript(self):
        self.assertEqual(ref_tempo("one two", 10.0, 1.5), 1.5)
        self.assertEqual(ref_tempo("one two", 10.0, 1.0), 1.0)
        self.assertEqual(ref_tempo(None, 10.0, 1.5), 1.0)


if __name__ == "__main__":
    unittest.main()
