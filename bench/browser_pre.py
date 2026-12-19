"""Does Chrome's own noise suppression + automatic gain help or hurt the recognisers?
A headless Chrome's fake microphone plays a degraded stream; a page captures it with the
processing off, with automatic gain only, or with gain and noise suppression, and posts the samples back; the product recogniser scores both.

  caffeinate -d $PY browser_pre.py en|zh [-n 10]
"""
import argparse
import http.server
import json
import os
import subprocess
import tempfile
import threading
import time
import urllib.parse

import numpy as np
import soundfile as sf
from scipy.signal import resample_poly

import prebench

BENCH = os.path.dirname(os.path.abspath(__file__))

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
OUT = f"{BENCH}/bench-data/pre/browser"
LEAD = 3.0
MODES = ("off", "agc", "on")   # nothing / automatic gain only / gain + noise suppression
PAGE = b"""<!doctype html><script>
(async () => {
  const q = new URLSearchParams(location.search), on = q.get("on"), secs = +q.get("secs");
  const stream = await navigator.mediaDevices.getUserMedia({audio: {
    echoCancellation: false, noiseSuppression: on === "on", autoGainControl: on !== "off", channelCount: 1}});
  const ctx = new AudioContext(), src = ctx.createMediaStreamSource(stream);
  const sp = ctx.createScriptProcessor(4096, 1, 1), parts = [];
  sp.onaudioprocess = e => parts.push(new Float32Array(e.inputBuffer.getChannelData(0)));
  src.connect(sp); sp.connect(ctx.destination);
  setTimeout(async () => {
    const s = stream.getAudioTracks()[0].getSettings();
    await fetch("/up?name=" + q.get("name") + "&rate=" + ctx.sampleRate + "&ns=" + s.noiseSuppression +
                "&agc=" + s.autoGainControl, {method: "POST", body: new Blob(parts)});
  }, secs * 1000);
})();
</script>"""
got = {}


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(PAGE)

    def do_POST(self):
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(self.path).query))
        body = self.rfile.read(int(self.headers["Content-Length"]))
        got[q["name"]] = (q, np.frombuffer(body, dtype=np.float32))
        self.send_response(200)
        self.end_headers()


def db(x):
    return round(float(10 * np.log10(prebench.speech_power(x) + 1e-12)), 1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("lang", choices=["en", "zh"])
    ap.add_argument("-n", type=int, default=10)
    a = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)
    manifest = json.load(open(f"{BENCH}/bench-data/{a.lang}_30_0.json"))[:a.n]
    x, _ = sf.read(f"{BENCH}/bench-data/{a.lang}_30_0.wav", dtype="float32")
    x = prebench.levelled(x[:int((manifest[-1]["start"] + manifest[-1]["dur"] + 1.0) * 16000)], manifest)
    secs = int(LEAD + len(x) / 16000 + 3)
    conds = {k: prebench.quantise(v) for k, v in prebench.conditions(x, a.lang)
             if k in ("clean", "gain-40dB", "pink10dB", "pink5dB", "babble20dB")}
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]
    res = {}
    with tempfile.TemporaryDirectory() as tmp:
        procs = []
        for cond, y in conds.items():
            wav = f"{tmp}/{cond}.wav"
            y48 = resample_poly(np.concatenate([np.zeros(int(LEAD * 16000), dtype=np.float32), y]), 3, 1)
            sf.write(wav, np.stack([y48, y48], 1), 48000, subtype="PCM_16")
            for on in MODES:
                name = f"{cond}.{on}"
                procs.append(subprocess.Popen(
                    [CHROME, "--headless=new", f"--user-data-dir={tmp}/p-{name}", "--no-first-run",
                     "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream",
                     f"--use-file-for-fake-audio-capture={wav}%noloop", "--disable-features=AudioServiceSandbox",
                     "--autoplay-policy=no-user-gesture-required", "--mute-audio",
                     f"http://127.0.0.1:{port}/?name={name}&on={on}&secs={secs}"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        t0 = time.time()
        while len(got) < len(procs) and time.time() - t0 < secs + 40:
            time.sleep(1)
        for p in procs:
            p.terminate()
        for p in procs:
            p.wait()
    print(f"captured {len(got)}/{len(procs)} in {time.time() - t0:.0f}s", flush=True)
    for cond, y in conds.items():
        r, _ = prebench.run(a.lang, y, manifest)
        res[f"{cond}.direct"] = dict(r, level=db(y))
        print(a.lang, f"{cond}.direct", res[f"{cond}.direct"], flush=True)
        for on in MODES:
            name = f"{cond}.{on}"
            if name not in got:
                print(a.lang, name, "NOT CAPTURED")
                continue
            q, z = got[name]
            z16 = prebench.quantise(resample_poly(z, 16000, int(float(q["rate"]))).astype(np.float32))
            sf.write(f"{OUT}/{a.lang}.{name}.wav", z16, 16000, subtype="PCM_16")
            r, _ = prebench.run(a.lang, z16, manifest)
            res[name] = dict(r, level=db(z16), secs_captured=round(len(z) / float(q["rate"]), 1),
                             ns=q["ns"], agc=q["agc"])
            print(a.lang, name, res[name], flush=True)
    json.dump(res, open(f"{OUT}/{a.lang}.results.json", "w"), indent=1)
