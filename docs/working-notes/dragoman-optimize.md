# Dragoman 优化进度（scratchpad，2026-09-20 起）

> **存档说明（2026-12-10 公开发布时加）**：这是优化过程的流水记录（2026-09-20 起，按时间追加），写完后没有回改。现状和全部实测数字以 [`TECH-STACK.md`](../TECH-STACK.md) 为准。前面各轮的"现产品配置"和待办只在当轮成立，后面的轮次会推翻它们。文中的文件路径是当时的目录结构；"用户""你"指项目作者（这些笔记是作者和 AI 编程助手一起工作时留下的）；提到的 `AGENTS.md`、`SPEC.md`、早期实验笔记（spike）以及 `demo-out/`、`bench-data/`、scratchpad 里的文件没有随仓库发布。

依据：`dragoman-review.md` §3.3。当时目录还不是 git 仓库，先做了一份本地备份。
测试用 stdlib `unittest`（asr-cn 环境无 pytest，不擅自装依赖）：`cd dragoman && $PY -m unittest discover -s tests -v`
PY=（装好依赖的 python）；llama-server 已常驻 :8089。

## 环境事实
- `/tmp/real-audio/ref_host.wav`（克隆参考）与 `/tmp/simul_*` 已被系统清掉 → fixtures 改为持久化到 `dragoman/fixtures/`。

## Todo
- [x] 0a 纯逻辑抽出 `interp/controller.py`（pipeline/live 两份 flush_mt 合一，MT 注入，可单测）
- [x] 0b ASR commit 带样本时钟 src_start/src_end（替掉 now-rule2）
- [x] 0c 虚拟播放时钟：L=play_start−src_end；待播秒数；斜率断言
- [x] 0d bench 默认跑产品配置（单一配置源）+ fixtures（60s EN 源 + zh 克隆参考）
- [x] 0e **基线**（修复前的产品配置数字）
- [x] 1a live.speak 逐块入队
- [x] 1b tts_worker spawn 最小实验（卡死是否可复现）
- [x] 1c MT 超时 90s→8s + 降级
- [x] 2a consumed_end 生效 + 进度保护 —— 实现后实测有害（复读），产品改走 decision=local
- [x] 2b 去重启发式换成真重叠判断
- [x] 2c A/B：decision=mt（契约）vs decision=local（句法边界触发 + 纯翻译）
- [ ] 3a 按待播秒数动态调速 —— **未做**：`speed` 是空操作，需自写时间拉伸；且实测总译文时长 < 源时长，积压是粒度问题（已修），非语速问题
- [x] 4 文档收口

## 决策/发现日志
- 09-20 **基线**（产品配置 en→zh，fixtures/en_declaration 75s）：EVS 中位 33.1s / p90 68.8s；ASR coverage 0.15；dedup 吞掉整句 "Mathematicians have a choice…"。日志：/tmp/dragoman-bench/baseline
- 09-20 **根因①（既有 bug）**：Nemotron ~1.1s 分块出 token，块间隙触发 sherpa rule2(0.6s) 端点 → VAD 仍在说话却每 1.2s reset，丢 1–3 词。修：nemotron `enable_endpoint_detection=False`，只信 VAD。coverage 0.15→1.00。
- 09-20 **环境**：机器在用电池 + GPU 被其他 app 占用；llama decode ~28 tok/s、prefill ~115 tok/s（新起 8090 server 对照一致 → 非旧进程问题）。spike 当时整句 0.5–0.9s。**今天绝对数字偏悲观，只比相对值；最终数字需插电重跑。**
- 09-20 **根因②**：稳定窗口按"4 次 partial"计数，是 zipformer(0.33s) 时代调的；Nemotron 1.1s/partial → 稳定等待 4.4s。改为按源时钟的时间窗。
- 09-20 **根因③**：每次 commit 一次 MT WAIT 往返（今天 1.5–3.5s/次），7 个 commit 串行堵 27s 才首次 WRITE。
- 原 wait-k 稳定窗口还有个潜伏 bug：recent 未满 4 条时直接取现有公共前缀 → 每个 utterance 首个 partial 零稳定性即提交。StablePrefix 已修。
- 09-20 consumed_end 生效后复读严重（积压 14s）→ 改本地句法边界决策：en EVS 33→9.3s。
- 09-20 连词软切：EVS −0.5s 但误切错义 → 移除。
- 09-20 Nemotron 0 改写 → en 稳定窗 0s：L_play 2.2→0.95s（旧口径）。
- 09-20 zh：识别器端点 reset 吃掉"分之"→ 数字错译；wait-k 下全部改 VAD-only。"reset 前补静音冲刷"方案更糟，已撤。
- 09-20 阈值按方向（zh 字符密度≈en 的 1/3）：zh 积压门 PASS。
- 09-20 spawn TTS 干净复测通过；A/B 中性；已接入 pipeline + live，并加"父进程不加载 mlx"的可执行守卫。
- 09-20 live.py：共用控制器/配置、逐块入队、修退出挂死（mp.Queue join）与 `--source-wav` 下 in_stream None 崩溃；假扬声器冒烟通过。
- 最终数字见 TECH-STACK.md。**待办：插电复测；真麦验证；EVS 门槛取舍。**

