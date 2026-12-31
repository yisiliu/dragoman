#!/usr/bin/env python
"""dragoman - local simultaneous speech interpretation on Apple Silicon; every model runs on this Mac.

The interface is Chinese or English (dragoman/i18n.py: DRAGOMAN_LANG=zh|en, else the locale);
each message is written in both at its call site. Manual: docs/MANUAL.md.
"""
import argparse
import importlib.util
import json
import os
import shutil
import signal
import sys
import tarfile

from dragoman.i18n import t


def _doc():
    return t("""\
dragoman — 本地同声传译（Apple Silicon，全部模型本地运行）。

子命令：
  app     网页界面：在浏览器里下载模型、开始和停止实时同传（不用记参数）
  live    实时同传：麦克风进、译文语音出（或测试模式喂文件）
  file    离线同传：音频文件进，时间轴对齐的译文语音 + SRT 字幕出
  serve   把实时同传开成本地 WebSocket 服务
  broadcast  会议广播：一路音源做同传，局域网里的人打开网页收听、看字幕
  setup   下载模型和 llama.cpp（约 27 GB，DRAGOMAN_SIZE=small 约 12 GB；可断点续传）
  check   环境自检：模型、llama.cpp、Python 包、翻译 server
  stop    关掉后台的翻译 server（它在 dragoman 退出后默认留着，下次启动才快）

每个子命令 `dragoman <子命令> --help` 有完整参数和示例；使用手册见 docs/MANUAL.md。
界面语言跟随系统 locale；DRAGOMAN_LANG=zh 或 en 可以指定。
""", """\
dragoman - local simultaneous interpretation (Apple Silicon; every model runs on this machine).

Commands:
  app     the interface in a browser: download the models, start and stop live interpretation
  live    live interpretation: microphone in, interpreted speech out (or a file, to test)
  file    a recording in; interpreted speech aligned to its timeline, and SRT subtitles, out
  serve   live interpretation as a local WebSocket service
  broadcast  one interpretation for a room: people on the local network open a page to listen and read
  setup   download the models and llama.cpp (about 27 GB, 12 GB with DRAGOMAN_SIZE=small; resumable)
  check   check the environment: models, llama.cpp, Python packages, the translation server
  stop    stop the translation server (it is left running after dragoman exits, so the next start is fast)

`dragoman <command> --help` has every option and examples; the manual is docs/MANUAL.md (Chinese).
The interface follows the system locale; DRAGOMAN_LANG=zh or en chooses.
""")


