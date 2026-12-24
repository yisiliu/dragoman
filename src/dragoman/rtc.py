"""The sound of a broadcast over WebRTC: Opus, encoded once, the same packets to every listener.

Why not the mu-law frames over the WebSocket that listen.html also still takes: behind a locked
screen an iPhone stops the page's script, and with it everything that schedules sound; what the
system decodes itself goes on (measured 2026-12-24 with a prototype: iPhone/Safari plays on
locked, the WebSocket path is cut off; 23 kbit/s instead of 190).

Why encoded once: aiortc encodes for every listener - 4.1 cores for 200 of them, who then got half
the sound. A track that hands out av.Packet is only packed: 0.33 cores for 200, nothing lost.

Nothing outside the local network is asked anything: aiortc's default is Google's STUN server,
which also made a connection take 6 s instead of 1.4.

This module must not import mlx (see tts_worker).
"""
import fractions

import numpy as np

TICK = 0.02                              # seconds of sound in a packet
CLOCK = fractions.Fraction(1, 48000)     # RTP's clock for Opus, whatever rate went in
STEP = 960                               # of that clock in a tick
BITRATE = 24000


class Encoder:
    """Float PCM at `rate` (24000 or 16000: Opus takes both as they are), one tick at a time."""

    def __init__(self, rate):
        import av
        self.rate, self.n = rate, int(rate * TICK)
        self.codec = av.CodecContext.create("libopus", "w")
        self.codec.sample_rate, self.codec.layout, self.codec.format, self.codec.bit_rate = rate, "mono", "s16", BITRATE
        self.codec.options = {"application": "voip", "frame_duration": "20"}
        self.codec.time_base = fractions.Fraction(1, rate)
        self.fed = 0

    def encode(self, pcm, tick):
        """-> the packet for this tick (None while the codec is holding its first one back). Its
        timestamp is the tick's: channels pumped by one clock can be swapped under a listener."""
        import av
        pcm = np.asarray(pcm, np.float32)
        if len(pcm) != self.n:
            pcm = np.pad(pcm[:self.n], (0, max(0, self.n - len(pcm))))
        frame = av.AudioFrame.from_ndarray((np.clip(pcm, -1.0, 1.0) * 32767).astype(np.int16)[None], format="s16", layout="mono")
        frame.sample_rate, frame.pts, frame.time_base = self.rate, self.fed, self.codec.time_base
        self.fed += self.n
        packet = None
        for packet in self.codec.encode(frame):
            packet.pts = packet.dts = tick * STEP
            packet.time_base = CLOCK
        return packet


def configuration():
    from aiortc import RTCConfiguration
    return RTCConfiguration(iceServers=[])


def local_only(sdp, ip):
    """The answer with only the candidates at `ip`: a listener is not told the machine's other
    addresses (a VPN, another network). Unchanged when none is at `ip`."""
    lines = sdp.split("\r\n")
    mine = [l for l in lines if l.startswith("a=candidate:") and l.split()[4] == ip]
    if not mine:
        return sdp
    return "\r\n".join(l for l in lines if not l.startswith("a=candidate:") or l in mine)


class Fifo:
    """Sound that arrives in pieces now and then (the host's microphone, 100 ms at a time over a
    socket), taken out one tick at a time. Silence while it is empty and until `prime` seconds have
    gathered again; more than `cap` seconds waiting means the taker fell behind: the oldest go."""

    def __init__(self, rate, prime=0.2, cap=1.0):
        self.prime, self.cap = int(rate * prime), int(rate * cap)
        self.held = np.zeros(0, np.float32)
        self.flowing = False

    def put(self, pcm):
        self.held = np.concatenate([self.held, np.asarray(pcm, np.float32)])[-self.cap:]

    def take(self, n):
        if not self.flowing and len(self.held) >= self.prime:
            self.flowing = True
        if not self.flowing or len(self.held) < n:
            self.flowing = False
            return np.zeros(n, np.float32)
        out, self.held = self.held[:n], self.held[n:]
        return out