## 第二轮（2026-09-20 下午）：对标 Qwen3.8-LiveTranslate，目标"替代人工同传"
**停止规则（事先约定）**：一轮新配置若既不能把 LAAL 再降 ≥0.2s、也不能把 chrF 再升 ≥1 分（另一项不变差），即 Pareto 前沿不再移动 → 停。
**对标数字**（qwen.ai/blog?id=qwen3.8-livetranslate，2026-09-18，图表读数，FLEURS 19 语 70 方向平均，闭源 API）：
Qwen3.8 xCOMET-XXL 85.7 / LAAL 2.3s / ASR WER 6.6% / UTMOS 4.0；Seed LiveInterpret 2.0 79.4/2.8/7.0/3.0；Gemini 3.5 Live 73.5/2.5/11.4/3.4；GPT-Realtime-Translate 65.2/3.1/–/3.4。
**可比性**：LAAL 可直接比（我们是 zh↔en 两个方向、30 句抽样，他们是 70 方向平均）；xCOMET-XXL 未测（模型需 HF 授权 + ~40GB + 新依赖 unbabel-comet，待用户决定），暂用自实现 chrF 做内部相对比较；ASR WER 我们未做数字归一（"eleven thirty five" vs "1135" 算错），偏悲观。

- git 已开（gcc/ 根，3 个提交）。机器已插电：llama decode 28→44 tok/s。
- 策略调研：IWSLT 2026 前沿 = AlignAtt（要读注意力，llama-server 不可行）/ 内化 <wait>（要 LoRA）；黑盒可行的规范做法 = LocalAgreement-2。已实现 `interp/la_policy.py`（assistant 预填强制已说前缀；按模型 token 对齐；源文句末标点/静默即收句轮转，不等 VAD）。
- 评测：`simbench.py`（FLEURS 抽样→拼接连续流→ASR trace 一次录制→虚拟时钟回放 + 真实 MT 调用）。
- 结果（30 句/方向，seed 0）：小句策略 LAAL en 4.99s / zh 8.14s；**LA en ~3.6–3.8s / zh ~3.6–3.9s，chrF 同时更高**。运行间噪声约 ±0.3s（有并发负载时）。
- 瓶颈定位：en 首词 4.3s 中 ASR 首个 partial 就占 2.0s（与分块大小无关：1120/560/160ms 导出分别 2.01/1.96/1.81s），LA 还要第二个假设。小分块 int8 导出 WER 15.4%→21–23%。
- VAD 弱点：FLEURS 拼接流上 1.5s 间隙只检出 8/10（silero 在录音底噪后不回落）。策略侧收句已绕开。
- 09-20 晚：MT 单次调用是 LA 的主成本；Qwen3.5 混合架构 → llama.cpp `forcing full prompt re-processing`（cache_n=0），`--checkpoint-every-n-tokens` 无效。
- 官方 Hy-MT2 GGUF 可用（1.8B 0.09s/次，7B 0.3s/次）。"背景信息"模板在 1.8B 上泄漏 29/30 → 只用默认模板。
- 小分块 ASR 的 WER 退化来自 int8：fp32 560ms 16.7%（int8 21.3%），fp32 160ms 18.4%（int8 22.8%）。
- 稳定幻觉：1.8B 对未完成的长主语编谓语且相邻假设一致 → LA 放行。对策：源文尾加省略号 + 截掉译文中省略号之后的内容；最终选 7B。
- 输出缺陷修复（TDD）：数字被切开朗读、单元以标点开头、英文标点前多空格、句中回显省略号。
- **现产品配置**：LA + Hy-MT2-7B(:8090) + Nemotron 560ms fp32 + Paraformer。FLEURS LAAL en 2.88s / zh 2.89s；端到端 L_play 0.59s / 0.73s，EVS 中位 5.2s / 6.1s。
- 停止规则状态：**未触发**——最近两轮（换 MT、换 fp32 ASR、省略号）都移动了前沿。剩余已知杠杆：带标点的 zh ASR、更快的 en ASR、xCOMET 评测、真人语音基准。

## 第三轮（2026-09-21）：质量
停止规则：一轮新配置评审分 <+1 且 chrF <+1 → 停。
- 尺子：`judge.py`（Qwen3.5-35B 做 GEMBA-DA，对照金标准转写，缓存）。上限 金标准+30B = 99.0 zh / 97.5 en；实际 75–81 → **质量丢在 ASR**。
- X-ASR（zh，带标点）：评审 +1.6，CER 14.4→12.4。Hy-MT2-30B-A3B：评审 zh +1.7 / en +1.4~3，且更快（需 llama.cpp b11064，装在 models/.../tools）。
- 新版 llama-server 预填会回显前缀 → `join_prefill` 兼容两种。LA 支持源文中间收句、清洗 ASR 标点。
- MT 上下文：评审中性、chrF 略降 → 关闭。MT 侧 ASR 纠错指令：收益小，未采用。Parakeet：跑不起来。
- FLEURS 相邻 id 不是同一篇文章（我假设错了），测不了上下文收益。
- 停止规则状态：最近一轮（上下文）= 无移动。剩余杠杆需要新功能（术语表/热词）或真人语音数据，待用户定。

