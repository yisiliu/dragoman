"""How a session ends, over a real socket, with the interpreter replaced by a recorder."""
import asyncio
import json
import unittest
from unittest import mock

import numpy as np

from dragoman import ws_server


class FakeInterpreter:
    made = []

    def __init__(self, direction, **kw):
        self.direction, self.target, self.error, self.closed = direction, "zh", None, []
        self.on_text = kw["on_text"]
        FakeInterpreter.made.append(self)

    def start(self):
        pass

    def read(self, n):
        return np.zeros(n, dtype=np.float32)

    def feed(self, pcm):
        pass

    def cancel(self):
        pass

    def backlog(self):
        return 1.0   # speech still queued: draining it takes a reader

    def close(self, drain):
        self.closed.append(drain)


class EndTest(unittest.TestCase):
    tap = None

    def run_client(self, client, wait_ready=True):
        import websockets
        FakeInterpreter.made.clear()
        ended = []

        stuck = []

        async def handler(ws):
            stuck.append(asyncio.current_task())
            await ws_server.session(ws, "en", "mono", None, None, None, "pool", tap=self.tap)
            ended.append(True)

        async def go():
            async with websockets.serve(handler, "127.0.0.1", 0) as server:
                port = server.sockets[0].getsockname()[1]
                async with websockets.connect(f"ws://127.0.0.1:{port}/") as ws:
                    if wait_ready:
                        while not isinstance(m := await ws.recv(), str) or json.loads(m)["kind"] != "ready":
                            pass
                    await client(ws)
                for _ in range(30):   # 3 s for the session to notice and end
                    if ended:
                        break
                    await asyncio.sleep(0.1)
                for task in stuck:   # a session that never ends must fail this test, not hang it
                    task.cancel()

        with mock.patch.object(ws_server, "LiveInterpreter", FakeInterpreter):
            asyncio.run(go())
        return bool(ended), FakeInterpreter.made[0].closed

    def test_a_client_that_just_closes_ends_the_session_without_waiting_for_anyone_to_listen(self):
        # a page's Stop, a closed tab: nobody is left to read what is queued, and a session that
        # waited for the queue to empty never ended - its models stayed loaded
        async def client(ws):
            await ws.send(b"\0\0" * 1600)

        self.assertEqual(self.run_client(client), (True, [False]))

    def test_a_client_that_says_it_is_done_gets_the_rest(self):
        async def client(ws):
            await ws.send("EOS")
            async for _ in ws:   # it keeps reading until the server has sent everything and closes
                pass

        with mock.patch.object(FakeInterpreter, "backlog", lambda self: 0.0):
            self.assertEqual(self.run_client(client), (True, [True]))

    def texts_until_closed(self, got):
        async def client(ws):
            import websockets
            try:
                await ws.send(b"\0\0" * 1600)
                async for m in ws:
                    if isinstance(m, str):
                        got.append(json.loads(m))
            except websockets.ConnectionClosed:
                pass
        return client

    def test_a_session_that_cannot_start_says_why_and_ends(self):
        # it used to say nothing and keep the socket open: the page sat in "loading" with the
        # microphone on, and the one session `dragoman app` allows stayed taken
        def start(self):
            raise RuntimeError("llama-server did not start")

        got = []
        with mock.patch.object(FakeInterpreter, "start", start):
            ended, closed = self.run_client(self.texts_until_closed(got), wait_ready=False)
        self.assertEqual((ended, closed), (True, []))   # nothing was started, so nothing to close
        self.assertEqual(got, [{"kind": "error", "text": "llama-server did not start"}])

    def test_a_recognizer_that_dies_ends_the_session_and_unloads_it(self):
        def feed(self, pcm):   # what LiveInterpreter does: the text is queued once, then every feed raises
            if not self.error:
                self.error = RuntimeError("the recognizer process died")
                self.on_text({"kind": "error", "text": str(self.error)})
            raise self.error

        got = []
        with mock.patch.object(FakeInterpreter, "feed", feed):
            ended, closed = self.run_client(self.texts_until_closed(got))
        self.assertEqual((ended, closed), (True, [False]))
        self.assertIn({"kind": "error", "text": "the recognizer process died"}, got)

    def test_a_session_that_is_kept_hands_over_what_came_in_what_was_said_and_the_text(self):
        class Tap:
            def __init__(self):
                self.fed = self.said = 0
                self.texts = []

            def source(self, pcm):
                self.fed += len(pcm)

            def interp(self, pcm):
                assert pcm.ndim == 1
                self.said += len(pcm)

            def text(self, ev):
                self.texts.append(ev["kind"])

        async def client(ws):
            await ws.send(b"\0\0" * 1600)
            for kind in ("final", "pace"):
                FakeInterpreter.made[0].on_text({"kind": kind, "text": "x", "slow": True})
            await asyncio.sleep(0.3)

        tap = self.tap = Tap()
        self.run_client(client)
        self.assertEqual((tap.fed, tap.texts), (1600, ["final"]))   # how fast the voice goes is not what was said
        self.assertGreater(tap.said, 0)


if __name__ == "__main__":
    unittest.main()
