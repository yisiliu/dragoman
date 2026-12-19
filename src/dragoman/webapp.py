"""`dragoman app`: the interface in a browser, for people who do not use a terminal.

One long-running service on this machine only:

    http://127.0.0.1:8780/         the page (web/app.html and web/js/)
    http://127.0.0.1:8780/id       {"app": "dragoman", "version", "models"}: lets the launcher tell this
                                   service from something else on the port
    ws://127.0.0.1:8780/control    server -> page  {"kind": "state", "phase", "missing_bytes",
                                       "free_bytes", "error", "plan", "last"} at once and on every
                                       change, and the lines of `dragoman setup --json` while the
                                       models download
                                   page -> server  {"do": "install" | "retry" | "quit"}
    ws://127.0.0.1:8780/live       the `dragoman serve` protocol (ws_server), one session at a time

phase: need-setup -> installing -> starting (the translation server loads, ~20 s) -> ready;
failed from installing or starting, and "install" tries again from there.

It starts without any model, so the page can show the download. The download is a child process
(`dragoman setup --json`): ending the service ends it, and the next start resumes the partial
files. The service ends when the page says quit, or when no page has been connected for ten
minutes outside a download (the translation server holds about 18 GB).

Who may talk to it: a fixed port on this machine is within reach of every web page open in a
browser here. Requests must be addressed to 127.0.0.1:<port> (a name that resolves here - DNS
rebinding - arrives with its own Host), both sockets want exactly this page's Origin, GET only
ever returns static content, and the page may not be framed.
This module must not import mlx (see tts_worker).
"""
import asyncio
import json
import os
import shutil
import sys
import threading
import time
from urllib.parse import urlparse

from dragoman.i18n import t

PORT = 8780
MT_PORT = 8790   # not the 8090 a terminal session uses; cli.app_env sets it before config is imported
IDLE = 600
WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
_JS = "text/javascript; charset=utf-8"   # module scripts are refused under any other type
STATIC = {"/": ("app.html", "text/html; charset=utf-8"),
          "/js/app-logic.js": ("js/app-logic.js", _JS), "/js/pcm.js": ("js/pcm.js", _JS),
          "/js/capture-worklet.js": ("js/capture-worklet.js", _JS), "/js/player-worklet.js": ("js/player-worklet.js", _JS)}


def request_verdict(host, path, port=PORT):
    """("serve", None), ("redirect", address) or ("forbidden", None) for a request's Host header."""
    if host == f"127.0.0.1:{port}":
        return "serve", None
    if host == f"localhost:{port}":   # another origin to the browser: the microphone grant would not carry over
        return "redirect", f"http://127.0.0.1:{port}{path}"
    return "forbidden", None


def origin_ok(origin, port=PORT):
    """A socket is for the page this service served. A missing Origin is refused too: a browser
    always sends one, and no other program has a reason to drive this."""
    return origin == f"http://127.0.0.1:{port}"


def command(raw):
    """What a message on /control asks for: "install", "retry", "quit", or None."""
    try:
        msg = json.loads(raw)
    except (TypeError, ValueError):
        return None
    what = msg.get("do") if isinstance(msg, dict) else None
    return what if what in ("install", "retry", "quit") else None


def idle_expired(phase, clients, idle_since, now, limit=IDLE):
    """Nobody is looking and nothing is being fetched or loaded for `limit` seconds."""
    if clients or phase in ("installing", "starting"):
        return False
    return now - idle_since >= limit


