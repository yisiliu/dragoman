"""`dragoman live`: microphone -> LiveInterpreter -> loudspeaker. The arguments are parsed by
dragoman/cli.py."""
import sys
import threading
import time

from dragoman.api import SR_IN, SR_OUT, LiveInterpreter
from dragoman.i18n import t
from dragoman.langs import choices


def _keys(li):
    """Lines typed while interpreting: empty = cancel, a direction = switch to it."""
    for line in sys.stdin:
        word = line.strip()
        if not word:
            dropped = li.cancel()
            print(t(f">>> 丢掉了 {dropped:.1f} 秒译音", f">>> dropped {dropped:.1f} s of interpretation"), flush=True)
        elif word in choices():
            print(t(f">>> 切换到 {word}……", f">>> switching to {word}..."), flush=True)
            try:
                li.switch(word)
            except ValueError as e:   # its recognizer is not installed
                print(f">>> {e}", flush=True)
                continue
            print(t(f">>> 现在是 {li.direction} → {li.target}", f">>> now {li.direction} → {li.target}"), flush=True)
        else:
            print(t(f">>> 不认识：{word}（可用：{' '.join(choices())}）", f">>> unknown: {word} (known: {' '.join(choices())})"), flush=True)


def run(args):
    tags = {"partial": "asr", "final": "asr✓", "interp": t("译", "out"), "error": t("错误", "error")}

    rec = None
    if args.record:
        from dragoman.recorder import Recorder
        rec = Recorder(args.record)

    def on_text(ev):
        if rec:
            rec.text(ev)
        if ev["kind"] == "pace":
            if ev["slow"]:
                print(t(">>> 配音跟不上了：这台电脑的显卡被别的程序占着，译音会慢几秒。",
                        ">>> the voice is falling behind: something else is using this computer's GPU, and the interpretation will trail by seconds."), flush=True)
            return
        if args.quiet and ev["kind"] != "error":
            return
        print(f"    [{tags[ev['kind']]}] {ev['text']}", flush=True)

    li = LiveInterpreter(args.direction, layout=args.layout, on_text=on_text,
                         clone_audio=args.clone_audio, clone_text=args.clone_text, glossary=args.glossary,
                         voices=args.voices, clone_lang=args.clone_lang, aec=args.aec).start()
    import sounddevice as sd

    def play_cb(outdata, frames, time_info, status):
        outdata[:] = li.read(frames)
        if rec:
            rec.played(outdata)

    def hear(pcm):
        if rec:
            rec.source(pcm)
        li.feed(pcm)

    out = sd.OutputStream(samplerate=SR_OUT, channels=li.mixer.channels, dtype="float32",
                          callback=play_cb, blocksize=2400)
    out.start()
    stop = threading.Event()
    try:
        if args.source_wav:
            import soundfile as sf
            x, sr = sf.read(args.source_wav, dtype="float32")
            assert sr == SR_IN and x.ndim == 1, "test file must be 16k mono"
            print(t(f">>> 测试模式：实时速度喂入 {args.source_wav}", f">>> test mode: feeding {args.source_wav} at real-time pace"), flush=True)
            t0 = time.perf_counter()
            for i in range(0, len(x), 1600):
                if li.error:
                    break
                hear(x[i:i + 1600])
                time.sleep(max(0.0, t0 + (i + 1600) / SR_IN - time.perf_counter()))
        else:
            mic = sd.InputStream(samplerate=SR_IN, channels=1, dtype="float32", blocksize=1600,
                                 callback=lambda indata, f, t_, s: li.error or hear(indata[:, 0].copy()))
            mic.start()
            print(t(">>> 实时同传已启动。请戴上耳机，对着麦克风说话；Ctrl-C 停止。",
                    ">>> Live interpretation is running. Put on headphones and speak; Ctrl-C stops."), flush=True)
            if sys.stdin.isatty():
                print(t(">>> 回车：丢掉还没播出的译音；输入方向（如 zh-en）再回车：切换方向。",
                        ">>> Enter: drop the interpretation not played yet; a direction (e.g. zh-en) + Enter: switch."),
                      flush=True)
                threading.Thread(target=_keys, args=(li,), daemon=True).start()
            while not li.error:
                stop.wait(0.5)
            mic.stop()
    except KeyboardInterrupt:
        pass
    finally:
        print(t(">>> 收尾中……", ">>> finishing..."), flush=True)
        li.close(drain=True)
        while li.backlog() > 0.05:
            time.sleep(0.1)
        time.sleep(0.3)
        out.stop()
        if rec:
            kept = rec.close()
            print(t(f">>> 录音和文字在 {kept}", f">>> the recording and the text are in {kept}"), flush=True)
        print(t(">>> 已停止。", ">>> stopped."), flush=True)
    return 1 if li.error else 0
