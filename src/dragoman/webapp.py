"""`dragoman app`: the interface in a browser, for people who do not use a terminal.

One long-running service on this machine only:

    http://127.0.0.1:8780/         the page (web/app.html and web/js/)
    http://127.0.0.1:8780/id       {"app": "dragoman", "version", "models"}: lets the launcher tell this
                                   service from something else on the port
    ws://127.0.0.1:8780/control    server -> page  {"kind": "state", "phase", "missing_bytes",
                                       "free_bytes", "error", "plan", "last"} at once and on every
                                       change, and the lines of `dragoman setup --json` while the
                                       models download
                                   page -> server  {"do": "install" | "retry" | "quit"}, and about
                                       files {"do": "file-cancel" | "file-clear"},
                                       {"do": "file-delete" | "file-retry" | "file-again", "id"}
    ws://127.0.0.1:8780/live       the `dragoman serve` protocol (ws_server), one session at a time
    ws://127.0.0.1:8780/file       an upload: {"name", "size", "direction"}, answered {"kind": "go",
                                   "id"}; then the file in binary messages of at most 1 MiB, each
                                   answered {"kind": "got", "bytes"} (the page waits for it: a
                                   browser's send() has no backpressure); {"kind": "done", "id"}
                                   when it is whole, and the job starts
    http://127.0.0.1:8780/files/<id>/<interp.m4a | source.m4a | source.srt | interp.srt | meta.json>

phase: need-setup -> installing -> starting (the translation server loads, ~20 s) -> ready;
failed from installing or starting, and "install" tries again from there.

It starts without any model, so the page can show the download. The download is a child process
(`dragoman setup --json`): ending the service ends it, and the next start resumes the partial
files. The service ends when the page says quit, or when no page has been connected for ten
minutes outside a download or a file job (the translation server holds about 18 GB).

A file job (jobs.py) is a child too, `python -m dragoman.filejob <folder>`: it loads MLX, which
this process must not. One thing at a time: `busy` is "live", "upload" or "job", claimed before
the first await of whoever takes it. The child ends when this process does (its stdin closes).

Who may talk to it: a fixed port on this machine is within reach of every web page open in a
browser here. Requests must be addressed to 127.0.0.1:<port> (a name that resolves here - DNS
rebinding - arrives with its own Host), the sockets want exactly this page's Origin, and the page
may not be framed. GET returns static content and, under /files/, the results of a job named by
its random id: same-origin only (Cross-Origin-Resource-Policy, Sec-Fetch-Site), never the upload.
This module must not import mlx (see tts_worker).
"""
import asyncio
import json
import os
import shutil
import subprocess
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
    """What a message on /control asks for: "install", "retry", "quit", "cast-stop", or None."""
    try:
        msg = json.loads(raw)
    except (TypeError, ValueError):
        return None
    what = msg.get("do") if isinstance(msg, dict) else None
    return what if what in ("install", "retry", "quit", "cast-stop") else None


def idle_expired(phase, clients, idle_since, now, limit=IDLE, busy=None):
    """Nobody is looking and nothing is being fetched, loaded or worked on for `limit` seconds."""
    if clients or busy or phase in ("installing", "starting"):
        return False
    return now - idle_since >= limit


