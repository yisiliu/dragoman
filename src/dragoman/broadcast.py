"""One interpretation, many listeners: `dragoman broadcast` runs a single LiveInterpreter on the
room's audio and serves a web page on the local network where anyone can listen and read.

    http://host:port/                 the listener page (web/listen.html)
    ws://host:port/listen?ch=interp   what the page connects to. ch = interp | source | none
        server -> client  text: {"kind": "hello", "direction", "target", "rates": {channel: Hz}, "recent": [...]}
                          (direction = the language heard, target = the one spoken)
                          then the interpreter's text events (partial / final / interp), and
                          binary: 8-bit mu-law mono audio of the chosen channel, 100 ms a frame,
                          sent only while there is sound - the page plays silence by itself
        client -> server  text: {"ch": "source"} switches channel
    http://127.0.0.1:port/host        the host's page (web/host.html): the QR code to join, who is
                                      listening, the level of the source. This machine only.
    ws://127.0.0.1:port/host          what it connects to: the text events, and four times a second
        server -> client  text: {"kind": "stats", "listeners": {channel: n}, "source", "in", "out",
                          "queued", "dropped", "loading", "fault", "error", "slow"}, and {"kind": "access", ...}
                          (address, QR code, every setting and its choices) at the start and on a change
        client -> server  text: {"set": "direction"|"voices"|"glossary"|"device"|"key"|"stage", "value": ...}
                          (see command()). Listeners are told with {"kind": "heading", "direction",
                          "target", "stage"}; hello carries the same three fields.
    ws://host:port/?direction=..      the `dragoman serve` protocol, for a client that BRINGS the audio
                                      (the Chrome extension on a meeting tab): 16 kHz int16 in,
                                      24 kHz int16 interpretation and text events back

The audio comes from an input device of this machine (--input-device) or from one such client.
Who may do what: a client may only BRING the audio from this machine itself (loopback) - anyone
on the network could otherwise become the source of the room's interpretation. Listening is open
to the network unless a key is set (--key): then the page and /listen want ?key=..., and the
address printed for the listeners carries it. The key travels in clear text over http: it keeps
out people who were not given the address, not somebody who can read the network.
Mu-law and the silence gate keep a listener at 100-190 kbit/s without a codec dependency
(16-bit PCM would be 384); a stalled phone loses its own oldest audio and holds nobody up.
This module must not import mlx (see tts_worker).
"""
import asyncio
import io
import json
import math
import os
import signal
import socket
import time
from collections import deque
from urllib.parse import parse_qs, quote, urlparse

import numpy as np

from dragoman.i18n import t

WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
PAGE = os.path.join(WEB, "listen.html")
CHANNELS = ("interp", "source", "none")
QUIET = 1e-3   # peak below this is silence: the interpretation is digital silence between units
VOICES = ("pool", "speaker", "fixed")
STAGE_SIZES = (0.6, 0.72, 0.85, 1, 1.2, 1.45, 1.75)   # the type sizes of the hall's screen (listen.html has the same list)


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
        if len(self.texts) > 500:   # a connection that stopped reading: the newest are what it needs when it wakes
            del self.texts[:-500]
        self.wake.set()

    def take(self):
        out = self.texts + list(self.audio)
        self.texts = []
        self.audio.clear()
        self.wake.clear()
        return out


OVER = 4000    # the close code a listener gets when the host ends the broadcast (listen.html reads it)

