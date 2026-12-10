# Dragoman 方案与实现评估 · 2026-09-20

> **存档说明（2026-12-10 公开发布时加）**：这是 2026-09-20 对当时实现的一次评审，写完后没有回改。现状和全部实测数字以 [`TECH-STACK.md`](../TECH-STACK.md) 为准。§0–§4 的结论描述的是那一天的代码，其中"选型不要再动"等判断后来被推翻（见文末 §5 和 TECH-STACK）。文中的文件路径是当时的目录结构；"用户""你"指项目作者（这些笔记是作者和 AI 编程助手一起工作时留下的）；提到的 `AGENTS.md`、`SPEC.md`、早期实验笔记（spike）以及 `demo-out/`、`bench-data/`、scratchpad 里的文件没有随仓库发布。

> 对象：`dragoman/`（实现）+ `dragoman-arch.md` / 早期实验笔记 / `dragoman/TECH-STACK.md`（三代方案文档）+ `simultaneous-interpreting-expert-review.md`（专家评审）
> 方法：**代码为准，文档中的每条断言当作待验证命题**。三代文档层层叠加，实现已经跑在所有文档前面，所以本评估的价值在**差量**，不在复述。
> 证据口径：下文标 **[代码已验证]** 的是我本次逐行读代码 + grep 确认的事实（给出文件:行）；标 **(文档转述，未验证)** 的是文档里的实测数字，我没有运行环境（需 llama-server + 模型 + 音频设备），不做二次背书。

---

## 0. 结论先行

**选型层（ASR/MT/TTS）没有问题，不要再动。** 三段都有真实测量支撑，TTS 的三方 A/B（Qwen3 vs MOSS vs VoxCPM2）是这批文档里质量最高的一份证据。

**所有未解决的问题都在编排/策略层**，而且两轮专家评审（人文侧 + codex 技术侧）也都指向同一处："不是换模型"。但**评审开出的药方在代码里只落地了一半**：提示词契约写了，契约的返回值被扔掉；句法边界检测函数写了，从来没被调用；四进程拓扑写进架构，实现里塌成单线程串行。

**最致命的一条**：项目唯一的可执行验收门（`bench.py`）测的不是出厂的那套系统——它跑的是关掉 wait-k、关掉同传契约、换了 TTS 模型、换了全部音色参数的另一条路径，而且它算的 L 是"生成出首块音频"而不是"真的出声"。**这条门已经悄悄和产品脱钩了**，于是 EVS 从架构文档里的 ≤2s 漂到 TECH-STACK 里的 3–10s，没有任何自动化断言拦住它。

---

## 1. 方案（文档）评估

### 1.1 站得住的判断
- **级联 vs 端到端**：结论正确且论据扎实（X-Translator 模块化、IWSLT 2026 两派都需要编排层、Apple Silicon 运行时成熟度）。2026 年在 Mac 上这个判断仍然成立。
- **ASR 按源语言方向双轨**（zh=Paraformer / en=Nemotron）：由实测错误样本驱动（同事→同士、we we go），不是拍脑袋。
- **MT 关思考**（`enable_thinking:false`）：真实踩过的坑，值钱。
- **TTS 定案 Qwen3-TTS**：`tts-research-2026.md §11` 的 A/B 是硬数据——只有 Qwen3 是真流式（首块 0.18–0.22s），MOSS/VoxCPM2 的 MLX 移植实为整句合成（2.3–9.3s 首音）。这条结论可以封存。
- **证据口径自查**（arch §11）：把"估算"和"实测"分开、主动作废此前错误结论，这个纪律是这批文档最好的部分。

### 1.2 方案与实现已经对不上的地方 [代码已验证]

