# Dragoman 开发手册

本机（Apple Silicon）运行的中英同声传译：麦克风进、译文语音出，全部模型本地推理。
**日常使用看 [`MANUAL.md`](MANUAL.md)（`dragoman` 工具的使用手册）**；这份是开发/运维手册：怎么测、怎么调、怎么重建。**现状与全部实测数字**见 [`TECH-STACK.md`](TECH-STACK.md)。

```
麦克风 → VAD + 流式ASR → LocalAgreement 策略 → 翻译(Hy-MT2) → 克隆音色TTS → 扬声器
```

约定：在仓库根目录 `pip install -e ".[bench]"` 之后，`dragoman` 命令在任何目录都能用；下文 `PY` 指装了它的那个 python。**基准脚本（`bench.py`、`simbench.py`、`demo.py` 等）在 `bench/` 目录下执行**，它们的数据（`bench-data/`、`demo-out/`、`fixtures/`）也在那里；单测在仓库根目录执行。

---

## 1. 三十秒上手（命令行工具 `dragoman`，详见 MANUAL.md）

```bash
pip install -e ".[bench]"               # 仓库根目录；装出 dragoman 命令和基准脚本的依赖
PY=python                               # 装了它的那个 python
cd bench

dragoman check                          # 自检
dragoman live --direction en            # 实时：你说英文，它播中文（--direction 填"源语言"）
dragoman file talk.m4a --direction zh   # 离线：文件 → 对齐译文 + SRT

# 离线听效果：生成左声道原声、右声道同传的立体声文件
$PY demo.py fixtures/en_declaration.wav --direction en
afplay demo-out/en_declaration.stereo.wav
```

- **必须戴耳机。** 没有回声消除，外放时系统会翻译自己播出的声音。
- 翻译模型的 server（:8090）没在跑时会自动拉起，首次约 20 秒。
- `Ctrl-C` 停止；它会把已听到的内容说完再退出。
- 不传音色参数时用包里自带的合成参考音（`src/dragoman/assets/`）。

## 2. 用自己的声音

需要一条参考音：**8–15 秒、单人、干净、语速平稳、结尾收在完整的句子上**，外加**逐字稿**（错字会直接影响克隆质量）。

```bash
dragoman live --direction en \
  --clone-audio demo-out/voice/ref_lec_B.wav \
  --clone-text "$(cat demo-out/voice/ref_lec_B.txt)"

$PY demo.py fixtures/en_declaration.wav --direction en --tag myvoice \
  --clone-audio demo-out/voice/ref_lec_B.wav --clone-text "$(cat demo-out/voice/ref_lec_B.txt)"
```

- 参考音与输出**同语种**时，带逐字稿克隆（最像本人）；**跨语种**时系统自动丢掉逐字稿、只用说话人向量（实测跨语种这样稳得多）。想让两个方向都像你，中文、英文各录一条。
- 不给 `--clone-text` 也能用，等同于只用说话人向量。
- **真人声音的文件放在 `bench/demo-out/voice/`**（已被 git 忽略），不要放进 `fixtures/` 或 `assets/`。

从长录音里裁参考音：
```bash
ffmpeg -ss <起点秒> -t <时长秒> -i <录音> -ac 1 -ar 24000 \
  -af "loudnorm=I=-20:TP=-2" -sample_fmt s16 demo-out/voice/my_ref.wav
```
起点、终点要落在停顿上。逐字稿可以先用 ASR 出一份再人工核对。

## 2b. 两个接口

**实时（库）**：`dragoman.api.LiveInterpreter` —— 你喂 16k 单声道 PCM，按你自己的输出时钟读 24k 音频帧。
```python
from dragoman.api import LiveInterpreter
li = LiveInterpreter("en", layout="stereo", on_text=print).start()   # 你说英文，出中文
li.feed(pcm16k_float32)        # 来自麦克风回调、socket、文件……任意块长
frames = li.read(2400)         # [frames, 声道] float32 @24k，在你的播放回调里调
li.close()                     # 把已听到的说完再返回
```
- `layout`：`stereo` = 左声道原声、右声道译文；`dual` = 双声道都是译文；`mono` = 单声道译文。
- `on_text` 收到 `{"kind": "partial"|"final"|"interp", "text", "src"}`，可做字幕。
- 模型由 `src/dragoman/profiles.py` 的 `profile("live", direction)` 决定；传 `profile=` 可按方向换模型。
- `dragoman live`（`src/dragoman/live_cli.py`）就是它加 sounddevice 的薄壳（`--layout` 同上）。