def _epilogs():
    return dict(
        app=t("""\
示例：
  dragoman app          然后在浏览器里打开 http://127.0.0.1:8780/（请用 Chrome 或 Edge）
页面上可以下载模型、选方向、开始和停止。关掉网页不会停下载；点页面上的"退出"才结束服务。
""", """\
Examples:
  dragoman app          then open http://127.0.0.1:8780/ in a browser (Chrome or Edge)
The page downloads the models, picks the direction, starts and stops. Closing the page does not
stop a download; "Quit" on the page ends the service.
"""),
        live=t("""\
示例：
  dragoman live --direction en-zh                 你说英文，耳机里听中文（双声道译文）；en 是 en-zh 的简写
  dragoman live --direction zh --layout stereo    你说中文；左耳原声、右耳英文译文
  dragoman live --direction es-en                 西班牙语 → 英语（先 dragoman setup --lang es）
  dragoman live --direction en --clone-audio me.wav --clone-text "参考音频的逐字稿"
  dragoman live --direction zh --glossary terms.tsv       术语表：每行 源语言术语<TAB>译法
  dragoman live --direction en --source-wav talk.wav      用 16k 单声道文件代替麦克风（测试）

注意：请戴耳机。外放时系统会翻译它自己播出的声音；--aec 是实验性的回声消除，没在真扬声器上验证过。
翻译 server 没在运行会自动拉起（首次约 20 秒）。Ctrl-C 停止，会把已听到的说完再退出。
""", """\
Examples:
  dragoman live --direction en-zh                 you speak English and hear Chinese (both ears); en is short for en-zh
  dragoman live --direction zh --layout stereo    you speak Chinese; left ear the source, right ear English
  dragoman live --direction es-en                 Spanish to English (first: dragoman setup --lang es)
  dragoman live --direction en --clone-audio me.wav --clone-text "what the recording says"
  dragoman live --direction zh --glossary terms.tsv       glossary: one `source term<TAB>translation` a line
  dragoman live --direction en --source-wav talk.wav      a 16 kHz mono file instead of the microphone (testing)

Wear headphones. Through loudspeakers the system interprets its own output; --aec is an experimental
echo canceller that has not been verified on a real loudspeaker.
The translation server is started if it is not running (about 20 s the first time). Ctrl-C stops; what
was already heard is said before it exits.
"""),
        file=t("""\
示例：
  dragoman file talk.m4a --direction zh                         输出 talk.interp.wav + talk.interp.{zh,en}.srt
  dragoman file talk.wav --direction en --out out.wav --layout dual
  dragoman file talk.wav --direction en --clone-audio me.wav --clone-text "……" --max-speed 1.25

时间轴：每句译文从原句起点开始；放不下时提速（上限 --max-speed），仍放不下才顺延后句，永不重叠。
离线用更准的 ASR（R2T2，GPU；中英以外的语言用实时模型）和整句翻译；75 秒文件约 1 分钟。
""", """\
Examples:
  dragoman file talk.m4a --direction zh                         writes talk.interp.wav + talk.interp.{zh,en}.srt
  dragoman file talk.wav --direction en --out out.wav --layout dual
  dragoman file talk.wav --direction en --clone-audio me.wav --clone-text "..." --max-speed 1.25

Timeline: each sentence starts where its source sentence starts; when it does not fit it is sped up
(up to --max-speed), and only then pushes the next one back. Sentences never overlap.
Files get the more accurate recognizer (R2T2, on the GPU; languages other than Chinese and English
use the live model) and whole-sentence translation; a 75 s file takes about a minute.
"""),
        serve=t("""\
示例：
  dragoman serve                                  ws://127.0.0.1:8765
  dragoman serve --direction zh-en --layout stereo --port 9000

协议（每个连接一路同传）：
  客户端 → 服务端   二进制帧：16 kHz 单声道 int16 PCM，任意块长；文本 "EOS" 表示说完
  服务端 → 客户端   二进制帧：24 kHz int16 PCM（stereo/dual 为交错双声道，mono 单声道），每 100 ms 一帧
                    文本帧：JSON {"kind": "partial"|"final"|"interp"|"error", "text": "...", "src": 秒}
  查询参数 ?direction=&layout=&voices= 覆盖默认值；不认识的值会收到 error 并断开。
""", """\
Examples:
  dragoman serve                                  ws://127.0.0.1:8765
  dragoman serve --direction zh-en --layout stereo --port 9000

Protocol (one connection = one interpretation):
  client -> server   binary: 16 kHz mono int16 PCM, any chunk size; the text "EOS" when done
  server -> client   binary: 24 kHz int16 PCM (interleaved stereo for stereo/dual, one channel for mono), 100 ms a frame
                     text: JSON {"kind": "partial"|"final"|"interp"|"error", "text": "...", "src": seconds}
  The query ?direction=&layout=&voices= overrides the defaults; an unknown value gets an error and the connection is closed.
"""),
        broadcast=t("""\
示例：
  dragoman broadcast                                        什么都不给：打开终端里打印的主持人页面，在那里选方向、音源、口令
  dragoman broadcast --list-devices                         列出本机的音频输入设备
  dragoman broadcast --direction en --input-device 2        调音台/声卡的线路输入做音源；听众打开终端里打印的网址
  dragoman broadcast --direction en                         不指定设备：等浏览器扩展把会议网页的声音推过来
                                                      （扩展的"服务地址"填 ws://127.0.0.1:8770）
  dragoman broadcast --direction en --key 2026              听众要用带 ?key=2026 的网址才能收听

整场只跑一路同传，所有听众听到的是同一份译音。听众页面可切换：听译音 / 听原声 / 只看字幕。
每位听众约 100-190 kbit/s（8 位 mu-law，只在有声音时发送）。
推流只接受本机连接；--key 挡的是没拿到网址的人，口令在局域网里是明文。
""", """\
Examples:
  dragoman broadcast                                        nothing given: open the host's page it prints and set the direction, source and key there
  dragoman broadcast --list-devices                         list this machine's audio inputs
  dragoman broadcast --direction en --input-device 2        a mixer / sound card line input is the source; listeners open the address printed
  dragoman broadcast --direction en                         no device: wait for the browser extension to bring a meeting tab's sound
                                                      (set the extension's server address to ws://127.0.0.1:8770)
  dragoman broadcast --direction en --key 2026              listeners need the address with ?key=2026

One interpretation runs for the whole room: every listener hears the same one. The page switches
between the interpretation, the original sound and subtitles only.
A listener takes 100-190 kbit/s (8-bit mu-law, sent only while there is sound).
The audio can only be brought from this machine; --key keeps out people who were not given the
address - it travels in clear text on the network.
"""),
        glossary=t("""\
示例：
  dragoman glossary list                                   每本一行：id、条数、名字（--json 给程序读）
  dragoman glossary put --name "ACL 讲座" terms.tsv         新建；每行 英文<TAB>中文（--direction zh 时反过来），打印 id
  echo '[{"en": "KinyaBERT", "zh": ""}]' | dragoman glossary put --name ACL --id <id>     整本替换
  dragoman glossary show <id>                              看里面的术语
  dragoman glossary import 论文.pdf 幻灯片.pptx --name ACL    用你自己的本地大模型从材料里找术语（--llm-url，或网页里填过的地址）
  dragoman glossary export <id> --direction en > terms.tsv 写成 --glossary 认的文件
  dragoman live --direction en --glossary <id>             用它（file、serve、broadcast 也一样）

一边留空的术语只在那一边是源语言时帮识别。两种语言里写法一样的词（BERT）两边都要填。
一本最多 200 条：日常词不要放，它们会让识别误触发。
""", """\
Examples:
  dragoman glossary list                                   one a line: id, number of terms, name (--json for programs)
  dragoman glossary put --name "ACL talks" terms.tsv        a new one; `English<TAB>Chinese` a line (the reverse with --direction zh); prints the id
  echo '[{"en": "KinyaBERT", "zh": ""}]' | dragoman glossary put --name ACL --id <id>     replace the whole of it
  dragoman glossary show <id>                              its terms
  dragoman glossary import paper.pdf slides.pptx --name ACL find terms in materials with a model you run (--llm-url, or the address set in the page)
  dragoman glossary export <id> --direction en > terms.tsv as a file --glossary takes
  dragoman live --direction en --glossary <id>             use it (file, serve and broadcast take it too)

A term with one side empty only helps recognition where the other side is the language heard. A word
written the same in both languages (BERT) goes on both sides.
At most 200 terms: leave everyday words out, they make the recognizer hear them where they were not said.
"""),
        check=t("""\
示例：
  dragoman check          列出每个依赖项是否就绪，并给出缺失项的获取方式
""", """\
Examples:
  dragoman check          say for each dependency whether it is there, and how to get what is missing
"""),
        stop=t("""\
示例：
  dragoman stop           只停 dragoman 自己拉起的那个；别的程序占着端口时不会去动
""", """\
Examples:
  dragoman stop           stops only the server dragoman started; another program's server is left alone
"""),
        setup=t("""\
示例：
  dragoman setup --list   只列出要下载什么、多大，不下载
  dragoman setup          下载缺的部分，然后跑一遍 check
  dragoman setup --lang es                             另外下载西班牙语用的识别模型（475 MB）
  DRAGOMAN_MODELS=/Volumes/x/models dragoman setup     换一个模型目录（之后运行也要带这个变量）
  HF_ENDPOINT=https://hf-mirror.com dragoman setup     用 Hugging Face 镜像

已经下完的文件会跳过，中断后重跑从断点继续。Python 包不归它管：
在仓库根目录 pip install -e .。
""", """\
Examples:
  dragoman setup --list   only list what would be downloaded and how big it is
  dragoman setup          download what is missing, then run check
  dragoman setup --lang es                             also the recognizer Spanish needs (475 MB)
  DRAGOMAN_MODELS=/Volumes/x/models dragoman setup     another models folder (set the variable when running, too)
  HF_ENDPOINT=https://hf-mirror.com dragoman setup     a Hugging Face mirror

Files that are complete are skipped; an interrupted run resumes. Python packages are not its
business: `pip install -e .` in the repository root.
"""),
    )