| 架构文档说 | 代码实际 | 后果 |
|---|---|---|
| §5.5 四进程拓扑，TTS 独立 worker | `interp/tts_worker.py` **零引用**（grep 全仓无 import），TTS 塌进 controller 主线程 | 架构自己登记的 #1 风险（MLX 主线程）的解法，就写在仓库里没接上 |
| §4「提交与重置识别器分离」 | `asr_worker.py:188-202` `finalize_pause()` 每次 VAD 静音都 `recognizer.reset(stream)` | 与文档契约相反；VAD 触发的 reset 会在识别器自己的端点状态之外截断解码上下文 |
| §4「尾部保留到下一段，不得丢弃尾词」 | 从未实现；`_at_boundary`/`_BOUNDARY`（`asr_worker.py:92-100`）**定义了从不调用** | 专家评审 P0（句法边界驱动提交）的脚手架在，没通电 |
| §7 L = 源句尾 → **实际播放** | `bench.py:analyze()` L = `tts_first_audio.t - uend_wall`，而 `tts_first_audio` 在**生成**首块时触发（`pipeline.py:187-197`） | 文件回放模式下根本没有播放环节，指标结构上无法测"出声" |

### 1.3 文档自身的卫生问题
- "最终配置"里 `write_min=60` / `min_chars=40`，另一处写 `min_chars=15`，**代码默认是 `write_min=25` / `min_chars=15`(live) / `12`(pipeline)**。三处互相矛盾。
- `tts-research-2026.md §11`「最终 TTS 选型：维持 CustomVoice」已被后续"改用 Base 克隆音色"推翻，文档没回写。
- 三代文档（arch / 早期实验笔记 / TECH-STACK）没有明确的取代关系，新读者不知道哪份为准。

---

## 2. 实现评估 [全部代码已验证]

### P0 —— 测量与正确性（先修这三条，否则后面所有优化都无从判断）

**① `bench.py` 测的不是出厂系统**
`bench.py:130` 调用 `run_pipeline(wav, direction, TTS_MODEL, out_wav, log_path, mt_url=url)`，其余全走 `pipeline.py:130` `run_pipeline` 签名的默认值：

| 轴 | bench 跑的 | 产品（`live.py` / `simul_stereo.py`）跑的 |
|---|---|---|
| 提交策略 | `waitk=False`（整句端点提交） | `waitk=True`（稳定前缀） |
| MT 路径 | `interpret_mode=False` → `mt.translate()` 一次性直译 | `interpret_mode=True` → `mt.interpret()` H/Y/S 契约 |
| TTS 模型 | `TTS_MODEL=.../tts-cv`（CustomVoice） | `.../tts`（Base + 克隆参考） |
| 音色参数 | speed 1.0 / temp 0.7 / rep 1.05 / 无 context_chain | speed 1.25 / temp 0.2 / rep 1.8 / context_chain |

**每一根轴都不同。** 门上写着 PASS，跑的是另一台机器。这正是你自己规则里「手工复核超过两次的验收标准要变成可执行断言」要防的事——断言做了，然后和产品分了家。

**② 门的指标是架构文档明令禁止的那个**
`L = tts_first_audio - uend_wall`，`tts_first_audio` 是**生成**首块（`pipeline.py:187-197`）。架构 §7 和 codex 复评 #4 都要求用**实际播放时点**。`live.py` 的 `play_q` 是无界队列且无积压监控——生成时刻与出声时刻之间的漂移没有上界，**"EVS 3–10s" 里那个 10s 大概率就住在这个缺口里**。

**③ `uend_wall` 对前缀提交是编造的**
`asr_worker.py:128-130`：`uend = silence_start_wall`，若为 `None`（说话中途，也就是 wait-k 的常态）则 `uend = time.perf_counter() - rule2`。于是即便把 bench 指向 wait-k 路径，算出的 L 也无意义——分母是个常数偏移。**正解：让 ASR worker 把源音频样本时钟带进 commit 事件**（喂流时已经有 `src_sec`，只是没往下传）。

