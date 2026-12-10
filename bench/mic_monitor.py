#!/usr/bin/env python
"""Mic loopback test: capture mic -> play to headphones in real time.
If you hear your own voice, the mic works. If silence, the mic input is dead.
"""
import numpy as np
import sounddevice as sd
import queue

q = queue.Queue()

def in_cb(indata, frames, t, status):
    q.put(indata.copy())

def out_cb(outdata, frames, t, status):
    try:
        d = q.get_nowait()
        n = min(len(d), frames)
        outdata[:n, 0] = d[:n, 0]
        if n < frames:
            outdata[n:, 0] = 0
    except queue.Empty:
        outdata.fill(0)

print("开始直通测试：戴上耳机说话，应听到自己的声音。3 秒后结束。")
in_st = sd.InputStream(samplerate=16000, channels=1, dtype="float32", callback=in_cb, blocksize=1600)
out_st = sd.OutputStream(samplerate=16000, channels=1, dtype="float32", callback=out_cb, blocksize=1600)
in_st.start(); out_st.start()
import time; time.sleep(3)
in_st.stop(); out_st.stop()
print("测试结束。")