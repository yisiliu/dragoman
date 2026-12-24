"""The materials area of the glossary editor, end to end: the real service on a spare port, the
page in a headless Chrome, and in place of the person's model a small one here that knows two
answers. No model of ours is needed and none is started; nothing is written to the person's own
folders (files, glossaries and settings go to a temporary one).

    python terms_e2e.py            # about 20 s; PASS or FAIL, a line a step

What it walks through: letting go of a file before any address is given; an address that is none;
files handed over (a text, an old .doc, a two-column table); the candidates and whose word each
is; taking what the materials say, then the English the model gave when asked again; text pasted
in; stopping while the model thinks; saving.
"""
import asyncio
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import time

from cast_e2e import CDP, CHROME, Page
from file_e2e import start

FIRST = [{"term": "KinyaBERT", "translation": ""}, {"term": "Made Up", "translation": "编的"},
         {"term": "morphological analyzer", "translation": "形态分析器"}, {"term": "Kinyarwanda", "translation": "卢旺达语"},
         {"term": "马奎尔", "translation": ""}]
SECOND = [{"term": "马奎尔", "translation": "Harry Maguire"}]
PAPER = "We present KinyaBERT for Kinyarwanda (卢旺达语). KinyaBERT uses a morphological analyzer. 马奎尔也来了。"


