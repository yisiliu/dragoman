# 本地中英同传 SOTA 调研汇总 — 2026-12-07

> **存档说明（2026-12-10 公开发布时加）**：这是 2026-12-07 的网页调研汇总，写完后没有回改。现状和全部实测数字以 [`TECH-STACK.md`](../TECH-STACK.md) 为准。其中"我们的基线"（EVS 4.6–5.9s）是次日第八轮优化之前的数字；调研建议的实测结果在 TECH-STACK §2026-12 复测。文中的文件路径是当时的目录结构；"用户""你"指项目作者（这些笔记是作者和 AI 编程助手一起工作时留下的）；提到的 `AGENTS.md`、`SPEC.md`、早期实验笔记（spike）以及 `demo-out/`、`bench-data/`、scratchpad 里的文件没有随仓库发布。

只做了网页调研：没装依赖、没下模型、没跑基准。所有外部数字都是发布方自测，口径互不相同，只能用来决定"先测谁"，不能和 `TECH-STACK.md` 的数字比大小。

分线报告（含来源链接、排除清单、搜索日志）：
- ASR：[`sota-asr-2026-12.md`](sota-asr-2026-12.md)
- 同传策略 / 端到端 / MT / 评测：[`sota-simulst-2026-12.md`](sota-simulst-2026-12.md)
- 语音输出 / AEC：[`sota-tts-2026-12.md`](sota-tts-2026-12.md)

出处标记：**【核】** = 汇总时我对着原始来源（GitHub API、HF 模型卡、PyPI）重查过；**【转】** = 调研子代理转述，我没有重查。三份分线报告都没有做过独立的对抗评审。

## 结论

1. **架构没有落伍。** IWSLT 2026 同传赛道几乎全是级联 + LocalAgreement 类策略【转】。没有发现能在这台机器上直接取代级联的开源端到端中英模型：Hibiki-Zero 没有中文【转】；Hy-SimulMT 的 llama.cpp 支持还是未合并的 PR，且没有 `llama-server`【核】。
2. **9 月以来出现了三个可以直接进 A/B 的新模型**，都是 Apache-2.0、有官方 GGUF：Hy-MT3-30B-A3B、Confucius4-T3PO、Hy-SimulMT【核】。前两个现在就能测。
3. **专名问题的最便宜解法在现有运行时里**：sherpa-onnx 的 transducer 热词。但没有任何公开的"流式 + 热词"基准，增益只能自己量【转】。
4. **EVS 2–4s 这个目标可能比业界实际水平更严。** Seed LiveInterpret 2.0 自己的论文里，长音频上语音延迟比文本延迟多 2.0–2.6s；带稿的职业中英同传 EVS 实测 3.5–5.3s【转】。我们"文本 2.6–3.0s、出声 4.6–5.9s"的差距和它同量级。但我们的 EVS 是按播报单元起点算的，和论文的语音级 LAAL 不是同一个量，要先补上同口径指标才能下结论。

## 建议的实测顺序

