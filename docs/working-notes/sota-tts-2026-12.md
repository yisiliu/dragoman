# 同传输出侧（TTS / 出声时机 / 延迟指标 / AEC）SOTA 调研 — 2026-12-07

> **存档说明（2026-12-10 公开发布时加）**：这是 2026-12-07 的网页调研笔记，写完后没有回改。现状和全部实测数字以 [`TECH-STACK.md`](../TECH-STACK.md) 为准。其中"我们的基线"是 2026-09-20 版 TECH-STACK 的数字。文中的文件路径是当时的目录结构；"用户""你"指项目作者（这些笔记是作者和 AI 编程助手一起工作时留下的）；提到的 `AGENTS.md`、`SPEC.md`、早期实验笔记（spike）以及 `demo-out/`、`bench-data/`、scratchpad 里的文件没有随仓库发布。

> 范围：只做网页调研，没有改代码、没有安装、没有下载模型权重（只下载了 README / 模型卡 / 论文 HTML / mlx-audio 源码包到会话临时目录用于 grep）。
> 基线：`dragoman/TECH-STACK.md`（2026-09-20 版）。更早的 `../history/tts-research-2026.md`（09-11）是上一轮 TTS 选型，本文不重复其内容，只在冲突处标注。
> 出处标记：**[源]** = 我直接读了一手文件（论文 HTML、官方 README / 模型卡、源码、release notes、PyPI 元数据）并在其中找到该句或该数；**(unverified)** = 只在搜索摘要或二手页面看到，未在一手来源核实。没找到的写"未找到"。
> 所有延迟 / RTF 数字除特别注明外都是 **NVIDIA GPU 上的厂商自报值**，没有一条是 M3 Max 实测；它们只能说明"值不值得测"，不能直接当本机预期。

## 0. 三句话结论

1. **"译文文本 → 出声"之间丢 2–3 s 不是我们独有的毛病**：Seed LiveInterpret 2.0 自己的论文里，同一模型 S2T 与 S2S 的 AL 差 0.6–1.4 s（句级）到 2.0–2.6 s（RealSI 长篇）；CMU 的独立长篇评测测得它 En→Zh 语音延迟 5.3 s。我们 EVS 4.6–5.9 s 与闭源 SOTA 的长篇语音延迟在同一量级，但指标口径不同，需要先把口径对齐（§4）再谈差距。
2. **能真正"边出译文边说"的开源模型里，同时满足 中英 + 零样本克隆 + 本机可跑 的只有三条路**：Qwen3-TTS 自身的 dual-track 逐 token 喂文本（官方只"模拟"；我们装的 mlx-audio 0.5.0 的说话人向量路径正是逐帧喂，0.6.0 起上游把它改成了整段预填）、CosyVoice 2/3 的 bistream（MLX 移植是否支持 bistream 未证实）、以及 12 月 6 日刚发布的 VoXtream3（逐词输入 + 说话中途调语速 + 单核 CPU 实时，但权重 CC BY-NC）。
3. **跨语种相似度 ~0.59 接近公开流式 S2ST 系统的水平**（S3-S2ST 0.61、SimulS2ST-Omni 0.595、X-Translator 0.673，ERes2Net 余弦，FLEURS 中英；声纹模型与我们的 CAM++ 不同，不能直接比）。没有任何一手来源给出 Qwen3-TTS / CosyVoice3 的 zh↔en **跨语种 SIM**——公开的跨语种表只报 WER/CER。而且跨语种 SIM 与口音是一条 trade-off 曲线（§1.3），单纯把 SIM 拉高会把参考音的口音一起带过去。

---

## 候选表

列说明：增量文本 = 模型/运行时是否支持译文逐 token（或逐词）送入；首包 = 厂商自报首包延迟及硬件；跨语种 SIM = 一手来源里的 zh↔en 跨语种说话人相似度（几乎都没有）；同语种 SIM 为 Seed-TTS-eval test-zh / test-en。

