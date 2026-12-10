"""WebSocket front for LiveInterpreter (needs the `websockets` package). One connection =
one interpretation session.

client -> server   binary: 16 kHz mono int16 PCM, any chunk size; text "EOS" when done
server -> client   text: JSON {"kind": "ready"} once the models are loaded (3 s warm, 12 s cold,
                   measured; every session loads them); audio sent before "ready" is
                   DROPPED - a live source cannot be paused, and queueing it
                   made the first sentences come out 11 s late in one burst;
                   then binary: 24 kHz int16 PCM frames every 100 ms (interleaved stereo for
                   stereo/dual, mono for mono); text: JSON {"kind", "text", "src"}
Query string: ws://host:port/?direction=zh&layout=stereo&voices=speaker overrides the server
defaults (voices: pool / speaker / fixed, see dragoman/voices.py).

Tested 2026-10-09 over a real socket in stereo and mono layouts (a wav streamed at
realtime pace; audio frames and text events received, EOS drained the tail).
"""
import asyncio
import json
from urllib.parse import parse_qs, urlparse

import numpy as np

from dragoman.api import SR_OUT, LiveInterpreter

FRAME = int(0.1 * SR_OUT)


async def _session(ws, direction, layout, clone_audio, clone_text, glossary, voices):
    import websockets
    loop = asyncio.get_running_loop()
    texts = asyncio.Queue()
    li = LiveInterpreter(direction, layout=layout, on_text=lambda ev: loop.call_soon_threadsafe(texts.put_nowait, ev),
                         clone_audio=clone_audio, clone_text=clone_text, glossary=glossary, voices=voices)
    starting = asyncio.create_task(asyncio.to_thread(li.start))  # loads models: off the event loop
    ready = asyncio.Event()

    async def pump_out():
        await starting
        ready.set()
        await ws.send(json.dumps({"kind": "ready"}))
        t = loop.time()
        while True:
            frames = li.read(FRAME)
            await ws.send((np.clip(frames, -1, 1) * 32767).astype("<i2").tobytes())
            while not texts.empty():
                await ws.send(json.dumps(texts.get_nowait(), ensure_ascii=False))
            t += 0.1
            await asyncio.sleep(max(0.0, t - loop.time()))

    out_task = asyncio.create_task(pump_out())
    try:
        async for msg in ws:
            if not ready.is_set():
                continue
            if isinstance(msg, bytes):
                li.feed(np.frombuffer(msg, dtype="<i2").astype(np.float32) / 32768.0)
            elif msg.strip() == "EOS":
                break
        await starting
        li.close(drain=True)
        while li.backlog() > 0.05:
            await asyncio.sleep(0.1)
        await asyncio.sleep(0.3)
    except websockets.ConnectionClosed:
        await starting
        li.close(drain=False)
    finally:
        out_task.cancel()


def serve(host, port, direction, layout, clone_audio=None, clone_text=None, glossary=None, voices=None):
    import websockets

    async def handler(ws):
        q = parse_qs(urlparse(ws.request.path).query)
        await _session(ws, q.get("direction", [direction])[0], q.get("layout", [layout])[0], clone_audio, clone_text,
                       glossary, q.get("voices", [voices])[0])

    async def main():
        async with websockets.serve(handler, host, port, max_size=None):
            print(f">>> ws://{host}:{port}  默认 direction={direction} layout={layout}（?direction=&layout= 可覆盖）", flush=True)
            await asyncio.Future()

    asyncio.run(main())
