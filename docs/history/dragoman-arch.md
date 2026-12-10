# Live Translate 同传系统 —— 架构与选型报告

> **存档说明（2026-12-10 公开发布时加）**：这是 2026-09-10 的第一版架构草案（项目当时叫 Live Translate），写完后没有回改。现状和全部实测数字以 [`TECH-STACK.md`](../TECH-STACK.md) 为准。**其中的模型选型（Zipformer / Qwen3.5 / CustomVoice）、延迟数字和 MLX 线程约束都已被推翻**，只作决策史保留。文中的文件路径是当时的目录结构；"用户""你"指项目作者（这些笔记是作者和 AI 编程助手一起工作时留下的）；提到的 `AGENTS.md`、`SPEC.md`、早期实验笔记（spike）以及 `demo-out/`、`bench-data/`、scratchpad 里的文件没有随仓库发布。

> ⚠ **2026-09-20 勘误**：本文关于「MLX generate 仅主线程/spawn 卡死」「speed 1.25」「EVS / L 实测值」的说法已被 `dragoman/TECH-STACK.md` §勘误 取代；现状以 TECH-STACK 为准。

> 状态：草案 v0.1 · 日期：2026-09-10
> 目标：**中英互译 · 真实同传（逐句跟读式）· 低延迟优先 · 100% 开源 weights · 跑在本机 Mac**
> 基线硬件：MacBook Pro，Apple M3 Max，128 GB 统一内存（已实测确认）
> 参考形态：仿 google-gemini/gemini-live-api-examples 的"浏览器 ↔ 本地服务、双向音频流"体验，但把 Gemini Live 替换为本地开源级联模型。
> 决策已定：语言对中英互译；形态为真实同传非语音对话；本阶段只出架构/选型，不写码。

---

## 0. TL;DR

1. **截至 2026 年，没有"开箱即用且又好又能在 Apple Silicon 跑"的开源单一端到端同传模型。**
   开源 omni 模型（Qwen3-Omni-30B-A3B、MiniCPM-o 4.5、GLM-4-Voice）本质是"语音聊天机器人"，面向全双工对话而非持续口译；其同传质量、流式策略、Apple Silicon 运行时都不成熟。
2. IWSLT 2026 同传赛道的主流工程路线是**可编排的模块化流水线**（streaming ASR → streaming MT → streaming TTS 或 omni 骨干 + 流式 agent），而非单一开箱即用模型；且全链路每段现在都有**开源 + Apple Silicon 现成运行时**。
3. 推荐 v1 走级联，每段选型（**均经 Phase 0 实测或官方核实，见 §11**）：
   - **VAD / 断句**：silero-vad（sherpa-onnx 封装）
   - **流式 ASR**（按源语言方向选）：zh 源用 streaming **Paraformer**(zh-en)、en 源用 streaming **Zipformer**(zh-en)，均 sherpa-onnx int8 ← CPU
   - **翻译 MT**：**Qwen3.5-35B-A3B**（本机已有 Q5_K_M GGUF，MoE，llama.cpp Metal，需关思考）← GPU
   - **TTS**：**Qwen3-TTS-1.7B-CustomVoice**（9 预置音色 + 指令控制 + 原生流式，MLX）← GPU
   - 备用/升级位各列 2 个候选，见第 5 节。
4. 同传质量的大头**不在模型而在切句/提交策略（segment commitment）**。v1 采用"逐句跟读"：以 VAD 停顿 + 长度兜底在句边界提交整句，提交后立即翻译 + 整句合成。**估算**中位延迟 **~1.8–2.8 s**（源句尾后，随句长；端到端待 Phase 1 实测），专业同传通常落后 2–4 s，达标但短句更佳。
5. 常驻内存粗估 < ~30 GB（128 GB 富余）；实际含 KV/工作缓冲/Metal 缓存，以 Phase 1 实测为准。

---

## 1. 目标与非目标

### 目标
- 一段源语言讲话（麦克风/文件）→ 低延迟输出另一语言的译文语音，可顺带显示原文/译文滚动字幕。
- 中英双向：zh→en 与 en→zh，同一时刻一个方向。
- 全部模型 open weights、本地推理、无网络依赖、数据不出机器。
- 架构与 Gemini live examples 同构：本地 WS/HTTP 服务端编排各模型，浏览器仅做录音与播放。

