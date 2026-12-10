"""LiveInterpreter when its helpers fail. No model is loaded: the processes are fakes."""
import queue
import threading
import unittest

import numpy as np

from dragoman.api import LiveInterpreter
from dragoman.profiles import profile
from dragoman.tts_worker import await_ready


class Proc:
    def __init__(self, alive):
        self.alive = alive

    def is_alive(self):
        return self.alive


def wired(asr_alive, in_size=4):
    events = []
    li = LiveInterpreter("en", layout="mono", on_text=events.append, voices="fixed")
    li._asr, li._asr_in, li._asr_out = Proc(asr_alive), queue.Queue(maxsize=in_size), queue.Queue()
    return li, events


class AsrDeathTest(unittest.TestCase):
    def test_the_controller_reports_a_dead_recognizer_instead_of_exiting_silently(self):
        li, events = wired(asr_alive=False)
        li._controller(li._asr, li._asr_out, None, threading.Event(), 0.0)
        self.assertIsNotNone(li.error)
        self.assertEqual(events[-1]["kind"], "error")

    def test_feed_raises_once_the_recognizer_is_gone_rather_than_blocking_on_a_full_queue(self):
        li, _ = wired(asr_alive=False, in_size=1)
        li._asr_in.put("full")
        with self.assertRaises(RuntimeError):
            li.feed(np.zeros(1600, np.float32))

    def test_feed_raises_the_recorded_error(self):
        li, _ = wired(asr_alive=True)
        li.error = RuntimeError("recognizer died")
        with self.assertRaises(RuntimeError):
            li.feed(np.zeros(1600, np.float32))


class ProfileOverrideTest(unittest.TestCase):
    def test_a_partial_profile_changes_only_its_keys(self):
        li = LiveInterpreter("en", profile={"holdback": 3}, voices="fixed")
        self.assertEqual(li.cfg["holdback"], 3)
        self.assertEqual(li.cfg["asr_dir"], profile("live", "en")["asr_dir"])

    def test_idle_flush_sec_reaches_the_policy(self):
        li = LiveInterpreter("en", idle_flush_sec=2.5, voices="fixed")
        self.assertEqual(li.cfg["idle_sec"], 2.5)


class TtsStartTest(unittest.TestCase):
    def test_a_tts_child_that_dies_while_loading_is_an_error_not_a_hang(self):
        with self.assertRaises(RuntimeError):
            await_ready(queue.Queue(), Proc(False), timeout=5, poll=0.01)

    def test_a_tts_child_that_never_gets_ready_times_out(self):
        with self.assertRaises(RuntimeError):
            await_ready(queue.Queue(), Proc(True), timeout=0.05, poll=0.01)

    def test_ready_returns_the_sample_rate(self):
        q = queue.Queue()
        q.put(("ready", 24000))
        self.assertEqual(await_ready(q, Proc(True), timeout=1, poll=0.01), 24000)

    def test_a_load_error_reported_by_the_child_is_raised_with_its_text(self):
        q = queue.Queue()
        q.put(("failed", "FileNotFoundError('/m/tts')"))
        with self.assertRaisesRegex(RuntimeError, "/m/tts"):
            await_ready(q, Proc(True), timeout=1, poll=0.01)


if __name__ == "__main__":
    unittest.main()