def build_parser():
    from dragoman.langs import LANGS, PAIRS, choices
    ep = _epilogs()
    raw = argparse.RawDescriptionHelpFormatter
    p = argparse.ArgumentParser(prog="dragoman", description=_doc(), formatter_class=raw)
    sub = p.add_subparsers(dest="cmd", required=True, metavar=t("<子命令>", "<command>"))
    pairs = ", ".join(f"{s}-{g}" for s, g in PAIRS)
    direction_help = t(f"方向，写成 源语言-目标语言：{pairs}；en 和 zh 是 en-zh、zh-en 的简写",
                       f"source-target: {pairs}; en and zh are short for en-zh and zh-en")
    layouts, voices = ["stereo", "dual", "mono"], ["pool", "speaker", "fixed"]
    voices_help = t("译音的音色（没给 --clone-audio 时）：pool = 按讲者性别分配预设音色（默认），speaker = 听够 5 秒后克隆讲者本人，fixed = 固定一个音色",
                    "whose voice speaks (without --clone-audio): pool = a preset voice of the speaker's gender (default), "
                    "speaker = the speaker's own voice once 5 s of it were heard, fixed = one voice")

    def clone(sp):
        sp.add_argument("--clone-audio", metavar="WAV", help=t("克隆音色的参考音频（8–15 秒、单人、干净）",
                                                               "the voice to clone: a recording of 8-15 s, one speaker, clean"))
        sp.add_argument("--clone-text", metavar="TEXT", help=t("参考音频的逐字稿；同语种时用它做 ICL 克隆，不给则只用说话人向量",
                                                               "what that recording says; used when it is in the language being spoken "
                                                               "(closer to the voice), otherwise only the speaker embedding is"))
        sp.add_argument("--clone-lang", choices=sorted(LANGS), metavar="LANG",
                        help=t("参考音频的语种（默认按逐字稿猜：有汉字是 zh，否则 en；别的语种要写明）",
                               "the language of that recording (guessed from the transcript: Chinese characters = zh, "
                               "else en; name any other)"))
        sp.add_argument("--glossary", metavar="TSV|ID", help=t("术语表：一个文件，每行 源语言术语<TAB>译法（# 开头为注释）；或者一本存着的术语的 id（dragoman glossary list）",
                                                               "glossary: a file, `source term<TAB>translation` a line (# starts a comment); "
                                                               "or the id of a kept glossary (dragoman glossary list)"))

    def common(sp):
        sp.add_argument("--direction", choices=choices(), required=True, metavar="DIR", help=direction_help)
        clone(sp)

    s = sub.add_parser("live", help=t("实时同传（麦克风 → 扬声器）", "live interpretation (microphone -> loudspeaker)"),
                       description=t("实时同传：麦克风进、译文语音出。", "Live interpretation: microphone in, interpreted speech out."),
                       epilog=ep["live"], formatter_class=raw)
    common(s)
    s.add_argument("--layout", choices=layouts, default="dual",
                   help=t("stereo = 左原声/右译文；dual = 双声道译文（默认）；mono = 单声道译文",
                          "stereo = source left, interpretation right; dual = interpretation on both (default); mono = one channel"))
    s.add_argument("--voices", choices=voices, help=voices_help)
    s.add_argument("--source-wav", metavar="WAV", help=t("测试模式：用 16k 单声道文件代替麦克风，按实时速度喂入",
                                                         "test mode: a 16 kHz mono file instead of the microphone, fed at real-time pace"))
    s.add_argument("--record", metavar="DIR",
                   help=t("把这次会话存进 DIR 下一个按时间命名的文件夹：麦克风原声、译音、带时间的原文和译文、两份 SRT",
                          "keep the session in a folder named after the time under DIR: the microphone, the "
                          "interpretation, the timed source text and translation, two SRT files"))
    s.add_argument("--aec", action="store_true",
                   help=t("实验性：回声消除，从麦克风里减去本机正在播放的译音（没在真扬声器上验证过；仍建议戴耳机）",
                          "experimental: echo cancellation - subtracts the interpretation being played from the microphone "
                          "(not verified on a real loudspeaker; headphones remain the safe choice)"))
    s.add_argument("--quiet", action="store_true", help=t("不打印识别/译文文本", "do not print the recognized and interpreted text"))

    s = sub.add_parser("file", help=t("离线同传（文件 → 对齐的译文 + SRT）", "interpret a recording (file -> aligned speech + SRT)"),
                       description=t("离线同传：音频文件进，时间轴对齐的译文语音和字幕出。",
                                     "Interpret a recording: interpreted speech aligned to its timeline, and subtitles."),
                       epilog=ep["file"], formatter_class=raw)
    s.add_argument("audio", help=t("输入的录音或视频，任意 FFmpeg 能读的格式", "the recording or video, in any format FFmpeg reads"))
    common(s)
    s.add_argument("--out", metavar="WAV", help=t("输出 wav（默认：输入名.interp.wav）", "output wav (default: <input>.interp.wav)"))
    s.add_argument("--layout", choices=layouts, default="stereo",
                   help=t("stereo = 左原声/右译文（默认）；dual = 双声道译文；mono = 单声道译文",
                          "stereo = source left, interpretation right (default); dual = interpretation on both; mono = one channel"))
    s.add_argument("--max-speed", type=float, default=1.3, help=t("译文放不下时的提速上限（默认 1.3）",
                                                                  "how far a sentence that does not fit may be sped up (default 1.3)"))
    s.add_argument("--no-srt", action="store_true", help=t("不输出字幕文件", "write no subtitle files"))

    s = sub.add_parser("serve", help=t("WebSocket 实时同传服务", "live interpretation over a WebSocket"),
                       description=t("把实时同传开成本地 WebSocket 服务。", "Live interpretation as a local WebSocket service."),
                       epilog=ep["serve"], formatter_class=raw)
    s.add_argument("--direction", choices=choices(), default="en", metavar="DIR",
                   help=t("默认方向，写法同 dragoman live（客户端可用 ?direction= 覆盖）",
                          "default direction, written as for dragoman live (a client overrides it with ?direction=)"))
    s.add_argument("--layout", choices=layouts, default="dual", help=t("输出布局（客户端可用 ?layout= 覆盖）",
                                                                       "output layout (a client overrides it with ?layout=)"))
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--warm", action="store_true",
                   help=t("给图形界面用：启动时就加载翻译模型，就绪后输出一行 {\"kind\": \"listening\", \"port\": N}，"
                          "标准输入关闭时退出并停掉它拉起的翻译 server",
                          "for a front end: load the translation model at once, print {\"kind\": \"listening\", \"port\": N} "
                          "when ready, and exit, stopping the translation server it started, when standard input closes"))
    clone(s)
    s.add_argument("--voices", choices=voices, help=voices_help + t("；客户端可用 ?voices= 覆盖", "; a client overrides it with ?voices="))

    s = sub.add_parser("broadcast", help=t("会议广播（一路同传 → 局域网网页）", "one interpretation for a room (-> a page on the local network)"),
                       description=t("会议广播：一路音源做同传，局域网里的人打开网页收听译音、原声和字幕。",
                                     "One source is interpreted; people on the local network open a page to hear the "
                                     "interpretation or the original and read the subtitles."),
                       epilog=ep["broadcast"], formatter_class=raw)
    s.add_argument("--direction", choices=choices(), metavar="DIR",
                   help=direction_help + t("。不给：启动后在主持人页面选", ". Without it: pick one on the host's page once it runs"))
    clone(s)
    s.add_argument("--input-device", metavar="DEVICE", help=t("音频输入设备的编号或名称（见 --list-devices）；不给则等客户端推流",
                                                              "number or name of the audio input (see --list-devices); without it, "
                                                              "wait for a client to bring the audio"))
    s.add_argument("--list-devices", action="store_true", help=t("列出输入设备后退出", "list the input devices and exit"))
    s.add_argument("--host", default="0.0.0.0", help=t("监听地址（默认 0.0.0.0：局域网可访问）",
                                                       "address to listen on (default 0.0.0.0: reachable from the local network)"))
    s.add_argument("--port", type=int, default=8770)
    s.add_argument("--voices", choices=voices, help=t("译音的音色，同 dragoman live", "whose voice speaks, as for dragoman live"))
    s.add_argument("--record", metavar="DIR",
                   help=t("把这场广播存进 DIR 下一个按时间命名的文件夹，同 dragoman live --record",
                          "keep the broadcast in a folder named after the time under DIR, as dragoman live --record"))
    s.add_argument("--key", metavar="WORD", help=t("收听口令：设了以后听众要用带 ?key=WORD 的网址才能打开（终端会打印完整网址）",
                                                   "a key for listening: the page then opens only with ?key=WORD "
                                                   "(the full address is printed)"))

    s = sub.add_parser("glossary", help=t("存着的术语本（网页和命令行共用）", "the kept glossaries (shared with the page)"),
                       description=t("网页上的术语本，在终端里列出、读、写、导出、删除。一条术语存的是中英两边各怎么说，所以一本两个方向都能用。"
                                     "别的程序在会议开始前用 put 把这场会的术语写进来。读写的是同一个文件夹，dragoman app 开没开着都行。",
                                     "The page's glossaries from a terminal: list, read, write, export, delete. A term holds what the "
                                     "thing is called in English and in Chinese, so one glossary serves both directions. Another program "
                                     "writes a meeting's terms with put before it starts. The folder is the page's own, whether or not "
                                     "dragoman app is running."),
                       epilog=ep["glossary"], formatter_class=raw)
    g = s.add_subparsers(dest="what", required=True, metavar="{list,show,put,import,export,delete}")
    x = g.add_parser("import")
    x.add_argument("files", nargs="+", metavar="FILE", help=t("材料：PDF、pptx、docx、txt、md，或它们的 zip", "materials: PDF, pptx, docx, txt, md, or a zip of them"))
    x.add_argument("--name", help=t("新术语本的名字（给了 --id 就不用）", "the new glossary's name (not needed with --id)"))
    x.add_argument("--id", help=t("加进这一本；不写就新建", "add to this glossary; a new one when omitted"))
    x.add_argument("--accept", choices=("seen", "all"), default="seen",
                   help=t("seen（默认）：只收两边都能在材料里找到的；all：模型自己给的译法也收",
                          "seen (default): only terms whose every side is in the materials; all: also translations that are the model's own"))
    x.add_argument("--llm-url", metavar="URL", help=t("大模型的地址（默认用网页里填的）", "the model's address (default: the one set in the page)"))
    x.add_argument("--llm-model", metavar="NAME")
    x = g.add_parser("list")
    x.add_argument("--json", action="store_true")
    x = g.add_parser("show")
    x.add_argument("id")
    x.add_argument("--json", action="store_true")
    x = g.add_parser("put")
    x.add_argument("file", nargs="?", metavar="FILE", help=t("JSON 或 tsv；不写或写 - 就读标准输入", "JSON or tsv; standard input when omitted or -"))
    x.add_argument("--name", required=True)
    x.add_argument("--id", help=t("整本替换这一本；不写就新建", "replace this glossary; a new one when omitted"))
    x.add_argument("--direction", choices=("en", "zh"), default="en", help=t("tsv 第一列的语言（默认 en）", "the language of a tsv's first column (default en)"))
    x = g.add_parser("export")
    x.add_argument("id")
    x.add_argument("--direction", choices=("en", "zh"), required=True, help=t("源语言：它的那一边写在第一列", "the source language: its side goes in the first column"))
    x = g.add_parser("delete")
    x.add_argument("id")
    s = sub.add_parser("check", help=t("环境自检", "check the environment"),
                       description=t("检查模型、工具和翻译 server 是否就绪。", "Check that the models, tools and translation server are in place."),
                       epilog=ep["check"], formatter_class=raw)
    s.add_argument("--json", action="store_true",
                   help=t("输出 JSON：每一项、谁需要它、实时同传是否就绪",
                          "print JSON: every item, what needs it, whether live interpretation is ready"))
    s = sub.add_parser("app", help=t("网页界面（浏览器里操作）", "the interface in a browser"),
                       description=t("在本机 127.0.0.1:8780 开一个网页：下载模型、开始和停止实时同传。只有这台机器能访问。"
                                     "没有网页连着 10 分钟后自己退出。翻译 server 用 8790 端口，不和命令行的 8090 抢。",
                                     "Serve a page on 127.0.0.1:8780 of this machine: download the models, start and stop live "
                                     "interpretation. Only this machine can reach it. It exits after ten minutes without a page "
                                     "connected. Its translation server uses port 8790, not the 8090 of the command line."),
                       epilog=ep["app"], formatter_class=raw)
    s.add_argument("--port", type=int, default=8780, help=argparse.SUPPRESS)    # for the tests: the browser's
    s.add_argument("--idle", type=float, default=600, help=argparse.SUPPRESS)   # microphone grant belongs to 8780
    sub.add_parser("stop", help=t("关掉后台的翻译 server", "stop the translation server"),
                   description=t("关掉 dragoman 拉起的翻译 server（llama-server）。它默认留在后台：模型加载约 20 秒，留着下次启动才快。",
                                 "Stop the translation server (llama-server) dragoman started. It is left running by "
                                 "default: loading the model takes about 20 s, and the next start is then immediate."),
                   epilog=ep["stop"], formatter_class=raw)
    s = sub.add_parser("setup", help=t("下载模型和 llama.cpp", "download the models and llama.cpp"),
                       description=t("把运行需要的模型和 llama.cpp b11064 下载到模型目录。",
                                     "Download the models and llama.cpp b11064 into the models folder."),
                       epilog=ep["setup"], formatter_class=raw)
    s.add_argument("--list", action="store_true", help=t("只列出还缺什么，不下载", "only list what is missing"))
    s.add_argument("--json", action="store_true",
                   help=t("进度按行输出 JSON（给图形界面用），下完不跑 check",
                          "print progress as JSON lines (for a front end); check is not run afterwards"))
    s.add_argument("--dev", action="store_true", help=t("另外下载 CustomVoice TTS（4.5 GB，只有重新生成 fixtures 时要用）",
                                                        "also the CustomVoice TTS (4.5 GB; only needed to regenerate the test recordings)"))
    s.add_argument("--lang", nargs="+", default=[], choices=sorted(set(LANGS) - {"zh", "en"}), metavar="LANG",
                   help=t("另外下载这些语言要用的模型（中文和英文总是下载）：", "also what these languages need (Chinese and English always are): ")
                   + ", ".join(sorted(set(LANGS) - {"zh", "en"})))
    return p