**离线（文件）**：`dragoman file`（`src/dragoman/offline_translate.py`）/ `dragoman.offline.interpret_file`。
```bash
dragoman file talk.m4a --direction zh --out talk.interp.wav [--layout stereo|dual|mono] \
    [--clone-audio me.wav --clone-text "…"] [--max-speed 1.3] [--no-srt]
```
- 任意 FFmpeg 能读的格式，录音或视频（解码、提速、写 m4a 都在 `src/dragoman/media.py`，用 PyAV，不需要 ffmpeg 可执行文件）。输出 wav + 两份 SRT（原文、译文，同一套时间轴）。
- 时间轴：每句译文从原句起点开始；放不下时用 atempo 提速（上限 `--max-speed`），仍放不下才顺延后句，永不重叠。原句按 ASR partial 出现时刻定时，超过 8s 的句子按逗号切、不足 3s 的碎片并回邻句。
- 用 `profile("offline", direction)`：ASR 是 R2T2（GPU，更准），翻译整句带前一句上下文。75s 文件约 1 分钟。流水线拆成了不用模型就能测的几步（`transcribe` / `translate_all` / `synthesize_all` / `place`，`tests/test_offline_stages.py`）。
- `python -m dragoman.filejob <任务文件夹>`（`src/dragoman/filejob.py`）是网页界面用的任务模式，不是给人用的命令：文件夹里要有 `source` 和 `job.json`（`{"name", "direction"}`），stdout 只出 JSON 进度行，结果先写 `.part` 再改名、`meta.json` 最后写，stdin 关闭就退出，不自己起翻译 server。

## 2c. 网页界面和安装脚本

- `dragoman app`（`src/dragoman/webapp.py`）：`127.0.0.1:8780` 上的一个长驻服务，发页面（`web/app.html` + `web/js/`）、`WS /control`（状态和下载进度；命令 install / quit）、`WS /live`（和 `serve` 同一个协议，一次一个会话）、`WS /file`（上传一个要翻译的文件）、`GET /files/<编号>/…`（取结果）、`GET /id`。文件任务的台账在 `src/dragoman/jobs.py`（文件夹、状态、校验，不碰 asyncio），任务文件夹在 `DRAGOMAN_FILES`（默认 `~/Library/Application Support/Dragoman/files`，**测试必须设它**）。实时会话和文件任务共用一个占用标记（`box["busy"]`）。它用自己的翻译 server（8790，`cli.app_env`），模型下载是子进程 `dragoman setup --json`。页面不碰 DOM 的判断在 `web/js/app-logic.js`，单测 `node --test extension/test/*.test.js`；`web/js/` 里另外三个文件是 `extension/` 的副本，`tests/test_web_js.py` 守着两份一致。
- 术语本（`glossaries.py`）：`WS /glossary`（list / get / put / delete，一条消息一个回答；有变化时经 `/control` 的 `glossaries` 告诉所有页面）。存在 `DRAGOMAN_GLOSSARIES`（默认 Application Support 下的 `glossaries/`）；**起服务的测试和脚本都要设它**，和 `DRAGOMAN_FILES` 一样，否则会写进用户自己的文件夹；会改大模型地址的还要设 `DRAGOMAN_SETTINGS`。`{"do": "extract"}`（`termfinder.py`）不需要我们的模型，所以 `tests/test_webapp_server.py` 里用一个假的 OpenAI 兼容服务把它整条测了。带术语的端到端：`python file_e2e.py --wav <wav> --direction en --glossary bench-data/en_acl.terms.tsv`（`--count` 是不带术语、只数同一批词，用来对比）。
- 看页面的各种样子不用起服务后面的模型：`http://127.0.0.1:8780/?demo=setup|installing|failed|main|gone|terms`（`terms` 是术语编辑面板，加 `&pick=1` 是选术语的那一行，`&found=1` 是找到候选之后，`&found=run` 是正在问模型）（`main` 再加 `&live=1` 是同传中）；"电脑里的声音"和实时是同一个视图、同一条 `/live`，只是页面的音源换成 `getDisplayMedia`（`app.html` 的 `start()`，听法在 `app-logic.js` 的 `hearing`）；广播是 `WS /room`（页面送麦克风）加 `src/dragoman/room.py`（只在广播期间存在、只给听众用的监听口；`DRAGOMAN_ROOM_HOST` 可把它绑到别的地址，测试用 127.0.0.1），样子看 `?demo=cast`；文件页是 `?demo=file-empty|file-upload|file-run|file-failed|file-done`。
- `install.sh`（仓库根目录）：测试时用 `DRAGOMAN_HOME`、`DRAGOMAN_APPS`、`DRAGOMAN_ENGINE=file://…/engine.json`、`DRAGOMAN_UV=<本机的 uv>`、`DRAGOMAN_NO_OPEN=1` 把它关在一个临时目录里，例：
  `env -i HOME=<空目录> PATH=/usr/bin:/bin DRAGOMAN_HOME=… DRAGOMAN_APPS=… DRAGOMAN_ENGINE=file://… DRAGOMAN_UV=$(which uv) DRAGOMAN_NO_OPEN=1 sh install.sh`
