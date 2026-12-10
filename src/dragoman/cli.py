#!/usr/bin/env python
"""dragoman — 本地中英同传工具（Apple Silicon，全部模型本地运行）。

子命令：
  live    实时同传：麦克风进、译文语音出（或测试模式喂文件）
  file    离线同传：音频文件进，时间轴对齐的译文语音 + SRT 字幕出
  serve   把实时同传开成本地 WebSocket 服务
  broadcast  会议广播：一路音源做同传，局域网里的人打开网页收听、看字幕
  setup   下载模型和 llama.cpp（约 27 GB，可断点续传）
  check   环境自检：模型、llama.cpp、ffmpeg、翻译 server

每个子命令 `dragoman <子命令> --help` 有完整参数和示例；使用手册见 docs/MANUAL.md。
"""
import argparse
import importlib.util
import os
import shutil
import sys

_EPILOG_LIVE = """\
示例：
  dragoman live --direction en                    你说英文，耳机里听中文（双声道译文）
  dragoman live --direction zh --layout stereo    你说中文；左耳原声、右耳英文译文
  dragoman live --direction en --clone-audio me.wav --clone-text "参考音频的逐字稿"
  dragoman live --direction zh --glossary terms.tsv       术语表：每行 源语言术语<TAB>译法
  dragoman live --direction en --source-wav talk.wav      用 16k 单声道文件代替麦克风（测试）

注意：必须戴耳机——没有回声消除，外放时系统会翻译它自己播出的声音。
翻译 server 没在运行会自动拉起（首次约 20 秒）。Ctrl-C 停止，会把已听到的说完再退出。
"""

_EPILOG_FILE = """\
示例：
  dragoman file talk.m4a --direction zh                         输出 talk.interp.wav + talk.interp.{zh,en}.srt
  dragoman file talk.wav --direction en --out out.wav --layout dual
  dragoman file talk.wav --direction en --clone-audio me.wav --clone-text "……" --max-speed 1.25

时间轴：每句译文从原句起点开始；放不下时提速（上限 --max-speed），仍放不下才顺延后句，永不重叠。
离线用更准的 ASR（R2T2，GPU）和整句翻译；75 秒文件约 1 分钟。
"""

_EPILOG_SERVE = """\
示例：
  dragoman serve                                  ws://127.0.0.1:8765
  dragoman serve --direction zh --layout stereo --port 9000

协议（每个连接一路同传）：
  客户端 → 服务端   二进制帧：16 kHz 单声道 int16 PCM，任意块长；文本 "EOS" 表示说完
  服务端 → 客户端   二进制帧：24 kHz int16 PCM（stereo/dual 为交错双声道，mono 单声道），每 100 ms 一帧
                    文本帧：JSON {"kind": "partial"|"final"|"interp", "text": "...", "src": 秒}
"""

_EPILOG_BROADCAST = """\
示例：
  dragoman broadcast --direction en --list-devices          列出本机的音频输入设备
  dragoman broadcast --direction en --input-device 2        调音台/声卡的线路输入做音源；听众打开终端里打印的网址
  dragoman broadcast --direction en                         不指定设备：等浏览器扩展把会议网页的声音推过来
                                                      （扩展的"服务地址"填 ws://127.0.0.1:8770）

整场只跑一路同传，所有听众听到的是同一份译音。听众页面可切换：听译音 / 听原声 / 只看字幕。
每位听众约 100-190 kbit/s（8 位 mu-law，只在有声音时发送）。
"""

_EPILOG_CHECK = """\
示例：
  dragoman check          列出每个依赖项是否就绪，并给出缺失项的获取方式
"""

_EPILOG_SETUP = """\
示例：
  dragoman setup --list   只列出要下载什么、多大，不下载
  dragoman setup          下载缺的部分，然后跑一遍 check
  DRAGOMAN_MODELS=/Volumes/x/models dragoman setup     换一个模型目录（之后运行也要带这个变量）
  HF_ENDPOINT=https://hf-mirror.com dragoman setup     用 Hugging Face 镜像

已经下完的文件会跳过，中断后重跑从断点继续。Python 包和 ffmpeg 不归它管：
在仓库根目录 pip install -e .、brew install ffmpeg。
"""