### 非目标（v1 明确不做）
- 不做端到端全双工"语音对话/聊天"（那是 MiniCPM-o 类模型的战场，见 §3 展望）。
- 不做多人多方、说话人分离路由、保留原声同传。
- 不做云端/GPU 集群部署、多用户并发服务（单机单流/双流即可）。
- 不做同传完形修句（sentence repair/重读回改），仅字幕回滚。

---

## 2. 关键判断：为什么级联而不是端到端

| 维度 | 端到端 omni（Qwen3-Omni-30B / MiniCPM-o 4.5） | 流式级联（本方案） |
|---|---|---|
| 翻译质量/可控性 | 非专门为"口译"训练，风格/术语不可控 | MT 段可独立选型/换提示词，术语与指令可控 |
| 同传流式策略 | 无内建 READ/WRITE 提交策略，输出时机难控 | 提交策略在编排层显式实现，可调 |
| Apple Silicon 运行时 | PyTorch/vLLM(CUDA)为主，Mac 流式不成熟 | 各段均有 MLX/ONNX 成熟实现 |
| 故障定位 | 黑盒 | 每段独立日志（对齐 X-Translator 论点） |
| 你的"逐句跟读"需求 | 输出粒度不可控 | 天然按句/按块推进 |

参考佐证：
- X-Translator（2026-07，开源可复现实时 S2ST）：明确采用**模块化级联** ASR/MT/TTS，原因是可定位延迟归属、可替换模块、可控性强。
- IWSLT 2026 同传赛道系统呈两派：CUHKSZ 直接以 **Qwen3-Omni-30B-A3B** 接收音频、经 LoRA 内化 READ/WRITE 策略，再交"轻量流式 agent"执行；其余多为级联。两者共同点是**编排层（提交/读写策略）不可省**——即便单模型骨干也不例外。

结论：**v1 用级联**；端到端 omni 作为 roadmap 展望项，等其在 Mac/MLX 上成熟再评估。

---

## 3. 系统架构（v1）

```
 浏览器/桌面端(可选，仿 Gemini 示例)
   麦克风 ──▶ [AudioContext 48k] ── WS ──▶ ┌──────────────────────────────┐
   扬声器 ◀── 译文 PCM ───── WS ◀─────── │        本地服务 (Python)        │
                                         │  编排器 / SessionController     │
                                         │  ┌──────────────────────────┐  │
  源音频流 48k/16k ─────────────────────▶│  VAD(silero) → 端点检测/兜底  │  │
                                         │  ├─ 流式 ASR (sherpa-onnx) ──┤  │ CPU线程
                                         │  │     部分结果 partial        │  │
                                         │  │   [Commit：句边界提交]      │  │
                                         │  ├─ MT (Hy-MT2 via llama) ────┤  │ GPU/Metal
                                         │  │     流式译文 tokens         │  │
                                         │  ├─ TTS (Qwen3-TTS via MLX) ──┤  │ GPU/ANE
                                         │  │     流式合成 PCM            │  │
                                         │  └──────────────────────────┘  │
                                         └──────────────────────────────┘
```

### 数据与角色分工（Mac 特性）
- 流式 ASR 走 **CPU**（sherpa-onnx/onnxruntime 多线程即可实时），**不占 GPU**；
- MT 与 TTS 走 **GPU/Metal（llama.cpp Metal / MLX）**。128 GB 统一内存下三者可同时常驻；
  一条现场经验佐证此分工：实时字幕场景里 CPU 已被 ASR 吃满，翻译模型应放 GPU 空转的一侧（kuotient/hy-mt2-mlx 说明）。
- 每段独立进程/服务 + 进程间 JSON 流（IPC/本地 HTTP），可单测、可单独换模型。

---

## 4. 同传核心机制：切句与提交策略（v1）

模型本身不决定同传体感，**"何时把已确认的源文本提交给翻译"** 才决定延迟与稳定性。

