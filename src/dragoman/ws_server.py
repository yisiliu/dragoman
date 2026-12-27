"""WebSocket front for LiveInterpreter (needs the `websockets` package). One connection =
one interpretation session.

client -> server   binary: 16 kHz mono int16 PCM, any chunk size; text "EOS" when done;
                   text "CANCEL": drop what has not been heard yet (queued audio, the sentence
                   in progress); text "DIRECTION zh-en": change the languages without a new
                   session (answered by {"kind": "direction", "direction", "target"}, or by
                   {"kind": "error"} for a pair that is not known - the session goes on)
server -> client   text: JSON {"kind": "ready"} once the models are loaded (3 s warm, 12 s cold,
                   measured; every session loads them); audio sent before "ready" is
                   DROPPED - a live source cannot be paused, and queueing it
                   made the first sentences come out 11 s late in one burst;
                   then binary: 24 kHz int16 PCM frames every 100 ms (interleaved stereo for
                   stereo/dual, mono for mono); text: JSON {"kind", "text", "src"}
Query string: ws://host:port/?direction=zh-en&layout=stereo&voices=speaker overrides the server
defaults (voices: pool / speaker / fixed, see dragoman/voices.py). A value that is not known
gets {"kind": "error", "text": ...} and the connection is closed (1008).

Tested 2026-10-09 over a real socket in stereo and mono layouts (a wav streamed at
realtime pace; audio frames and text events received, EOS drained the tail).
"""
import asyncio
import json
import sys
import threading
from urllib.parse import parse_qs, urlparse

import numpy as np

from dragoman import mt_server
from dragoman.api import SR_OUT, LiveInterpreter
from dragoman.i18n import t
from dragoman.langs import choices

FRAME = int(0.1 * SR_OUT)


def control(msg):
    """A text message from the client -> ("eos" | "cancel" | "direction" | "unknown", argument)."""
    words = msg.split()
    if words == ["EOS"]:
        return "eos", None
    if words == ["CANCEL"]:
        return "cancel", None
    if len(words) == 2 and words[0] == "DIRECTION":
        return ("direction", words[1]) if words[1] in ALLOWED["direction"] else ("unknown", words[1])
    return "unknown", msg
ALLOWED = dict(direction=tuple(choices()), layout=("stereo", "dual", "mono"), voices=("pool", "speaker", "fixed"))


def session_params(path, defaults):
    """(params, None) for a connection's request path, or (None, message) when the query asks
    for a value that does not exist."""
    q = parse_qs(urlparse(path).query)
    params = {k: q.get(k, [defaults[k]])[0] for k in ALLOWED}
    for k, allowed in ALLOWED.items():
        if k in q and params[k] not in allowed:
            return None, f"unknown {k}={params[k]!r}: one of {', '.join(allowed)}"
    return params, None


