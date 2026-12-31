"""What a run needs of the machine: peak memory and mean CPU of every process it is made of.

    python memwatch.py bench.py fixtures/en_declaration.wav --direction en

Runs the given script with this Python and samples, once a second, its process tree and the
translation server. Two numbers a process: `footprint` is what macOS charges it (Activity Monitor's
"Memory"); `resident` also counts the pages of a model file that is mapped, not copied - llama.cpp's
weights - which the machine must hold all the same while the model is in use. `needs` is the larger.
"""
import ctypes
import os
import subprocess
import sys
import time

_lib = ctypes.CDLL("/usr/lib/libproc.dylib")
GB = 1e9


class _Usage(ctypes.Structure):   # rusage_info_v0, <sys/resource.h>
    _fields_ = [("uuid", ctypes.c_uint8 * 16)] + [(n, ctypes.c_uint64) for n in (
        "user", "system", "idle_wakeups", "interrupt_wakeups", "pageins", "wired", "resident", "footprint", "start", "exit")]


def usage(pid):
    u = _Usage()
    return u if _lib.proc_pid_rusage(pid, 0, ctypes.byref(u)) == 0 else None


def processes():
    out = subprocess.run(["ps", "-axo", "pid=,ppid=,command="], capture_output=True, text=True).stdout
    return [(int(p), int(pp), c) for p, pp, c in (line.split(None, 2) for line in out.splitlines() if len(line.split(None, 2)) == 3)]


def ours(root, port):
    """pid -> label: everything started under `root`, and the translation server wherever it was started."""
    table, tree = processes(), {root}
    for _ in range(4):
        tree |= {p for p, pp, _ in table if pp in tree}
    return {p: ("translation server" if "llama-server" in c else "main" if p == root else "worker " + str(p))
            for p, _, c in table if (p in tree or ("llama-server" in c and f"--port {port}" in c))
            and "resource_tracker" not in c}


def main():
    port = os.environ.get("DRAGOMAN_MT_PORT") or "8090"
    child = subprocess.Popen([sys.executable] + sys.argv[1:])
    peak, first, last = {}, {}, {}
    while child.poll() is None:
        now = time.monotonic()
        for pid, label in ours(child.pid, port).items():
            u = usage(pid)
            if u is None:
                continue
            a, b = peak.get(label, (0, 0))
            peak[label] = max(a, u.footprint), max(b, u.resident)
            first.setdefault(label, (now, u.user + u.system))
            last[label] = (now, u.user + u.system)
        time.sleep(1)
    # mach ticks -> ns
    tb = (ctypes.c_uint32 * 2)()
    ctypes.CDLL(None).mach_timebase_info(tb)
    print("\n=== memory (peak) and CPU (mean) ===")
    total = 0
    for label, (foot, res) in sorted(peak.items(), key=lambda kv: -max(kv[1])):
        dt = last[label][0] - first[label][0]
        cores = (last[label][1] - first[label][1]) * tb[0] / tb[1] / 1e9 / dt if dt else 0
        total += max(foot, res)
        print(f"  {label:20s} footprint {foot / GB:5.2f} GB   resident {res / GB:5.2f} GB   CPU {cores:4.2f} cores")
    print(f"  needs {total / GB:.2f} GB in all")
    sys.exit(child.returncode)


if __name__ == "__main__":
    main()