def check_items(exists=os.path.exists, which=shutil.which, has=importlib.util.find_spec):
    """-> [(name, ok, hint)] for everything the tool needs."""
    from dragoman.config import LIVE_ASR, MODELS, MT_MODEL, SMALL, TTS_MODEL, TTS_MODEL_PRESET, clone_ref
    from dragoman.langs import LANGS
    from dragoman.profiles import profile
    from dragoman.voices import POOL
    live_en, live_zh, off = profile("live", "en"), profile("live", "zh"), profile("offline", "en")
    llama = os.path.join(MODELS, "tools", "llama-b11064", "llama-server")   # not config.LLAMA_SERVER: setup installs it after import
    voices_dir = os.path.join(os.path.dirname(clone_ref("zh")[0]), "voices")
    langs = "{" + ",".join(LANGS) + "}"
    mt = "Hy-MT2-7B" if SMALL else "Hy-MT2-30B-A3B"
    items = [
        (t(f"翻译模型 {mt}", f"translation model {mt}"), exists(MT_MODEL), f"HF tencent/{mt}-GGUF → " + MT_MODEL),
        ("llama.cpp ≥ b11064", exists(llama), "github.com/ggml-org/llama.cpp releases b11064 → " + llama),
        (t("实时 ASR·en Nemotron-560ms", "live ASR en Nemotron-560ms"), exists(live_en["asr_dir"]), "HF csukuangfj2/sherpa-onnx-nemotron-speech-streaming-en-0.6b-560ms-2026-04-25 → " + live_en["asr_dir"]),
        (t("实时 ASR·zh X-ASR-480ms", "live ASR zh X-ASR-480ms"), exists(live_zh["asr_dir"]), "HF GilgameshWind/X-ASR-zh-en deployment/models/chunk-480ms-model → " + live_zh["asr_dir"]),
        (t("实时 ASR·es Nemotron-3.5-560ms（西班牙语才需要，可选）", "live ASR es Nemotron-3.5-560ms (Spanish only, optional)"),
         exists(LIVE_ASR["es"]), "dragoman setup --lang es → " + LIVE_ASR["es"]),
        (t("离线 ASR R2T2（dragoman file 用）", "file ASR R2T2 (for dragoman file)"), exists(off["asr_dir"]), "HF mlx-community/Confucius4-R2T2-8bit → " + off["asr_dir"]),
        (t("TTS 克隆模型", "TTS, voice cloning"), exists(TTS_MODEL), f"HF mlx-community/Qwen3-TTS-12Hz-{'0.6B' if SMALL else '1.7B'}-Base-8bit → " + TTS_MODEL),
        (t("TTS 预置音色（生成 fixtures 用，可选）", "TTS, preset voices (to regenerate the test recordings, optional)"),
         exists(TTS_MODEL_PRESET), "HF mlx-community/Qwen3-TTS-12Hz-1.7B-CustomVoice-bf16 → " + TTS_MODEL_PRESET),
        ("VAD silero", exists(os.path.join(MODELS, "vad", "silero_vad.onnx")), "sherpa-onnx releases → " + os.path.join(MODELS, "vad", "silero_vad.onnx")),
        (t(f"默认参考音 assets/ref_{langs}.wav", f"default voice references assets/ref_{langs}.wav"),
         all(exists(clone_ref(lang)[0]) for lang in LANGS), "python bench/make_fixtures.py"),
        (t("音色池 assets/voices/", "voice pool assets/voices/"),
         all(exists(os.path.join(voices_dir, f"{n}.{lang}.wav")) for n in POOL["f"] + POOL["m"] for lang in LANGS),
         "python bench/make_voices.py"),
        (t("说话人模型 CAM++", "speaker model CAM++"), exists(os.path.join(MODELS, "spk", "campplus_zh_en.onnx")),
         t("sherpa-onnx releases（speaker-recongition-models）→ ", "sherpa-onnx releases (speaker-recongition-models) → ") + os.path.join(MODELS, "spk", "campplus_zh_en.onnx")),
    ]
    pip = t("在仓库根目录 pip install -e .", "pip install -e . in the repository root")
    # find_spec, not import: the parent process must not load mlx (see tts_worker)
    for mod in ("numpy", "scipy", "sherpa_onnx", "sounddevice", "soundfile", "mlx_audio"):
        items.append((t(f"Python 包 {mod}", f"Python package {mod}"), has(mod) is not None, pip))
    items.append((t("Python 包 av（dragoman file 用）", "Python package av (for dragoman file)"), has("av") is not None, pip))
    items.append((t("websockets（serve 用）", "websockets (for serve)"), has("websockets") is not None,
                  pip + t("（只有 serve / broadcast 需要）", " (only serve / broadcast need it)")))
    return items


