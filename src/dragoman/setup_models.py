"""What `dragoman setup` downloads and where it puts it.

Every Hugging Face file is pinned to a commit and carries its size. A download is written to
`<name>.part` and renamed once complete, so a file that exists is whole: a re-run skips it (it
never overwrites a file the user put there) and resumes the parts. HF_ENDPOINT selects a mirror.
"""
import http.client
import os
import shutil
import tarfile
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

from dragoman.config import SMALL
from dragoman.i18n import t

HF = (os.environ.get("HF_ENDPOINT") or "https://huggingface.co").rstrip("/")
SHERPA = "https://github.com/k2-fsa/sherpa-onnx/releases/download"


@dataclass(frozen=True)
class Item:
    key: str
    label: tuple                # (Chinese, English)
    files: list                 # (url, path under the models folder, bytes)
    dev: bool = False           # only needed to regenerate the bundled test recordings
    unpack: str = ""            # the single file is an archive: extract into this folder, then drop it
    provides: tuple = ()        # paths the item yields; defaults to its files
    small: object = None        # True: only for DRAGOMAN_SIZE=small; False: only without it; None: for both
    langs: tuple = ()           # only these languages need it (setup --lang); empty = everyone does
    rename: tuple = ()          # (folder the archive unpacks to, the name it gets), both under `unpack`

    def __post_init__(self):
        if not self.provides:
            object.__setattr__(self, "provides", tuple(rel for _, rel, _ in self.files))


def _hf(repo, rev, dest, files, sub=""):
    return [(f"{HF}/{repo}/resolve/{rev}/{sub}{name}", f"{dest}/{name}", size) for name, size in files]


_QWEN_TTS_SMALL = [("config.json", None), ("generation_config.json", 245), ("merges.txt", 1671839),
                   ("model.safetensors.index.json", None), ("preprocessor_config.json", 127),
                   ("tokenizer_config.json", 7344), ("vocab.json", 2776833),
                   ("speech_tokenizer/config.json", 2336), ("speech_tokenizer/configuration.json", 76),
                   ("speech_tokenizer/model.safetensors", 682293092),
                   ("speech_tokenizer/preprocessor_config.json", 234)]


def _qwen_tts(config, index, weights):
    sizes = {"config.json": config, "model.safetensors.index.json": index}
    return [(n, s or sizes[n]) for n, s in _QWEN_TTS_SMALL] + [("model.safetensors", weights)]