**④ 专家修复 #2 被提示词要了、又被代码扔了**
`mt_client.py` 完整解析 `consumed_end`（:83-90），`pipeline.py:224` 和 `live.py:95` 都是 `expr_pos += len(S)`——**整段 S 无条件消费**。codex 评审点名的"按 `consumed_end` 保留未译尾部与下一块合并"（碎片直译/成分悬空的解药）从未生效。
早期实验笔记里记的 `=`→`+=` 修复确实止住了无限重译，但修在了错的操作数上。正解：`expr_pos += clamp(consumed_end, 0, len(S))`，外加进度保护（WRITE 且 `consumed_end<=0` 时退回 `len(S)`，否则会卡死）。

**⑤ 去重启发式会静默吞内容**
`pipeline.py:218-221` / `live.py:88-91`：
```python
overlap = sum(1 for c in res.spoken_text[:20] if c in tail_prev)
if len(res.spoken_text) < 60 and overlap >= len(res.spoken_text[:20]) * 0.6:
    expr_pos += len(S); return      # 什么都没说，直接吞掉
```
这是**逐字符的集合成员判断**（`c in tail_prev`，80 字符窗口），不是前缀/子串重叠。中文高频字（的/是/在/我们…）会大面积误命中 → 整段 S 被判为"已说过"而丢弃。**在专家评审认定为机器唯一护城河的那个维度上（信息完整准确）静默丢内容。**

### P1 —— 延迟结构（EVS 从 2–4s 漂到 3–10s 的机制）

**⑥ `live.py` 把流式 TTS 的收益整个扔了**
```python
def speak(text):                                  # live.py:68-73
    chunks = []
    tts.synth(0, lang, text, lambda seq, pcm, first: chunks.append(pcm))
    pcm = np.concatenate(chunks)                  # 等整段合成完
    play_q.put(pcm)                               # 才入队
```
`pipeline.py` 的 `speak` 是逐块 `on_chunk` 发出的，`live.py` 改成了攒齐再入队。于是 TTS A/B 里赢下来的「首块 0.18–0.22s」在**实时主线路上完全没兑现**：每段都要等 `RTF × 段长` 全部合成完才出声。这是一条纯收益的修复。

**⑦ 单线程串行是 EVS 增长的结构性原因**
controller 主循环依次做：取 commit → `mt.interpret()`（阻塞 HTTP，`_stream` 默认 timeout **90s**）→ `tts.synth()`（阻塞 MLX，RTF×段长）→ 入队。这期间：
- ASR 的新 commit 堆在 `local_events` 里；
- `SILENCE=1.5s` 兜底 flush 根本没机会求值（循环被 speak 堵住）；
- MT 一旦挂起，最长 90s 整机静默。

`interp/tts_worker.py` **就是这条问题的解**（模型在子进程内部加载、`mlx_audio` 只在函数体内 import——写法是对的），但没人用它。早期实验笔记里记的"spawn 卡死"值得中立重测：spawn 不继承内存，`tts_worker.py` 的 import 位置已经是正确写法，所以**卡死的机制目前没有定论**。两个更可能的候选：① 父进程已通过 `InProcessTTS` 载入 TTS 模型，两个 Metal 上下文争用（架构 §5.5 自己就写了"不能默认两个 Metal 进程并行更快"）；② PCM 数组过 `mp.Queue` 的 IPC 死锁。（假设，需实测）

**⑧ 提交门槛与提示词自相矛盾**
`flush_mt` 在 `len(S) >= write_min(25)` 时就调 MT；而提示词写的是「通常 50-90 个源文符号才 WRITE」（`mt_client.py:19,33`）。而且 `boundary=True`（pause/eof commit）时 `write_min` 检查被整个跳过（`live.py:82`），再短的 S 也照样发一次 MT。于是**几乎每次 commit 都换来一次 0.5–0.9s 的阻塞往返，然后 MT 说 WAIT**。S 没被消费，下次 commit 带着 S+Δ 再来一遍，一路重算到 `max_s=180` 强制 WRITE。**纯浪费的阻塞往返，而且浪费量随 S 增长。**