class Hub:
    """Fans audio frames and text events out to the listeners. Not thread-safe: call it from
    the event loop."""

    def __init__(self, backlog=20, history=30, kept=600):
        self.backlog = backlog
        self.listeners = set()
        self.latest = history                # what someone new is shown
        self.history = deque(maxlen=kept)    # what someone coming back can be given: about ten minutes of talk
        # every settled piece of text has a number, so that a page whose socket was away (a locked phone goes on
        # playing over WebRTC while its page sleeps) can ask for what it missed. Started from the clock: a page that
        # outlives a restart must not hold a number higher than the new ones.
        self.n = int(time.time() * 1000)
        self.sounding = {}   # channel -> the previous frame had sound

    def join(self, channel):
        listener = Listener(channel if channel in CHANNELS + ("pcm16", "host", "screen") else "interp", self.backlog)
        self.listeners.add(listener)
        return listener

    def leave(self, listener):
        self.listeners.discard(listener)

    def count(self):
        return len(self.listeners)

    def census(self):
        """How many people listen to what. The audio source and the host's page are not listeners."""
        return {ch: sum(l.channel == ch for l in self.listeners) for ch in CHANNELS}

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
            self.n += 1
            event = dict(event, n=self.n)
            self.history.append(event)
        payload = json.dumps(event, ensure_ascii=False)
        for listener in self.listeners:
            listener.put_text(payload)

    def notify(self, event):
        """A change of the settings, for the pages: not text, so not replayed to latecomers, and
        not for the client that brings the audio."""
        payload = json.dumps(event, ensure_ascii=False)
        for listener in self.listeners:
            if listener.channel != "pcm16":
                listener.put_text(payload)

    def recent(self, after=None):
        """after: the number of the last text a page has (None: it has none)."""
        if after is not None and after <= self.n:
            return [e for e in self.history if e["n"] > after]
        return list(self.history)[-self.latest:]


def seats_for(ip, limit=200):
    """The WebRTC side of a broadcast (rtc.Seats), or None where aiortc is not installed (an install
    from before it was a dependency): mu-law over the socket for everybody then."""
    try:
        from dragoman import rtc
        return rtc.Seats(ip, limit)
    except ImportError:
        return None


def more_files(want=4096):
    """A socket and a UDP port a listener; launchd hands a process 256 descriptors."""
    try:
        import resource
        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        want = want if hard == resource.RLIM_INFINITY else min(want, hard)
        if soft < want:
            resource.setrlimit(resource.RLIMIT_NOFILE, (want, hard))
    except (ImportError, ValueError, OSError):
        pass


async def attend(ws, hub, seats, query, hello, joined=None):
    """One listener's socket, from hello to its end: text, the mu-law of the channel it chose, and
    the negotiation of a WebRTC connection that then carries the sound instead (seats: rtc.Seats or
    None). query: the parsed query string. hello(sid, after) -> the first message (after: the last text the page has, or None). joined(listener): told
    once, for whoever keeps a book of sockets."""
    import secrets
    channel = query.get("ch", ["interp"])[0]
    channel = channel if channel in CHANNELS else "interp"
    if query.get("screen") and channel == "none":   # the hall's screen shows the text to the room: it is not somebody listening
        channel = "screen"
    sid = query.get("sid", [""])[0]
    listener = hub.join(channel)
    seat = seats.claim(sid, ws, listener) if seats else None
    if seat:
        channel = seat.channel
    else:
        sid = secrets.token_urlsafe(6)
    if joined:
        joined(listener)

    async def send():
        while True:
            await listener.wake.wait()
            for item in listener.take():
                await ws.send(item)
    sender = asyncio.ensure_future(send())
    try:
        after = query.get("after", [""])[0]
        await ws.send(hello(sid, int(after) if after.isdigit() else None))
        async for msg in ws:
            if not isinstance(msg, str):
                continue
            try:
                said = json.loads(msg)
                wanted, rtc = said.get("ch"), said.get("rtc")
            except (ValueError, AttributeError):
                continue
            if wanted in CHANNELS:
                channel = wanted
            if rtc == "offer":
                try:
                    if not seats:
                        raise ValueError("no WebRTC here")
                    listener.put_text(json.dumps({"kind": "rtc", "sdp": await seats.offer(sid, said.get("sdp"), channel, ws, listener)}))
                except Exception as e:   # the page then takes the sound from this socket
                    listener.put_text(json.dumps({"kind": "rtc", "no": str(e)[:80]}))
            elif rtc == "bye" and seats:
                seats.drop(sid, ws)
            seat = seats.all.get(sid) if seats else None
            if seat and seat.ws is ws:
                seat.channel = channel
            listener.channel = "none" if seat else channel
    finally:
        sender.cancel()
        hub.leave(listener)
        if seats:
            seats.left(sid, ws)


