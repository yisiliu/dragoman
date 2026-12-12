#!/usr/bin/env python
"""The demo page (site/, published with GitHub Pages): recordings interpreted once in real time,
replayed in a browser with the text and the delay of every phrase.

  python demo.py <excerpt.wav> --direction en      # one run per entry of DEMOS, into demo-out/
  python demo_site.py build                        # demo-out/<stem>.{stereo.wav,events.jsonl} -> ../site/data.js, ../site/audio/
  python demo_site.py serve                        # http://127.0.0.1:8765 (python -m http.server cannot seek in audio)

The page shows what demo.py recorded and nothing else: when each phrase was recognised and when
its interpretation started to play. site/index.html is written by hand; this fills in its data.
"""
import json
import os
import re
import subprocess
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
OUT, SITE = os.path.join(HERE, "demo-out"), os.path.join(HERE, "..", "site")
COMMONS = "https://commons.wikimedia.org/wiki/File:"

# stem: the demo.py run in demo-out/. The excerpts are cut from the files named in `link`
# (seconds given in `cut`), at pauses, leaving out the spoken preamble of the articles.
DEMOS = [
    dict(id="moon", stem="moon", pair="English → 中文", cut="477.0-584.8",
         title=dict(en="We choose to go to the Moon", zh="我们选择登月"),
         sub=dict(en="John F. Kennedy at Rice University, 12 September 1962", zh="肯尼迪在莱斯大学的演讲，1962 年 9 月 12 日"),
         credit=dict(en="Recording: NASA, public domain.", zh="录音：NASA，公有领域。"),
         note=dict(en="A stadium, a 1962 microphone, applause over the words.", zh="体育场，1962 年的话筒，掌声盖在话上。"),
         link=COMMONS + "President_Kennedys_Speech_at_Rice_University.wav"),
    dict(id="suegod", stem="suegod", pair="中文 → English", cut="12.8-109.0",
         title=dict(en="Lawsuits against God", zh="状告上帝"),
         sub=dict(en="A spoken Wikipedia article, in Chinese", zh="中文维基百科有声条目"),
         credit=dict(en="Read by Landxia, CC BY 4.0.", zh="朗读：Landxia，CC BY 4.0。"),
         note=dict(en="Names of people and places, dates, sums of money.", zh="人名、地名、年份、金额。"),
         link=COMMONS + "Zh-状告上帝.ogg"),
    dict(id="treetops", stem="treetops", pair="中文 → English", cut="16.2-99.5",
         title=dict(en="Treetops Hotel", zh="树顶旅馆"),
         sub=dict(en="A spoken Wikipedia article, in Chinese", zh="中文维基百科有声条目"),
         credit=dict(en="Read by Vesekskiy, CC BY-SA 4.0.", zh="朗读：Vesekskiy，CC BY-SA 4.0。"),
         note=dict(en="The princess who climbed a tree and came down a queen.", zh="上树时是公主，下树时是女王。"),
         link=COMMONS + "Zh-树顶旅馆.ogg"),
    dict(id="solar", stem="demo_en", pair="English → 中文", cut="17.6-117.8",
         title=dict(en="Solar wind", zh="太阳风"),
         sub=dict(en="A spoken Wikipedia article", zh="英文维基百科有声条目"),
         credit=dict(en="Read by ScientistBuilder, CC BY-SA 4.0.", zh="朗读：ScientistBuilder，CC BY-SA 4.0。"),
         note=dict(en="Dense science: isotopes, units, powers of ten.", zh="密集的科学内容：同位素、单位、十的几次方。"),
         link=COMMONS + "En-Solar_wind-article.ogg"),
]


def tidy(text):
    """The Chinese recognizer puts a space after its commas and around Latin words."""
    return re.sub(r"(?<=[^ -~]) | (?=[^ -~])", "", text)