## 第四轮（2026-09-29/30）：Confucius4-R2T2 评估
- MLX 8bit 上复现官方流式循环成功；FLEURS：en WER 16.7→10.3–11.0%，zh 滞后 1.95→1.05s；LA 仿真评审 en +3.7、zh 82.1→90.0（min_growth 4）。320ms 分块更差；重编码窗口 8s 不伤精度、5s 伤。
- 端到端三次失败各有原因：① pipeline 沉默判定拿墙钟比样本时钟（我的旧 bug，CPU ASR 下不触发）；② 整词提交在收句时吞末词（我的新 bug）；③ GPU 争用：同条件 A/B 中 R2T2 zh 落后实时 57s，CPU 模型 0.1–0.3s。
- 一次 8 小时挂死：ASR 子进程启动即死 + 喂流线程堵满队列；我只看任务状态没看进程。已加抛错退出，AGENTS 加规则。
- **决定**：默认回到 Nemotron/X-ASR；R2T2 以 `DRAGOMAN_ASR_DIR` 可选，专属调参在 `config.ASR_TUNING`。停止规则：本轮对默认配置无移动（换 ASR 被否），已触发。
- 09-30 下午：GPU 占用实测——桌面 20–36%，R2T2 单独 90–94%。CPU 版尝试：llama.cpp 前缀缓存 + 固定片段可行（单步 0.12–0.2s），但 (a) 孤立尾片 → WER 55%，(b) 1s 片段 → WER 39.5%（漏词），(c) RTF 1.3–1.5。ANE 版无运行时。**结论：R2T2 只能在空闲 GPU 上用；剩余可行路 = 给 MLX 实现做增量编码。** 停止规则触发。
- 教训：小样本（一句）验证过的等价性（whole vs 4×2s SAME）在 30 句上不成立；片段边界效应要用整套数据验。

## 第五轮（2026-10-09）：两个接口
用户决定：实时 = Python API + WebSocket 两层；离线 = 文件进文件出，译文过长时 atempo 提速（上限 ~1.3），顺带输出 SRT；离线 ASR 用 R2T2（GPU）。两个用途/方向可配不同模型。
计划（TDD，纯逻辑先测）：
- [x] A `interp/profiles.py`：`profile(mode, direction)` → asr/mt/tts/policy；live = 现产品；offline = R2T2 + 整句翻译
- [x] B 离线纯逻辑：句级时间估计、对齐调度器（起点对齐、atempo 上限、溢出顺延、不重叠）、SRT
- [x] C `interp/offline.py` 文件管线 + CLI；fixtures 跑通；立体声/单声道输出
- [x] D `interp/api.py` LiveInterpreter（feed/回调；stereo=左原声右译 / dual=双声道译文）；live.py 改薄
- [x] E `ws_server.py`（websockets 可用则用）
- [x] F 文档 + 提交
- 10-09 离线：按逗号切出的碎片让 MT 吐词典释义 → min_sec 3s 合并 + `/` 备选取第一个；句时改用 partial 出现时刻后起点偏移降到 0。E（WS）等用户批准装 `websockets`。
- 10-09 `dragoman` 工具（live/file/serve/check）+ MANUAL.md；`interp/ws_server.py` 写好但未运行（缺 websockets）。
- 10-09 用户批准装 websockets 17.2；`dragoman serve` 实测通过（stereo/mono，真实 socket，EOS 排空）。E 完成。

## 第六轮（2026-12-07）：SOTA 调研后的实测
调研汇总：`dragoman-sota-2026-12.md`。用户批准：下载 Hy-MT3 / T3PO 测试；升级 mlx-audio 和 sherpa-onnx。停止规则：每项在同一基准上前后各量一次，没测出收益的不进产品配置；全部量完即停。
机器状态：插电；桌面在用；评审器 Qwen3.5（:8089）常驻显存；跑基线时后台有模型下载。全部单次运行。
计划：
- [x] 0 同时段基线（Hy-MT2，la）：en30 LAAL 2.97 / policy-only 2.78 / chrF 32.5 / 评审 75.3；zh30 2.51 / 2.33 / 63.4 / 78.4；en60c 2.78 / 2.61 / 34.5 / 74.5（58 句有分）；zh60c 2.89 / 2.66 / 65.1 / 78.4
- [x] 0b 升级前 TTS 基线（mlx-audio 0.5.0）：tts_bench icl_fixed zh 0.836 / 最差 0.732，en 0.851 / 0.764；xvector zh 0.807 / 0.707，en 0.815 / 0.753；首块 0.26–0.33s。bench en：EVS 5.99 / p90 7.27，积压 PASS。
- **发现（升级前就存在）**：bench zh 产品配置积压门 FAIL，两次复现（最大积压 12.3s / 15.2s，斜率 +0.18 / +0.22，译音 62–67s 对源音 52.7s）。`--set tts_context_chain=True` 回到 50.0s / 最大 2.6s / PASS = TECH-STACK 里的 4.63s 那一列。即 TECH-STACK 的 zh→en 端到端数字是 09-21 固定参考音之前测的，固定后英文译音慢了 25–30%，没有重测。待用户定怎么处理（调速 / 换参考音 / 看升级后是否变化）。
- [x] 1 Hy-MT3-30B-A3B（Q4_K_M，b11064 直接加载，模板与 Hy-MT2 相同，单次 0.17–0.21s）：en30 2.94 / 2.74 / 33.3 / 76.4；zh30 2.67 / 2.44 / 63.1 / 82.5；en60c 2.87 / 2.65 / 32.7 / 74.1；zh60c 2.74 / 2.47 / 65.4 / 77.4。金标准上限 en 97.9 / zh 98.8（Hy-MT2：97.5 / 99.0）。配对评审差（两边都有分的 175 句）+0.40，95% bootstrap CI [−1.46, +2.34] → **无可测收益，不换默认**。
  - holdback=1（仅 30 句）：en LAAL 2.62（−0.32）评审 74.0；zh 2.43（−0.24）评审 81.3。延迟降、评审在噪声内偏低；缺 Hy-MT2 对照和 60 句，未下结论。
