# 同声传译 SOTA 调研（截至 2026-12-07）

> **存档说明（2026-12-10 公开发布时加）**：这是 2026-12-07 的网页调研笔记，写完后没有回改。现状和全部实测数字以 [`TECH-STACK.md`](../TECH-STACK.md) 为准。其中"我们的基线"（EVS 4.6–5.9s）是次日第八轮优化之前的数字。文中的文件路径是当时的目录结构；"用户""你"指项目作者（这些笔记是作者和 AI 编程助手一起工作时留下的）；提到的 `AGENTS.md`、`SPEC.md`、早期实验笔记（spike）以及 `demo-out/`、`bench-data/`、scratchpad 里的文件没有随仓库发布。

> 范围：只做网络调研，未改代码、未装依赖、未下载模型。对照基线见 `dragoman/TECH-STACK.md`（LA-2 + Hy-MT2-30B-A3B，FLEURS zh↔en LAAL 2.6–3.0s，端到端 EVS 中位 4.6–5.9s）。
>
> **出处标记**
> - 【PDF】我把原文 PDF 转成文本后直接读到的数字（IWSLT 2026 findings、WMT26 findings、AlignAtt4LLM、UPV、NeMo、CPII-HK 论文）。
> - 【页】通过抓取工具读取一手页面（arXiv 摘要/HTML、官方 README、模型卡、厂商文档/博客）。抓取工具会先用小模型摘要页面，图表里的数字读不到；表格数字我照录，但没有逐格人工核对。
> - `(unverified)`：只在搜索引擎摘要或二手报道里看到，没在一手来源核实。
> - 每个数字都带数据集 / 方向 / 指标 / 是否含计算时间（CA = computation-aware，CU = 不含）。
>
> **三条先说的结论**
> 1. 9 月之后出现了两个直接对口的开源模型：**Tencent Hy-SimulMT-30B-A3B**（2026-10-26，原生音频输入的中英同传模型）和 **NetEase Youdao Confucius4-T3PO**（2026-09，14B 文本流式同传模型，自带 READ/WRITE 决策）。另有 **Hy-MT3**（2026-11-24）是 Hy-MT2 的直接换代。
> 2. IWSLT 2026 同传赛道几乎全是级联（流式 ASR + 通用 LLM + LCP/LocalAgreement 类策略），和本项目是同一类架构；en→zh 在 2–3s 文本延迟档的 xCOMET-XL 是 0.73–0.78。
> 3. 各家宣传的 "2.3–3.1s" 多为**文本**滞后。有独立第三方测过的语音输出延迟只有一例：Seed LiveInterpret 2.0 en→zh 长音频语音 YAAL 5.3s。本项目 EVS 4.6–5.9s 与之同量级，但指标定义不同，不能直接比。

## 0. 全景表

