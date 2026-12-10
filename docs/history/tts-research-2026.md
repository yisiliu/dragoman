# TTS 调研 2026：中文与英文的最佳选项

> **存档说明（2026-12-10 公开发布时加）**：这是 2026-09-11 的 TTS 选型调研，写完后没有回改。现状和全部实测数字以 [`TECH-STACK.md`](../TECH-STACK.md) 为准。**文末"维持 CustomVoice"的选型已被推翻**（现用 Qwen3-TTS Base + 克隆），文中的延迟数字按旧口径测，不成立。文中的文件路径是当时的目录结构；"用户""你"指项目作者（这些笔记是作者和 AI 编程助手一起工作时留下的）；提到的 `AGENTS.md`、`SPEC.md`、早期实验笔记（spike）以及 `demo-out/`、`bench-data/`、scratchpad 里的文件没有随仓库发布。

> 日期：2026-09-11 · 场景：本地同传系统（zh↔en 双向、流式低延迟优先、跑在 M3 Max / 128GB、open weights 优先、许可证要干净）
> 口径说明：质量数据主要来自三个来源——① Artificial Analysis Speech Arena（众包盲听 Elo）；② Seed-TTS-Eval（内容一致性 CER/WER + 音色相似度 SIM，各厂商自报/论文）；③ 社区真实口碑。所有数字都标了出处；厂商自报值需谨慎，榜单随时变动。

---

## 0. TL;DR（结论先行）

1. **2026 年 open-weights 与商业 TTS 的质量差距已基本消失**——但顶级的 open-weights 模型（Breeze TTS 2、Fish S2 Pro）都带**非商业授权**，且没有 Apple Silicon 原生化。
2. **中文 + 英文双语（我们同传场景）Apache 许可的最强档**：**Qwen3-TTS-1.7B**（在用，内容一致性极佳）、**MOSS-TTS**（Seed-TTS-eval 开源最优之一）、**VoxCPM2**（48kHz、30 语、Apache）、**CosyVoice3**（中文方言最强）。这四家都有或接近 Apple Silicon 支持。
3. **内容准确性（WER/CER）为王**（同传宁可音色一般、字必须对）：Qwen3-TTS 与 Fish S2 在 Seed-TTS-eval 上 WER 最低档；Breeze/Fish 虽更好但非商业。
4. **推荐：以 Qwen3-TTS-1.7B 为基线，A/B 上 MOSS-TTS 与 VoxCPM2**；若中文比例高再加 CosyVoice3。Breeze/Fish S2 只作"个人自用"参考，不进商用产品。

---

## 1. 评价口径与我们的场景权重

| 维度 | 权重 | 为什么 |
|---|---|---|
| 内容一致性（CER/WER↓） | **最高** | 同传译文必须字准；音色次之 |
| 流式 / 首音频延迟 | **高** | 同传低延迟是核心（我们实测 L 目标 ≤2s） |
| 中英双语能力 | 高 | 同一模型出中英，避免两套管线 |
| 授权（Apache/MIT） | 高 | 商用产品红线 |
| 音色自然度 / 情感 | 中 | 可通过 voice design/clone 补 |
| Apple Silicon 运行时 | 中 | 决定了"能不能在我这台上跑" |
| 语种/方言覆盖 | 低 | 我们只做 zh+en |

---

## 2. 质量总览：open-weights vs 商业（2026）

### 2.1 众包盲听（Artificial Analysis Speech Arena Elo）
来源：Artificial Analysis Provider Voices，2026-08 各博客转述，未独立复核。

| 排名 | 模型 | 类型 | Elo | 备注 |
|---|---|---|---|---|
| ~1 | Inworld Realtime TTS 1.5 Max | 商业 | ~1209 | 榜首 |
| ~2 | Gemini 3.1 Flash TTS | 商业 | ~1206 | |
| ~3 | ElevenLabs Eleven v3 | 商业 | ~1177 | 采样量最大 |
| ~6 | **Breeze TTS 2**（3B） | **open-weights** | **~1215** | **open #1**，超越多数商业 |
| ~11 | **Fish Audio S2 Pro**（4B） | open-weights | ~1125–1128 | open #2 |

要点：**top10 全是商业**；open-weights 能进前 10 只有 Breeze。但两者都是**非商业授权**。

### 2.2 内容一致性（Seed-TTS-Eval，CER/WER↓ + 相似度 SIM↑）
来源：各厂商论文/README 自报；MOSS/VoxCPM 的对比表（2026）转引。↓越低越好，↑越高越好。