class Meter:
    """The peak of a stream since it was last read, and for how long it has carried no signal.
    That time is counted in the stream's own samples: no audio arriving at all is not silence."""

    def __init__(self, rate):
        self.rate = rate
        self.peak = 0.0
        self.quiet = 0

    def add(self, pcm):
        peak = float(np.abs(pcm).max()) if len(pcm) else 0.0
        self.peak = max(self.peak, peak)
        self.quiet = 0 if peak >= QUIET else self.quiet + len(pcm)

    def take(self):
        peak, self.peak = self.peak, 0.0
        return {"db": round(20 * math.log10(max(peak, 1e-5)), 1), "quiet": round(self.quiet / self.rate, 1)}


def join_code(address):
    """The listener address as a QR code: (inline SVG for the host's page, text for the terminal).
    Two empty strings where segno is missing (an install made before it became a dependency)."""
    try:
        import segno
    except ImportError:
        return "", ""
    code = segno.make(address, error="m")
    lines = io.StringIO()
    code.terminal(out=lines, compact=True, border=2)
    return code.svg_inline(border=2, dark="#1c1814", light="#f6f1e7", omitsize=True), lines.getvalue()


def is_loopback(host):
    return host in ("127.0.0.1", "::1", "::ffff:127.0.0.1", "localhost")


def source_origin_ok(origin):
    """Who may bring the audio, besides having to connect from this machine: a program (no Origin
    header) or a browser extension. Any web page open in a browser on the host can reach
    127.0.0.1 too, and would otherwise be able to make itself the room's source."""
    return origin is None or origin.startswith("chrome-extension://")


def host_origin_ok(origin):
    """The host's page is for the person running the broadcast: a program, or a page this server
    itself served to this machine - not some other page open in a browser here."""
    return origin is None or is_loopback(urlparse(origin).hostname or "")


def command(raw):
    """A request from the host's page, checked: (what, value), or None for anything else."""
    try:
        msg = json.loads(raw)
        what, value = msg["set"], msg.get("value")
    except (ValueError, TypeError, KeyError, AttributeError):
        return None
    if what == "direction":
        from dragoman.langs import PAIRS
        return (what, value) if value in ["-".join(p) for p in PAIRS] else None
    if what == "voices":
        return (what, value) if value in VOICES else None
    if what == "glossary":
        if not value:
            return what, None
        from dragoman.glossaries import ID   # a file that is there, or the id of a kept glossary (missing: said when it is loaded)
        return (what, value) if isinstance(value, str) and (os.path.isfile(value) or ID.fullmatch(value)) else None
    if what == "device":
        return (what, value) if value is None or type(value) is int else None
    if what == "key":
        if not isinstance(value, str) or len(value) > 64:
            return None
        return what, value.strip() or None
    if what == "stage":
        if not isinstance(value, dict) or type(value.get("both")) is not bool or value.get("size") not in STAGE_SIZES:
            return None
        return what, {"both": value["both"], "size": value["size"]}
    return None


def key_ok(query, key):
    """Whether a request's query string carries the listening key (always, when none is set)."""
    if not key:
        return True
    import hmac
    given = parse_qs(query).get("key", [""])[0]
    return hmac.compare_digest(given.encode(), key.encode())


def lan_choices(interfaces, routed):
    """The addresses listeners on the same network can reach, the likeliest first. interfaces:
    (name, IPv4 address); routed: the address the default route leaves from. A VPN that takes over
    all traffic owns that route, on an interface (utun*) no phone can reach: only the network cards
    (en*) and a connection this Mac shares (bridge*) count."""
    import ipaddress
    fake = ipaddress.ip_network("198.18.0.0/15")   # what Clash and the like number their interface from
    found = []
    for name, ip in interfaces:
        at = ipaddress.ip_address(ip)
        if name.startswith(("en", "bridge")) and not (at.is_loopback or at.is_link_local or at in fake):
            found.append((ip != routed, name.startswith("bridge"), ip))
    return [ip for _, _, ip in sorted(found, key=lambda f: f[:2])]