def build_parser():
    p = argparse.ArgumentParser(prog="dragoman", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True, metavar="<子命令>")

    def common(sp):
        sp.add_argument("--direction", choices=["zh", "en"], required=True, help="源语言：en = 英→中，zh = 中→英")
        sp.add_argument("--clone-audio", metavar="WAV", help="克隆音色的参考音频（8–15 秒、单人、干净）")
        sp.add_argument("--clone-text", metavar="TEXT", help="参考音频的逐字稿；同语种时用它做 ICL 克隆，不给则只用说话人向量")
        sp.add_argument("--glossary", metavar="TSV", help="术语表：每行 源语言术语<TAB>译法（# 开头为注释）")

    s = sub.add_parser("live", help="实时同传（麦克风 → 扬声器）", description="实时同传：麦克风进、译文语音出。",
                       epilog=_EPILOG_LIVE, formatter_class=argparse.RawDescriptionHelpFormatter)
    common(s)
    s.add_argument("--layout", choices=["stereo", "dual", "mono"], default="dual",
                   help="stereo = 左原声/右译文；dual = 双声道译文（默认）；mono = 单声道译文")
    s.add_argument("--voices", choices=["pool", "speaker", "fixed"], help="译音的音色（没给 --clone-audio 时）：pool = 按讲者性别分配预设音色（默认），speaker = 听够 5 秒后克隆讲者本人，fixed = 固定一个音色")
    s.add_argument("--source-wav", metavar="WAV", help="测试模式：用 16k 单声道文件代替麦克风，按实时速度喂入")
    s.add_argument("--quiet", action="store_true", help="不打印识别/译文文本")

    s = sub.add_parser("file", help="离线同传（文件 → 对齐的译文 + SRT）",
                       description="离线同传：音频文件进，时间轴对齐的译文语音和字幕出。",
                       epilog=_EPILOG_FILE, formatter_class=argparse.RawDescriptionHelpFormatter)
    s.add_argument("audio", help="输入音频，任意 ffmpeg 能读的格式")
    common(s)
    s.add_argument("--out", metavar="WAV", help="输出 wav（默认：输入名.interp.wav）")
    s.add_argument("--layout", choices=["stereo", "dual", "mono"], default="stereo",
                   help="stereo = 左原声/右译文（默认）；dual = 双声道译文；mono = 单声道译文")
    s.add_argument("--max-speed", type=float, default=1.3, help="译文放不下时的提速上限（默认 1.3）")
    s.add_argument("--no-srt", action="store_true", help="不输出字幕文件")

    s = sub.add_parser("serve", help="WebSocket 实时同传服务", description="把实时同传开成本地 WebSocket 服务。",
                       epilog=_EPILOG_SERVE, formatter_class=argparse.RawDescriptionHelpFormatter)
    s.add_argument("--direction", choices=["zh", "en"], default="en", help="默认源语言（客户端可用 ?direction= 覆盖）")
    s.add_argument("--layout", choices=["stereo", "dual", "mono"], default="dual", help="输出布局（客户端可用 ?layout= 覆盖）")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--clone-audio", metavar="WAV")
    s.add_argument("--clone-text", metavar="TEXT")
    s.add_argument("--voices", choices=["pool", "speaker", "fixed"], help="译音的音色（没给 --clone-audio 时）：pool = 按讲者性别分配预设音色（默认），speaker = 听够 5 秒后克隆讲者本人，fixed = 固定一个音色；客户端可用 ?voices= 覆盖")
    s.add_argument("--glossary", metavar="TSV", help="术语表：每行 源语言术语<TAB>译法")

    s = sub.add_parser("broadcast", help="会议广播（一路同传 → 局域网网页）",
                       description="会议广播：一路音源做同传，局域网里的人打开网页收听译音、原声和字幕。",
                       epilog=_EPILOG_BROADCAST, formatter_class=argparse.RawDescriptionHelpFormatter)
    common(s)
    s.add_argument("--input-device", metavar="DEVICE", help="音频输入设备的编号或名称（见 --list-devices）；不给则等客户端推流")
    s.add_argument("--list-devices", action="store_true", help="列出输入设备后退出")
    s.add_argument("--host", default="0.0.0.0", help="监听地址（默认 0.0.0.0：局域网可访问）")
    s.add_argument("--port", type=int, default=8770)
    s.add_argument("--voices", choices=["pool", "speaker", "fixed"], help="译音的音色，同 dragoman live")

    sub.add_parser("check", help="环境自检", description="检查模型、工具和翻译 server 是否就绪。",
                   epilog=_EPILOG_CHECK, formatter_class=argparse.RawDescriptionHelpFormatter)
    s = sub.add_parser("setup", help="下载模型和 llama.cpp", description="把运行需要的模型和 llama.cpp b11064 下载到模型目录。",
                       epilog=_EPILOG_SETUP, formatter_class=argparse.RawDescriptionHelpFormatter)
    s.add_argument("--list", action="store_true", help="只列出还缺什么，不下载")
    s.add_argument("--dev", action="store_true", help="另外下载 CustomVoice TTS（4.5 GB，只有重新生成 fixtures 时要用）")
    return p


