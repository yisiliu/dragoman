# Dragoman

[English](README.md)

*Dragoman（通译官）是奥斯曼帝国宫廷和各国驻奥斯曼使馆里的口译官。*

**[听它同传](https://yisiliu.github.io/dragoman/)**：五段真实演讲（其中一段是肯尼迪的登月演讲）各按真实速度同传一遍，译音用讲者本人的克隆音色；每句落后多少、错在哪里都看得到。

在 Apple Silicon 上**完全本地运行**的**同声传译**：中 ↔ 英为主，西班牙语是第一个新增语种（英 ↔ 西、中 ↔ 西，测得少得多，见下）。讲者还在说，译文就用克隆或预置的声音说出来。所有模型都在本机推理，不连任何云服务。

```
音频 → VAD + 流式 ASR → LocalAgreement 策略 → 翻译（Hy-MT2）→ 克隆音色 TTS → 音频
```

## 能做什么

| 命令 | 用途 |
|---|---|
| `dragoman live` | 麦克风进，译音从耳机出 |
| `dragoman file` | 离线处理音频文件：时间轴对齐的译音 + SRT 字幕 |
| `dragoman serve` | WebSocket 服务，每个连接一路同传 |
| `dragoman broadcast` | 会议模式：一路音源一路同传，同一局域网的人用手机打开网页，听译音或原声、看双语字幕 |
| `extension/` | Chrome 扩展，经 `dragoman serve` 同传浏览器标签页里的声音（视频、网页会议） |

可选功能：

- **术语表**（`--glossary terms.tsv`）：固定术语的译法；实时模式下还会让识别偏向这些术语。
- **音色**：按讲者性别配音色、克隆讲者本人，或克隆你提供的参考音。
- **同传进行中**：丢掉还没播出的译音（`dragoman live` 里按回车，或经 WebSocket 发 `CANCEL`），或不重启切换方向。
- **界面语言**：命令行、听众网页、扩展都有中英文，跟随系统（`DRAGOMAN_LANG=zh|en` 指定）。

## 现状

下面的数字都在一台 M3 Max（128 GB）上插电实测。每个数字的样本量和机器状态见 `docs/TECH-STACK.md`。

- **延迟（EVS，从听到到说出）**：仓库自带的测试录音（合成语音）上的中位数。
  - 中→英：约 2.4 秒。
  - 英→中：约 4.2 秒（p90 6.3 秒）。它有意多等一会儿再开口，因为在真实讲座上，等得更短会让译音在分句中间断开。在那段讲座上约 3.9 秒。
  - 作为参照，公开研究里人工同传约 3–4.6 秒。各研究口径不同，按 ±1 秒看。
- **质量**：在 FLEURS 朗读语音上测。
  - 用标准转写整句翻译，LLM 评审打 97–99 分（满分 100）。
  - 完整的流式系统加真实识别，是 75–81 分。
  - 瓶颈在识别（尤其专有名词），不在翻译。
- **还没做到**：
  - **请戴耳机。** 外放的声音被麦克风收进去，系统会把自己的译音再翻一遍。`dragoman live --aec` 是实验性的回声消除，只在仿真里验证过（回声和讲者一样响时，识别错词率 65% → 21%；没有回声时 17%），没有在真实的扬声器和麦克风上试过。
  - 真人讲话的录音测过，但没在真人现场讲话、真麦克风、真扬声器的实时环境里验证过。
  - `dragoman broadcast` 没在手机和真实 Wi-Fi 上试过。`--key` 能挡住没有网址的人，但口令是明文传的，只在可信的网络里用。
  - 西班牙语每个方向只在 30 句朗读语音上量过，它的音色没有人听过。

## 环境要求

- Apple Silicon 的 Mac（用到 MLX），macOS 14 或更新。模型有两套：

  | | 标准 | 小号（`DRAGOMAN_SIZE=small`） |
  |---|---|---|
  | 适合的内存 | 48 GB 以上；32 GB 很紧 | 24 GB；16 GB 很紧 |
  | **同传时占的内存**，英→中 / 中→英 | **26.7 / 26.0 GB** | **12.3 / 11.2 GB** |
  | – 翻译（llama-server） | 18.8 GB，Hy-MT2 30B-A3B Q4 | 5.3 GB，Hy-MT2 7B Q4 |
  | – 语音合成 | 5.1 GB，Qwen3-TTS 1.7B 8-bit | 4.0 GB，Qwen3-TTS 0.6B 8-bit |
  | – 识别，英文 / 中文 | 2.8 / 1.8 GB | 同左 |
  | 要下载的模型 | 27 GB | 12.3 GB |
  | CPU | 约 2 个核 | 约 2 个核 |
  | GPU（M3 Max，40 核），英→中 | 占用约 32% | 占用约 34% |
  | 网络 | 模型下完后不需要 | 不需要 |

  - 数字是 `bench.py` 每个方向跑一次时各进程的峰值，2026-12-31，在 **M3 Max / 128 GB 上量的，这也是唯一量过的机器**（用 `bench/memwatch.py` 可以重测）。"适合的内存"是由此推算的，没在那些机器上试过：系统和浏览器另外还要几 GB。
  - **小号的质量可能略差。** 大模型评审（满分 100）里，它的翻译英→中低 3.5 分（95% 区间 −9.5 到 +2.5），中→英低 4.8 分（−11.8 到 +1.0）；每个方向只有 30 句，还下不了定论。配音和参考音的相似度测下来与大号相当，但还没有人听过。
  - **小号省的是内存，不省 GPU。** 它不比标准那套快，在慢的 GPU 上反而更慢。两套都没在小芯片上量过。仿真里让每次翻译和配音都慢 4 倍（我们对基础款 M 芯片的估计），小号的译文比讲者晚 4.7–5.3 秒，标准的晚 3.4–4.2 秒，而在 M3 Max 上两套都是 2.2–2.9 秒；出声晚 9–11 秒，M3 Max 上是 4–6 秒。也可能根本跟不上：40 核 GPU 的三分之一，比 10 核 GPU 的全部还多。如果你在这样的机器上跑了，欢迎告诉我们 `bench.py` 打印的结果。
  - 每条命令都要带上这个变量，包括 `dragoman setup`：`export DRAGOMAN_SIZE=small`。`install.sh` 装的 App 目前用标准那套。
- Python 3.12。`pip install -e .` 会装好钉了版本的依赖（`pyproject.toml`）和 `dragoman` 命令。
- llama.cpp 的 b11064 版本（旧版本会报 `unknown model architecture: 'hy_v3'`）。`dragoman setup` 会下载它。
- Node.js，只有扩展的测试需要。
- 模型，共 27 GB（小号 12.3 GB），用 `dragoman setup` 下载：
  - 每个文件都从固定的提交下载，中断后重跑会续传，已经存在的文件不会被覆盖。`dragoman setup --list` 只列出还缺什么，不下载。
  - `HF_ENDPOINT=https://hf-mirror.com` 可以换成 Hugging Face 镜像。
  - CustomVoice TTS（4.5 GB）只用来重新生成测试录音，加 `--dev` 才下载。
  - 每个模型的来源、放在哪个目录、许可证，见 `docs/DEVELOPMENT.md` §5。其中 Nemotron 和 Confucius4-R2T2 不是开源许可证（见下面的"许可证"）。
  - 西班牙语要多下一个识别模型（475 MB）：`dragoman setup --lang es`。
  - 放在 `DRAGOMAN_MODELS` 指定的目录；没设时，已有 `~/Workspace/models/dragoman/` 就用它，否则是 `~/Library/Application Support/Dragoman/models`。

## 快速开始

**装好以后不用终端**（新功能，目前只在一台 M3 Max 上测过）。在"终端"里粘贴这一行，只需一次：

```bash
curl -fsSL https://raw.githubusercontent.com/yisiliu/dragoman/main/install.sh | sh
```

它会装好 Dragoman 和它自带的 Python（约 600 MB），并在你个人文件夹的"应用程序"里放一个 Dragoman 图标。双击图标：Chrome 或 Edge 里打开一个页面，第一次会下载模型（27 GB），之后对着麦克风就能实时同传。请戴耳机。在中国大陆，把 `DRAGOMAN_MIRROR=1` 写在 `sh` 前面。详见[使用手册](docs/MANUAL.md)。

**从源码安装**（命令行、基准测试、开发用）：

```bash
git clone https://github.com/yisiliu/dragoman && cd dragoman
python3.12 -m venv .venv && . .venv/bin/activate   # 每开一个新终端都要再激活一次
pip install -e .                                 # 把 dragoman 命令装进这个 venv
dragoman setup                                   # 下载模型和 llama.cpp（27 GB），然后自动跑 check
dragoman check                                   # Python 包、模型、工具：缺什么、该放到哪
dragoman live --direction en                     # 你说英文，耳机里听中文（必须戴耳机）
dragoman file talk.m4a --direction zh            # 中文文件 → 英文译音 + SRT
dragoman broadcast --direction en --list-devices # 再加 --input-device N；终端会打印给听众的网址
```

`--direction` 填的是**源语言**；`en` 是 `en-zh` 的简写，`zh` 是 `zh-en` 的简写。其他语言对写全：`en-es`、`es-en`、`zh-es`、`es-zh`。

### 让编程 agent 代装

上面的步骤都不需要交互输入，可以交给 agent（Claude Code、Codex 之类）去做。可以直接用这段提示词：

> 克隆 https://github.com/yisiliu/dragoman ，按 README 的"快速开始"安装。`dragoman setup` 放到后台跑（要下载 27 GB；中断了就再跑一次，会续传），然后跑 `dragoman check`，把还标着 ✗ 的项修好，直到它输出"就绪"（英文系统上是 "Ready"）。

`dragoman live` 需要人来跑：它要用麦克风，第一次运行时 macOS 会弹出麦克风授权。

## 文档

| 文件 | 内容 |
|---|---|
| `docs/MANUAL.md` | `dragoman` 的使用手册 |
| `docs/DEVELOPMENT.md` | 开发手册：测试、基准、模型、排障 |
| `docs/TECH-STACK.md` | 现状设计和全部实测数字，以它为准 |
| `docs/working-notes/` | 调研笔记（ASR、TTS、同传的业界水平，人工同传能做到什么）和优化过程记录。里面的文件路径是当时的目录结构 |
| `docs/history/` | 早期设计和调研的存档。其中多数结论后来被推翻，以 TECH-STACK.md 为准 |

## 测试

```bash
python -m unittest discover -s tests               # 在仓库根目录；纯逻辑，不需要模型，5 秒内跑完
node --test extension/test/pcm.test.js
```

## 参与贡献

欢迎提 issue 和 pull request，中英文都可以。[`CONTRIBUTING.md`](CONTRIBUTING.md)（英文）讲怎么搭环境、不下载模型能测什么、项目遵守哪些规则。[`ROADMAP.md`](ROADMAP.md)（英文）列出还没做的事：没做过的验证、增加别的语言对要改哪些地方、缺的功能、已知缺陷。

## 许可证

代码以 **GNU 通用公共许可证第 3 版或任何更新版本**（GPL-3.0-or-later）发布，全文见 `LICENSE`。

模型和工具不在本仓库里，各自遵守自己的许可证：

| 许可证 | 组件 |
|---|---|
| Apache-2.0 | Hy-MT2（翻译）、Qwen3-TTS（语音合成）、X-ASR（中文识别）、CAM++ 声纹模型（讲者跟踪用） |
| NVIDIA Open Model License | Nemotron（英文识别） |
| OpenMDW-1.1 | Nemotron-3.5 多语版（西班牙语识别，可选） |
| 网易有道模型使用许可协议，非 OSI 许可 | Confucius4-R2T2（离线识别，只有 `dragoman file` 用） |
| MIT | silero-vad、llama.cpp |
| BSD-3-Clause；它的安装包里带的 FFmpeg 库是 GPL 构建（含 x264、x265） | PyAV（读录音和视频，`dragoman file` 和网页的文件页用） |
| BSD-3-Clause（aiortc、aioice、pylibsrtp），Apache-2.0（cryptography、pyOpenSSL、google-crc32c），MIT（pyee、ifaddr），ISC（dnspython） | aiortc 和它带进来的包：广播听众那一路的 WebRTC |

`bench/fixtures/` 和 `src/dragoman/assets/` 里的音频由 Qwen3-TTS CustomVoice 的预置音色合成（Apache-2.0），音色池那几段合成后又做了变速。没有任何真人录音。

英文测试文本是 [Leiden Declaration on Artificial Intelligence and Mathematics](https://leidendeclaration.ai/)（2026）的前言，版权归其作者。