- [x] 2 T3PO（`interp/t3po_policy.py`，`simbench --policy t3po`）：原生档 LAAL en30 4.21 / zh30 3.75 / en60c 3.62 / zh60c 3.97；低延迟档 3.41 / 3.30；policy-only 低延迟档 2.36 / 2.11。单次调用 0.5–0.7s 均值。整条流 chrF 与 LA 持平。逐句评审 66–72 无效（译文落进下一句窗口，核对过前 9 句）。**不采用**；算力充足的机器上值得重测。
  - 踩坑：llama-server 拒绝 `repeat_last_n=-1`（400），而我的策略把 HTTPError 当 OSError 吞掉 → 冒烟时全是 WAIT 且 0 次调用才发现。改成 8192。
- [x] 3 mlx-audio 0.6.9：tts_bench 中性（zh 0.836→0.848，en 0.851→0.850），bench en 5.99→5.99 PASS，bench zh 仍 FAIL（12.9s；sherpa 升级后再测 11.2s）。保留。
- [x] 4 sherpa-onnx 2.0.3：en trace 逐字相同；zh CER 不变、不再补发句首"。"。热词：en 召回 17/30→22/30（1.5）/ 26/30 但误触发 61（3.0）；zh 35/38→36/38；下游评审 en 75.3→73.0（CI [−9.8, +4.5]）→ 不采用。Parakeet-unified：WER 15.4% 但 RTF 1.7 → 不可用。
- 停止规则触发：计划内四项全部量完，产品配置无移动。依赖升级保留（无回归）。
- 遗留给用户定：zh→en 积压门 FAIL 怎么修；是否用带专名的测试集（MCIF / ACL 60/60）重测术语表；Hy-MT3 holdback=1 是否补对照。
- 新下载的模型（未入产品配置）：`mt/hy-mt3-official`（19.5GB）、`mt/t3po`（12.1GB）、`asr/parakeet-unified-560ms`（2.5GB）。trace 备份：`bench-data/*-v1136.trace.jsonl`。

## 第七轮（2026-12-08）：zh→en 积压修复 + 术语表
用户决定：积压两条路都试（按待播拉伸 / 参考音语速）；术语表要做，很重要；上一轮改动提交（`ec09b69`）。
机器状态：插电，桌面在用；术语表那批评审器常驻显存。除注明外单次运行。
- [x] A 参考音语速：`ref_en.wav` 24 词 / 13.5s = 107 词/分。tts_bench en 16 段，参考音提速 1.0 / 1.25 / 1.5× → 译音 63.2 / 56.4–56.8 / 48.8s，相似度 0.855 / 0.837–0.842 / 0.786。ICL 确实照搬参考音语速。
- [x] B 按待播拉伸：`interp/tempo.py` 流式 WSOLA（帧 30ms、搜索 ±8ms；speed=1 时逐样本还原，单测守着），每段合成前按当时待播秒数定倍数，在 TTS 子进程里边出边拉。
- [x] bench zh 五组：基线 64.1s / 最大 14.4s / EVS 11.92 FAIL；只拉伸 53.9s / 3.8s / 6.15 PASS（斜率 +0.044，贴线）；参考音 1.25× 59.2s / 8.2s / 7.61 FAIL；两者 50.3s / 2.8s / 4.87 PASS；参考音 1.5× 48.4s / 2.4s / 4.73 PASS。
- [x] 参考音那条改成"按逐字稿算语速，慢于 150 词/分（中文 4 字/秒）才提速，上限 1.5×"——固定倍数对别人的参考音是错的。fixtures：en 1.41×，zh 不动（4.2 字/秒）。
- [x] 拉伸起坡 0.5–2s → 1–3s：en→zh 上早起坡拉了 6/16 段、EVS 没变；晚起坡 zh EVS 4.69–4.90（早 4.66–4.73），倍数多数 ≤1.24。
- [x] 出厂配置最终基准：zh EVS 4.69 / p90 5.94 / 最大 2.6s PASS；en 6.01 / 7.35 / 2.8s PASS。
- 代价：验证模型相似度 en 0.855 → 0.816（参考音归一）；满 1.3× 拉伸的段 0.80 / 0.79。试听文件见 TECH-STACK §语速；用户 12-08 听后认可（"没什么问题"），保持现配置。
- [x] C 术语表测试集（子代理调研，我核过下载到的文件）：ACL 60/60 dev（aclanthology 的 zip 用 range 请求只取了标注文本；音频取 HF `ymoslem/acl-6060` 的 dev parquet 99MB）、RealSI zh2en（GitHub `byteresearchcla/RealSI`，取了 5 段 wav + 10 个标注 json）。都在 `bench-data/`（不入 git）。
- [x] D `interp/glossary.py` + `termbench.py`；结果表见 TECH-STACK §术语表。两者都开：术语译对 en 68 → 91/105，zh 71 → 100/119；评审分不动（en 配对差 −1.0，CI [−3.3, +1.4]）。
- [x] E 接入 `dragoman live/serve/file --glossary`、`LiveInterpreter(glossary=)`；冒烟（真实管线、假时钟、不放音，zh_realsi 前 75s）：带术语表译出 ribs / Cancelo / Man United / Gundogan，"京多安" 3 次只听出 1 次；这段快语速解说的待播峰值 4.9–5.1s。
- 踩坑：en 术语表一开始把 FLEURS 测试集当"常用词表"去过滤日常词，词表只有 4134 词、"task" 都不在里面 → 改用 `/usr/share/dict/words`。zh_realsi 的逐句评审跑出 38 分才发现连续讲话上逐句归属不成立。
- 停止规则：两项各自在同一基准上有前后数字、出厂配置两个方向积压门 PASS、单测全过（200 个）即停。已触发。
- 遗留：语速修复的听感要用户用耳朵验；连续讲话的逐句评测；句尾数字被丢（en_acl 抽查，未查）；本轮改动未提交。

