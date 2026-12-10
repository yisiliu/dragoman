# 流式 ASR 现状调研（en / zh，Apple Silicon 本地）— 2026-12-07

> **存档说明（2026-12-10 公开发布时加）**：这是 2026-12-07 的网页调研笔记，写完后没有回改。现状和全部实测数字以 [`TECH-STACK.md`](../TECH-STACK.md) 为准。其中的建议哪些实测过、结果如何，见 TECH-STACK §2026-12 复测。文中的文件路径是当时的目录结构；"用户""你"指项目作者（这些笔记是作者和 AI 编程助手一起工作时留下的）；提到的 `AGENTS.md`、`SPEC.md`、早期实验笔记（spike）以及 `demo-out/`、`bench-data/`、scratchpad 里的文件没有随仓库发布。

> 只做了网络调研，没有下载模型、没有装任何东西、没有跑任何基准。下面所有数字都是**别人发布的**，口径各不相同，不能直接和我们 `TECH-STACK.md` 里的 FLEURS 30 句（未做数字归一）比大小，只能用来排序和决定"先测谁"。
>
> 出处标记：**[原文]** = 我直接读了原始 README / model card / GitHub API 的原文；**[摘要]** = 经抓取工具的小模型摘要转述，数字可能有转录误差，采用前要回原文核对；**(unverified)** = 没能在一手来源核实。

## 0. 一句话结论

1. 我们的短板是专名，而**最便宜的杠杆已经出现在我们现有的运行时里**：sherpa-onnx 2.0.0（2026-10-23）给流式 NeMo transducer（也就是 Nemotron）加了 `modified_beam_search` + 热词；X-ASR 是 Zipformer transducer，热词本来就支持。不换模型、不碰 GPU。
2. 质量上限最高的仍是 **Confucius4-R2T2**，而当初否决它的唯一理由（抢 GPU）现在有了解法：`ane-speech`（2026-11，MIT 运行时 + Python API）把它整个放到神经引擎上。但它要求带 Core AI 的 macOS（model card 写 macOS 27+），本机是 26.3.1。
3. 没有发现能在 CPU/ANE 上跑、同时在中文上明显超过 X-ASR 的新流式模型。新出的强模型（Voxtral Realtime 系、VibeVoice-ASR-Streaming、X2Streaming）全是 1.5B–4B 的 GPU LLM，重蹈 R2T2 的覆辙。

## 1. 候选排名表