def check_items(exists=os.path.exists, which=shutil.which, has=importlib.util.find_spec):
    """-> [(name, ok, hint)] for everything the tool needs."""
    from dragoman.config import MODELS, MT_MODEL, TTS_MODEL, TTS_MODEL_PRESET, clone_ref
    from dragoman.profiles import profile
    live_en, live_zh, off = profile("live", "en"), profile("live", "zh"), profile("offline", "en")
    llama = os.path.join(MODELS, "tools", "llama-b11064", "llama-server")   # not config.LLAMA_SERVER: setup installs it after import
    items = [
        ("翻译模型 Hy-MT2-30B-A3B", exists(MT_MODEL), "HF tencent/Hy-MT2-30B-A3B-GGUF → " + MT_MODEL),
        ("llama.cpp ≥ b11064", exists(llama), "github.com/ggml-org/llama.cpp releases b11064 → " + llama),
        ("实时 ASR·en Nemotron-560ms", exists(live_en["asr_dir"]), "HF csukuangfj2/sherpa-onnx-nemotron-speech-streaming-en-0.6b-560ms-2026-04-25 → " + live_en["asr_dir"]),
        ("实时 ASR·zh X-ASR-480ms", exists(live_zh["asr_dir"]), "HF GilgameshWind/X-ASR-zh-en deployment/models/chunk-480ms-model → " + live_zh["asr_dir"]),
        ("离线 ASR R2T2（dragoman file 用）", exists(off["asr_dir"]), "HF mlx-community/Confucius4-R2T2-8bit → " + off["asr_dir"]),
        ("TTS 克隆模型", exists(TTS_MODEL), "HF mlx-community/Qwen3-TTS-12Hz-1.7B-Base-8bit → " + TTS_MODEL),
        ("TTS 预置音色（生成 fixtures 用，可选）", exists(TTS_MODEL_PRESET), "HF mlx-community/Qwen3-TTS-12Hz-1.7B-CustomVoice-bf16 → " + TTS_MODEL_PRESET),
        ("VAD silero", exists(os.path.join(MODELS, "vad", "silero_vad.onnx")), "sherpa-onnx releases → " + os.path.join(MODELS, "vad", "silero_vad.onnx")),
        ("默认参考音 assets/ref_{zh,en}.wav", all(exists(clone_ref(l)[0]) for l in ("zh", "en")), "python bench/make_fixtures.py"),
        ("音色池 assets/voices/", all(exists(os.path.join(os.path.dirname(clone_ref("zh")[0]), "voices", f"{n}.{l}.wav"))
                                     for n in ("vivian", "serena", "ryan", "aiden") for l in ("zh", "en")),
         "python bench/make_voices.py"),
        ("说话人模型 CAM++", exists(os.path.join(MODELS, "spk", "campplus_zh_en.onnx")), "sherpa-onnx releases（speaker-recongition-models）→ " + os.path.join(MODELS, "spk", "campplus_zh_en.onnx")),
        ("ffmpeg", bool(which("ffmpeg")), "brew install ffmpeg"),
        ("ffprobe", bool(which("ffprobe")), "brew install ffmpeg"),
    ]
    # find_spec, not import: the parent process must not load mlx (see tts_worker)
    for mod in ("numpy", "scipy", "sherpa_onnx", "sounddevice", "soundfile", "mlx_audio"):
        items.append((f"Python 包 {mod}", has(mod) is not None, "在仓库根目录 pip install -e ."))
    items.append(("websockets（serve 用）", has("websockets") is not None, "在仓库根目录 pip install -e .（只有 serve / broadcast 需要）"))
    return items