def missing_required(items):
    return [n for n, ok, _ in items if not ok and not any(mark in n for mark in ("serve", "可选", "optional"))]


def needed_by(name):
    """Which use needs a check item: "optional", "file" (only `dragoman file`), else "live"."""
    if any(mark in name for mark in ("可选", "optional")):
        return "optional"
    return "file" if "dragoman file" in name else "live"


def check_report(items, mt_state):
    """What `check --json` prints: an application gates on live_ready and file_ready, not on the
    exit code (`check` also requires what only `dragoman file` uses)."""
    live = mt_state != "wrong" and all(ok for n, ok, _ in items if needed_by(n) == "live")
    return {"items": [dict(name=n, ok=ok, hint=h, needs=needed_by(n)) for n, ok, h in items],
            "mt": mt_state,
            "live_ready": live,
            "file_ready": live and all(ok for n, ok, _ in items if needed_by(n) == "file")}


def cmd_setup(args):
    from dragoman import setup_models
    from dragoman.config import MODELS
    if args.list:
        todo = setup_models.pending(setup_models.select(args.dev, args.lang), MODELS)
        for _, path, size in todo:
            print(f"  {size / 1e6:9.0f} MB  {path}")
        print(t(f"还缺 {len(todo)} 个文件，{sum(s for _, _, s in todo) / 1e9:.1f} GB → {MODELS}",
                f"{len(todo)} files missing, {sum(s for _, _, s in todo) / 1e9:.1f} GB → {MODELS}"))
        return 0
    if args.json:
        def emit(event):
            print(json.dumps(event, ensure_ascii=False), flush=True)

        try:
            setup_models.run(MODELS, dev=args.dev, langs=args.lang, log=lambda *a: None, events=emit)
        except setup_models.Failed as e:
            emit({"kind": "failed", "path": os.path.relpath(e.path, MODELS) if e.path else "", "reason": str(e.code)})
            return 1
        except (OSError, tarfile.TarError) as e:   # unpacking, renaming: no traceback on a front end's pipe
            emit({"kind": "failed", "path": "", "reason": str(e)})
            return 1
        return 0
    setup_models.run(MODELS, dev=args.dev, langs=args.lang)
    print()
    return cmd_check(args)