class State:
    """Where the service is. `on_change` gets the snapshot whenever anything in it changes;
    `on_phase` gets the phase, and only when the phase does."""

    def __init__(self, on_change=lambda snap: None, on_phase=lambda phase: None):
        self.phase, self.error, self.plan, self.last = "need-setup", None, None, None
        self.failed_at = None   # "setup" | "translation"
        self.missing = self.free = 0
        self.files = dict(busy=None, job=None, files=[], file_ready=False, cast=None, export=None, glossaries=[])   # see tell()
        self.on_change, self.on_phase = on_change, on_phase

    def snapshot(self):
        return dict(kind="state", phase=self.phase, missing_bytes=self.missing, free_bytes=self.free,
                    error=self.error, failed_at=self.failed_at,
                    plan=self.plan, last=self.last,   # plan, last: a page opened mid-download
                    **self.files)

    def tell(self, **files):
        """busy: None | "live" | "upload" | "job" | "room" | "extract" (terms are being looked for in materials); cast: None | "on" | "lost" | "ending" (a broadcast, and
        whether a page is bringing it sound; its address and key are not here - "copy the diagnostics"
        copies this whole); job: jobs.Job.snapshot() of the job under way or
        just ended; files: jobs.scan(); file_ready: check_report()["file_ready"]; export: None | {"id", "state":
        "running" | "done" | "failed", "name" (the file written, in the downloads folder), "error"};
        glossaries: glossaries.listing()."""
        self.files.update(files)
        self.on_change(self.snapshot())

    def _go(self, phase, error=None):
        self.phase, self.error = phase, error
        self.on_change(self.snapshot())
        self.on_phase(phase)
        return True

    def begin(self, report, missing_bytes, free_bytes):
        self.missing, self.free = missing_bytes, free_bytes
        self.files["file_ready"] = bool(report.get("file_ready"))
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

    import numpy as np

    from dragoman import glossaries, jobs, mt_server, room as rooms, setup_models, ws_server
    from dragoman.langs import pair
    from dragoman.cli import check_items, check_report
    from dragoman.config import MODELS

    ours = mt_server.MT_PORT != 8090   # never signal the server a terminal session shares
    root = jobs.files_dir()
    kept = glossaries.folder()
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
        box = dict(setup=None, live=None, idle_since=loop.time(), busy=None, job=None, proc=None, cancelled=False, upload=None, room=None, cast=None, lost=0.0, awake=None)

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

        def entered(phase):
            if phase == "starting":
                loop.call_soon(spawn, load())

        state = State(lambda snap: broadcast(snap), entered)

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
            # what was just downloaded may be what files were waiting for
            report = await asyncio.to_thread(lambda: check_report(check_items(), "start"))
            state.tell(file_ready=bool(report.get("file_ready")))
            if code and not failed:
                state.setup_event(dict(kind="failed", path="", reason=f"setup exited with {code}"))

        def busy(what):
            """Claim or release the one slot, and say so. No await in here or before it."""
            box["busy"] = what
            if what is None:
                box["idle_since"] = loop.time()
            job = box["job"]
            state.tell(busy=what, job=job.snapshot() if job else None, files=jobs.scan(root, busy=held()))

        def held():
            """The folders nothing may remove or offer: the upload arriving, the job being worked on."""
            ids = {box["upload"]} if box["upload"] else set()
            if box["job"] and box["busy"] == "job":
                ids.add(box["job"].id)
            return ids

        async def run_job(job_id, head):
            """box["busy"] is already "job" (or "upload", from the socket that just finished)."""
            folder = jobs.folder_of(root, job_id)
            job = box["job"] = jobs.Job(job_id, str(head.get("name", "")), head["direction"])
            box["cancelled"] = False
            code = proc = None
            blame = "mt"
            try:
                busy("job")
                if not await asyncio.to_thread(mt_server.alive):   # it died since the page loaded
                    await asyncio.to_thread(start_translation)
                blame = "crashed"
                with open(os.path.join(folder, "log.txt"), "ab") as log:
                    proc = box["proc"] = await asyncio.create_subprocess_exec(
                        sys.executable, "-m", "dragoman.filejob", folder,
                        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=log)
                if box["cancelled"]:   # asked for while the translation server was being started
                    proc.terminate()
                try:   # the Mac does not fall asleep in the middle of an hour's work
                    await asyncio.create_subprocess_exec("/usr/bin/caffeinate", "-i", "-w", str(proc.pid))
                except OSError:
                    pass
                async for line in proc.stdout:
                    if job.line(line):
                        broadcast(dict(kind="job", **job.snapshot()))
                code = await proc.wait()
            except Exception as e:   # no translation server, no child, or a line from it that cannot be read
                if proc and proc.returncode is None:
                    proc.terminate()
                    await proc.wait()
                job.result = dict(ok=False, error=blame, detail=str(e))
            box["proc"] = None
            try:
                job.ended(code if code is not None else 1, cancelled=box["cancelled"])
                if box["cancelled"]:
                    jobs.delete(root, job_id)
                    box["job"] = None
                elif job.state == "failed":
                    job.detail = "\n\n".join(x for x in (job.detail, log_tail(os.path.join(folder, "log.txt"))) if x)
            finally:   # whatever happened, the slot is free again
                busy(None)

        async def again(ws, job_id):
            """A broadcast's original sound as a file job (jobs.again); the page that asked is told when it cannot be."""
            async def no(code):
                await tell(ws, json.dumps({"kind": "refused", "do": "file-again", "code": code}))
            if box["busy"] or state.phase != "ready" or not state.files["file_ready"]:
                return await no("busy" if box["busy"] else "not-ready")
            box["busy"] = "job"   # no await since the test above
            into = jobs.new(root)
            box["upload"] = into[0]   # until it is a job: a scan would take the folder for an upload that never finished
            try:
                made = await asyncio.to_thread(jobs.again, root, job_id, t(" · 整理稿", " · second pass"), None, into)
            except Exception:   # the disk filled up while it was copied
                made = None
            box["upload"] = None
            if made is None:
                jobs.delete(root, into[0])
                busy(None)
                return await no("failed")
            await run_job(*made)

        async def export(job_id, source, interp):
            """Not the one slot's business: no model is used, a live session may go on beside it."""
            from dragoman import filejob
            from dragoman.media import MediaError
            state.tell(export=dict(id=job_id, state="running", name=None, error=None))
            try:
                box["exported"] = await asyncio.to_thread(filejob.export, jobs.folder_of(root, job_id), filejob.exports_dir(), source, interp)
                state.tell(export=dict(id=job_id, state="done", name=os.path.basename(box["exported"]), error=None))
            except (MediaError, OSError, ValueError, KeyError) as e:
                state.tell(export=dict(id=job_id, state="failed", name=None, error=getattr(e, "code", None) or str(e)[:200]))

        def job_command(what, job_id, raw=None):
            if what == "file-export":
                done = any(f["id"] == job_id and f["state"] == "done" for f in state.files["files"])
                if done and (state.files["export"] or {}).get("state") != "running":
                    spawn(export(job_id, *jobs.volumes(raw)))
            elif what == "file-reveal":
                if box.get("exported") and os.path.exists(box["exported"]):   # ours, never a path from the request
                    subprocess.Popen(["/usr/bin/open", "-R", box["exported"]])
            elif what == "file-cancel" and box["busy"] == "job":
                box["cancelled"] = True
                try:
                    if box["proc"]:
                        box["proc"].terminate()
                except ProcessLookupError:
                    pass
            elif what == "file-clear" and not box["busy"]:
                box["job"] = None
                busy(None)
            elif what == "file-delete" and jobs.delete(root, job_id, busy=held()):
                if box["job"] and box["job"].id == job_id:
                    box["job"] = None
                state.tell(job=box["job"].snapshot() if box["job"] else None, files=jobs.scan(root, busy=held()))
            elif what == "file-retry" and not box["busy"] and state.phase == "ready" and state.files["file_ready"]:
                folder = jobs.folder_of(root, job_id)
                head = jobs._json(os.path.join(folder, "job.json"))
                if head and head.get("direction") in jobs.DIRECTIONS and not os.path.exists(os.path.join(folder, "meta.json")):
                    box["busy"] = "job"
                    spawn(run_job(job_id, head))

        async def control(ws):
            controls.add(ws)
            try:
                if state.phase in ("need-setup", "failed"):
                    state.measure(*await asyncio.to_thread(measure))
                if box["job"]:   # the clock in it has moved on
                    state.files["job"] = box["job"].snapshot()
                state.files["glossaries"] = await asyncio.to_thread(glossaries.listing, kept)   # `dragoman glossary` may have written since
                await ws.send(json.dumps(state.snapshot(), ensure_ascii=False))
                async for raw in ws:
                    what = command(raw) if isinstance(raw, str) else None
                    if what in ("install", "retry") and state.install():
                        spawn(run_setup())
                    elif what == "quit":
                        loop.call_soon(leave)
                    elif what == "cast-stop":
                        if box["cast"] is not None:
                            await box["cast"].close(1000, "stopped")   # its handler sees the room gone and frees nothing twice
                        await end_room()
                    elif isinstance(raw, str) and (about := jobs.file_command(raw)):
                        if about[0] == "file-again":
                            spawn(again(ws, about[1]))
                        else:
                            job_command(*about, raw)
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
            await unloading()
            if box["busy"] == "live":   # each session loads a recognizer and a TTS model of its own
                return await refuse(ws, t("已经有一路同传在进行（另一个标签页？）。", "An interpretation is already running (another tab?)."))
            if box["busy"]:
                return await refuse(ws, taken())
            p, err = ws_server.session_params(ws.request.path, dict(direction="en", layout="mono", voices="pool"))
            if err:
                await ws.send(json.dumps({"kind": "error", "text": err}))
                return await ws.close(1008, err[:120])
            named, err = await glossary_of(ws)
            if err:
                return
            terms = named and named["terms"]
            if box["busy"]:   # taken while the glossary was read
                return await refuse(ws, taken())
            box["live"] = ws
            box["busy"] = "live"
            rec = None
            try:
                busy("live")
                if "record=1" in urlparse(ws.request.path).query.split("&"):   # kept like a broadcast's: an entry of the file list
                    from dragoman import castrecord
                    when, (source, target) = time.strftime("%m-%d %H:%M"), pair(p["direction"])
                    rec = castrecord.Record(jobs.new(root)[1], t(f"同传 {when}", f"Interpretation {when}"), source, target)
                    jobs.keep_terms(rec.folder, glossaries.pairs(terms or [], source, target))   # for jobs.again
                await ws_server.session(ws, p["direction"], p["layout"], None, None, terms, p["voices"], tap=rec)
            finally:
                box["live"] = None
                if rec:
                    busy("keep")   # an hour's sound takes a while to pack: the page says what it is waiting for
                    await keep_record(rec)
                busy(None)

        async def keep_record(rec):
            """A session's record becomes an entry of the file list; nothing is left of one in which nothing was said."""
            from dragoman import castrecord
            rec.close()
            try:
                await asyncio.to_thread(castrecord.finish, rec.folder)
            except Exception as e:   # the sound and the text stay in the folder; the next start tries again
                print(f">>> the session's record was not finished: {e}", flush=True)

        async def glossary_of(ws):
            """-> (the glossary the request names or None, whether it was refused)."""
            found, err = await asyncio.to_thread(glossaries.asked, ws.request.path, kept)
            if err:
                await ws.send(json.dumps({"kind": "error", "code": "glossary", "text": t("这本术语已经不在了。", "That glossary is no longer there.")}, ensure_ascii=False))
                await ws.close(1008, "no such glossary")
            return found, err

        async def glossary(ws):
            """WS /glossary: glossaries.command(), one reply a message; a change is told to every page.
            Also {"do": "settings", "llm_url"?, "llm_model"?} -> {"kind": "settings", "llm_url", "llm_model",
            "outside": the host the materials' text would leave this computer for, or null}, and
            {"do": "extract", ...} (termfinder.py), which takes the one slot: the person's model
            works on the GPU the interpretation needs."""
            from dragoman import extract, termfinder

            async def one(raw):
                if isinstance(raw, bytes):   # a piece of an upload that was stopped while it was on its way
                    return
                try:
                    msg = json.loads(raw)
                    do = msg.get("do")
                except (ValueError, TypeError, AttributeError):
                    msg = do = None
                if do == "settings":
                    try:
                        cfg = await asyncio.to_thread(lambda: extract.settings.write(**{k: msg[k] for k in extract.settings.KEYS if k in msg}))
                        await ws.send(json.dumps(dict(cfg, kind="settings", outside=extract.outside(cfg["llm_url"]) if cfg["llm_url"] else None), ensure_ascii=False))
                    except (ValueError, OSError) as e:
                        await ws.send(json.dumps(dict(kind="refused", do="settings", code="url", detail=str(e))))
                    return
                if do == "extract":
                    if box["busy"]:
                        await ws.send(json.dumps(dict(kind="refused", do="extract", code="busy", detail=taken()), ensure_ascii=False))
                        return
                    box["busy"] = "extract"   # before any await
                    try:
                        busy("extract")
                        await termfinder.find(ws, msg, await asyncio.to_thread(extract.settings.read), other=one)
                    finally:
                        busy(None)
                    return
                reply, changed = await asyncio.to_thread(glossaries.command, kept, raw)
                await ws.send(json.dumps(reply, ensure_ascii=False))
                if changed:
                    state.tell(glossaries=await asyncio.to_thread(glossaries.listing, kept))
            try:
                async for raw in ws:
                    await one(raw)
            except websockets.ConnectionClosed:
                pass

        def taken():
            """Why the one slot is not free, in words."""
            return {"room": t("正在广播。停止广播后再开始。", "A broadcast is running. Stop it first."),
                    "live": t("已经有一路同传在进行（另一个标签页？）。", "An interpretation is already running (another tab?)."),
                    "extract": t("正在从材料里找术语，做完再开始。", "Terms are being looked for in the materials; start when that is done."),
                    "keep": t("正在保存刚才那一场的记录，马上就好。", "The record of the session just ended is being saved. One moment.")
                    }.get(box["busy"], t("正在翻译一个文件，做完再开始。", "A file is being interpreted; start when it is done."))

        async def open_room(direction, record=True, terms=None, voices="pool"):
            from dragoman.api import LiveInterpreter
            from dragoman.broadcast import lan_address
            at = os.environ.get("DRAGOMAN_ROOM_HOST") or await asyncio.to_thread(lan_address)   # the variable: tests, offline
            if at == "127.0.0.1" and not os.environ.get("DRAGOMAN_ROOM_HOST"):
                raise RuntimeError(t("这台电脑没有连上局域网，别人连不进来。连上 Wi-Fi 再试。",
                                     "This computer is not on a local network, so nobody could connect. Join the Wi-Fi and try again."))
            room = rooms.Room()

            def heard(ev):   # on the interpreter's thread
                if ev.get("kind") == "pace":   # the host reads it in the stats; it is not text for the listeners or the record
                    return
                if room.record:
                    room.record.text(ev)
                loop.call_soon_threadsafe(room.hub.text, ev)
            li = LiveInterpreter(direction, layout="mono", voices=voices, on_text=heard, glossary=terms)
            try:   # a start that fails half-way has already loaded the voice
                await asyncio.to_thread(li.start)
                room.li = li
                await room.open(at)
                if record:   # kept as an entry of the file list: played and downloaded there when the broadcast is over
                    from dragoman import castrecord
                    when = time.strftime("%m-%d %H:%M")
                    room.record = castrecord.Record(jobs.new(root)[1], t(f"广播 {when}", f"Broadcast {when}"), li.direction, li.target)
                    jobs.keep_terms(room.record.folder, glossaries.pairs(terms or [], li.direction, li.target))   # for jobs.again
            except Exception:
                room.li = None
                try:
                    await asyncio.to_thread(li.close, False)
                except Exception:   # it had not got far enough to have anything to close; the first error is the one to tell
                    pass
                raise
            try:   # no audio runs with the display asleep, and a lectern laptop is not touched for an hour
                box["awake"] = await asyncio.create_subprocess_exec("/usr/bin/caffeinate", "-d", "-w", str(os.getpid()))
            except OSError:
                pass
            return room

        async def end_room():
            room, box["room"] = box["room"], None
            if room is None:
                return
            if box["awake"]:
                try:
                    box["awake"].terminate()
                except ProcessLookupError:
                    pass
                box["awake"] = None
            state.tell(cast="ending")   # closing says what was heard first: up to 30 s in which this is neither on nor lost
            await room.close()
            rec, room.record = room.record, None
            if rec:
                await keep_record(rec)
            state.files["cast"] = None
            busy(None)

        async def grace(room):
            """The page that brought the sound is gone: the door stays open this long for it to come back."""
            await asyncio.sleep(rooms.GRACE)
            if box["room"] is room and box["cast"] is None and loop.time() - box["lost"] >= rooms.GRACE - 0.5:
                await end_room()

        async def cast(ws):
            """WS /room?direction=..: the host's page brings the microphone (16 kHz int16) and gets back
            {"kind": "ready", "address", "qr", ...}, then text events and {"kind": "stats"} twice a
            second - no audio: the host does not listen. "STOP" ends the broadcast (and see Room.said); a connection that
            just closes leaves it waiting (rooms.GRACE) for a page to connect again."""
            if state.phase != "ready":
                return await refuse(ws, t("还没准备好。", "Not ready yet."))
            await unloading()
            room = box["room"]
            if room is not None and box["cast"] is not None:
                return await refuse(ws, t("这场广播已经有声音来源了（另一个标签页？）。", "This broadcast already has its source (another tab?)."))
            if room is None:
                if box["busy"]:
                    return await refuse(ws, taken())
                p, err = ws_server.session_params(ws.request.path, dict(direction="en", layout="mono", voices="pool"))
                if err:
                    await ws.send(json.dumps({"kind": "error", "text": err}))
                    return await ws.close(1008, err[:120])
                named, err = await glossary_of(ws)
                if err:
                    return
                if box["busy"]:   # taken while the glossary was read
                    return await refuse(ws, taken())
                box["busy"], box["cast"] = "room", ws   # before any await
                try:
                    busy("room")
                    room = box["room"] = await open_room(p["direction"], "record=0" not in urlparse(ws.request.path).query.split("&"), named and named["terms"], p["voices"])
                    room.glossary = named and named["id"]
                except Exception as e:
                    box["cast"] = None
                    busy(None)
                    await tell(ws, json.dumps({"kind": "error", "text": str(e)}, ensure_ascii=False))
                    return await ws.close(1011, "the broadcast could not start")
            box["cast"] = ws
            state.tell(cast="on")
            listener = room.hub.join("host")
            stop = False

            async def out():
                # glossary: the one this broadcast was started with, whatever the page now connecting had chosen
                await ws.send(json.dumps(dict(room.access(), kind="ready", glossary=getattr(room, "glossary", None)), ensure_ascii=False))
                while True:
                    await ws.send(json.dumps(room.stats()))
                    try:
                        await asyncio.wait_for(listener.wake.wait(), 0.5)
                    except TimeoutError:
                        pass
                    for item in listener.take():
                        await ws.send(item)
            sender = asyncio.ensure_future(out())
            try:
                async for msg in ws:
                    if isinstance(msg, bytes):
                        try:
                            await room.feed(np.frombuffer(msg, dtype="<i2").astype(np.float32) / 32768.0)
                        except ValueError:   # half a sample: not ours
                            continue
                        except RuntimeError as e:   # the recognizer or the voice died
                            await tell(ws, json.dumps({"kind": "error", "text": str(e)}, ensure_ascii=False))
                            stop = True
                            break
                    elif room.said(msg) == "stop":   # the rest it does itself: skip to now, another direction, the hall's screen
                        stop = True
                        break
            except websockets.ConnectionClosed:
                pass
            finally:
                sender.cancel()
                room.hub.leave(listener)
                box["cast"] = None
                if box["room"] is room:
                    if stop or leaving.is_set():
                        await end_room()
                    else:
                        box["lost"] = loop.time()
                        state.tell(cast="lost")
                        spawn(grace(room))

        async def unloading():
            """Stop then Start, or Stop then a file: the session that just lost its client takes a moment to unload."""
            for _ in range(150):
                if not box["live"] or box["live"].state.name == "OPEN":
                    break
                await asyncio.sleep(0.1)

        async def upload(ws):
            if state.phase != "ready" or not state.files["file_ready"]:
                return await refuse(ws, t("还没准备好。", "Not ready yet."))
            await unloading()
            if box["busy"]:
                return await refuse(ws, t("Dragoman 正忙：一次只做一件事。", "Dragoman is busy: one thing at a time."))
            box["busy"] = "upload"
            folder = job_id = None

            def recv():   # a page that stops sending must not hold the slot for ever
                return asyncio.wait_for(ws.recv(), 60)
            try:
                busy("upload")
                head, why = jobs.header(await recv())
                if head is None:
                    return await ws.close(1008, f"bad upload header: {why}")
                if not jobs.room(head["size"], await asyncio.to_thread(_free, root)):
                    await ws.send(json.dumps({"kind": "error", "code": "disk"}))
                    return await ws.close(1008, "not enough disk space")
                terms = None
                if head.get("glossary"):
                    found = await asyncio.to_thread(glossaries.read, kept, head["glossary"])
                    if found is None:
                        await ws.send(json.dumps({"kind": "error", "code": "glossary"}))
                        return await ws.close(1008, "no such glossary")
                    source, target = pair(head["direction"])
                    terms = glossaries.pairs(found["terms"], source, target)
                job_id, folder = await asyncio.to_thread(jobs.new, root)
                box["upload"] = job_id
                await ws.send(json.dumps({"kind": "go", "id": job_id}))
                got = 0
                with open(os.path.join(folder, "source"), "wb") as f:
                    while got < head["size"]:
                        chunk = await recv()
                        if not isinstance(chunk, bytes) or not chunk or got + len(chunk) > head["size"]:
                            return await ws.close(1008, "not the file that was announced")
                        await asyncio.to_thread(f.write, chunk)
                        got += len(chunk)
                        await ws.send(json.dumps({"kind": "got", "bytes": got}))
                await asyncio.to_thread(jobs.seal, folder, head, terms)
                await ws.send(json.dumps({"kind": "done", "id": job_id}))
                box["busy"] = "job"   # no await between here and the task: the slot never shows free
                spawn(run_job(job_id, head))
            except websockets.ConnectionClosed:   # the page went away mid-upload
                pass
            except TimeoutError:
                await ws.close(1008, "the upload stalled")
            except OSError as e:   # the disk filled up
                await tell(ws, json.dumps({"kind": "error", "code": "disk", "text": str(e)}))
            finally:
                box["upload"] = None
                if box["busy"] == "upload":
                    if folder:
                        await asyncio.to_thread(jobs.delete, root, job_id)
                    busy(None)

        async def handler(ws):
            if not origin_ok(ws.request.headers.get("Origin"), port):
                return await ws.close(1008, "this socket is for the page at 127.0.0.1")
            route = {"/control": control, "/live": live, "/file": upload, "/room": cast, "/glossary": glossary}.get(urlparse(ws.request.path).path)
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
            elif (result := jobs.served(root, path)) and jobs.same_site(request.headers.get("Sec-Fetch-Site")):
                with open(result[0], "rb") as f:   # tens of MB at most: the page takes it whole, as a Blob
                    body, ctype = f.read(), result[1]
            else:
                return connection.respond(404, "not found\n")
            return Response(200, "OK", Headers([
                ("Content-Type", ctype), ("Content-Length", str(len(body))), ("Cache-Control", "no-store"),
                ("X-Content-Type-Options", "nosniff"), ("Cross-Origin-Resource-Policy", "same-origin"),
                ("Content-Security-Policy", "frame-ancestors 'none'")]), body)   # no other site may frame the page

        async def watch():
            seen = None
            while True:
                await asyncio.sleep(min(5, idle / 2))
                try:   # a glossary put or deleted from the command line: the pages that are open hear of it
                    now = os.stat(kept).st_mtime_ns
                except OSError:
                    now = None
                if now != seen and controls:
                    found = await asyncio.to_thread(glossaries.listing, kept)
                    if found != state.files["glossaries"]:
                        state.tell(glossaries=found)
                seen = now
                if idle_expired(state.phase, len(controls), box["idle_since"], loop.time(), idle, box["busy"]):
                    loop.call_soon(leave)   # not from inside this task: that logs "exception was never retrieved"
                    return

        # cli.py turns SIGTERM into SystemExit from a signal handler, which Python runs between any two
        # bytecodes - also inside a __del__, where every exception is swallowed ("Exception ignored in
        # _SelectorTransport.__del__ ... SystemExit: 143"). The signal was then simply lost and the
        # service stayed, translation server and all: 3 of about 15 runs of bench/cast_e2e.py, each
        # right after a broadcast had closed its listeners' connections. As a loop callback it cannot
        # land inside anything.
        import signal
        loop.add_signal_handler(signal.SIGTERM, leave)
        try:
            async with websockets.serve(handler, "127.0.0.1", port, process_request=http, max_size=2 * jobs.CHUNK):
                print(f">>> http://127.0.0.1:{port}/", flush=True)
                items = check_items()
                state.files["files"] = jobs.scan(root)   # also clears what a crash left of an upload
                state.files["glossaries"] = glossaries.listing(kept)
                state.begin(check_report(items, "start"), *measure())
                spawn(watch())

                async def recover():   # a broadcast whose service died before its record was finished
                    from dragoman import castrecord
                    if await asyncio.to_thread(castrecord.recover, root):
                        state.tell(files=jobs.scan(root, busy=held()))
                spawn(recover())
                await asyncio.Future()
        finally:   # quit, idle, SIGTERM, Ctrl-C
            leaving.set()
            for child in (box["setup"], box["proc"], box["awake"]):   # the job child would also go when its stdin closes
                if child:
                    try:
                        child.terminate()
                    except ProcessLookupError:   # it ended a moment ago
                        pass
            room, box["room"] = box["room"], None
            if room and room.li:   # its recognizer and voice are processes this one would wait for
                li, room.li = room.li, None
                li.close(False)
            stop_translation()

    try:
        asyncio.run(main())
    except OSError as e:
        if e.errno not in (48, 98):   # EADDRINUSE on macOS, Linux
            raise
        sys.exit(t(f"端口 {port} 被占用：Dragoman 已经在运行，或者别的程序占着它。",
                   f"port {port} is taken: Dragoman is already running, or another program has it."))