| # | 模型 / 方案 | 日期 | 许可 | 规模 | Apple Silicon 运行方式 | 流式延迟设置 | en 精度（数据集） | zh 精度（数据集） | 热词 | 来源 |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | **现有模型 + sherpa-onnx ≥2.0 热词**（Nemotron-en / X-ASR） | sherpa-onnx v2.0.0 2026-10-23，最新 v2.0.3 2026-11-22 | Apache-2.0（运行时） | 不变 | CPU，ONNX（现状） | 不变（560 / 480ms） | 模型不变；PR 自测：Nemotron 3.5 1120ms int8，120s 布道录音，greedy 23.16% → beam=4 22.11%（对 whisper-large 伪参考，单片段） | 无公开数字 | **有**：context graph 浅融合，`hotwords_file` + 每流热词；要求 `modified_beam_search` | [releases](https://github.com/k2-fsa/sherpa-onnx/releases) · [PR #3895](https://github.com/k2-fsa/sherpa-onnx/pull/3895) · [热词文档](https://k2-fsa.github.io/sherpa/onnx/hotwords/index.html) |
| 2 | **Confucius4-R2T2 on ANE**（`ane-speech`） | 权重 2026-09-10；ANE 版 2026-11-12；论文 arXiv 2611.06043 | 权重：有道自有许可；运行时 MIT | 1.7B LLM | **神经引擎**（Core AI，全部层在 ANE）；Swift 运行时 + `pip install ane-speech` Python API；要求"带 Core AI 的 macOS"（card 写 macOS 27+） | 80ms–2s 分块；card 示例 480ms；只追加 | 160ms U=1（官方，流式）：LS-clean 1.91 / LS-other 4.12 / Earnings22 7.61 / AMI 10.07 / TED 2.46 | 160ms U=1：Wenet-net 5.75 / Wenet-meeting 6.74 / SPEECHIO-06 7.19 | **有**：提示词式（`context` 放进 system prompt）；ane-speech CLI 有 `--context`；**没有公开的热词增益数字** | [HF card](https://huggingface.co/netease-youdao/Confucius4-R2T2) · [ANE 版](https://huggingface.co/appautomaton/confucius4-r2t2-fp16-ane) · [ane-speech](https://github.com/appautomaton/ane-speech) |
| 3 | **Parakeet-unified-en-0.6b**（流式导出） | 2026-04-07；sherpa-onnx 修复 2026-11-19 (v2.0.2) | NVIDIA Open Model License | 0.6B | CPU，ONNX via sherpa-onnx ≥2.0.2；也有 FluidAudio CoreML（仅 Swift） | 延迟 = 分块 + 右文；0.16–2.08s；**缓冲式**（每步重算 5.6s 左文） | Open ASR 8 集平均（流式）：0.56s **6.52** / 1.12s 6.29 / 离线 5.91；同表 Nemotron-en：7.09 / 6.92 | 无（仅英文） | NeMo 里有（GPU-PB 每流 boosting）；sherpa-onnx 的 unified 路径是否支持热词 **未核实** | [HF card](https://huggingface.co/nvidia/parakeet-unified-en-0.6b) · [PR #4133](https://github.com/k2-fsa/sherpa-onnx/pull/4133) |
| 4 | nemotron-labs-unified-asr-0.6b | card 写 2026-10-27 | OpenMDW-1.1 | 0.6B | 同上（缓冲式）；FluidAudio 有 CoreML | 0.16 / 0.32 / 0.56 / 1.12s | 英文 7 个清洗集平均：0.56s **5.68** / 1.12s 5.41（Nemotron 3.5：7.58 / 7.26）；en 按 FLEURS+MCV+MLS 平均 0.56s 8.11 | **无**（25 种欧洲语言） | 同上 | [HF card](https://huggingface.co/nvidia/nemotron-labs-unified-asr-0.6b) |
| 5 | Moonshine Streaming medium（en）/ tiny-zh | en 2026-01；zh 2026-08-24 | MIT | 245M / 27M | CPU（自家 ONNX `.ort` 运行时；sherpa-onnx 支持 Moonshine v2） | 编码器 ~80ms 前瞻；自回归解码器 | Open ASR 平均：medium **6.65**，small 7.84（card 未写延迟设置） | tiny-zh：FLEURS CER 12.78、WenetSpeech-net 19.77（400 句抽样） | 无 | [medium](https://huggingface.co/moonshine-ai/moonshine-streaming-medium) · [tiny-zh](https://huggingface.co/moonshine-ai/moonshine-streaming-tiny-zh) |
| 6 | VibeVoice-ASR-Streaming 1.5B / 7B | 2026-09-02 | MIT | 1.5B / 7B LLM | 官方只给 CUDA 容器 / vLLM；Mac 运行时 **未找到** | 固定分块 + 少量前瞻（值写在 checkpoint 配置里，文档未给） | 论文摘要只说 7B 平均最低，无数字 | 支持中文，无数字 | **有**：`--context_info` 提示词式，流式可用 | [HF card](https://huggingface.co/microsoft/VibeVoice-ASR-Streaming-1.5B) · [文档](https://github.com/microsoft/VibeVoice/blob/main/docs/vibevoice-asr-streaming.md) |
| 7 | Voxtral Mini 4B Realtime 2602 | 2026-01/02 | Apache-2.0 | 4.4B | MLX（社区）/ voxtral.c Metal —— GPU | 80ms–2.4s，推荐 480ms | FLEURS en WER：240ms 5.91 / 480ms **4.90** / 960ms 4.34 | FLEURS zh CER：480ms 10.45 / 960ms 8.99；但第三方（R2T2 card）测真实中文：Wenet-net 27.36、Wenet-meeting 66.50 | 无 | [HF card](https://huggingface.co/mistralai/Voxtral-Mini-4B-Realtime-2602) · [arXiv 2602.11298](https://arxiv.org/abs/2602.11298) |
| — | 现状基线：Nemotron-speech-streaming-en-0.6b | 2026-03-13 更新版 | NVIDIA Open Model License | 0.6B | CPU ONNX | 80 / 160 / 560 / 1120ms | Open ASR 平均：560ms 7.07 / 1120ms 6.93；LS-clean 2.46；FLEURS en 560ms 6.11（Voxtral 论文表 7）[摘要] | – | sherpa-onnx ≥2.0 起有 | [HF card](https://huggingface.co/nvidia/nemotron-speech-streaming-en-0.6b) |
| — | 现状基线：X-ASR zh-en | 2026-06 | Apache-2.0 | 0.16B | CPU ONNX | 160 / 480 / 960 / 1920ms | 480ms：LS-clean 3.14 / LS-other 7.57 / GigaSpeech 9.77 | 480ms：Wenet-net 7.38 / meeting 9.31（960ms：6.96 / 8.84） | sherpa-onnx 热词（Zipformer transducer）；官方桌面应用 Vibe XASR 自带"热词词典" | [HF card](https://huggingface.co/GilgameshWind/X-ASR-zh-en) · [GitHub](https://github.com/Gilgamesh-J/X-ASR) |

排名依据：对"专名错误"的直接作用 × 在本机不占 GPU 的可行性 × 落地成本。第 3–4 名只帮英文，且收益是个位数的相对改进；第 5–7 名列出来是为了说明为什么不选。

## 2. 逐个说明

### 2.1 sherpa-onnx 1.13.6 之后加了什么（[原文]，GitHub releases API）
- **v1.13.7**（09-01）：在线识别结果暴露 `num_trailing_blanks`；NeMo 流式 greedy 填充 `ys_probs`（可以拿到逐 token 置信度）。
- **v1.13.8**（09-10）：FunASR-Nano / Qwen3-ASR / Moonshine v2 静音幻觉修复。
- **v2.0.0**（10-23）：**"Support modified_beam_search with hotwords for streaming NeMo transducer models"（#3895）**；FunASR Nano 每流 prompt。
- **v2.0.1**（10-26）：流式 NeMo CTC 改用 librosa 风格 fbank。
- **v2.0.2**（11-19）：**"Fix buffered streaming for NeMo Parakeet Unified"（#4133）**；**"Accept hotwords given as tokens from tokens.txt"（#4088）**；Parakeet Ultra / Redux 导出脚本；X-ASR 的 AXERA 导出。
- **v2.0.3**（11-22）：与流式 ASR 无关。
- 发布说明里没有任何 CoreML / ANE 相关条目。

PR #3895 的自测（[原文]，作者自报，单片段，非基准）：流式 Nemotron 3.5 1120ms int8，macOS arm64 CPU 2 线程。beam=4 的墙钟成本约为 greedy 的 1.1×，RTF≈0.11；不加热词时 beam 就把 "Jehoshaphat" 听对了（greedy："Jehoo"）；加 6 个圣经人名热词（score 2.0）后修对 "Melchizedek"（greedy "Melk Izadek"）、"Zerubbabel"、"Epaphroditus"、"Jeshua"。分块喂入与整段喂入输出逐字节一致。

PR #4133 解释了我们在 1.13.6 上"Parakeet-unified 录不出结果"的可能原因（[原文]）：左文用零填充后再做归一化、每次端点 `Reset()` 重启预测网络、特征只算一次。它在 15 条 FLEURS 英文流上的数字：现有 `parakeet-unified-en-0.6b` int8 包开端点 39.0% / 关端点 14.8%；新 Nemotron Labs Unified 开端点 52.1% / 关 14.9%，NeMo 缓冲循环的 Python 移植在同一 int8 ONNX 上 8.1%；只做前两项修复时 8.95%。**注意**：我们的症状是"挂起"，这个 PR 修的是"丢词"，不能确定是同一个问题。

sherpa-onnx 热词机制（[摘要]，官方文档）：只支持 transducer（流式和非流式）；必须 `modified_beam_search`；`modeling-unit` 取 `cjkchar` / `bpe` / `cjkchar+bpe`，后两者要 `bpe.vocab`；`hotwords-score` 按 token 加分，可逐词写 `词 :3.5`。文档只给了例子（"周望军→周望君"之类），**没有准确率数字**。

对我们的未知数：
- `modified_beam_search` 的 partial 不保证只追加（beam 里最优假设会换）。我们的 LA 策略每次重译前缀，理论上能容忍，但 `min_growth`、收句逻辑要重新量。
- X-ASR 带标点 / 大小写的 token 表（5000 token，[原文] 社区转换卡）和热词编码是否对得上，没有一手说明。HF 上 X-ASR 的部署目录只有 `tokens.txt`，没有 `bpe.vocab`；v2.0.2 的 #4088 允许直接用 `tokens.txt` 里的 token 写热词，正好绕开这一点。
- 1.13.6 → 2.0.x 是大版本升级，属于"升级依赖要用户拍板"。X-ASR 的热词在 1.13.6 上原则上就能试（Zipformer transducer 热词是老功能），可以先不升级量一次中文。

### 2.2 Confucius4-R2T2 的更新
- 官方（[原文] HF card）：权重未出新版本；9 月 20 日加了 GGUF 仓库；论文 arXiv 2611.06043（11 月）。card 明确写 "Context and hotwords — Native support for topic and vocabulary hints"，实现是 `CONTEXT` 字符串"prepended to the prompt"。论文里**没有**热词实验、没有实体召回数字（[摘要]）。
- 官方对比表（[原文]，160ms 流式，R2T2 U=1 / X-ASR / Nemotron 3.5 / Voxtral RT）：
  - en：LS-clean 1.91 / 3.86 / 3.71 / 3.05；LS-other 4.12 / 9.64 / 8.27 / 8.70；Earnings22 7.61 / 15.95 / 17.22 / 12.12；AMI 10.07 / 14.41 / 18.11 / 17.58；VoxPopuli 2.29 / 5.68 / 5.69 / 8.00。
  - zh：Wenet-net 5.75 / 8.81 / 24.70 / 27.36；Wenet-meeting 6.74 / 11.33 / 20.18 / 66.50；SPEECHIO-06 7.19 / 7.86 / 22.52 / 35.33；CN-RealSI 3.27 / 4.92 / 11.52 / 9.92。
  - 这是厂商自测，对手是 Nemotron **3.5 多语版**而不是我们用的英文专用版；各基线的分块设置 card 只说"流式列都用 160ms"。
- **神经引擎运行时现在有带代码的了**（这改变了 TECH-STACK 里"只有权重没有运行时代码"的结论）：
  - `appautomaton/ane-speech`（[原文] README + HF card，2026-11-12）：MIT；Swift 运行时 + PyPI 包；`live.stream_session(chunk_ms=480)` / `session.feed(pcm).committed`，只追加；"every layer runs on the Neural Engine"；模型在自己的辅助进程里跑（不会把 MLX 带进父进程）；CLI `--context "Acme, Kubernetes"` 可给术语提示。限制：一次 take 约一分钟语音；要求带 Core AI 的 macOS（HF card："macOS 27 or later"）；首次加载要为本机 ANE 编译。**没有公布速度 / 延迟数字**，M3 Max 上能否跟上 480ms 节拍未知。
  - `OpenInfinity/Confucius4-R2T2-coreml`（[原文]，2026-10/11）：Core ML，macOS 15+，**在 M3 Max / macOS 26.7 上实测**，320ms 更新节拍，对比 MLX 8bit GPU 基线：更新延迟 p95 209ms（GPU）/ 177ms（仅编码器上 ANE）/ **560ms（全 ANE）**；首字 1.04 / 1.04 / 1.42s；中文 CER（42 段）9.83 / 10.01 / 10.01%；额外功耗 9.52 / 5.03 / 1.93W。但仓库里**只有模型和接口说明，没有运行时代码**（文件列表只有 README / LICENSE / config），调用方要自己写解码循环。全 ANE 的 p95 560ms 大于 320ms 节拍，说明在 M3 Max 的 ANE 上它**未必跟得上实时**——这是 ane-speech 路线最大的风险。
  - `lunks/Confucius4-R2T2-CoreML-ANE`：仍然只有权重（[原文] 文件列表）。
  - `mrfakename/Confucius4-R2T2-ONNX`：onnxruntime / WebGPU 导出，有 CPU 用的 fp32 图（`decoder_q4.onnx`）；12+9 段小样本质量核对；没有流式速度数字。
- 许可没变：有道自有许可（月活 1 亿 / 年收入 10 亿以上另签，禁止高风险用途）。

### 2.3 NVIDIA 线
- `nemotron-speech-streaming-en-0.6b`（[摘要]）：2026-03-13 换成"用更大语料训练"的新 checkpoint，旧的在 `nemotron-speech-streaming-jan2026` 分支。sherpa-onnx 的导出日期是 2026-04-25（[原文] HF 列表 `csukuangfj2/sherpa-onnx-nemotron-speech-streaming-en-0.6b-560ms-2026-04-25`），所以我们用的应该已经是新版——**请核对本地 `asr/nemotron-560ms` 的来源日期**，如果是 2026-01-14 那一版，换新 checkpoint 是零成本的一步。card 没提热词。
- `nemotron-3.5-asr-streaming-0.6b`（[摘要]，06-04，OpenMDW-1.1）：40 个语言区域。FLEURS：en 560ms 7.99 / 1120ms 7.91；**zh-CN CER 560ms 19.51 / 1120ms 19.28**（属于"broad-coverage"档）。card 自己建议英文用英文专用版。对中文不可用。
- `parakeet-unified-en-0.6b`（[原文]）：离线 / 流式统一，延迟 = 分块 + 右文。Open ASR 平均：离线 5.91 / 2.08s 6.14 / 1.12s 6.29 / 0.56s 6.52 / 0.32s 6.92 / 0.16s 8.44；同表 Nemotron-en：6.92 / 7.46 / 6.92 / 7.09 / 7.64 / 7.84。1.12s 延迟逐集：LS-clean 1.78、LS-other 3.54、AMI 10.67、Earnings22 11.69、VoxPopuli 6.26。**缓冲式流式**：每步重算 5.6s 左文，比 cache-aware 贵；0.56s 延迟的推荐配置是 0.16s 分块 + 0.40s 右文，也就是每 160ms 重编码约 6 秒音频——CPU 成本要实测。
- `nemotron-labs-unified-asr-0.6b`（[原文]）：上面那个的 25 语言版，英文反而更好（7 个清洗集：0.56s 5.68，Nemotron 3.5 是 7.58）。没有中文。测试集是"清洗版"，和上一行的 Open ASR 数字不可直接比。
- `NVIDIA-Nemotron-3.5-Transcribe-30B-A4B`（10 月）：30B，离线，不相关。
- Canary：2025-08 之后没有新的（[原文] HF 列表）。
- NeMo 的 word boosting（[摘要]，官方文档）：GPU-PB 浅融合，"per-stream boosting is currently supported for greedy label-looping decoding with Transducers (RNN-T, TDT), including cache-aware streaming models"。文档和 TurboBias 论文摘要（arXiv 2508.07014）都没有给出我能核实的 F-score 数字。NeMo 本身只在 Linux/CUDA 上受支持，对我们只是佐证"流式 RNNT 加浅融合是官方路线"。

### 2.4 X-ASR / k2 线
- X-ASR-zh-en（[原文]）：模型没有新版本；技术报告仍是 "Coming Soon"；路线图写泰语 / 印尼语 / 越南语在准备，"model scaling" 进行中。多了桌面应用 Vibe XASR（带"热词、同音纠正、替换规则"的个人词典——实现方式未说明）。
- card 的"公开基准对比"（离线口径）：Qwen3-ASR-1.7B 平均 4.88、0.6B 5.70、X-ASR 6.04、SenseVoice-small 6.76。
- 更早、可能漏看的：`csukuangfj/sherpa-onnx-streaming-zipformer-zh-xlarge-*-2025-06-30`（纯中文流式 Zipformer XL，Apache-2.0，[原文] 卡片只有来源链接，**没有在卡片上找到 CER**）。没有理由认为它比 100 万小时训练的 X-ASR 强，未进表。

### 2.5 Kyutai
没有新 STT（[原文] HF 列表：2026 年 10–12 月的新仓库是 TTS、视频、机器人模型）。现有 `stt-1b-en_fr`（0.5s 延迟）和 `stt-2.6b-en`（2.5s），CC-BY-4.0，只有英法。无中文，无热词。

### 2.6 Moonshine
- Streaming（v2，"ergodic" 滑窗编码器，[原文]）：tiny 34M / small 123M / medium 245M，MIT。Open ASR 平均 12.01 / 7.84 / 6.65（medium：LS-clean 2.08、LS-other 5.00、Earnings22 11.90）。和 Nemotron-en 560ms 的 7.07 同一量级、参数少一半多；但解码器自回归，card 自述会幻觉、短片段会复读，无热词。
- 8 月出了各语言的 streaming tiny，含 `moonshine-streaming-tiny-zh`（27M）：FLEURS CER 12.78、WenetSpeech-net 19.77。训练数据是 Whisper 系教师的伪标注，card 明说"继承教师在专名、数字、语码转换上的错误"。中文只有 tiny。
- 结论：英文 medium 可以作为"更省 CPU 的同级替代"，但不解决专名，不值得优先。

### 2.7 Whisper 系流式
没有找到 2026 年下半年的新发布（whisper.cpp 流式、Simul-Whisper 均无）。相关的只有研究论文（CarelessWhisper，arXiv 2508.12301；IWSLT 2026 上把 AlignAtt 用到 Canary / LLM 的系统）。R2T2 card 里的 "WhisperRT 200ms" 基线：LS-clean 4.70、Earnings22 35.08、中文 N/A。Whisper 不是原生流式，重解码成本落在 GPU 上，不考虑。WhisperKit 开源版仍是 Whisper；自定义词表在 Argmax 的商业 Pro SDK 里 (unverified，来自搜索摘要)。

### 2.8 FunASR / Qwen / FireRed
- Fun-ASR-Nano-2512（[原文] README）：流式只有 vLLM 路径（`FunASRNanoStreamingVLLM`，示例 `chunk_ms=720`）；热词参数出现在离线 / 批量示例里。vLLM = CUDA，Mac 上没有官方流式路径。sherpa-onnx 里的 FunASR-Nano 是离线识别器。
- Qwen3-ASR（[原文] README）：没有后继型号（HF 上 6 月只多了 `-hf` 格式）。"streaming inference is only available with the vLLM backend"。R2T2 card 测到基座在 160ms 流式下平均错误率 21.01%——Qwen3-ASR 自己的流式不可用，R2T2 才是它的可用流式形态。
- `FunAudioLLM/Search-ASR`（2026-12-06，Apache-2.0，[原文]）：基于 Qwen3-Omni-30B，识别时联网搜索来核对实体拼写，"英文 WER 相对降 53.1%、中文 CER 降 25.5%"（相对 Qwen3-Omni，498 + 395 句）。30B、非流式、要联网——不适用，但它印证了方向：专名靠外部知识补，而不是靠更大的声学模型。
- FireRedASR2S（2026-02/03）：AED + LLM，没有流式 ASR（流式的只有 VAD）。
- 流式 Paraformer / SenseVoice：没有找到新版本；流式 Paraformer 是否支持热词 (unverified)，sherpa-onnx 文档明确热词只支持 transducer。

### 2.9 Voxtral Realtime 及其衍生
- Voxtral Mini 4B Realtime 2602（[原文] HF card）：FLEURS 480ms：en 4.90、zh 10.45；240ms：5.91 / 13.84；960ms：4.34 / 8.99。论文表 7 [摘要] 把 Nemotron-en 列为 FLEURS en 6.11（560ms）/ 5.72（1120ms）——这是我能找到的、和我们 16.7% 同数据集的归一化口径参考值，说明我们的数字里有相当一部分是数字写法和 30 句抽样造成的。
- 4.4B，GPU；无热词。第三方（R2T2 card）在真实中文上测得很差（Wenet-meeting 66.50）。10 月出了阿拉伯语专用版，没有中文专用版。
- `x-square-robot/X2Streaming-ASR-4B`（2026-10，Apache-2.0，[原文]）：Voxtral Realtime 的中英微调，学习"何时提交"，只追加，提交延迟均值 zh 32–109ms / en 12–85ms（相对强制对齐的字 / 词结束点）。4B、推荐 Linux + CUDA，无热词。同样是 GPU LLM。

### 2.10 VibeVoice-ASR-Streaming（微软，2026-09）
1.5B / 7B，MIT，10 种语言含中英，流式 + 说话人标注 + 热词（`--context_info`）（[原文] card 与文档）。延迟、分块、WER 在卡片和 arXiv 摘要里都没有数字。官方只有 CUDA 容器 / vLLM 路径；没找到 Mac 运行时。1.5B 的 LLM 放到本机也只能上 GPU。值得留意，不值得现在测。

### 2.11 Apple Silicon 原生运行时
- **FluidAudio**（Swift SDK，[原文] README / Models.md / Benchmarks）：
  - 真流式（cache-aware）：Parakeet EOU 120M（en，160/320/1280ms）；**Nemotron Speech Streaming 0.6B**（en，560/1120/2240ms，int8 编码器面向 ANE）；**Nemotron 多语版**（含 zh，560–4480ms）；Parakeet Unified / Nemotron Unified 的流式导出。
  - 数字（M5 Pro，LibriSpeech test-clean 前 100 条）：Nemotron-en 560ms WER 2.28% / 42× 实时；2620 条全集 560ms 2.71%。多语版 2.24s 档 FLEURS：en 8.96%，**zh CER 18.57%**。
  - 这里的 Nemotron CoreML 是 int8 编码器，却没有出现我们在 ONNX int8 上看到的 ~5 个点损失（560ms 2.28–2.71% 对 NVIDIA 官方 2.46%）——量化方式不同，结论不能互推，但说明"int8 必掉点"只对 sherpa 的那个导出成立。
  - 自定义词表：CTC 词表 boosting（Parakeet CTC 110M 做关键词检出，再改写 TDT 的转写），Earnings22 771 个文件：词表召回 85.2%、精度 99.3%、F 91.7%（**批处理**口径）。文档自己写了"Streaming Mode Limitations"，流式下受限。
  - 没有 Python API（文档只举了一个第三方把分割模型接进 Python 的例子），要用得写 Swift 桥。M2/M3 的 ANE 编译器有坑：原始编码器在 M2 Pro、M3 Pro 上被拒绝后静默回落到 CPU，需要 `encoder_v2`。
- **speech-swift**（soniqo，Apache-2.0，[摘要]）：Nemotron 英文 / 多语流式（CoreML）、Parakeet EOU、Kyutai STT（MLX）；Qwen3-ASR 没有列为流式；无 Python；README 无流式 WER。
- **ane-speech**：见 2.2，是唯一一个"流式 + 中英 + 带代码 + Python"的 ANE 运行时，但要新系统。
- Apple 自带的 SpeechAnalyzer / SpeechTranscriber：文档页轻量抓取器只拿到标题，**未核实**；而且是闭源系统模型，不满足"开放权重"，只作为备忘。

### 2.12 其他
- Open ASR Leaderboard：论文（arXiv 2510.06961，到 2026-03 的 v4）和博客只描述英文短句、多语、长音频三条赛道，用 RTFx 衡量速度；**没有找到流式赛道**。我没有直接打开排行榜的 Space 页面核对。
- `Earlybird`（arXiv 2611.14421，29M，英文，预测未说完的词）：研究性质，单作者，许可未注明，不考虑。
- 论文 arXiv 2604.14493（微软，端侧流式英文小模型）：只看到摘要级信息，未深入。

## 3. 热词 / 上下文偏置汇总

| 方案 | 流式下可用？ | 机制 | 公开的增益数字 |
|---|---|---|---|
| sherpa-onnx + Zipformer transducer（X-ASR） | 是（老功能） | context graph（Aho-Corasick）浅融合，需 `modified_beam_search` | 只有文档里的例子，无指标 |
| sherpa-onnx ≥2.0.0 + 流式 NeMo transducer（Nemotron） | 是（新） | 同上；每个假设带自己的预测网络状态 | PR 自测：6 个罕见人名修对 4 个；一段 120s 录音 WER 23.16→22.11（beam 本身的收益） |
| NeMo GPU-PB | 是（cache-aware RNNT，greedy label-looping，每流） | GPU 上的 boosting tree 浅融合 | 文档无数字；论文摘要无数字 |
| R2T2 / Qwen3-ASR `context` | 是 | 提示词（system prompt 里放术语） | 无（论文没做热词实验） |
| VibeVoice-ASR-Streaming `--context_info` | 是 | 提示词 | 无 |
| Fun-ASR-Nano `hotwords` | 离线 / 批量示例里有；流式 SDK 未见 | 提示词 | 未查到 |
| FluidAudio CTC 词表 boosting | 流式受限（官方文档自述） | 另跑一个 CTC 编码器做关键词检出再改写 | 批处理 Earnings22：词表 F 91.7% |
| Voxtral Realtime / X2Streaming / Moonshine / Kyutai / Nemotron card | 否 / 未提及 | – | – |

**没有任何一个候选给出了"流式 + 热词"在罕见词 / 命名实体上的可比基准数字。** 这一项只能我们自己量。

## 4. 值得在本机测的（最多 3 个，按顺序）

**① 热词浅融合，先 X-ASR 后 Nemotron（不换模型）。**
为什么第一：直接打在已测出的主要错误类别上；不占 GPU；模型、延迟、许可都不变；和 TECH-STACK"未决"里计划的术语表是同一件事的 ASR 半边。
怎么测：从 FLEURS 低分句里抽出被听错的专名做热词表（再混入等量干扰词，测误触发），前后各跑一次 `simbench` + `judge`，另报专名召回。X-ASR 在 1.13.6 上先试；Nemotron 需要 sherpa-onnx ≥2.0.0。
要用户拍板：sherpa-onnx 1.13.6 → 2.0.x 升级。
风险：beam search 让 partial 不再只追加，LAAL 和 `min_growth` 要重量；带标点 token 的 X-ASR 热词编码可能要用 v2.0.2 的"按 token 写热词"；增益没有任何公开基准背书。

**② R2T2 放到神经引擎（`ane-speech`），同时测它的 `context` 提示。**
为什么第二：R2T2 是我们自己量过收益最大的 ASR（评审分 zh 80.9→90.0、en 74.7→78.4），被否只因为抢 GPU；ANE 正好空着。它还自带提示词式热词。
先做一步零成本的：在现有 MLX 路径（`interp/r2t2_asr.py`，GPU 空闲时）加 `context`，量热词对专名的增益——这一步不依赖 ANE，能先回答"提示词式热词到底有没有用"。
要用户拍板：系统升级到带 Core AI 的 macOS（card 写 27+，本机 26.3.1）、`pip install ane-speech`。
风险：M3 Max 的 ANE 可能跟不上——同芯片上另一个全 ANE 移植的更新 p95 是 560ms（320ms 节拍）；一次 take 约一分钟的上限要和我们的 8s 窗口 / 收句逻辑对接；许可是有道自有许可。若 ANE 跟不上，退路是 OpenInfinity 的"编码器上 ANE、解码器留 GPU"（p95 177ms，功耗减半），但那个没有运行时代码，得自己写。

**③ 英文换 Parakeet-unified-en（或 nemotron-labs-unified），用修好的 sherpa-onnx ≥2.0.2。**
为什么第三：只帮英文，官方数字是同延迟下 Open ASR 平均 7.09 → 6.52（约 8% 相对），不针对专名；缓冲式流式更吃 CPU。但它是我们之前因运行时 bug 放弃的候选，现在 bug 有了对应修复，和①共用同一次 sherpa-onnx 升级，顺手就能量。
风险：CPU 成本（每 160ms 重编码 ~6s 音频）；修的不一定是我们遇到的"挂起"；fp32 包只有 240 / 560 / 1120ms 三档。

不建议现在测的顺序外选项：Moonshine streaming medium（英文同级、无热词）、FluidAudio 的 Nemotron CoreML（同一个模型换到 ANE，但我们的 CPU ASR 并不是瓶颈，还要写 Swift 桥）。

## 5. 看过、排除的

| 模型 | 排除理由 |
|---|---|
| Voxtral Mini 4B Realtime | 4.4B GPU LLM；无热词；第三方测真实中文很差（Wenet-meeting 66.50） |
| X2Streaming-ASR-4B | 4B，Linux + CUDA，无热词 |
| VibeVoice-ASR-Streaming 1.5B / 7B | GPU LLM，无 Mac 运行时，无公开延迟 / 精度数字（有热词，留意后续） |
| Nemotron 3.5 多语流式 | zh CER 19.3–20.6%（FLEURS）；英文官方建议用英文专用版 |
| Qwen3-ASR 原生流式 | 仅 vLLM；160ms 下平均错误率 21.01%（R2T2 card） |
| Fun-ASR-Nano 流式 | 仅 vLLM（CUDA） |
| FireRedASR2 | 没有流式 ASR |
| Search-ASR | 30B、非流式、需联网搜索 |
| Nemotron 3.5 Transcribe 30B | 离线、30B |
| Kyutai STT | 只有英法；2026 年没有新 STT |
| Moonshine streaming tiny-zh | 27M，FLEURS CER 12.78，伪标注训练，专名弱，无热词 |
| Whisper 流式衍生 | 非原生流式，GPU 重解码，无新发布 |
| R2T2 CoreML（OpenInfinity、lunks） | 只有权重 / 接口说明，没有运行时代码 |
| R2T2 llama.cpp CPU | 我们自己测过：WER 39.5%（TECH-STACK） |
| FluidAudio / speech-swift | 仅 Swift；流式中文只有 Nemotron 多语版（CER 18.57%） |
| Apple SpeechAnalyzer | 闭源；文档未能核实 |
| Argmax Pro SDK | 商业闭源 (unverified) |
| Earlybird 29M | 研究原型，英文，许可不明 |

## 6. 最大的不确定

1. 热词在流式下的真实增益和误触发率：没有任何公开基准，只有轶事。
2. `ane-speech` 在 M3 Max 上的实时性：无公布数字，旁证偏悲观；且要升级 macOS。
3. beam search 对 partial 稳定性、进而对 LA 策略延迟的影响。
4. 本表所有精度数字都来自厂商自测，且口径不一（归一化、清洗版测试集、延迟定义"分块"对"分块 + 右文"）。排序可信，绝对值不可比。
5. 标 [摘要] 的数字（Nemotron-en / Nemotron 3.5 的 card 表、Voxtral 论文表 7、R2T2 论文细节）经过了小模型转述，落到决策前要回原页核对。

## 7. 搜索日志

停止规则：一轮搜索只找到边缘材料、且不改变笔记里任何已有结论即停。**在第 5 轮触发**（Whisper 流式衍生 + 中文关键词的新模型搜索，两条都没有带来新候选或改动结论）。

- 第 1 轮（网络搜索）：Nemotron 流式新模型；sherpa-onnx 1.13.7 / 1.14 发布说明；Kyutai STT 2026 中文；Voxtral Realtime Apple Silicon；FluidAudio 流式 CoreML 中文；Qwen3-ASR 后继 / Fun-ASR-Nano 流式热词。
- 第 2 轮（一手页面）：sherpa-onnx releases（GitHub API，原文）；nvidia 两张 Nemotron card；FluidAudio README / Models.md / Benchmarks / Nemotron*.md / CustomVocabulary.md / TokenRevisions.md（原文）；Voxtral 论文 HTML。
- 第 3 轮：R2T2 更新 / CoreML；X-ASR 热词 / 新版本；Moonshine v2 中文；Parakeet Ultra / unified。读原文：R2T2、X-ASR、parakeet-unified、nemotron-labs-unified、Voxtral、Kyutai 的 README；X-ASR GitHub README 与部署文档；sherpa-onnx PR #3895、#4133。
- 第 4 轮：2026-11 新流式模型（扩展搜索）；Open ASR Leaderboard 流式赛道；FireRedASR2 流式；WhisperKit / Argmax；Qwen3-ASR CoreML / speech-swift；NeMo 流式 phrase boosting。HF API 按机构列最近模型（kyutai、mistralai、Qwen、nvidia、FunAudioLLM、FireRedTeam、netease-youdao、moonshine-ai、microsoft、k2-fsa、csukuangfj[2]）及关键词 `x-asr`、`r2t2`。读原文：Search-ASR、Moonshine streaming（medium、tiny-zh）、VibeVoice-ASR-Streaming（card + 文档）、appautomaton ANE 版、OpenInfinity CoreML、mrfakename ONNX、X2Streaming、ane-speech README、Qwen3-ASR 与 Fun-ASR 的 README；NeMo word boosting 文档、sherpa-onnx 热词文档、arXiv 2609.02812 / 2609.08672 / 2611.14421 / 2611.06043 / 2508.07014 摘要页、speech-swift README。
- 第 5 轮（触发停止）：Whisper 流式 / AlignAtt / whisper.cpp 2026；中文关键词"流式语音识别 开源 2026 热词"。
- 没能加载 / 没查的：Apple `SpeechTranscriber` 文档页（只返回标题）；GitHub 代码搜索 API（要登录，未用）；Open ASR Leaderboard 的 Space 页面（未打开）；VibeVoice、X2Streaming、TurboBias 论文正文（只读了摘要页）；R2T2 论文后 6 万字符（图 5 的滞后数值没拿到）。
- 隐私：所有请求只用了公开 URL 和通用 `curl` UA，没有带任何个人或项目信息；没有来源索要联系方式。