| 系统 | 开/闭 | zh↔en | 延迟（指标 / 数据 / 是否 CA） | 质量 | 本机可跑？ | 来源 |
|---|---|---|---|---|---|---|
| **Hy-SimulMT-30B-A3B**（Tencent，2026-10-26）| 开，Apache-2.0（模型卡）| 是，双向，只做中英 | StreamLAAL ≈3s，RealSI 长音频，厂商自测，文本滞后（README 明说"不等于首次出声时间"）；CA 与否未说明 | 短句表（指标未命名，越高越好）FLEURS 90.3 / CoVoST2 75.5 / ACL6060 81.2 / RealSI-Sentence 84.7；RealSI 长音频 GEMBA 只在图里 | **暂不行**：llama.cpp 支持在 PR #31198（Draft，未合并，只有 `llama-mtmd-cli`，无 `llama-server`）；官方路径是 Linux + NVIDIA + vLLM ≥0.31 / SGLang-Omni（BF16 约 57GiB，单张 H200）。GGUF：Q4_K_M 19.7GB、Q8_0 33.3GB。未见 MLX 版 | 【页】[GitHub](https://github.com/Tencent-Hunyuan/Hy-SimulMT) · [HF](https://huggingface.co/tencent/Hy-SimulMT-30B-A3B) · [GGUF](https://huggingface.co/tencent/Hy-SimulMT-30B-A3B-GGUF) · [PR](https://github.com/ggml-org/llama.cpp/pull/31198) |
| **Confucius4-T3PO**（Youdao，2026-09）| 开，Apache-2.0（另须遵守 Qwen 基座许可）| 是，只评测了中英 | 无文字数字；图里是 COMET 对 word-CW，三档 `low/native/high` | 无文字数字；对比 InfiniSST、EAST、两家商用 | **可以**：官方 GGUF（F16 29.5GB / Q6_K 12.1GB / Q5_K_M 10.5GB），模型卡给了 `llama-server` 用法。14B 稠密（基座 Qwen2.5-14B），本机单次调用耗时未知 | 【页】[README](https://raw.githubusercontent.com/netease-youdao/Confucius4-T3PO/main/README.md) · [HF](https://huggingface.co/netease-youdao/Confucius4-T3PO) · [GGUF](https://huggingface.co/netease-youdao/Confucius4-T3PO-GGUF) |
| R2T2 → T3PO 级联（Tencent 表里的一行）| 开 | 是 | 未给 | 同一张短句表：FLEURS 89.4 / CoVoST2 76.8 / ACL6060 76.1 / RealSI-Sentence 77.7 | R2T2 已在本项目评估过（GPU 争抢） | 【页】Hy-SimulMT 模型卡 |
| SimulS2ST-Omni（EMNLP 2026）| 开，Apache-2.0 | 是（标签 en、zh；方向未写明）| 模型卡无数字 | Tencent 表：78.6 / 66.6 / 73.1 / 77.4 | 基于 Qwen2.5-Omni + LoRA，约 13GB+；无 MLX | 【页】[HF](https://huggingface.co/HA-SA-ki/SimulS2ST-Omni)；论文 arXiv 2607.19810 `(unverified，未读)` |
| Hibiki-Zero 3B（Kyutai，2026-02）| 开，CC BY-NC-SA 4.0（非商用）| **否**：fr/es/pt/de→en（+ it 适配）| 长音频 Audio-NTREX-4L：LAAL 5.6–6.3s、End Offset 2.0–2.6s；短句 Europarl-ST fr→en：LAAL 2.8s | ASR-BLEU 28.3–31.5（长）/ 34.6（短）；说话人相似度 61–66 | 社区 MLX 4bit 版存在，需补丁 `(unverified)`；对中英无用 | 【页】[arXiv 2602.11072](https://arxiv.org/html/2602.11072) · [HF](https://huggingface.co/kyutai/hibiki-zero-3b-pytorch-bf16) |
| SeamlessStreaming 2.5B（Meta，2023-12）| 开，CC BY-NC 4.0 | 支持 101 种源语言；模型卡未逐一列出中文 | 第三方：en→zh 长音频语音 YAAL 1.73s（ACL 60/60 dev）| 同一测量 xCOMET-XL 40.66；Tencent 表 72.8 / 60.9 / 49.8 / 56.9；Seed 论文 RealSI en→zh VIP 6.0 | 能跑但质量已淘汰；未找到后继 | 【页】[HF](https://huggingface.co/facebook/seamless-streaming) · [arXiv 2606.15059](https://arxiv.org/html/2606.15059) |
| Hikari（Koshkin 等，2026-03）| 开 | **否**：en→ja/de/ru | 摘要无数字 | 摘要称可比大 38 倍的 IWSLT 系统 | – | 【页】[arXiv 2603.11578](https://arxiv.org/abs/2603.11578) |
| IWSLT 2026 en→zh 低延迟档最好的可比系统：CPII-HK（Qwen3-Omni + wait-k）| 研究系统 | en→zh | LongYAAL 2.8s（CU，ACL 测试集，日志提交）| xCOMET-XL 0.76 / BLEU 44.06 | – | 【PDF】findings 表 36 |
| Qwen3.8-LiveTranslate（2026-09-19/20）| 闭，仅 API | 是 | LAAL 2.3s（上一代 2.8s）；FLEURS 70 方向；测量细节未公开 | Tencent 表：88.4 / 82.1 / 80.5 / 84.4；xCOMET-XXL 85.7（上一代 83.0）`(unverified，二手)` | 否 | 【页】[Alibaba Cloud 博客](https://www.alibabacloud.com/blog/qwen3-8-livetranslate-names-the-speaker--carries-the-meaning-_603581) |
| Gemini 3.5 Live Translate（2026-06）→ **Gemini 4 Live Translate（2026-12-02）** | 闭 | 是（70+ 语言）| Gemini 4：Start Offset 从 >3s 降到 <2s；"S2S YAAL" 只有图；无 LAAL 数字 | Tencent 表（3.5 版）：92.4 / 74.4 / 82.6 / 82.2 | 否 | 【页】[Gemini 4 博客](https://blog.google/innovation-and-ai/models-and-research/gemini-models/gemini-4-live-gemini-4-live-translate/) · [文档](https://aistudio.google.com/docs/live-api/live-translate.md.txt) |
| Seed LiveInterpret 2.0（2025-07）| 闭 | 是，只做中英 | 自测 RealSI 长音频：S2T AL 2.58s(zh→en)/2.71s(en→zh)；**S2S AL 5.18s / 4.75s**；第三方 en→zh 长音频语音 YAAL 5.31s | 自测 VIP 79.5 / 70.1（人工）；第三方 xCOMET-XL 72.78；Tencent 表 85.8 / 67.7 / 74.8 / 80.0 | 否 | 【页】[arXiv 2507.17527v3](https://arxiv.org/html/2507.17527v3) · [arXiv 2606.15059](https://arxiv.org/html/2606.15059) |
| GPT-Realtime-Translate | 闭 | 语言清单官方页未列 | 官方无数字 | Tencent 表：77.7 / 50.8 / 76.4 / 76.7 | 否 | 【页】[OpenAI 模型页](https://developers.openai.com/api/docs/models/gpt-realtime-translate.md) |
| 本项目（LA-2 + Hy-MT2-30B-A3B）| 本地 | 是 | LAAL 2.6–3.0s（FLEURS 拼接流，30–60 句，含 MT 计算、不含 ASR 计算）；EVS 中位 4.6–5.9s | 评审分 75–81；chrF 仅内部用 | 是 | `TECH-STACK.md` |

Tencent 那张短句表的注意事项：指标名称在 README 和模型卡里都没写，方向也没写，评测方是参评者自己；Qwen3.8-LiveTranslate 在表里被归为"开源"一组，但其权重并未开放（见 §1）。只能当作"厂商自报的相对排序"。

## 1. 开放权重的端到端 / 语音 LLM 同传

**Hy-SimulMT-30B-A3B（最重要的新增）**【页】
- 中英双向语音同传，输入连续音频，输出译文文本；出声和音色克隆要另配 TTS 服务（README：`SimulInfer/docs/TTS.en.md`，具体 TTS 型号我没读到；二手报道说官方方案基于 Qwen3-TTS `(unverified)`，若属实就和本项目同一个 TTS）。
- 6 个权重：只出译文 / Interleave（同时出源文 + 译文）各有 BF16、FP8、GGUF。架构 `hy_v3`（与 Hy-MT2 同名架构）。
- 结构细节 README 没写；llama.cpp PR 描述给了一部分：Whisper 式 mel + conv2d + transformer 的音频塔 + 适配器，**每 800ms 一轮**，模型答完这一轮才听下一轮；GGUF 单文件（无独立 mmproj）。
- 运行时行为：SGLang-Omni 路径每 1.6s 刷新一次假设、提交时整段重译（会回改早先的局部译文）、30s 后重开上下文；SimulInfer 路径有 VAD 和未说明的"恢复启发式"。也就是说**官方运行时并非严格只追加**。
- 数字：RealSI 长音频 StreamLAAL ≈3s（参评系统中最低），GEMBA 高于所有参评开源模型和 5 个商用 API 中的 4 个（具体值只在图里）。人类译员对比：18 段约 6 分钟录音、6 名 CATTI 一/二级译员取最好者，结论"质量相当、延迟常更低"，无数字，官方自称小规模。
- llama.cpp PR #31198：2026-10-26 提交，11-04 被维护者标回 Draft（理由是不符合仓库 AGENTS.md 规则），11-23 仍无作者答复。作者自测 CPU-only Q4_K_M、13.26s 样本、"1.40x realtime"（原文没说是快于还是慢于实时）。
- 没有论文，只有产品页引用。术语 / 热词支持未提。

**Confucius4-T3PO（文本同传模型，不吃音频，但和本项目架构最贴）**【页】
- 14B，基座 Qwen2.5-14B，输入是流式**文本**（字 / 词级小块），语音要前接流式 ASR（官方搭配 R2T2）。
- 协议：每次请求 = 任务提示 + `<STREAMING_HISTORY>`（已提交的 `源¦译§…` 对）+ `<CURRENT_INPUT>`（未提交源文）。**返回空 / EOS = WAIT**；非空 = 把这一对追加进历史并清空缓冲。已提交译文只追加、永不回改。历史是稳定前缀，可复用 KV 缓存。推荐贪心解码、`max_new_tokens=128`。
- 训练：平行语料构造的片段对齐数据 → 流式冷启动 → "Pareto-aware" 强化学习（自称优于标准 GRPO，极低延迟下不崩）。技术报告"即将发布"，目前没有。
- 局限（模型卡自述）：对域外数据和**严重不流利的 ASR 输出**未充分评估；中英以外未严格评测；保留指令跟随能力，术语约束"可以在其上实现"，但没有内置术语功能。
- 没有任何公开的数值结果（全在图里），这是最大的不确定点。

**其余**
- **Hibiki / Hibiki-Zero**：仍然只有 X→en（fr/es/pt/de，+it 用 <1000 小时适配），没有中文。Hibiki-Zero 用句级对齐数据 + GRPO（BLEU 过程奖励）训练，不再需要词级对齐。许可非商用。【页】
- **SeamlessStreaming**：未找到 Meta 的后继模型（一轮扩展搜索无结果）。在 2026 年的各家对比里都是垫底基线。
- **StreamSpeech**（arXiv 2406.03049）、**SimulS2S-LLM**（arXiv 2504.15509，摘要称同延迟下 ASR-BLEU +3）：都只在 CVSS 上评测；摘要页未列语言，中英支持未找到。【页】
- **StreamUni**（arXiv 2507.07803）：有开放权重 `ICTNLP/StreamUni-Phi4`，语言和数字摘要页未给。【页】
- **Qwen LiveTranslate 开放权重**：没有。3 / 3.5 / 3.8 三代都只有 API；HF 上只有一个 Demo Space。【页 + 搜索】
- **Seed LiveInterpret（CLASI）**：1.0 = CLASI（arXiv 2407.21646，只出文本），2.0 论文 arXiv 2507.17527；未发现 2.5 / 3.0。2.0 的做法：Seed LLM + 音频编码器、双工分块、SFT 学读写策略、PPO 强化学习（单轮奖励 + 多轮滞后奖励两阶段）。RL 把 zh→en S2T 的 FLAL 从 3.90s 降到 2.37s，同时 VIP 75.1→79.5。【页】

## 2. IWSLT 2026 同传赛道

来源：findings 论文 [2026.iwslt-1.39](https://aclanthology.org/2026.iwslt-1.39/)【PDF】、任务页 [iwslt.org/2026/simultaneous](https://iwslt.org/2026/simultaneous)【页】。

**任务定义**
- 语音→文本；方向 en→{de, zh, it}、cs→en。长音频、不预切分（连续第二年）。新增 **Extra Context 子赛道**（给对应 ACL 论文 PDF）。
- 延迟档：低 0–2s、高 2–4s，按**开发集上的非 CA LongYAAL** 归档；档内按质量排名。
- 指标：质量主指标 xCOMET-XL，辅以 BLEU / chrF；延迟主指标 LongYAAL，另报 StreamLAAL、LongLAAL、LongDAL；CU 与 CA 都报。评测工具 OmniSTEval（SoftSegmenter 重切分），运行框架 SimulStream（也接受旧 SimulEval 日志）。
- Docker 提交在单张 H100 上由主办方跑，才有可比的 CA 延迟。闭源模型不进主榜。

**en→zh 结果，ACL 测试集（表 36；LongYAAL，CU，方括号内为 CA）**

| 档 | 系统 | xCOMET-XL | BLEU | chrF | LongYAAL (s) |
|---|---|---|---|---|---|
| 高 | NeMo（日志）| 0.83 | 47.64 | 40.30 | 28.3 |
| 高 | MLLP-VRAIN UPV | 0.82 | 50.03 | 42.75 | 4.8 [5.2] |
| 高 | 基线 | 0.79 | 45.39 | 39.93 | 4.6 [4.8] |
| 高 | CPII-HK（日志）| 0.78 | 45.04 | 40.46 | 3.0 |
| 高 | CUHKSZ | 0.74 | 42.57 | 35.82 | 2.3 |
| 高 | CUNI-Align | 0.73 | 34.04 | 33.98 | 3.2 [3.4] |
| 低 | NeMo（日志）| 0.81 | 46.31 | 39.44 | 4.2 |
| 低 | CPII-HK（日志）| 0.76 | 44.06 | 39.23 | 2.8 |
| 低 | CUHKSZ | 0.73 | 41.47 | 34.58 | 2.1 |
| 低 | 基线 | 0.72 | 40.68 | 35.17 | 2.7 [2.8] |
| 低 | CUNI-Align | 0.69 | 32.40 | 31.70 | 2.2 [2.4] |
| 低 | MLLP-VRAIN UPV | 0.65 | 43.03 | 37.53 | 2.6 |

（表中省略了 PINCH-AST 和 UW 两行。）读法：档位按开发集归，测试集上很多系统实际超档。NeMo 名义第一，但它的 en→zh 高延迟档测试集 LongYAAL 是 28.3s，findings 说它"经常缓冲一整句中文、在对应语音结束很久之后才输出"。**真正落在 2–3s 的系统，xCOMET-XL 是 0.73–0.78。**

**各队做法**【PDF】
- **NeMo（NVIDIA，名义第一）**：级联。`parakeet-unified-en` 流式 ASR（80ms 帧，低延迟档 en→zh 上下文 [70,12,12] 帧）+ Qwen3 / Qwen3.5 系 LLM + **LCP（即 LocalAgreement 类）**；连续空白 token 判句尾（en→zh 阈值 800ms，其他方向 1600ms）。上下文赛道用 boosting-tree 词偏置喂 ASR。论文表 1（MCIF 开发集，Qwen3-4B，en→zh 低档）：WER 6.63、COMET 82.15、LongYAAL(CU) 1.88s。
- **MLLP-VRAIN UPV**：Parakeet-TDT-0.6B-v3 + Qwen3.5-27B（int4 量化，<24GB 显存）。测了三种黑盒策略：LCP、LACP（Levenshtein 放宽）、**SoftLCP**（Ratcliff/Obershelp 找"锚点"token，锚点之前的贪心接受；γ=3、σ=0.6）。结论见 §3。低延迟档另用 mask-k 重译（k=2，未提交的后缀先"试探性"显示）。灾难恢复：提前出句号卡死时允许回改最后 2 个 token；振荡幻觉用 gzip 压缩比 >2.4 触发温度回退。
- **CUNI-Align = AlignAtt4LLM**：Qwen3-ASR-1.7B + 强制对齐器 + Gemma-4 E4B，vLLM。首次把 AlignAtt 用到 decoder-only LLM，见 §3。
- **CPII-HK**：Qwen3-Omni 端到端，测试时 wait-k 变体 + 多轮对话格式 + assistant 预填 + KV 缓存，Silero VAD 切长音频。
- **CUHKSZ**：Qwen3-Omni-30B-A3B，多轮对话，模型自己出 `<wait>` token（在句法感知分块上微调）。
- **PINCH-AST**：Qwen3-ASR-1.7B + Qwen3.5-4B + 字符级 / CJK 感知的 LCP 重译。
- **CUNI-Pocket**：唯一的端到端小模型（Canary-1B-v2 + AlignAtt），没做 en→zh。

**findings 的结论**【PDF】
- 除一个端到端提交外全是级联；全面转向 LLM。
- CA 延迟平均比 CU 高约 0.3s。
- 高延迟档对最强系统的质量增益很小。
- 域外数据（YODAS）延迟平均高约 1.0s。
- **额外上下文**：UPV 增益最大，三个方向和两档平均 **+2.75 xCOMET**；NeMo 基本持平；CUHKSZ 在 en→zh 上略降。"用得对"时主要帮助实体识别和翻译。UPV 的做法是 ASR 词增强（GPU-PB）+ MT 侧对预翻译术语做词面检索的 RAG。

**IWSLT 2025（基线年）**：我没读 2025 findings 原文。2026 年的论文称 CUNI（Whisper + AlignAtt，EuroLLM-9B + LocalAgreement）是 2025 表现最好的系统【PDF，AlignAtt4LLM 论文的转述】。CUNI 2025 论文：en→zh ACL6060 dev，BLEU 46.44 / StreamLAAL 3698ms（CU）【页，[arXiv 2506.17077](https://arxiv.org/html/2506.17077v1)】。CMU（InfiniSST，Wav2Vec2 + Qwen2.5-7B）en→zh ACL60/60 dev：BLEU 44.3，StreamLAAL 2.2s CU / 2.7s CA `(unverified，搜索摘要)`。

**WMT 2026**：没有流式相关的共享任务（未找到）。General MT 任务见 §4。

## 3. 级联 LLM 同传的策略（LocalAgreement 之外）

按"能否用在 llama.cpp 上的冻结通用 MT 模型"分类。

**A. 黑盒、可直接套用（不需要注意力、不需要微调）**
- **SoftLCP / LACP（UPV，IWSLT 2026）**【PDF】：在 MT 侧，SoftLCP 相比 LCP 的 YAAL **低约 0.3–1s**，但 xCOMET "明显下降，块越小越严重"（MCIF，Qwen3.5-27B，三个 en→X 方向；具体值只在图 4）。UPV 自己最终**没用它**，MT 侧仍用 LCP，理由是去年人工评测更偏好延迟高但质量好的系统。本项目的一致性是在 MT 模型 token 上比的，放宽规则要小心"困难→困的"那类切词问题。
- **mask-k 试探性输出**【PDF】：未达成一致的后缀去掉末尾 k 个 token 后先显示、允许下次覆盖。对字幕有用；对**出声**无用（说出去收不回）。
- **hold-n / wait-k**：UPV 的非正式预实验里在 ASR 侧比 LCP 类差，被弃；CPII-HK 用 wait-k 变体驱动 Qwen3-Omni，en→zh 低档 0.76 @ 2.8s，优于基线（0.72 @ 2.7s）。
- **RALCP**（Wang 等，[arXiv 2309.06706](https://arxiv.org/abs/2309.06706)）：对束搜索候选做放宽的前缀投票以降延迟；摘要无数字。需要束搜索，llama-server 上不划算。
- **多轮对话格式 + 预填 + KV 缓存**（Conversational SimulMT [arXiv 2402.10552](https://arxiv.org/html/2402.10552v4)；InfiniSST [arXiv 2503.02969](https://arxiv.org/abs/2503.02969)；CPII-HK）：把源块和译块交替追加，缓存可复用。Conversational SimulMT 报告比"离线提示"快最多 2 倍、AL 平均低 1.17 / 1.50；InfiniSST 报告同质量下 **CA 延迟低 0.5–1s**。但两者都**需要微调**——Conversational SimulMT 的零样本试验里 Llama2-7b 的 COMET 只有 58.76（离线 84.95）。Hy-MT2 只认固定模板，不会零样本接受这种格式。本项目的 Hy-MT2 调用已经能复用提示词缓存（0.1–0.23s / 次），这条路的计算收益对我们有限。

**B. 需要读模型内部状态**
- **AlignAtt4LLM**（[arXiv 2606.03967](https://arxiv.org/abs/2606.03967)，[代码](https://github.com/QuentinFuxa/AlignAtt4LLM)）【PDF】：把源文作为提示词里的显式片段，离线挑每个语言对 top-8 个"翻译专用"自注意力头，生成最多 16 个草稿 token，只接受注意力峰值落在已可见源文之内的前缀。只追加、不回改。需要在推理引擎里截取这些头的 Q/K 张量（他们给 vLLM 的 Gemma 注意力模块打了补丁）。
  - MCIF 开发集（21 段，LongYAAL）：en→de 低档 xCOMET-XL 0.875 @ 2.00s CU（基线 0.748 @ 1.81s）；**en→zh 低档 0.743 @ 1.95s（基线 0.750 @ 1.91s）、高档 0.778 @ 3.27s（基线 0.795 @ 3.48s）——中文方向不如基线**。作者归因于 Gemma-4 E4B 的中文弱，并点名 Hy-MT-1.5 等翻译专用模型是下一步。
  - 论文称 LocalAgreement "通常比 AlignAtt 延迟更高"，但**没有给同一模型上 AlignAtt 对 LocalAgreement 的直接对比数字**。CUNI 2025 论文同样只有定性说法。
  - 对本项目：llama-server 不暴露注意力，要改 llama.cpp 或换 vLLM / MLX 自己接。成本高，中文方向证据为负。

**C. 需要训练（学出来的读写策略）**
- **T3PO**（§1）：这一类里唯一有现成中英权重和 GGUF 的。空输出 = WAIT，每次 ASR 更新只调一次，不需要两次假设比对。
- **EAST**（[arXiv 2504.09570](https://www.arxiv.org/pdf/2504.09570)）：Llama-3-8B 微调，`<|end-of-read|>` / `<|end-of-write|>` 交织成一条序列，KV 缓存不重算；用 low / medium / high 指示 token 控延迟；含 zh↔en（WMT22）。低延迟区比 Conversational SimulMT 平均约 +1.5 BLEU；de→en 每词墙钟 49.9ms，对比 wait-k 重算缓存的 977.2ms。【页】
- **ExPosST**（[arXiv 2603.14903](https://arxiv.org/abs/2603.14903)）：预留源 token 的位置槽，使缓存在读写交替时不失效；LoRA 微调；只做了 en→欧洲语言；比 Conversational SimulMT 高 1 BLEU 以上。【页】
- **SimPOTrans**（[arXiv 2610.35042](https://arxiv.org/abs/2610.35042)，2026-10-26）：用 RL 把离线语音翻译模型自适应成对话式同传，靠改块大小调延迟；en→de/zh/ja，ACL 60/60 和 MCIF；摘要无数字，未见权重。【页】
- **"类人策略"**（[2026.iwslt-1.2](https://aclanthology.org/2026.iwslt-1.2/)）：在 READ/WRITE 之外加 Sentence_Cut、Drop、Partial_Summarization、Pronominalization；en–zh/de/ja，ACL 60/60；摘要称 Drop + Sentence_Cut 组合最稳，无数字；要构造训练参考。【页】这是唯一直接针对"译文语音比原声长导致越拖越久"的工作（见 §6 Xue 等的发现）。
- TransLLaMa（arXiv 2402.04636）、Koshkin 等的零样本工作（arXiv 2406.13476）、Agent-SiMT（arXiv 2406.06910）、SiLLM、DiG-SST：这一轮没有重读原文。搜索摘要的要点是：零样本提示下 GPT-3.5 / GPT-4 几乎不产生 WAIT token；EAST 论文称 Agent-SiMT 需另训一个传统策略模型且无法复用 KV 缓存。均标 `(unverified)`。SiLLM、DiG-SST 未检索。

**对 "相对 LocalAgreement 能省多少 LAAL" 的回答**：文献里**没有**在同一冻结 LLM、同一数据上把这些策略和 LocalAgreement 并排的干净数字。能引用的只有：SoftLCP 对 LCP −0.3~−1s（有质量损失）；InfiniSST 对其基线 −0.5~−1s CA（需训练）；AlignAtt"通常更低"（定性）。

## 4. MT 模型

- **Hy-MT3（2026-11-24）**【页】[README](https://raw.githubusercontent.com/Tencent-Hunyuan/Hy-MT3/main/README.md) · [arXiv 2611.27673](https://arxiv.org/abs/2611.27673) · [GGUF](https://huggingface.co/tencent/Hy-MT3-30B-A3B-GGUF)
  - 仍是 1.8B / 7B / 30B-A3B 三档，GGUF 模型卡标 Apache-2.0，架构标签仍是 `hy_v3`，30B-A3B 的 Q4_K_M 19.5GB、Q8_0 32.8GB。语言 38→102。
  - 相对 Hy-MT2（真实场景数据，厂商自测）：误译 −43%、漏译 / 增译 −74%、指令跟随错误 −40%。没有公开的 zh↔en 分项数字（都在图里）。评审工具换成了自家的 TransRubric。
  - 提示词模板与 Hy-MT2 相同（含术语模板"参考下面的翻译：X translates to Y"和背景信息模板）。未提流式用法。
  - 现有 llama-b11064 能否直接加载 `(unverified)`——架构名相同，但 README 只说"用最新的 llama.cpp"。
- **WMT26 General MT**【PDF】[2026.wmt-main.48](https://aclanthology.org/2026.wmt-main.48/)：23 个语言对，**没有 zh→en**，中文相关只有 en→zh（简 / 繁）和 zh→ja。en→zh（简）人工评测（cESA）前列：UvA-MT 79.5（GPT-5.4 + Gemini-3.5-Flash 集成）、Gemini 3.1 Pro 79.3、Lumen 78.6、HW-TSC 78.4（openPangu-7B + **HY-MT2-7B** 出候选，DeepSeek-V4-Flash 融合）……开放权重单模型里 Gemma 4-31B 72.3、Qwen 3.6-27B 63.8。**Hy-MT2 没有作为独立系统参评**，所以没有它的 WMT26 名次。主办方预选开放模型时（WMT25 数据，GEMBA-ESA，GPT-5.4 评审，en→zhHans）：Gemma-4-31B-IT 88.4、DeepSeek-V4-Pro 87.0、Qwen3.5-397B-A17B 86.2、TranslateGemma-27B 75.2。
- **TranslateGemma**：未发现新版本；UPV 指出它只认固定提示词模板，对提示词变化和外部上下文插入不稳【PDF】。
- **PLaMo 3 Translate**（PFN，2026-11-05；0.8B / 2B / 8B / 31B）【页】[公告](https://www.preferred.jp/en/news/pr20261105)：自称 0.8B 就超过 TranslateGemma 和 Hy-MT2，但评测是日语为中心的自有基准、无数字；许可是 PLaMo Community License（年收入 >10 亿日元需商业授权）；支持术语表；53 种语言，中英对未确认。
- **Index-Translate**（Bilibili，2026-09-30；2B / 9B / 35B-A3B preview，基于 Qwen3.5，Apache-2.0）`(unverified，只有聚合站和新闻)`。注意基于 Qwen3.5 意味着混合架构，llama.cpp 上可能有和本项目 Qwen3.5 同样的"每次全量重算"问题 `(unverified，推断)`。
- **Qwen-MT 开放权重、Seed-X 新版**：未找到。
- **术语支持小结**：Hy-MT2 / Hy-MT3 有固定术语模板；T3PO 无内置、靠指令；Qwen3.8-LiveTranslate API 有 `corpus.phrases`（源词→译词）；Gemini Live Translate 无专用字段，靠 `systemInstruction`（只能在会话建立时设）；PLaMo 3 支持术语表。

## 5. 闭源系统怎么做、怎么量

- **Qwen3.8-LiveTranslate**【页】：Hybrid-MoE 的 Thinker–Talker。Thinker 把视频、音频、源文、译文按时间顺序交织成**一条因果序列**端到端生成（"Interleave 架构"，听过的音频和出过的译文都可缓存复用）；Talker 用译文 + 源音频合成保留音色的语音。60 种输入语言、29 种语音输出。LAAL 2.8s→2.3s；另有自建多说话人基准 Omnilingua-MSpeaker（14 方向，未公开）。上一代 Qwen3.5-LiveTranslate-Flash（2026-05-21）：语音到语音"平均每 token 延迟 2.8s"，测法未说明。
  - **`TECH-STACK.md` 里那四个对标数字（2.3 / 2.5 / 2.8 / 3.1s）本轮未能复核**：`qwen.ai/blog` 是 JS 渲染页，抓取只拿到标题；Alibaba Cloud 的镜像文字里只有 2.8→2.3，竞品数字在图里。没有用真实浏览器重试（会动用户的 Chrome 会话）。也没有找到这四个数字的更新版本。
- **Gemini Live Translate**【页】：音频进、音频出，100ms 一块，连续生成不等轮次；默认"即时音色复刻"或 2000+ 预设音色。Gemini 4 版（2026-12-02）在 Gemini 3.5 版之上降低首译等待并改进回声处理（不重译自己的输出）。评测：FLORAS、ACL 60/60、MCIF 上 12 个语言对共 1500 段；指标 **Start Offset、S2S YAAL**、S2S AutoMQM、UTMOSv2、WavLM 相似度 / 一致性；自称在质量–延迟帕累托前沿，数值只在图里。
- **Seed LiveInterpret 2.0**【页】：见 §1。指标体系自成一派：VIP / SVIP（人工判定的有效信息比例）、AL、LAAL、FLAL（段落级首次确定输出的时间）。它的句级 S2S 数字：zh→en LAAL 3.79s、en→zh 3.12s；长音频 S2S AL 5.18s / 4.75s。
- **GPT-Realtime-Translate**【页】：专用端点 `v1/realtime/translations`，边收边出译音和文本增量，$0.034 / 分钟。官方页没有任何延迟或质量数字，也没列语言。
- **Hy-SimulMT 的官方运行时**（开源，但可当作"厂商怎么做"的样本）：800ms 轮次、1.6s 刷新、提交时重译、30s 重置上下文。
- **XunFei 同传**：只在 Tencent 表里出现（73.4 / 57.0 / 57.5 / 70.9），未查其自有资料。
- 9 月以来的新发布：Hy-SimulMT（10-26）、Gemini 4 Live Translate（12-02）。Seed、OpenAI 未见新版。

## 6. 评测实践

**延迟（文本输出）**
- 长音频 / 不切分已是默认设定。IWSLT 2026 主指标是 **LongYAAL**（Polák 等，"Better Late Than Never"，[arXiv 2509.17349](https://arxiv.org/abs/2509.17349)：YAAL 是对 AL / LAAL 的修正，LongYAAL 是其长音频版；配套 SoftSegmenter 用词级对齐把系统输出重切到参考句上）。**StreamLAAL**（Papi 等 2024，用 mWERSegmenter）为兼容去年仍在报；同表还有 LongLAAL、LongDAL。
- 表 36 里同一系统的 LongYAAL 和 StreamLAAL 通常只差 0.1–0.3s，LongDAL 则高 1s 左右。
- CU / CA 都报；CA 只有在统一硬件上才可比。
- ATD：IWSLT 2026 不用了。Seed 用 AL / LAAL / FLAL；Tencent 用 StreamLAAL；Qwen 用 LAAL；Google 用 YAAL + Start Offset。

**延迟（语音输出）**
- Xue、Ouyang、Li，[2026.iwslt-1.3](https://aclanthology.org/2026.iwslt-1.3/) / [arXiv 2606.15059](https://arxiv.org/html/2606.15059)【页】：对生成的译音跑 ASR（Qwen3-ASR-1.7B）+ 强制对齐（Qwen3-ForcedAligner-0.6B）得到 token 级时间戳，取**token 结束时刻**；用句向量对齐到源句；逐句算 YAAL 和 xCOMET-XL 再汇总；源流结束后才生成的 token 不计。[代码](https://github.com/SakaiXue6666/Speech-to-Speech-Latency)。
- 他们的关键发现：**长音频上延迟会累积**，累积量跟"译音时长 − 原声时长"走。en→zh 译音通常更短，偏移小且稳定；en→ja 译音更长，末尾偏移超过 200s。本项目 zh→en 是"译音更长"的方向，`TECH-STACK.md` 里离线对齐时 zh 10 段有 7 段要提速，是同一个现象。
- Google 的 "S2S YAAL" + Start Offset 是同一思路的厂商版本。
- 本项目的 EVS（出声 − 单元首段源文时刻）和 L_play 是自定义指标，和上面任何一个都不直接可比。

**质量**
- IWSLT 2026：xCOMET-XL 为主（不是 XXL），chrF、BLEU 为辅；en→zh 上 COMET 和 BLEU / chrF 的排序会相反（UPV 的 chrF 比 NeMo 高 1.6、xCOMET 低 0.067）。
- WMT26 自动评测任务【页】[2026.wmt-main.49](https://aclanthology.org/2026.wmt-main.49/)：三个主任务上，**无监督的 LLM 评审优于所有传统和有监督指标**；无参考的 LLM 评审也很有竞争力；Gemma 4 这类开放权重模型与闭源前沿模型大体相当。摘要未点名 MetricX / xCOMET 的具体名次。WMT26 人工评测换成了 cESA（并排的错误片段标注）。
- 厂商：Qwen 用 xCOMET-XXL；Tencent 用 GEMBA（评审模型 "GPT6.1-Sol" `(unverified，二手)`）；Google 用 AutoMQM；Seed 用人工 VIP。
- 对本项目的含义：GEMBA 式 LLM 评审是当前主流做法之一，本项目的 `judge.py` 路线站得住；要和外部数字对表，缺的是 xCOMET-XL（比 XXL 小）和 LongYAAL。

**工具**
- **OmniSTEval**【页】[GitHub](https://github.com/pe-trik/OmniSTEval)：Apache-2.0，`pip install OmniSTEval`；输入 JSONL（`source`、`prediction`、`delays`、`elapsed`、`source_length`）；长音频 LongYAAL / LongAL / LongLAAL / LongAP / LongDAL 的 CU 和 CA 版；中日文自动走字符级；不支持语音输出；StreamLAAL 不在其 README 的清单里（IWSLT 用另外的工具算）。
- **SimulStream**（[arXiv 2512.17648](https://arxiv.org/abs/2512.17648)）：取代 SimulEval 的运行 + 演示框架，支持长音频上的增量解码和重译。SimulEval 只支持增量解码、假设短句输入。

## 7. 值得在本机测的（最多 4 项，按顺序）

排序原则：先做便宜且不改架构的，再做可能动到延迟主因的。所有下载和安装都要先经用户同意。

1. **Hy-MT3-30B-A3B 直接替换 Hy-MT2-30B-A3B。**
   - 来源声称的收益：相对 Hy-MT2 误译 −43%、漏译 / 增译 −74%（真实场景数据，厂商自测，非中英专项）。
   - 为什么第一：成本最低（下载 19.5GB，`interp/profiles.py` 换路径，两个方向各跑一次 `simbench` + `judge`）。"增译"正是 LA 的痛点——Hy-MT2 会给未完成的前缀编结尾，靠省略号压着；如果 Hy-MT3 少编，可以试着把 `holdback` 从 2 降下来换延迟。
   - 预期要清醒：金标准转写上 Hy-MT2 已经 97–99 分，FLEURS 上质量头部空间很小；30 句评审分辨力 ±2，要 60–100 句。主要看 LAAL 和 holdback 能否下调。
   - 风险：现有 llama-b11064 能否加载未核实；单次调用耗时是否仍是 0.1–0.23s 要量。

2. **T3PO 作为"策略 + 翻译"一体，替换 LA-2 + Hy-MT2。**
   - 来源声称的收益：**没有可引用的数字**（官方只有图）。旁证是 Tencent 表里 R2T2→T3PO 级联在 FLEURS 上 89.4，高于 Qwen3.8-LiveTranslate 的 88.4（指标未命名，厂商自测）。
   - 为什么值得：它是这一轮里唯一同时满足"中英、开放权重、有 GGUF、llama-server 可用、文本输入"的学习型读写策略，接口和本项目几乎一一对应（每次 ASR 更新调一次；空 = 等待；只追加）。LA 的结构性代价是"至少等两次假设 + 扣 2 个 token"，学出来的策略没有这个下限。
   - 成本：下载 Q6_K 12.1GB；在 `simbench` 里加一个策略适配器（拼 `<STREAMING_HISTORY>` / `<CURRENT_INPUT>`，按空 / 非空分支）；复用已录的 ASR trace 做 A/B。
   - 三个要先量的风险：(a) 14B 稠密模型的单次调用耗时——激活参数约是 30B-A3B 的 4–5 倍，若 >0.5s 会像 Qwen3.5 那样把 LAAL 吃回去；(b) 它假设输入文本稳定（官方配 R2T2 的"只追加"ASR），而 X-ASR / Nemotron 的 partial 会回改，喂之前要先取稳定前缀，这会加 ASR 侧延迟；模型卡自己也说对不流利 ASR 输出未充分评估；(c) Q5 / Q6 量化对读写决策的影响未知。

3. **术语表同时喂 ASR 热词和 MT 术语模板（`TECH-STACK.md` 里已列为下一步）。**
   - 来源报告的收益：IWSLT 2026 额外上下文赛道，UPV（ASR 词增强 + MT 侧预翻译术语检索）三个方向、两档平均 **+2.75 xCOMET**；同一赛道 NeMo 基本持平、CUHKSZ 在 en→zh 略降——收益取决于接法，不是白送的。
   - 为什么排第三而不是第一：它动的是质量瓶颈（ASR 专名，评审分 75–81 对 97–99），不动延迟；且 FLEURS 测不出来，需要一套带专名和术语表的测试集（MCIF / ACL 60/60 带论文 PDF，是现成的），这本身有成本。
   - 成本：sherpa-onnx 热词（transducer 支持）+ Hy-MT 术语模板，都是已有接口；主要工作量在测试集和"只注入本句命中的术语"的检索逻辑（UPV 的做法）。注意 Hy-MT2-1.8B 的背景模板泄漏先例，术语模板在 30B-A3B 上要先验无泄漏。

4. **Hy-SimulMT 端到端（等 llama.cpp 支持落地，或在用户同意后从 PR 分支构建）。**
   - 来源声称的收益：RealSI 长音频 StreamLAAL ≈3s、质量超过 5 家商用 API 中的 4 家（厂商自测）；短句表上 FLEURS 90.3，对比级联 R2T2→T3PO 的 89.4。
   - 为什么排最后：现在跑不了——PR #31198 是 Draft，只有 `llama-mtmd-cli`，没有 `llama-server`，一个月没动静；官方路径要 Linux + NVIDIA。而且它把 ASR 搬到了 GPU 上，正撞上本项目记录在案的 R2T2 问题（桌面一忙就落后实时几十秒）；官方运行时还会在提交时回改译文，和"已出声不回改"冲突，需要自己写只追加的驱动。
   - 成本：构建 PR 分支的 llama.cpp（不动 brew）+ 下载 19.7GB + 写一个逐 800ms 喂音频的驱动。建议先只做一次离线的质量 / 实时率摸底，再决定要不要接进管线。

**评测侧的配套建议（不算在 4 项里）**：加一个导出 OmniSTEval JSONL 的开关，报 LongYAAL（CU / CA），这样本项目的数字才能和 IWSLT 表 36 对上；需要 `pip install OmniSTEval`，要用户批准。语音侧可按 Xue 等的定义补一个"译音 token 结束时刻"的 YAAL，本项目已有 ASR 回读（`tts_bench` 的内容正确率）可复用。

## 8. 看过、不建议做的

- **AlignAtt4LLM**：要在推理引擎里截 Q/K，llama-server 做不到；唯一的中文结果不如 LCP 基线（en→zh 低档 0.743 对 0.750）。等有人在翻译专用模型上复现再看。
- **SoftLCP / 放宽一致性**：换来 0.3–1s，但提出者自己因质量下降没用在 MT 侧；本项目按模型 token 对齐、且译文要出声不能回改，放宽的风险比字幕场景大。若要试，只能作为 `--set` A/B，不进默认。
- **mask-k 试探输出**：只对可回改的字幕有意义，出声场景无用。
- **多轮对话格式 / EAST / ExPosST / InfiniSST 式 KV 复用**：都要微调；Hy-MT 只认固定模板；本项目的 MT 调用已经命中提示词缓存，计算已不是 LAAL 的主因。
- **Hibiki / Hibiki-Zero**：没有中文，非商用许可。适配新语言要约 850–1000 小时数据加 RL 训练，超出本项目范围。
- **SeamlessStreaming、StreamSpeech、SimulS2S-LLM**：质量已被甩开或没有中英证据。
- **SimulS2ST-Omni**：有中英、Apache-2.0，但在唯一的横向表里四个集都低于 R2T2→T3PO 级联 5–11 分，且基于 Qwen2.5-Omni，无 llama.cpp / MLX 路径。
- **PLaMo 3 Translate**：许可受限、日语为中心、中英未确认。**Index-Translate**：未在一手来源核实，且基于 Qwen3.5（混合架构的缓存问题）。**TranslateGemma**：无新版，模板僵硬。
- **wait-k 驱动的 Qwen3-Omni（CPII-HK 做法）**：GPU 上的全模态模型，en→zh 0.76 @ 2.8s，没有超过"流式 ASR + LLM"级联的迹象。

## 9. 最大的不确定点

1. **T3PO 和 Hy-SimulMT 都没有可引用的延迟–质量数字**（没有论文，结果在图里，唯一的横向表指标未命名且由参评方制作）。两者的排序只能靠本机实测。
2. **各家延迟数字互不可比**：LAAL / StreamLAAL / LongYAAL / AL / FLAL / Start Offset，文本还是语音、CU 还是 CA、短句还是长音频都不同。"闭源系统 2.3–3.1s"很可能是文本滞后（推断，Qwen 未说明）；有独立测量的语音延迟只有 Seed 2.0 的 5.3s 一例。本项目 EVS 目标 2–4s 是否与业界口径一致，需要先统一指标再判断。
3. `TECH-STACK.md` 里的四个对标数字本轮无法复核（JS 页面）。
4. Hy-MT3 对 **zh↔en** 的增益没有分项数字；它在未完成前缀上的行为（是否还编结尾）完全未知。
5. 抓取工具读不到图表，也可能在转述表格时出错；标【页】的表格数字（尤其 Seed 论文的大表、Tencent 短句表）在写进 `TECH-STACK.md` 之前应人工对一遍原文。

## 10. 搜索日志

**停止条件**：一轮搜索只带来边角材料、且不改变笔记里已有的任何结论即停。**已触发**：最后一轮（"2026 年 10–11 月 LLM 同传策略、LocalAgreement 对比、中英"扩展搜索 + 中文关键词"开源 同声传译 大模型 2026年11月"扩展搜索）只返回了已读过的 AlignAtt4LLM / CUNI 2025 和 2024 年的旧论文，以及已记录的 Hy-SimulMT，没有新系统、没有改动任何结论。

**搜索过的查询（共 6 轮，约 25 次搜索）**
- IWSLT 2026 simultaneous track findings；IWSLT 2025 CMU InfiniSST / CUNI AlignAtt LocalAgreement
- Kyutai Hibiki-Zero languages Chinese；mlx-community Hy-SimulMT / T3PO / hibiki-zero
- Qwen3.8-LiveTranslate LAAL FLEURS；Qwen LiveTranslate open weights
- Gemini Live translate LAAL；gemini-4-live-translate；OpenAI gpt-realtime-translate docs
- Seed LiveInterpret 2.0 paper；Seed LiveInterpret 3.0 / 2.5
- Hy-MT2 WMT 2026；Hy-MT3；open-weight translation model Oct–Nov 2026（Hy-MT / Qwen-MT / Seed-X / TranslateGemma）；Bilibili Index-Translate
- WMT 2026 general MT findings zh-en；WMT26 metrics shared task
- SimulMT LLM KV cache incremental decoding；AlignAtt / translation heads decoder-only black-box policy；LocalAgreement zero-shot wait token 2026
- open-weight simultaneous S2ST zh-en 2026；Youdao Confucius4 T3PO；SimulS2ST-Omni；Meta Seamless successor / StreamSpeech / SimulS2S-LLM / StreamUni
- LongYAAL / OmniSTEval / SoftSegmenter；开源 同声传译 大模型 中英 2026年11月

**读过的一手来源**
- PDF 全文转文本：IWSLT 2026 findings（2026.iwslt-1.39）、WMT26 General MT findings（2026.wmt-main.48）、AlignAtt4LLM（arXiv 2606.03967）、MLLP-VRAIN UPV（arXiv 2606.17255）、NeMo（2026.iwslt-1.23）、CPII-HK（2026.iwslt-1.27，只读了摘要和方法要点）
- 页面：iwslt.org/2026/simultaneous；ACL Anthology 2026.iwslt-1 卷目录、1.2、1.3、wmt-main.49；arXiv 2602.11072、2603.14903、2605.22064、2507.17527v3、2402.10552v4、2504.09570、2506.17077、2606.15059、2610.35042、2611.27673、2603.11578、2512.17648、2507.07803、2503.02969、2309.06706、2504.15509、2406.03049；GitHub Tencent-Hunyuan/Hy-SimulMT、Hy-MT2、Hy-MT3、netease-youdao/Confucius4-T3PO、pe-trik/OmniSTEval、llama.cpp PR #31198；HF 模型卡 tencent/Hy-SimulMT-30B-A3B(-GGUF)、tencent/Hy-MT3-30B-A3B-GGUF、netease-youdao/Confucius4-T3PO(-GGUF)、HA-SA-ki/SimulS2ST-Omni、kyutai/hibiki-zero-3b-pytorch-bf16、facebook/seamless-streaming；Alibaba Cloud 博客（Qwen3.8 / Qwen3.5 LiveTranslate）；Google 博客（Gemini 3.5 / Gemini 4 Live Translate）和 Live API 文档；OpenAI 模型页；PFN 公告；腾讯云开发者社区文章

**没读到 / 失败的**
- `qwen.ai/blog?id=qwen3.8-livetranslate`：JS 渲染，只拿到标题。
- `Hy-SimulMT/README_CN.md`：404；TTS 文档 `SimulInfer/docs/TTS.en.md` 未读。
- IWSLT 2025 findings 原文、PINCH-AST / CUHKSZ 系统论文、SimulS2ST-Omni 论文（arXiv 2607.19810）、R2T2 论文（arXiv 2611.06043）、PFN 技术博客、TransLLaMa / Agent-SiMT / SiLLM / DiG-SST 原文：未读。
- 没有任何来源要求提供联系方式；所有请求未携带个人信息或项目名。