## 第八轮（2026-12-08 起）：延迟
用户要求：尽全力降延迟，方法不限，更新代码库。停止规则：EVS 中位进 2–4s，或一整轮候选只带来 <0.2s 且不改变结论。质量守门：评审分 / chrF / 积压门不掉。
分解（出厂配置 bench，fixtures，单次）：EVS = 单元跨度 + 控制器 + TTS 首音 + 排队。en→zh：跨度中位 4.97s / 控制器 0.17 / TTS 首音 0.42 / 排队 0（均值 0.69）；zh→en：3.10 / 0.14 / 0.44 / 0.61。
逐事件回放（en_declaration）：① chunker 等标点——"技术的发展"3.8s 已提交，7.1s 才随句号放出；② 句号随下一句第一个词才出现（6.0s 听完 mathematics，7.1s 才收句）；③ 后置成分让 LA 7 秒无提交（17.2→24.5s）。
结果（数字和口径在 TECH-STACK §延迟：出声提前）：
- [x] 0 尺子：simbench `speech:` 行（真实 chunker + `playback.VirtualTts`，按产品 TTS 标定）+ `--mt-cache`（译文和耗时回放，重跑 0s、逐字可复现）；bench 加 `speech lag`（`metrics.speech_lag`）。
- [x] 1 提前出声 `speak_eager`：采纳。fixtures EVS en→zh 5.97→2.64–2.77s、zh→en 4.67→2.18–2.98s；语音滞后 5.10→2.7s / 6.80→4.4–4.7s；EVS 门首次两个方向 PASS。
- [x] 2 holdback 2→1：采纳（语音 LAAL −0.25 / −0.22s，评审配对 +1.1，CI [−0.2, +2.6]，n=197）。holdback 0、idle_sec 1.0、"ASR 停更即确认"：测了不采用。"同一时刻两种视角"没做——稳态下上一次调用就是那个截短视角，推不出收益。
- [x] 3 TTS：发现每段开头 0.5–0.6s 数字静音，流式裁掉（−0.28s，采纳）；尾部少扣留没测出收益；streaming_interval 没测（预计 ≤0.15s）。ASR 160ms 分块：−0.3~−1.0s 但掉 chrF / WER，留给用户定。
- [x] 4 bench 两个方向各 4 次全 PASS；`LiveInterpreter` 真实语音冒烟待播峰值 4.9–5.1→3.1s；试听文件 `demo-out/latency-r8-*.wav`。
停止规则触发：EVS 中位进入 2–4s（条件 a）。
过程里的教训：
- 旧 EVS / L_play 把 TTS 句首静音算作"已出声"，比听感乐观约 0.5s；EVS 逐单元，切小就降——以后延迟结论看语音滞后 / 语音 LAAL。
- 提前出声后会把"方式。"和下一句开头粘成一个单元，加了"单元在停顿处收住"；顿号开头的单元（"、机构"）也修了。
- 待定（用户）：极短单元的韵律要听；160ms ASR 分块要不要换。

## 第九轮（2026-12-08）：音色、缩写、碎句
用户试用扩展（en→zh）后的反馈：句子有点碎；IBM 这类缩写不该翻；不同讲者应对应不同译音且性别一致。用户选择：预设音色池为默认、可切换成克隆讲者本人；默认音色跟讲者性别走。数字在 TECH-STACK §音色、缩写、碎句。
- [x] 碎句：逗号处不再提前切；en eager 4 → 6（+0.3s 语音 LAAL）。
- [x] 缩写：恒等术语对；例外表手写（国家/联盟、NATO、WHO、罗马数字）。`CachedMt` 的键一开始没含缩写，回放把改动藏住了（0s 跑完才发现）。
- [x] 讲者跟踪：第一版"最像谁就是谁 + 均值累加"把 44 句男声并进了女讲者——存疑片段污染均值。改成以当前讲者为中心的规则，存疑片段不更新均值。
- [x] 性别：绝对能量门限在 FLEURS 上把音频全丢了 → 相对门限；首窗口判性别错 → 前 3 个片段中位数。
- [x] 音色池接入后 zh→en EVS 门 FAIL（预设英文读得慢）→ 参考音存盘前拉到 3.0 词/秒 → PASS。又一次"换参考音必须重跑 bench"。
- [x] `--voices pool|speaker|fixed`：CLI、`?voices=`、扩展弹窗、`LiveInterpreter(voices=)`。
- 未验证：扩展弹窗的新下拉框（要在 Chrome 里点）；真实多人网页音频（重叠说话、背景音乐）；同性别多人的区分度；听感。