def cmd_check(args):
    from dragoman import mt_server
    items = check_items()
    state = mt_server.verdict(served := mt_server.serving(), mt_server.MT_MODEL)
    if getattr(args, "json", False):
        print(json.dumps(check_report(items, state), ensure_ascii=False))
        return 0
    for name, ok, hint in items:
        optional = name not in missing_required([(name, False, hint)])
        print(f"  {'✓' if ok else '○' if optional else '✗'} {name}" + ("" if ok else f"   ← {hint}"))
    print(f"  {dict(ok='✓', start='○', wrong='✗')[state]} " + t("翻译 server", "translation server") + f" :{mt_server.MT_PORT}"
          + dict(ok="", start=t("   （未运行；live/file 会自动拉起）", "   (not running; live / file start it)"),
                 wrong=t(f"   ← 端口被另一个 server 占着（{served or '未报模型名'}）；停掉它，或用 DRAGOMAN_MT_PORT 换端口",
                         f"   ← the port is taken by another server ({served or 'no model name'}); stop it, or set "
                         "DRAGOMAN_MT_PORT to a free port"))[state])
    missing = missing_required(items)
    print(t("\n就绪。", "\nReady.") if not missing else
          t(f"\n缺 {len(missing)} 项。模型和 llama.cpp 可以用 dragoman setup 下载。",
            f"\n{len(missing)} missing. dragoman setup downloads the models and llama.cpp."))
    return 0 if not missing else 1


