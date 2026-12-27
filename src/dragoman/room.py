"""A broadcast started from the page of `dragoman app`: one interpretation, and a door on the local
network through which people only LISTEN.

    http://<lan ip>:<port>/?key=K          the listener page (web/listen.html), unchanged
    ws://<lan ip>:<port>/listen?key=K      what it connects to: the protocol of `dragoman broadcast`
                                           (hello, text events, mu-law audio of the chosen channel)
    WebRTC, negotiated over that socket    the same sound as Opus (rtc.py): what a phone goes on
                                           playing behind a locked screen. The socket's mu-law is
                                           what a listener falls back to.

That is all this door knows. Nothing behind it sets anything or brings audio: the host's side - the
microphone, start and stop, the address and its QR code - goes through the app's own loopback
port, with its Host and Origin checks (webapp.py, WS /room). The door exists only while a
broadcast runs and is bound to the machine's LAN address, not to every interface.

Who may listen: whoever has the key, made anew for every broadcast. It travels in clear text over
http: it keeps out people who were not given the address, not somebody who can read the network.
The Host header must be the address we bound (a page elsewhere cannot rebind a name to it) and a
socket's Origin must be the page this door served.

The pieces come from broadcast.py (Hub, the mu-law framing, the key check, the QR code); its
serve() is not used: that one also carries the host's page and the audio source on the same port.
This module must not import mlx (see tts_worker).
"""
import asyncio
import json
import secrets
from urllib.parse import quote, urlparse

import numpy as np

from dragoman.broadcast import CHANNELS, OVER, PAGE, Hub, attend, command, join_code, key_ok, more_files, seats_for

PORT = 8781     # tried first; any free one otherwise - the address shown carries the one in use
LIMIT = 200     # listeners
GRACE = 30.0    # seconds a broadcast outlives its source (the host's page reloaded, a cable came out)
SR_IN, SR_OUT = 16000, 24000
TICK = 0.02     # the pump's beat: one Opus packet; five of them are one mu-law frame


def new_key():
    return secrets.token_urlsafe(6)


def verdict(bound, key, host, path, query, origin=None, socket=False):
    """What a request at the door gets: "page", "listen", "badkey" (our own page with an old or wrong
    key: the socket is opened only to be closed with 1008), or the HTTP status that turns it away.
    bound: "ip:port" as listeners reach it."""
    if host != bound:
        return 403
    if socket:
        if path != "/listen":
            return 404
        if origin != f"http://{bound}":
            return 403
        return "listen" if key_ok(query, key) else "badkey"   # told over the socket: the page then says "wrong key" and stops retrying
    if path != "/":
        return 404
    return "page" if key_ok(query, key) else 403