- 发布引擎 = 往 GitHub Release 的固定标签 `engine` 放三个文件：`uv build --wheel --out-dir <目录>`、`uv pip compile pyproject.toml --generate-hashes --python-version 3.12 -o <目录>/requirements.lock`（不要加 `--python-platform`：它按 macOS 12 解析，而 mlx 的 wheel 要 14 以上）、`engine.json`（`version`、`wheel`、`wheel_sha256`、`lock`、`lock_sha256`）。`uv build` 会在仓库里留下 `build/`（已忽略）。

## 3. 用任意音频做 demo

```bash
$PY demo.py <16k单声道.wav> --direction <源语言 en|zh> [--seconds 60] [--tag 名字]
# 不是 16k 单声道就先转： ffmpeg -i in.m4a -ac 1 -ar 16000 -sample_fmt s16 out.wav
```

**演示网页**（`site/`，GitHub Pages 发布在 <https://yisiliu.github.io/dragoman/>）就是把 `demo.py` 的结果搬到浏览器里：两路声音同步播放，文字和每段译音的出声时刻取自 `demo-out/<名字>.events.jsonl`，没有另外的时间轴。换素材或重跑：对 `demo_site.py` 里 `DEMOS` 的每一项跑一遍 `demo.py`，再

```bash
$PY demo_site.py build     # 写 site/data.js 和 site/audio/
$PY demo_site.py serve     # http://127.0.0.1:8765 （python -m http.server 不支持 Range，音频不能跳转）
```

`site/index.html` 是手写的，界面中英两套文案都在里面。素材只用公有领域或 CC 授权的录音，出处、授权和截取的秒数写在 `site/README.md`；每段只跑一遍，不挑结果。
输出在 `demo-out/`：`*.stereo.wav`（左原声 / 右同传，译文摆在系统实际会出声的时刻）、`*.txt`（每段译文的出声时刻和对应的源音频位置）、`*.events.jsonl`（完整事件日志）。

## 4. 验证与基准