def cmd_stop(_args):
    from dragoman import mt_server
    state = mt_server.stop()
    if state == "stopped" and os.path.exists(mt_server.pid_file()):
        os.remove(mt_server.pid_file())
    print({"stopped": t("翻译 server 已停止。", "The translation server was stopped."),
           "none": t("没有 dragoman 拉起的翻译 server 的记录（不是它启动的 server 不会去动）。",
                     "No record of a translation server started by dragoman (one it did not start is left alone)."),
           "not-ours": t("记录的进程已经不是 llama-server（它早已退出），没有东西要停。",
                         "The recorded process is no llama-server any more (it exited earlier): nothing to stop.")}[state])
    return 0


def cmd_glossary(args):
    from dragoman import glossary_cli
    return glossary_cli.run(args)


def _glossary_there(args):
    """Before any model is loaded: a glossary that names nothing ends the command with words."""
    from dragoman.glossaries import held
    try:
        held(args.glossary)
    except ValueError as e:
        sys.exit(str(e))


def cmd_live(args):
    from dragoman import live_cli
    _glossary_there(args)
    return live_cli.run(args)


def cmd_file(args):
    from dragoman import offline_translate
    args.out = args.out or os.path.splitext(args.audio)[0] + ".interp.wav"
    return offline_translate.run(args)


