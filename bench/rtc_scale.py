"""What N WebRTC listeners cost the process that runs a broadcast: the real door (room.Room) with
an interpreter that only hums, listeners that are aiortc connections in five other processes.

    python rtc_scale.py [--n 10 50 100 200] [--secs 30]

Per N: the door's CPU (cores), the latest the event loop woke (ms; the pump beats every 20 ms),
its memory, and what the listeners got (packets a second each: 50 is all of it). The listeners
share this machine's CPU with the door, so a real room is kinder than this - but a real Wi-Fi is
not measured here at all (200 listeners are 10,000 small packets a second through one access point).
"""
import argparse
import asyncio
import json
import resource
import subprocess
import sys
import time

import numpy as np
import websockets


class Hum:
    direction, target, error = "en", "zh", None

    def __init__(self):
        self.t = 0

    def feed(self, pcm):
        pass

    def read(self, n):
        out = (0.2 * np.sin(2 * np.pi * 330 * (np.arange(n) + self.t) / 24000)).astype(np.float32)[:, None]
        self.t += n
        return out

    def backlog(self):
        return 0.0

    def close(self, drain=True):
        pass


async def door(port, secs):
    from dragoman import room
    r = room.Room(key="k")
    r.li = Hum()
    await r.open("127.0.0.1", port)
    print("READY", flush=True)
    loop, worst, peak = asyncio.get_running_loop(), 0.0, 0
    await asyncio.sleep(secs * 0.4)   # the listeners arrive; then measure
    cpu, wall, end = time.process_time(), time.monotonic(), time.monotonic() + secs * 0.5
    while time.monotonic() < end:
        t = loop.time()
        await asyncio.sleep(0.02)
        worst = max(worst, loop.time() - t - 0.02)
        peak = max(peak, r.stats()["rtc"])
    print(json.dumps({"cores": round((time.process_time() - cpu) / (time.monotonic() - wall), 2), "loop_late_ms": round(worst * 1000),
                      "connected": peak, "rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 2 ** 20)}), flush=True)
    await asyncio.sleep(secs * 0.2)   # stay until the listeners have done their counting
    await r.close()


async def one(port, secs):
    from aiortc import RTCPeerConnection, RTCSessionDescription
    from dragoman import rtc
    pc, got, t0 = RTCPeerConnection(rtc.configuration()), [0, None], time.monotonic()
    pc.addTransceiver("audio", direction="recvonly")

    @pc.on("track")
    def on_track(track):
        async def pull():
            try:
                while True:
                    await track.recv()
                    got[0] += 1
                    got[1] = got[1] or time.monotonic()
            except Exception:
                pass
        asyncio.ensure_future(pull())
    async with websockets.connect(f"ws://127.0.0.1:{port}/listen?key=k&ch=none", origin=f"http://127.0.0.1:{port}") as ws:
        await ws.recv()
        await pc.setLocalDescription(await pc.createOffer())
        await ws.send(json.dumps({"rtc": "offer", "sdp": pc.localDescription.sdp, "ch": "interp"}))
        while True:
            said = json.loads(await ws.recv())
            if said.get("kind") == "rtc":
                break
        await pc.setRemoteDescription(RTCSessionDescription(sdp=said["sdp"], type="answer"))
        await asyncio.sleep(max(0.0, t0 + secs - time.monotonic()) / 2)
        counts = []
        for _ in range(2):   # packets that arrived between two looks: not the frames decoded, which trail behind
            counts.append((time.monotonic(), sum(r.packetsReceived for r in (await pc.getStats()).values() if r.type == "inbound-rtp")))
            await asyncio.sleep(max(0.0, t0 + secs - time.monotonic()))
    rate = (counts[1][1] - counts[0][1]) / (counts[1][0] - counts[0][0]) if got[1] else 0.0
    await pc.close()
    return rate, (got[1] - t0) if got[1] else None


async def listeners(port, n, secs):
    out = await asyncio.gather(*(one(port, secs) for _ in range(n)), return_exceptions=True)
    print(json.dumps([list(o) if not isinstance(o, Exception) else [0.0, None] for o in out]))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, nargs="+", default=[10, 50, 100, 200])
    ap.add_argument("--secs", type=int, default=30)
    ap.add_argument("--port", type=int, default=8797)
    ap.add_argument("--role")
    ap.add_argument("--count", type=int)
    a = ap.parse_args()
    if a.role == "door":
        asyncio.run(door(a.port, a.secs))
    elif a.role == "listeners":
        asyncio.run(listeners(a.port, a.count, a.secs))
    else:
        for n in a.n:
            d = subprocess.Popen([sys.executable, __file__, "--role", "door", "--port", str(a.port), "--secs", str(a.secs)], stdout=subprocess.PIPE, text=True)
            d.stdout.readline()
            ps = [subprocess.Popen([sys.executable, __file__, "--role", "listeners", "--port", str(a.port), "--count", str(n // 5), "--secs", str(int(a.secs * 0.95))],
                                   stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True) for _ in range(5)]
            got = [x for p in ps for x in json.loads(p.communicate()[0] or "[]")]
            door_says = json.loads(d.communicate()[0].strip().splitlines()[-1])
            rates = sorted(r for r, _ in got)
            first = sorted(f for _, f in got if f is not None)
            print(f"{n:4d} listeners: door {door_says}; packets/s a listener min {rates[0]:.1f} median {rates[len(rates) // 2]:.1f}; "
                  f"heard nothing {sum(f is None for _, f in got)}; first sound after median {first[len(first) // 2]:.1f} s, latest {first[-1]:.1f} s" if first else f"{n}: nobody heard anything")
