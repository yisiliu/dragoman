"""The service for real (no model: an empty models folder), in a child process as it runs."""
import asyncio
import http.client
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest

from dragoman.cli import app_env


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def get(port, path, host=None, headers=()):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.putrequest("GET", path, skip_host=True)
    conn.putheader("Host", host or f"127.0.0.1:{port}")
    for name, value in headers:
        conn.putheader(name, value)
    conn.endheaders()
    r = conn.getresponse()
    out = r.status, dict(r.getheaders()), r.read()
    conn.close()
    return out


class AppEnvTest(unittest.TestCase):
    def test_the_app_gets_a_translation_port_of_its_own(self):
        env = {}
        app_env(["app"], env)
        self.assertEqual(env, {"DRAGOMAN_MT_PORT": "8790"})

    def test_a_port_somebody_chose_is_kept_and_other_commands_are_left_alone(self):
        env = {"DRAGOMAN_MT_PORT": "9000"}
        app_env(["app"], env)
        self.assertEqual(env["DRAGOMAN_MT_PORT"], "9000")
        env = {}
        app_env(["live", "--direction", "en"], env)
        self.assertEqual(env, {})


DONE, HALF = "d" * 32, "e" * 32


class ServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.port = free_port()
        cls.files = os.path.join(cls.tmp.name, "files")
        cls.done = os.path.join(cls.files, DONE)   # a finished job from an earlier run
        os.makedirs(cls.done)
        os.makedirs(os.path.join(cls.files, HALF))   # an upload that never finished
        for name, body in (("job.json", '{"name": "讲话.mp4", "direction": "zh", "created": 5}'), ("source", "the upload"),
                           ("meta.json", '{"source_duration": 61.5, "finished": 9, "silent": []}'), ("interp.m4a", "sound")):
            with open(os.path.join(cls.done, name), "w", encoding="utf-8") as f:
                f.write(body)
        env = dict(os.environ, DRAGOMAN_MODELS=cls.tmp.name, DRAGOMAN_FILES=cls.files, DRAGOMAN_LANG="en")
        cls.proc = subprocess.Popen([sys.executable, "-m", "dragoman", "app", "--port", str(cls.port), "--idle", "2"],
                                    env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        cls.proc.stdout.readline()   # ">>> http://127.0.0.1:port/": it is listening
        cls.origin = f"http://127.0.0.1:{cls.port}"

    @classmethod
    def tearDownClass(cls):
        cls.proc.kill()
        cls.proc.wait()
        cls.proc.stdout.close()
        cls.tmp.cleanup()

    def ws(self, path, origin):
        import websockets
        return websockets.connect(f"ws://127.0.0.1:{self.port}{path}", origin=origin, open_timeout=5)

    def test_1_it_says_who_it_is(self):
        status, _, body = get(self.port, "/id")
        self.assertEqual((status, json.loads(body)["app"]), (200, "dragoman"))

    def test_1_a_request_addressed_to_another_name_is_refused(self):
        self.assertEqual(get(self.port, "/", host="evil.example")[0], 403)

    def test_1_localhost_is_redirected(self):
        status, headers, _ = get(self.port, "/id", host=f"localhost:{self.port}")
        self.assertEqual((status, headers["Location"]), (302, f"http://127.0.0.1:{self.port}/id"))

    def test_1_a_file_outside_the_list_is_not_served(self):
        self.assertEqual(get(self.port, "/js/../cli.py")[0], 404)

    def test_1_a_socket_from_another_page_is_closed(self):
        import websockets

        async def go(origin):
            try:
                async with self.ws("/control", origin) as ws:
                    await ws.recv()
            except websockets.ConnectionClosed as e:
                return e.rcvd.code
            return "open"

        self.assertEqual(asyncio.run(go("http://evil.example")), 1008)
        self.assertEqual(asyncio.run(go(None)), 1008)

    def test_1_a_finished_job_is_listed_and_what_an_upload_left_is_gone(self):
        async def go():
            async with self.ws("/control", self.origin) as ws:
                return json.loads(await ws.recv())

        snap = asyncio.run(go())
        self.assertEqual([(j["id"], j["name"], j["state"], j["seconds"]) for j in snap["files"]],
                         [(DONE, "讲话.mp4", "done", 61.5)])
        self.assertEqual((snap["busy"], snap["job"], snap["file_ready"]), (None, None, False))
        self.assertFalse(os.path.exists(os.path.join(self.files, HALF)))

    def test_1_a_result_is_served_to_this_page_only_and_the_upload_never(self):
        status, headers, body = get(self.port, f"/files/{DONE}/interp.m4a", headers=[("Sec-Fetch-Site", "same-origin")])
        self.assertEqual((status, body, headers["Content-Type"]), (200, b"sound", "audio/mp4"))
        self.assertEqual(headers["Cross-Origin-Resource-Policy"], "same-origin")
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(get(self.port, f"/files/{DONE}/interp.m4a", headers=[("Sec-Fetch-Site", "cross-site")])[0], 404)
        self.assertEqual(get(self.port, f"/files/{DONE}/source")[0], 404)
        self.assertEqual(get(self.port, f"/files/{DONE}/job.json")[0], 404)
        self.assertEqual(get(self.port, f"/files/{DONE}/../{DONE}/meta.json")[0], 404)
        self.assertEqual(get(self.port, f"/files/{DONE}/meta.json", host="evil.example")[0], 403)

    def test_1_an_upload_is_refused_until_it_is_ready_and_from_another_page_always(self):
        import websockets

        async def go(origin):
            try:
                async with self.ws("/file", origin) as ws:
                    first = await ws.recv()
                    await ws.recv()
            except websockets.ConnectionClosed as e:
                return e.rcvd.code, locals().get("first")
            return "open", None

        code, first = asyncio.run(go(self.origin))
        self.assertEqual((code, json.loads(first)["kind"]), (1013, "error"))
        self.assertEqual(asyncio.run(go("http://evil.example"))[0], 1008)
        self.assertEqual(os.listdir(self.files), [DONE])

    def test_1_a_broadcast_is_refused_until_it_is_ready_and_from_another_page_always(self):
        import websockets

        async def go(origin):
            try:
                async with self.ws("/room?direction=en", origin) as ws:
                    first = await ws.recv()
                    await ws.recv()
            except websockets.ConnectionClosed as e:
                return e.rcvd.code, locals().get("first")
            return "open", None

        code, first = asyncio.run(go(self.origin))
        self.assertEqual((code, json.loads(first)["kind"]), (1013, "error"))
        self.assertEqual(asyncio.run(go("http://evil.example"))[0], 1008)

    def test_1_a_message_larger_than_two_chunks_ends_the_socket(self):
        import websockets

        async def go():
            try:
                async with self.ws("/control", self.origin) as ws:
                    await ws.recv()
                    await ws.send(b"x" * (3 << 20))
                    await ws.recv()
            except websockets.ConnectionClosed as e:
                return e.rcvd.code if e.rcvd else "dropped"
            return "open"

        self.assertEqual(asyncio.run(go()), 1009)

    def test_2_deleting_takes_an_id(self):
        async def go():
            async with self.ws("/control", self.origin) as ws:
                await ws.recv()
                await ws.send(json.dumps({"do": "file-delete", "id": "../" + DONE}))
                await ws.send(json.dumps({"do": "file-delete", "id": DONE}))
                while True:
                    snap = json.loads(await asyncio.wait_for(ws.recv(), 5))
                    if snap.get("kind") == "state" and not snap["files"]:
                        return True

        self.assertTrue(asyncio.run(go()))
        self.assertFalse(os.path.exists(self.done))

    def test_1_its_own_page_is_told_that_the_models_are_missing(self):
        async def go():
            async with self.ws("/control", self.origin) as ws:
                return json.loads(await ws.recv())

        snap = asyncio.run(go())
        self.assertEqual((snap["kind"], snap["phase"]), ("state", "need-setup"))
        self.assertGreater(snap["missing_bytes"], 20e9)
        self.assertGreater(snap["free_bytes"], 0)

    def test_1_live_is_refused_until_it_is_ready(self):
        async def go():
            async with self.ws("/live?direction=en", self.origin) as ws:
                return json.loads(await ws.recv())

        self.assertEqual(asyncio.run(go())["kind"], "error")

    def test_2_with_nobody_connected_it_ends_by_itself(self):
        t0 = time.monotonic()
        self.assertEqual(self.proc.wait(timeout=10), 0)
        self.assertLess(time.monotonic() - t0, 6)
        self.assertNotIn("Traceback", self.proc.stderr.read())   # an ordinary exit, not an error in app.log


if __name__ == "__main__":
    unittest.main()