def _need_websockets(cmd):
    try:
        import websockets  # noqa: F401
    except ImportError:
        sys.exit(t(f"dragoman {cmd} 需要 websockets：在仓库根目录 pip install -e .",
                   f"dragoman {cmd} needs websockets: pip install -e . in the repository root"))


def cmd_serve(args):
    _need_websockets("serve")
    _glossary_there(args)
    from dragoman.ws_server import serve
    serve(args.host, args.port, args.direction, args.layout, args.clone_audio, args.clone_text, args.glossary,
          args.voices, args.clone_lang, warm=args.warm)


def cmd_app(args):
    _need_websockets("app")
    from dragoman import webapp
    webapp.serve(args.port, args.idle)


def app_env(argv, env):
    """`dragoman app` runs its own translation server: its port has to be decided before
    dragoman.config is imported, which reads DRAGOMAN_MT_PORT once."""
    if argv[:1] == ["app"]:
        env.setdefault("DRAGOMAN_MT_PORT", "8790")


def cmd_broadcast(args):
    if args.list_devices:
        import sounddevice as sd
        for i, d in enumerate(sd.query_devices()):
            if d["max_input_channels"] > 0:
                print(f"  {i:2d}  {d['name']}  " + t(f"（{d['max_input_channels']} 声道，{int(d['default_samplerate'])} Hz）",
                                                     f"({d['max_input_channels']} channels, {int(d['default_samplerate'])} Hz)"))
        return 0
    _glossary_there(args)
    _need_websockets("broadcast")
    from dragoman.broadcast import serve
    device = args.input_device
    device = int(device) if device and device.isdigit() else device
    if device is not None:   # before half a minute of loading models, not after
        import sounddevice as sd
        try:
            usable = sd.query_devices(device)["max_input_channels"] > 0
        except (ValueError, sd.PortAudioError):
            usable = False
        if not usable:
            sys.exit(t(f"--input-device {device} 不是这台机器上的输入设备。dragoman broadcast --list-devices 列出可用的编号。",
                       f"--input-device {device} is not an audio input of this machine. "
                       "dragoman broadcast --list-devices lists the numbers that are."))
    serve(args.host, args.port, args.direction, device,
          args.voices, args.glossary, args.clone_audio, args.clone_text, args.key, args.clone_lang, args.record)


def main():
    sys.stdout.reconfigure(line_buffering=True)   # progress must show at once, also through a pipe
    # `kill` must end the recognizer and TTS processes too: only a Python exit terminates them. A
    # broadcast ended by SIGTERM left both behind (4.3 GB of resident memory, measured 2026-12-11).
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    app_env(sys.argv[1:], os.environ)
    args = build_parser().parse_args()
    return {"check": cmd_check, "setup": cmd_setup, "stop": cmd_stop, "live": cmd_live, "file": cmd_file,
            "serve": cmd_serve, "broadcast": cmd_broadcast, "app": cmd_app, "glossary": cmd_glossary}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main() or 0)