| 模型 | 发布 | 许可（权重） | 规模 | zh / en | 增量文本输入 | 首包（硬件） | 同语种 SIM zh / en | 跨语种 SIM | 语速 / 时长控制 | Apple Silicon 运行时 | 来源 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| **Qwen3-TTS-12Hz-1.7B-Base**（现用） | 2026-01-22 | Apache-2.0 | 1.7B | ✓ / ✓（10 语） | 架构支持（dual-track，每帧一个文本 token）；官方代码"只模拟"；VoxServe（CUDA）实现了真增量 | 101 ms（内部 vLLM，硬件未写明，并发 1；RTF 0.313） | 0.770 / 0.714（Confucius4 卡的第三方评测） | 未找到（论文表 7 只报 WER：zh→en 2.77、en→zh 4.77） | 无（Base 不支持 instruct；mlx-audio 0.6.9 仍不实现 `speed`） | mlx-audio（在用）；speech-swift 有 MLX + CoreML 版（性能未核实） | [论文](https://arxiv.org/html/2601.15621) · [官方代码](https://github.com/QwenLM/Qwen3-TTS/blob/main/qwen_tts/inference/qwen3_tts_model.py) · [Confucius4 卡](https://huggingface.co/netease-youdao/Confucius4-TTS) |
| **VoXtream3** | 2026-12-06 | **CC BY-NC 4.0**（代码 MIT） | 473M | ✓（`cmn`）/ ✓（80 语） | **✓ 原生**：逐词送入、逐帧出声（`--full-stream` / `text_generator`） | 20 ms，RTF 0.091（RTX 3090） | 未找到（论文"coming soon"） | 未找到；参考音任意语种、不读逐字稿 | **✓ 说话中途可改**（目标音节/秒） | 无 MLX；**GGUF q8_0 + llama.cpp 单核 CPU 实时**（官方说法，未注明 CPU 型号）；需 espeak-ng | [README](https://github.com/herimor/voxtream) · [模型卡](https://huggingface.co/herimor/voxtream3) |
| **Fun-CosyVoice3-0.5B-2512** | 2025-12 | Apache-2.0 | 0.5B | ✓ / ✓（9 语 + 18 方言） | **✓ bistream**（文本生成器作输入；LM 序列按 N:M 文本:语音 token 交错） | "低至 150 ms"（硬件、口径未写） | 0.780 / 0.718 | 未找到（跨语种只有 WER：见 §1.3） | instruct 里可写语速（非数值） | mlx-audio-plus、speech-swift（MLX）；**bistream 在 MLX 上是否可用未证实**；官方 PyTorch MPS 有 float64 问题 (unverified) | [README](https://github.com/FunAudioLLM/CosyVoice) · [CosyVoice 2 论文](https://arxiv.org/html/2412.10117) |
| MOSS-TTS-Realtime | 2026-02 前后 | Apache-2.0 | 1.7B + 0.2B | ✓ / ✓ | ✓（"naturally support streaming text input"） | 180 ms TTFB (unverified，一手文件里没找到这个数) | 未找到 | 未找到 | 未找到 | **未找到**（mlx-audio 只有 MOSS-TTS / Local / Nano / delay，没有 Realtime） | [模型说明](https://github.com/OpenMOSS/MOSS-TTS/blob/main/moss_tts_realtime/README.md) |
| FlashTTS（ASLP） | 2026-06 | Apache-2.0 | 未核实 | ✓ / ✓ | ✓（lagged multi-track） | 325 ms（MTP-3，2-NFE；RTF 0.632；硬件未在摘录中） | SIM 0.695（其流式测试，WER 18.8，数据集口径未核实） | 未找到 | 未找到 | 未找到 | [论文](https://arxiv.org/html/2606.09141) · [README](https://github.com/ASLP-lab/FlashTTS) |
| Confucius4-TTS（有道） | 2026-08 | Apache-2.0 | 未核实 | ✓ / ✓（14 语） | ✗（T2S + flow-matching + BigVGAN；官方有流式**输出**） | 未找到 | 0.765 / 0.700 | 未找到（跨语种只有 CER/WER：zh→en 3.19、en→zh 6.16，CV3-eval） | 未找到 | **mlx-audio ✓**（fp32 / int8；按句切段，非流式） | [模型卡](https://huggingface.co/netease-youdao/Confucius4-TTS) · [论文](https://arxiv.org/abs/2608.11650) |
| ZONOS3-Mini（Zyphra） | 2026-11（mlx-audio 0.6.6 加入） | Apache-2.0 | 800M，~100M 激活 | ✓ / ✓ | ✗ | 80 ms（H100，8 并发中位） | 未找到（自家 ZTTS2-Eval 综合分） | 未找到；克隆不需要逐字稿 | **✓** `speed` + speaking-rate 条件（字节/秒，30 档） | **mlx-audio 0.6.6+ ✓（流式）**；官方称"手机和笔记本实时" | [模型卡](https://huggingface.co/Zyphra/ZONOS3-Mini) · [mlx README](https://github.com/Neywa-Labs/mlx-audio/blob/main/mlx_audio/tts/models/zonos3/README.md) |
| Breeze TTS 2 | 2026-08-25 | **研究 / 非商用** | mlx 文档写 1B（上一轮笔记写 3B，未核实哪个对） | ✓ / ✓ | ✗ | <40 ms TTFA，RTF 0.32（H100，warm fast path） | 未找到 | 未找到 | 通过 instruct（"Speak slowly…"） | **mlx-audio 0.5.1+ ✓（流式）** | [模型卡](https://huggingface.co/BreezeBlue/Breeze-TTS-2) · [mlx 文档](https://github.com/Neywa-Labs/mlx-audio/blob/main/docs/models/tts/breeze-tts.md) |
| IndexTTS-2 / 2.5 | 2025-09 / 2026-08-10 | bilibili Model Use License | 1.5B（CosyVoice 表） | ✓ / ✓ | ✗ | 未找到 | 0.765 / 0.706（CosyVoice README 表，IndexTTS2） | 未找到 | **✓** 2.5：`duration_factor` 0.5–2.0× | mlx-audio 有 `indextts`（看代码是 GPT2 + Conformer + BigVGAN，版本未核实，非流式） | [README](https://github.com/index-tts/index-tts) |
| Ming-3.0-tts-0.5B（蚂蚁） | 2026-10（mlx-audio 0.6.1） | MIT | 0.5B | ✓ / ✓（7 语） | ✗（mlx 里 `stream=True` 按文本片段出结果） | 未找到 | 模型卡有表，未摘录 | 未找到 | ✓ 慢速 / 中速 / 快速 三档 | **mlx-audio ✓** | [模型卡](https://huggingface.co/inclusionAI/Ming-3.0-tts-0.5B) |
| VoxCPM2 | 2026-06 | Apache-2.0 | 2B | ✓ / ✓（30 语） | ✗ | RTF ~0.3（RTX 4090）；**RTF ~1.76（M4 Pro / Metal，llama.cpp-omni Q8）** | 0.793 / 0.752（Confucius4 卡） | 未找到（zh→en WER 3.84） | instruct | mlx-audio ✓（我们 09-11 实测整句合成、RTF 0.66） | [README](https://github.com/OpenBMB/VoxCPM) |
| FireRedTTS-2 | 2025-09 | Apache-2.0（徽章） | 1.5B | ✓ / ✓ | 文本-语音交错、"逐句"生成 | 140 ms（L20 GPU） | 0.732 / 0.665（CosyVoice README 表） | 未找到（声称支持跨语种克隆） | 未找到 | 未找到 | [README](https://github.com/FireRedTeam/FireRedTTS2) |
| VibeVoice-Realtime-0.5B | 2025-12 | MIT | 0.5B | ✗（"English only"）/ ✓ | ✓（streaming text input） | ~300 ms（硬件未写） | – / 0.633（CosyVoice 表） | – | 未找到 | mlx-audio `vibevoice`（0.5.1 加流式） | [模型卡](https://huggingface.co/microsoft/VibeVoice-Realtime-0.5B) |
| Kyutai TTS 1.6B | 2025-07 | CC-BY-4.0 | 1.8B | ✗ / ✓（英法） | ✓（delayed streams） | 未摘录 | – | – | – | MLX ✓ | [模型卡](https://huggingface.co/kyutai/tts-1.6b-en_fr) |
| Fish S2 Pro / Drama 3 | 2026 | Fish Research License / Community License | 4B / 35B-A3B | ✓ / ✓ | ✗ | 未摘录 | 0.737 / 0.643（S2，Confucius4 卡） | 未找到 | inline 标签 | mlx-audio ✓（S2 流式 0.5.9；Drama 3 0.6.0） | [README](https://github.com/fishaudio/fish-speech) |
| Higgs Audio v3 | 2026 | 研究 / 非商用 | 4B | ✓ / ✓（100 语） | ✗ | 未摘录 | 未摘录 | 未找到 | `speed_slow / fast` 等标签 | mlx-audio ✓（非流式） | [模型卡](https://huggingface.co/bosonai/higgs-audio-v3-tts-4b) |
| Chatterbox Multilingual V3 | 2026（**8 月起停止维护**） | MIT | 0.5B | ✓(23 语，未逐一核实) / ✓ | ✗ | 未找到 | 未找到 | 声称跨语种更稳，无数字 | 未找到 | mlx-audio ✓（非流式） | [README](https://github.com/resemble-ai/chatterbox) |
| Marvis / Sesame CSM / Kokoro | – | Apache 系 | 250M / 1B / 82M | Marvis、CSM 仅英文；Kokoro 有中文但**不能克隆** | – | – | – | – | Kokoro 有 `speed` | mlx-audio ✓ | [Marvis](https://github.com/Marvis-Labs/marvis-tts) · [Kokoro](https://huggingface.co/hexgrad/Kokoro-82M) |

用户点名但**形态与描述不符或不存在**的：
- "Qwen3-TTS 后继"：没有找到 Qwen3.5-TTS / Qwen4-TTS 开放权重。7 月的 Qwen-Audio-3.0-TTS 是百炼上的托管模型（Flash / Plus），不放权重 (unverified，仅搜索摘要)。官方仓库 News 仍只有 2026-01-22 一条 [源](https://github.com/QwenLM/Qwen3-TTS)。
- "CosyVoice 4 / 3.5"、"IndexTTS-3"、"FireRedTTS-3"、"VoxCPM3"：未找到。MOSS-TTS 2.0 在官方 News 里仍是 "coming soon"（2026-04-29）[源](https://github.com/OpenMOSS/MOSS-TTS)。
- "OpenAudio S1"：本轮未单独核实，现行旗舰是 S2 Pro / Drama 3。
- "F5-TTS 衍生"：X-Voice（0.4B，30 语，F5-TTS 扩展，免逐字稿跨语种克隆）[源](https://arxiv.org/abs/2605.05611)；flow-matching 非流式，不适合同传。

---

## 1. 文本流式输入的 TTS

### 1.1 三种"逐 token 喂文本"的结构，以及各自的坑

**(a) 并行双轨（Qwen3-TTS）。** 论文原话："Qwen3-TTS employs a dual-track representation by concatenating textual and acoustic tokens along the channel axis. Upon receiving a textual token, the model immediately predicts the corresponding acoustic tokens" [源](https://arxiv.org/html/2601.15621)。即每个 12.5 Hz 声学帧的输入 = 一个文本 token 嵌入 + 上一帧声学码嵌入。
- 官方实现的现状：`non_streaming_mode` 的 docstring 写的是 "this option currently only simulates streaming text input when set to `false`, rather than enabling true streaming input or streaming generation" [源](https://github.com/QwenLM/Qwen3-TTS/blob/main/qwen_tts/inference/qwen3_tts_model.py)。`generate_voice_clone` 默认 `non_streaming_mode=False`（即默认走"模拟流式文本"的序列排布），CustomVoice / VoiceDesign 默认 `True`。
- mlx-audio 的现状——**两个版本行为不同，都是我直接读源码核对的**：
  - **我们装的 0.5.0**（`asr-cn` 环境 site-packages 里的 `qwen3_tts.py`）：**说话人向量路径**（我们跨语种用的那条，`_prepare_generation_inputs`）把文本放进 `trailing_text_hidden`，生成循环每帧取一个（`trailing_idx += 1`），取完后喂 `tts_pad`。即**第 t 帧时模型只见过前 ~t 个文本 token**——结构上已经是增量的，只是我们一次性把整段文本给了它。**ICL 路径**（同语种）则是整段预填（源码注释 "Non-streaming mode overlay (matching official Qwen3-TTS non_streaming_mode=True)"），不是增量的。
  - **0.6.9 main**（[源](https://github.com/Neywa-Labs/mlx-audio/blob/main/mlx_audio/tts/models/qwen3_tts/qwen3_tts.py)）：`_prepare_generation_inputs` 改成把 `full_text_embed` 整段拼进预填、返回 `trailing_text_hidden = tts_pad_embed`；ICL 路径同样整段预填。也就是说**上游已经没有逐帧喂文本的路径了**。#1036 的描述里说保留了 `non_streaming_mode=False` 的旧行为开关，但 main 的 qwen3_tts 目录里已经 grep 不到这个参数（后来被重构掉了，具体是哪个提交未查）。
  - 推论：要做增量喂文本，参考实现是 0.5.0 的那段循环，而且之后得自己维护；同语种 ICL 要增量还得另写官方流式 ICL 的交错排布。
- 关键约束（我根据代码推的，未实验）：文本以 12.5 token/s 被消耗，而语音只有约 3–5 token/s，所以**文本永远跑在声音前面**——一个 10 token 的小句在前 0.8 s 的帧里就被吃完，说完却要 2–3 s。增量喂的好处是"第一个词到了就能开口"，代价是"文本断供时必须暂停自回归循环"，而暂停点上模型内部已经读过后面的词。VoxServe 的说明印证了这一点："The main challenge arises when audio generation outpaces incoming text"，它用自定义调度器解决，支持 Base / CustomVoice / VoiceDesign，H100 上 TTFA 低至 40 ms（WebFetch 摘要转述，[源](https://vox-serve.github.io/2026/02/09/qwen3-tts-support.html)，原文未逐字核对）。VoxServe 是 CUDA 栈，本机不能直接用。

**(b) 串行交错（CosyVoice 2/3 bistream）。** "we mix up the text and speech tokens in a pre-defined ratio of N:M, i.e. every N text tokens are followed by M speech tokens… If the next token is a text token, the model is expected to predict a filling token" [源](https://arxiv.org/html/2412.10117)。官方示例：`inference_zero_shot(text_generator(), …)`，注释 "bistream usage, you can use generator as input, this is useful when using text llm model as input" [源](https://github.com/FunAudioLLM/CosyVoice/blob/main/example.py)。要攒够 N 个文本 token 才出第一批语音 token，之后还有 flow-matching + vocoder。
- 风险有一手证据：《Prosodic Boundary-Aware Streaming Generation for LLM-Based TTS with Streaming Text Input》（2026-03）以"CosyVoice-Style interleaved"为基线，报告长文本 WER 71.0% → 其方法 4.8%，并称该方案有 "unnatural prosody due to missing lookahead and long-form collapse due to unbounded context"；其表 1 里 interleaved 基线 RTF 0.843 / TTFA 1414 ms（其实验设置，块 5 词）[源](https://arxiv.org/html/2603.06444)。这是别人复现的基线，不是官方模型的数字，但说明 bistream 在长流上需要自己管上下文窗口。同一篇也点名 "the streaming version of Qwen3-TTS adopts a comparable interleaved structure, albeit arranging text and speech tokens in parallel"（搜索摘要转述，(unverified)）。

**(c) 为全流式专门训练（VoXtream 系、Kyutai DSM、VibeVoice-Realtime、MOSS-TTS-Realtime、FlashTTS）。** 这些模型训练时就带有限的文本前瞻。VoXtream2 论文在 10 / 20 / 40 token/s 的输入速率下测鲁棒性，并给出"前瞻从默认加到 5 个音素，WER 明显降但首包延迟翻倍以上"的 trade-off [源](https://arxiv.org/html/2603.13518)。其中中英都支持的只有 VoXtream3、MOSS-TTS-Realtime、FlashTTS；有 Apple Silicon 路径的只有 VoXtream3（CPU / GGUF）。

### 1.2 VoXtream3（12-06 发布，最贴题的新东西）

[源：README](https://github.com/herimor/voxtream)、[模型卡](https://huggingface.co/herimor/voxtream3)、[HF 文件列表 API](https://huggingface.co/api/models/herimor/voxtream3/tree/main)
- "text goes in word by word and audio comes out frame by frame. The first audio packet comes after 20 ms, and generation runs more than 10x faster than real time on an RTX 3090 GPU"；基准表：VoXtream3 / RTX3090 / FPL 20 ms / RTF 0.091。
- "Dynamic speaking-rate control: duration distribution guidance follows a target rate in syllables per second, and the target can change mid-utterance."——这是本轮找到的**唯一**一个开源、支持中文、能在一句话中途改语速的模型，正好对应"积压时加速追赶"。
- "CPU inference: real-time streaming on a single CPU core with GGUF (q8_0) and llama.cpp."——CPU 型号未写。对我们的意义：TTS 可以离开 GPU，不再和 MT / R2T2 争（TECH-STACK 里 GPU 争用是 R2T2 不能设默认的原因）。
- 参考音 3–15 s、任意语种、**不读逐字稿**（"its text is never read, so a voice speaks a language it was not recorded in"）。
- 473M 参数（HF API：BF16 472,645,632）；CPU 包 = 4 个 GGUF（共 ~330 MB）+ `model_cpu.safetensors` 340 MB；24 kHz Mimi。
- 中文前端：pypinyin + jieba + 变调。英文前端要系统装 **espeak-ng**（`brew install espeak-ng`）；CPU 推理要 `llama-cpp-python`（"pip may compile from source"）。
- **硬伤**：权重 **CC BY-NC 4.0**（"due to constraints from their training data (e.g., Emilia)"）；论文 "coming soon"，**没有任何公开的中文 CER / SIM / 跨语种数字**；发布才 1 天；VoXtream2 论文自述 "not fully disentangled from the speaking rate of the acoustic prompt…prompts with a slow speaking rate tend to increase WER when generating fast speech" [源](https://arxiv.org/html/2603.13518)。

### 1.3 跨语种克隆相似度：公开数字很少，而且指标本身有陷阱

- **TTS 模型侧**：Qwen3-TTS 论文表 7、Confucius4-TTS 卡的 CV3-eval / X-Voice 表，跨语种**都只报 WER/CER，不报 SIM**。可引用的只有内容一致性：
  - Qwen3-TTS 论文（Cross-Lingual benchmark）：zh→en WER 2.77（12Hz-1.7B-Base）vs CosyVoice3 2.98、CosyVoice2 6.47；en→zh 4.77 vs 5.09 vs 13.5 [源](https://arxiv.org/html/2601.15621)。
  - Confucius4-TTS 卡（CV3-eval cross-lingual）：zh→en WER — Confucius4 3.19 / OmniVoice 3.72 / VoxCPM2 3.84 / CosyVoice3-1.5B 5.39 / CosyVoice3-0.5B 6.83；en→zh CER — 6.16 / 6.53 / 6.29 / 8.01 / 8.48 [源](https://huggingface.co/netease-youdao/Confucius4-TTS)。**注意两家对 CosyVoice3 的数字对不上**（2.98 vs 6.83），评测集版本或模型版本不同，不能混用。
  - Confucius4 论文有人工评测（zh→en、en→zh、zh→ko、zh→ja，盲评排名）：Confucius4 在音色相似度和自然度上四个方向都排第一或第二，zh→en 综合第一是 VoxCPM2 [源](https://arxiv.org/html/2608.11650)。排名表里没有 Qwen3-TTS 的具体名次摘录，未进一步核对。
- **流式 S2ST 系统侧（有中英跨语种 SIM）**：S3-S2ST 论文表 2，FLEURS 中英双向平均，SIM = 源语音与输出语音的 ERes2Net 余弦：S3-S2ST 0.608–0.610、SimulS2ST-Omni(m2) 0.595、X-Translator 0.673、Hy-SimulMT 0.394–0.400、SeamlessStreaming 0.034 [源](https://arxiv.org/html/2610.36777v3)。Hibiki-Zero（法→英等，WavLM-Large 余弦 ×100）：短句 49.5、长篇 61.3，Seamless 19–24 / 36–48 [源](https://arxiv.org/html/2602.11072)。
  → 我们真人参考、跨语种 0.59（CAM++）落在这些数字中间。**声纹模型不同（CAM++ / ERes2Net / WavLM），只能说量级相当，不能说持平。**
- **口音—身份 trade-off**：《Accent Analogy Guidance》（2026-09）指出 "the accent of the reference leaks into the target speech"，并把各种调参看作同一条"身份—口音"曲线上的移动；例：OmniVoice ko→en 默认设置 SIM 0.651 / 口音分 2.54，调到口音 3.51 时 SIM 掉到 0.429 [源](https://arxiv.org/html/2609.29123)。含义：跨语种 SIM 高，可能只是把中文口音带进了英文。**评跨语种克隆要同时看口音 / 可懂度（合成音回过 ASR 的 WER），不能只看余弦。** 这也解释了我们"ICL 跨语种最差段 0.27、说话人向量稳得多"的现象——ICL 把参考语言的韵律一起续写了。
- 免逐字稿的克隆（Confucius4、X-Voice、VoXtream3、ZONOS3-Mini）是 2026 下半年的共同方向，理由就是跨语种时逐字稿帮倒忙 [源](https://arxiv.org/abs/2608.11650)。我们的 `clone_setup()` 跨语种丢逐字稿，与这个方向一致。

### 1.4 语速 / 时长控制

| 手段 | 谁有 | 来源 |
|---|---|---|
| 说话中途改目标语速（音节/秒） | VoXtream2 / 2.5 / 3 | [README](https://github.com/herimor/voxtream) |
| 数值时长因子 | IndexTTS-2.5 `duration_factor` 0.5–2.0×；IndexTTS-2 论文的"精确时长"功能在发布版里 "not yet enabled" | [README](https://github.com/index-tts/index-tts) |
| 语速条件 / `speed` 参数 | ZONOS3-Mini（speaking rate，UTF-8 字节/秒，30 档）；Kokoro；Reverb（无中文）；TADA（无中文） | [模型卡](https://huggingface.co/Zyphra/ZONOS3-Mini) |
| 档位 / 指令 | Ming-3.0（慢/中/快）、Higgs v3（`speed_fast` 等标签）、Breeze / CosyVoice3 / VoxCPM2（instruct 文本） | 各模型卡 |
| 没有 | Qwen3-TTS Base（instruct 只在 CustomVoice / VoiceDesign）；mlx-audio 0.6.9 的 `speed` 仍是 "not directly supported yet" | [源码](https://github.com/Neywa-Labs/mlx-audio/blob/main/mlx_audio/tts/models/qwen3_tts/qwen3_tts.py) |

模型外的时间拉伸：我们离线路径已用 ffmpeg atempo ≤1.3。PyPI 上的实时 TSM 库：`audiotsm` 0.1.2（MIT，"real-time audio time-scale modification"，最后发布 2017-09）、`pyrubberband` 0.4.0（ISC 封装，底层 Rubber Band 是 GPL / 商业双许可——后半句是我的记忆，(unverified)）、`pytsmod` 0.3.8（GPL-3.0）[源：PyPI JSON](https://pypi.org/pypi/audiotsm/json)。没有找到比较"模型级语速 vs 时间拉伸"在同传场景下可懂度的论文。

---

## 2. mlx-audio 0.5.0 之后（到 0.6.9，2026-11-30）

来源：GitHub Releases API（[releases](https://github.com/Neywa-Labs/mlx-audio/releases)）和 main 分支源码。**仓库已从 `Blaizzy/mlx-audio` 迁到 `Neywa-Labs/mlx-audio`**（API 301 跳转；0.6.5 的 #1123 "Update MLX-Audio branding for Neywa Labs"）。

### 2.1 Qwen3-TTS 相关改动（全部在我们现用的 0.5.0 之后）

| 版本 | PR | 内容 | 与我们的关系 |
|---|---|---|---|
| 0.5.1 | [#914](https://github.com/Neywa-Labs/mlx-audio/pull/914) | "ICL cloning penalized every past token, accelerating pace over long generations"，改为只惩罚最近窗口 | 我们 ICL + rep_penalty 1.8，正是受影响的配置 |
| 0.5.1 | #897 / #895 | EOS 不再豁免 top-k/top-p；Base 模型传 `voice` 会报错而不是静默忽略 | 行为变化，升级要回归 |
| 0.5.9 | [#1003](https://github.com/Neywa-Labs/mlx-audio/pull/1003) | 流式解码在每个块边界把 ConvTranspose 的 bias 加了两次。随机码 48 帧：与整段解码的最大绝对差 1.04 → 2.9e-5（满幅 1.0）；真实语音上 "mostly in the first ~8 frames of each utterance (up to 0.21 at 2-frame chunks)" | 我们 `stream=True` 逐块播放，**每个单元开头 ~0.64 s 都带这个失真** |
| 0.6.0 | [#1036](https://github.com/Neywa-Labs/mlx-audio/pull/1036) | 非 ICL 路径默认改为整段文本预填。PR 的测量：原来每帧一个文本 token 时，同一文本、不同随机种子的时长能差一倍（种子 23：18.32 s → 9.04 s；种子 42：17.12 s → 8.96 s；对照种子 2：8.16 → 8.88 s；M5 / 16 GB，1.7B-CustomVoice-8bit，temp 0.85） | **两层含义**：① 我们跨语种的说话人向量路径在 0.5.0 上走的正是这个"逐帧喂"的旧模式，可能偶发说得很慢（PR 测的是 CustomVoice + temp 0.85，我们是 Base + temp 0.2，是否同样受影响**未测**）——慢一倍会直接变成积压；② 它是 §1.1(a) 增量喂文本方案的直接风险证据 |
| 0.6.0 | #995 / #1043 | server 与默认采样参数改用模型自带 generation config | 我们显式传 temp 0.2，影响小 |
| 0.6.4 | [#1096](https://github.com/Neywa-Labs/mlx-audio/pull/1096) | ICL + `stream=True` 时流式解码器从空状态起步，"the first ~0.5 s of streamed audio differs… the first word sometimes comes out at a different pitch/timbre"；修复 = 用参考码尾部 25 帧预热。#1067 的测量：前 0.5 s 的 log-spectral distance 中位 0.486 → 0.172 | 我们每个播报单元都是一次独立的 ICL 流式合成，单元长 1–4 s，**前 0.5 s 音色不对占比很大**；可能拉低了 tts_bench 的相似度和最差段 |
| 0.6.5 | [#1117](https://github.com/Neywa-Labs/mlx-audio/pull/1117) | 语音解码器忽略了 `sliding_window`（72 帧 = 5.76 s）；修后与 PyTorch 解码器在 13.4 s 样本上 relL2 0.25 → 3e-6 | 只影响 >5.76 s 的单元，我们少见 |
| 0.6.5 | #1116 | 裁剪时保留首码本 id 为 0 的帧 | 尾部裁剪相关，需回归我们的"尾部噪声裁剪" |
| 0.6.8 | [#1118](https://github.com/Neywa-Labs/mlx-audio/pull/1118) | `Qwen3TTSBatchSession`（continuous batching）不再每步合并 / 拆分 KV：1.7B-Base-8bit、40 句、M2 Pro：8 槽 37–42 → 53–57 tok/s，32 槽 52–57 → 89–91 tok/s | 批处理是吞吐优化；对单路同传无直接收益，但意味着可以并发合成相邻两个单元 |
| 0.6.9 | #1234 | 能加载嵌入层也量化的 checkpoint | – |

**没有发生的事**：
- **`speed` 仍未实现**。0.6.9 源码 docstring 仍是 "speed: Speech speed factor (not directly supported yet)"，批处理入口遇到 `speed not in (None, 1.0)` 直接判不支持 [源](https://github.com/Neywa-Labs/mlx-audio/blob/main/mlx_audio/tts/models/qwen3_tts/qwen3_tts.py)。
- **没有流式文本输入 API，而且方向相反**：0.6.0 把仅有的逐帧喂文本路径改成了整段预填（见上表 #1036 与 §1.1a）。在整个源码包里 grep `text_stream|streaming text|incremental text|feed_text|push_text|text_queue…`，TTS 目录下只有 chatterbox_turbo 一处无关命中；命中的都在 STS / STT。
- `generate()` 的 `streaming_interval` 默认值是 2.0 s（= 25 帧才出第一块）；文档示例用 0.32 s。我们 `tts_worker.py` 是显式传 `self.interval` 的，不受默认值影响。

### 2.2 0.5.0 之后新增的 TTS 模型

Breeze-TTS-2（0.5.1）、Audio8-TTS-Preview（0.5.1）/ Realistic 0.6B（0.6.4）、VibeVoice 流式生成（0.5.1）、rumik-oss 1（0.5.4，印度语）、Irodori MeanFlow（0.5.5）/ v4-Large（0.5.9，日语）、Fish S2 Pro 流式（0.5.9）、Fish Audio Drama 3（0.6.0，35B-A3B）、Ming-3.0-tts-0.5B 与 Gradium Phonon TTS（0.6.1，Phonon 仅英文）、Ming 3.0 Tiny（0.6.2）、Maya-2 Native（0.6.3，印度语 + 英）、ZONOS3-Mini（0.6.6）、Reverb（0.6.7，欧洲语言）。Confucius4-TTS 与 IndexTTS 已在 main 的模型目录里，但 0.5.1–0.6.9 的 release notes 里只有它们的修复条目，**加入版本未找到**。
官方 TTS 对比表（`docs/models/tts/index.md`）里同时标 "Voice Cloning: Yes" 和 "Streaming: Yes" 且支持中英的：Qwen3-TTS、Breeze TTS 2、Fish Audio Drama 3（ZONOS3-Mini 的 README 写支持流式和克隆，但没进这张表）。

---

## 3. 已发表的同传 S2ST 系统怎么决定"什么时候开口"

### 3.1 时机 / 切块策略

| 系统 | 输出侧怎么做 | 来源 |
|---|---|---|
| **Hibiki / Hibiki-Zero**（Kyutai） | 没有显式策略。多流自回归：模型同时输出"内心独白"文本流和音频码流；训练数据里按词级对齐**往目标语音里插静音**，模型学会"该等就沉默"。Hibiki-Zero 用句级对齐 + "natural pauses TTS" 造数据，再用 GRPO 强化学习压延迟 | [Hibiki](https://arxiv.org/html/2502.03382) · [Hibiki-Zero](https://arxiv.org/html/2602.11072) |
| **Seed LiveInterpret 2.0** | 端到端双工 LLM，自回归输出（可选的）文本 token + 音频 token；RL 奖励里有 **Time Compliance Reward**：`clip(1 − (1/c)·max(0, Time(y)/Time(y*) − 1), −1, 1)`，惩罚译音时长超过参考时长——也就是把"别说得比原话长"直接训进模型。论文还记录了 reward hacking（模型为拿时间分走捷径） | [论文](https://arxiv.org/html/2507.17527) |
| **S3-S2ST**（上交 / 阿里，2026-10） | Thinker–Talker；640 ms 输入网格上由辅助分类器做 READ / WRITE，阈值可调；**playback-adaptive**："playback adaptation further uses buffered speech to wait for useful context without delaying the initial commitment"——播放缓冲里还有存货时，就多等一点上下文再提交 | [论文](https://arxiv.org/html/2610.36777v3) |
| **SimulS2ST-Omni**（2026-07） | Thinker–Talker + 显式轨迹监督。附录 J 列了三类失败：块边界拼接伪影（"a short transient click or spectral discontinuity at chunk boundaries, most audible at the utterance onset"）、强制对齐错误、过早输出 | [论文](https://arxiv.org/html/2607.19810) |
| **SimulU**（2026-03，免训练） | 用预训练端到端模型的 cross-attention 选输出。**合成时把整个文本历史都给 T2U，再用 text-unit cross-attention 只截取新增假设对应的那段语音**："the whole text history is provided in this phase, as we found it dramatically improves the synthesized speech" | [论文](https://arxiv.org/html/2603.16924) |
| **Learning When to Speak**（2023，级联 + 离线模型） | 四种"何时说"策略对 Greedy(wait-k) 基线，称达到离线精度、延迟增幅很小 | [摘要](https://arxiv.org/abs/2306.01201) |
| **StreamSpeech**（2024） | 多任务 + CTC 对齐决定 READ / WRITE，单元级生成 | [论文](https://arxiv.org/html/2406.03049) |
| **DIAL-S2ST**（2026-10） | 给 Hibiki 加一个可调 LoRA 尺度做推理期延迟旋钮（法→英） | [摘要](https://arxiv.org/abs/2610.32214) |

对级联系统可借鉴的三点：
1. **韵律衔接的现成做法是"带历史重合成、只取新增段"**（SimulU）。对应到我们：合成单元 k 时把单元 k−1 的文本（及其已生成的码）作为前缀条件，只播放新增部分。这与被我们关掉的 `context_chain` 不同——context_chain 是把上一段**合成音当参考音**（音色漂移 0.015–0.035/段），而这里参考音始终是原始参考，历史只进文本 / 码上下文。MOSS-TTS-Realtime 的"多轮上下文"、VoxCPM2 的 continuation 是同一思路。**没有找到量化"分段独立合成 vs 带历史合成"韵律差异的公开数字**；SimulS2ST-Omni 只定性描述了边界伪影。
2. **播放缓冲感知的提交阈值**（S3-S2ST）：缓冲空 → 尽快提交；缓冲里还有 >X 秒 → 多等。我们的 `SpeechChunker` 现在是固定的"标点 + 最小长度 / 上限"，不看待播队列。这是纯策略层改动，不需要换模型。
3. **训练期就约束时长**（Seed 的时间合规奖励；Zheng et al. 2020 的 Self-Adaptive Translation："flexibly adjusts the length of translations to accommodate different source speech rates"，中↔英，[源](https://arxiv.org/html/2010.10048)）。公开系统解决"积压"的主流手段是**让译文变短**，而不是把声音放快。没有找到用时间拉伸追赶并报告效果的论文——"未找到"，不是"没人做"。

### 3.2 追赶：语速自适应

- 模型级：只有 VoXtream（中途改目标语速）、IndexTTS-2.5（整段因子）、ZONOS3-Mini（条件）可用；见 §1.4。
- 延迟累积是公认问题：CMU 长篇评测 "on long speech, both systems exhibit increasingly larger ending offsets as more input speech arrives, with the only exception being Seed LiveInterpret 2.0 on the En→Zh direction" [源](https://arxiv.org/html/2606.15059)。我们的积压门（斜率 ≤0.05 s/s）就是在防这个。
- Seed 论文附录的人工评分表把语速单列一项，并给了延迟分档：<3 s = 5 分，3–5 s = 4 分，5–7 s = 3 分，7–9 s = 2 分，≥10 s = 1 分 [源](https://arxiv.org/html/2507.17527)。

### 3.3 人类同传的 EVS 作为标尺

- PLOS One 2025（Chinese–English 带稿同传，眼动，15 名职业译员 + 30 名学员，三档语速）：职业译员平均 EVS 从慢速任务的 **5307.87 ms（SD 2101.44）** 降到快速任务的 **3500.05 ms（SD 1095.08）**；学员 8333.41 → 3908.24 ms [源](https://pmc.ncbi.nlm.nih.gov/articles/PMC12225871/)（全文经 Europe PMC XML 接口读取）。
- 同文的文献综述表：2002 年研究（8 名职业译员）"Average EVS = 3 seconds; Longer EVS (>4 seconds) associated with low accuracy output"；2001 年带稿 / 不带稿 EVS 2.5–10.2 s；2020 年 54 名新手 SI 平均 2.821 s；2022 年英→中带稿 9 名职业译员 EVS 平均 6.002 s；"Chang observed that EVS exceeding 5 seconds correlated with increased disfluencies, errors and omissions in Chinese-English SI"。
- Zheng et al. 2020 引言把人工同传概括为 "3 to 5 seconds delay" [源](https://arxiv.org/html/2010.10048)。Su (2020) 英→中 新手 0.93–3.25 s / 职业 1.17–3.93 s、Timarová et al. (2011) 4.1 s：只在搜索摘要里看到，(unverified)。
- 结论：**"2–4 s"对应的是不带稿、短 EVS 文献的均值区间；中英、带稿、真实语速下职业译员是 3.5–5.3 s。** 这些 EVS 是"源词 → 对应译词"的滞后，和我们按"单元首段源文 → 首个出声"算的 EVS 最接近，但人工研究是逐词 / 逐句对齐后取平均。

---

## 4. 语音输出的延迟指标（2025–2026 论文用法）

| 指标 | 定义 | 用在哪 | 来源 |
|---|---|---|---|
| **StartOffset** | 第一帧目标语音的出现时刻 `t_1`（从源语音开始计） | SimulEval；StreamSpeech；S3-S2ST 用 computation-aware 版："elapsed time from the start of real-time source replay to the first nonempty audio packet, including source waiting and online computation" | [SimulEval 源码](https://github.com/facebookresearch/SimulEval/blob/main/simuleval/evaluator/scorers/latency_scorer.py) · [StreamSpeech](https://arxiv.org/html/2406.03049) |
| **EndOffset** | 最后一帧目标语音结束时刻 − 源语音时长（SimulEval 对语音输出取 `start + duration` 的最后一个） | SimulEval；Hibiki："time difference between the end of the last generated word and the end of the last word from the source" | 同上 · [Hibiki-Zero](https://arxiv.org/html/2602.11072) |
| **ATD**（Average Token Delay） | `ATD = (1/|y|) Σ_t (T(y_t) − T(x_a(t)))`，`T(·)` 是 token 的**结束**时刻；语音按 **0.3 s 一个子段**切（"assuming one word is uttered in 0.3 seconds"）；前面输出过长会把后面 token 的对应源位置往前推，所以**会惩罚啰嗦的长输出**，AL / LAAL 不会 | IWSLT S2S 赛道；SimulEval `ATD`（`SRC_TOKEN_LEN = TGT_TOKEN_LEN = 300` ms） | [Kano et al.](https://arxiv.org/html/2211.13173) · SimulEval 源码 |
| **语音级 LAAL** | 用 ASR（Whisper）给生成语音打词级时间戳 `d_i`；`γ = Δsource / max(n_gen, n_ref)`；`LAAL = (1/n_max) Σ_{i≤n_max} (d_i − (i−1)γ)`，`n_max = min{i : d_i ≥ Δsource}` | Hibiki / Hibiki-Zero；Seed（句级） | [Hibiki-Zero](https://arxiv.org/html/2602.11072) |
| **长篇语音 YAAL**（CMU，IWSLT 2026） | 输出语音 → ASR + 强制对齐得 token 时间戳 → SEGALE（句向量对齐，允许多对多和空对齐）把译文句对到源句 → 每组 `d*_i = T^s_k + (i−1)(T^e_k − T^s_k)/max(|Y_k|, |Ŷ_k|)`，`l_k = mean(d_i − d*_i)`，各组平均；丢弃源流结束之后才生成的 token（沿用 LongYAAL） | 长篇 SimulS2ST；代码 `github.com/SakaiXue6666/Speech-to-Speech-Latency` | [论文](https://arxiv.org/html/2606.15059) |
| **StreamLAAL / LAAL_CA** | 长篇文本流的 LAAL；CA = 计入计算时间 | SimulS2ST-Omni；IWSLT 2026 文本赛道用 LongYAAL，低延迟档 0–2 s、高延迟档 2–4 s（后一句只在搜索摘要中，(unverified)） | [SimulS2ST-Omni](https://arxiv.org/html/2607.19810) |
| **FLAL**（First Letter Appearance Lagging） | 段落级"第一个确定译文出现"的滞后 | Seed LiveInterpret 2.0 | [论文](https://arxiv.org/html/2507.17527) |
| **EVS** | 口译研究用语：源词到对应译词的时间差 | 人工同传文献；机器论文里很少作为正式指标 | §3.3 |

### 4.1 可对照的公开数字

| 系统 | 条件 | 文本侧 | 语音侧 | 来源 |
|---|---|---|---|---|
| Seed LiveInterpret 2.0 | 句级数据集，zh→en | AL 1.37 / LAAL 1.56 / FLAL 2.12 | AL 3.56 / LAAL 3.79 / FLAL 3.08 | [论文表 2](https://arxiv.org/html/2507.17527) |
| 同上 | 句级，en→zh | AL 2.17 / LAAL 2.18 / FLAL 2.28 | AL 2.81 / LAAL 3.12 / FLAL 2.38 | 同上 |
| 同上 | RealSI 长篇，zh→en | AL 2.58 / FLAL 2.37 | AL 5.18 / FLAL 2.71 | 论文表 1 |
| 同上 | RealSI 长篇，en→zh | AL 2.71 / FLAL 2.05 | AL 4.75 / FLAL 2.34 | 论文表 1 |
| SeamlessStreaming | 句级 zh→en / en→zh | AL 1.68 / 1.43 | AL 2.96 / 3.30；LAAL 3.10 / 3.69 | Seed 论文表 2 |
| Seed LiveInterpret 2.0（**第三方测**） | ACL 60/60 dev（约 10 分钟演讲），En→Zh，长篇语音 YAAL | – | 5.306 s（xCOMET-XL 72.78）；En→De 7.939；En→Ja 9.413 | [CMU](https://arxiv.org/html/2606.15059) |
| SeamlessStreaming（第三方测） | 同上，En→Zh | – | 1.725 s（xCOMET-XL 40.66） | 同上 |
| Hibiki-Zero / Seed / Seamless（第三方测） | Audio-NTREX-L（约 45 s），Fr→En | – | 3.271 / 5.892 / 3.520 s | 同上 |
| Hibiki-Zero | Europarl-ST 短句 / Audio-NTREX-4L 长篇，法语 | – | LAAL 2.8 / 6.1；EndOffset 2.1 / 2.3 | [论文表 1](https://arxiv.org/html/2602.11072) |
| Hibiki | CVSS-C 短句 / Audio-NTREX 长篇，Fr→En | – | LAAL 3.4 / 5.0；EndOffset 2.9 / 2.7 | [论文表 2](https://arxiv.org/html/2502.03382) |

读法：
- 同一个端到端模型，**语音比文本晚 0.6–1.4 s（句级 AL）到 2.0–2.6 s（长篇 AL）**。我们"LAAL 2.6–3.0 → EVS 4.6–5.9"的 2–3 s 差距和 Seed 的长篇差距同量级。
- 但我们的两把尺子不是同一种量：LAAL 是**所有译文 token 的平均滞后**（相对理想匀速），EVS 是**每个播报单元"首段源文 → 首个出声"**。后者天然包含"这个单元的源文说了多久"。要和上表比，应当**对输出音频做 ASR + 强制对齐，算语音级 LAAL / YAAL**（我们本来就有 Qwen3-ASR、Qwen3-ForcedAligner 的 mlx 实现和 `latency.py`）。
- 我们的 `L_play`（出声 − 单元最后一段源文）没有直接对应的公开指标；最接近的是逐单元的 EndOffset 思路。`EVS` 最接近逐单元的 StartOffset。
- Seed 的 FLAL 2.3–3.1 s 说明"第一声"并不比我们快很多；它的优势在后续持续跟得住。

---

## 5. 回声消除与打断（本机扬声器 → 麦克风回环）

| 方案 | 形态 | 许可 | 实时性 / 数字 | macOS 可用性 | 来源 |
|---|---|---|---|---|---|
| **Apple Voice Processing IO** | `AVAudioIONode.setVoiceProcessingEnabled(_:)`（macOS 10.15+），或直接用 `kAudioUnitSubType_VoiceProcessingIO` | 系统自带 | 未找到公开指标 | 原生。WWDC19 说必须在 engine 停止状态下开启；论坛帖报告开启后输入通道数从 1 变 5、会压低（duck）其他音频、macOS 14+ 有新的 ducking API（这三条来自 Apple 论坛的搜索摘要，(unverified)）。PortAudio / `sounddevice` 不暴露 VPIO | [Apple 文档](https://developer.apple.com/documentation/avfaudio/avaudioionode/setvoiceprocessingenabled(_:)) |
| **macloop** 0.3.1 | Python + Rust 的 macOS 采集库；`MicrophoneSource(vpio_enabled=True)` 走 VPIO 麦克风通路 | MIT | – | PyPI 有 `macosx_11_0_arm64` wheel（2026-07-30）。README："Noise suppression / echo cancellation as part of the pipeline ⚠️ pipeline-ready, but not exposed as built-in public nodes yet" | [README](https://github.com/kemsta/macloop) · [PyPI](https://pypi.org/project/macloop/) |
| **pywebrtc-audio** 0.2.0 | WebRTC APM 的 pybind11 绑定；`echo_cancellation=True` = "Enable AEC3"；需要近端（麦克风）+ 远端参考（送扬声器的信号）+ `stream_delay_ms` 提示，内部按 10 ms 帧处理、释放 GIL | Apache-2.0 | README：16 kHz 单声道、100 ms int16，Apple M3 Pro：EchoCanceller 622 µs（161× 实时）；全流水线 1 s 音频 ~7 ms | arm64 wheel，Python 3.10–3.14（2026-09-03） | [README](https://github.com/strands-labs/pywebrtc-audio) · [PyPI](https://pypi.org/project/pywebrtc-audio/) |
| LiveKit `rtc.apm` | LiveKit Python SDK 里的 APM（AEC / NS / AGC / HPF），帧必须恰好 10 ms | Apache-2.0 | 未找到 | `livekit` 1.3.0 有 arm64 wheel；是否 AEC3 未核实 | [PyPI](https://pypi.org/project/livekit/) · [文档](https://docs.livekit.io/reference/python/livekit/rtc/apm.html) |
| **LocalVQE**（DeepVQE 的开源重实现） | 因果、16 kHz、256 采样 hop、16 ms 算法延迟；GGUF + C++ ggml 引擎；v1.3（4.8M，AEC+NS+去混响）、v1.2（1.3M）、v1.4-AEC（203K，只消回声）、v1.4-AEC 2.7K（纯自适应滤波） | Apache-2.0（代码与权重） | ICASSP 2022 AEC Challenge 盲测 800 条，v1.4-AEC：双讲 AECMOS echo 4.20 / deg 2.45；远端单讲 echo 3.80、ERLE 14.6 dB；近端单讲 echo 4.99 / deg 3.99。模型卡速度：v1.4-AEC 0.83 ms / hop（19× 实时），硬件见卡内（树莓派级基准，未逐项摘录） | speech-swift 有 Core ML 导出（macOS 15+，宿主要自己做 GCC-PHAT 延迟估计 + 自适应滤波前端）；没有找到 Python wheel | [模型卡](https://huggingface.co/LocalAI-io/LocalVQE) · [CoreML 版](https://huggingface.co/aufklarer/LocalVQE-v1.4-AEC-200K-CoreML) |
| 其他 | `pyaec` 1.0.1（包 aec-rs，arm64 wheel，2024-12，PyPI 未写许可）；`aec-audio-processing` 1.0.1（BSD-3，无 mac wheel）；`webrtc-audio-processing` 0.1.3（要自己编译，老） | – | – | – | PyPI JSON |
| 神经 AEC 论文（无权重核实） | E2E-AEC（2601.16774）、EchoFree（2508.06271）、DiffVQE2（2609.31703） | – | – | 只在搜索结果里看到标题，(unverified) | – |

要点：
- 微软没有放过 DeepVQE 的权重或参考实现，LocalVQE 是别人重写的（LocalVQE 卡的说法，搜索摘要转述）。
- **AEC3 / LocalVQE 都要"参考信号"**——我们的 `mixer.py` 手里正好有送往扬声器的 24 k PCM，重采样到 16 k 即可当远端参考；难点是**延迟对齐**（声卡输出缓冲 + 声学路径），AEC3 靠 `stream_delay_ms` 提示 + 内部估计，LocalVQE 靠 GCC-PHAT。VPIO 由系统自己拿参考，不用我们对齐，但它同时带 NS / AGC，会改麦克风信号的频谱，对 ASR 的影响需要实测（未找到 VPIO 对 ASR WER 影响的公开数字）。
- 同传场景下 AEC 不只是"打断"的前提：外放时不消回声，**系统会把自己的译音再识别、再翻译**。耳机场景不需要 AEC。
- **打断（barge-in）**：没有找到针对同传系统的打断文献或开源实现。语音助手侧的通行做法是"AEC 后的麦克风信号上跑 VAD / 轮次检测，触发后清空播放队列"；speech-swift 列了一个 5.3M 的流式轮次模型（英文）。对同传而言"打断"更像"讲者改口 / 换人 → 丢弃未播的旧译文"，这是策略层的取消逻辑，和 AEC 是两件事。

---

## 6. 值得在本机测的（最多 3 项，按顺序）

先说一个不算"项"的前置：**把指标口径对齐**。对现有 bench 输出音频做 ASR + 强制对齐，算语音级 LAAL / YAAL（§4），并把 EVS 拆成"等切块 / TTS 首块 / 播放排队"三段。否则下面每一项的收益都没法和公开数字对照，也分不清 2–3 s 里有多少是 TTS 能动的。

### ① 升级 mlx-audio 0.5.0 → 0.6.9，原模型原配置重跑 `tts_bench.py` 和两个方向的 `bench.py`
- **为什么排第一**：成本最低，而且 0.5.0 之后有五个改动直接命中我们的用法（`stream=True` + 每单元独立合成；同语种 ICL、跨语种说话人向量）：#1096（流式 ICL 前 ~0.5 s 音色 / 音高不对，LSD 0.486 → 0.172）、#1003（每个块边界 bias 加两次，真实语音首 ~8 帧最大偏差 0.21）、#914（ICL 重复惩罚导致越说越快）、#1117（解码器滑窗）、#1036（说话人向量路径从逐帧喂文本改成整段预填，PR 里旧模式同一文本时长能差一倍）。我们的单元只有 1–4 s，前 0.5 s 占 12–50%。
- **按来源的预期收益**：相似度均值和"最差段"上升、单元开头的失真消失；跨语种方向的合成时长方差下降（如果我们确实受 #1036 影响）。来源只给了谱距离、波形差和 CustomVoice 上的时长，**没有给 SIM 的提升量，也没有 Base 模型的时长数据**，所以数值收益未知。对首块延迟没有收益；对积压可能有。
- **先做一个零成本的检查**：在现有 0.5.0 上，用 `tts_bench.py` 的跨语种单元各合成 10 个种子，看时长分布有没有 #1036 描述的"偶发翻倍"。有 → 升级的理由更硬；没有 → 说明 Base + temp 0.2 不受影响。
- **成本 / 风险**：升级依赖需要项目作者批准。0.5.1 起 Base 模型传 `voice` 会报错、EOS 采样规则变了、#1116 改了尾部帧裁剪——要回归内容正确率和我们自己的"尾部噪声裁剪"。0.6.x 还 pin 了更新的 mlx 核心（#1039 "Pin latest MLX version"），会连带升级 mlx。建议先在独立环境里测，不动 `asr-cn`。半天量级。

### ② 在现有 Qwen3-TTS 上做"增量喂文本"的生成循环（先只做说话人向量路径）
- **为什么**：这是唯一不换模型、不加权重就能去掉"攒到标点再合成"的办法，而且我们跨语种本来就走说话人向量路径，mlx-audio **0.5.0** 在这条路径上是每帧取一个文本 token（§1.1a）。改法是把 `trailing_text_hidden` 换成一个可追加的队列，LA 策略每确认一批 token 就追加；队列空且未收句时暂停自回归循环。
- **与①的冲突**：0.6.0 起上游删掉了逐帧喂文本的排布，所以②不能直接建立在升级后的 `generate()` 上——要么把 0.5.0 的那段输入构造 + 循环抄进我们自己的 `tts_worker`（约 150 行，之后自己维护），要么停在 0.5.0 做②而放弃①的修复。建议顺序是先①，②以"自带循环"的形式做在升级后的版本上（模型权重和 talker 接口没变）。
- **按来源的预期收益**：论文口径是"收到一个字符即可出首包，1.7B 首包 101 ms"（内部 vLLM，硬件未写）。落到我们这里，上限是把"等切块"那一段（①之前的拆分会告诉我们它有多大）压到接近"LA 首批确认 token 的到达时刻"。**没有任何来源给出 Qwen3-TTS 真增量模式下的质量数字**。
- **成本 / 风险**：
  - 官方明说这个模式目前只是"模拟"；mlx-audio #1036 记录了每帧一个文本 token 时**同一文本时长能差一倍**（CustomVoice，M5），所以语速不稳是已知现象。
  - 文本消耗 12.5 token/s 远快于语速，断供时暂停点在词中间的概率不小；VoxServe 把这称为 "main challenge"。需要设计"至少留 k 个 token 前瞻"的门，这又会吃掉一部分收益。
  - 同语种 ICL 路径是整段预填，要增量得照官方流式 ICL 排布重写，工作量更大——所以先只做跨语种方向（zh 参考音说英文，或反之），用它验证思路。
  - LA 的"扣掉末尾 2 个 token"和这里的前瞻门是同一类东西，要合并考虑，避免双重等待。
  - 估计 2–4 天（含一个假时钟基准）；纯逻辑部分（队列 / 门控）可以先写单测。
- **便宜的对照组**：不改 TTS，只把 `SpeechChunker` 改成 S3-S2ST 式的"待播队列感知"（队列空时放宽最小长度，直接切短单元），测 EVS 和段间生硬程度。如果这一项就拿到大部分收益，②可以不做。

### ③ VoXtream3 做旁路对比（CPU / GGUF）
- **为什么**：它是唯一同时具备"逐词输入 + 说话中途调语速 + 不占 GPU + 免逐字稿跨语种"的开源模型，四条正好对着我们的四个缺口（切块等待、无 speed、GPU 争用、跨语种 ICL 不稳）。
- **按来源的预期收益**：首包 20 ms / RTF 0.091（RTX 3090）；"real-time streaming on a single CPU core"（CPU 未注明）。在 M3 Max 上的数字**未知**。
- **成本 / 风险**：
  - **权重 CC BY-NC 4.0**——自用可以，产品化不行；这是需要你拍板的许可问题。
  - 需要新依赖：`voxtream`（带 torch、llama-cpp-python、pypinyin、jieba）和系统级 `espeak-ng`（brew）——都要批准。
  - 发布 1 天，论文未出，**中文质量、SIM、跨语种表现零公开数据**；473M 的模型在相似度上大概率不如 1.7B 的 Qwen3-TTS（这是我的判断，无来源）。
  - 24 kHz Mimi 码本，音质上限低于 Qwen 12Hz tokenizer 的可能性存在（无来源）。
  - 评测办法：同一批 16 个播报单元跑 `tts_bench.py`（SIM、合成音回过 ASR 的正确率），再用逐词喂入的方式测 EVS；半天到一天。
- 如果③的可懂度和相似度过不了线，它仍然回答了一个问题："真全流式输入在我们的管线里到底能省几秒"，可以反过来决定②值不值得做。

**没有进前三但值得记一笔**：CosyVoice3 bistream（Apache、官方支持文本生成器输入、SIM 与 Qwen3-TTS 同档），卡在两点——MLX 移植是否实现了 bistream 未证实；第三方复现的 CosyVoice 式交错在长流上会崩（§1.1b）。如果②走不通而③因许可出局，它是下一个。

---

## 7. 看过并排除的

| 候选 | 排除理由 |
|---|---|
| Kyutai TTS / Pocket TTS、VibeVoice-Realtime、Sesame CSM、Marvis、Chatterbox-Turbo、Phonon、Reverb、Voxtral TTS、TADA | 不支持中文（VibeVoice-Realtime 模型卡："currently intended for English speech only"；Kyutai 英法；Marvis 普通话 "coming soon"） |
| Kokoro | 不能克隆 |
| VoxCPM2 | 无增量文本；官方自己给的 Apple 数字是 RTF ~1.76（M4 Pro / Metal，llama.cpp-omni Q8），慢于实时；我们 09-11 的 MLX 实测是整句合成 |
| MOSS-TTS-Realtime | 结构上最对口（流式文本入、多轮声学上下文），但**没找到任何 Apple Silicon 运行时**；mlx-audio 只收了非 Realtime 的几个变体。180 ms TTFB 这个数本轮没在一手文件里找到 |
| MOSS-TTS v1.5 / Local-Transformer v1.5 / Nano | 无增量文本；8B / 4B；我们 09-11 已测过 MOSS Local 的 MLX 版非流式 |
| Confucius4-TTS | 跨语种内容一致性和人工评测都好、Apache、mlx-audio 已支持，但 T2S + flow-matching + BigVGAN 三段式，mlx 版按句切段非流式——**适合离线路径（`offline_translate.py`）做跨语种克隆的对比**，不适合实时 |
| Breeze TTS 2、Higgs Audio v3、Fish S2 Pro / Drama 3、IndexTTS-2/2.5 | 权重非商用或需书面授权；且都没有增量文本输入。Drama 3 是 35B-A3B，会和 Hy-MT2-30B 抢内存与 GPU |
| ZONOS3-Mini | Apache、mlx-audio 流式、有语速条件、克隆不要逐字稿——**是"要一个带 speed 的轻量备胎"时的首选**；没进前三是因为没有增量文本、没有中文质量 / SIM 的公开数字，解决不了主要矛盾 |
| Ming-3.0-tts、Audio8、OmniVoice、LongCat-AudioDiT、Spark | 非流式或无增量文本；OmniVoice 在 Confucius4 的跨语种表里 ja→zh CER 52.64，不稳 |
| FlashTTS | 自报流式 WER 17–19、RTF 0.63–0.79，无 Apple 运行时 |
| FireRedTTS-2 | 面向多人对话的"逐句"流式，无 Apple 运行时 |
| X-Voice、F5-TTS 系、LeanTTS | flow-matching 非流式；LeanTTS SIM 62.3 / 48.3（搜索摘要，(unverified)） |
| Qwen-Audio-3.0-TTS | 托管服务，不放权重 (unverified) |
| speech-swift 的 Qwen3-TTS CoreML | 可能是把 TTS 挪出 GPU 的路，但是 Swift 栈，且没找到 RTF / 首块数字；项目 FAQ 称 MLState 让单 token 延迟降 30–50%（项目自述，(unverified)）。与本项目 Python 管线不兼容，暂不考虑 |

---

## 8. 最大的不确定性

1. **所有延迟数字都不是本机的**。H100 / RTX 3090 / "内部 vLLM" 的首包延迟对 M3 Max 没有预测力；VoXtream3 的"单核 CPU 实时"没说是什么 CPU。
2. **Qwen3-TTS 真增量文本的质量没有任何公开数据**，只有"官方说是模拟"和"mlx-audio 里这个模式语速会翻倍"两条负面线索，加 VoxServe 一条"能做"的正面线索。
3. **跨语种 SIM 没有可比的公开基线**：TTS 论文不报，S2ST 论文用的声纹模型和我们不同。"0.59 算不算低"目前无法用文献回答，只能自己在同一个 CAM++ 下横向测。
4. **EVS 与公开指标不是一个量**。在算出语音级 LAAL / YAAL 之前，"离 Seed 还差多少"说不清；现有证据只够说"同量级"。
5. VoXtream3 发布 1 天、无论文；MLX 上的 CosyVoice3 是否支持 bistream 未证实；Breeze TTS 2 的参数量两处说法不一（1B vs 3B）。
6. WebFetch 摘要转述的内容（VoxServe 博客）没有逐字核对；Apple 论坛关于 VPIO 通道数 / ducking 的说法只有搜索摘要。

---

## 9. 检索日志与穷尽判定

**穷尽规则**（任务给定）：一轮检索只带来边角材料、且不改变笔记里任何既有结论，即停。
**触发情况**：第 6 轮（查"CosyVoice 4 / 3.5"、"MOSS-TTS 2.0 / IndexTTS-3 / FireRedTTS-3 / VoxCPM3"、"2026 年 10–12 月新发布的中英流式克隆 TTS"）只带回 LeanTTS（非流式、SIM 低）和已知模型的复述，没有改变任何结论 → **已触发，停止**。

各轮做了什么：
1. **mlx-audio**：GitHub Releases API（v0.5.1–v0.6.9 全部 release notes）；PR #914 / #1003 / #1036 / #1058 / #1096 / #1117 / #1118 的正文；main 分支源码包（grep 增量文本 API、`speed`、各模型 README、`docs/models/tts/index.md`）。
2. **Qwen3-TTS**：论文 HTML（表 2 / 5 / 6 / 7、架构段）；官方 README 与 `qwen3_tts_model.py`；搜索后继模型与流式输入实现（VoxServe、dffdeeq fork）。另外只读地看了本机 `asr-cn` 环境里已安装的 mlx-audio 0.5.0 的 `qwen3_tts.py`，用来和 main 对比文本喂入方式（写完初稿后的复核中发现两版不同，已改正 §1.1a / §2.1 / §6）。
3. **各 TTS 模型的一手卡 / README**（curl 原文后 grep）：CosyVoice（README、example.py、CosyVoice 2 论文）、VoXtream（README、v3 模型卡、HF 文件 API、VoXtream2 论文）、FlashTTS、Confucius4-TTS（卡 + 论文）、ZONOS3-Mini、Breeze-TTS-2、IndexTTS、FireRedTTS-2、VibeVoice-Realtime、Kyutai TTS / DSM、Chatterbox、Fish Speech / S2 Pro、MOSS-TTS（主 README + Realtime README + 两张卡）、VoxCPM2、Higgs v3、Marvis、Kokoro、Ming-3.0、mlx-audio-plus、speech-swift。下载失败 / 404：`sesame/csm-1b` 卡（需登录）、`fishaudio/fish-audio-drama-3` 与 `ASLP-lab/FlashTTS` 的 HF 卡（路径不对，改用 GitHub README）。
4. **同传 S2ST 与指标**：Seed LiveInterpret 2.0（2507.17527）、Hibiki（2502.03382）、Hibiki-Zero（2602.11072）、SimulS2ST-Omni（2607.19810）、S3-S2ST（2610.36777v3）、SimulU（2603.16924）、StreamSpeech（2406.03049）、CMU 长篇评测（2606.15059）、ATD（2211.13173）、Zheng et al. 2020（2010.10048）、Prosodic-boundary streaming TTS（2603.06444）、SimulEval `latency_scorer.py`；arXiv API 取了 2306.01201 / 2610.32214 / 2605.05611 / 2609.29123 / 2608.11650 的摘要。Seamless（2312.05187）下载了但没有摘录出新内容。IWSLT 2026 findings 只看到搜索摘要。
5. **人类 EVS**：PLOS One 2025（PMC12225871；PMC 网页有浏览器校验，改从 Europe PMC 全文 XML 读取）。
6. **AEC**：PyPI JSON（pywebrtc-audio、macloop、pyaec、livekit、aec-audio-processing、speexdsp-ns）；pywebrtc-audio 与 macloop 的 README；LocalVQE 两张模型卡；Apple 文档 JSON。
7. **收尾轮**（见上，触发穷尽）。

**复核状态**：本文没有经过独立的对抗式评审（没有另起"不看草稿、从原始来源重推"的评审者）。我只对第 6 节 ①② 所依赖的源码事实做了二次核对。表里标 [源] 的数字是我从一手文件里摘的，但多数只核对了所在的那一行 / 那张表，没有通读全文语境。

**隐私**：所有出站请求用通用 User-Agent（`research-client`）和匿名访问，没有带任何账号、姓名、邮箱、本地路径或项目名；没有来源索要联系方式。GitHub API 走的是未认证通道。

**顺带看到、不在本题范围内但可能有用**：S3-S2ST 的对比表里出现了 "Hy-SimulMT (0.8 s / 1.6 s)，30B/3B"——看起来是腾讯基于 Hy-MT 的同传翻译模型（FLEURS 中英 BLEU 30.2–32.5、COMET 0.811–0.866）[源](https://arxiv.org/html/2610.36777v3)。它和我们现用的 Hy-MT2-30B-A3B 同源，可能直接替代"LA + 重译"这套策略；链接和权重是否开放本轮没有核实。
