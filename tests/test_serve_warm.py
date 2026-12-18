import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

from dragoman import mt_server, ws_server


class FakeStdin:
    def __init__(self):
        self.buffer = io.BytesIO(b"")   # already at its end: the parent is gone


class WarmTest(unittest.TestCase):
    def run_warm(self, started):
        calls, out = [], io.StringIO()
        with mock.patch.object(mt_server, "ensure", lambda **kw: calls.append("ensure") or started), \
                mock.patch.object(mt_server, "end", lambda proc: calls.append(("end", proc))), \
                mock.patch.object(sys, "stdin", FakeStdin()), contextlib.redirect_stdout(out), \
                self.assertRaises(SystemExit):
            ws_server.serve("127.0.0.1", 0, "en", "mono", warm=True)   # leaves: stdin is closed
        return calls, [json.loads(line) for line in out.getvalue().splitlines() if line.startswith("{")]

    def test_it_starts_the_translation_server_says_where_it_listens_and_leaves_with_its_parent(self):
        calls, lines = self.run_warm("proc")
        self.assertEqual([e["kind"] for e in lines], ["listening"])
        self.assertGreater(lines[0]["port"], 0)
        self.assertEqual(calls, ["ensure", ("end", "proc")])

    def test_a_translation_server_that_was_already_there_is_left_alone(self):
        self.assertEqual(self.run_warm(None)[0], ["ensure"])


class EndTest(unittest.TestCase):
    def test_it_terminates_the_process_and_forgets_its_pid(self):
        with tempfile.TemporaryDirectory() as d:
            pid = os.path.join(d, "x.pid")
            open(pid, "w").close()
            proc = mock.Mock()
            with mock.patch.object(mt_server, "pid_file", lambda port=0: pid):
                mt_server.end(proc)
            proc.terminate.assert_called_once()
            self.assertFalse(os.path.exists(pid))


if __name__ == "__main__":
    unittest.main()