| 要回答的问题 | 命令 | 耗时 |
|---|---|---|
| 逻辑有没有改坏 | `$PY -m unittest discover -s tests`（在仓库根目录）| <1s |
| 端到端（含 TTS）延迟、积压 | `$PY bench.py fixtures/en_declaration.wav --direction en`（zh 用 `fixtures/zh_talk.wav`）| ~2 分钟 |
| 策略的延迟/质量（对标公开数字的 LAAL）| `$PY simbench.py run --direction en --policy la --asr nemotron-560ms --mt-url http://127.0.0.1:8090 --mt-style hymt` | 1–5 分钟 |
| 译文质量评审分 | `$PY judge.py bench-data/runs/<run>.json` | ~4 秒/句，有缓存 |
| 网页界面整条链路通不通 | `caffeinate -d $PY app_e2e.py`（无头 Chrome + 假麦克风放录音，对同一个服务连开 3 个会话；每次要 ≥3 句、≥10 段译音。**屏幕必须亮着**）| ~4 分钟 |
| 音量 / 噪声 / 混响让识别掉多少 | `$PY prebench.py en`（`zh` 同理；`--only pink,reverb` 挑条件，`--pre norm` 先拉电平，`--pre gtcrn` 先过降噪模型（放在 `bench-data/pre/gtcrn/gtcrn_simple.onnx`，来自 k2-fsa/sherpa-onnx 的 `speech-enhancement-models` Release）；浏览器自带处理的三档对比 `caffeinate -d $PY browser_pre.py en`，约 4 分钟；结果在 `bench-data/pre/results.json`）| 每个条件 en ~1 分钟、zh ~20 秒 |
| 网页界面的广播通不通 | `caffeinate -d $PY cast_e2e.py`（起自己的服务，听众口绑在 127.0.0.1；也核对广播留下的记录和断线补字幕；`/room` 按原速送样例，一个听众连 `/listen`，无头 Chrome 里两个真听众页：一个走 WebRTC、一个用 `&ws` 走退路；错口令、页面断开重连、停止后端口关闭）；经真页面：`caffeinate -d $PY app_e2e.py --mode cast` | ~1.5 分钟 |
| 命令行的广播通不通 | `caffeinate -d $PY broadcast_e2e.py`（起 `dragoman broadcast`，按扩展的方式推样例，无头 Chrome 里两个真听众页：WebRTC 和 `?ws` 退路；最后 SIGTERM，看进程和它的子进程都退了） | ~1.5 分钟 |
| 从材料里找术语：各种文件读出来丢不丢、模型抽得怎样 | `$PY extractbench.py prep`（20 场讲话各做成 txt / docx / pptx / PDF，要 pandoc 和 Chrome）→ `read`（不用模型）→ `run --url http://127.0.0.1:8089 --tag <说明> [--form pdf] [--both] [--split held]`（要你自己起一个 OpenAI 兼容的模型） | read 10 秒；run 每个模型 3–6 分钟 |
| 广播带得动多少 WebRTC 听众 | `$PY rtc_scale.py`（真的听众口 + 只会哼的同传器，10 / 50 / 100 / 200 个 aiortc 听众在另外五个进程里；报听众口的 CPU、事件循环最晚醒来多久、每个听众每秒收到几个包） | ~2.5 分钟 |
| 网页界面抓标签页声音通不通 | `caffeinate -d $PY tab_e2e.py`（无头 Chrome 两个标签页，一个放样例、一个是页面；经 CDP 真点"开始"；`--disable-audio-output` 不出声）| ~1.5 分钟 |
| 术语编辑面板里"从材料里找术语"通不通 | `caffeinate -d $PY terms_e2e.py`（真服务 + 无头 Chrome + 脚本自带的假模型，不需要任何模型；12 步，PASS / FAIL）| ~20 秒 |
| 配音或翻译突然慢了一倍：GPU 上还有谁 | `python gpuwho.py 5`（5 秒内各进程用了多少 GPU 时间；不用 sudo，读 `ioreg`）| 5 秒 |
| 网页界面的文件翻译通不通 | `$PY file_e2e.py [--restart]`（起自己的服务，走 `/file` 上传样例 → 等完成 → 取回结果核对句数和时长；`--restart` 在任务中途关掉服务再起，看到"没做完"并重试成功；`--again` 不上传，放一份广播记录进去，走页面的“再译一遍”）| ~2 分钟 / ~3 分钟 |
| 克隆音色稳不稳 | `$PY tts_bench.py --target zh [--ref x.wav --ref-text "…"] [--ref-max-tempo 1.5] [--tempo 1.3]` | ~4 分钟 |
| 术语表有没有用 | `$PY termbench.py prep --set en_acl`（或 `zh_realsi`；数据放 `bench-data/acl6060/`、`bench-data/realsi/`）→ `simbench.py record/run --stem en_acl [--glossary bench-data/en_acl.terms.tsv]` → `$PY termbench.py score --set en_acl --trace … --run …` | 每组 ~5 分钟 |

`simbench.py` 的完整流程（首次或换 ASR 时）：
```bash
$PY simbench.py prep   --direction en -n 30                      # 从 FLEURS 抽样拼成连续流
$PY simbench.py record --direction en -n 30 --asr nemotron-560ms # ASR trace 录一次，比实时快
$PY simbench.py run    --direction en -n 30 --asr nemotron-560ms --policy la \
                       --mt-url http://127.0.0.1:8090 --mt-style hymt --tag 说明 [--set holdback=3]
# --policy: la（产品）/ local（旧的小句切分）/ offline（ASR 终稿整句译）/ oracle（金标准转写整句译 = 翻译上限）
```

读数：
- **LAAL**：译文相对"理想同传"的平均滞后，含翻译耗时。`policy-only` 是把翻译耗时记 0 的版本——**比较两次运行请看 policy-only**，因为本机 GPU 与桌面应用共用，翻译耗时两次运行之间可差 2 倍。
- **评审分**：:8089 上的 Qwen3.5-35B 对照**金标准转写**打 0–100 分，所以 ASR 听错算系统的错。30 句时分辨力约 ±2 分，更细的差异要用 60–100 句。
- **chrF**：只用于内部相对比较。
- 端到端：`L_play` = 句尾到出声；`EVS` = 该段第一个词到出声；`speech lag` = 整条流的语音滞后（切小单元骗不了）；积压斜率 ≤0.05 s/s。
- 插电测。用电池时翻译速度会掉将近一半。