| # | 做什么 | 依据 | 成本 / 需要拍板 |
|---|---|---|---|
| 1 | MT 换 Hy-MT3-30B-A3B，同一基准前后对比 | 模型卡自称相对 Hy-MT2 误译样本 −43%、漏译/增译 −74%（"真实场景数据"，无中英分项）；术语模板仍在【核】 | 下载约 19.5GB【转】；是否沿用 `hy_v3` 架构和现有 b11064 构建【转】，加载时才知道。改默认要拍板 |
| 2 | 术语表：X-ASR 热词（现有 sherpa-onnx 1.13.6）+ MT 术语模板 | 打在已测出的主要错误类别上；IWSLT 2026 上下文赛道的结果是混合的（UPV +2.75 xCOMET，另两队持平或略降）【转】 | 不升级就能先测中文。FLEURS 测不出术语收益，需要带专名的测试集（MCIF / ACL 60/60）或从低分句自建热词表加干扰词 |
| 3 | Confucius4-T3PO 作为"策略 + 翻译"一体，对比 LA-2 + Hy-MT | 文本流输入、空返回即 WAIT、只追加、复用 KV 缓存、有 `llama-server` 用法【核】 | 下载约 12GB【转】；官方没有可引用的延迟/质量数字，纯靠本机测 |
| 4 | 升级 mlx-audio 0.5.0 → 0.6.9，重跑 `tts_bench.py` / `bench.py` | 四个已合并的 Qwen3-TTS 修复正中我们的用法：#1096 流式 ICL 首块音色不对、#1003 流式分块边界重复加 bias、#914 ICL 重复惩罚导致越说越快、#1036【核：标题与合并日期】 | 升级依赖要拍板。#1036 把逐帧喂文本改成整段预填，会关掉第 6 项要用的路径【转】 |
| 5 | 升级 sherpa-onnx 1.13.6 → 2.0.x：Nemotron 热词 + 重测 Parakeet-unified-en | 2.0.0 加流式 NeMo transducer 的 `modified_beam_search` + 热词（PR #3895）；2.0.2 修 Parakeet Unified 缓冲流式（PR #4133）【核】。Parakeet-unified 官方 Open ASR 平均 6.52 对 Nemotron-en 7.09（0.56s）【转】 | 大版本升级要拍板。beam search 让 partial 不再只追加，LAAL 和 `min_growth` 要重量 |
| 6 | 缩短"译文到出声"：先让 `SpeechChunker` 感知播放队列，再考虑给 Qwen3-TTS 逐 token 喂文本 | S3-S2ST 的做法；Qwen3-TTS 是 dual-track【转】 | 逐 token 喂文本没有公开质量数据，官方代码只是"模拟" |
| 7 | 补一个语音级延迟指标（输出音频过 ASR + 强制对齐算 LAAL/YAAL） | 这是和论文数字比较的前提【转】 | 纯评测代码 |

顺序的理由：1–3 不动依赖、每项 1–3 分钟一轮基准，且互相独立；4–5 各需要一次依赖升级；6–7 是工程量。

## 现在不做

- **R2T2 上神经引擎（`ane-speech`）**：运行时确实存在，MIT，有 `pip` 包和流式 Python API【核】，这推翻了 `TECH-STACK.md` 里"ANE 版只有权重"的说法。但它要求 macOS 27+（本机 26.3.1）【核】；仓库 2026-11-12 当天创建并推完、1 个 star、没有速度数字【核】；另一个全 ANE 移植在 M3 Max 上的更新 p95 是 560ms，高于 320ms 节拍【转】。零成本的前置实验：在现有 MLX 路径上给 R2T2 加 `context` 提示，先看提示词式热词有没有用。
- **Hy-SimulMT**：等 llama.cpp PR #31198 合并并有 server 支持【核】。它也是 GPU 大模型，会重现 R2T2 的争抢。
- **VoXtream3**（2026-12-06）：逐词输入、说话中途可调语速、自称单核 CPU 实时，但权重 CC BY-NC 4.0，没有论文和中文/相似度数据【转；仓库存在已核】。
- **中文 ASR 换模型**：没有找到能在 CPU 或 ANE 上超过 X-ASR 的新流式模型；Voxtral Realtime、X2Streaming、VibeVoice-ASR-Streaming 都是 GPU LLM【转】。
- **回声消除**：三个可用选项已记在 TTS 报告里（Apple voice-processing IO、`pywebrtc-audio` AEC3、LocalVQE）【转】，等做真麦 + 真扬声器验证时再选。

## 没查清的

- `TECH-STACK.md` 里四个闭源对标数字（Qwen3.8-LiveTranslate 2.3s 等）这轮没能复核：qwen.ai 是 JS 页面，没有用浏览器重试；也没找到更新值。子代理推断那些是文本滞后而非出声延迟，未核实。
- Hy-MT3 的发布日：HF 仓库建于 2026-11-17【核】，子代理写的 11-24 我没核到。
- 分线报告里标【摘要】/【页】的表格数字经过抓取工具的小模型转述，写进 `TECH-STACK.md` 前要回原页核对。
- 没读到的：Apple SpeechTranscriber 文档、Open ASR Leaderboard 页面、若干论文正文（各报告的搜索日志里有清单）。

## 停止条件

事先定的规则：一轮搜索只找到边际材料、且不改变已有结论即停。三条线分别在第 5、最后一轮、第 6 轮触发。