| 模型 | 参数量 | EN WER↓ | ZH CER↓ | ZH SIM↑ | 授权 |
|---|---|---|---|---|---|
| **Fish Audio S2** | 4B | **0.99** | **0.54** | – | Fish 研究许可（非商用） |
| **Qwen3-TTS-12Hz-1.7B** | 1.7B | **1.23** | **1.22** | 77.0 | **Apache-2.0** |
| **LongCat-AudioDiT** | 3.5B | 1.50 | **1.09** | **81.8** | 待核实 |
| VoxCPM2 | 2B | 1.84 | 0.97 | 79.5 | **Apache-2.0** |
| MOSS-TTS | 1.7B/8B | 1.85–1.93 | 1.20–1.44 | 78.8–79.6 | **Apache-2.0** |
| CosyVoice3 | 0.5B | 2.02 | 1.16 | 78.0 | **Apache-2.0** |
| IndexTTS-2.5 | 0.8B | 3.25 | 1.12 | ~77 | 哔哩哔哩（商用需书面授权） |
| Higgs Audio v2 | 3B | 2.44 | 1.50 | 74.0 | Apache（待核实） |
| VoxCPM-0.5B | 0.5B | 1.85 | 0.93 | 77.2 | Apache-2.0 |

（Fish 的 0.54/0.99 是最低 WER，全模型含闭源都算最好的之一。）

---

## 3. 英文（English-only 或 en 优先）最佳选项

| 模型 | 规模 | 特点 | 授权 | Mac(MLX) |
|---|---|---|---|---|
| **Breeze TTS 2** | 3B | arena 质量 open #1；voice design/direction/clone；vocal events；<40ms TTFA；RTF 0.32 | **非商业**（BreezeBlue 研究许可） | ❌ 无 MLX（官方 CUDA；社区 ggml/Vulkan 未验证） |
| **Fish S2 Pro** | 4B | 80+ 语、WER 最低、情感标签、多说话人；RTF 0.195 | **非商业**（Fish 研究许可） | ⚠️ mlx-speech 有 int8 端口（可用，非商用） |
| Sesame CSM | 1B | 对话/情感最强（MOS 4.7），英文为主 | Apache-2.0 | 待确认 |
| Orpheus | 3B | Llama 骨干，情感标签，风格控制 | Apache-2.0 | 待确认 |
| **Kokoro v1.0** | 500M | 质量/体积比王，CPU 可跑 ~10x 实时；~9 语 | Apache/MIT | ✅ mlx-audio |
| F5-TTS | 330M | 零样本克隆强（英文）；**中文 CER 15.5% 慎用** | 代码 MIT，**权重 CC-BY-NC** | ❌ |

英文结论：追求极致（且非商用可接受）→ Fish S2 / Breeze；要 Apache 又高质量 → **Qwen3-TTS / MOSS-TTS / VoxCPM2** 的英文档也不弱；要 CPU 轻量 → Kokoro。

---

## 4. 中文最佳选项

社区真实口碑（2026 多源横评 duevan07 等）：
- **情感/情绪还原**：IndexTTS-2（"免费配音天花板"，中文 WER 0.82% 最低之一）与 MiniMax（闭源）公认最强。
- **多音字可控**：只有 **IndexTTS-2**（字符+拼音混合）与 **CosyVoice3**（拼音修补）有正式纠错机制。
- **中文音色/克隆**：Fish S2 Pro 海外盲测中文第一；VoxCPM2"极致克隆模式"综合最好。
- **踩坑警告**：F5-TTS 中文 CER 15.5%（常读错字）；GPT-SoVITS 会幻觉/吞句；ElevenLabs 中文带英文口音、长文漂移（中文盲测被吊打）；ChatTTS 禁商用、长文本崩。

| 模型 | 规模 | 中文定位 | 授权 | Mac(MLX) |
|---|---|---|---|---|
| **CosyVoice3** | 0.5B | 中英 + **18 中文方言**；拼音纠错；150ms 流式；Apache | **Apache-2.0** | ⚠️ speech-swift(MLX Swift) 有；mlx-audio 未确认 |
| **MOSS-TTS** | 1.7B/8B | Seed-TTS-eval 开源最优之一；ZH SIM 78.8–79.6；流式 realtime 变体 TTFB 180ms | **Apache-2.0** | ✅ mlx-community 8B-8bit / Nano-100M |
| **VoxCPM2** | 2B | 48kHz、30 语、voice design+克隆、RTF~0.3 | **Apache-2.0** | ✅ mlx-community bf16/8bit/4bit |
| **Qwen3-TTS** | 0.6/1.7B | 中英原生、9 预置音色、指令控制、流式 | **Apache-2.0** | ✅ 在用，实测 RTF 0.27 |
| IndexTTS-2.5 | 0.8B | 情感最强、中英平衡最好、语速/注音控制 | ⚠️ 哔哩哔哩（商用需授权） | ❌ PyTorch，Mac 慢 |
| GLM-TTS(-RL) | 1.5B | 中文强（ZH CER 0.89/1.03） | Apache（待核实） | 待确认 |
| Fish S2 Pro | 4B | 中文盲测第一档、广播剧/情感王 | **非商业** | ⚠️ mlx-speech |
| Spark-TTS | 0.5B | 可控（音色/情感/语速） | Apache-2.0 | 待确认 |
| FireRedTTS-2 | 1.5B | 小红书，中文强 | 待核实 | ❌ |

