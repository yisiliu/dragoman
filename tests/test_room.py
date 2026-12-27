import asyncio
import json
import unittest
import urllib.error
import urllib.request

import numpy as np
import websockets

from dragoman import room, rtc
from dragoman.broadcast import Listener, ulaw_decode

B = "192.168.1.5:8781"


class VerdictTest(unittest.TestCase):
    def test_the_page_and_the_socket_want_the_key(self):
        self.assertEqual(room.verdict(B, "k", B, "/", "key=k"), "page")
        self.assertEqual(room.verdict(B, "k", B, "/", ""), 403)
        self.assertEqual(room.verdict(B, "k", B, "/", "key=K"), 403)
        self.assertEqual(room.verdict(B, "k", B, "/listen", "key=k&ch=source", f"http://{B}", socket=True), "listen")
        self.assertEqual(room.verdict(B, "k", B, "/listen", "ch=source", f"http://{B}", socket=True), "badkey")

    def test_nothing_else_is_behind_this_door(self):
        for path in ("/host", "/id", "/control", "/room", "/live", "/file", "/files/0123/meta.json", "/js/pcm.js", "/listen"):
            self.assertEqual(room.verdict(B, "k", B, path, "key=k"), 404, path)
        for path in ("/", "/host", "/control", "/room", "/live", "/file"):
            self.assertEqual(room.verdict(B, "k", B, path, "key=k", f"http://{B}", socket=True), 404, path)

    def test_a_name_rebound_to_this_address_is_refused(self):
        self.assertEqual(room.verdict(B, "k", "evil.example:8781", "/", "key=k"), 403)
        self.assertEqual(room.verdict(B, "k", None, "/", "key=k"), 403)

    def test_a_socket_from_another_page_is_refused(self):
        for origin in (None, "http://evil.example", "http://192.168.1.5:8780", "null"):
            self.assertEqual(room.verdict(B, "k", B, "/listen", "key=k", origin, socket=True), 403, origin)

    def test_every_broadcast_has_its_own_key(self):
        self.assertNotEqual(room.new_key(), room.new_key())
        self.assertGreaterEqual(len(room.new_key()), 8)


class Fake:
    """An interpreter that says a tone for as long as it is fed."""
    direction, target, error = "en", "zh", None

    def __init__(self):
        self.fed, self.closed = 0, None

    def feed(self, pcm):
        self.fed += len(pcm)

    def read(self, n):
        return (0.3 * np.sin(np.arange(n) / 8.0)).astype(np.float32)[:, None] if self.fed else np.zeros((n, 1), np.float32)

    def backlog(self):
        return 0.0

    def close(self, drain=True):
        self.closed = drain


class DoorTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.room = room.Room(key="secret")
        self.room.li = Fake()
        await self.room.open("127.0.0.1", 0)
        self.at = self.room.bound

    async def asyncTearDown(self):
        await self.room.close()

    def get(self, path, host=None):
        req = urllib.request.Request(f"http://{self.at}{path}", headers={"Host": host or self.at})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, r.read(), r.headers
        except urllib.error.HTTPError as e:
            return e.code, b"", e.headers

    async def test_the_page_with_the_key_and_nothing_without(self):
        status, body, headers = await asyncio.to_thread(self.get, "/?key=secret")
        self.assertEqual(status, 200)
        self.assertIn(b"<html", body)
        self.assertEqual(headers["Referrer-Policy"], "no-referrer")
        self.assertEqual((await asyncio.to_thread(self.get, "/"))[0], 403)
        self.assertEqual((await asyncio.to_thread(self.get, "/host?key=secret"))[0], 404)
        self.assertEqual((await asyncio.to_thread(self.get, "/?key=secret", "evil.example"))[0], 403)

    async def test_a_listener_whose_socket_was_away_is_given_the_text_it_missed(self):
        url = f"ws://{self.at}/listen?ch=none&key=secret"
        async with websockets.connect(url, origin=f"http://{self.at}") as ws:
            await ws.recv()
            self.room.hub.text({"kind": "final", "text": "one"})
            had = json.loads(await asyncio.wait_for(ws.recv(), 5))["n"]
        for word in ("two", "three"):
            self.room.hub.text({"kind": "final", "text": word})
        async with websockets.connect(f"{url}&after={had}", origin=f"http://{self.at}") as ws:
            self.assertEqual([e["text"] for e in json.loads(await ws.recv())["recent"]], ["two", "three"])
        async with websockets.connect(f"{url}&after=x", origin=f"http://{self.at}") as ws:   # nonsense: as if new
            self.assertEqual(len(json.loads(await ws.recv())["recent"]), 3)

    async def test_a_listener_gets_hello_text_and_sound_and_can_send_nothing_big(self):
        async with websockets.connect(f"ws://{self.at}/listen?ch=interp&key=secret", origin=f"http://{self.at}") as ws:
            hello = json.loads(await ws.recv())
            self.assertEqual((hello["kind"], hello["direction"], hello["target"], hello["rates"]["interp"]), ("hello", "en", "zh", 24000))
            self.assertEqual(self.room.stats()["listeners"], 1)
            self.room.hub.text({"kind": "final", "text": "hello"})
            await self.room.feed(np.zeros(1600, np.float32))
            text = sound = None
            while text is None or sound is None:
                msg = await asyncio.wait_for(ws.recv(), 5)
                if isinstance(msg, str):
                    text = json.loads(msg)
                else:
                    sound = msg
            self.assertEqual(text["text"], "hello")
            self.assertEqual(len(sound), 2400)   # 100 ms of mu-law at 24 kHz
            self.assertGreater(float(np.abs(ulaw_decode(sound)).max()), 0.2)
            await ws.send("x" * 20000)
            with self.assertRaises(websockets.ConnectionClosed):
                await asyncio.wait_for(ws.recv(), 5)
                await asyncio.wait_for(ws.recv(), 5)
                await asyncio.wait_for(ws.recv(), 5)

    async def test_wrong_key_wrong_origin_wrong_path(self):
        async with websockets.connect(f"ws://{self.at}/listen?key=no", origin=f"http://{self.at}") as ws:   # the page of an earlier broadcast
            with self.assertRaises(websockets.ConnectionClosed) as closed:
                await asyncio.wait_for(ws.recv(), 5)
            self.assertEqual(closed.exception.rcvd.code, 1008)
        self.assertEqual(self.room.stats()["listeners"], 0)
        for url, origin in ((f"ws://{self.at}/listen?key=secret", "http://evil.example"), (f"ws://{self.at}/?key=secret", f"http://{self.at}")):
            with self.assertRaises(websockets.InvalidStatus):
                async with websockets.connect(url, origin=origin):
                    pass

    async def test_a_listener_is_told_the_broadcast_is_over_not_just_cut_off(self):
        ws = await websockets.connect(f"ws://{self.at}/listen?key=secret", origin=f"http://{self.at}")
        await ws.recv()
        await self.room.close()
        with self.assertRaises(websockets.ConnectionClosed) as how:
            while True:
                await asyncio.wait_for(ws.recv(), 5)
        self.assertEqual(how.exception.rcvd.code, room.OVER)   # its page says so and stops trying to come back

    async def test_closed_means_the_door_is_gone_and_the_interpreter_dropped(self):
        ws = await websockets.connect(f"ws://{self.at}/listen?key=secret", origin=f"http://{self.at}")
        await ws.recv()
        li = self.room.li
        await self.room.close()
        self.assertIs(li.closed, False)   # not drained: stop means now
        with self.assertRaises(websockets.ConnectionClosed):
            while True:
                await asyncio.wait_for(ws.recv(), 5)
        with self.assertRaises(OSError):
            await websockets.connect(f"ws://{self.at}/listen?key=secret", origin=f"http://{self.at}")
        self.assertIsNone(self.room.li)

    async def test_the_key_is_in_the_address_and_only_there(self):
        self.assertIn("key=secret", self.room.access()["address"])
        self.assertNotIn("secret", json.dumps(self.room.stats()))
        self.assertNotIn("secret", self.room.hello())

    async def test_a_voice_that_fails_stops_the_feed_and_closing_twice_is_once(self):
        self.room.li.read = lambda n: 1 / 0
        await asyncio.sleep(0.25)
        with self.assertRaises(RuntimeError):
            await self.room.feed(np.zeros(160, np.float32))
        li = self.room.li
        await self.room.close()
        li.closed = "untouched"
        await self.room.close()
        self.assertEqual(li.closed, "untouched")

    async def test_a_dead_recognizer_stops_the_feed(self):
        self.room.li.error = "the recognizer exited"
        with self.assertRaises(RuntimeError):
            await self.room.feed(np.zeros(160, np.float32))