class State:
    """Where the service is. `on_change` gets the snapshot on every change of phase."""

    def __init__(self, on_change=lambda snap: None):
        self.phase, self.error, self.plan, self.last = "need-setup", None, None, None
        self.failed_at = None   # "setup" | "translation"
        self.missing = self.free = 0
        self.on_change = on_change

    def snapshot(self):
        return dict(kind="state", phase=self.phase, missing_bytes=self.missing, free_bytes=self.free,
                    error=self.error, failed_at=self.failed_at,
                    plan=self.plan, last=self.last)   # plan, last: a page opened mid-download

    def _go(self, phase, error=None):
        self.phase, self.error = phase, error
        self.on_change(self.snapshot())
        return True

    def begin(self, report, missing_bytes, free_bytes):
        self.missing, self.free = missing_bytes, free_bytes
        return self._go("starting" if report["live_ready"] else "need-setup")

    def measure(self, missing_bytes, free_bytes):
        """Again, for a page that opens later: the user may have made room, or part may have arrived."""
        self.missing, self.free = missing_bytes, free_bytes

    def install(self):
        if self.phase not in ("need-setup", "failed"):
            return False
        self.plan = self.last = None
        return self._go("installing")

    def setup_event(self, ev):
        if self.phase != "installing":
            return False
        kind = ev.get("kind")
        if kind == "done":
            return self._go("starting")
        if kind == "failed":
            self.failed_at = "setup"
            return self._go("failed", ": ".join(x for x in (ev.get("path"), ev.get("reason")) if x))
        if kind == "plan":
            self.plan = ev
        else:   # merged: a retry or an unpack carries no total_done, and the bar must not fall to zero
            self.last = {**(self.last or {}), **ev}
        return True

    def mt_ready(self):
        return self.phase == "starting" and self._go("ready")

    def mt_failed(self, text):
        if self.phase != "starting":
            return False
        self.failed_at = "translation"
        return self._go("failed", text)


def _free(path):
    while not os.path.exists(path):
        path = os.path.dirname(path)
    return shutil.disk_usage(path).free


