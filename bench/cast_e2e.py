"""End to end through a broadcast of `dragoman app`, as the host's page and a listener's phone do
it: /room brings a recording at its own pace, /listen hears the interpretation. Starts its own
service on a spare port; the listeners' door is bound to 127.0.0.1 (DRAGOMAN_ROOM_HOST), so this
runs offline and opens nothing to the network.

    python cast_e2e.py [--wav fixtures/en_declaration.wav] [--direction en] [--secs 45]

Two more listeners are the real page (web/listen.html) in a headless Chrome, tapped: one takes the
sound over WebRTC, one is told not to (?ws) and takes the mu-law frames. Run it under
`caffeinate -d`: with the display asleep macOS runs no audio and both hear nothing.

Also: a wrong key is turned away; the page going away leaves the broadcast "lost" and a page that
connects again picks it up at the same address; after STOP nothing listens there.
"""
import argparse
import asyncio
import json
import os
import sys
import time
from urllib.parse import urlparse

import numpy as np
import soundfile as sf
import websockets

from file_e2e import start, until

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
CDP = 9338
LOOK = """(async () => {
  const o = { rtcOn, state: pc && pc.connectionState, paused: rtcEl ? rtcEl.paused : null, ctx: ctx && ctx.state, ahead: ctx ? next - ctx.currentTime : null,
              text: document.querySelector("#interp").innerText.length, status: document.querySelector("#status").textContent };
  if (pc) for (const r of (await pc.getStats()).values()) if (r.type === "inbound-rtp")
    Object.assign(o, { packets: r.packetsReceived, lost: r.packetsLost, energy: r.totalAudioEnergy, concealed: r.concealedSamples,
                       samples: r.totalSamplesReceived, cushion: r.jitterBufferDelay / r.jitterBufferEmittedCount });
  return JSON.stringify(o);
})()"""


