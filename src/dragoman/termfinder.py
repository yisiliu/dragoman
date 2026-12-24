"""WS /glossary, {"do": "extract"}: a meeting's materials in, candidate terms out. The service's
side of materials.py (a child reads the files) and extract.py (the person's model reads the text).

    -> {"do": "extract", "files": [{"name", "size"}], "text": pasted text}     either or both
    <- {"kind": "go", "file": i}    -> that file, in binary messages of at most 1 MiB
    <- {"kind": "got", "file": i, "bytes": n}   after each of them
    <- {"kind": "progress", "stage": "read", "file": name}
    <- {"kind": "progress", "stage": "ask", "done": n, "total": m}
    <- {"kind": "candidates", "terms": extract.gather(), "notes": [{"name", "why"}], "cut", "failed"}
    -> {"do": "cancel"} at any time after the files; closing the socket is the same
    <- {"kind": "refused", "do": "extract", "code", "detail"} instead, with code "what" (not a
       request), "big", "no-model", "upload", "read", "unreachable", "cancelled"

The uploads live in a private temporary folder for as long as this runs and are never served.
Nothing here keeps a term: the page shows the candidates and a person accepts them.
"""
import asyncio
import json
import os
import shutil
import sys
import tempfile

from dragoman import extract

CHUNK = 1 << 20
MOST_BYTES = 200 << 20
MOST_FILES = 20
MOST_TEXT = 200_000
READ_SECONDS = 120
STALL = 60


class Refuse(Exception):
    def __init__(self, code, detail=""):
        super().__init__(code)
        self.code, self.detail = code, detail


def plan(msg):
    """-> (files, text) of a request, or Refuse."""
    files, text = msg.get("files") or [], msg.get("text") or ""
    if not isinstance(files, list) or not isinstance(text, str) or len(files) > MOST_FILES or not (files or text.strip()):
        raise Refuse("what")
    for f in files:
        if not isinstance(f, dict) or not isinstance(f.get("name"), str) or not f["name"].strip() or len(f["name"]) > 255 \
                or not isinstance(f.get("size"), int) or isinstance(f["size"], bool) or f["size"] <= 0:
            raise Refuse("what")
    if sum(f["size"] for f in files) > MOST_BYTES or len(text) > MOST_TEXT:
        raise Refuse("big")
    return files, text


async def _receive(ws, send, files, text, folder):
    names = []
    for i, f in enumerate(files):
        await send(kind="go", file=i)
        got = 0
        with open(os.path.join(folder, str(i)), "wb") as out:
            while got < f["size"]:
                chunk = await asyncio.wait_for(ws.recv(), STALL)
                if not isinstance(chunk, bytes) or not chunk or got + len(chunk) > f["size"]:
                    raise Refuse("upload")
                await asyncio.to_thread(out.write, chunk)
                got += len(chunk)
                await send(kind="got", file=i, bytes=got)
        names.append(f["name"])
    if text.strip():
        with open(os.path.join(folder, str(len(names))), "w", encoding="utf-8") as out:
            out.write(text)
        names.append("pasted.txt")
    with open(os.path.join(folder, "names.json"), "w", encoding="utf-8") as out:
        json.dump(names, out, ensure_ascii=False)


async def _read(folder, send, hold):
    """The child that reads the files -> its last line."""
    proc = hold["proc"] = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "dragoman.materials", folder,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, limit=64 << 20)
    last = None
    try:
        async with asyncio.timeout(READ_SECONDS):
            async for raw in proc.stdout:
                last = json.loads(raw)
                if "file" in last:
                    await send(kind="progress", stage="read", file=last["file"])
    except (TimeoutError, ValueError):
        last = None
    finally:
        if proc.returncode is None:
            proc.terminate()
        await proc.wait()
    if hold["stop"].is_set():
        raise Refuse("cancelled")
    if not last or not last.get("ok"):
        raise Refuse("read", (last or {}).get("error", "") if isinstance(last, dict) else "")
    return last


async def find(ws, msg, cfg, ask=None):
    """Serve one request on `ws`. cfg: extract.settings.read(). Sends its last message itself."""
    import websockets
    loop = asyncio.get_running_loop()

    async def send(**m):
        try:
            await ws.send(json.dumps(m, ensure_ascii=False))
        except websockets.ConnectionClosed:
            pass
    hold = dict(proc=None, stop=asyncio.Event())
    stopped = [False]   # read from the thread that asks the model
    folder = None
    try:
        files, text = plan(msg)
        if not cfg.get("llm_url"):
            raise Refuse("no-model")
        folder = await asyncio.to_thread(tempfile.mkdtemp, prefix="dragoman-materials-")
        try:
            await _receive(ws, send, files, text, folder)
        except (TimeoutError, OSError) as e:
            raise Refuse("upload", str(e)) from None

        async def work():
            read = await _read(folder, send, hold)
            docs = read["docs"]
            if not docs:
                return dict(kind="candidates", terms=[], notes=read["notes"], cut=read["cut"], failed=0)

            def progress(done, total):
                loop.call_soon_threadsafe(asyncio.ensure_future, send(kind="progress", stage="ask", done=done, total=total))
            try:
                terms, failed = await asyncio.to_thread(extract.run, docs, ask or extract.ask_at(cfg["llm_url"], cfg.get("llm_model", "")),
                                                        progress, lambda: stopped[0])
            except extract.Cancelled:
                raise Refuse("cancelled") from None
            except extract.Unreachable as e:
                raise Refuse("unreachable", str(e)) from None
            if stopped[0]:   # asked to stop while the last piece was with the model
                raise Refuse("cancelled")
            return dict(kind="candidates", terms=terms, notes=read["notes"], cut=read["cut"], failed=failed)

        job = asyncio.ensure_future(work())
        while not job.done():   # the only thing listened for meanwhile is "stop"
            heard = asyncio.ensure_future(ws.recv())
            await asyncio.wait({job, heard}, return_when=asyncio.FIRST_COMPLETED)
            if not heard.done():
                heard.cancel()
                break
            try:
                cancel = json.loads(heard.result()).get("do") == "cancel"
            except websockets.ConnectionClosed:
                cancel = True
            except (ValueError, TypeError, AttributeError):
                cancel = False
            if cancel:
                stopped[0] = True
                hold["stop"].set()
                if hold["proc"] and hold["proc"].returncode is None:
                    hold["proc"].terminate()
                break
        await send(**await job)
    except Refuse as e:
        await send(kind="refused", do="extract", code=e.code, detail=e.detail)
    except websockets.ConnectionClosed:
        pass
    finally:
        if folder:
            await asyncio.to_thread(shutil.rmtree, folder, True)