class Model(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        system, text = body["messages"][0]["content"], body["messages"][-1]["content"]
        if "SLOW" in text:
            time.sleep(15)
        answer = json.dumps({"choices": [{"message": {"content": json.dumps(SECOND if "complete a glossary" in system else FIRST)}}]}).encode()
        try:
            self.send_response(200)
            self.send_header("Content-Length", str(len(answer)))
            self.end_headers()
            self.wfile.write(answer)
        except OSError:
            pass

    def log_message(self, *a):
        pass


SET = """((id, v) => { const e = document.getElementById(id); e.value = v; e.dispatchEvent(new Event("input", {bubbles: true})); })"""
LOOK = """JSON.stringify({setup: !document.getElementById("m-setup").hidden, idle: !document.getElementById("m-idle").hidden,
  run: !document.getElementById("m-run").hidden, found: !document.getElementById("m-found").hidden,
  progress: document.getElementById("m-progress").textContent, all: document.getElementById("m-all").hidden ? "" : document.getElementById("m-all").textContent,
  list: [...document.querySelectorAll("#m-list li")].map((li) => li.querySelector(".name").textContent + " | " + li.querySelector(".facts").textContent),
  notes: document.getElementById("m-notes").textContent, trouble: document.getElementById("m-trouble").textContent,
  rows: [...document.querySelectorAll("#g-rows input")].map((i) => i.value).reduce((o, v, i, a) => i % 2 ? o : o.concat([[v, a[i + 1]]]), []).filter((r) => r[0] || r[1]),
  editor: !document.getElementById("v-terms").hidden})"""
DROP = """((files) => { const d = new DataTransfer(); for (const [name, body] of files) d.items.add(new File([body], name));
  const i = document.getElementById("m-picker"); i.files = d.files; i.dispatchEvent(new Event("change")); })"""


async def main():
    tmp = tempfile.mkdtemp(prefix="dragoman-terms-e2e-")
    port = 8784
    os.environ["DRAGOMAN_SETTINGS"] = os.path.join(tmp, "settings.json")
    os.environ["DRAGOMAN_LANG"] = "en"
    llm = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Model)
    threading.Thread(target=llm.serve_forever, daemon=True).start()
    proc = start(port, os.path.join(tmp, "files"))
    chrome = subprocess.Popen([CHROME, "--headless=new", f"--user-data-dir={tmp}/chrome", "--no-first-run", "--lang=en-US",
                               f"--remote-debugging-port={CDP}", "--window-size=1100,1500", "about:blank"],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    bad = []

    def check(step, ok, seen):
        print(f"{'ok  ' if ok else 'FAIL'} {step}" + ("" if ok else f"\n       {seen}"), flush=True)
        if not ok:
            bad.append(step)
    try:
        await asyncio.sleep(4)
        p = await Page.open(f"http://127.0.0.1:{port}/")

        async def look():
            return json.loads(await p.js(LOOK))

        async def wait(what, seconds=20):
            for _ in range(int(seconds / 0.25)):
                s = await look()
                if what(s):
                    return s
                await asyncio.sleep(0.25)
            return s
        for _ in range(240):
            await asyncio.sleep(0.5)
            if await p.js('!!document.getElementById("gloss-edit") && !document.getElementById("v-main").hidden'):
                break
        await p.js('document.getElementById("gloss-edit").click()')
        s = await wait(lambda s: s["editor"] and s["setup"])
        check("the editor opens asking for a model's address", s["editor"] and s["setup"] and not s["idle"], s)

        await p.js(SET + '("m-url", "ftp://nope")')
        await p.js('document.getElementById("m-save").click()')
        s = await wait(lambda s: s["trouble"])
        check("an address that is not http is refused in words", "http" in s["trouble"], s)

        await p.js(SET + f'("m-url", "http://127.0.0.1:{llm.server_address[1]}")')
        await p.js('document.getElementById("m-save").click()')
        s = await wait(lambda s: s["idle"])
        check("with an address the materials can be handed over", s["idle"] and not s["setup"] and not s["trouble"], s)

        await p.js(DROP + f'([["paper.txt", {json.dumps(PAPER)}], ["old.doc", "\\u00d0\\u00cf"], ["terms.tsv", "BPE\\t字节对编码\\n注意力\\tattention\\n"]])')
        s = await wait(lambda s: s["found"])
        names = [line.split(" | ")[0] for line in s["list"]]
        check("candidates: what the materials have, not what the model made up",
              s["found"] and sorted(names) == sorted(["KinyaBERT", "morphological analyzer  ·  形态分析器", "Kinyarwanda  ·  卢旺达语", "Harry Maguire  ·  马奎尔"]), s)
        check("the table went straight into the rows, the old format is named",
              ["BPE", "字节对编码"] in s["rows"] and ["attention", "注意力"] in s["rows"] and "old.doc" in s["notes"], s)
        check("whose word each is", any("both sides" in line for line in s["list"] if line.startswith("Kinyarwanda"))
              and any("model's own" in line for line in s["list"] if line.startswith(("morphological", "Harry"))), s)

        await p.js('document.getElementById("m-all").click()')
        s = await wait(lambda s: len(s["list"]) == 2)
        check("taking what the materials say: the Chinese name without the model's English, which stays listed",
              ["", "马奎尔"] in s["rows"] and ["KinyaBERT", ""] in s["rows"] and ["Kinyarwanda", "卢旺达语"] in s["rows"]
              and not any("形态分析器" in r for r in s["rows"]) and len(s["list"]) == 2 and not s["all"], s)

        await p.js('[...document.querySelectorAll("#m-list li")].find((li) => li.textContent.includes("Maguire")).querySelector("button").click()')
        s = await wait(lambda s: len(s["list"]) == 1)
        check("its English, taken by hand, fills the row that was there",
              ["Harry Maguire", "马奎尔"] in s["rows"] and ["", "马奎尔"] not in s["rows"], s)

        await p.js('document.getElementById("m-again").click()')
        await p.js(SET + '("m-text", "SLOW KinyaBERT")')
        await p.js('document.getElementById("m-ask").click()')
        s = await wait(lambda s: s["run"] and "model" in s["progress"])
        check("pasted text is asked about, and the page says the model is being asked", s["run"] and "1 of 1" in s["progress"], s)
        t0 = time.monotonic()
        await p.js('document.getElementById("m-cancel").click()')
        s = await wait(lambda s: s["idle"])
        check("stopped at once while the model thinks", s["idle"] and time.monotonic() - t0 < 3 and "ancel" in s["trouble"], s)

        await p.js(SET + '("m-text", "KinyaBERT again")')
        await p.js('document.getElementById("m-ask").click()')
        s = await wait(lambda s: s["found"])
        check("and the next search starts right away", s["found"], s)

        await p.js(SET + '("g-name", "e2e")')
        await p.js('document.getElementById("g-save").click()')
        s = await wait(lambda s: not s["editor"])
        kept = []
        folder = os.path.join(tmp, "files-glossaries")
        for name in os.listdir(folder) if os.path.isdir(folder) else []:
            if name.endswith(".json"):
                kept = json.load(open(os.path.join(folder, name), encoding="utf-8"))["terms"]
        check("saved", not s["editor"] and {"en": "Harry Maguire", "zh": "马奎尔"} in kept and {"en": "BPE", "zh": "字节对编码"} in kept, (s, kept))
    finally:
        chrome.terminate()
        proc.terminate()
        proc.wait(60)
        llm.shutdown()
    print("PASS" if not bad else f"FAIL: {len(bad)} step(s)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