评审器（`judge.py`）要一个在 :8089 上提供 OpenAI 兼容接口的模型，`dragoman setup` **不下载它**。我们用的是 Qwen3.5-35B-A3B 的 Q5_K_M GGUF（26 GB，放哪都行）；换别的模型也能跑，但分数不能和 TECH-STACK 里的比：
```bash
llama-server -m <路径>/Qwen3.5-35B-A3B-Q5_K_M.gguf -ngl 99 -c 4096 \
  --host 127.0.0.1 --port 8089 --temp 0 -t 8
```

**哪些基准只靠 `dragoman setup` 就能跑**：`bench.py`、`demo.py`（用仓库里的两段 fixtures）、`tts_bench.py`。`make_fixtures.py` / `make_voices.py` 还要 `dragoman setup --dev`。其余的要数据，都放在 `bench/bench-data/`（不入 git）。FLEURS 和 ACL 60/60 的音频用 `$PY fetch_data.py fleurs en zh es` / `$PY fetch_data.py acl` 下载（`--list` 看会下什么）；其余的手动准备：

| 脚本 | 要什么 | 从哪来 |
|---|---|---|
| `simbench.py`、`numbench.py`、`spkbench.py` | `fleurs/data/{en_us,cmn_hans_cn}/test.tsv` 和 `fleurs/data/<语种>/audio/test.tar.gz` | HF 数据集 `google/fleurs`，目录结构照搬 |
| `termbench.py --set en_acl` | `acl6060/dev.parquet`、`acl6060/ACL.6060.dev.tagged.en-xx.{en,zh}.txt` | 音频：HF `ymoslem/acl-6060` 的 dev parquet；带术语标注的文本：ACL Anthology 上 ACL 60/60 的发布包 |
| `termbench.py --set zh_realsi` | `realsi/*.wav` + 标注 json | GitHub `byteresearchcla/RealSI` 的 zh2en |
| `judge.py` | :8089 的评审模型 | 见上 |

`simbench.py run` 不会自己启动翻译 server：先把 :8090 拉起来（跑过 `dragoman live` / `dragoman file` 后它会常驻，或 `python -c "from dragoman import mt_server; mt_server.ensure()"`）。`mic_monitor.py` 不是基准：它一运行就把麦克风的声音放到输出设备 3 秒，用来确认麦克风是活的（戴耳机）。

## 5. 模型清单（换机器时照此重建）

`dragoman setup` 按这张表下载（清单在 `src/dragoman/setup_models.py`：每个 HF 文件钉在一个提交上并带大小；加 `--dev` 才下预置音色 TTS；"回退 / A/B"那一行不下）。放在 `DRAGOMAN_MODELS` 指定的目录；没设时，已有 `~/Workspace/models/dragoman/` 就用它，否则是 `~/Library/Application Support/Dragoman/models`（`config.models_dir()`）。模型不随本仓库分发，各自遵守自己的许可证（2026-12-10 按模型卡核对）。

| 用途 | 放在 | 来源 | 许可证 |
|---|---|---|---|
| 翻译 | `mt/hy-mt2-official/Hy-MT2-30B-A3B-Q4_K_M.gguf`（17G）| HF `tencent/Hy-MT2-30B-A3B-GGUF` | Apache-2.0 |
| 翻译，小号（`DRAGOMAN_SIZE=small`）| `mt/hy-mt2-official/Hy-MT2-7B-Q4_K_M.gguf`（4.6 GB）| HF `tencent/Hy-MT2-7B-GGUF` | Apache-2.0 |
| llama.cpp（≥ b11064，brew 的 b8230 加载不了 30B）| `tools/llama-b11064/` | github.com/ggml-org/llama.cpp releases，`llama-b11064-bin-macos-arm64.tar.gz` | MIT |
| 英文 ASR | `asr/nemotron-560ms/`（fp32）| HF `csukuangfj2/sherpa-onnx-nemotron-speech-streaming-en-0.6b-560ms-2026-04-25` | NVIDIA Open Model License（上游 `nvidia/nemotron-speech-streaming-en-0.6b`；导出版本身没写许可证） |
| 中文 ASR | `asr/x-asr-480ms/` | HF `GilgameshWind/X-ASR-zh-en` 的 `deployment/models/chunk-480ms-model/` | Apache-2.0（2026-12-11 核对：模型卡写明"This model"为 Apache-2.0；HF 仓库里没有单独的 LICENSE 文件）|
| TTS（克隆）| `tts/` | HF `mlx-community/Qwen3-TTS-12Hz-1.7B-Base-8bit` | Apache-2.0 |
| TTS（克隆），小号 | `tts-0.6b/` | HF `mlx-community/Qwen3-TTS-12Hz-0.6B-Base-8bit` | Apache-2.0 |
| TTS（预置音色，只用于生成 fixtures）| `tts-cv/` | HF `mlx-community/Qwen3-TTS-12Hz-1.7B-CustomVoice-bf16` | Apache-2.0 |
| VAD | `vad/silero_vad.onnx` | sherpa-onnx releases | MIT（silero-vad） |
| 声纹（讲者跟踪：默认的音色池模式要用；另有 `tts_bench.py`）| `spk/campplus_zh_en.onnx` | sherpa-onnx releases `speaker-recongition-models` 的 `3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx`（3D-Speaker 的 CAM++）| Apache-2.0（2026-12-11 按 ModelScope 模型卡和 3D-Speaker 仓库核对）|
| 西班牙语 ASR（可选，`dragoman setup --lang es`）| `asr/nemotron35-560ms/`（只有 int8）| sherpa-onnx releases `asr-models` 的 `sherpa-onnx-nemotron-3.5-asr-streaming-0.6b-560ms-int8-2026-06-11.tar.bz2`（475 MB）| OpenMDW-1.1 |
| 可选 ASR（更准，但要独占 GPU）| `asr/r2t2-8bit/` | HF `mlx-community/Confucius4-R2T2-8bit`；启用：`DRAGOMAN_ASR_DIR=$MODELS/asr/r2t2-8bit`，见 TECH-STACK；`dragoman file` 用它 | NetEase Youdao Model Use License Agreement（非 OSI 许可，按模型目录里的 LICENSE）|
| 回退 / A/B | `mt/.../HY-MT2-7B-Q6_K.gguf`、`asr/nemotron`（1120ms）、流式 Paraformer | 见 TECH-STACK | — |