class ListenerTest(unittest.TestCase):
    def test_a_stalled_listener_does_not_hoard_text(self):
        listener = Listener("interp", 20)
        for i in range(2000):
            listener.put_text(str(i))
        self.assertLessEqual(len(listener.texts), 500)
        self.assertEqual(listener.texts[-1], "1999")


if __name__ == "__main__":
    unittest.main()


class Phone:
    """A listener's browser, as far as the door can tell: the socket, and a WebRTC connection that only receives."""

    def __init__(self, at, key="secret"):
        self.at, self.key, self.ws, self.pc, self.sid, self.heard, self.stamps = at, key, None, None, None, [], []

    async def socket(self, more=""):
        self.ws = await websockets.connect(f"ws://{self.at}/listen?key={self.key}{more}", origin=f"http://{self.at}")
        hello = json.loads(await self.ws.recv())
        self.sid = hello["sid"]
        return hello

    async def said(self, kind):
        while True:
            msg = await asyncio.wait_for(self.ws.recv(), 5)
            if isinstance(msg, str) and json.loads(msg).get("kind") == kind:
                return json.loads(msg)

    async def call(self, channel="interp", sdp=None):
        from aiortc import RTCPeerConnection, RTCSessionDescription
        self.pc = RTCPeerConnection(rtc.configuration())
        self.pc.addTransceiver("audio", direction="recvonly")

        @self.pc.on("track")
        def on_track(track):
            async def pull():
                try:
                    while True:
                        frame = await track.recv()
                        self.stamps.append(frame.pts)
                        self.heard.append(frame.to_ndarray().astype(np.float32).ravel() / 32768.0)
                except Exception:
                    pass
            self.pulling = asyncio.ensure_future(pull())
        await self.pc.setLocalDescription(await self.pc.createOffer())
        await self.ws.send(json.dumps({"rtc": "offer", "sdp": sdp or self.pc.localDescription.sdp, "ch": channel}))
        got = await self.said("rtc")
        if "sdp" in got:
            await self.pc.setRemoteDescription(RTCSessionDescription(sdp=got["sdp"], type="answer"))
        return got

    async def listen(self, seconds):
        self.heard = []
        await asyncio.sleep(seconds)
        return np.concatenate(self.heard) if self.heard else np.zeros(0, np.float32)

    async def close(self):
        if self.pc:
            await self.pc.close()
        if self.ws:
            await self.ws.close()


def pitch(pcm, rate=48000):
    """The loudest frequency in it, Hz."""
    spectrum = np.abs(np.fft.rfft(pcm * np.hanning(len(pcm))))
    return float(np.argmax(spectrum)) * rate / len(pcm)