## 第十轮（2026-12-09）：开头性别 + 持续优化
用户："可以多一秒，因为现在试下来，一开始的几秒钟，声音的性别是错的。然后继续优化所有你认为值得优化的方面，一直优化直到你认为没有更好的路了。"停止规则：一整轮候选都只有边际变化（延迟 <0.2s、准确率 <2 点）且不改变结论即停。数字在 TECH-STACK §音色（第十轮）。
- [x] 开头性别：复现 47/97、67/98 → 95–97%。根因是默认男声 + 句首音高偏高，不是等得不够——允许的 1 秒几乎用不上。
- [x] 音色语速归一：zh→en 语音滞后 −0.85s。采纳。
- [x] 噪声/音乐下的语音门限：采纳（合成噪声上 64 → 94、38 → 97）。第一版没设上限，纯音测试片段全被当成背景，8 个单测挂了才发现。
- [x] 不采用：参考音预热、streaming_interval、instruct / 压停顿。
- 停在这里的原因：剩下的候选要么需要用户的耳朵（eager 6 够不够不碎、四个音色、speaker 模式），要么需要真实网页音频（重叠说话、真实背景音乐），要么要下载新模型或拿质量换延迟（160ms ASR 分块）——都不是我能独自量出结论的。

## 第十一轮（2026-12-09）：160ms ASR 分块
用户："试试看下载新的 asr 模型"、"继续优化，直到没有别的可能性了"。调研里没有能在 CPU 上超过现有模型的新流式 ASR，所以下载的是同两个模型的 160ms 导出（`asr/nemotron-160ms`、`asr/x-asr-160ms`）。停止规则：两个模型加策略重调量完，没有"快 ≥0.2s 且 chrF 不掉出噪声"的组合即停。**已触发**。数字在 TECH-STACK（160ms 分块复测表）。
- [x] 裸换：en 4.69 → 3.77s / chrF 36.8 → 33.3；zh 4.43 → 3.87s / 68.1 → 66.7。
- [x] holdback 2、min_growth 两档 × 两个方向：都落在出厂配置的同一条曲线上，没有占优点。不改默认。
- 副产品：`min_growth` 是一个干净的"质量旋钮"（en 12 → chrF 37.5 @ 5.29s，zh 4 → 69.0 @ 5.58s），方向和用户要的相反，没动。
- 没做：评审分（:8089 没开，只有 chrF）；160ms 模型的端到端 bench。
- 用户随后决定："默认可以接受译文质量换 0.6-0.9 秒"。端到端 bench 各 3 次：en→zh 快约 0.3s → en 默认换 `nemotron-160ms`；zh→en 用 160ms 反而慢 0.2–0.4s（同时段 480ms 复跑对照）→ zh 留在 `x-asr-480ms`。仿真（虚拟 TTS）和真 TTS 在 zh 上结论相反，又一次说明换模型必须跑 bench。
- 同日退回：用户看了逐句对比（数字逐词念、事后补语序）觉得听感不好，要求先查人工同传的标准。调研见 `si-human-standards-2026-12.md`：现有滞后已在职业译员常态区间，质量优先。en 默认回到 `nemotron-560ms`。下一个候选：数字/时间/型号处暂缓提交（未做）。

## 第十二轮（2026-12-09）：数字
人工同传调研后的候选："数字/时间/型号没说完暂缓定稿"。停止规则：数字密集流上出厂策略与整句上限差 <3 点即不做。**en 1.9 点触发；zh 3.6 点里查出来的是另一个 bug。**
- [x] `numbench.py`（prep / score）+ `en_num` / `zh_num` 流和 trace。
- [x] 不做暂缓定稿：出厂配置下数字错主要来自识别，不是定稿时机（160ms 配置才是，已退回）。
- [x] 修 `_agreement` 的续词检查漏看被扣留的 token（zh→en "201 7""Sam oa"）。单测先红后绿。
- 坑：第一次跑时 :8090 的翻译服务已经随用户关 `dragoman serve` 停了，`--mt-cache` 下 simbench 不报错，只是 60/69 句为空、耗时 [0s]——看到 empty 很高先查 MT 是否活着。
- 没做：这个修复的端到端 bench（纯策略改动，仿真延迟没变）；听感。

