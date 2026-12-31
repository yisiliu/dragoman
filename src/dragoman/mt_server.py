"""Start the llama-server that serves the configured MT model, unless it is already up.

The server is left running when dragoman exits, on purpose: loading the model takes ~20 s, and
the next session (or a benchmark replay) then starts at once. `dragoman stop` ends it; its pid is
recorded in pid_file() so that only a server started here is ever signalled.
"""
import json
import os
import signal
import subprocess
import time
import urllib.request

from dragoman.i18n import t
from dragoman.config import MT_MODEL, MT_PORT, SMALL, llama_server


def _file(port, ext):
    # one set of files per port: an application that runs its own server on another port must
    # not have `dragoman stop` signal the one a terminal session started on 8090
    return f"/tmp/dragoman-mt.{ext}" if port == 8090 else f"/tmp/dragoman-mt-{port}.{ext}"


def pid_file(port=MT_PORT):
    return _file(port, "pid")


def log_file(port=MT_PORT):
    return _file(port, "log")


def serving(port=MT_PORT):
    """The model path the server on `port` reports ("" if it names none), or None when nothing
    answers there."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/v1/models", timeout=2) as r:
            data = json.load(r).get("data") or [{}]
            return str(data[0].get("id") or "")
    except (OSError, ValueError):
        return None


def verdict(served, model):
    """"ok": the port serves `model`; "start": nothing is there; "wrong": something else is.
    Another model on the port used to be accepted as it was, and every translation then came
    from a model that does not know the prompt template."""
    if served is None:
        return "start"
    return "ok" if os.path.basename(served) == os.path.basename(model) else "wrong"


def alive(port=MT_PORT, model=MT_MODEL):
    return verdict(serving(port), model) == "ok"


def ensure(port=MT_PORT, model=MT_MODEL, serving=serving, log=print):
    """Returns the Popen handle if this call started the server, else None."""
    state = verdict(served := serving(port), model)
    if state == "ok":
        return None
    if state == "wrong":
        raise RuntimeError(f"port {port} is taken by a server running {served or 'an unnamed model'}, not "
                           f"{model}. Stop it, or set DRAGOMAN_MT_PORT to a free port.")
    with open(log_file(port), "w") as out:
        proc = subprocess.Popen([llama_server(), "-m", model, "-ngl", "99", "-c", "4096", "-np", "1",
                                 "--host", "127.0.0.1", "--port", str(port), "--temp", "0"]
                                # its cache of earlier prompts may grow to 8 GB; the 7B was measured without it
                                + (["--cache-ram", "0"] if SMALL else []),
                                stdout=out, stderr=subprocess.STDOUT)
    with open(pid_file(port), "w") as f:
        f.write(str(proc.pid))
    for _ in range(120):
        if verdict(serving(port), model) == "ok":
            log(t(f">>> 翻译 server 已在 :{port} 启动（pid {proc.pid}）；dragoman 退出后它留在后台，`dragoman stop` 关掉",
                  f">>> translation server started on :{port} (pid {proc.pid}); it keeps running after dragoman "
                  "exits - `dragoman stop` ends it"))
            return proc
        if proc.poll() is not None:
            break
        time.sleep(1)
    proc.terminate()
    raise RuntimeError(f"llama-server did not start; see {log_file(port)}")


def _read_pid():
    try:
        with open(pid_file()) as f:
            return int(f.read().strip())
    except (OSError, ValueError):
        return None


def _command_of(pid):
    out = subprocess.run(["ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True)
    return out.stdout.strip()


def _kill(pid):
    os.kill(pid, signal.SIGTERM)


def stop(read_pid=_read_pid, command_of=_command_of, kill=_kill):
    """Stop the server this module started. -> "stopped" | "none" (no record) | "not-ours" (the
    recorded pid is no llama-server any more: it exited and the number was reused)."""
    pid = read_pid()
    if pid is None:
        return "none"
    if "llama-server" not in command_of(pid):
        return "not-ours"
    kill(pid)
    return "stopped"


def end(proc, port=MT_PORT):
    """End a server `ensure` started (its return value), and drop its pid record."""
    proc.terminate()
    if os.path.exists(pid_file(port)):
        os.remove(pid_file(port))
