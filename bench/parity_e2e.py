"""What the page took over from the command line, against the real service and the real models, no browser:

    python parity_e2e.py        (in bench/, about 3 minutes; nothing else on the GPU)

1. /live with voices=speaker and record=1: a session that is kept becomes an entry of the file
   list, and CANCEL in the middle does not end it.
2. /room with voices=speaker: the hall's screen has an address that serves the page, what the host
   sets for it reaches a listener, and another direction is told to the listener and then heard.
"""
import asyncio
import json
import os
import sys
import tempfile
import time
import urllib.request

import numpy as np
import soundfile as sf
import websockets

from file_e2e import start, until

PORT = 8787


def pcm(path, seconds):
    x, sr = sf.read(path, dtype="float32")
    assert sr == 16000 and x.ndim == 1, path
    return (np.clip(x[:int(seconds * sr)], -1, 1) * 32767).astype("<i2")


async def bring(ws, sound, got, midway=None):
    """Feed at the pace of speech while reading what comes back; midway(): once, half-way through."""
    async def read():
        async for m in ws:
            if isinstance(m, str):
                got.append(json.loads(m))
    reader = asyncio.ensure_future(read())
    t0 = time.perf_counter()
    for i in range(0, len(sound), 1600):
        if midway and i >= len(sound) // 2:
            await midway()
            midway = None
        await ws.send(sound[i:i + 1600].tobytes())
        await asyncio.sleep(max(0.0, t0 + (i + 1600) / 16000 - time.perf_counter()))
    await asyncio.sleep(6)   # what was said last is still on its way
    reader.cancel()


async def ready(ws):
    while True:
        m = await asyncio.wait_for(ws.recv(), 120)
        if isinstance(m, str):
            ev = json.loads(m)
            if ev["kind"] == "error":
                raise SystemExit(f"FAIL: {ev}")
            if ev["kind"] == "ready":
                return ev


async def main():
    tmp = tempfile.mkdtemp(prefix="dragoman-parity-")
    os.environ.update(DRAGOMAN_SETTINGS=os.path.join(tmp, "settings.json"), DRAGOMAN_ROOM_HOST="127.0.0.1")
    proc = start(PORT, os.path.join(tmp, "files"))
    origin, at, bad = f"http://127.0.0.1:{PORT}", f"ws://127.0.0.1:{PORT}", []

    def check(name, ok, detail=""):
        print(("ok    " if ok else "FAIL  ") + name + (f"  {detail}" if detail else ""), flush=True)
        if not ok:
            bad.append(name)
    try:
        async with websockets.connect(f"{at}/control", origin=origin) as control:
            await until(control, lambda m: m.get("phase") == "ready", 180)
            en, zh = pcm("fixtures/en_declaration.wav", 40), pcm("fixtures/zh_talk.wav", 30)

            got = []
            async with websockets.connect(f"{at}/live?direction=en&layout=mono&voices=speaker&record=1", origin=origin) as ws:
                await ready(ws)
                await bring(ws, en, got, midway=lambda: ws.send("CANCEL"))
            kinds = [e["kind"] for e in got]
            check("a session in the speaker's own voice hears and speaks", kinds.count("final") >= 2 and kinds.count("interp") >= 3, f"final {kinds.count('final')} interp {kinds.count('interp')}")
            check("skipping to now is no error", "error" not in kinds)
            done = await until(control, lambda m: m.get("kind") == "state" and not m.get("busy") and any(f["state"] == "done" for f in m.get("files", [])), 60)
            entry = next(f for f in done["files"] if f["state"] == "done")
            check("the session that was kept is in the file list", entry.get("kind") == "cast" and (entry.get("seconds") or 0) > 30, f"{entry.get('name')} {entry.get('seconds')} s")

            got = []
            async with websockets.connect(f"{at}/room?direction=en&voices=speaker&record=0", origin=origin) as ws:
                access = await ready(ws)
                door = access["address"].split("//")[1].split("/")[0]
                with urllib.request.urlopen(access["stage_address"], timeout=5) as r:
                    check("the hall's screen opens", r.status == 200 and b"stagebar" in r.read(), access["stage_address"].split("?")[0])
                heard = []
                async with websockets.connect(f"ws://{door}/listen?ch=none&key={access['address'].split('key=')[1]}", origin=f"http://{door}") as phone:
                    hello = json.loads(await phone.recv())
                    check("a listener starts with the direction and no screen settings", (hello["direction"], hello["stage"]) == ("en", None))

                    async def listen():
                        async for m in phone:
                            if isinstance(m, str):
                                heard.append(json.loads(m))
                    listening = asyncio.ensure_future(listen())
                    await ws.send(json.dumps({"set": "stage", "value": {"both": True, "size": 1.2}}))
                    await bring(ws, en[:16000 * 15], got, midway=lambda: ws.send("CANCEL"))
                    await ws.send("DIRECTION zh")
                    await asyncio.sleep(5)
                    before = len([e for e in heard if e.get("kind") == "final"])
                    await bring(ws, zh, got)
                    listening.cancel()
                headings = [e for e in heard if e.get("kind") == "heading"]
                check("what the host set for the screen reaches a listener", any(h["stage"] == {"both": True, "size": 1.2} for h in headings))
                check("another direction is told to the listener", bool(headings) and (headings[-1]["direction"], headings[-1]["target"]) == ("zh", "en"))
                check("the host's page is told too", any(e.get("kind") == "heading" and e["direction"] == "zh" for e in got))
                later = [e["text"] for e in heard if e.get("kind") == "final"][before:]
                check("Chinese is heard after the change", any("一" <= c <= "鿿" for text in later for c in text), f"{len(later)} finals")
                said = [e["text"] for e in heard if e.get("kind") == "interp"][-3:]
                check("and said in English", bool(said) and all(not any("一" <= c <= "鿿" for c in text) for text in said), repr(said[-1:]) )
                stats = [e for e in got if e.get("kind") == "stats"]
                check("the count says who listens to what", bool(stats) and any(s.get("by", {}).get("none") == 1 and s["listeners"] == 1 for s in stats))
                await ws.send("STOP")
            await until(control, lambda m: m.get("kind") == "state" and not m.get("busy"), 60)
    finally:
        proc.terminate()
    print("FAIL: " + "; ".join(bad) if bad else "PASS")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
