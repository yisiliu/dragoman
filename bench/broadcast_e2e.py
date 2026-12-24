"""End to end through `dragoman broadcast` (the command line's): a recording brought the way the
browser extension brings it, and two real listener pages in a headless Chrome - one takes the
sound over WebRTC, one is told not to (&ws) and takes the mu-law frames. Everything on 127.0.0.1.
Then SIGTERM: the process and its recognizer and voice must be gone.

    caffeinate -d python broadcast_e2e.py [--wav fixtures/en_declaration.wav] [--direction en] [--secs 40]
"""
import argparse
import asyncio
import json
import os
import signal
import subprocess
import sys
import tempfile
import time

import soundfile as sf
import websockets

from cast_e2e import CDP, CHROME, LOOK, Page


async def run(a, tmp):
    x, sr = sf.read(a.wav, dtype="int16")
    assert sr == 16000 and x.ndim == 1, "a 16 kHz mono recording"
    proc = subprocess.Popen([sys.executable, "-m", "dragoman", "broadcast", "--direction", a.direction, "--host", "127.0.0.1", "--port", str(a.port)],
                            stdout=subprocess.PIPE, stderr=open(f"{tmp}/stderr", "w"), text=True,
                            env=dict(os.environ, PYTHONFAULTHANDLER="1"))
    chrome, ok = None, True

    def check(what, good):
        nonlocal ok
        ok &= bool(good)
        print(("ok   " if good else "FAIL ") + what)

    try:
        t0 = time.time()
        while True:
            line = proc.stdout.readline()
            assert line, "dragoman broadcast ended before it was ready"
            if "interpreting" in line or "同传就绪" in line:
                break
        print(f"ready after {time.time() - t0:.0f} s")
        chrome = subprocess.Popen([CHROME, "--headless=new", f"--user-data-dir={tmp}/profile", "--no-first-run", "--disable-audio-output",
                                   f"--remote-debugging-port={CDP}", "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        await asyncio.sleep(2)
        pages = {"webrtc": await Page.open(f"http://127.0.0.1:{a.port}/"), "socket": await Page.open(f"http://127.0.0.1:{a.port}/?ws")}
        await asyncio.sleep(1.5)
        for page in pages.values():
            await page.js('document.getElementById("start").click()')
        t_tap = time.time()
        async with websockets.connect(f"ws://127.0.0.1:{a.port}/") as source:
            assert json.loads(await source.recv())["kind"] == "ready"
            at = time.monotonic()
            for i in range(0, a.secs * 16000, 1600):
                await source.send(x[i:i + 1600].tobytes())
                at += 0.1
                await asyncio.sleep(max(0.0, at - time.monotonic()))
            await asyncio.sleep(6)   # the tail is spoken
        seen = {name: json.loads(await page.js(LOOK)) for name, page in pages.items()}
        w, k = seen["webrtc"], seen["socket"]
        print("page over WebRTC:", {n: round(v, 3) if isinstance(v, float) else v for n, v in w.items()})
        print("page over the socket:", {n: round(v, 3) if isinstance(v, float) else v for n, v in k.items()})
        took = time.time() - t_tap
        check("the page took the sound over WebRTC", w["rtcOn"] and w["state"] == "connected" and w["paused"] is False and w["ctx"] is None)
        check("and got nearly all of it", w.get("packets", 0) > took * 50 * 0.9 and w.get("lost", 1) == 0 and w.get("energy", 0) > 0.001)
        check("the page told to use the socket did, and it sounds", not k["rtcOn"] and k["state"] is None and k["ctx"] == "running" and k["ahead"] > -15)
        check("both show the text", w["text"] > 20 and k["text"] > 20)
    finally:
        if chrome:
            chrome.terminate()
        kids = subprocess.run(["pgrep", "-P", str(proc.pid)], capture_output=True, text=True).stdout.split()   # the recognizer, the voice
        t0 = time.time()
        proc.terminate()
        try:
            proc.wait(timeout=60)
            await asyncio.sleep(1)
            left = [k for k in kids if subprocess.run(["ps", "-p", k], capture_output=True).returncode == 0]
            check(f"SIGTERM ends it ({time.time() - t0:.0f} s) and of the {len(kids)} processes it started none is left", kids and not left)
        except subprocess.TimeoutExpired:
            check("SIGTERM ends it within 60 s", False)
            proc.send_signal(signal.SIGABRT)   # with PYTHONFAULTHANDLER: where every thread was
            proc.wait(timeout=10)
            for k in kids:
                subprocess.run(["kill", k], capture_output=True)
            print("".join(x for x in open(f"{tmp}/stderr") if "resampler" not in x)[-6000:])
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--wav", default="fixtures/en_declaration.wav")
    ap.add_argument("--direction", default="en")
    ap.add_argument("--secs", type=int, default=40)
    ap.add_argument("--port", type=int, default=8771)
    a = ap.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        raise SystemExit(asyncio.run(run(a, tmp)))
