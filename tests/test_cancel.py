"""Cancelling what has not been heard yet, piece by piece. No model is loaded."""
import queue
import threading
import unittest

import numpy as np

from dragoman.api import LiveInterpreter
from dragoman.la_policy import LaSession
from dragoman.mixer import Mixer
from dragoman.tts_worker import TtsProcess


class RecordingMT:
    def __init__(self):
        self.sources = []

    def translate_prefix(self, direction, H, Y, source, committed, final):
        self.sources.append(source)
        return committed + "译" * (len(self.sources) + 3)


class MixerTest(unittest.TestCase):
    def test_clearing_drops_the_queued_interpretation_and_keeps_the_source(self):
        m = Mixer("stereo")
        m.add_source(np.full(2400, 0.2, np.float32))
        m.add_interp(np.full(4800, 0.7, np.float32))
        self.assertAlmostEqual(m.clear_interp(), 0.2)
        out = m.read(2400)
        self.assertTrue(np.allclose(out[:, 0], 0.2) and np.allclose(out[:, 1], 0.0))
        self.assertEqual(m.backlog(), 0.0)


class SessionSkipTest(unittest.TestCase):
    def test_after_a_skip_only_what_is_heard_from_then_on_is_translated(self):
        mt = RecordingMT()
        s = LaSession(mt, "en", holdback=0, idle_sec=1.5, speak_units=(4, 12))
        s.on_partial("The committee will meet again", 2.0)
        s.skip()
        s.on_partial("The committee will meet again on Monday morning", 3.0)
        self.assertEqual(mt.sources[-1], "on Monday morning")

    def test_a_skip_drops_the_words_held_for_the_next_unit(self):
        s = LaSession(RecordingMT(), "en", holdback=0, idle_sec=1.5, speak_units=(40, 80))
        s.on_partial("a b c", 1.0)
        s.on_partial("a b c d e", 2.0)
        self.assertTrue(s.chunker.buf)
        s.skip()
        self.assertEqual(s.chunker.buf, "")
        self.assertEqual(s.on_tick(float("inf")), [])


class TtsCancelTest(unittest.TestCase):
    def bare(self):
        tts = object.__new__(TtsProcess)
        tts._callbacks, tts._idle = {}, threading.Event()
        tts._cancelled = type("V", (), {"value": 0, "get_lock": lambda self: threading.Lock()})()
        return tts

    def test_audio_of_a_cancelled_unit_is_not_delivered(self):
        tts, got = self.bare(), []
        tts._callbacks = {3: lambda *a: got.append(a), 4: lambda *a: got.append(a)}
        tts._cancelled.value = 3
        tts._handle(("audio", 3, "pcm3", True))
        tts._handle(("audio", 4, "pcm4", True))
        self.assertEqual([a[1] for a in got], ["pcm4"])

    def test_a_cancelled_unit_still_counts_as_done(self):
        tts = self.bare()
        tts._callbacks = {3: lambda *a: None}
        tts._cancelled.value = 3
        tts._handle(("done", 3))
        self.assertTrue(tts._idle.is_set())


class FakeTts:
    def __init__(self):
        self.cancelled = None

    def cancel(self, upto):
        self.cancelled = upto

    def busy(self):
        return False


class LiveCancelTest(unittest.TestCase):
    def test_cancel_empties_the_queue_stops_the_synthesizer_and_tells_the_policy(self):
        li = LiveInterpreter("en", layout="mono", voices="fixed")
        li._tts, li._seq = FakeTts(), 7
        li._session = LaSession(RecordingMT(), "en", holdback=0, idle_sec=1.5, speak_units=(4, 12))
        li._session.on_partial("The committee will meet again", 2.0)
        li.mixer.add_interp(np.full(24000, 0.5, np.float32))
        li.cancel()
        self.assertEqual(li._tts.cancelled, 7)
        self.assertEqual(li.backlog(), 0.0)
        li._apply_cancel()   # what the controller thread does at its next turn
        self.assertEqual(li._session.la.offset, len("The committee will meet again"))

    def test_cancel_before_start_is_nothing_to_cancel(self):
        self.assertEqual(LiveInterpreter("en", layout="mono", voices="fixed").cancel(), 0.0)

    def test_audio_of_a_cancelled_unit_that_arrives_after_the_cancel_is_not_played(self):
        li = LiveInterpreter("en", layout="mono", voices="fixed")
        li._tts, li._seq = FakeTts(), 7
        li.cancel()
        li._play(7, np.full(2400, 0.5, np.float32))   # was already on its way when cancel() emptied the queue
        li._play(8, np.full(2400, 0.5, np.float32))
        self.assertAlmostEqual(li.backlog(), 0.1)


class SwitchTest(unittest.TestCase):
    def test_a_pair_whose_recognizer_is_not_installed_is_refused_and_the_session_goes_on(self):
        li = LiveInterpreter("en", layout="mono", voices="fixed", profile={"asr_dir": "/nonexistent"})
        hung_up = []
        li._hang_up = lambda: hung_up.append(1)
        with self.assertRaises(ValueError):
            li.switch("zh-en")
        self.assertEqual((hung_up, li.direction, li._switching.is_set()), ([], "en", False))

    def test_the_echo_canceller_keeps_hearing_the_microphone_during_a_change_over(self):
        heard = []
        li = LiveInterpreter("en", layout="mono", voices="fixed")
        li._aec = type("A", (), {"near": lambda self, pcm: heard.append(len(pcm)) or pcm})()
        li._switching.set()
        li.feed(np.zeros(1600, np.float32))   # dropped for the recognizer, but the canceller's clock must not stop
        self.assertEqual(heard, [1600])


if __name__ == "__main__":
    unittest.main()