ITEMS = [
    Item("mt", ("翻译 Hy-MT2-30B-A3B（Apache-2.0）", "translation Hy-MT2-30B-A3B (Apache-2.0)"), _hf(
        "tencent/Hy-MT2-30B-A3B-GGUF", "97f607ae45b008a6f46c9c7109bf1ab2dd4c5a43", "mt/hy-mt2-official",
        [("Hy-MT2-30B-A3B-Q4_K_M.gguf", 18236702880)]), small=False),
    Item("mt-small", ("翻译 Hy-MT2-7B（Apache-2.0）", "translation Hy-MT2-7B (Apache-2.0)"), _hf(
        "tencent/Hy-MT2-7B-GGUF", "0924f827befbb4f3db4cea8a07dc74fa94024662", "mt/hy-mt2-official",
        [("Hy-MT2-7B-Q4_K_M.gguf", 4624648896)]), small=True),
    Item("llama", ("llama.cpp b11064（MIT）", "llama.cpp b11064 (MIT)"),
         [("https://github.com/ggml-org/llama.cpp/releases/download/b11064/llama-b11064-bin-macos-arm64.tar.gz",
           "tools/llama-b11064-bin-macos-arm64.tar.gz", 11179723)],
         unpack="tools", provides=("tools/llama-b11064/llama-server",)),
    Item("asr-en", ("英文 ASR Nemotron 560ms（NVIDIA Open Model License）", "English ASR Nemotron 560ms (NVIDIA Open Model License)"), _hf(
        "csukuangfj2/sherpa-onnx-nemotron-speech-streaming-en-0.6b-560ms-2026-04-25",
        "d655d5f6c5e6a01525a0c905e548facbb1feba5e", "asr/nemotron-560ms",
        [("decoder.onnx", 28883664), ("encoder.data", 2436567040), ("encoder.onnx", 42034777),
         ("joiner.onnx", 6894757), ("tokens.txt", 8952)])),
    Item("asr-zh", ("中文 ASR X-ASR 480ms（Apache-2.0）", "Chinese ASR X-ASR 480ms (Apache-2.0)"), _hf(
        "GilgameshWind/X-ASR-zh-en", "689ff18c584d29910da37b6fe904db0c1489c9d1", "asr/x-asr-480ms",
        [("decoder-480ms.onnx", 11309084), ("encoder-480ms.onnx", 592968361), ("joiner-480ms.onnx", 10260467),
         ("tokens.txt", 58806)], sub="deployment/models/chunk-480ms-model/")),
    Item("asr-file", ("离线 ASR Confucius4-R2T2（dragoman file 用；NetEase Youdao Model Use License）",
                      "file ASR Confucius4-R2T2 (for dragoman file; NetEase Youdao Model Use License)"), _hf(
        "mlx-community/Confucius4-R2T2-8bit", "2d6d997c3e09c65a65b1b2576b6b9b7728df8eab", "asr/r2t2-8bit",
        [("LICENSE", 11071), ("MODEL_LICENSE_zh", 7733), ("NOTICE", 847), ("added_tokens.json", 1566),
         ("chat_template.json", 1161), ("config.json", 7188), ("generation_config.json", 142),
         ("merges.txt", 1671853), ("model.safetensors", 2463307541), ("model.safetensors.index.json", 78928),
         ("preprocessor_config.json", 330), ("special_tokens_map.json", 1008), ("tokenizer.json", 11429499),
         ("tokenizer_config.json", 12487), ("vocab.json", 2776833)])),
    Item("tts", ("TTS Qwen3-TTS Base（克隆音色；Apache-2.0）", "TTS Qwen3-TTS Base (voice cloning; Apache-2.0)"), _hf(
        "mlx-community/Qwen3-TTS-12Hz-1.7B-Base-8bit", "e7dd0585652209fa0d7783659aad4e8a324de11c", "tts",
        _qwen_tts(5522, 78070, 2417320525)), small=False),
    Item("tts-small", ("TTS Qwen3-TTS Base 0.6B（克隆音色；Apache-2.0）", "TTS Qwen3-TTS Base 0.6B (voice cloning; Apache-2.0)"), _hf(
        "mlx-community/Qwen3-TTS-12Hz-0.6B-Base-8bit", "50f45ef0047cde7e84c2ef04326acb8ada2436a7", "tts-0.6b",
        _qwen_tts(5522, 77731, 1304461214)), small=True),
    Item("vad", ("VAD silero（MIT）", "VAD silero (MIT)"), [(f"{SHERPA}/asr-models/silero_vad.onnx", "vad/silero_vad.onnx", 643854)]),
    Item("spk", ("说话人模型 CAM++（Apache-2.0）", "speaker model CAM++ (Apache-2.0)"),
         [(f"{SHERPA}/speaker-recongition-models/3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx",
           "spk/campplus_zh_en.onnx", 28281165)]),
    Item("asr-multi", ("多语 ASR Nemotron-3.5 560ms（西班牙语用；OpenMDW-1.1）", "multilingual ASR Nemotron-3.5 560ms (for Spanish; OpenMDW-1.1)"),
         [(f"{SHERPA}/asr-models/sherpa-onnx-nemotron-3.5-asr-streaming-0.6b-560ms-int8-2026-06-11.tar.bz2",
           "asr/nemotron35-560ms.tar.bz2", 475271763)],
         unpack="asr", provides=("asr/nemotron35-560ms/encoder.int8.onnx",), langs=("es",),
         rename=("sherpa-onnx-nemotron-3.5-asr-streaming-0.6b-560ms-int8-2026-06-11", "nemotron35-560ms")),
    Item("tts-cv", ("TTS Qwen3-TTS CustomVoice（只用于重新生成测试录音；Apache-2.0）",
                    "TTS Qwen3-TTS CustomVoice (only to regenerate the test recordings; Apache-2.0)"), _hf(
        "mlx-community/Qwen3-TTS-12Hz-1.7B-CustomVoice-bf16", "52f4770fd9726457eae3d3b6aa92047a25a10776", "tts-cv",
        _qwen_tts(5853, 32458, 3833402589)), dev=True),
]


def select(dev, langs=(), small=SMALL):
    return [it for it in ITEMS if (dev or not it.dev) and it.small in (None, small) and (not it.langs or set(it.langs) & set(langs))]


class Failed(SystemExit):
    """Setup cannot go on. A SystemExit, so the command line still ends with its text; `path` is
    the file it was about, for a front end that shows progress per file."""

    def __init__(self, text, path=""):
        super().__init__(text)
        self.path = path


def _size(path):
    return os.path.getsize(path) if os.path.exists(path) else None


def pending(items, root, exists=os.path.exists):
    """-> [(url, absolute path, bytes)] still to download."""
    out = []
    for it in items:
        if it.unpack and all(exists(os.path.join(root, p)) for p in it.provides):
            continue
        out += [(url, os.path.join(root, rel), size) for url, rel, size in it.files
                if not exists(os.path.join(root, rel))]
    return out