## 2026-12-09：扩展里"中文没讲完就被下一句盖掉"（用户报告，en→zh）
- 服务端不丢音频（mixer 只排队）。逐单元字数/时长没有截短的离群值（fixture 3 次，中位 5.9–6.3 字/秒，最大 8.1）。服务端发帧均匀：3 分钟流，间隔中位 100ms、p99 119ms；唯一的大间隔在 EOS（`li.close` 同步阻塞事件循环 2–5s，随后补发——只影响收尾，没修）。
- 唯一会扔音频的地方：扩展 `pcm.js` 的 `Ring`，积压超过 1s 就从旧端砍到 0.3s，不分静音还是人声。任何一次到达不均匀（页面主线程停顿、补发）都会把自己的时长留成延迟，累计过 1s 就砍掉 0.7s；中文排得密、中间没有停顿时砍到的必然是话。
- 改成：超过 1s 时按 10ms 块丢**静音**（峰值 <0.003），最旧的先丢，回到 0.3s 为止；人声只在 10s 容量满时才丢。`node --test extension/test/pcm.test.js` 8/8。
- **未验证**：没在 Chrome 里复现用户的现象，这是按代码推出来的最可能原因；要用户重新加载扩展后听。

## 2026-12-09：en→zh 断句（真实讲座）
用户用一段公开的英文讲座（网页嵌入的视频）测，"还是有点断句，延时长一点点会好很多"，截 3 分钟 → `demo-out/lecture_3min.wav`；分析脚本在 scratchpad（`caa/units.py`：分句内停顿计数）。
- [x] 断句的实质：单元之间的等待落在分句中间（出厂 27–34 次 / 3 分钟）。eager 6 → 12：12–14 次，EVS 中位 +0.4–0.6s。数字在 TECH-STACK。
- [x] fixture 上代价大（EVS 中位 3.1 → 5.0s），EVS 门 FAIL，门限没动——等用户定。
- 试听对比：`demo-out/lecture-zh-eager6.wav` / `lecture-zh-eager12.wav`（同一段，各 1 次运行）。
- 事故：想撤一个试验用了 `git checkout -- interp/config.py`，把该文件全部未提交改动还原了；靠会话里读过的全文恢复。撤试验改回那一行，不要 checkout。
- 没做：按词边界/虚词判断能不能切（"的""为"结尾不切）；真实讲座做成常驻基准流。

## 2026-12-09：每段开头"一个音节、空一下、再连续"（用户报告）
- 原因：`tts_trim_head` 裁掉首块里的数字静音后，首块只剩 ~0.13s 人声就被播出，第二块还在生成。讲座 3 分钟的日志（eager 6）：76 段里 43 段首块后有空洞，中位 0.18s、最长 0.31s；之后的块只有 3 处。
- 修：`tts_worker.LeadIn`，每段攒够 0.3s 再放（短段在结尾放）。单测 3 个。
- **验证未完成**：复测那次机器上有别的重负载任务（两个进程各 ~400% CPU）加用户自己的 `dragoman serve`，整条流落后 27s（EVS 中位 31s），延迟数字作废。空洞计数：首块后有空洞的段 43 → 6（56 段），首块时长中位 0.13 → 0.59s；段内空洞共 21 处、最长 0.35s，这部分受负载影响，不能算数。机器空了要重跑：讲座片段 + fixtures 两个方向。
- 机器空了以后重跑（用户关了 `dragoman serve`）：讲座 2 次 + fixtures 各 1 次，段首空洞全部归零，数字在 TECH-STACK。验证完成。

## 2026-12-09：句末的词被吞（用户报告，段首空洞修完之后）
- 不是扩展：`_trim_tail` 的绝对门限 0.018 对音色池的声音太高（数字在 TECH-STACK）。改成相对门限 `rel=0.08`。单测 3 个。实验脚本 scratchpad `tail.py`（截获修剪前后的音频，各过一遍 X-ASR）。
- 教训：我先前"服务端音频没被截短"的检查看的是段尾是否突然很响，而修剪后有淡出，段尾必然安静——这个检查查不出修剪本身的问题。还有：换音色（音量、音质变了）后，所有绝对能量门限都要复核。

## 2026-12-10：公开发布后的目录重排（用户："就是要把它变成给别人的工具，大改没问题"）
- 之前：仓库里套一层 `dragoman/`，产品代码（`interp/`）、入口脚本和 11 个基准脚本混在一层，靠 shell 启动器 + `DRAGOMAN_PYTHON` 找解释器，不能 `pip install`。
- 之后：`pyproject.toml`（依赖钉版本，入口点 `dragoman = dragoman.cli:main`）；`src/dragoman/`（原 `interp/` + `cli.py`、`live_cli.py`、`offline_translate.py`，默认参考音和音色池在 `assets/`、听众网页在 `web/`，随包分发）；`bench/`（基准脚本、`fixtures/`、`bench-data/`、`demo-out/`）；`tests/`、`extension/` 提到根目录；文档进 `docs/`，三份旧文档进 `docs/history/`。shell 启动器和 `requirements.txt` 删了。
- 只动了位置、import 和路径，没有动逻辑。验证：单测 282 个全过；`simbench --mt-cache` 回放（FLEURS 30 句，两个方向）重排前后的 LAAL / chrF / 语音 LAAL / EVS 行逐字一致；打出的 wheel 里有 `assets/`、`web/` 和入口点；`bench.py` 两个方向各 1 次（插电，桌面在用）：en→zh EVS 中位 4.16s / p90 6.26s（EVS 门 FAIL，与重排前的 4.15 / 6.26s 相同，是 12-09 的有意取舍），zh→en 2.59s / 3.98s（重排前 2.38 / 3.58s，单次运行之间的波动范围内），积压门都 PASS。
- 这份文件和其他笔记里更早的路径（`dragoman/interp/…`、`dragoman/bench.py`）是当时的结构，没有回改。