---

## 5. 中英双语（本同传场景）——重点

**Apache 许可 + 双语 + 流式 + Mac 可跑** 的交集是：**Qwen3-TTS、MOSS-TTS、VoxCPM2**（CosyVoice3 待确认 MLX）。

| 模型 | 双语 | 流式/延迟 | 内容准确 | 音色相似 | Mac 实测 |
|---|---|---|---|---|---|
| **Qwen3-TTS-1.7B**（基线） | ✅ 10 语 | ✅ 原生流式 | WER 1.23/1.22 第一档 | SIM 77.0 | ✅ **我们实测 RTF 0.27、首块 0.13–0.24s** |
| **MOSS-TTS** | ✅ 20 语 | ✅ Realtime 变体 TTFB 180ms | WER 1.85/1.20 | SIM 78.8–79.6 | ✅ MLX 8bit（8B 约 ~8GB）/ Nano 100M |
| **VoxCPM2** | ✅ 30 语 | ✅ RTF~0.3（4090） | WER 1.84/0.97 | SIM 79.5 | ✅ MLX 4bit/8bit（48kHz） |
| **CosyVoice3** | ✅ 9 语 | ✅ 150ms 流式 | WER 2.02/1.16 | SIM 78.0 | ⚠️ 待确认（speech-swift 有） |
| LongCat-AudioDiT | ✅ 中英 | ❌ diffusion 非流式 | 1.50/1.09 | **81.8 最高** | ✅ MLX（但非流式=不适合同传） |
| Fish S2 Pro | ✅ 80 语 | ✅ TTFA ~100ms | **0.99/0.54 最低** | – | ⚠️ mlx-speech（非商用） |
| Breeze TTS 2 | ✅ 中英 | ✅ <40ms TTFA | arena 质量 open#1 | – | ❌ 无 MLX |

---

## 6. 流式 / 低延迟（同传关键）

| 模型 | 首音频 | RTF | 流式 API |
|---|---|---|---|
| Breeze TTS 2 | **<40ms**（H100 fast path） | 0.32 | 官方 streaming API（CUDA） |
| Fish S2 Pro | **~100ms** | 0.195 | vLLM-Omni / s2.cpp |
| MOSS-TTS-Realtime | **180ms TTFB** | – | 增量合成、多轮上下文 |
| CosyVoice3 | 150ms（官方声称） | – | 双向流式/离线一体 |
| Qwen3-TTS | 单字符 97ms（官方声称）；我们实测首块 0.13–0.24s | **0.27（本机实测）** | mlx-audio stream |
| VoxCPM2 | – | ~0.3（4090） | vLLM-Omni |

注：厂商数字多为 H100/4090；M3 Max 上只有 Qwen3-TTS 是我们**实测**过流式（RTF 0.27），其余待验证。

---

## 7. Apple Silicon（MLX）可用性汇总

mlx-audio 官方支持清单（2026-08 README，含社区移植）：Qwen3-TTS、MOSS-TTS(8B-8bit/Nano)、VoxCPM2、Higgs Audio v2/v3、Voxtral TTS（**无中文**）、LongCat-AudioDiT、Ming Omni TTS(BailingMM, EN/ZH)、Kokoro、MeloTTS、KugelAudio（无中文）。mlx-speech 另有 Fish S2 Pro(int8)。

**在 M3 Max 上当前可直接跑的候选**（按我们的推荐排序）：Qwen3-TTS-1.7B ✅（在用）、MOSS-TTS-8B-8bit、VoxCPM2-MLX、LongCat-AudioDiT-MLX。**没有 MLX 的**：Breeze（ggml/Vulkan 未验证）、IndexTTS（PyTorch）、F5-TTS、GPT-SoVITS。

---

## 8. 许可证矩阵（商用红线）

| 等级 | 模型 |
|---|---|
| ✅ 干净（Apache/MIT） | **Qwen3-TTS、MOSS-TTS、VoxCPM2、CosyVoice3、Kokoro、Chatterbox(MIT)、Orpheus、Dia、Zonos、Spark-TTS、GLM-TTS(待核实)、Higgs v2(待核实)** |
| ⚠️ 权重受限 | **Breeze TTS 2**（BreezeBlue 研究-非商业）、**Fish S2 Pro**（Fish 研究许可）、IndexTTS（哔哩哔哩，商用需书面授权）、F5-TTS（CC-BY-NC）、Fish Speech 1.5（CC-BY-NC-SA）、XTTS v2（CPML）、ChatTTS（禁商用） |

