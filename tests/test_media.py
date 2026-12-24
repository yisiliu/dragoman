import os
import tempfile
import unittest
from fractions import Fraction

import numpy as np
import soundfile as sf

from dragoman.media import MediaError, decode, stretch, write_m4a


def tone(seconds, sr, hz=440.0, amp=0.3):
    return (amp * np.sin(2 * np.pi * hz * np.arange(int(seconds * sr)) / sr)).astype(np.float32)


class DecodeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def path(self, name):
        return os.path.join(self.tmp.name, name)

    def test_a_16k_mono_wav_comes_back_as_it_is(self):
        x = tone(1.0, 16000)
        sf.write(self.path("a.wav"), x, 16000, subtype="FLOAT")
        y = decode(self.path("a.wav"))
        self.assertEqual(len(y), len(x))
        self.assertLess(np.abs(y - x).max(), 1e-6)

    def test_stereo_is_the_mean_of_its_channels_not_louder(self):
        x = tone(1.0, 48000, amp=0.8)
        sf.write(self.path("s.wav"), np.stack([x, x], axis=1), 48000, subtype="FLOAT")
        y = decode(self.path("s.wav"))
        self.assertAlmostEqual(len(y) / 16000, 1.0, delta=0.01)
        self.assertAlmostEqual(float(np.abs(y[1600:-1600]).max()), 0.8, delta=0.02)

    def test_the_file_needs_no_extension(self):
        x = tone(0.5, 16000)
        sf.write(self.path("a.wav"), x, 16000)
        os.rename(self.path("a.wav"), self.path("source"))
        self.assertEqual(len(decode(self.path("source"))), len(x))

    def test_audio_that_starts_late_is_padded_to_the_containers_clock(self):
        import av
        x = tone(1.0, 16000)
        with av.open(self.path("late.mkv"), "w") as c:
            v = c.add_stream("mpeg4", rate=10)   # the picture starts at 0, the sound half a second in
            s = c.add_stream("pcm_s16le", rate=16000, layout="mono")
            v.codec_context.width, v.codec_context.height, v.codec_context.pix_fmt = 32, 32, "yuv420p"
            for i in range(15):
                pic = av.VideoFrame.from_ndarray(np.zeros((32, 32, 3), np.uint8), format="rgb24")
                pic.pts, pic.time_base = i, Fraction(1, 10)
                c.mux(v.encode(pic))
            c.mux(v.encode(None))
            f = av.AudioFrame.from_ndarray((x * 32767).astype(np.int16)[None], format="s16", layout="mono")
            f.sample_rate, f.pts, f.time_base = 16000, 8000, Fraction(1, 16000)   # starts at 0.5 s
            c.mux(s.encode(f))
            c.mux(s.encode(None))
        y = decode(self.path("late.mkv"))
        self.assertAlmostEqual(len(y) / 16000, 1.5, delta=0.01)
        self.assertLess(np.abs(y[:7900]).max(), 1e-4)
        self.assertGreater(np.abs(y[8100:9000]).max(), 0.2)

    def test_a_clock_that_begins_hours_in_adds_no_silence(self):
        import av
        x = tone(1.0, 16000)
        with av.open(self.path("tv.ts"), "w") as c:   # a broadcast capture: its first timestamp is an hour
            s = c.add_stream("mp2", rate=16000, layout="mono")
            f = av.AudioFrame.from_ndarray((x * 32767).astype(np.int16)[None], format="s16", layout="mono")
            f.sample_rate, f.pts, f.time_base = 16000, 3600 * 16000, Fraction(1, 16000)
            c.mux(s.encode(f))
            c.mux(s.encode(None))
        self.assertLess(len(decode(self.path("tv.ts"))) / 16000, 1.2)

    def test_a_damaged_stretch_is_skipped(self):
        import av
        x = tone(4.0, 16000)
        with av.open(self.path("a.mp3"), "w") as c:
            s = c.add_stream("mp3", rate=16000, layout="mono")
            f = av.AudioFrame.from_ndarray((x * 32767).astype(np.int16)[None], format="s16", layout="mono")
            f.sample_rate = 16000
            c.mux(s.encode(f))
            c.mux(s.encode(None))
        with open(self.path("a.mp3"), "r+b") as f:
            f.seek(os.path.getsize(self.path("a.mp3")) // 2)
            f.write(np.random.default_rng(0).bytes(2500))   # the same damage every run: random bytes failed this once in five full runs
        self.assertGreater(len(decode(self.path("a.mp3"))) / 16000, 3.0)

    def test_speech_in_the_centre_of_surround_keeps_its_level(self):
        x = np.zeros((48000, 6), np.float32)
        x[:, 2] = tone(1.0, 48000, amp=0.3)
        sf.write(self.path("51.wav"), x, 48000, subtype="FLOAT")
        y = decode(self.path("51.wav"))
        self.assertGreater(float(np.abs(y[1600:-1600]).max()), 0.15)   # a sixth of it would be 0.05

    def test_a_file_without_sound_says_so(self):
        import av
        with av.open(self.path("v.mp4"), "w") as c:
            s = c.add_stream("mpeg4", rate=5)
            s.codec_context.width, s.codec_context.height, s.codec_context.pix_fmt = 32, 32, "yuv420p"
            for _ in range(5):
                c.mux(s.encode(av.VideoFrame(32, 32, "yuv420p")))
            c.mux(s.encode(None))
        with self.assertRaises(MediaError) as e:
            decode(self.path("v.mp4"))
        self.assertEqual(e.exception.code, "no-audio")

    def test_a_file_that_is_not_media_is_unreadable(self):
        with open(self.path("x"), "w") as f:
            f.write("not a recording\n" * 100)
        with self.assertRaises(MediaError) as e:
            decode(self.path("x"))
        self.assertEqual(e.exception.code, "unreadable")

    def test_a_missing_file_is_unreadable(self):
        with self.assertRaises(MediaError) as e:
            decode(self.path("nothing"))
        self.assertEqual(e.exception.code, "unreadable")

    def test_progress_reports_seconds(self):
        sf.write(self.path("a.wav"), tone(2.0, 16000), 16000)
        seen = []
        decode(self.path("a.wav"), progress=seen.append)
        self.assertAlmostEqual(seen[-1], 2.0, delta=0.1)


class StretchTest(unittest.TestCase):
    def test_speed_1_returns_the_audio_unchanged(self):
        pcm = tone(1.0, 24000)
        self.assertIs(stretch(pcm, 24000, 1.0), pcm)

    def test_speeding_up_shortens_the_audio_by_the_factor(self):
        out = stretch(tone(2.0, 24000), 24000, 1.25)
        self.assertAlmostEqual(len(out) / 24000, 1.6, delta=0.05)
        self.assertEqual(out.dtype, np.float32)


class WriteM4aTest(unittest.TestCase):
    def test_what_is_written_reads_back_with_the_same_length_and_place(self):
        with tempfile.TemporaryDirectory() as tmp:
            x = np.concatenate([np.zeros(24000, np.float32), tone(1.0, 24000), np.zeros(12000, np.float32)])
            p = os.path.join(tmp, "interp.m4a.part")
            write_m4a(p, x, 24000)
            y = decode(p, sr=24000)
            self.assertAlmostEqual(len(y) / 24000, 2.5, delta=0.06)
            loud = np.flatnonzero(np.abs(y) > 0.1)
            self.assertAlmostEqual(loud[0] / 24000, 1.0, delta=0.02)
            self.assertAlmostEqual(loud[-1] / 24000, 2.0, delta=0.02)

    def test_nothing_to_say_is_still_a_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "e.m4a")
            write_m4a(p, np.zeros(0, np.float32), 24000)
            self.assertGreater(os.path.getsize(p), 0)


if __name__ == "__main__":
    unittest.main()