def timeline(events):
    """(heard, units) on the clock of the recording, from demo.py's events.
    heard: [seconds, is the utterance finished, text recognised so far in this utterance]
    units: a..b when the phrase's interpretation played, s0..s1 the stretch of speech it covers."""
    t0 = next(e["t"] for e in events if e["event"] == "feed_start")
    heard = [[round(e["t"] - t0, 2), int(e["event"] == "final"), tidy(e["text"])]
             for e in events if e["event"] in ("partial", "final")]
    mt = {e["seq"]: e for e in events if e["event"] == "mt_done"}
    ends = {}
    for e in events:
        if e["event"] == "audio":
            ends[e["seq"]] = max(ends.get(e["seq"], 0.0), e["t"] + e["dur"] - t0)
    units = [dict(a=round(e["t"] - t0, 2), b=round(ends.get(e["seq"], e["t"] - t0 + 1), 2),
                  s0=mt[e["seq"]]["src_start"], s1=mt[e["seq"]]["src_end"], text=mt[e["seq"]]["text"])
             for e in events if e["event"] == "play_start"]
    return heard, units


def build():
    os.makedirs(os.path.join(SITE, "audio"), exist_ok=True)
    page = []
    for d in DEMOS:
        stem = os.path.join(OUT, d["stem"])
        with open(stem + ".events.jsonl", encoding="utf-8") as f:
            heard, units = timeline([json.loads(line) for line in f])
        for channel, name in ((0, "src"), (1, "out")):   # demo.py: left = the recording, right = the interpretation
            subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", stem + ".stereo.wav", "-af", f"pan=mono|c0=c{channel}",
                            "-c:a", "aac", "-b:a", "72k", os.path.join(SITE, "audio", f"{d['id']}.{name}.m4a")], check=True)
        dur = float(subprocess.run(["ffprobe", "-loglevel", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                    stem + ".stereo.wav"], capture_output=True, text=True, check=True).stdout)
        lags = sorted(u["a"] - u["s1"] for u in units)
        page.append({k: v for k, v in d.items() if k not in ("stem", "cut")} | dict(dur=round(dur, 2), heard=heard, units=units))
        print(f"{d['id']}: {dur:.1f}s, {len(units)} phrases, starts a median {lags[len(lags) // 2]:.1f}s after its words (max {lags[-1]:.1f}s)")
    with open(os.path.join(SITE, "data.js"), "w", encoding="utf-8") as f:
        f.write("window.DEMOS = " + json.dumps(page, ensure_ascii=False) + ";\n")


class Ranged(SimpleHTTPRequestHandler):
    """Answers Range requests, which a browser needs to seek in an audio file."""

    def send_head(self):
        path = self.translate_path(self.path)
        m = re.match(r"bytes=(\d*)-(\d*)$", self.headers.get("Range", ""))
        if not m or not (m[1] or m[2]) or not os.path.isfile(path):
            return super().send_head()
        size = os.path.getsize(path)
        first = int(m[1]) if m[1] else max(size - int(m[2]), 0)
        last = min(int(m[2]), size - 1) if m[1] and m[2] else size - 1
        f = open(path, "rb")
        f.seek(first)
        self.send_response(206)
        self.send_header("Content-Type", self.guess_type(path))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Range", f"bytes {first}-{last}/{size}")
        self.send_header("Content-Length", str(last - first + 1))
        self.end_headers()
        self.left = last - first + 1
        return f

    def copyfile(self, source, outputfile):
        left = self.__dict__.pop("left", None)
        if left is None:
            return super().copyfile(source, outputfile)
        while left > 0:
            chunk = source.read(min(65536, left))
            if not chunk:
                break
            outputfile.write(chunk)
            left -= len(chunk)

    def log_message(self, *args):
        pass


def serve(port=8765):
    os.chdir(SITE)
    print(f"http://127.0.0.1:{port}")
    ThreadingHTTPServer(("127.0.0.1", port), Ranged).serve_forever()


if __name__ == "__main__":
    {"build": build, "serve": serve}[sys.argv[1] if len(sys.argv) > 1 else "build"]()