def missing_required(items):
    return [n for n, ok, _ in items if not ok and "serve" not in n and "可选" not in n]


def cmd_setup(args):
    from dragoman import setup_models
    from dragoman.config import MODELS
    if args.list:
        todo = setup_models.pending(setup_models.select(args.dev), MODELS)
        for _, path, size in todo:
            print(f"  {size / 1e6:9.0f} MB  {path}")
        print(f"还缺 {len(todo)} 个文件，{sum(s for _, _, s in todo) / 1e9:.1f} GB → {MODELS}")
        return 0
    setup_models.run(MODELS, dev=args.dev)
    print()
    return cmd_check(args)


def cmd_check(_args):
    from dragoman import mt_server
    items = check_items()
    for name, ok, hint in items:
        print(f"  {'✓' if ok else '✗'} {name}" + ("" if ok else f"   ← {hint}"))
    print(f"  {'✓' if mt_server.alive() else '○'} 翻译 server :{mt_server.MT_PORT}" + ("" if mt_server.alive() else "   （未运行；live/file 会自动拉起）"))
    missing = missing_required(items)
    print("\n就绪。" if not missing else f"\n缺 {len(missing)} 项。模型和 llama.cpp 可以用 dragoman setup 下载。")
    return 0 if not missing else 1


def cmd_live(args):
    from dragoman import live_cli
    sys.argv = ["dragoman live", "--direction", args.direction, "--layout", args.layout] \
        + (["--clone-audio", args.clone_audio] if args.clone_audio else []) \
        + (["--clone-text", args.clone_text] if args.clone_text else []) \
        + (["--glossary", args.glossary] if args.glossary else []) \
        + (["--voices", args.voices] if args.voices else []) \
        + (["--source-wav", args.source_wav] if args.source_wav else []) + (["--quiet"] if args.quiet else [])
    live_cli.main()


def cmd_file(args):
    from dragoman import offline_translate
    out = args.out or os.path.splitext(args.audio)[0] + ".interp.wav"
    sys.argv = ["dragoman file", args.audio, "--direction", args.direction, "--out", out, "--layout", args.layout,
                "--max-speed", str(args.max_speed)] \
        + (["--clone-audio", args.clone_audio] if args.clone_audio else []) \
        + (["--clone-text", args.clone_text] if args.clone_text else []) \
        + (["--glossary", args.glossary] if args.glossary else []) + (["--no-srt"] if args.no_srt else [])
    offline_translate.main()


def cmd_serve(args):
    try:
        import websockets  # noqa: F401
    except ImportError:
        sys.exit("dragoman serve 需要 websockets：在仓库根目录 pip install -e .")
    from dragoman.ws_server import serve
    serve(args.host, args.port, args.direction, args.layout, args.clone_audio, args.clone_text, args.glossary,
          args.voices)


def cmd_broadcast(args):
    if args.list_devices:
        import sounddevice as sd
        for i, d in enumerate(sd.query_devices()):
            if d["max_input_channels"] > 0:
                print(f"  {i:2d}  {d['name']}  （{d['max_input_channels']} 声道，{int(d['default_samplerate'])} Hz）")
        return 0
    try:
        import websockets  # noqa: F401
    except ImportError:
        sys.exit("dragoman broadcast 需要 websockets：在仓库根目录 pip install -e .")
    from dragoman.broadcast import serve
    device = args.input_device
    serve(args.host, args.port, args.direction, int(device) if device and device.isdigit() else device,
          args.voices, args.glossary, args.clone_audio, args.clone_text)


def main():
    sys.stdout.reconfigure(line_buffering=True)   # progress must show at once, also through a pipe
    args = build_parser().parse_args()
    return {"check": cmd_check, "setup": cmd_setup, "live": cmd_live, "file": cmd_file, "serve": cmd_serve, "broadcast": cmd_broadcast}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main() or 0)