HF 大文件下载经常断：`dragoman setup` 自己带 Range 续传和重试；手动下载用 `HF_HUB_DISABLE_XET=1` 加重试循环（`hf_hub_download` / `snapshot_download` 会续传）。
Python 环境：3.12，版本钉在 `pyproject.toml`（sherpa-onnx 2.0.3、mlx-audio 0.6.9、websockets 17.2 等）。测试用标准库 `unittest`，环境里没有 pytest。

## 6. 调参入口

都在 `src/dragoman/config.py`：
- `MT_MODEL`：换翻译模型。7B 慢一点、质量略低；1.8B 最快但会对没说完的句子编造内容，不要用。
- `BY_SOURCE` / `BY_TARGET`（按听的语言 / 说的语言分开，`by_direction()` 合成一个方向的参数）：`holdback`（每次假设末尾扣掉几个 token 不参与一致性比较，越大越稳越慢）、`idle_sec`（静默多久就把剩下的说完）、`speak_units`（一个合成单元的最小/最大长度；调大音色更稳、延迟更高）、`speak_eager`（(单元数, 秒)：待播音频不足这么多秒时，攒够这么多单元就先说，不等标点；`0,0` 关闭）。
- `PRODUCT["decision"]`：`la` 是产品策略。`local` / `mt` 是旧策略，只为 A/B 保留，走 :8089 的 Qwen。
- 换英文 ASR 的分块：把 `config.py` 的 `LIVE_ASR["en"]` 指向 `nemotron-160ms`（快约 0.3–0.9s、译文更差）或 `nemotron`（1120ms），或启动时设 `DRAGOMAN_ASR_DIR`（`dragoman live / serve / broadcast` 和 `bench.py` 都认；2026-12-10 之前实时命令只套用了调参、没换模型）。
- 临时换任何 ASR 做端到端 A/B：`DRAGOMAN_ASR_DIR=<模型目录> $PY bench.py ...`；R2T2 的专属参数在 `config.ASR_TUNING`。

改完任何参数，用 §4 的基准量化前后差异再决定留不留。

## 6b. 添加一种语言

西班牙语是照这个清单加的（2026-12-11），每一步对应一处代码：

