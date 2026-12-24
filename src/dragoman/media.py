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
    """Mono AAC in an m4a whose index is at the front (playable while it loads). pcm: an array, or
    an iterable of arrays. `path` may carry
    any suffix (a .part): the container is named, not guessed."""
    import av
    with av.open(path, "w", format="ipod", options={"movflags": "faststart"}) as container:
        stream = container.add_stream("aac", rate=sr, layout="mono")
        cc = stream.codec_context
        cc.bit_rate = bitrate
        fit = av.AudioResampler(format=cc.format, layout="mono", rate=sr, frame_size=cc.frame_size)
        blocks = [pcm[i:i + sr * 10] for i in range(0, len(pcm), sr * 10)] if isinstance(pcm, np.ndarray) else pcm
        at = 0
        for block in blocks:   # an array, or pieces of one (a recording too long to hold)
            block = np.ascontiguousarray(np.clip(block, -1, 1), np.float32)
            if not len(block):
                continue
            frame = av.AudioFrame.from_ndarray(block[None], format="flt", layout="mono")
            frame.sample_rate, frame.pts = sr, at
            at += len(block)
            for f in fit.resample(frame):
                container.mux(stream.encode(f))
        if not at:   # a muxer with no packet writes no file
            frame = av.AudioFrame.from_ndarray(np.zeros((1, sr // 10), np.float32), format="flt", layout="mono")
            frame.sample_rate, frame.pts = sr, 0
            for f in fit.resample(frame):
                container.mux(stream.encode(f))
        for f in fit.resample(None):
            container.mux(stream.encode(f))
        container.mux(stream.encode(None))


MP4_VIDEO = ("h264", "hevc", "mpeg4", "av1", "vp9")   # what an .mp4 may carry; anything else goes into an .mkv, which takes it all
LANGUAGE = {"zh": "zho", "en": "eng"}


def _picture(container):
    for s in container.streams.video:
        if not int(s.disposition) & 0x400:   # not the cover of a song
            return s
    return None


def has_picture(path):
    import av
    try:
        with av.open(path) as container:
            return _picture(container) is not None
    except (av.error.FFmpegError, OSError):
        return False


def export_video(src, stem, audio, sr, subtitles=(), bitrate=96000):
    """The picture of `src`, untouched, with `audio` (mono float32 at `sr`, on the container's clock as
    decode() gives it) as its only sound and `subtitles` ([(language, [(start, end, text)])]) as
    tracks a player can switch on. -> the path written: stem + ".mp4", or ".mkv" for a picture an
    mp4 cannot hold. Nothing is encoded but the sound, so an hour takes seconds."""
    import os
    from fractions import Fraction
    import av
    try:
        inp = av.open(src)
    except (av.error.FFmpegError, OSError) as e:
        raise MediaError("unreadable", str(e)) from e
    with inp:
        v = _picture(inp)
        if v is None:
            raise MediaError("no-picture")
        mp4 = v.codec_context.name in MP4_VIDEO
        path = stem + (".mp4" if mp4 else ".mkv")
        zero = inp.start_time / av.time_base if inp.start_time is not None else 0.0
        shift = int(round(zero / v.time_base))
        try:
            with av.open(path + ".part", "w", format="mp4" if mp4 else "matroska",
                         options={"movflags": "faststart"} if mp4 else {}) as out:
                vs = out.add_stream_from_template(v)
                a = out.add_stream("aac", rate=sr, layout="mono")
                a.codec_context.bit_rate = bitrate
                fit = av.AudioResampler(format=a.codec_context.format, layout="mono", rate=sr, frame_size=a.codec_context.frame_size)
                lines = []
                for language, cues in subtitles:
                    s = out.add_mux_stream("mov_text" if mp4 else "subrip")
                    s.metadata["language"] = LANGUAGE.get(language, "und")
                    lines += [(float(start), float(end), s, text) for start, end, text in cues if text]
                lines.sort(key=lambda line: line[0], reverse=True)
                audio = np.ascontiguousarray(np.clip(audio, -1, 1), np.float32)
                done = 0

                def sound(until):   # everything is written in the order of its time: a player reads the tracks side by side
                    nonlocal done
                    end = len(audio) if until is None else min(len(audio), int(until * sr))
                    while done < end:
                        frame = av.AudioFrame.from_ndarray(audio[None, done:min(end, done + sr)], format="flt", layout="mono")
                        frame.sample_rate, frame.pts = sr, done
                        done += frame.samples
                        for f in fit.resample(frame):
                            out.mux(a.encode(f))

                def text(until):
                    while lines and lines[-1][0] <= until:
                        start, end, s, words = lines.pop()
                        raw = words.encode("utf-8")
                        packet = av.Packet(len(raw).to_bytes(2, "big") + raw if mp4 else raw)
                        packet.stream, packet.time_base = s, Fraction(1, 1000)
                        packet.pts = packet.dts = int(start * 1000)
                        packet.duration = max(1, int((end - start) * 1000))
                        out.mux(packet)

                for packet in inp.demux(v):
                    if packet.dts is None:
                        continue
                    at = float(packet.dts * v.time_base) - zero
                    sound(at)
                    text(at)
                    packet.dts -= shift
                    if packet.pts is not None:
                        packet.pts -= shift
                    packet.stream = vs
                    out.mux(packet)
                sound(None)
                for f in fit.resample(None):
                    out.mux(a.encode(f))
                out.mux(a.encode(None))
                text(float("inf"))
        except (av.error.FFmpegError, ValueError) as e:
            try:
                os.remove(path + ".part")
            except OSError:
                pass
            raise MediaError("unreadable", str(e)) from e
    os.replace(path + ".part", path)
    return path
