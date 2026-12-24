"""Reading and writing media with PyAV (FFmpeg's libraries inside a wheel), so that nothing needs
an ffmpeg executable: a person who installed with one pasted line has no Homebrew. The only module
that imports av.

Measured against the ffmpeg executable on the 75 s fixture: atempo at 1.1 and 1.3 is sample-identical;
decoding matches within 16-bit rounding. The resampler's own stereo-to-mono downmix is 3 dB hot
(x sqrt 2, it clips), so decode() keeps the channels and averages them itself.
"""
import numpy as np


class MediaError(Exception):
    """code: "no-audio" (nothing to interpret in the file) or "unreadable"."""

    def __init__(self, code, detail=""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code, self.detail = code, detail


def decode(path, sr=16000, progress=None):
    """The first audio stream of any file FFmpeg reads -> mono float32 at `sr`, with sample 0 at the
    container's start (a broadcast capture's clock may begin hours in): audio that starts later (common in video) is padded, earlier is cut, so
    subtitles and the interpretation line up with the picture. progress(seconds_decoded)."""
    import av
    try:
        container = av.open(path)
    except (av.error.FFmpegError, OSError) as e:
        raise MediaError("unreadable", str(e)) from e
    with container:
        if not container.streams.audio:
            raise MediaError("no-audio")
        stream = container.streams.audio[0]
        cc = stream.codec_context
        # mono and stereo keep their layout and are averaged here (the resampler's own stereo -> mono
        # is 3 dB louder than ffmpeg's); surround goes through its downmix first, which keeps the
        # centre channel, where the speech is, at its level instead of at a sixth of it
        resampler = av.AudioResampler(format="fltp", layout=cc.layout if cc.channels <= 2 else "stereo", rate=sr)
        zero = container.start_time / av.time_base if container.start_time is not None else 0.0
        out, n, first = [], 0, None
        try:
            for packet in container.demux(stream):
                try:
                    frames = packet.decode()
                except av.error.InvalidDataError:   # a damaged stretch: go on, as the ffmpeg program does
                    continue
                for frame in frames:
                    if first is None:
                        first = float(frame.pts * stream.time_base) - zero if frame.pts is not None else 0.0
                    for f in resampler.resample(frame):
                        out.append(f.to_ndarray().mean(axis=0, dtype=np.float32))
                        n += len(out[-1])
                if progress:
                    progress(n / sr)
            for f in resampler.resample(None):
                out.append(f.to_ndarray().mean(axis=0, dtype=np.float32))
        except (av.error.FFmpegError, ValueError) as e:   # ValueError: the stream changed format part-way
            raise MediaError("unreadable", str(e)) from e
    if not out:
        raise MediaError("no-audio")
    x = np.concatenate(out)
    shift = int(round((first or 0.0) * sr))
    if shift > 0:
        x = np.concatenate([np.zeros(shift, np.float32), x])
    elif shift < 0:
        x = x[-shift:]
    return x


def stretch(pcm, sr, speed):
    """Time-stretch (pitch-preserving) with FFmpeg's atempo filter; speed 1.0 is a no-op."""
    if abs(speed - 1.0) < 1e-3:
        return pcm
    import av
    import av.filter
    graph = av.filter.Graph()
    src = graph.add_abuffer(sample_rate=sr, format="flt", layout="mono", time_base=f"1/{sr}")
    tempo = graph.add("atempo", f"{speed:.4f}")
    sink = graph.add("abuffersink")
    src.link_to(tempo)
    tempo.link_to(sink)
    graph.configure()
    frame = av.AudioFrame.from_ndarray(np.ascontiguousarray(pcm, np.float32)[None], format="flt", layout="mono")
    frame.sample_rate, frame.pts = sr, 0
    graph.push(frame)
    graph.push(None)
    out = []
    while True:
        try:
            out.append(sink.pull().to_ndarray()[0])
        except (av.error.EOFError, av.error.BlockingIOError):
            break
    return np.concatenate(out) if out else np.zeros(0, np.float32)


def write_m4a(path, pcm, sr, bitrate=64000):
    """Mono AAC in an m4a whose index is at the front (playable while it loads). `path` may carry
    any suffix (a .part): the container is named, not guessed."""
    import av
    with av.open(path, "w", format="ipod", options={"movflags": "faststart"}) as container:
        stream = container.add_stream("aac", rate=sr, layout="mono")
        cc = stream.codec_context
        cc.bit_rate = bitrate
        fit = av.AudioResampler(format=cc.format, layout="mono", rate=sr, frame_size=cc.frame_size)
        pcm = np.ascontiguousarray(np.clip(pcm, -1, 1), np.float32)
        if not len(pcm):   # a muxer with no packet writes no file
            pcm = np.zeros(sr // 10, np.float32)
        step = sr * 10
        for i in range(0, len(pcm), step):
            frame = av.AudioFrame.from_ndarray(pcm[None, i:i + step], format="flt", layout="mono")
            frame.sample_rate, frame.pts = sr, i
            for f in fit.resample(frame):
                container.mux(stream.encode(f))
        for f in fit.resample(None):
            container.mux(stream.encode(f))
        container.mux(stream.encode(None))
