import unittest

import numpy as np

from dragoman.mixer import Mixer


def tone(n, v=0.5):
    return np.full(n, v, np.float32)


class MixerTest(unittest.TestCase):
    def test_stereo_puts_the_source_left_and_the_interpretation_right(self):
        m = Mixer("stereo")
        m.add_source(tone(100, 0.2))
        m.add_interp(tone(100, 0.7))
        out = m.read(100)
        self.assertEqual(out.shape, (100, 2))
        self.assertTrue(np.allclose(out[:, 0], 0.2))
        self.assertTrue(np.allclose(out[:, 1], 0.7))

    def test_dual_puts_the_interpretation_on_both_channels_and_ignores_the_source(self):
        m = Mixer("dual")
        m.add_source(tone(100, 0.2))
        m.add_interp(tone(100, 0.7))
        out = m.read(100)
        self.assertTrue(np.allclose(out[:, 0], 0.7) and np.allclose(out[:, 1], 0.7))

    def test_mono_is_one_channel_of_interpretation(self):
        m = Mixer("mono")
        m.add_interp(tone(50, 0.7))
        self.assertEqual(m.read(50).shape, (50, 1))

    def test_underrun_is_silence_not_an_error(self):
        m = Mixer("stereo")
        m.add_interp(tone(30, 0.7))
        out = m.read(100)
        self.assertTrue(np.allclose(out[:30, 1], 0.7) and np.allclose(out[30:, 1], 0.0))
        self.assertTrue(np.allclose(out[:, 0], 0.0))

    def test_reads_consume_in_order_across_chunk_boundaries(self):
        m = Mixer("mono")
        m.add_interp(tone(60, 0.1))
        m.add_interp(tone(60, 0.9))
        a, b = m.read(80), m.read(40)
        self.assertTrue(np.allclose(a[:60, 0], 0.1) and np.allclose(a[60:, 0], 0.9) and np.allclose(b[:, 0], 0.9))

    def test_backlog_reports_queued_interpretation_seconds(self):
        m = Mixer("stereo", sr=24000)
        m.add_interp(tone(48000))
        m.read(24000)
        self.assertAlmostEqual(m.backlog(), 1.0)


if __name__ == "__main__":
    unittest.main()
