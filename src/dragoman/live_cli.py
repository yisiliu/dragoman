#!/usr/bin/env python
"""Live同传 CLI: microphone -> LiveInterpreter -> speaker.

  dragoman live --direction en                       # you speak English, hear Chinese
  dragoman live --direction zh --layout dual         # interpretation on both ears
  dragoman live --direction en --clone-audio ref.wav --clone-text "ref transcript"
  dragoman live --direction en --source-wav talk.wav # test mode: a file instead of the mic
"""
import argparse
import threading
import time

import numpy as np

from dragoman.api import SR_IN, SR_OUT, LiveInterpreter


def main():
    ap = argparse.ArgumentParser(description="实时同传（本地 Mac）")
    ap.add_argument("--direction", choices=["zh", "en"], default="en", help="源语言（en=英→中）")
    ap.add_argument("--layout", choices=["stereo", "dual", "mono"], default="dual",
                    help="stereo = 左原声/右译文；dual = 双声道译文；mono = 单声道译文")
    ap.add_argument("--clone-audio", default=None, help="克隆音色参考音频")
    ap.add_argument("--clone-text", default=None, help="参考音频的逐字稿（同语种时用它做 ICL 克隆；不给则只用说话人向量）")
    ap.add_argument("--glossary", default=None, help="术语表：每行 源语言术语<TAB>译法")
    ap.add_argument("--voices", choices=["pool", "speaker", "fixed"], default=None)
    ap.add_argument("--source-wav", default=None, help="测试模式：用文件代替麦克风")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    def on_text(ev):
        if args.quiet:
            return
        tag = {"partial": "asr", "final": "asr✓", "interp": "译"}[ev["kind"]]
        print(f"    [{tag}] {ev['text']}", flush=True)

    li = LiveInterpreter(args.direction, layout=args.layout, on_text=on_text,
                         clone_audio=args.clone_audio, clone_text=args.clone_text, glossary=args.glossary,
                         voices=args.voices).start()
    import sounddevice as sd

    def play_cb(outdata, frames, time_info, status):
        outdata[:] = li.read(frames)

    out = sd.OutputStream(samplerate=SR_OUT, channels=li.mixer.channels, dtype="float32",
                          callback=play_cb, blocksize=2400)
    out.start()
    stop = threading.Event()
    try:
        if args.source_wav:
            import soundfile as sf
            x, sr = sf.read(args.source_wav, dtype="float32")
            assert sr == SR_IN and x.ndim == 1, "test file must be 16k mono"
            print(f">>> 测试模式：实时速度喂入 {args.source_wav}", flush=True)
            t0 = time.perf_counter()
            for i in range(0, len(x), 1600):
                li.feed(x[i:i + 1600])
                time.sleep(max(0.0, t0 + (i + 1600) / SR_IN - time.perf_counter()))
        else:
            mic = sd.InputStream(samplerate=SR_IN, channels=1, dtype="float32", blocksize=1600,
                                 callback=lambda indata, f, t, s: li.feed(indata[:, 0].copy()))
            mic.start()
            print(">>> 实时同传已启动。请戴上耳机，对着麦克风说话；Ctrl-C 停止。", flush=True)
            stop.wait()
    except KeyboardInterrupt:
        pass
    finally:
        print(">>> 收尾中……", flush=True)
        li.close(drain=True)
        while li.backlog() > 0.05:
            time.sleep(0.1)
        time.sleep(0.3)
        out.stop()
        print(">>> 已停止。", flush=True)


if __name__ == "__main__":
    main()