1. **`src/dragoman/langs.py`**：在 `LANGS` 里加一行 `Lang(代码, 翻译模型认的英文语言名, spaced=词之间有没有空格, tts=Qwen3-TTS 的语言名)`，在 `PAIRS` 里加要支持的语言对。`tests/test_langs.py` 会检查表是自洽的。
2. **识别模型**：`config.LIVE_ASR[代码]` 指向一个 sherpa-onnx 能流式加载、**自带标点**的模型（策略靠句末标点收句）。Nemotron-3.5 多语模型（`asr/nemotron35-560ms`）已经覆盖 de / fr / ja / ko 等，新语种多半只要把它登记进来；`asr_worker.BACKENDS[代码]` 选加载方式，语种通过 `stream.set_option("language", 代码)` 传给模型。同时在 `setup_models.py` 给下载项的 `langs` 加上这个代码。
3. **翻译**：Hy-MT2 支持的语言直接可用（提示词里用的就是 `Lang.name`）。先用 `simbench.py run --policy oracle` 看金标准转写下的 chrF，确认模型真的会这个语种。
4. **策略参数**：`config.BY_SOURCE[代码]`（听这个语言时：holdback、收句）和 `config.BY_TARGET[代码]`（说这个语言时：一个播报单元多长、语速上限）。从最像的已有语言抄起（带空格的抄英文，不带的抄中文），再用 simbench 调。
5. **声音**：`bench/make_fixtures.py --ref 代码` 生成默认参考音，`bench/make_voices.py --lang 代码` 生成音色池的四条参考音并量出它们的语速（写进 `assets/voices/pace.json`）。两个脚本都会用识别模型**回听**生成的音频，念得不对就重来——预设音色念新语种时会偶尔出一段噪声（西语的 ryan 重试了 3 次）。`voices.TALKING_PACE[代码]` 是这个语种的正常语速（token/秒），从 FLEURS 量。
6. **虚拟 TTS 的标定**：`playback.VirtualTts.CAL[代码]`（simbench 的语音级延迟靠它），用 `bench.py` 的一次真实运行来对。
7. **量**：`fetch_data.py fleurs 代码` → `simbench.py prep / record / run`（两个方向）→ `bench.py`（积压门必须 PASS）→ 有评审模型的话 `judge.py`。数字写进 TECH-STACK。
8. **界面**：`extension/popup.html` 的方向列表；MANUAL。

没做、要记在已知局限里的：热词在新语种上是否有效、讲者性别阈值（165 Hz 是在中英上定的）、真人听感。

## 7. 故障排查

| 现象 | 原因 / 处理 |
|---|---|
| 启动后一直 `⚠ 麦克风近乎静音` | 系统设置 → 声音 → 输入，检查设备和音量；仍不行 `sudo killall coreaudiod` |
| 系统在翻译它自己说的话 | 没戴耳机。`--aec` 是实验性的回声消除（`src/dragoman/aec.py`，只在仿真里验证过）|
| `port 8090 is taken by a server running …` | 8090 上是别的模型。`mt_server.ensure` 不再默默复用它；停掉它或设 `DRAGOMAN_MT_PORT` |
| `app_e2e.py` 每次都是 0 句、`microphone: 0 chunks` | 屏幕睡着了：macOS 在 DarkWake 下不跑任何音频流，页面的音频时钟不走（2026-12-19 实测：浏览器外直接开输入/输出流 2 秒也是 0 帧）。唤醒后用 `caffeinate -d` 跑 |
| 网页点"开始"被拒，说已有会话 | 另一个标签页正在同传；`dragoman app` 一次只开一个会话 |
| `llama-server did not start` | 看 `/tmp/dragoman-mt.log`（换了端口则是 `/tmp/dragoman-mt-<端口>.log`）。`unknown model architecture: 'hy_v3'` = 用到了旧版 llama.cpp，确认 `tools/llama-b11064/` 在 |
| 译文每个短语说两遍 | llama-server 版本行为差异（新版会回显预填前缀）。`mt_client.join_prefill` 已兼容；若复现，先看是否换了 llama.cpp 版本 |
| 延迟数字突然差很多 | 在用电池，或 GPU 被别的应用占着。看 `policy-only`，插电重跑 |
| 音色越说越不像 | 检查 `tts_context_chain` 是否被打开了（应为 False）|
| 英文输出音色忽像忽不像 | 参考音是中文（跨语种）。确认走的是说话人向量模式，或补一条英文参考音 |
| 某个词总是听错（人名、术语）| 写进术语表（`--glossary terms.tsv`，每行 `源语言术语<TAB>译法`，见 MANUAL §1）。R2T2（可选 ASR）原生支持热词但尚未接线 |
| 热词误触发（没说的术语被听出来）| 术语表里有日常词，删掉；或用 `DRAGOMAN_ASR_HOTWORDS_SCORE` 调低强度（默认 1.5）|
| 用 R2T2 时译文越来越慢、落后几十秒 | GPU 被别的应用占了（视频、浏览器）。R2T2 是 GPU 上的 LLM，与 MT/TTS 争抢；关掉占 GPU 的应用，或退回默认的 CPU ASR |
| `bench.py` 长时间无输出 | 查 `ps`：应有两个 spawn 子进程（ASR、TTS）。ASR 子进程死掉现在会直接报错，若仍挂着请报告 |
| 终端被 sherpa 的 `Creating a resampler` 刷屏 | 无害；`2>/dev/null` 或 grep 过滤 |
| 进程退出时卡住 | 不应再发生（已修）。若复现：子进程没退，`pkill -f multiprocessing.spawn` |