class Page:
    """A tab of the headless Chrome, driven over its debugging socket."""

    def __init__(self, ws):
        self.ws, self.n = ws, 0

    @classmethod
    async def open(cls, url):
        import urllib.request
        tab = json.load(urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{CDP}/json/new?about:blank", method="PUT")))
        page = cls(await websockets.connect(tab["webSocketDebuggerUrl"], max_size=None))
        await page.ws.send(json.dumps({"id": 0, "method": "Page.navigate", "params": {"url": url}}))   # not in the line above: its "&" would be Chrome's
        return page

    async def js(self, expression):
        self.n += 1
        await self.ws.send(json.dumps({"id": self.n, "method": "Runtime.evaluate",
                                       "params": {"expression": expression, "userGesture": True, "awaitPromise": True, "returnByValue": True}}))
        while True:
            got = json.loads(await asyncio.wait_for(self.ws.recv(), 20))
            if got.get("id") == self.n:
                return got["result"]["result"].get("value")


async def run(a, port):
    origin = f"http://127.0.0.1:{port}"
    x, sr = sf.read(a.wav, dtype="int16")
    assert sr == 16000 and x.ndim == 1, "a 16 kHz mono recording"
    proc = start(port, os.path.join(a.tmp, "files"))
    ok = True

    def check(what, good):
        nonlocal ok
        ok &= bool(good)
        print(("ok   " if good else "FAIL ") + what)

    try:
        async with websockets.connect(f"ws://127.0.0.1:{port}/control", origin=origin) as control:
            await until(control, lambda m: m["kind"] == "state" and m["phase"] == "ready", 120)
            t0 = time.time()
            host = await websockets.connect(f"ws://127.0.0.1:{port}/room?direction={a.direction}", origin=origin)
            ready = json.loads(await asyncio.wait_for(host.recv(), 60))
            assert ready["kind"] == "ready", ready
            at = urlparse(ready["address"])
            door, key = f"{at.hostname}:{at.port}", at.query
            print(f"ready after {time.time() - t0:.1f} s; the QR code is {len(ready['qr'])} bytes of SVG")
            snap = await until(control, lambda m: m["kind"] == "state" and m["cast"] == "on", 10)
            check("the key is not in the state the page may copy out", key.split("=")[1] not in json.dumps(snap))
            try:
                async with websockets.connect(f"ws://{door}/listen?key=wrong", origin=f"http://{door}") as bad:
                    await asyncio.wait_for(bad.recv(), 5)
                    check("a wrong key is turned away", False)
            except websockets.ConnectionClosed as e:   # over the socket, so the listener page can say so
                check("a wrong key is turned away (1008)", e.rcvd.code == 1008)

            heard = dict(texts=[], frames=0, hello=None)
            host_side = dict(texts=[], queued=0.0, listeners=0, binary=0)

            async def listener():
                async with websockets.connect(f"ws://{door}/listen?ch=interp&{key}", origin=f"http://{door}") as ws:
                    async for msg in ws:
                        if isinstance(msg, bytes):
                            heard["frames"] += 1
                        else:
                            ev = json.loads(msg)
                            if ev["kind"] == "hello":
                                heard["hello"] = ev
                            elif ev["kind"] in ("final", "interp"):
                                heard["texts"].append(ev)

            async def host_reads(ws):
                async for msg in ws:
                    if isinstance(msg, bytes):
                        host_side["binary"] += 1
                        continue
                    ev = json.loads(msg)
                    if ev["kind"] == "stats":
                        host_side["queued"] = max(host_side["queued"], ev["queued"])
                        host_side["listeners"] = max(host_side["listeners"], ev["listeners"])
                    elif ev["kind"] in ("final", "interp"):
                        host_side["texts"].append(ev)

            async def bring(ws, pcm):
                at = time.monotonic()
                for i in range(0, len(pcm), 1600):
                    await ws.send(pcm[i:i + 1600].tobytes())
                    at += 0.1
                    await asyncio.sleep(max(0.0, at - time.monotonic()))

            import subprocess
            chrome = subprocess.Popen([CHROME, "--headless=new", f"--user-data-dir={a.tmp}/profile", "--no-first-run", "--disable-audio-output",
                                       f"--remote-debugging-port={CDP}", "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            await asyncio.sleep(2)
            pages = {"webrtc": await Page.open(f"http://{door}/?{key}"), "socket": await Page.open(f"http://{door}/?{key}&ws")}
            await asyncio.sleep(1.5)
            for page in pages.values():
                await page.js('document.getElementById("start").click()')
            tasks = [asyncio.ensure_future(listener()), asyncio.ensure_future(host_reads(host))]
            t_tap = time.time()
            half = a.secs * 16000 // 2
            await bring(host, x[:half])
            await host.close()                                   # the page reloads: no STOP
            await until(control, lambda m: m["kind"] == "state" and m["cast"] == "lost", 10)
            host = await websockets.connect(f"ws://127.0.0.1:{port}/room", origin=origin)
            again = json.loads(await asyncio.wait_for(host.recv(), 10))
            check("a page that comes back picks the broadcast up at the same address", again.get("address") == ready["address"])
            tasks.append(asyncio.ensure_future(host_reads(host)))
            await bring(host, x[half:2 * half])
            await asyncio.sleep(6)                               # the tail is spoken
            finals = sum(e["kind"] == "final" for e in heard["texts"])
            units = sum(e["kind"] == "interp" for e in heard["texts"])
            print(f"listener: hello {heard['hello'] and (heard['hello']['direction'], heard['hello']['target'])}, {finals} finals, "
                  f"{units} interpretation units, {heard['frames']} audio frames ({heard['frames'] / 10:.0f} s of sound)")
            print(f"host: {len(host_side['texts'])} text events, most listeners {host_side['listeners']}, backlog at most {host_side['queued']} s")
            check("the listener heard it", finals >= 2 and units >= 6 and heard["frames"] >= 100)
            check("the host gets the text and no audio", len(host_side["texts"]) >= 8 and host_side["binary"] == 0)
            check("the host sees the listeners", host_side["listeners"] == 3)
            seen = {name: json.loads(await page.js(LOOK)) for name, page in pages.items()}
            w, k = seen["webrtc"], seen["socket"]
            print("page over WebRTC:", {n: round(v, 3) if isinstance(v, float) else v for n, v in w.items()})
            print("page over the socket:", {n: round(v, 3) if isinstance(v, float) else v for n, v in k.items()})
            took = time.time() - t_tap
            check("the page took the sound over WebRTC", w["rtcOn"] and w["state"] == "connected" and w["paused"] is False and w["ctx"] is None)
            check("and got nearly all of it", w.get("packets", 0) > took * 50 * 0.9 and w.get("lost", 1) == 0 and w.get("energy", 0) > 0.001)
            check("with the cushion asked for", 0.15 < w.get("cushion", 0) < 0.6)
            check("the page told to use the socket did, and it sounds", not k["rtcOn"] and k["state"] is None and k["ctx"] == "running" and k["ahead"] > -15)   # ahead: seconds of sound still scheduled; silence is not sent, so after the last words it runs negative
            check("both show the text", w["text"] > 20 and k["text"] > 20)
            async with websockets.connect(f"ws://{door}/listen?ch=none&{key}", origin=f"http://{door}") as ws:   # someone new
                recent = json.loads(await ws.recv())["recent"]
            async with websockets.connect(f"ws://{door}/listen?ch=none&after={recent[-3]['n']}&{key}", origin=f"http://{door}") as ws:   # someone back
                missed = json.loads(await ws.recv())["recent"]
            check("a page that comes back is given what it missed, no more", [m["n"] for m in missed][:2] == [r["n"] for r in recent[-2:]] and len(missed) < 8)
            chrome.terminate()
            await host.send("STOP")
            done = await until(control, lambda m: m["kind"] == "state" and m["busy"] is None, 20)
            check("stopped: nothing is busy, no broadcast", done["cast"] is None)
            kept = [f for f in done["files"] if f.get("kind") == "cast"]
            check("the broadcast is in the file list, finished", len(kept) == 1 and kept[0]["state"] == "done")
            if kept:
                import urllib.request
                meta = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/files/{kept[0]['id']}/meta.json").read())
                both = [r for r in meta["sentences"] if r["src"] and r["text"]]
                print("the record:", kept[0]["name"], meta["source_duration"], "s of source,", meta["duration"], "s of interpretation,",
                      len(meta["sentences"]), "sentences;", both[0]["a"], both[0]["src"][:50], "->", both[0]["text"][:30])
                check("with its sound on one clock and its sentences paired", abs(meta["source_duration"] - a.secs) < 8
                      and -1 < meta["duration"] - meta["source_duration"] < 20 and len(both) >= 2 and both[0]["a"] < 2.5
                      and all(x["a"] <= y["a"] for x, y in zip(meta["sentences"], meta["sentences"][1:])))
                sizes = {n: len(urllib.request.urlopen(f"http://127.0.0.1:{port}/files/{kept[0]['id']}/{n}").read()) for n in ("source.m4a", "interp.m4a", "source.srt", "interp.srt")}
                check(f"and its files {sizes}", all(v > 200 for v in sizes.values()))
            try:
                async with websockets.connect(f"ws://{door}/listen?{key}", origin=f"http://{door}"):
                    check("the door is closed", False)
            except OSError:
                check("the door is closed", True)
            for task in tasks:
                task.cancel()
    finally:
        proc.terminate()
        proc.wait(timeout=90)   # a broadcast cut off mid-sentence finishes what it heard first (up to 30 s)
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    import tempfile
    ap = argparse.ArgumentParser()
    ap.add_argument("--wav", default="fixtures/en_declaration.wav")
    ap.add_argument("--direction", default="en")
    ap.add_argument("--secs", type=int, default=45)
    ap.add_argument("--port", type=int, default=8782)
    a = ap.parse_args()
    os.environ["DRAGOMAN_ROOM_HOST"] = "127.0.0.1"
    with tempfile.TemporaryDirectory() as tmp:
        a.tmp = tmp
        os.environ["DRAGOMAN_GLOSSARIES"] = os.path.join(tmp, "glossaries")
        os.environ["DRAGOMAN_FILES"] = os.path.join(tmp, "files")   # the broadcast's record: not among the person's own files
        raise SystemExit(asyncio.run(run(a, a.port)))