### P2 —— 同传体感（专家评审开了单，代码里没有）
- **播放积压无监控、语速固定 1.25**：专家 P1「按队列积压动态调速」未实现；`play_q` 无界、无深度读数。译文比源语慢时延迟逐分钟累积，架构 §9 已登记此风险。
- **`_at_boundary` 未通电**：专家 P0「句法边界驱动提交」的代码就在 `asr_worker.py:96`，一行调用都没有。
- **无 AEC / 播放时不静音麦克风**：`live.py` 同时开 InputStream + OutputStream，无回声消除、无自我抑制 → 免耳机场景会自我翻译循环（架构 §9 已登记，仍未做）。
- **无会话代次 / 取消机制**：架构 §5.5 要求"会话代次贯穿全阶段"，代码里没有；切方向或打断后旧音频会继续播。

### P3 —— 卫生
- `interp/tts_worker.py` 全仓零引用（死代码，或者说"未接线的正解"）。
- `_at_boundary` / `_BOUNDARY` 定义未用；`live.py:16` `_trim_tail` import 未用。
- `live.py:221` finally 块无条件 `in_stream.stop()`，但 `--source-wav` 模式下 `in_stream is None` → 退出时必抛 `AttributeError`。
- `live_cli.py` 默认 `--tts-model=.../tts`（Base=克隆模型）且 `--clone-audio` 可选；不传时 `InProcessTTS` 走 `voice="Vivian"/"Ryan"` 分支——但 Base 官方无预置音色，mlx-audio 只是兜底出声。**这正是项目自己诊断过的"音色漂移"路径，默认参数就能踩进去。**

---

## 3. 最佳方案

### 3.1 主分叉（先定这个）

| | A. 保留级联，硬化策略层（**推荐**） | B. 把 READ/WRITE 决策内化进模型（CUHKSZ/omni 路线） |
|---|---|---|
| 做法 | 编排层重构：去串行化 + 契约真正生效 + 播放时钟度量 | Qwen3-Omni 骨干 + LoRA 内化读写策略 + 轻量流式 agent |
| 成本 | 数天，全在已有代码里 | 训练数据 + LoRA + Mac/MLX 流式运行时（当前不成熟） |
| 证据 | 两轮独立专家评审都判定"不是换模型"；本次代码评估定位到的问题 100% 在编排层 | 架构 §2 已论证 Mac 上不成熟，结论至今未被推翻 |
| 风险 | 低，可增量验证 | 高，且把"可定位延迟归属"这个级联的核心优势丢掉 |

**推荐 A。** 会让我改口的证据：去串行化 + 契约生效之后，若 EVS 中位仍 >4s 且瓶颈被证明是 MT 往返本身（而非排队），或碎片质量在有 H/Y 上下文 + 尾部保留后仍不可接受——那才该考虑 B。

### 3.2 次级分叉（A 之内的关键设计选择）

**当前**：用 35B MoE 跑一次阻塞往返，只为拿一个 WRITE/WAIT 二值决策。
**建议**：**决策本地化，MT 只管翻译**——
- **何时开口**由本地句法边界检测决定（`_at_boundary` 已经写好：英文按 `,/./and/but/that/which/when/because…` 切；中文按小句切）+ 长度兜底。零成本、零延迟。
- **MT 只做流式翻译**，仍然喂 H/Y 上下文和"意群重组/省略冗余/代词化"的同传模式提示词，但**不再返回 WAIT**，token 直接流进 TTS。

这一刀同时解决 ⑧（浪费的 WAIT 往返）、落地专家 P0（句法边界驱动），并让**一个小句译完即可立刻开合成**，不再为一次 WRITE/WAIT 仲裁付阻塞成本。注意别夸大：Qwen3-TTS 每次调用需要一个完整文本单元，MT 的 token 流**不能**半句喂进 TTS 再无缝接上（`context_chain` 只是近似，且早期实验已记录它会放大重复）——收益来自砍掉阻塞往返，不是 token 级流水。保留 `consumed_end` 作为**尾部保留**的信号，而不是 WRITE/WAIT 的开关。