## 8. 目录

```
pyproject.toml      依赖（钉版本）和 dragoman 命令的入口
src/dragoman/       安装出去的包
  cli.py            统一命令行工具（live / file / serve / broadcast / setup / check / stop）
  live_cli.py       实时入口（LiveInterpreter 薄壳）   offline_translate.py  离线：文件 → 对齐译文 + SRT
  setup_models.py   `dragoman setup` 的下载清单        ws_server.py    WebSocket 服务（`dragoman serve`）
  broadcast.py + web/listen.html   会议广播（`dragoman broadcast`）与听众网页；web/host.html 是主持人页面
  assets/           默认参考音 ref_{zh,en,es} 和音色池 voices/（合成音，随包分发）
  config.py         产品配置（唯一来源）     profiles.py     live / offline × 方向 → 模型与策略
  api.py            LiveInterpreter（实时库接口）   mixer.py   输出混音（stereo/dual/mono）
  offline.py        离线管线                 align.py        离线时间轴：句时、调度、SRT
  mt_server.py      按需启动翻译 server
  asr_worker.py     VAD + 流式 ASR           mt_client.py    翻译请求与提示词
  la_policy.py      LocalAgreement / 切分 / 会话   tts_worker.py   TTS（进程内 / 独立进程）
  aec.py            回声消除（实验）         i18n.py / langs.py   界面语言；语言与语言对
  controller.py     旧的小句策略（simbench 的对照组）   stable_prefix.py   ASR 稳定前缀
  r2t2_asr.py / r2t2_llama.py   可选的 R2T2 识别（后者是没采用的 llama.cpp 实验，按目录名才会加载）
tests/              单测（纯逻辑，不需要模型）
extension/          Chrome 扩展（标签页声音 → `dragoman serve`）
bench/              基准和制作脚本，不随包安装
  bench.py          端到端基准（含TTS） simbench.py    策略基准（FLEURS，trace 回放）
  memwatch.py       一次运行里各进程占多少内存和 CPU   gpuwho.py   GPU 上有谁
  judge.py          LLM 评审            tts_bench.py   克隆音色稳定性
  numbench.py / termbench.py / spkbench.py   数字、术语表、讲者跟踪
  aecbench.py       回声消除对识别的价值（仿真）   fetch_data.py   下载 FLEURS / ACL 60/60
  pipeline.py       文件回放管线（bench.py、demo.py 用）   playback.py / metrics.py / latency.py   播放时钟、指标
  t3po_policy.py / legacy_live.py   没采用的策略实验、旧的麦克风回环：只作记录
  demo_site.py      演示网页的数据和本地预览（site/）
  demo.py           立体声 demo         make_fixtures.py / make_voices.py   重新生成合成语音
  fixtures/         合成语音样例（en_declaration、zh_talk）
  bench-data/       FLEURS、trace、运行结果、评审缓存（不入 git）
  demo-out/         demo 输出、真人参考音（不入 git）
docs/               MANUAL（使用）、DEVELOPMENT（本文）、TECH-STACK（现状与数字）、working-notes/、history/
CONTRIBUTING.md     怎么参与（英文）          ROADMAP.md     没做的事和已知缺陷（英文）
```

## 9. 已知局限

- EVS 中位（fixtures，合成语音）：zh→en 约 2.4s；en→zh 约 4.2s、p90 6.3s（这个方向的 EVS 门限 2026-12-11 放宽到 5.0 / 7.0，其余方向 4.0 / 5.0）——2026-12-09 为了在真实讲座上不在分句中间断开，有意多等再开口（同一讲座上约 3.9s）。公开研究里人工同传约 3–4.6s（各研究口径不同，±1s）。
- 质量主要受 ASR 限制：同一个翻译模型喂金标准转写是 97–99 分，喂实际 ASR 是 75–81 分；专名是大头。
- 只在朗读语音（FLEURS）和合成语音上测过。口音、远场、多人、真实会议没测。
- 真麦克风 + 真扬声器路径只做过"假扬声器"冒烟。
- 回声消除只在仿真里验证过（`aecbench.py`）；打断/取消、切换方向只有单测和假时钟冒烟，没有人对着麦克风试过。
- 西班牙语只有 30 句 FLEURS 的延迟和 chrF，没有评审分。
