"""termfinder.py's two clocks, which the service's own tests cannot reach: a reader child that
never finishes, and an upload that stops arriving."""
import asyncio
import json
import os
import tempfile
import time
import unittest
from unittest import mock

from dragoman import materials, termfinder


class ClockTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def stuck(self):
        """A folder whose one file never opens: a pipe nobody writes to."""
        os.mkfifo(os.path.join(self.tmp.name, "0"))
        with open(os.path.join(self.tmp.name, "names.json"), "w") as f:
            json.dump(["a.txt"], f)
        return self.tmp.name

    def test_a_reader_that_does_not_finish_is_ended(self):
        async def go():
            async def send(**m):
                pass
            return await termfinder._read(self.stuck(), send, dict(proc=None, stop=asyncio.Event()))
        t0 = time.monotonic()
        with mock.patch.object(termfinder, "READ_SECONDS", 1), self.assertRaises(termfinder.Refuse) as e:
            asyncio.run(go())
        self.assertEqual(e.exception.code, "read")
        self.assertLess(time.monotonic() - t0, 5)

    def test_the_command_line_reads_in_a_child_too_and_does_not_wait_for_ever(self):
        paper = os.path.join(self.tmp.name, "paper.txt")
        with open(paper, "w", encoding="utf-8") as f:
            f.write("KinyaBERT")
        self.assertEqual(materials.read_apart([("paper.txt", paper)]), ([{"name": "paper.txt", "text": "KinyaBERT"}], [], False))
        pipe = os.path.join(self.tmp.name, "pipe.txt")
        os.mkfifo(pipe)
        t0 = time.monotonic()
        with self.assertRaises(OSError):
            materials.read_apart([("pipe.txt", pipe)], seconds=1)
        self.assertLess(time.monotonic() - t0, 5)
        self.assertEqual([n for n in os.listdir(tempfile.gettempdir()) if n.startswith("dragoman-materials-")], [])

    def test_an_upload_that_stops_arriving_is_given_up(self):
        class Quiet:
            async def recv(self):
                await asyncio.sleep(60)

        async def go():
            async def send(**m):
                pass
            await termfinder._receive(Quiet(), send, [{"name": "a.txt", "size": 5}], "", self.tmp.name, None)
        with mock.patch.object(termfinder, "STALL", 0.2), self.assertRaises(TimeoutError):
            asyncio.run(go())

    def test_more_files_than_are_taken_is_said_as_that(self):
        many = [{"name": f"{i}.txt", "size": 1} for i in range(termfinder.MOST_FILES + 1)]
        with self.assertRaises(termfinder.Refuse) as e:
            termfinder.plan({"files": many})
        self.assertEqual(e.exception.code, "many")
        self.assertEqual(len(termfinder.plan({"files": many[:-1]})[0]), termfinder.MOST_FILES)


if __name__ == "__main__":
    unittest.main()
