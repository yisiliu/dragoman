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

PRESET = dict(en="The interpreter's voice is a preset synthetic one.", zh="译员的声音是预置的合成音色。")

# stem: the demo.py run in demo-out/. The excerpts are cut from the files named in `link`
# (seconds given in `cut`), at pauses.
DEMOS = [
    dict(id="moon", stem="moon.clone", pair="English → 中文", cut="477.0-584.8",
         voice=dict(en="Kennedy never said this in Chinese: the voice is this software's copy of his, made from 14 seconds of the same recording.",
                    zh="肯尼迪没有用中文说过这些话：这个声音是本软件用同一段录音里的 14 秒仿出来的。"),
         title=dict(en="We choose to go to the Moon", zh="我们选择登月"),
         sub=dict(en="John F. Kennedy at Rice University, 12 September 1962", zh="肯尼迪在莱斯大学的演讲，1962 年 9 月 12 日"),
         credit=dict(en="Recording: NASA, public domain.", zh="录音：NASA，公有领域。"),
         note=dict(en="A stadium, a 1962 microphone, applause over the words.", zh="体育场，1962 年的话筒，掌声盖在话上。"),
         link=COMMONS + "President_Kennedys_Speech_at_Rice_University.wav"),
    dict(id="clouds", stem="clouds", pair="中文 → English", cut="872.8-975.9", voice=PRESET,
         title=dict(en="The cloud is on the ground", zh="云不在云上"),
         sub=dict(en="Huang Sunquan opening the 10th Annual Conference of Network Society", zh="黄孙权，第十届网络社会年会开幕致辞"),
         credit=dict(en="Recording: Institute of Network Society, China Academy of Art.", zh="录音：中国美术学院网络社会研究所。"),
         note=dict(en="Unscripted, with English terms dropped into Chinese sentences.", zh="没有讲稿，中文句子里夹着英文术语。"),
         link="https://www.youtube.com/watch?v=693TaSItizk"),
    dict(id="lowlife", stem="lowlife", pair="中文 → English", cut="1289.3-1423.0", voice=PRESET,
         title=dict(en="High tech, low life", zh="高科技，低生活"),
         sub=dict(en="Chen Qiufan on Chinese cyberpunk, at a science-fiction writing camp", zh="陈楸帆讲中国赛博朋克，科幻写作营"),
         credit=dict(en="Recording: Institute of Network Society, China Academy of Art.", zh="录音：中国美术学院网络社会研究所。"),
         note=dict(en="Long sentences at a writer's pace, hardly a pause.", zh="作家的语速，长句，几乎不停顿。"),
         link="https://www.youtube.com/watch?v=5xhONUQnlfE"),
    dict(id="phones", stem="phones", pair="English → 中文", cut="86.9-206.9", voice=PRESET,
         title=dict(en="Two telephones and a wall of notes", zh="两部电话和一墙纸条"),
         sub=dict(en="Lee Felsenstein at the 8th Annual Conference of Network Society", zh="Lee Felsenstein，第八届网络社会年会"),
         credit=dict(en="Recording: Institute of Network Society, China Academy of Art.", zh="录音：中国美术学院网络社会研究所。"),
         note=dict(en="An engineer remembering Berkeley in 1964, thinking as he speaks.", zh="一位工程师回忆 1964 年的伯克利，边想边说。"),
         link="https://www.youtube.com/watch?v=TT66E1IhTZY"),
    dict(id="scanner", stem="scanner", pair="English → 中文", cut="563.2-642.6", voice=PRESET,
         title=dict(en="Four thousand books a day", zh="每天四千本书"),
         sub=dict(en="Brewster Kahle showing the Internet Archive to the 7th Annual Conference", zh="Brewster Kahle 带第七届网络社会年会参观 Internet Archive"),
         credit=dict(en="Recording: Institute of Network Society, China Academy of Art.", zh="录音：中国美术学院网络社会研究所。"),
         note=dict(en="A walking tour filmed on a handheld camera: room noise, machines, a voice that moves about.",
                   zh="手持摄像机跟拍的导览：房间的回声、机器声、走来走去的人声。"),
         link="https://www.youtube.com/watch?v=pBEdfF8YAvk"),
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
