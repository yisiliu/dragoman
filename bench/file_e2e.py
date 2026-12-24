"""End to end through `dragoman app` as the page does it: upload a recording over /file, follow the
job on /control, fetch the results. Starts its own service on a spare port (translation server on
8790, as the app; about 20 s to load) with a throwaway files folder.

    python file_e2e.py [--wav fixtures/zh_talk.wav] [--direction zh] [--restart]

--restart also ends the service in the middle of the job and starts it again: the job must be
listed as interrupted, and trying it again must finish it without listening twice.
"""
import argparse
import asyncio
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request

import websockets

from dragoman.media import decode

CHUNK = 1 << 20


def start(port, files):
    env = dict(os.environ, DRAGOMAN_FILES=files)
    proc = subprocess.Popen([sys.executable, "-m", "dragoman", "app", "--port", str(port)], env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    proc.stdout.readline()
    return proc


async def snapshots(ws):
    async for raw in ws:
        m = json.loads(raw)
        if m.get("kind") in ("state", "job"):
            yield m


async def until(ws, test, timeout):
    async def go():
        async for m in snapshots(ws):
            if test(m):
                return m
    return await asyncio.wait_for(go(), timeout)


async def upload(port, origin, path, direction):
    size = os.path.getsize(path)
    async with websockets.connect(f"ws://127.0.0.1:{port}/file", origin=origin) as ws:
        await ws.send(json.dumps({"name": os.path.basename(path), "size": size, "direction": direction}))
        job = json.loads(await ws.recv())
        assert job["kind"] == "go", job
        with open(path, "rb") as f:
            while chunk := f.read(CHUNK):
                await ws.send(chunk)
                assert json.loads(await ws.recv())["kind"] == "got"
        assert json.loads(await ws.recv())["kind"] == "done"
    return job["id"]


def fetch(port, job, name):
    req = urllib.request.Request(f"http://127.0.0.1:{port}/files/{job}/{name}", headers={"Sec-Fetch-Site": "same-origin"})
    return urllib.request.urlopen(req, timeout=30).read()


async def run(args, port, files):
    origin = f"http://127.0.0.1:{port}"
    proc = start(port, files)
    try:
        async with websockets.connect(f"ws://127.0.0.1:{port}/control", origin=origin) as ws:
            first = await until(ws, lambda m: m["kind"] == "state" and m["phase"] in ("ready", "failed", "need-setup"), 120)
            assert first["phase"] == "ready" and first["file_ready"], (first["phase"], first.get("error"))
            t0 = time.time()
            job = await upload(port, origin, args.wav, args.direction)
            print(f"uploaded {os.path.getsize(args.wav) / 1e6:.1f} MB in {time.time() - t0:.2f} s -> {job}")
            if args.restart:
                await until(ws, lambda m: m["kind"] == "job" and m["stage"] == "translate", 900)
                proc.terminate()
                proc.wait(timeout=30)
                print("service ended during translate")
        if args.restart:
            assert subprocess.run(["pgrep", "-f", f"dragoman.filejob {files}"], capture_output=True).returncode == 1, "the job child outlived the service"
            proc = start(port, files)
            async with websockets.connect(f"ws://127.0.0.1:{port}/control", origin=origin) as ws:
                snap = await until(ws, lambda m: m["kind"] == "state" and m["phase"] == "ready", 120)
                assert [(f["id"], f["state"]) for f in snap["files"]] == [(job, "interrupted")], snap["files"]
                await ws.send(json.dumps({"do": "file-retry", "id": job}))
                stages = []
                async for m in snapshots(ws):
                    if m["kind"] == "job" and m["stage"] not in stages:
                        stages.append(m["stage"])
                    if m["kind"] == "state" and m["job"] and m["job"]["state"] != "running":
                        break
                print("stages after the retry:", stages)
                assert "translate" in stages or "synthesize" in stages, stages
                done = m
        else:
            async with websockets.connect(f"ws://127.0.0.1:{port}/control", origin=origin) as ws:
                done = await until(ws, lambda m: m["kind"] == "state" and m["job"] and m["job"]["state"] != "running", 3600)
        assert done["job"]["state"] == "done", done["job"]
        assert done["busy"] is None
        meta = json.loads(fetch(port, job, "meta.json"))
        results = os.path.join(files, "fetched")
        os.makedirs(results, exist_ok=True)
        for name in ("interp.m4a", "source.m4a", "source.srt", "interp.srt"):
            with open(os.path.join(results, name), "wb") as f:
                f.write(fetch(port, job, name))
        seconds = len(decode(os.path.join(results, "interp.m4a"), 24000)) / 24000
        cues = open(os.path.join(results, "interp.srt"), encoding="utf-8").read().count("-->")
        print(f"{len(meta['sentences'])} sentences, {cues} cues, source {meta['source_duration']} s, interpretation {seconds:.1f} s, "
              f"timings {meta['timings']}, total {time.time() - t0:.0f} s")
        ok = len(meta["sentences"]) >= 3 and cues == len(meta["sentences"]) and abs(seconds - meta["duration"]) < 0.5
        print("PASS" if ok else "FAIL")
        return 0 if ok else 1
    finally:
        proc.terminate()
        proc.wait(timeout=30)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--wav", default="fixtures/zh_talk.wav")
    ap.add_argument("--direction", default="zh")
    ap.add_argument("--restart", action="store_true")
    ap.add_argument("--port", type=int, default=8782)
    a = ap.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        raise SystemExit(asyncio.run(run(a, a.port, os.path.join(tmp, "files"))))