### 2026-12-10：发布后的全仓审查
- 逐个文件过了一遍已发布的 132 个文件（wav 除外），修掉的：`DRAGOMAN_ASR_DIR` 在 `dragoman live / serve / broadcast` 下只套了 R2T2 的调参、模型没换（`api.py` 总是传 profile 里的目录）→ `profiles.profile("live")` 认这个变量，实时识别模型只在 `config.LIVE_ASR` 写一处；`simbench.py` 的 `--mt-url` / `--mt-style` 默认值指向评审器（:8089 / qwen）→ 改成产品（:8090 / hymt）；三个测试文件里写在 `unittest.main()` 后面的用例直接运行时不执行；`judge.py` 在评审器没开时抛 `StatisticsError`。
- 验证：单测 282 → 284；`simbench.py run --mt-cache`（FLEURS 30，不带 `--mt-url` / `--mt-style`）两个方向输出与改前逐行相同（en LAAL 2.66s / chrF 32.1，zh 2.30s / 63.1）。`bench.py` 没重跑：产品路径上只是把两个相同的常量并成一个。
- 没修、记在 `ROADMAP.md` §6 的：ASR 子进程死掉时实时路径不报错、`serve` 不校验查询参数、`speaker` 模式的临时音频不删等。
- 新增 `CONTRIBUTING.md`、`ROADMAP.md`；十份笔记和历史文档顶部加了存档说明。

## 2026-12-11：把 ROADMAP 整张清单过一遍（用户："按照你写的改进的方向，进行修改！全部采纳！"）
数字和结论都在 TECH-STACK §2026-12-11；这里只记过程里值得留下的。
- **顺序**：先修已知缺陷（实时路径、翻译 server），再做"语言对"重构（回放逐字一致才往下走），然后才加西班牙语。重构和加语种分开，出问题时知道是哪一步。
- **西语音色差点把机器挂住**：预设音色 ryan 念西语时产出 37.8 秒噪声，克隆它的进程 10 分钟不结束。之后两个制作脚本都加了"用识别模型回听、不对就重来"。教训：换语种时，合成出来的参考音要先验证再用，时长不对就是信号。
- **回声消除走了四段弯路**（细节在 `aec.py` 文件头）。前两段是在合成噪声上调出来、一上真实语音就垮的：合成信号没有停顿，暴露不了"停顿后起音时归一化功率跟不上"；FLEURS 各句电平差 40 dB，暴露了我写的绝对门限。**先在真实语音上建评测（`aecbench.py` 用识别器的 WER 当尺子），再调参**，后面两段才收敛。还有一处是自己把自己骗了：一次同时改了"延迟搜索"和"步长下限"，效果变差后逐个变量排查，发现两个都不是原因，是后台滤波器早就在发散、之前靠频繁重置掩盖着。
- **"句尾数字被丢"查下来不是丢**，是逐句归属把停顿后的数字算给了下一句。挂了两个月的"未查原因"，看一眼 trace 就清楚了。
- **测了没采用**：en→zh 按从句引导词提前切（100 句触发 3–5 次，语音 LAAL −0.03s）；TTS 显式语言名（见 TECH-STACK）。
- **只能如实写"没验证"的**：真麦克风 + 真扬声器（含回声消除）、手机上的广播页、Chrome 里加载扩展、西语的听感、更小的 Mac。这些需要人和设备，不是多跑几个基准能替代的。
- 遗留：系统里有 12 个更早会话留下的 spawn 子进程（5.4 GB），不确定归属，没有动；`kill` 结束 dragoman 会留下子进程的问题当天已修（SIGTERM 处理），它们应该就是这么来的。

## 2026-12-12：用户录的一场讲座；演示网页

- 用户用 `live --record` 录了一场 117 分钟的中文讲座，让我离线重跑一遍做比对。**离线重跑失败了两次才跑通**：第一次转写完 64 分钟后翻译连不上 server，而我没有把转写结果落盘，全丢；第二次是用户已把 wav 转成 m4a，脚本找不到文件。教训是长任务每个阶段的产物先存下来再进下一步，输出不要接 `tail`。
- 比对结论和我的预期相反：离线 R2T2 并不明显更好（数字见 TECH-STACK）。于是照两份转写写了 110 条术语表再跑，流式这边术语听对的次数 219 → 334。
- 为了让离线那份译文可用，另写了一张"这段录音里的错字 → 正确译法"的对照表（火字 → movable type 之类），译法命中 315 → 429。这是事后修正，不是术语表的效果，没有写进 TECH-STACK 的表里。
- 演示先做成了 mp4（ffmpeg 烧字幕），用户要的是可交互的网页，改成 `site/`：两个 `<audio>` 同步，时间轴上原话和译音各一排、连线的斜度就是滞后。`python -m http.server` 不支持 Range，Chrome 里音频跳转不了，所以 `demo_site.py serve` 自带一个支持 Range 的小服务。
- 素材不挑结果：登月演讲里 "Why does Rice play Texas?" 译成了"为什么米饭要玩德州扑克"，留着。