---

## 9. 针对本项目的推荐（可执行）

**现状**：Qwen3-TTS-1.7B-CustomVoice（MLX），Apache，流式已实测（RTF 0.27），同传 L 中位 1.4–1.9s。这是很稳的基线。

**建议的 A/B 升级次序**（都是 Apache + MLX，直接可测）：
1. **MOSS-TTS**（8B-8bit 或 Nano-100M）：Seed-TTS-eval 开源最优之一、20 语、voice clone、有 Realtime 流式变体——**最值得先 A/B**。风险：8B MLX 8bit 在 M3 Max 上的 RTF 待测。
2. **VoxCPM2**（MLX 4bit/8bit）：48kHz、30 语、中文 WER 0.97/SIM 79.5、voice design+clone——**第二顺位**。风险：diffusion-AR 在 MLX 上是否流式未知。
3. **CosyVoice3**：中文方言最强、拼音纠错——**中文占比高时再加**；先确认 mlx-audio 支持。

**明确不建议进商用**：Breeze TTS 2、Fish S2 Pro（质量顶级但非商业）；IndexTTS（授权不清 + Mac 慢）。

**下一步动作**（如果做）：下载 MOSS-TTS 8B-8bit MLX → 用同传的真实译文句测 RTF/首音 → 与 Qwen3-TTS 输出并排听感 A/B → 决定是否切换。

---

## 11. 实测 A/B：Qwen3-TTS vs MOSS-TTS vs VoxCPM2（2026-09-11，M3 Max）

> 同一批同传译文句（中英各长短句）；Qwen3/VoxCPM2 走 mlx-audio，MOSS 走 mlx-speech（appautomaton int8）。均 int8/8bit。

| 指标 | **Qwen3-TTS-1.7B-CustomVoice** | **MOSS-TTS Local 1.7B** | **VoxCPM2 2B (8bit)** |
|---|---|---|---|
| 流式合成 | ✅ **逐块真流式** | ❌ 一次性整句 | ❌ 单 chunk generator（实为整句） |
| 首音频延迟 | **0.18–0.22s** | 短 2.6–3.1s / 长 8.7–9.3s | 短 2.3–2.5s / 长 5.6s |
| RTF | **0.35** | 0.78–0.80 | 0.66 |
| 采样率 | 24kHz | 24kHz | 48kHz |
| 模型加载 | 2.2s | 0.4s | 1.7s |
| 中英 | ✅ | ✅ | ✅（30 语） |
| 授权 | Apache-2.0 | Apache-2.0 | Apache-2.0 |

**结论：同传场景 Qwen3-TTS 决定性胜出，维持不切换。**
- 三家里只有 Qwen3 有真流式（首音 0.18s）；MOSS/VoxCPM2 的 MLX 移植都是一次性整句合成，短句也要 2.3s+、长句 5.6–9.3s，违反同传 ≤2s 目标。
- VoxCPM2 声学规格最好（48kHz、30 语、RTF 0.66 居中），但无流式抵消不了同传场景的硬需求。
- MOSS Local 的"缩短 TTFB"设计目标在本 MLX 移植未体现；MOSS-TTS-Realtime（180ms）与 Breeze/Fish 一样无 MLX。
- 音频存 `/tmp/ab_{qwen,moss,vox}_*.wav`（本机音频设备当前故障，afplay 报 -66681）。

**最终 TTS 选型（同传）：维持 Qwen3-TTS-1.7B-CustomVoice。** 其余三家只适合非流式/离线场景；若未来要音色克隆或方言，再看 CosyVoice3 / MOSS-TTS-Realtime 的 MLX 移植。

---

## 10. 参考来源（主源优先）
- Artificial Analysis Speech Arena（provider voices，2026-08）：Breeze/Fish/商业榜单
- BreezeBlue/Breeze-TTS-2（HF 模型卡 + LICENSE）：质量、延迟、授权
- fishaudio/fish-speech（README + 技术报告）：S2 Pro WER/RTF/TTFA、授权
- OpenBMB/VoxCPM（README）：VoxCPM2 规格、Seed-TTS-eval 表、Apache-2.0
- OpenMOSS/MOSS-TTS（README + arXiv:2603.18090）：规格、Seed-TTS-eval 表、mlx 支持、TTFB
- IndexTTS-2.5 技术报告（arXiv:2601.03888）：零样本/CV3-Eval 对比表
- QwenLM/Qwen3-TTS 官方 README：型号用途、官方 WER 表
- Blaizzy/mlx-audio README：Apple Silicon 支持模型清单
- duevan07/chinese-ai-tts-real-review（2026-06）：中文 TTS 真实口碑横评
- offlinetts / CodeSOTA / orcarouter 2026-08 综述（二手，标注了未复核）