### v1 —— 句子级"逐句跟读"（采纳）
- ASR 流式 partial 持续刷新，但不触发翻译；**VAD 只给边界信号，ASR 持续接收全部音频**（不滤掉静音，否则 ASR 的静音端点无从工作）。
- 由一个**提交状态机**综合 VAD、ASR 解码进度、文本稳定性与长度，避免两套端点各自提交：
  1. 自然停顿（静音 ≥ ~400–600 ms）→ 进入**候选状态**，确认 ASR 已处理到该边界后才可提交；
  2. 长度兜底：已积攒 ~60–80 中文字符 / 8–12 s，提前找稳定短语提交（应急边界，不能无限拉延迟）；
  3. 显式停顿（可选，由客户端"跟读"模式下按键/停顿信号触发）。
- **提交与重置识别器分离**：commit 只"取走文本"；`input_finished()` 仅在整个输入流真正结束时调用（普通端点不调用后继续喂同一条流，`reset()` 不重置特征提取器）。
- **尾部保留到下一段**：停顿切到词中（如"市场推"）时，把不完整尾部与下一段拼接；**不得丢弃尾词、否定词、数量或连接词**来凑"完整句子"。
- Commit 后：整段文本交 MT → 译文完整后喂 TTS（整句合成基线，流式留 Phase 2 重验）→ 音频按序号播放。
- 中文原文常无空格/标点不可靠：**不以标点为提交依据**，以上述端点 + 长度为准。

### 为什么不是"部分前缀增量重译"（wait-k / LCP 重译，v2 再评估）
- 它能把延迟再压低 ~1–2 s，代价是同一段会被翻译多次、可能吐出前文修正导致**音频回改/重读**，工程与体感复杂度高。
- v1 的"句尾后 ~0.6–1.5 s"已对标专业同传节奏，先把稳定闭环跑通。

### 双向
- zh→en 与 en→zh 是同一管线不同方向参数；一次会话固定一个方向，方向可切换。

---

## 5. 模块选型明细

### 5.1 VAD / 断句
| 项 | 值 |
|---|---|
| 选型 | silero-vad（sherpa-onnx 已内置，ONNX，Apache/MIT） |
| 备选 | webrtc-vad |
| 说明 | 轻量 CPU，逐 30–50 ms 帧出语音/静音，驱动端点检测与提交 |

### 5.2 流式 ASR（源语音 → 源文本 partials）※ 按方向双轨
| 项 | 值 |
|---|---|
| **zh→en 方向首选** | sherpa-onnx streaming **Paraformer** bilingual zh-en（int8） |
| **en→zh 方向首选** | sherpa-onnx streaming **Zipformer** bilingual zh-en 2023-02-20（int8） |
| 理由 | 实测中文 paraformer 明显更准（zipformer 有 同事→同士/方案→方安 错误），英文 zipformer 完美而 paraformer 会重复/漏词（"we we go"）。按源语言方向各取所长 |
| 实时性 | 实测纯解码 0.04–0.05x 音频时长，CPU 常驻即可，不占 GPU |
| partial | zipformer ~0.33s 粒度（en），paraformer ~0.66s 粒度（zh）；首 partial 在开口后 ~0.4–0.8s |
| 提交 | VAD 端点停顿(rule2=0.6s)+长度兜底(rule3)均可触发；停顿后 ~0.6–1.2s commit（spike 测量口径有缺陷，见 §11 证据说明）。**会切到词中（"分配以"）** → Phase 1 提交状态机做尾部保留拼接 |
| 升级位（未实测） | **NVIDIA Nemotron-3.5-ASR-Streaming**（sherpa-onnx 官方 CPU 流式包，自带标点，接入成本低，**Phase 1 优先对照**）；Qwen3-ASR-1.7B（中英/混说最强，流式支持未合并） |
| 备注 | 流式输出无标点、中文无空格 → 提交策略不依赖标点；**VAD+ASR 联动尚未实测**（spike 只用识别器端点规则） |