class RtcTest(unittest.IsolatedAsyncioTestCase):
    """The door with real WebRTC connections on loopback: the interpretation is a 477 Hz tone
    (Fake: sin(n / 8) at 24 kHz), what the host brings is 1000 Hz."""

    async def asyncSetUp(self):
        import aioice.ice
        self.addresses = aioice.ice.get_host_addresses
        self.room = room.Room(key="secret")
        self.room.li = Fake()
        await self.room.open("127.0.0.1", 0)
        self.phones = []
        self.bringing = asyncio.ensure_future(self.bring())

    async def bring(self):
        t = 0
        while True:
            await self.room.feed((0.3 * np.sin(2 * np.pi * 1000 * (np.arange(1600) + t) / 16000)).astype(np.float32))
            t += 1600
            await asyncio.sleep(0.1)

    async def asyncTearDown(self):
        import aioice.ice
        self.bringing.cancel()
        for p in self.phones:
            await p.close()
        await self.room.close()
        aioice.ice.get_host_addresses = self.addresses

    async def phone(self, more=""):
        p = Phone(self.room.bound)
        self.phones.append(p)
        hello = await p.socket(more)
        self.assertIs(hello["rtc"], True)
        return p

    async def test_the_sound_comes_over_webrtc_and_no_longer_over_the_socket(self):
        p = await self.phone()
        got = await p.call()
        self.assertEqual([l.split()[4] for l in got["sdp"].split("\r\n") if l.startswith("a=candidate")], ["127.0.0.1"])
        self.assertIn("a=sendonly", got["sdp"])
        heard = await p.listen(1.5)
        self.assertGreater(len(heard), 48000 * 2 * 0.8)   # decoded as stereo: about a second of it at least
        self.assertAlmostEqual(pitch(heard[-48000:], 96000), 477, delta=30)   # the fake starts its wave anew every 20 ms
        self.assertEqual(self.room.stats()["rtc"], 1)
        self.assertEqual(self.room.stats()["listeners"], 1)
        with self.assertRaises(asyncio.TimeoutError):   # text would come; mu-law does not
            while True:
                self.assertIsInstance(await asyncio.wait_for(p.ws.recv(), 0.5), str)

    async def test_the_other_channel_without_a_break_in_the_timestamps(self):
        p = await self.phone()
        await p.call()
        await p.listen(1.0)
        await p.ws.send(json.dumps({"ch": "source"}))
        await asyncio.sleep(0.5)
        self.assertAlmostEqual(pitch((await p.listen(1.0))[-48000:], 96000), 1000, delta=15)
        steps = {b - a for a, b in zip(p.stamps, p.stamps[1:])}
        self.assertEqual(steps, {960}, steps)
        await p.ws.send(json.dumps({"ch": "none"}))
        await asyncio.sleep(0.3)
        self.assertEqual(len(await p.listen(0.5)), 0)

    async def test_a_locked_phone_keeps_its_seat_and_claims_it_back(self):
        p = await self.phone()
        await p.call()
        await p.listen(0.8)
        await p.ws.close()
        await asyncio.sleep(0.2)
        self.assertGreater(len(await p.listen(0.6)), 20000)   # the socket is gone, the sound is not
        self.assertEqual(self.room.stats()["listeners"], 1)
        sid = p.sid
        hello = await p.socket(f"&sid={sid}&ch=interp")
        self.assertEqual(hello["sid"], sid)
        self.assertEqual(self.room.stats()["listeners"], 1)
        await p.ws.send(json.dumps({"ch": "source"}))
        await asyncio.sleep(0.5)
        self.assertAlmostEqual(pitch((await p.listen(1.0))[-48000:], 96000), 1000, delta=15)
        with self.assertRaises(asyncio.TimeoutError):
            while True:
                self.assertIsInstance(await asyncio.wait_for(p.ws.recv(), 0.5), str)
        old = p.ws   # a socket that died without the server noticing: the page comes back while it still counts as open
        await p.socket(f"&sid={sid}")
        self.assertEqual(p.sid, sid)
        await old.close()
        await asyncio.sleep(0.2)
        self.assertIs(self.room.seats.all[sid].ws is not None, True)   # the old socket's leaving did not take the seat along
        self.assertGreater(len(await p.listen(0.4)), 10000)
        stranger = await self.phone("&sid=nosuchseat")
        self.assertNotEqual(stranger.sid, "nosuchseat")

    async def test_giving_up_brings_the_mulaw_back(self):
        p = await self.phone()
        await p.call()
        await p.listen(0.5)
        await p.ws.send(json.dumps({"rtc": "bye"}))
        sound = None
        while sound is None:
            msg = await asyncio.wait_for(p.ws.recv(), 5)
            sound = msg if isinstance(msg, bytes) else None
        self.assertEqual(self.room.stats()["rtc"], 0)
        self.assertEqual(self.room.seats.all, {})

    async def test_an_offer_for_more_than_listening_is_refused_and_the_socket_carries_on(self):
        p = await self.phone()
        bad = "v=0\r\nm=audio 9 UDP/TLS/RTP/SAVPF 111\r\nm=application 9 UDP/DTLS/SCTP webrtc-datachannel\r\n"
        self.assertIn("no", await p.call(sdp=bad))
        self.assertEqual(self.room.seats.all, {})
        self.assertIsInstance(await asyncio.wait_for(p.ws.recv(), 5), bytes)

    async def test_a_socket_that_goes_before_it_was_connected_leaves_no_seat_and_closing_ends_the_rest(self):
        p = await self.phone()
        await p.ws.send(json.dumps({"rtc": "offer", "sdp": (await self.offer()), "ch": "interp"}))
        await p.said("rtc")
        self.assertEqual(len(self.room.seats.all), 1)
        await p.ws.close()
        await asyncio.sleep(0.3)
        self.assertEqual(self.room.seats.all, {})
        q = await self.phone()
        await q.call()
        await q.listen(0.5)
        pc = next(iter(self.room.seats.all.values())).pc
        await self.room.close()
        self.assertEqual(pc.connectionState, "closed")
        self.assertEqual(self.room.seats.all, {})

    async def test_a_listener_cannot_send_sound_in_or_be_sent_opus_under_another_name(self):
        from aiortc import RTCPeerConnection, RTCSessionDescription
        from aiortc.contrib.media import MediaPlayer  # noqa: F401  (aiortc's own sources are what a hostile page would use)
        from aiortc.mediastreams import AudioStreamTrack
        p = await self.phone()
        pc = RTCPeerConnection(rtc.configuration())
        pc.addTrack(AudioStreamTrack())   # sendrecv: a page that wants to talk
        await pc.setLocalDescription(await pc.createOffer())
        await p.ws.send(json.dumps({"rtc": "offer", "sdp": pc.localDescription.sdp, "ch": "interp"}))
        got = await p.said("rtc")
        self.assertIn("a=sendonly", got["sdp"])
        await pc.setRemoteDescription(RTCSessionDescription(sdp=got["sdp"], type="answer"))
        await asyncio.sleep(1.0)
        ours = next(iter(self.room.seats.all.values())).pc
        self.assertEqual(ours.connectionState, "connected")
        self.assertEqual([t.direction for t in ours.getTransceivers()], ["sendonly"])
        self.assertEqual([t.currentDirection for t in ours.getTransceivers()], ["sendonly"])
        await pc.close()
        q = await self.phone()
        pcmu = "\r\n".join(l for l in (await self.offer()).split("\r\n") if "opus" not in l and "a=fmtp:96" not in l)
        self.assertIn("no", await q.call(sdp=pcmu))

    async def test_an_offer_nobody_follows_up_is_let_go(self):
        was, rtc.CONNECT = rtc.CONNECT, 0.6
        try:
            p = await self.phone()
            await p.ws.send(json.dumps({"rtc": "offer", "sdp": await self.offer(), "ch": "interp"}))
            await p.said("rtc")
            self.assertEqual(len(self.room.seats.all), 1)
            await asyncio.sleep(1.0)
            self.assertEqual(self.room.seats.all, {})
            self.assertIsInstance(await asyncio.wait_for(p.ws.recv(), 5), (str, bytes))   # the socket is as it was
        finally:
            rtc.CONNECT = was

    async def offer(self):
        from aiortc import RTCPeerConnection
        pc = RTCPeerConnection(rtc.configuration())
        pc.addTransceiver("audio", direction="recvonly")
        await pc.setLocalDescription(await pc.createOffer())
        sdp = pc.localDescription.sdp
        await pc.close()
        return sdp

    async def test_full_is_full(self):
        was, room.LIMIT = room.LIMIT, 1
        self.room.seats.limit = 1
        try:
            p = await self.phone()
            await p.call()
            await p.listen(0.3)
            await p.ws.close()
            await asyncio.sleep(0.2)
            with self.assertRaises(websockets.InvalidStatus):   # the one seat is taken by a phone that is locked
                await Phone(self.room.bound).socket()
        finally:
            room.LIMIT = was


