"""Who used the GPU in the last N seconds: accumulatedGPUTime of every GPU client, sampled twice."""
import re, subprocess, sys, time
def sample():
    out = subprocess.run(["ioreg", "-r", "-w", "0", "-c", "IOGPUDeviceUserClient"], capture_output=True, text=True).stdout
    got = {}
    for block in out.split("+-o ")[1:]:
        m = re.search(r'"IOUserClientCreator" = "pid (\d+), ([^"]+)"', block)
        if m:
            k = (int(m.group(1)), m.group(2))
            got[k] = got.get(k, 0) + sum(int(t) for t in re.findall(r'"accumulatedGPUTime"=(\d+)', block))
    return got
if __name__ == "__main__":
    n = float(sys.argv[1]) if len(sys.argv) > 1 else 5
    a = sample(); t0 = time.time(); time.sleep(n); b = sample(); dt = time.time() - t0
    rows = sorted(((b[k] - a.get(k, 0)) / 1e9 / dt, k) for k in b if b[k] - a.get(k, 0) > 0)
    for share, (pid, name) in rows[::-1][:6]:
        print(f"{share*100:5.1f}%  {name} ({pid})")