### 5.3 翻译 MT（源文本句段 → 目标文本，流式）
| 项 | 值 |
|---|---|
| **首选** | **Qwen3.5-35B-A3B**，本机已有 `~/Workspace/models/qwen3.5-35b/Qwen3.5-35B-A3B-Q5_K_M.gguf`（26 GB，MoE 3B 激活），llama.cpp Metal `-ngl 99` |
| 理由 | 实测 TTFT ~0.16–0.18s、整句 0.5–0.9s，译文自然无口译腔；MoE 解码快；零下载直接复用本机已有模型 |
| **必须项** | `chat_template_kwargs: {"enable_thinking": false}`——否则思考模型把 256 token 全烧在 reasoning，永远不出译文 |
| 备选 A | Qwen3.5-27B（本机已有）——质量相近、解码略慢；35B-A3B 更快 |
| ~~Hy-MT2-7B~~ | **Phase 1 不采用**：社区静态 Q4_K_M 量化实测重复崩坏（该"GGUF+运行时+请求配置"组合不可用）。官方另有 bf16 + `apply_chat_template` 与专用 1.25-bit STQ 路径，未被本次测试覆盖——Phase 2 可再评估官方用法 |
| 提示词约束 | 逐句翻译 + 只输出译文不解释 + 保留标点供 TTS 断句 + 术语表注入（后置项） |

### 5.4 TTS（目标文本 → 目标语音）
| 项 | 值 |
|---|---|
| **首选** | **Qwen3-TTS-12Hz-1.7B-CustomVoice**（Apache-2.0；10 语种含中英；**9 个预置高级音色**如 Vivian/Ryan + 指令控制情绪语速 + **原生流式**） |
| 型号用途（官方核实） | **CustomVoice = 预置音色 + 指令控制（固定播报音选它）**；**Base = 3s 语音克隆（需参考音频，非默认音色）**；VoiceDesign = 文本描述设计音色 |
| MLX 运行时 | `mlx-community/Qwen3-TTS-12Hz-1.7B-CustomVoice-bf16`；轻量候选 0.6B-CustomVoice（质量/首音需实测，不能按参数量推定） |
| 实测（Base-8bit 同家族） | 模型加载 3.5s；24kHz mono；**整句合成 RTF≈0.27**；语音正常（RMS 0.07–0.15）。**CustomVoice 需另行实测** |
| **流式状态** | **未定论，需重测**：此前"MLX 无流式"结论无效——spike 用 `generate_audio(stream=True)` 会**自动启动播放器且默认不保存流式音频**（`play = play or stream`），段错误不能归因于模型。Phase 1 用干净方式（直接消费生成器 / `stream=True, save=True`，独立进程主线程）重测 |
| 备选 A | CosyVoice（FunAudioLLM，中文自然度强）——听感 A/B 待做 |
| 备选 B | Chatterbox（350–500M，MIT，23 语种）——要轻量时 |
| 备选 C（极致轻量） | Kokoro-82M（~秒级 RTF）——中文仅基础语音，作对照/占位 |
| 备选 D（质量榜） | BreezeTTS2（3B，50 语种，开源榜首）——Phase 2 评估 |
| 音色策略 | 同传建议固定中性叙述音（如中文 Vivian、英文 Ryan），锁定 speaker + instruct |

### 5.5 编排 / 服务层（Phase 1 拓扑）
| 项 | 值 |
|---|---|
| 语言 | Python（sherpa-onnx / silero-vad / MLX 生态最顺）；MT 经 HTTP 调 llama-server |
| 进程 | ① 音频 I/O + 会话控制（一个事件循环，音频回调只搬预分配缓冲、记录时间，**不阻塞**）② ASR worker（单线程独占流状态；重采样 + VAD + 连续 ASR + 提交状态机）③ llama-server（单并发）④ TTS worker（主线程加载模型，一次合成一段，**不自行开播放器**，返回 PCM+采样率） |
| 启动 | 各模型进程内初始化，用 `spawn` 或独立启动，避免继承已初始化的推理运行时 |
| 任务元数据 | 每段任务至少带：会话代次、片段序号、源音频范围、方向、提交原因、阶段时间、截止时间；播放按序号执行 |
| GPU 调度 | 初始 **MT/TTS 重计算互斥**（同时继续采集/ASR/播放），再受控做重叠实验，不能默认两个 Metal 进程并行更快 |
| 播放/录音 | sounddevice（本地）/ 浏览器 WS（若复刻 Gemini 示例的前端） |
| 对齐/字幕 | 以**样本时钟**记录源边界、commit、MT 完成、PCM 就绪、实际播放时间；输出设备时间戳与源时钟对齐（不能把译文 token 到达当播放时间） |

---

## 6. 延迟预算（M3 Max：单段实测 + 全链路估算）

