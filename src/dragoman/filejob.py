"""`dragoman file --job DIR`: one file job for a front end that owns this process (dragoman app).

DIR holds `source` (the upload, no extension: FFmpeg reads the content) and `job.json` (name,
direction). This writes, each as a .part renamed when whole:
    sentences.json translations.json    checkpoints: a retry does not listen or translate again
    source.m4a interp.m4a               the original sound and the interpretation, same timeline
    source.srt interp.srt
    meta.json                           written LAST: its presence means the job is done
stdout carries only JSON lines ({"stage", "done", "total", "text"}, then {"ok": true|false, ...});
everything else, libraries included, goes to stderr. A failure is a code the front end has its own
words for. The process ends when stdin closes: a front end that was killed leaves nothing on the
GPU. It never starts a translation server (interpret(ensure_mt=False)): nobody would stop it.
"""
import errno
import json
import os
import sys
import threading
import time
import traceback

VERSION = 1
OUTPUTS = ("source.m4a", "interp.m4a", "source.srt", "interp.srt", "meta.json")


def atomic(path, write):
    write(path + ".part")
    os.replace(path + ".part", path)


def write_json(path, value):
    def write(tmp):
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(value, f, ensure_ascii=False)
    atomic(path, write)


class Store:
    """The job folder as the checkpoint store of offline.interpret: get(name) / put(name, value)."""

    def __init__(self, folder):
        self.folder = folder

    def get(self, name):
        try:
            with open(os.path.join(self.folder, name + ".json"), encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return None

    def put(self, name, value):
        write_json(os.path.join(self.folder, name + ".json"), value)


def code_of(exc):
    """-> (code, detail) of whatever ended a job."""
    code = getattr(exc, "code", None)
    if isinstance(code, str):
        return code, getattr(exc, "detail", "")
    if isinstance(exc, OSError) and exc.errno == errno.ENOSPC:
        return "disk", str(exc)
    return "crashed", "".join(traceback.format_exception(exc))[-2000:]


def write_results(folder, job, x, res):
    """x: the source, mono 16 kHz; res: what offline.interpret returned."""
    from dragoman.align import srt
    from dragoman.langs import pair
    from dragoman.media import write_m4a
    from dragoman.offline import SR_IN, SR_OUT
    direction, target = pair(job["direction"])
    atomic(os.path.join(folder, "source.m4a"), lambda p: write_m4a(p, x, SR_IN, bitrate=48000))
    atomic(os.path.join(folder, "interp.m4a"), lambda p: write_m4a(p, res["track"], SR_OUT))
    for name, cues in (("source.srt", res["sentences"]), ("interp.srt", res["cues"])):
        def write(tmp, cues=cues):
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(srt(cues))
        atomic(os.path.join(folder, name), write)
    meta = dict(
        version=VERSION, name=job.get("name", ""), direction=direction, target=target,
        duration=round(len(res["track"]) / SR_OUT, 2), source_duration=round(len(x) / SR_IN, 2),
        finished=int(time.time()), timings=res["timings"], silent=res["silent"],
        sentences=[dict(a=round(a, 2), b=round(b, 2), src=src, start=round(pl.start, 2),
                        end=round(pl.start + pl.duration, 2), text=text, speed=round(pl.speed, 3))
                   for (a, b, src), text, pl in zip(res["sentences"], res["translations"], res["placements"])])
    write_json(os.path.join(folder, "meta.json"), meta)
    return meta


def run(args, interpret=None, decode=None, out=None, watch_stdin=True):
    if out is None:
        out = os.fdopen(os.dup(1), "w", encoding="utf-8")
        os.dup2(2, 1)   # a library that prints does not break the JSON lines
    if watch_stdin:
        def watch():
            # whatever is sent is dropped; only the end matters. The descriptor, not sys.stdin: a thread
            # blocked inside the buffered reader holds its lock, and the interpreter aborts on its way
            # out when it cannot take it (exit -6 after a job that had finished)
            while os.read(0, 65536):
                pass
            os._exit(3)
        threading.Thread(target=watch, daemon=True).start()

    def emit(**line):
        out.write(json.dumps(line, ensure_ascii=False) + "\n")
        out.flush()

    last = [None, 0.0]

    def progress(stage, done, total, text=""):
        now = time.monotonic()
        if stage != last[0] or done >= total or now - last[1] >= 0.5:
            last[:] = stage, now
            emit(stage=stage, done=done, total=total, text=text)

    def log(*a):
        print(*a, file=sys.stderr, flush=True)

    folder = args.job
    try:
        with open(os.path.join(folder, "job.json"), encoding="utf-8") as f:
            job = json.load(f)
        if interpret is None:
            from dragoman.offline import interpret
        if decode is None:
            from dragoman.media import decode
        emit(stage="transcribe", done=0, total=0, text="")
        x = decode(os.path.join(folder, "source"), 16000)
        res = interpret(x, job["direction"], max_speed=args.max_speed, log=log, progress=progress,
                        ensure_mt=False, saved=Store(folder))
        meta = write_results(folder, job, x, res)
        emit(ok=True, sentences=len(meta["sentences"]), seconds=meta["duration"], silent=len(meta["silent"]))
        return 0
    except Exception as e:
        code, detail = code_of(e)
        log(f"job failed: {code}: {detail}")
        emit(ok=False, error=code, detail=detail[-500:])
        return 1


if __name__ == "__main__":   # python -m dragoman.filejob DIR: started by dragoman app, not a command for people
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("job")
    ap.add_argument("--max-speed", type=float, default=1.3)
    raise SystemExit(run(ap.parse_args()))