async def session(ws, direction, layout, clone_audio, clone_text, glossary, voices, clone_lang=None, tap=None):
    """tap: something that keeps the session - source(pcm16k), interp(pcm24k, one channel), text(event) -
    such as castrecord.Record. Its text() is called on the interpreter's thread."""
    import websockets
    loop = asyncio.get_running_loop()
    texts = asyncio.Queue()

    def keep(what, *a):
        """A record that can no longer be written (a full disk) ends the record, not the session."""
        nonlocal tap
        try:
            return getattr(tap, what)(*a)
        except Exception as e:
            tap = None
            loop.call_soon_threadsafe(texts.put_nowait, {"kind": "error", "text": t(f"记录写不下去了，同传照常继续：{e}", f"The record can no longer be written; the interpretation goes on: {e}")})

    def heard(ev):
        if tap and ev.get("kind") != "pace":   # how fast the voice goes is not what was said
            keep("text", ev)
        loop.call_soon_threadsafe(texts.put_nowait, ev)
    try:
        li = LiveInterpreter(direction, layout=layout, on_text=heard,
                             clone_audio=clone_audio, clone_text=clone_text, glossary=glossary, voices=voices,
                             clone_lang=clone_lang)
    except ValueError as e:   # a glossary that names nothing: said, as a start that fails is
        await ws.send(json.dumps({"kind": "error", "text": str(e)}, ensure_ascii=False))
        return await ws.close(1011, "the session could not start")
    starting = asyncio.create_task(asyncio.to_thread(li.start))  # loads models: off the event loop
    ready = asyncio.Event()

    async def pump_out():
        try:
            await starting
        except Exception as e:   # no translation server, a model that does not load: say so and hang up,
            #                      or the client waits for a "ready" that never comes with its microphone on
            await ws.send(json.dumps({"kind": "error", "text": str(e)}, ensure_ascii=False))
            await ws.close(1011, "the session could not start")
            return
        ready.set()
        await ws.send(json.dumps({"kind": "ready"}))
        t = loop.time()
        while True:
            frames = li.read(FRAME)
            if tap:
                keep("interp", frames[:, -1] if frames.ndim > 1 else frames)   # stereo: the interpretation is on the right
            await ws.send((np.clip(frames, -1, 1) * 32767).astype("<i2").tobytes())
            while not texts.empty():
                await ws.send(json.dumps(texts.get_nowait(), ensure_ascii=False))
            t += 0.1
            await asyncio.sleep(max(0.0, t - loop.time()))

    async def change(direction):
        """Off the receiving loop: the recognizer takes 1-3 s to change, and audio that arrives
        meanwhile has to be read and dropped (feed() does that), not queued up for the new one."""
        before, mark = (li.direction, li.target), tap and keep("mark")
        try:
            await asyncio.to_thread(li.switch, direction)
            if tap and (li.direction, li.target) != before:
                keep("turned", mark)
            reply = {"kind": "direction", "direction": li.direction, "target": li.target}
        except ValueError as e:   # its recognizer is not installed: the session goes on as it was
            reply = {"kind": "error", "text": str(e)}
        try:
            await ws.send(json.dumps(reply, ensure_ascii=False))
        except websockets.ConnectionClosed:
            pass

    changing = None
    drain = False   # only a client that said EOS is still there to hear the rest
    out_task = asyncio.create_task(pump_out())
    try:
        async for msg in ws:
            if not ready.is_set():
                continue
            if li.error:
                break
            if isinstance(msg, bytes):
                try:
                    pcm = np.frombuffer(msg, dtype="<i2").astype(np.float32) / 32768.0
                    if tap:
                        keep("source", pcm)
                    li.feed(pcm)
                except RuntimeError:   # the recognizer died; li.error is set and its text is queued
                    break
                continue
            what, arg = control(msg)
            if what == "eos":
                drain = True
                break
            if what == "cancel":
                li.cancel()
            elif what == "direction":
                if changing:
                    await changing   # one at a time
                changing = asyncio.create_task(change(arg))
            else:
                await ws.send(json.dumps({"kind": "error", "text": t(f"不认识的指令：{arg}", f"unknown command: {arg}")},
                                         ensure_ascii=False))
        if changing:
            await changing
    except websockets.ConnectionClosed:
        drain = False
    finally:   # every way out unloads the session's models, also an exception
        started = not isinstance((await asyncio.gather(starting, return_exceptions=True))[0], BaseException)
        if changing:   # a client that left in the middle of a change: closing beside it left a recognizer nobody closed
            await asyncio.gather(changing, return_exceptions=True)
        if started:
            # a client that just closed (a page's Stop, a closed tab) used to be drained like one that
            # said EOS: nothing read the queue any more, and the session waited for it to empty for
            # ever with its models loaded
            drain = drain and not li.error
            await asyncio.to_thread(li.close, drain)   # draining takes seconds: other sessions go on meanwhile
            while drain and li.backlog() > 0.05 and not out_task.done():
                await asyncio.sleep(0.1)
            if drain:
                await asyncio.sleep(0.3)
            out_task.cancel()
            try:
                while not texts.empty():   # what was not sent yet, such as why the recognizer died
                    await ws.send(json.dumps(texts.get_nowait(), ensure_ascii=False))
            except websockets.ConnectionClosed:
                pass
        else:
            await asyncio.gather(out_task, return_exceptions=True)   # it is telling the client why


def serve(host, port, direction, layout, clone_audio=None, clone_text=None, glossary=None, voices=None,
          clone_lang=None, warm=False):
    import websockets

    async def handler(ws):
        p, err = session_params(ws.request.path, dict(direction=direction, layout=layout, voices=voices))
        if err:
            await ws.send(json.dumps({"kind": "error", "text": err}))
            await ws.close(1008, err[:120])
            return
        await session(ws, p["direction"], p["layout"], clone_audio, clone_text, glossary, p["voices"], clone_lang)

    async def main():
        async with websockets.serve(handler, host, port, max_size=None) as server:
            bound = server.sockets[0].getsockname()[1]   # port 0: whatever the system gave
            print(f">>> ws://{host}:{bound}  direction={direction} layout={layout}"
                  + t("（?direction=&layout= 可覆盖）", " (?direction=&layout= override them)"), flush=True)
            started = None
            if warm:
                # for a front end that owns this process: load the translation model now (~20 s)
                # and not at the first session, say where to connect, and leave nothing behind
                # when the front end goes away - also when it crashed (its end of stdin closes)
                started = await asyncio.to_thread(mt_server.ensure, log=lambda *a: None)
                print(json.dumps({"kind": "listening", "port": bound}), flush=True)
                loop = asyncio.get_running_loop()

                def leave():
                    raise SystemExit(0)   # from a loop callback: the way SIGTERM ends this process

                def watch():
                    sys.stdin.buffer.read()
                    loop.call_soon_threadsafe(leave)

                # a daemon thread, not to_thread: an executor thread blocked in read() is joined
                # at exit and would keep a SIGTERMed process alive
                threading.Thread(target=watch, daemon=True).start()
            import signal

            def ended():
                raise SystemExit(143)
            # not cli.py's handler, which raises wherever Python happens to be: inside a __del__ that is swallowed
            # and the signal is lost (seen with `dragoman app`, 3 of about 15 runs, 2026-12-24)
            asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, ended)
            try:
                await asyncio.Future()
            finally:   # stdin closed, SIGTERM, Ctrl-C: only a server this process started
                if started:
                    mt_server.end(started)

    asyncio.run(main())