> 口径：L = 源句最后一个词发出时刻 → 译文第一个语音帧出声。
> **重要**：单段数值为 Phase 0 spike 实测；**L 为管道化估算，未经端到端实测**（端到端指标在 Phase 1 用样本时钟回放基准测量）。此前"实测 L~1.8–2.8s"的表述作废（中间句 commit 延迟测量有缺陷，见 §11 证据说明）。

| 阶段 | 预算 | 实测/估算 | 备注 |
|---|---|---|---|
| 流式 ASR 实时性 | — | 0.04–0.05x（实测） | CPU 常驻，纯解码 12.4s 音频仅 0.5s |
| 句尾停顿判定 + ASR 收尾 | 0.4–0.8 s | ~0.6–1.2 s（实测有缺陷） | rule2=0.6s 停顿 + 提交状态机决策；**VAD+ASR 联动未测** |
| MT prefill + 首 token | 0.1–0.4 s | 0.16–0.18 s（实测） | Qwen3.5-35B-A3B，关思考 |
| MT 整句解码 | 0.3–1.0 s | 0.5–0.9 s（实测） | 短句→长句 |
| TTS 整句合成 | 随句长 | RTF≈0.27（实测，Base-8bit） | 3s 句≈0.8s、5s 句≈1.3s；CustomVoice 待测；流式重测中 |
| **L（源句尾 → 译文出声）** | **≤2 s（中位，目标）** | **~1.8–2.8 s（估算）** | 短句达标；长句需更细切句或流式 TTS。**能否达标靠 Phase 1 实测，不能靠删尾词/漏译凑数** |
| 播放积压 | — | 待测 | RTF 快≠播得快；译文语速 > 源语速时每分钟累积，须监控"待播秒数"并定义超载行为 |

内存：MT 26 GB(GGUF) + TTS ~2.4–4 GB + ASR <0.5 GB + KV/工作缓冲/Metal 缓存 ≈ **粗估 <30 GB**；以 Phase 1 实测为准（128 GB 富余）。

---

## 7. 验收与评测（可执行）

原则：同传质量是"延迟 + 译文质量"的联合目标，必须**可测量**，不靠手工感觉。

- **离线回放基准**：真人中英口语录音（先 5 段×2 方向），按样本时钟实时回放（不是逐块 sleep），16 kHz 分块喂入管线。
- **指标**（每段源句，全部以样本时钟记录）：
  1. commit 延迟：源句尾 → commit 事件；
  2. 全链路 L：源句尾 → **首个译文音频实际播放**（ADC/DAC 时间戳对齐，不能把 token 到达当播放）；
  3. 译文质量：**质量与延迟分开验收**——检查源内容遗漏/重复/否定/数字/单位/专名；ASR 的 CER/WER 与译文人工检查分开；BLEU 仅作参考不作主门槛；
  4. 连续性：双向各 ≥20 min，**待播时长无持续上升趋势**、尾部能排空（3 min 仅作冒烟）；
  5. 稳定性：无死锁、无内存增长、无 underrun、设备断开/方向切换有明确结果。
- **验收门槛（v1 收口）**：L 中位数 ≤ 2 s、p90 ≤ 3 s（整句 TTS 未达标时先比较流式音频或轻量 TTS，**不得靠删尾词/漏译/无限切碎通过**）；连续性达标；故障路径可控。
- 把以上落成一个 `bench.py`，每次模型/参数改动可复跑，杜绝手工复查（同 SPEC.md 工程纪律）。

---

## 8. 分期建议

### Phase 0 —— Spike ✅ 已完成（2026-09-11）
- 三段单测：ASR 实时 0.04–0.05x；MT TTFT 0.16s/整句 0.5–0.9s；TTS 整句 RTF 0.27。
- **注意证据口径**：单段数值可信，全链路 L 是估算；TTS 流式、VAD+ASR 联动、CustomVoice 尚未验证（见 §11）。