class Room:
    """interpreter: something started, with feed(pcm16k), read(frames) -> (n, channels) float32,
    close(drain=), backlog(), .error, .direction, .target - api.LiveInterpreter, or a fake in the
    tests. Set it before open(). Everything here runs on the event loop."""

    def __init__(self, key=None):
        self.key = key or new_key()
        self.hub = Hub()
        self.li = None
        self.server = None
        self.bound = None
        self.sockets = set()
        self.failed = None   # why the interpretation stopped coming, if it did
        self._pump = None
        self.seats = None    # rtc.Seats, where aiortc is installed
        self.record = None   # castrecord.Record, when the host keeps a record of the broadcast
        self.stage = None    # what the host set for the hall's screen: {"both", "size"}; None leaves each screen its own choice
        self._changing = None
        self._closing = False

    @property
    def address(self):
        return f"http://{self.bound}/?key={quote(self.key)}"

    def access(self):
        """For the host's page only: this carries the key."""
        return {"address": self.address, "qr": join_code(self.address)[0], "stage_address": self.address + "&stage",
                "direction": self.li.direction, "target": self.li.target, "stage": self.stage}

    def heading(self):
        return {"kind": "heading", "direction": self.li.direction, "target": self.li.target, "stage": self.stage}

    def census(self):
        """How many listen to what. A phone on WebRTC has its socket on "none" (the sound does not go
        through it) and its real choice on its seat; one whose screen is locked has only the seat."""
        by = self.hub.census()
        for seat in (self.seats.all.values() if self.seats else ()):
            by[seat.channel if seat.channel in CHANNELS else "interp"] += 1
            if seat.ws is not None:
                by["none"] -= 1
        return by

    def said(self, msg):
        """A text message from the host's page. -> "stop" when it ends the broadcast; everything
        else is done here: CANCEL (drop what has not been said yet), DIRECTION zh (the listeners'
        pages are told), {"set": "stage", ...} (the hall's screen)."""
        if msg == "STOP":
            return "stop"
        if self._closing or self.li is None:   # what was still on its way when another page ended the broadcast
            return None
        words = msg.split()
        if words == ["CANCEL"]:
            self.li.cancel()
        elif len(words) == 2 and words[0] == "DIRECTION":
            from dragoman.langs import choices
            if words[1] in choices() and not (self._changing and not self._changing.done()):   # one at a time
                self._changing = asyncio.ensure_future(self._switch(words[1]))
        else:
            asked = command(msg)
            if asked and asked[0] == "stage":
                self.stage = asked[1]
                self.hub.notify(self.heading())

    async def _switch(self, direction):
        """Off the loop: the recognizer takes 1-3 s to change, and the sound that comes meanwhile is dropped by feed()."""
        li, rec = self.li, self.record
        before = (li.direction, li.target)
        mark = rec and rec.mark()
        try:
            await asyncio.to_thread(li.switch, direction)
            if rec and (li.direction, li.target) != before:
                rec.turned(mark)
        except Exception as e:   # its recognizer is not installed: the broadcast goes on as it was
            payload = json.dumps({"kind": "error", "text": str(e)}, ensure_ascii=False)
            for listener in self.hub.listeners:
                if listener.channel == "host":
                    listener.put_text(payload)
            return
        if self.li is li:
            self.hub.notify(self.heading())

    def stats(self):
        by = self.census()
        return {"kind": "stats", "listeners": sum(by.values()), "by": by,
                "rtc": self.seats.connected() if self.seats else 0, "queued": round(self.li.backlog(), 1),
                "slow": bool(getattr(self.li, "slow", False))}   # the voice is behind: for the host, the listeners are not told

    def _detached(self):
        return self.seats.detached() if self.seats else 0

    async def feed(self, pcm):
        """Raises RuntimeError when the recognizer or the voice has died. The interpreter's own feed
        waits when its recognizer is behind (half a second at a time): off the loop, or the
        listeners' sound, the host's Stop and a quit all wait with it."""
        li = self.li
        if li is None or li.error or self.failed:
            raise RuntimeError(str(li is None or li.error or self.failed))
        if self.record:
            self.record.source(pcm)
        if self.seats:
            self.seats.source(pcm)   # before the wait below: this is the original, it should not lag behind itself
        await asyncio.to_thread(li.feed, pcm)
        self.hub.pcm("source", pcm)

    def hello(self, sid=None, after=None):
        return json.dumps({"kind": "hello", "direction": self.li.direction, "target": self.li.target, "stage": self.stage,
                           "recent": self.hub.recent(after), "rates": {"interp": SR_OUT, "source": SR_IN},
                           "rtc": bool(self.seats), "sid": sid}, ensure_ascii=False)

    async def open(self, host, port=PORT):
        import websockets
        with open(PAGE, "rb") as f:
            self.page = f.read()
        self.seats = seats_for(host, LIMIT)
        more_files()
        # small messages (an offer is 2-3 kB), no compression of what is already mu-law, and a connection that says nothing goes in 3 s
        how = dict(process_request=self._http, max_size=16384, compression=None, open_timeout=3)
        try:
            self.server = await websockets.serve(self._handler, host, port, **how)
        except OSError as e:
            if e.errno not in (48, 98):   # EADDRINUSE on macOS, Linux; anything else is a real failure
                raise
            self.server = await websockets.serve(self._handler, host, 0, **how)
        self.bound = f"{host}:{self.server.sockets[0].getsockname()[1]}"
        self._pump = asyncio.ensure_future(self._play())

    async def close(self):
        self._closing = True   # nothing starts a change of direction from here on
        if self._pump:
            self._pump.cancel()
        if self._changing:
            await asyncio.gather(self._changing, return_exceptions=True)   # closing a recognizer that is being changed
        if self.seats:
            await self.seats.close()
        if self.server:
            # said first: a plain close looks to a listener's page like its own Wi-Fi dropping, and it would retry for ever
            await asyncio.gather(*(ws.close(OVER, "the broadcast is over") for ws in list(self.sockets)), return_exceptions=True)
            self.server.close()   # also closes whatever is left
            await self.server.wait_closed()
        li, self.li = self.li, None   # once, whoever else calls this
        if li:
            await asyncio.to_thread(li.close, False)

    async def _play(self):
        """The one place the interpretation is read from (reading takes it away). Every 20 ms: a
        packet for each channel somebody listens to over WebRTC - silence too, so that the stream
        and the phone playing it never stop - and every fifth time the mu-law frame as before."""
        loop = asyncio.get_running_loop()
        at, tick, frame, n = loop.time(), 0, [], int(SR_OUT * TICK)
        while True:
            try:
                pcm = self.li.read(n)[:, 0]
                if self.record:
                    self.record.interp(pcm)
                frame.append(pcm)
                if len(frame) == 5:
                    self.hub.pcm("interp", np.concatenate(frame))
                    frame = []
                if self.seats:
                    self.seats.beat(tick, pcm)
            except Exception as e:   # the voice is gone: the next piece of sound that is fed ends the broadcast
                self.failed = e
                return
            at += TICK
            tick += 1
            late = loop.time() - at
            if late > 0.3:   # we stalled: carry on from now instead of sending a burst; the timestamps say what was skipped
                tick += int(late / TICK)
                at = loop.time()
            await asyncio.sleep(max(0.0, at - loop.time()))

    def _http(self, connection, request):
        from websockets.datastructures import Headers
        from websockets.http11 import Response
        from urllib.parse import parse_qs
        socket = request.headers.get("Upgrade", "").lower() == "websocket"
        url = urlparse(request.path)
        got = verdict(self.bound, self.key, request.headers.get("Host"), url.path, url.query, request.headers.get("Origin"), socket)
        if got in ("listen", "badkey"):
            back = self.seats and self.seats.returning(parse_qs(url.query).get("sid", [""])[0])   # a locked phone's page, back to the seat it holds
            if len(self.sockets) + self._detached() - bool(back) >= LIMIT:
                return connection.respond(503, "this broadcast is full\n")
            return None
        if got == "page":
            return Response(200, "OK", Headers([("Content-Type", "text/html; charset=utf-8"), ("Content-Length", str(len(self.page))),
                                                ("Cache-Control", "no-store"), ("Referrer-Policy", "no-referrer"),
                                                ("X-Content-Type-Options", "nosniff")]), self.page)
        return connection.respond(got, {403: "wrong or missing key: open the full address the host gave you\n"}.get(got, "not found\n"))

    async def _handler(self, ws):
        from urllib.parse import parse_qs
        if not key_ok(urlparse(ws.request.path).query, self.key):
            return await ws.close(1008, "wrong or missing key")
        self.sockets.add(ws)
        try:
            await attend(ws, self.hub, self.seats, parse_qs(urlparse(ws.request.path).query), self.hello)
        except Exception:   # a phone that walked out of range
            pass
        finally:
            self.sockets.discard(ws)