### 3.3 执行顺序

**第 0 步（先于任何优化）——把门修回来**
1. `bench.py` 参数化并**默认跑产品配置**（waitk / interpret_mode / clone / speed / temp / rep），产品配置和门只留一处真相。
2. ASR worker 把 `src_sec` 样本时钟带进 commit 事件，替掉 `now - rule2` 的假 `uend`。
3. 播放回调里发 `play_start` 事件，`L = play_start − uend(样本时钟)`；同时记录 `play_q` 深度（待播秒数）。
4. 加一条回归断言：**待播秒数不得持续上升**（架构 §7 连续性指标，目前无人执行）。

> 没有这四条，后面每一步都无法判断是真改善还是换了把尺子。

**第 1 步——去串行化（延迟的结构性修复）**
5. `live.py` 的 `speak` 改回逐块入队（恢复流式 TTS 首音收益）。
6. 接上 `interp/tts_worker.py`：TTS 回独立 spawn 进程（模型在子进程内加载，父进程不在模块顶层 import mlx）。先做 30 行最小实验验证 spawn 是否真的卡死，再决定是否维持串行。
7. MT 往返加合理超时（5–8s，不是 90s）+ 失败降级，别让一次挂起换来整机静默。

**第 2 步——策略层（质量）**
8. `expr_pos += clamp(consumed_end, 0, len(S))` + 进度保护 → 尾部保留拼接真正生效。
9. 删掉逐字符去重启发式，换成前缀/子串重叠判断（或直接靠 `consumed_end` 消除重复，不再需要这个启发式）。
10. 通电 `_at_boundary`，按 3.2 把 WRITE/WAIT 决策本地化；`write_min` 与提示词阈值对齐（或随之取消）。

**第 3 步——同传体感**
11. 按 `play_q` 待播秒数动态调速（专家 P1），定义超载行为（追赶 / 丢弃 / 压缩译文）。
12. 会话代次 + 取消（切方向/打断）。
13. AEC 或播放时麦克风自抑制（免耳机场景的前提）。

**第 4 步——文档收口**
14. 三代文档定一份为准（建议 TECH-STACK 为现状、arch 为决策史），互相标注取代关系；统一 `write_min`/`min_chars` 数值、回写 tts-research §11 的 TTS 选型。

---

## 4. 未验证项清单（需要环境才能定论）
- EVS 3–10s、L 中位 1.57s / p90 3.27s、coverage 0.94、RTF 0.27/0.35、MT TTFT 0.16–0.18s —— 全部为**文档转述**，本次未复现。
- "MLX generate 在 spawn 子进程卡死"—— 需用干净方式（父进程不预初始化 MLX）重测，这是第 1 步的前提。
- 真实麦克风场景下的 ASR 质量（口音/远场/专名）—— 架构 §9 已标未验证，至今无数据。

---

## 5. 执行后回写（2026-09-20）
按 §3.3 执行完毕，结果与数字见 `dragoman/TECH-STACK.md`。对本评估自身的修正：
- **建议④（让 `consumed_end` 生效）被实测否定**：LLM 数不准字符 → 复读、积压 14s。尾部保留改为本地确定性切分（即 §3.2 方案），效果成立。
- **§2⑦ 的 spawn 假设**：两个候选机制都不对。实测原因是父进程 import 了 mlx；父进程保持 mlx-free 后 spawn 正常。
- **评估漏掉的三个更大的问题**（只有跑起来才看得到）：① 识别器端点在 Nemotron 分块间隙误触发，每 1.2s 丢词（覆盖率 0.15）；② 稳定窗口按 partial 次数计（Nemotron 下 = 4.4s）；③ `speed` 参数是空操作。
- TTS 独立进程 A/B 为**中性**（L_play 1.62 vs 1.64s）：本样本语速慢，合成阻塞不是瓶颈；保留是为消除失效模式，不是因为测到了收益。
