"""One interpretation, many listeners: `dragoman broadcast` runs a single LiveInterpreter on the
room's audio and serves a web page on the local network where anyone can listen and read.

    http://host:port/                 the listener page (web/listen.html)
    ws://host:port/listen?ch=interp   what the page connects to. ch = interp | source | none
        server -> client  text: {"kind": "hello", "direction", "rates": {channel: Hz}, "recent": [...]}
                          then the interpreter's text events (partial / final / interp), and
                          binary: 8-bit mu-law mono audio of the chosen channel, 100 ms a frame,
                          sent only while there is sound - the page plays silence by itself
        client -> server  text: {"ch": "source"} switches channel
    ws://host:port/?direction=..      the `dragoman serve` protocol, for a client that BRINGS the audio
                                      (the Chrome extension on a meeting tab): 16 kHz int16 in,
                                      24 kHz int16 interpretation and text events back

The audio comes from an input device of this machine (--input-device) or from one such client.
Mu-law and the silence gate keep a listener at 100-190 kbit/s without a codec dependency
(16-bit PCM would be 384); a stalled phone loses its own oldest audio and holds nobody up.
This module must not import mlx (see tts_worker).
"""
import asyncio
import json
import os
import socket
from collections import deque
from urllib.parse import parse_qs, urlparse

import numpy as np

PAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web", "listen.html")
CHANNELS = ("interp", "source", "none")
QUIET = 1e-3   # peak below this is silence: the interpretation is digital silence between units


def ulaw_encode(pcm):
    """float32 [-1, 1] -> G.711 mu-law, one byte a sample."""
    x = np.clip(np.asarray(pcm, np.float32) * 32768.0, -32768, 32767).astype(np.int32)
    mag = np.minimum(np.abs(x), 32635) + 132
    exp = np.floor(np.log2(mag)).astype(np.int32) - 7
    byte = ((x < 0).astype(np.int32) << 7) | (exp << 4) | ((mag >> (exp + 3)) & 0x0F)
    return (~byte & 0xFF).astype(np.uint8).tobytes()


def ulaw_decode(data):
    """The inverse, as the page does it (here for the tests)."""
    u = ~np.frombuffer(data, np.uint8).astype(np.int32) & 0xFF
    mag = ((((u & 0x0F) << 3) + 132) << ((u >> 4) & 7)) - 132
    return (np.where(u & 0x80, -mag, mag) / 32768.0).astype(np.float32)


class Listener:
    def __init__(self, channel, backlog):
        self.channel = channel
        self.audio = deque(maxlen=backlog)   # a stalled connection keeps the newest frames only
        self.texts = []
        self.dropped = 0
        self.wake = asyncio.Event()

    def put_audio(self, payload):
        if len(self.audio) == self.audio.maxlen:
            self.dropped += 1
        self.audio.append(payload)
        self.wake.set()

    def put_text(self, payload):
        self.texts.append(payload)
        self.wake.set()

    def take(self):
        out = self.texts + list(self.audio)
        self.texts = []
        self.audio.clear()
        self.wake.clear()
        return out


class Hub:
    """Fans audio frames and text events out to the listeners. Not thread-safe: call it from
    the event loop."""

    def __init__(self, backlog=20, history=30):
        self.backlog = backlog
        self.listeners = set()
        self.history = deque(maxlen=history)
        self.sounding = {}   # channel -> the previous frame had sound

    def join(self, channel):
        listener = Listener(channel if channel in CHANNELS + ("pcm16",) else "interp", self.backlog)
        self.listeners.add(listener)
        return listener

    def leave(self, listener):
        self.listeners.discard(listener)

    def count(self):
        return len(self.listeners)

    def audio(self, channel, payload):
        for listener in self.listeners:
            if listener.channel == channel:
                listener.put_audio(payload)

    def pcm(self, channel, pcm):
        """A frame of float audio for `channel`, mu-law encoded; silence is not sent, except
        the one frame after sound (a unit's fade-out may end in it)."""
        loud = bool(len(pcm)) and float(np.abs(pcm).max()) >= QUIET
        if loud or self.sounding.get(channel):
            self.audio(channel, ulaw_encode(pcm))
        self.sounding[channel] = loud

    def text(self, event):
        if event.get("kind") != "partial":
            self.history.append(event)
        payload = json.dumps(event, ensure_ascii=False)
        for listener in self.listeners:
            listener.put_text(payload)

    def recent(self):
        return list(self.history)