OFFER_MAX = 8000   # bytes; Chrome's audio-only offer is about 2500


def screen_offer(sdp):
    """A listener's offer, made harmless: one audio section and nothing else (no data channel, no
    video to decode), and none of its candidates - so this machine never sends a connectivity check
    to an address a listener names, and never asks the network for a .local name. The listener's
    own checks reach the one address in our answer and tell us where it is. Raises ValueError."""
    if not isinstance(sdp, str) or len(sdp) > OFFER_MAX:
        raise ValueError("not an offer")
    lines = sdp.replace("\r\n", "\n").split("\n")
    media = [l for l in lines if l.startswith("m=")]
    if len(media) != 1 or not media[0].startswith("m=audio "):
        raise ValueError("only one audio stream is offered here")
    if not any(l.startswith("a=rtpmap:") and " opus/48000" in l for l in lines):
        raise ValueError("no Opus in this offer")
    return "\r\n".join(l for l in lines if not l.startswith(("a=candidate", "a=end-of-candidates")))


def bind_only(ip):
    """aioice opens a UDP port on every address the machine has and aiortc has no setting for it:
    the door is on one address, and so is this. Process-wide; only a broadcast uses aioice."""
    import aioice.ice
    aioice.ice.get_host_addresses = lambda use_ipv4, use_ipv6: [ip] if use_ipv4 else []


def feed():
    """A track that hands out packets somebody else encoded: aiortc only packs those. It keeps the
    newest ten (200 ms): a listener who cannot keep up skips, as on the WebSocket."""
    return _Feed()


async def answer(offer, track, ip):
    """-> (peer connection, the SDP to send back). Sends only, whatever the offer asked for (as it
    comes, aiortc would receive and decode what a listener sends), and Opus only: the packets are
    Opus whatever was agreed, and under another codec's name a listener hears noise."""
    from aiortc import RTCPeerConnection, RTCRtpSender, RTCSessionDescription
    pc = RTCPeerConnection(configuration())
    try:
        sending = pc.addTransceiver(track, direction="sendonly")
        sending.setCodecPreferences([c for c in RTCRtpSender.getCapabilities("audio").codecs if c.mimeType.lower() == "audio/opus"])
        await pc.setRemoteDescription(RTCSessionDescription(sdp=screen_offer(offer), type="offer"))
        await pc.setLocalDescription(await pc.createAnswer())
        if len(pc.getTransceivers()) != 1 or "a=sendonly" not in pc.localDescription.sdp or " opus/48000" not in pc.localDescription.sdp:
            raise ValueError("not what a listener gets")
        return pc, local_only(pc.localDescription.sdp, ip)
    except Exception:
        await pc.close()
        raise


NEGOTIATING = 8   # peer connections being set up at once (each makes a certificate)
CONNECT = 10.0    # seconds an answered offer has to become a connection (0.3 s on a LAN)


class Seat:
    """A listener's WebRTC connection. It outlives the socket it was negotiated over: a locked
    phone drops that one and keeps playing; the page claims the seat back by its id."""

    def __init__(self, channel, ws):
        self.channel, self.pc, self.feed, self.ws = channel, None, None, ws   # ws: None while the page is away
        self.listener = None   # the socket's side of this listener: where the sound goes back to when this ends