### Phase 1 —— 第一条竖切 ✅ v0 回放闭环已通（2026-09-11）
`文件回放 → 音频IO → VAD → 流式 ASR(方向双轨) → 提交状态机(带 uend/尾部) → MT(关思考) → 流式 TTS(主线程) → 扬声器`
- 代码：`dragoman/`（四组件：ASR spawn 进程 / llama-server 子进程 / TTS 主线程 controller / 后台喂流）。
- **实测（合成语音，zh）**：L 中位 **1.57s**（≤2s ✓）、p90 **3.27s**（超 0.27s）、coverage 0.94；en 单段 L=1.92s。
- **已暴露待修**：① MLX generate 仅主线程安全（线程→段错误，spawn→卡死）→ controller 串行，back-to-back 长句 p90 超限；② zh 停顿处仍有词中切句；③ **en 首词丢失**（"Good" 被吃掉）。
- 未做：真实麦克风/扬声器、AEC、播放调度器、尾部拼接、Nemotron 对照。
- DoD 状态：**中位达标、p90 未达标**；质量未被延迟优化牺牲（coverage 报告）。

### Phase 2 —— 质量与体验
- 视 Phase 1 流式重测结果决定：流式 TTS（CustomVoice 原生流式 / llama.cpp GGUF 路径）压首音；
- Hy-MT2 官方 bf16/STQ 路径评估；术语表注入；音色/语速控制；字幕 UI；
- 评估前缀增量重译（wait-k/LCP）压延迟；评估标点插入模型；CosyVoice/Chatterbox 听感 A/B。

### 远期展望（不承诺）
- 若要做全双工"对话式口译"，届时再看 MiniCPM-o 4.5 / Qwen3-Omni 在 Mac/MLX 的流式成熟度——那是不同的架构轴，v1 的 ASR/MT/TTS 模块边界能让整机平滑转型为"omni 的旁路"或直接替换。

---

## 9. 风险登记

| 风险 | 影响 | 缓解 |
|---|---|---|
| **MLX generate 仅主线程安全** | 线程→段错误、spawn→卡死 → TTS 串行，back-to-back 长句 p90 超限 | controller 串行化（现状）；提交粒度更细 / 0.6B-CustomVoice / 播放调度解耦；同传须定义积压行为 |
| **en 首词丢失**（zipformer 吞 "Good"） | 译文开头内容缺失 | 修初帧处理/首词对齐；Nemotron 对照 |
| 停顿切句截断词尾（"市场推"） | 译文句意割裂/丢内容 | 提交状态机**尾部保留到下一段拼接**，不得删尾词；partial 稳定后再提交 |
| ~~流式 zipformer 中英质量不足~~ | ~~同传译文地基不稳~~ | 按方向双轨（zh paraformer / en zipformer）已解决合成语音场景；**真人语音（口音/远场/混说/专名）仍未验证**，Phase 1 补测，Nemotron 对照 |
| **扬声器回灌麦克风** | 系统识别自己的译文→自我翻译循环；双讲更严重 | 文件输入先验证；麦克风先用**有线耳机**隔离；扬声器模式须另验 AEC（Apple Voice Processing）与双讲 |
| **目标语音播放积压** | RTF 快≠播得快；译文比源讲得慢则延迟逐分钟增长 | 所有队列有界；监控"待播秒数"与内容落后；测试适度追赶语速与简洁译法；定义超载行为 |
| TTS 流式与型号 | "无流式"结论已被证无效（spike 测试误触发播放器）；Base/CustomVoice 用途曾写反 | 官方核实已修正：固定播报音用 **CustomVoice**；Phase 1 用干净方式重测流式（stream+save / 直接消费生成器） |
| ~~Hy-MT2-7B 可用性~~ | ~~MT 选型~~ | Phase 1 不采用（社区 Q4 量化实测不可用）；官方 bf16/STQ 路径未被覆盖，Phase 2 再评估 |
| 思考模型烧 token 不出译文 | 翻译卡死 | ✅ 已解决：`enable_thinking:false`（spike 实测 0.16s 出译文） |
| GPU/CPU/热争用 | 单段快但长尾/音频断续 | MT/TTS 初始互斥 + 受控重叠实验；限制在途任务与 ONNX 线程；插电跑至热稳态记录 p90/underrun/swap |
| ASR 生命周期（`input_finished`/`reset` 误用） | 尾部遗漏、重复提交 | 仅真 EOF 才 `input_finished()`；commit 与 reset 分离；覆盖无停顿长句/极短句/EOF 无静音用例 |
| 取消与异常状态失控 | 切方向后旧音频继续播；超时任务占 GPU；重试重复播报 | 会话代次贯穿全阶段；取消覆盖生成/排队/播放；TTS 崩溃隔离，重启禁止旧结果回流 |
| 音频格式（位深/通道/采样率） | 24/32-bit 文件按 int16 误读；立体声平均相消；TTS 24k→播放格式错 | 文件检查编码与位深；有状态重采样（非逐块拼接）；设备切换/蓝牙/睡眠恢复重确认时钟 |
| 证据口径 | 把估算当实测 → 误判达标 | 本报告已改正（§6/§11）；端到端指标以 Phase 1 样本时钟基准为准 |
| 社区 GGUF/MLX 转换与上游漂移 | 行为不一致 | 锁版本（同 SPEC.md 纪律）；模型权重 hash 固定 |