def need(items, root):
    """Bytes still to download: what is missing, less what interrupted downloads already hold."""
    todo = pending(items, root)
    return sum(size for _, _, size in todo) - sum(_size(path + ".part") or 0 for _, path, _ in todo)


def to_unpack(it, root, exists=os.path.exists):
    """An archive item whose contents are not there: also when the archive itself is (a run that was
    interrupted while unpacking used to be reported as done for ever after)."""
    return bool(it.unpack) and not all(exists(os.path.join(root, p)) for p in it.provides)


def fetch(url, path, size, tries=8, log=print, progress=None, retry=None):
    """Download to path, resuming a partial file; the result must be exactly `size` bytes."""
    part = path + ".part"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    for attempt in range(tries):
        have = _size(part) or 0
        if have > size:
            have = 0
        if have < size:
            req = urllib.request.Request(url, headers={"Range": f"bytes={have}-", "User-Agent": "dragoman-setup"})
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    resumed = r.status == 206
                    done, shown, told = (have if resumed else 0), time.monotonic(), time.monotonic()
                    with open(part, "ab" if resumed else "wb") as f:
                        while chunk := r.read(1 << 20):
                            f.write(chunk)
                            done += len(chunk)
                            if progress and time.monotonic() - told > 0.5:
                                told = time.monotonic()
                                progress(done)
                            if time.monotonic() - shown > 30:
                                shown = time.monotonic()
                                log(f"    {done / 1e9:.2f} / {size / 1e9:.2f} GB")
            except (urllib.error.URLError, http.client.HTTPException, OSError) as e:
                log(t(f"    中断（{e}），{attempt + 1}/{tries}，续传", f"    interrupted ({e}), {attempt + 1}/{tries}, resuming"))
                if retry:
                    retry(str(e))
                time.sleep(min(30, 2 ** attempt))
                continue
        if _size(part) == size:
            os.replace(part, path)
            if progress:
                progress(size)
            return
        log(t(f"    大小不符：{_size(part)} ≠ {size}，重下", f"    wrong size: {_size(part)} ≠ {size}, again"))
        os.remove(part)
    raise Failed(t(f"下载失败：{url}\n重跑 dragoman setup 会从断点继续。",
                   f"download failed: {url}\nRun dragoman setup again: it resumes."), path)


def run(root, dev=False, log=print, langs=(), events=None):
    """`events`, if given, is called with one dict per step (see `dragoman setup --json`); paths in
    them are relative to the models folder."""
    say = events or (lambda e: None)
    items = select(dev, langs)
    todo = pending(items, root)
    left = need(items, root)
    os.makedirs(root, exist_ok=True)
    free = shutil.disk_usage(root).free
    log(t(f"模型目录 {root}：还要下载 {len(todo)} 个文件，{left / 1e9:.1f} GB（可用 {free / 1e9:.0f} GB）",
          f"models folder {root}: {len(todo)} files to download, {left / 1e9:.1f} GB ({free / 1e9:.0f} GB free)"))
    if left > free:
        raise Failed(t("磁盘空间不够。用 DRAGOMAN_MODELS 换一个目录。", "Not enough disk space. Set DRAGOMAN_MODELS to another folder."))
    say({"kind": "plan", "files": len(todo), "bytes": sum(size for _, _, size in todo)})
    finished = 0
    for it in items:
        mine = pending([it], root)
        if not mine and not to_unpack(it, root):
            log(f"  ✓ {t(*it.label)}")
            continue
        log(f"  ↓ {t(*it.label)}")
        for url, path, size in mine:
            rel = os.path.relpath(path, root)
            log(f"    {rel} ({size / 1e6:.0f} MB)")
            if events:
                fetch(url, path, size, log=log,
                      progress=lambda done, rel=rel, size=size, base=finished: say(
                          {"kind": "progress", "path": rel, "done": done, "size": size, "total_done": base + done}),
                      retry=lambda reason, rel=rel: say({"kind": "retry", "path": rel, "reason": reason}))
            else:
                fetch(url, path, size, log=log)
            finished += size
        if it.unpack:
            archive = os.path.join(root, it.files[0][1])
            say({"kind": "unpack", "path": it.files[0][1]})
            with tarfile.open(archive) as tar:
                tar.extractall(os.path.join(root, it.unpack), filter="tar")
            os.remove(archive)
            if it.rename:
                os.rename(*(os.path.join(root, it.unpack, name) for name in it.rename))
    say({"kind": "done"})
