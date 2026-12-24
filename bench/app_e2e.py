"""End to end through the page of `dragoman app`: a headless Chrome whose fake microphone plays a
recording opens the page, the page starts by itself (?e2e=), and after `--secs` reports what it
got. Muted; a throwaway browser profile; nothing of the user's Chrome is touched.

    python app_e2e.py [--wav fixtures/en_declaration.wav] [--direction en] [--secs 60] [--runs 3]
    python app_e2e.py --wav talk.wav --secs 85 --runs 1 --glossary terms.tsv   the session starts with these
        terms as a kept glossary; --count terms.tsv instead counts them in a session without one

Chrome's audio process cannot read the recording from inside its sandbox (the microphone is then
silent, with one "Failed to read ... as input to the fake device" in the log), so that one
sandbox is off for this instance, which only ever opens the local page.

The display has to be awake: with it asleep (dark wake) macOS runs no audio streams, the page's
audio clock stands still and every run reports 0 chunks from the microphone.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request

import numpy as np
import soundfile as sf
from scipy.signal import resample_poly

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
PORT = 8780


def answering():
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/id", timeout=1) as r:
            return json.load(r).get("app") == "dragoman"
    except (OSError, ValueError):
        return False


def one(wav48, direction, secs, tmp, mode="live", glossary=""):
    log = os.path.join(tmp, "chrome.log")
    with open(log, "w") as out:
        chrome = subprocess.Popen(
            [CHROME, "--headless=new", f"--user-data-dir={tmp}/profile", "--no-first-run",
             "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream",
             f"--use-file-for-fake-audio-capture={wav48}", "--disable-features=AudioServiceSandbox",
             "--autoplay-policy=no-user-gesture-required", "--mute-audio", "--enable-logging=stderr", "--v=0",
             f"http://127.0.0.1:{PORT}/?e2e={direction}&secs={secs}&mode={mode}" + (f"&glossary={glossary}" if glossary else "")], stdout=out, stderr=subprocess.STDOUT)
    result, t0 = None, time.monotonic()
    while time.monotonic() - t0 < secs + 90 and result is None:
        time.sleep(1)
        with open(log, errors="replace") as f:
            text = f.read()
        m = re.search(r'E2E (\{.*\})"', text)
        if m:
            result = json.loads(m.group(1).replace('\\"', '"'))
    chrome.terminate()
    chrome.wait()
    return result, "Failed to read" in text


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--wav", default="fixtures/en_declaration.wav")
    ap.add_argument("--direction", default="en")
    ap.add_argument("--secs", type=int, default=60)
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--mode", default="live", choices=("live", "cast"),
                    help="cast: the page starts a broadcast instead (its listeners' door is bound to 127.0.0.1 for the test)")
    ap.add_argument("--glossary", metavar="TSV", help="start the session with these terms, kept as a glossary")
    ap.add_argument("--count", metavar="TSV", help="no glossary; count these terms all the same")
    a = ap.parse_args()
    if answering():
        sys.exit(f"something already answers on {PORT}: stop it first")
    x, sr = sf.read(a.wav, dtype="float32")
    with tempfile.TemporaryDirectory() as tmp:
        rows, gid = [], ""
        if a.glossary or a.count:
            from dragoman import glossaries
            from dragoman.glossary import load
            rows = load(a.glossary or a.count)
            if a.glossary:
                gid, _ = glossaries.save(os.path.join(tmp, "glossaries"), "app_e2e", glossaries.from_pairs(rows, a.direction, "zh" if a.direction == "en" else "en"))
        wav48 = os.path.join(tmp, "mic.wav")   # what Chrome's fake device reads: 48 kHz stereo 16 bit
        y = resample_poly(x, 48000, sr).astype(np.float32)
        sf.write(wav48, np.stack([y, y], 1), 48000, subtype="PCM_16")
        app = subprocess.Popen([sys.executable, "-m", "dragoman", "app"], env=dict(os.environ, DRAGOMAN_E2E="1", DRAGOMAN_ROOM_HOST="127.0.0.1", DRAGOMAN_FILES=os.path.join(tmp, "files"), DRAGOMAN_GLOSSARIES=os.path.join(tmp, "glossaries")),   # lets ?e2e= start by itself
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(40):
                if answering():
                    break
                time.sleep(0.5)
            else:
                sys.exit("dragoman app did not start")
            ok = True
            for i in range(a.runs):
                result, unread = one(wav48, a.direction, a.secs, tmp, a.mode, gid)
                if result is None:
                    print(f"run {i + 1}: no report from the page" + (" (the fake microphone could not read the file)" if unread else ""))
                    ok = False
                    continue
                good = result["final"] >= 3 and result["interp"] >= 10 and (a.mode == "live" or result["cast"])
                ok &= good
                print(f"run {i + 1}: final={result['final']} interp={result['interp']} {'ok' if good else 'TOO FEW'}"
                      f"  (microphone: {result['chunks']} chunks, peak {result['peak']}; {result['frames']} frames back"
                      + (f"; QR code and address shown: {result['cast']}" if a.mode == "cast" else "")
                      + ("; Chrome could not read the recording" if unread else "") + ")")
                if not result["chunks"]:
                    print("    the page got nothing from the microphone. With the display asleep macOS runs no audio at all:"
                          " wake the machine and run this under `caffeinate -d`")
                for line in result["heard"]:
                    print("    " + line)
                print("    last interp: " + result["last"])
                if rows:
                    heard, said = " ".join(result["heard"]) if isinstance(result["heard"], list) else result["heard"], result["spoken"]
                    said = " ".join(map(str, said)) if isinstance(said, list) else said
                    found = {s: (heard.lower().count(s.lower()), said.count(t) if t else None) for s, t in rows if s.lower() in heard.lower()}
                    print(f"    glossary in the session: {result['glossary'] or 'none'}; terms heard / said as listed: {found}")
                    good_gloss = bool(result["glossary"]) == bool(gid)
                    ok &= good_gloss
            print("PASS" if ok else "FAIL")
            return 0 if ok else 1
        finally:
            app.terminate()
            app.wait()


if __name__ == "__main__":
    sys.exit(main())