def serve(port=PORT, idle=IDLE):
    from importlib.metadata import version

    import websockets
    from websockets.datastructures import Headers
    from websockets.http11 import Response

    from dragoman import mt_server, setup_models, ws_server
    from dragoman.cli import check_items, check_report
    from dragoman.config import MODELS

    ours = mt_server.MT_PORT != 8090   # never signal the server a terminal session shares
    leaving = threading.Event()

    def stop_translation():
        if ours and mt_server.stop() == "stopped" and os.path.exists(mt_server.pid_file()):
            os.remove(mt_server.pid_file())

    def start_translation():
        stop_translation()   # one left by a run that crashed
        for _ in range(50):
            if mt_server.serving() is None:
                break
            time.sleep(0.2)
        mt_server.ensure(log=lambda *a: None)
        if leaving.is_set():   # quit arrived while it loaded: the stop below ran before there was anything to stop
            stop_translation()

    def log_tail(path, lines=15):
        try:
            with open(path, errors="replace") as f:
                return "".join(f.readlines()[-lines:]).rstrip()
        except OSError:
            return ""

    def measure():
        return setup_models.need(setup_models.select(False), MODELS), _free(MODELS)

    async def main():
        loop = asyncio.get_running_loop()
        controls, tasks = set(), set()
        box = dict(setup=None, live=None, idle_since=loop.time())

        def spawn(coro):
            task = asyncio.ensure_future(coro)
            tasks.add(task)
            task.add_done_callback(tasks.discard)

        def leave():
            raise SystemExit(0)   # from a loop callback: the way SIGTERM ends this process

        async def tell(ws, text):
            try:
                await ws.send(text)
            except websockets.ConnectionClosed:
                pass

        def broadcast(msg):
            text = json.dumps(msg, ensure_ascii=False)
            for ws in list(controls):
                spawn(tell(ws, text))

        async def load():
            try:
                await asyncio.to_thread(start_translation)
                state.mt_ready()
            except Exception as e:   # no binary, the port taken by something else, it died while loading
                tail = log_tail(mt_server.log_file())
                state.mt_failed(str(e) + (f"\n\n{mt_server.log_file()}:\n{tail}" if tail else ""))

        def changed(snap):
            broadcast(snap)
            if snap["phase"] == "starting":
                loop.call_soon(spawn, load())

        state = State(changed)

        async def run_setup():
            try:
                proc = await asyncio.create_subprocess_exec(
                    sys.executable, "-m", "dragoman", "setup", "--json",
                    stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE)
            except OSError as e:
                return state.setup_event(dict(kind="failed", path="", reason=str(e)))
            box["setup"], failed = proc, False
            async for line in proc.stdout:
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                if isinstance(ev, dict):
                    failed |= ev.get("kind") == "failed"
                    if ev.get("kind") not in ("done", "failed"):   # those two change the phase, which tells the page
                        broadcast(ev)
                    state.setup_event(ev)
            code = await proc.wait()
            box["setup"] = None
            if code and not failed:
                state.setup_event(dict(kind="failed", path="", reason=f"setup exited with {code}"))

        async def control(ws):
            controls.add(ws)
            try:
                if state.phase in ("need-setup", "failed"):
                    state.measure(*await asyncio.to_thread(measure))
                await ws.send(json.dumps(state.snapshot(), ensure_ascii=False))
                async for raw in ws:
                    what = command(raw) if isinstance(raw, str) else None
                    if what in ("install", "retry") and state.install():
                        spawn(run_setup())
                    elif what == "quit":
                        loop.call_soon(leave)
            except websockets.ConnectionClosed:
                pass
            finally:
                controls.discard(ws)
                box["idle_since"] = loop.time()

        async def refuse(ws, text):
            await ws.send(json.dumps({"kind": "error", "text": text}, ensure_ascii=False))
            await ws.close(1013, "try again later")

        async def live(ws):
            if state.phase != "ready":
                return await refuse(ws, t("还没准备好。", "Not ready yet."))
            for _ in range(150):   # Stop then Start: the session that just lost its client takes a moment to unload
                if not box["live"] or box["live"].state.name == "OPEN":
                    break
                await asyncio.sleep(0.1)
            if box["live"]:   # each session loads a recognizer and a TTS model of its own
                return await refuse(ws, t("已经有一路同传在进行（另一个标签页？）。", "An interpretation is already running (another tab?)."))
            p, err = ws_server.session_params(ws.request.path, dict(direction="en", layout="mono", voices="pool"))
            if err:
                await ws.send(json.dumps({"kind": "error", "text": err}))
                return await ws.close(1008, err[:120])
            box["live"] = ws
            try:
                await ws_server.session(ws, p["direction"], p["layout"], None, None, None, p["voices"])
            finally:
                box["live"] = None

        async def handler(ws):
            if not origin_ok(ws.request.headers.get("Origin"), port):
                return await ws.close(1008, "this socket is for the page at 127.0.0.1")
            route = {"/control": control, "/live": live}.get(urlparse(ws.request.path).path)
            if route is None:
                return await ws.close(1008, "no such socket")
            await route(ws)

        def http(connection, request):
            verdict, where = request_verdict(request.headers.get("Host"), request.path, port)
            if verdict == "forbidden":
                return connection.respond(403, "this is a private page of the machine it runs on\n")
            if verdict == "redirect":
                return Response(302, "Found", Headers([("Location", where), ("Content-Length", "0")]), b"")
            if request.headers.get("Upgrade", "").lower() == "websocket":
                return None
            path = urlparse(request.path).path
            if path == "/id":
                body, ctype = json.dumps({"app": "dragoman", "version": version("dragoman"), "models": MODELS,
                                          "e2e": bool(os.environ.get("DRAGOMAN_E2E"))}).encode(), "application/json"
            elif path in STATIC:
                name, ctype = STATIC[path]
                with open(os.path.join(WEB, name), "rb") as f:
                    body = f.read()
            else:
                return connection.respond(404, "not found\n")
            return Response(200, "OK", Headers([
                ("Content-Type", ctype), ("Content-Length", str(len(body))), ("Cache-Control", "no-store"),
                ("X-Content-Type-Options", "nosniff"),
                ("Content-Security-Policy", "frame-ancestors 'none'")]), body)   # no other site may frame the page

        async def watch():
            while True:
                await asyncio.sleep(min(5, idle / 2))
                if idle_expired(state.phase, len(controls), box["idle_since"], loop.time(), idle):
                    loop.call_soon(leave)   # not from inside this task: that logs "exception was never retrieved"
                    return

        try:
            async with websockets.serve(handler, "127.0.0.1", port, process_request=http, max_size=None):
                print(f">>> http://127.0.0.1:{port}/", flush=True)
                items = check_items()
                state.begin(check_report(items, "start"), *measure())
                spawn(watch())
                await asyncio.Future()
        finally:   # quit, idle, SIGTERM, Ctrl-C
            leaving.set()
            if box["setup"]:
                try:
                    box["setup"].terminate()
                except ProcessLookupError:   # it ended a moment ago
                    pass
            stop_translation()

    try:
        asyncio.run(main())
    except OSError as e:
        if e.errno not in (48, 98):   # EADDRINUSE on macOS, Linux
            raise
        sys.exit(t(f"端口 {port} 被占用：Dragoman 已经在运行，或者别的程序占着它。",
                   f"port {port} is taken: Dragoman is already running, or another program has it."))