def lan_addresses():
    """This computer's addresses on the local network, the likeliest first; [] when it is on none."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))   # no packet is sent: this only picks the outgoing interface
        routed = s.getsockname()[0]
    except OSError:
        routed = None
    finally:
        s.close()
    try:
        import ifaddr   # comes with aiortc
    except ImportError:   # an install from before aiortc was a dependency
        return [routed] if routed else []
    return lan_choices([(a.name, i.ip) for a in ifaddr.get_adapters() for i in a.ips if i.is_IPv4], routed)


def lan_address():
    return (lan_addresses() or ["127.0.0.1"])[0]


def serve(host, port, direction=None, input_device=None, voices=None, glossary=None, clone_audio=None,
          clone_text=None, key=None, clone_lang=None, record=None):
    """Everything but the port and the cloned voice can also be set from the host's page while it
    runs; without `direction` nothing is loaded until the host picks one there."""
    from types import SimpleNamespace

    import websockets
    from websockets.datastructures import Headers
    from websockets.http11 import Response

    from dragoman.api import SR_IN, SR_OUT, LiveInterpreter
    from dragoman.config import PRODUCT
    from dragoman.langs import PAIRS, pair

    tick = int(0.02 * SR_OUT)   # the pump's beat: one Opus packet; five are one mu-law frame
    pages = {}
    for name in ("listen", "host"):
        with open(os.path.join(WEB, name + ".html"), "rb") as f:
            pages[name] = f.read()

    async def main():
        loop = asyncio.get_running_loop()
        hub = Hub()
        rec = None
        if record:
            from dragoman.recorder import Recorder
            rec = Recorder(record)
        st = SimpleNamespace(li=None, loading=False, fault=None, wanted=direction and "-".join(pair(direction)),
                             voices=voices, glossary=glossary, key=key, mic=None, device=None, device_name=None,
                             stage=None)   # the hall screen's settings, once the host has made any
        busy = asyncio.Lock()   # one change of the interpreter at a time
        sockets = {}            # listener -> its connection, to turn people away when the key changes
        bringer = [None]        # the one client that brings the audio, when no input device does
        level_in, level_out = Meter(SR_IN), Meter(SR_OUT)
        shown = lan_address() if host in ("0.0.0.0", "") else host
        seats = seats_for(shown)   # WebRTC for the listeners (None without aiortc): what a locked iPhone goes on playing
        more_files()

        # SIGTERM ends main() in order, then exits with 143. Not cli.py's handler, which raises wherever Python
        # happens to be: inside a __del__ that is swallowed, and the signal is lost (seen with `dragoman app`, 3 of
        # about 15 runs, 2026-12-24). And not SystemExit from a loop callback: asyncio.run then cancels every task
        # at once, a peer connection's close() among them, and the next close() of it waits for ever
        # (bench/broadcast_e2e.py, 3 of 3 runs with a WebRTC listener connected).
        told = loop.create_future()
        loop.add_signal_handler(signal.SIGTERM, lambda: told.done() or told.set_result(None))

        def address(at=shown):
            return f"http://{at}:{port}/{'?key=' + quote(st.key) if st.key else ''}"

        def stage_address():
            return f"http://127.0.0.1:{port}/?{'key=' + quote(st.key) + '&' if st.key else ''}stage"

        def on_text(ev):
            if ev.get("kind") == "pace":   # the voice behind or caught up: not text for the listeners
                return
            if rec:
                rec.text(ev)
            loop.call_soon_threadsafe(hub.text, ev)

        def on_source(pcm):
            li = st.li
            if li is None or li.error:   # nothing loaded, or the recognizer died (reported by report())
                return
            if rec:
                rec.source(pcm)
            level_in.add(pcm)
            if seats:
                seats.source(pcm)
            li.feed(pcm)
            hub.pcm("source", pcm)

        def devices():
            try:
                import sounddevice as sd
                return [{"id": i, "name": d["name"]} for i, d in enumerate(sd.query_devices()) if d["max_input_channels"] > 0]
            except Exception:   # no PortAudio: the audio can still be brought by a client
                return []

        def heading():
            li = st.li
            return {"direction": li and li.direction, "target": li and li.target, "stage": st.stage}

        def access():
            """All the host's page needs to draw itself and its settings."""
            li = st.li
            return {"kind": "access", "address": address(), "stage_address": stage_address(), "qr": join_code(address())[0],
                    "key": st.key or "", "direction": "-".join(li.pair) if li else st.wanted,
                    "directions": ["-".join(p) for p in PAIRS], "voices": st.voices or PRODUCT["voices"],
                    "voice_choices": list(VOICES), "cloned": bool(clone_audio), "glossary": st.glossary or "",
                    "device": st.device, "devices": devices(), "stage": st.stage}

        def announce():
            """Something changed: the host's pages redraw, the listeners' pages learn the direction and the screen's settings."""
            payload = json.dumps(access(), ensure_ascii=False)
            for listener in hub.listeners:
                if listener.channel == "host":
                    listener.put_text(payload)
            hub.notify(dict(heading(), kind="heading"))

        async def load(wanted):
            """(Re)build the interpreter: at the start, and when the voices or the glossary change."""
            async with busy:
                old, st.li, st.loading, st.fault = st.li, None, True, None
                announce()
                print(t(">>> 正在加载模型…", ">>> loading the models..."), flush=True)
                try:
                    if old is not None:
                        await asyncio.to_thread(old.close, False)
                    new = LiveInterpreter(wanted, layout="mono", voices=st.voices, glossary=st.glossary,
                                          clone_audio=clone_audio, clone_text=clone_text, clone_lang=clone_lang,
                                          on_text=on_text)
                    await asyncio.to_thread(new.start)
                    st.li = new
                    print(t(f">>> 同传就绪：{new.direction} → {new.target}", f">>> interpreting {new.direction} -> {new.target}"), flush=True)
                except Exception as e:   # a model that is not there, a glossary that does not parse: said on the host's page
                    st.fault = str(e) or type(e).__name__
                    print(t(f">>> 没能启动同传：{st.fault}", f">>> the interpreter did not start: {st.fault}"), flush=True)
                finally:
                    st.loading = False
                announce()

        async def switch(wanted):
            """Another direction, without reloading the translator or the voices (api.LiveInterpreter.switch)."""
            async with busy:
                st.loading, st.fault = True, None
                announce()
                try:
                    await asyncio.to_thread(st.li.switch, wanted)
                    print(t(f">>> 方向换成 {st.li.direction} → {st.li.target}", f">>> now interpreting {st.li.direction} -> {st.li.target}"), flush=True)
                except Exception as e:
                    st.fault = str(e) or type(e).__name__
                finally:
                    st.loading = False
                announce()

        def set_device(device):
            if st.mic is not None:
                st.mic.stop()
                st.mic.close()
            st.mic = st.device = st.device_name = None
            if device is None:
                return
            import sounddevice as sd
            try:
                info = sd.query_devices(device)
                mic = sd.InputStream(samplerate=SR_IN, channels=1, dtype="float32", blocksize=SR_IN // 10, device=device,
                                     callback=lambda data, *_: loop.call_soon_threadsafe(on_source, data[:, 0].copy()))
                mic.start()
            except Exception as e:
                st.fault = t(f"打不开输入设备 {device}：{e}", f"cannot open input device {device}: {e}")
                return
            st.mic, st.device, st.device_name = mic, info["index"], info["name"]
            if bringer[0] is not None:   # one source at a time
                asyncio.create_task(bringer[0].close(1013, "the host chose an input device"))

        def set_key(new):
            st.key = new
            for listener, ws in list(sockets.items()):   # whoever listens holds the old address
                asyncio.create_task(ws.close(1008, "the key has changed"))
            if seats:
                seats.clear()

        def obey(what, value):
            st.fault = None
            if what == "stage":
                st.stage = value
            elif what == "key":
                if value != st.key:
                    set_key(value)
            elif what == "device":
                set_device(value)
            elif what == "direction":
                st.wanted = value
                asyncio.create_task(switch(value) if st.li is not None and not st.li.error else load(value))
                return
            else:   # voices, glossary: they are built into the interpreter
                setattr(st, what, value)
                if st.wanted:
                    asyncio.create_task(load(st.wanted))
                    return
            announce()

        async def pump():
            at, n, frame = loop.time(), 0, []
            while True:
                li = st.li
                piece = li.read(tick)[:, 0] if li is not None else np.zeros(tick, np.float32)
                if seats:
                    seats.beat(n, piece)
                frame.append(piece)
                if len(frame) == 5:
                    pcm, frame = np.concatenate(frame), []
                    if rec:
                        rec.played(pcm[:, None])
                    level_out.add(pcm)
                    hub.pcm("interp", pcm)
                    if bringer[0] is not None:
                        hub.audio("pcm16", (np.clip(pcm, -1, 1) * 32767).astype("<i2").tobytes())
                at += 0.02
                n += 1
                late = loop.time() - at
                if late > 0.3:   # we stalled: carry on from now instead of sending a burst; the timestamps say what was skipped
                    n += int(late / 0.02)
                    at = loop.time()
                await asyncio.sleep(max(0.0, at - loop.time()))

        async def send(ws, listener):
            while True:
                await listener.wake.wait()
                for item in listener.take():
                    await ws.send(item)

        def hello(sid=None, after=None):
            return json.dumps(dict(heading(), kind="hello", recent=hub.recent(after), rates={"interp": SR_OUT, "source": SR_IN},
                                   rtc=bool(seats), sid=sid), ensure_ascii=False)

        async def listen(ws, query):
            mine = []

            def joined(listener):
                mine.append(listener)
                sockets[listener] = ws
            try:
                await attend(ws, hub, seats, query, hello, joined)
            finally:
                for listener in mine:
                    sockets.pop(listener, None)

        async def watch(ws):
            listener = hub.join("host")
            sender = asyncio.create_task(send(ws, listener))

            async def tell():
                while True:
                    li = st.li
                    source = ({"kind": "device", "name": st.device_name} if st.mic is not None else
                              {"kind": "client" if bringer[0] is not None else "waiting"})
                    await ws.send(json.dumps({
                        "kind": "stats", "listeners": hub.census(), "rtc": seats.connected() if seats else 0, "source": source, "in": level_in.take(),
                        "out": level_out.take(), "queued": round(li.backlog(), 1) if li else 0.0,
                        "dropped": sum(l.dropped for l in hub.listeners), "loading": st.loading, "fault": st.fault,
                        "error": li and li.error and str(li.error), "slow": bool(li and li.slow),
                    }, ensure_ascii=False))
                    await asyncio.sleep(0.25)

            teller = None
            try:
                await ws.send(json.dumps(access(), ensure_ascii=False))
                await ws.send(hello())
                teller = asyncio.create_task(tell())
                async for msg in ws:
                    asked = command(msg) if isinstance(msg, str) else None
                    if asked:
                        obey(*asked)
                    else:   # say so: a path typed wrong would otherwise just do nothing
                        st.fault = t("这项设置没有被接受。术语表要填这台电脑上存在的文件路径，或一本存着的术语的 id；口令最长 64 个字符。",
                                     "That setting was not accepted. A glossary must be the path of a file on this machine or the id of a kept one; "
                                     "a key is at most 64 characters.")
                        announce()
            finally:
                sender.cancel()
                if teller:
                    teller.cancel()
                hub.leave(listener)

        async def bring(ws):
            if st.mic is not None or bringer[0] is not None:
                await ws.close(1013, "this broadcast already has its audio source")
                return
            bringer[0] = ws
            listener = hub.join("pcm16")
            sender = asyncio.create_task(send(ws, listener))
            print(t(">>> 音源已接入（客户端推流）", ">>> the audio source is connected (brought by a client)"), flush=True)
            try:
                await ws.send(json.dumps({"kind": "ready"}))
                async for msg in ws:
                    if isinstance(msg, bytes):
                        on_source(np.frombuffer(msg, dtype="<i2").astype(np.float32) / 32768.0)
            finally:
                bringer[0] = None
                sender.cancel()
                hub.leave(listener)
                print(t(">>> 音源已断开，等待重新接入", ">>> the audio source is gone; waiting for it to come back"), flush=True)

        async def handler(ws):
            url = urlparse(ws.request.path)
            try:
                if url.path == "/listen":
                    if not key_ok(url.query, st.key):
                        await ws.close(1008, "wrong or missing key")
                        return
                    await listen(ws, parse_qs(url.query))
                elif url.path == "/host":
                    if not is_loopback(ws.remote_address[0]) or not host_origin_ok(ws.request.headers.get("Origin")):
                        await ws.close(1008, "the host's page is for the machine running dragoman")
                        return
                    await watch(ws)
                elif not is_loopback(ws.remote_address[0]) or not source_origin_ok(ws.request.headers.get("Origin")):
                    await ws.close(1008, "the audio source must connect from the machine running dragoman")
                else:
                    await bring(ws)
            except websockets.ConnectionClosed:
                pass

        def http(connection, request):
            if request.headers.get("Upgrade", "").lower() == "websocket":
                return None
            url = urlparse(request.path)
            if url.path == "/host":
                if not is_loopback(connection.remote_address[0]):
                    return connection.respond(403, "the host's page is for the machine running dragoman\n")
                body = pages["host"]
            elif url.path != "/":
                return connection.respond(404, "not found\n")
            elif not key_ok(url.query, st.key):
                return connection.respond(403, "wrong or missing key: open the full address the host gave you\n")
            else:
                body = pages["listen"]
            return Response(200, "OK", Headers([("Content-Type", "text/html; charset=utf-8"),
                                                ("Content-Length", str(len(body))),
                                                ("Cache-Control", "no-store")]), body)

        async def report():
            while True:
                await asyncio.sleep(30)
                li = st.li
                if li is None:
                    continue
                if li.error:
                    print(t(f">>> 同传已停止：{li.error}。在主持人页面重选语言方向，或重启 dragoman broadcast。",
                            f">>> the interpretation has stopped: {li.error}. Pick the direction again on the host's page, "
                            "or restart dragoman broadcast."), flush=True)
                    continue
                dropped = sum(l.dropped for l in hub.listeners)
                n = sum(hub.census().values())
                print(t(f">>> 听众 {n}，译音排队 {li.backlog():.1f}s" + (f"，慢连接累计丢帧 {dropped}" if dropped else ""),
                        f">>> listeners {n}, interpretation queued {li.backlog():.1f}s"
                        + (f", frames dropped on slow connections {dropped}" if dropped else "")), flush=True)

        async with websockets.serve(handler, host, port, process_request=http, max_size=None):
            print(join_code(address())[1], end="")
            print(t(f">>> 听众打开  {address()}   （同一局域网）", f">>> listeners open  {address()}   (same local network)"), flush=True)
            for other in lan_addresses()[1:] if host in ("0.0.0.0", "") else ():
                print(t(f">>> 或者（听众连的是另一个网络时）  {address(other)}",
                        f">>> or, for listeners on this computer's other network,  {address(other)}"), flush=True)
            print(t(f">>> 会场大屏字幕  {stage_address()}", f">>> subtitles for the hall's screen  {stage_address()}"), flush=True)
            print(t(f">>> 主持人页面（设置都在这里）  http://127.0.0.1:{port}/host",
                    f">>> the host's page (all the settings)  http://127.0.0.1:{port}/host"), flush=True)
            tasks = [asyncio.create_task(pump()), asyncio.create_task(report())]
            try:
                if input_device is not None:
                    set_device(input_device)
                    if st.fault:
                        print(">>> " + st.fault, flush=True)
                print(t(">>> 音源：", ">>> source: ") + (t(f"输入设备 {st.device_name}", f"input device {st.device_name}") if st.mic is not None else
                      t(f"等待客户端推流（把浏览器扩展的服务器地址设为 ws://127.0.0.1:{port}），或在主持人页面选输入设备",
                        f"waiting for a client to bring it (set the browser extension's server address to ws://127.0.0.1:{port}), "
                        "or pick an input device on the host's page")), flush=True)
                if st.wanted:
                    await load(st.wanted)
                else:
                    print(t(">>> 还没有语言方向：在主持人页面选一个，模型随后加载",
                            ">>> no direction yet: pick one on the host's page and the models load"), flush=True)
                await told
            finally:
                for task in tasks:
                    task.cancel()
                # the listeners are told it is over, so their pages stop trying to come back
                await asyncio.gather(*(ws.close(OVER, "the broadcast is over") for ws in list(sockets.values())), return_exceptions=True)
                if seats:
                    await seats.close()
                if st.mic is not None:
                    st.mic.stop()
                if rec:
                    kept = rec.close()
                    print(t(f">>> 录音和文字在 {kept}", f">>> the recording and the text are in {kept}"), flush=True)
        raise SystemExit(143)

    asyncio.run(main())