def lan_address():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))   # no packet is sent: this only picks the outgoing interface
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def serve(host, port, direction, input_device=None, voices=None, glossary=None, clone_audio=None,
          clone_text=None):
    import websockets
    from websockets.datastructures import Headers
    from websockets.http11 import Response

    from dragoman.api import SR_IN, SR_OUT, LiveInterpreter

    frame = int(0.1 * SR_OUT)
    with open(PAGE, "rb") as f:
        page = f.read()

    async def main():
        loop = asyncio.get_running_loop()
        hub = Hub()
        li = LiveInterpreter(direction, layout="mono", voices=voices, glossary=glossary,
                             clone_audio=clone_audio, clone_text=clone_text,
                             on_text=lambda ev: loop.call_soon_threadsafe(hub.text, ev))
        print(">>> 正在加载模型…", flush=True)
        await asyncio.to_thread(li.start)
        bringer = [None]   # the one client that brings the audio, when no input device does

        def on_source(pcm):
            li.feed(pcm)
            hub.pcm("source", pcm)

        mic = None
        if input_device is not None:
            import sounddevice as sd
            mic = sd.InputStream(samplerate=SR_IN, channels=1, dtype="float32", blocksize=SR_IN // 10,
                                 device=input_device,
                                 callback=lambda data, *_: loop.call_soon_threadsafe(on_source, data[:, 0].copy()))
            mic.start()

        async def pump():
            t = loop.time()
            while True:
                pcm = li.read(frame)[:, 0]
                hub.pcm("interp", pcm)
                if bringer[0] is not None:
                    hub.audio("pcm16", (np.clip(pcm, -1, 1) * 32767).astype("<i2").tobytes())
                t += 0.1
                if t < loop.time() - 0.3:   # we stalled: carry on from now instead of sending a burst
                    t = loop.time()
                await asyncio.sleep(max(0.0, t - loop.time()))

        async def send(ws, listener):
            while True:
                await listener.wake.wait()
                for item in listener.take():
                    await ws.send(item)

        async def listen(ws, channel):
            listener = hub.join(channel)
            sender = asyncio.create_task(send(ws, listener))
            try:
                await ws.send(json.dumps({"kind": "hello", "direction": direction, "recent": hub.recent(),
                                          "rates": {"interp": SR_OUT, "source": SR_IN}}, ensure_ascii=False))
                async for msg in ws:
                    if isinstance(msg, str):
                        try:
                            wanted = json.loads(msg).get("ch")
                        except (ValueError, AttributeError):
                            continue
                        if wanted in CHANNELS:
                            listener.channel = wanted
            finally:
                sender.cancel()
                hub.leave(listener)

        async def bring(ws):
            if mic is not None or bringer[0] is not None:
                await ws.close(1013, "this broadcast already has its audio source")
                return
            bringer[0] = ws
            listener = hub.join("pcm16")
            sender = asyncio.create_task(send(ws, listener))
            print(">>> 音源已接入（客户端推流）", flush=True)
            try:
                await ws.send(json.dumps({"kind": "ready"}))
                async for msg in ws:
                    if isinstance(msg, bytes):
                        on_source(np.frombuffer(msg, dtype="<i2").astype(np.float32) / 32768.0)
            finally:
                bringer[0] = None
                sender.cancel()
                hub.leave(listener)
                print(">>> 音源已断开，等待重新接入", flush=True)

        async def handler(ws):
            url = urlparse(ws.request.path)
            try:
                if url.path == "/listen":
                    await listen(ws, parse_qs(url.query).get("ch", ["interp"])[0])
                else:
                    await bring(ws)
            except websockets.ConnectionClosed:
                pass

        def http(connection, request):
            if request.headers.get("Upgrade", "").lower() == "websocket":
                return None
            if urlparse(request.path).path != "/":
                return connection.respond(404, "not found\n")
            return Response(200, "OK", Headers([("Content-Type", "text/html; charset=utf-8"),
                                                ("Content-Length", str(len(page))),
                                                ("Cache-Control", "no-store")]), page)

        async def report():
            while True:
                await asyncio.sleep(30)
                dropped = sum(l.dropped for l in hub.listeners)
                print(f">>> 听众 {hub.count() - (bringer[0] is not None)}，译音排队 {li.backlog():.1f}s"
                      + (f"，慢连接累计丢帧 {dropped}" if dropped else ""), flush=True)

        async with websockets.serve(handler, host, port, process_request=http, max_size=None):
            shown = lan_address() if host in ("0.0.0.0", "") else host
            print(f">>> 听众打开  http://{shown}:{port}/   （同一局域网）", flush=True)
            print(">>> 音源：" + (f"输入设备 {input_device}" if mic is not None else
                                  f"等待客户端推流（把浏览器扩展的服务器地址设为 ws://127.0.0.1:{port}）"), flush=True)
            tasks = [asyncio.create_task(pump()), asyncio.create_task(report())]
            try:
                await asyncio.Future()
            finally:
                for task in tasks:
                    task.cancel()
                if mic is not None:
                    mic.stop()

    asyncio.run(main())