class HostTest(unittest.IsolatedAsyncioTestCase):
    """What the host's page asks for while a broadcast runs (it arrives over the app's own port)."""

    async def asyncSetUp(self):
        self.room = room.Room(key="secret")
        self.li = self.room.li = Fake()
        self.li.cancelled = 0
        self.li.cancel = lambda: setattr(self.li, "cancelled", self.li.cancelled + 1) or 1.5

        def switch(direction):
            if direction == "es-en":
                raise ValueError("no recognizer for es")
            self.li.direction, self.li.target = direction, {"zh": "en", "en": "zh"}[direction]
        self.li.switch = switch
        await self.room.open("127.0.0.1", 0)
        self.host = self.room.hub.join("host")

    async def asyncTearDown(self):
        await self.room.close()

    def told(self):
        return [json.loads(x) for x in self.host.take() if isinstance(x, str)]

    async def test_stop_is_for_the_caller_and_cancel_drops_what_waits(self):
        self.assertEqual(self.room.said("STOP"), "stop")
        self.assertIsNone(self.room.said("CANCEL"))
        self.assertEqual(self.li.cancelled, 1)
        self.assertIsNone(self.room.said("nonsense"))
        self.assertIsNone(self.room.said('{"set": "key", "value": "mine"}'))   # the command line's host page may; this one's key is the room's own
        self.assertEqual(self.room.key, "secret")

    async def test_another_direction_is_told_to_the_host_and_to_whoever_listens(self):
        async with websockets.connect(f"ws://{self.room.bound}/listen?ch=none&key=secret", origin=f"http://{self.room.bound}") as ws:
            await ws.recv()
            self.room.said("DIRECTION zh")
            heading = json.loads(await asyncio.wait_for(ws.recv(), 5))
        self.assertEqual((heading["kind"], heading["direction"], heading["target"]), ("heading", "zh", "en"))
        self.assertEqual([(e["kind"], e["direction"]) for e in self.told()], [("heading", "zh")])
        self.assertEqual(self.room.access()["direction"], "zh")

    async def test_a_direction_that_cannot_be_had_leaves_things_as_they_were_and_says_so(self):
        self.room.said("DIRECTION es-en")
        self.room.said("DIRECTION fr-xx")   # not a direction at all
        await asyncio.sleep(0.2)
        told = self.told()
        self.assertEqual([e["kind"] for e in told], ["error"])
        self.assertIn("es", told[0]["text"])
        self.assertEqual(self.li.direction, "en")

    async def test_the_halls_screen_has_an_address_and_follows_what_the_host_sets(self):
        stage = self.room.access()["stage_address"]
        self.assertEqual(stage, f"http://{self.room.bound}/?key=secret&stage")
        async with websockets.connect(f"ws://{self.room.bound}/listen?ch=none&key=secret", origin=f"http://{self.room.bound}") as ws:
            self.assertIsNone(json.loads(await ws.recv())["stage"])
            self.room.said(json.dumps({"set": "stage", "value": {"both": True, "size": 1.2}}))
            self.assertEqual(json.loads(await asyncio.wait_for(ws.recv(), 5))["stage"], {"both": True, "size": 1.2})
            self.room.said(json.dumps({"set": "stage", "value": {"both": True, "size": 7}}))   # not a size the screen has
        self.assertEqual(self.room.stage, {"both": True, "size": 1.2})
        async with websockets.connect(f"ws://{self.room.bound}/listen?ch=none&key=secret", origin=f"http://{self.room.bound}") as ws:
            self.assertEqual(json.loads(await ws.recv())["stage"], {"both": True, "size": 1.2})   # a screen opened later

    async def test_the_count_says_who_listens_to_what(self):
        at, origin = f"ws://{self.room.bound}/listen?key=secret", f"http://{self.room.bound}"
        async with websockets.connect(f"{at}&ch=interp", origin=origin) as a, websockets.connect(f"{at}&ch=source", origin=origin) as b, \
                websockets.connect(f"{at}&ch=none", origin=origin) as c, websockets.connect(f"{at}&ch=none&screen=1", origin=origin) as d:
            for ws in (a, b, c, d):   # d: the hall's screen, which nobody listens through
                await ws.recv()
            stats = self.room.stats()
        self.assertEqual((stats["listeners"], stats["by"]), (3, {"interp": 1, "source": 1, "none": 1}))