---

## 10. 开放决策 / 下一步
- [x] Phase 0 spike 完成（单段选型确定：ASR 方向双轨 / MT=Qwen3.5-35B-A3B / TTS=Qwen3-TTS-CustomVoice）。
- [x] codex advising 完成并已回写（2026-09-11）：修正 TTS 型号用途、流式未定论、证据口径、提交策略、Phase 1 拓扑与风险。
- [ ] 是否进入 Phase 1 实现（按 §5.5 四进程拓扑 + 文件回放闭环起步）。
- [ ] 输入形态：先文件回放基准，还是直接上麦克风？
- [ ] 是否要"字幕 UI"进 v1（影响是否复刻 Gemini 前端）。

## 11. 证据口径与已知测量缺陷（Phase 0）
- 单段数值可信：ASR 实时性/partial 粒度、MT TTFT 与整句耗时、TTS 整句 RTF（均为 spike 实测）。
- **全链路 L 是估算**（各段耗时求和），非端到端实测；端到端指标留待 Phase 1 样本时钟基准。
- ASR 测量缺陷：① 未跑 Silero（只用识别器端点规则）→ VAD+ASR 联动未验证；② 逐块固定 sleep 使回放时钟略慢于实时；③ 中间句 commit 延迟减的是**整文件末尾**语音时刻 → 仅尾句数值有效。
- MT "cold" 仅是向常驻服务发首请求，不代表冷启动/prefill 代价。
- TTS 流式测试无效：`generate_audio(stream=True)` 自动启动播放器且默认不保存流式音频（`play=play or stream`；`save_streamed=stream and save`），段错误不能归因于模型 → 流式**未定论**，需干净重测。
- Base/CustomVoice 型号用途曾写反，已按官方 README 修正（CustomVoice=预置音色+指令+流式；Base=3s 克隆）。

---

## 附录：主要参考来源
- github.com/google-gemini/gemini-live-api-examples（形态参考）
- X-Translator 论文（2026-07）：开源可复现级联实时 S2ST
- IWSLT 2026 同传赛道：CUHKSZ 系统（Qwen3-Omni-30B-A3B + LoRA 读写策略 + 流式 agent 编排）
- MiniCPM-o 4.5（OpenBMB，2026-04）：omni 全双工现状/定位
- QwenLM/Qwen3-TTS 官方 README（型号用途：CustomVoice=预置音色/Base=克隆/VoiceDesign=描述）
- mlx-audio v0.5.0 generate.py（`play=play or stream`、`save_streamed=stream and save` 的流式行为）
- tencent/Hy-MT2（官方 HF：bf16 + apply_chat_template 路径）与 mradermacher/Hy-MT2-7B-GGUF（Q4_K_M，社区量化不可用）
- kuotient/hy-mt2-mlx（Mac 上"ASR 占 CPU、MT 放 GPU"分工佐证）
- sherpa-onnx 文档与 streaming Zipformer zh-en / streaming Paraformer zh-en / Nemotron streaming 模型页
- sherpa-onnx v1.13.6 online-stream.h（`input_finished()` 生命周期契约）
- Qwen3-ASR（Apache-2.0）与 sherpa-onnx issue #3865（流式支持进行中）
- Qwen3-TTS-GGUF（llama.cpp 流式合成、首音 <300 ms 论述）
- sounddevice（PortAudio 回调实时约束、ADC/DAC 时间戳）、silero-vad 版本分帧说明
- mlx-audio / mlx-speech / speech-swift（Apple Silicon MLX 语音栈）