class Seats:
    """The WebRTC side of a broadcast: who sits where, and the packets for them. On the event loop.
    ip: the one address a UDP port is opened on - where the listeners' page came from."""

    def __init__(self, ip, limit=200, rates=(24000, 16000)):
        import asyncio
        bind_only(ip)
        self.ip, self.limit = ip, limit
        self.all = {}   # id -> Seat
        self.encoders = {"interp": Encoder(rates[0]), "source": Encoder(rates[1])}
        self.fifo, self.take = Fifo(rates[1]), int(rates[1] * TICK)
        self.gate = asyncio.Semaphore(NEGOTIATING)
        self.closing, self.closed = set(), False

    def detached(self):
        return sum(s.ws is None for s in self.all.values())

    def connected(self):
        return sum(s.pc.connectionState == "connected" for s in self.all.values())

    def source(self, pcm):
        self.fifo.put(pcm)

    def beat(self, tick, interp):
        """One tick: a packet for each channel somebody listens to - silence too, so that the stream
        and the phone playing it never stop."""
        for channel, piece in (("interp", interp), ("source", self.fifo.take(self.take))):
            feeds = [s.feed for s in self.all.values() if s.channel == channel]
            packet = self.encoders[channel].encode(piece, tick) if feeds else None
            if packet is not None:
                for f in feeds:
                    f.put(packet)

    def claim(self, sid, ws, listener):
        """The page of a phone that was locked, back for its text -> its seat, or None. Whoever knows
        the id is that page: the socket it had may not have noticed yet that it is dead."""
        seat = self.all.get(sid)
        if seat:
            seat.ws, seat.listener = ws, listener
            listener.channel = "none"   # with a seat the sound does not come over the socket
        return seat

    def returning(self, sid):
        seat = self.all.get(sid)
        return bool(seat and seat.ws is None)

    async def offer(self, sid, sdp, channel, ws, listener):
        """-> the answer's SDP. One connection a seat: an offer replaces what the seat had."""
        import asyncio
        if sid not in self.all and len(self.all) >= self.limit:
            raise ValueError("this broadcast is full")
        self.drop(sid)
        seat = Seat(channel, ws)
        seat.feed = feed()
        async with self.gate:
            seat.pc, said = await asyncio.wait_for(answer(sdp, seat.feed, self.ip), 10)
        if self.closed:
            await seat.pc.close()
            raise ValueError("too late")
        self.all[sid] = seat
        seat.listener = listener
        listener.channel = "none"

        def overdue():   # without the listener's candidates ICE never gives up by itself: an offer nobody follows up would sit here for good
            if seat.pc.connectionState != "connected" and self.all.get(sid) is seat:
                self.drop(sid)
        asyncio.get_running_loop().call_later(CONNECT, overdue)

        @seat.pc.on("connectionstatechange")
        def changed():
            if seat.pc.connectionState in ("failed", "closed") and self.all.get(sid) is seat:
                self.drop(sid)   # ICE's consent checks stopped being answered: about 30 s after a phone left
        return said

    def drop(self, sid, ws=None):
        """End a seat (ws given: only if that socket holds it). The sound goes back to its socket."""
        import asyncio
        seat = self.all.get(sid)
        if not seat or (ws is not None and seat.ws is not ws):
            return
        del self.all[sid]
        if seat.listener:
            seat.listener.channel = seat.channel
        task = asyncio.ensure_future(seat.pc.close())
        self.closing.add(task)
        task.add_done_callback(self.closing.discard)

    def left(self, sid, ws):
        """The socket `ws` is gone: a seat that plays goes on playing until its connection fails."""
        seat = self.all.get(sid)
        if seat and seat.ws is ws:
            seat.listener = None
            if seat.pc.connectionState == "connected":
                seat.ws = None
            else:
                self.drop(sid)

    def clear(self):
        for sid in list(self.all):
            self.all[sid].listener = None
            self.drop(sid)

    async def close(self):
        import asyncio
        self.closed = True
        self.clear()
        if self.closing:   # bounded: aiortc's close() waits for ever on a connection whose earlier close() was cancelled
            await asyncio.wait(self.closing, timeout=3)


from aiortc import MediaStreamTrack  # noqa: E402  (not mlx; kept below so that the pure parts read first)


class _Feed(MediaStreamTrack):
    kind = "audio"

    def __init__(self):
        import asyncio
        super().__init__()
        self.queue = asyncio.Queue(maxsize=10)

    def put(self, packet):
        if self.queue.full():
            self.queue.get_nowait()
        self.queue.put_nowait(packet)

    async def recv(self):
        return await self.queue.get()
