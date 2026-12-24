"""End to end through the page's "computer sound": a headless Chrome with two tabs, one playing a
recording, the other the page of `dragoman app` capturing it (getDisplayMedia), and what the page
heard and got back. Nothing reaches the loudspeaker (--disable-audio-output; --mute-audio would
also silence what is captured). A share needs a real click, so the test clicks Start itself.

    caffeinate -d python tab_e2e.py [--wav fixtures/en_declaration.wav] [--direction en] [--secs 60]

One capture per browser: a second getDisplayMedia in the same headless page fails with
InvalidStateError (2026-12-22, Chrome 160; not understood - stop-then-start is a hand test).
"""
import argparse
import asyncio
import functools
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

import websockets

from app_e2e import CHROME, PORT, answering

SRC, CDP = 8798, 9334
PAGE = '<!doctype html><title>DGSRC</title><audio src="a.wav" autoplay loop></audio>'


def cdp(path, method="GET"):
    with urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{CDP}{path}", method=method), timeout=5) as r:
        return json.load(r)


async def run(a, tmp):
    chrome = subprocess.Popen(
        [CHROME, "--headless=new", f"--user-data-dir={tmp}/profile", "--no-first-run", f"--remote-debugging-port={CDP}",
         "--autoplay-policy=no-user-gesture-required", "--disable-audio-output",
         "--auto-select-tab-capture-source-by-title=DGSRC", "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:
                cdp("/json/version")
                break
            except OSError:
                time.sleep(0.2)
        cdp(f"/json/new?http://127.0.0.1:{SRC}/", "PUT")
        page = cdp(f"/json/new?http://127.0.0.1:{PORT}/?e2e=tab&direction={a.direction}", "PUT")
        async with websockets.connect(page["webSocketDebuggerUrl"], max_size=None) as ws:
            n = 0

            async def js(expr):
                nonlocal n
                n += 1
                await ws.send(json.dumps({"id": n, "method": "Runtime.evaluate",
                                          "params": {"expression": expr, "returnByValue": True, "userGesture": True}}))
                while True:
                    m = json.loads(await asyncio.wait_for(ws.recv(), 30))
                    if m.get("id") == n:
                        return m["result"].get("result", {}).get("value")

            async def until(expr, secs):
                for _ in range(secs * 2):
                    if await js(expr):
                        return True
                    await asyncio.sleep(0.5)
                return False

            go = 'document.querySelector("#go")'
            if not await until(f'window.dragomanE2E && !document.querySelector("#v-main").hidden && !{go}.disabled', 120):
                return None, "the page never became ready"
            await js(f"{go}.click()")
            if not await until('dragomanE2E().session === "running"', 60):
                return await js("dragomanE2E()"), "the session did not start"
            await asyncio.sleep(a.secs)
            return await js("dragomanE2E()"), ""
    finally:
        chrome.terminate()
        chrome.wait()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--wav", default="fixtures/en_declaration.wav")
    ap.add_argument("--direction", default="en")
    ap.add_argument("--secs", type=int, default=60)
    a = ap.parse_args()
    if answering():
        sys.exit(f"something already answers on {PORT}: stop it first")
    with tempfile.TemporaryDirectory() as tmp:
        os.mkdir(f"{tmp}/www")
        shutil.copy(a.wav, f"{tmp}/www/a.wav")
        with open(f"{tmp}/www/index.html", "w") as f:
            f.write(PAGE)
        http.server.SimpleHTTPRequestHandler.log_message = lambda *args: None
        http.server.ThreadingHTTPServer.allow_reuse_address = True
        src = http.server.ThreadingHTTPServer(("127.0.0.1", SRC), functools.partial(http.server.SimpleHTTPRequestHandler, directory=f"{tmp}/www"))
        threading.Thread(target=src.serve_forever, daemon=True).start()
        app = subprocess.Popen([sys.executable, "-m", "dragoman", "app"], env=dict(os.environ, DRAGOMAN_E2E="1"),
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(40):
                if answering():
                    break
                time.sleep(0.5)
            else:
                sys.exit("dragoman app did not start")
            result, why = asyncio.run(run(a, tmp))
        finally:
            app.terminate()
            app.wait()
    if result is None:
        sys.exit(f"FAIL: {why}")
    ok = not why and result["final"] >= 3 and result["interp"] >= 10 and result["suppressed"]
    print(f"final={result['final']} interp={result['interp']} frames back={result['frames']} tab silenced={result['suppressed']}"
          + (f"  ({why}; the page says: {result['trouble']})" if why else ""))
    for line in result["heard"][:4]:
        print("   ", line[:110])
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
