"""The service for real (no model: an empty models folder), in a child process as it runs."""
import asyncio
import http.client
import http.server
import json
import os
import socket
import socketserver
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


class ModelServer(http.server.ThreadingHTTPServer):
    """Without HTTPServer's reverse lookup of its own address: on GitHub's machines that took longer
    than the service's --idle 2, and the service was gone before the test had connected to it."""
    def server_bind(self):
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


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
        env = dict(os.environ, DRAGOMAN_MODELS=cls.tmp.name, DRAGOMAN_FILES=cls.files, DRAGOMAN_LANG="en",
                   DRAGOMAN_GLOSSARIES=os.path.join(cls.tmp.name, "glossaries"), DRAGOMAN_SETTINGS=os.path.join(cls.tmp.name, "settings.json"))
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

    def setUp(self):
        self.assertIsNone(self.proc.poll(), "the service ended before this test began")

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

    def test_1_the_page_keeps_glossaries_and_every_page_hears_of_a_change(self):
        import websockets

        async def go():
            async with self.ws("/control", self.origin) as control, self.ws("/glossary", self.origin) as ws:
                first = json.loads(await control.recv())
                await ws.send(json.dumps({"do": "put", "name": "ACL", "terms": [{"en": "KinyaBERT", "zh": ""}]}))
                saved = json.loads(await ws.recv())
                told = json.loads(await asyncio.wait_for(control.recv(), 5))
                await ws.send(json.dumps({"do": "get", "id": saved["id"]}))
                got = json.loads(await ws.recv())
                await ws.send("nonsense")
                refused = json.loads(await ws.recv())
                await ws.send(json.dumps({"do": "delete", "id": saved["id"]}))
                await ws.recv()
                after = json.loads(await asyncio.wait_for(control.recv(), 5))
                return first, saved, told, got, refused, after

        first, saved, told, got, refused, after = asyncio.run(go())
        self.assertEqual((first["glossaries"], saved["kind"], refused["kind"]), ([], "saved", "refused"))
        self.assertEqual([(g["id"], g["name"], g["terms"]) for g in told["glossaries"]], [(saved["id"], "ACL", 1)])
        self.assertEqual(got["terms"], [{"en": "KinyaBERT", "zh": ""}])
        self.assertEqual(after["glossaries"], [])

        async def stranger():
            try:
                async with self.ws("/glossary", None) as ws:   # another program on this machine: the command line is its way in
                    await ws.send('{"do": "list"}')
                    await ws.recv()
            except websockets.ConnectionClosed as e:
                return e.rcvd.code
        self.assertEqual(asyncio.run(stranger()), 1008)

    def test_1_a_glossary_written_from_the_command_line_reaches_an_open_page(self):
        from dragoman import glossaries
        root = os.path.join(self.tmp.name, "glossaries")

        async def go():
            async with self.ws("/control", self.origin) as control:
                await control.recv()
                gid, _ = glossaries.save(root, "from a terminal", [{"en": "BPE", "zh": ""}])
                try:
                    while True:
                        snap = json.loads(await asyncio.wait_for(control.recv(), 8))
                        if [g["id"] for g in snap.get("glossaries", [])] == [gid]:
                            break
                finally:
                    glossaries.delete(root, gid)
                while json.loads(await asyncio.wait_for(control.recv(), 8)).get("glossaries") != []:
                    pass
            return True

        self.assertTrue(asyncio.run(go()))

    def test_1_terms_are_found_in_materials_by_the_model_the_person_named(self):
        import threading
        import time

        class Model(http.server.BaseHTTPRequestHandler):   # an OpenAI-compatible endpoint that knows two answers
            asked = []

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                text = body["messages"][-1]["content"]
                Model.asked.append((self.path, body["model"], text))
                if "SLOW" in text:
                    time.sleep(1.5)
                answer = json.dumps({"choices": [{"message": {"content": '[{"en": "KinyaBERT", "zh": ""}, {"en": "Made Up", "zh": "编的"}, {"en": "BPE", "zh": "字节对编码"}]'}}]}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(answer)))
                self.end_headers()
                self.wfile.write(answer)

            def log_message(self, *a):
                pass
        llm = ModelServer(("127.0.0.1", 0), Model)
        threading.Thread(target=llm.serve_forever, daemon=True).start()
        self.addCleanup(llm.shutdown)
        self.addCleanup(llm.server_close)
        paper = "We present KinyaBERT. KinyaBERT is small.".encode()

        async def until(ws, kind):
            seen = []
            while True:
                m = json.loads(await asyncio.wait_for(ws.recv(), 20))
                seen.append(m)
                if m["kind"] in (kind, "refused"):
                    return m, seen

        async def go():
            out = {}
            async with self.ws("/control", self.origin) as control, self.ws("/glossary", self.origin) as ws:
                await control.recv()
                request = {"do": "extract", "files": [{"name": "paper.txt", "size": len(paper)}], "text": "BPE is used."}
                await ws.send(json.dumps(request))
                out["no model"] = (await until(ws, "candidates"))[0]
                await ws.send(json.dumps({"do": "settings", "llm_url": "file:///etc/passwd"}))
                out["bad url"] = json.loads(await ws.recv())
                await ws.send(json.dumps({"do": "settings", "llm_url": f"http://127.0.0.1:{llm.server_address[1]}", "llm_model": "fake"}))
                out["settings"] = json.loads(await ws.recv())
                await ws.send(json.dumps(request))
                self.assertEqual(json.loads(await ws.recv()), {"kind": "go", "file": 0})
                await ws.send(paper)
                out["found"], out["said"] = await until(ws, "candidates")
                busy = []
                while len(busy) < 2:
                    m = json.loads(await asyncio.wait_for(control.recv(), 10))
                    if m["kind"] == "state" and (m["busy"] == "extract" or busy):
                        busy.append(m["busy"])
                out["busy"] = busy
                await ws.send(json.dumps({"do": "extract", "text": "SLOW KinyaBERT"}))
                await asyncio.sleep(0.5)
                await ws.send(json.dumps({"do": "cancel"}))
                out["cancelled"] = (await until(ws, "candidates"))[0]
                await ws.send(json.dumps({"do": "extract", "files": [{"name": "x", "size": 300 << 20}]}))
                out["big"] = (await until(ws, "candidates"))[0]
                await ws.send(json.dumps({"do": "list"}))   # the socket goes on serving
                out["after"] = json.loads(await ws.recv())["kind"]
                await ws.send(json.dumps({"do": "settings", "llm_url": ""}))
                await ws.recv()
            return out

        out = asyncio.run(go())
        self.assertEqual((out["no model"]["kind"], out["no model"]["code"]), ("refused", "no-model"))
        self.assertEqual((out["bad url"]["kind"], out["bad url"]["code"]), ("refused", "url"))
        self.assertEqual((out["settings"]["kind"], out["settings"]["llm_model"], out["settings"]["outside"]), ("settings", "fake", None))
        found = out["found"]
        self.assertEqual(found["kind"], "candidates", found)
        self.assertEqual([(c["en"], c["zh"], c["count"], c["seen"]) for c in found["terms"]],
                         [("KinyaBERT", "", 2, ["en"]), ("BPE", "字节对编码", 1, ["en"])])   # "Made Up" is in no material
        self.assertEqual((found["notes"], found["cut"], found["failed"]), ([], False, 0))
        kinds = [(m["kind"], m.get("stage")) for m in out["said"]]
        self.assertIn(("got", None), kinds)
        self.assertIn(("progress", "read"), kinds)
        self.assertIn(("progress", "ask"), kinds)
        self.assertEqual(out["busy"], ["extract", None])
        self.assertEqual((out["cancelled"]["kind"], out["cancelled"]["code"]), ("refused", "cancelled"))
        self.assertEqual((out["big"]["kind"], out["big"]["code"]), ("refused", "big"))
        self.assertEqual(out["after"], "list")
        self.assertEqual({(path, model) for path, model, _ in Model.asked}, {("/v1/chat/completions", "fake")})
        import glob
        import tempfile
        self.assertEqual(glob.glob(os.path.join(tempfile.gettempdir(), "dragoman-materials-*")), [])   # the uploads are gone

    def test_1_term_finding_as_an_independent_review_left_it(self):
        """Stopped at once, other messages answered meanwhile, a server that is no model said as that."""
        import socket
        import threading
        import time

        class Model(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                text = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["messages"][-1]["content"]
                time.sleep(8 if "HANG" in text else 1.5 if "SLOW" in text else 0)
                answer = json.dumps({"choices": [{"message": {"content": '[{"term": "KinyaBERT", "translation": ""}]'}}]}).encode()
                try:
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(answer)))
                    self.end_headers()
                    self.wfile.write(answer)
                except OSError:
                    pass

            def log_message(self, *a):
                pass
        llm = ModelServer(("127.0.0.1", 0), Model)
        threading.Thread(target=llm.serve_forever, daemon=True).start()
        self.addCleanup(llm.shutdown)
        self.addCleanup(llm.server_close)
        other = socket.socket()   # something on a port that is not an HTTP server
        other.bind(("127.0.0.1", 0))
        other.listen(4)
        self.addCleanup(other.close)

        def ssh():
            while True:
                try:
                    conn, _ = other.accept()
                except OSError:
                    return
                conn.recv(65536)
                conn.sendall(b"SSH-2.0-OpenSSH_9.6\r\n")
                conn.close()
        threading.Thread(target=ssh, daemon=True).start()

        async def until(ws, *kinds):
            seen = []
            while True:
                m = json.loads(await asyncio.wait_for(ws.recv(), 20))
                seen.append(m)
                if m["kind"] in kinds + ("refused",) and m.get("do", "extract") == "extract":
                    return m, seen

        async def go():
            out = {}
            async with self.ws("/glossary", self.origin) as ws:
                await ws.send(json.dumps({"do": "settings", "llm_url": f"http://127.0.0.1:{llm.server_address[1]}"}))
                await ws.recv()
                # stopped while the model thinks: said at once, and the slot is free at once
                await ws.send(json.dumps({"do": "extract", "text": "HANG KinyaBERT"}))
                await asyncio.sleep(0.7)
                t0 = time.monotonic()
                await ws.send(json.dumps({"do": "cancel"}))
                out["cancelled"] = (await until(ws, "candidates"))[0]
                out["cancel took"] = time.monotonic() - t0
                await ws.send(json.dumps({"do": "extract", "text": "KinyaBERT"}))
                out["right after"], _ = await until(ws, "candidates")
                # saving the glossary while terms are looked for
                await ws.send(json.dumps({"do": "extract", "text": "SLOW KinyaBERT"}))
                await asyncio.sleep(0.4)
                await ws.send(json.dumps({"do": "put", "name": "meanwhile", "terms": [{"en": "BPE", "zh": ""}]}))
                found, said = await until(ws, "candidates")
                out["meanwhile"] = [m["kind"] for m in said]
                out["asked first"] = next(m for m in said if m.get("stage") == "ask")
                out["found"] = found["kind"]
                await ws.send(json.dumps({"do": "list"}))
                out["kept"] = [g["name"] for g in json.loads(await ws.recv())["glossaries"]]
                # stopped while the file is on its way, the next piece already sent
                await ws.send(json.dumps({"do": "extract", "files": [{"name": "a.txt", "size": 3 << 20}]}))
                self.assertEqual(json.loads(await ws.recv())["kind"], "go")
                await ws.send(b"x" * (1 << 20))
                await ws.send(json.dumps({"do": "cancel"}))
                await ws.send(b"x" * (1 << 20))
                out["upload stopped"], _ = await until(ws, "candidates")
                await ws.send(json.dumps({"do": "list"}))
                out["then"] = json.loads(await asyncio.wait_for(ws.recv(), 5))["kind"]   # the stray piece got no answer of its own
                await ws.send(json.dumps({"do": "extract", "files": [{"name": f"{i}.txt", "size": 1} for i in range(21)]}))
                out["many"], _ = await until(ws, "candidates")
                # the address is of something that is no model
                await ws.send(json.dumps({"do": "settings", "llm_url": f"http://127.0.0.1:{other.getsockname()[1]}"}))
                await ws.recv()
                await ws.send(json.dumps({"do": "extract", "text": "KinyaBERT"}))
                out["no model there"], _ = await until(ws, "candidates")
                await ws.send(json.dumps({"do": "settings", "llm_url": "http://127.evil.example:9/v1"}))
                out["outside"] = json.loads(await ws.recv())["outside"]
                await ws.send(json.dumps({"do": "settings", "llm_url": f"http://127.0.0.1:{llm.server_address[1]}"}))
                await ws.recv()
            # the page goes away while the model thinks: the slot is not held for the model's sake
            async with self.ws("/glossary", self.origin) as gone:
                await gone.send(json.dumps({"do": "extract", "text": "HANG KinyaBERT"}))
                await asyncio.sleep(0.7)
            async with self.ws("/glossary", self.origin) as ws:
                await asyncio.sleep(1.0)
                await ws.send(json.dumps({"do": "extract", "text": "KinyaBERT"}))
                out["after it left"], _ = await until(ws, "candidates")
                await ws.send(json.dumps({"do": "list"}))
                for g in json.loads(await ws.recv())["glossaries"]:
                    await ws.send(json.dumps({"do": "delete", "id": g["id"]}))
                    await ws.recv()
                await ws.send(json.dumps({"do": "settings", "llm_url": ""}))
                await ws.recv()
            return out

        out = asyncio.run(go())
        self.assertEqual(out["cancelled"]["code"], "cancelled")
        self.assertLess(out["cancel took"], 2)
        self.assertEqual(out["right after"]["kind"], "candidates", out["right after"])
        self.assertIn("saved", out["meanwhile"])
        self.assertEqual((out["found"], out["kept"]), ("candidates", ["meanwhile"]))
        self.assertEqual((out["asked first"]["done"], out["asked first"]["total"]), (0, 1))
        self.assertEqual((out["upload stopped"]["code"], out["then"]), ("cancelled", "list"))
        self.assertEqual(out["many"]["code"], "many")
        self.assertEqual((out["no model there"]["kind"], out["no model there"].get("code")), ("refused", "unreachable"))
        self.assertEqual(out["outside"], "127.evil.example")
        self.assertEqual(out["after it left"]["kind"], "candidates", out["after it left"])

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

    def test_1_working_a_record_over_again_waits_for_the_models_like_an_upload(self):
        cast = os.path.join(self.files, "c" * 32)   # a finished broadcast's record: the models are all that is missing
        os.makedirs(cast)
        for name, body in (("job.json", '{"name": "Broadcast", "direction": "zh", "target": "en", "kind": "cast", "created": 5}'),
                           ("source.m4a", "sound"), ("meta.json", '{"source_duration": 3, "finished": 9}')):
            with open(os.path.join(cast, name), "w", encoding="utf-8") as f:
                f.write(body)

        async def go():
            async with self.ws("/control", self.origin) as ws:
                await ws.recv()
                await ws.send(json.dumps({"do": "file-again", "id": "c" * 32}))
                said = json.loads(await asyncio.wait_for(ws.recv(), 5))
                there = sorted(os.listdir(self.files))
                await ws.send(json.dumps({"do": "file-delete", "id": "c" * 32}))
                while True:
                    snap = json.loads(await asyncio.wait_for(ws.recv(), 5))
                    if snap.get("kind") == "state" and [j["id"] for j in snap["files"]] == [DONE]:
                        return said, there, snap["busy"]

        said, there, busy = asyncio.run(go())
        self.assertEqual(said, {"kind": "refused", "do": "file-again", "code": "not-ready"})
        self.assertEqual((there, busy), (["c" * 32, DONE], None))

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
