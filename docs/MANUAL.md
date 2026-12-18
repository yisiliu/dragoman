# Dragoman 使用手册

`dragoman` 是一个在本机（Apple Silicon）运行的同声传译工具：所有模型本地推理，不联网、数据不出机器。
中 ↔ 英是主力，测得最充分；西班牙语（英 ↔ 西、中 ↔ 西）是第一个新增语种，只在朗读语音上量过（见 §6）。
它有七个子命令：

| 子命令 | 用途 |
|---|---|
| `dragoman live` | 实时同传：麦克风进，译文语音从耳机出 |
| `dragoman file` | 离线同传：音频文件进，时间轴对齐的译文语音和字幕出 |
| `dragoman serve` | 把实时同传开成本地 WebSocket 服务，给浏览器或别的程序用 |
| `dragoman broadcast` | 会议广播：一路音源做同传，局域网里的人用手机打开网页收听、看字幕 |
| `dragoman setup` | 下载模型和 llama.cpp（27 GB，可断点续传）|
| `dragoman check` | 自检：模型、工具、翻译 server 是否就绪 |
| `dragoman stop` | 停掉 dragoman 拉起的翻译 server（它平时常驻，实测占约 18 GB 内存）|

**界面语言**：命令行的帮助和提示跟随系统语言（中文系统显示中文，其余显示英文）；用 `DRAGOMAN_LANG=zh` 或 `DRAGOMAN_LANG=en` 指定。

`dragoman <子命令> --help` 列出全部参数和示例。本手册讲"怎么用、会听到什么、出了问题怎么办"；
内部结构、实测数字和调参见 [`TECH-STACK.md`](TECH-STACK.md) 与 [`DEVELOPMENT.md`](DEVELOPMENT.md)。

---

## 0. 准备

机器：Apple Silicon 的 Mac。

| | 芯片 | 内存 | 磁盘 | 说明 |
|---|---|---|---|---|
| 最低 | 任意 Apple Silicon | 32 GB | 30 GB | 按内存占用推算，**没测过** |
| 推荐 | M3 Max 或更新的 Max / Ultra | 48 GB 以上 | 30 GB | 和实测机器同一档芯片；只测过 128 GB |
| 实测 | M3 Max（16 核）| 128 GB | | 本仓库所有数字 |

运行时约占 24 GB 内存：翻译 18、语音合成 3.6、识别 2.2。芯片比 Max 小的机器上翻译会慢多少没有量过；`bench.py` 会打印延迟和积压是否在涨。

```bash
pip install -e .                 # 第一次：在仓库根目录执行，装出 dragoman 命令
dragoman setup                 # 第一次：下载模型和 llama.cpp（27 GB），下完自动跑 check
dragoman check
```
全部打勾即可（`websockets` 只有 `dragoman serve` 需要；标着"可选"的不影响使用）。缺什么，右边会给出获取方式。
`dragoman setup` 中断了就重跑，会从断点继续，已有的文件不会被覆盖；`--list` 只看还缺什么；Hugging Face 镜像用 `HF_ENDPOINT` 换。
- **西班牙语要多下一个识别模型**（475 MB）：`dragoman setup --lang es`。不用西语就不必下。
- **模型放在哪**：`DRAGOMAN_MODELS` 指定的目录；没设时，已有 `~/Workspace/models/dragoman` 就继续用它，否则放在 `~/Library/Application Support/Dragoman/models`。

- 第一次运行 `live` 或 `file` 时会自动启动翻译 server，约 20 秒；之后常驻。
- **实时模式请戴耳机。** 外放时系统会把自己播出的译文当成讲话再翻译一遍。`dragoman live --aec` 是实验性的回声消除，只在仿真里验证过（见 §1），不能替代耳机。
- 插电使用。电池模式下翻译速度会掉近一半，实时同传会落后。

## 1. 实时同传 `dragoman live`

```bash
dragoman live --direction en          # 你说英文，耳机里听中文
dragoman live --direction zh          # 你说中文，耳机里听英文
```
`--direction` 填**你说的语言**；`en` 是 `en-zh` 的简写，`zh` 是 `zh-en` 的简写。其他语言对写全：`en-es`、`es-en`、`zh-es`、`es-zh`（`dragoman live --help` 列出全部）。开始后对着麦克风正常说话即可，译文通常落后话音 2–4 秒出声（英→中更靠后，见 §6）。`Ctrl-C` 停止，它会把已经听到的内容说完再退出。

**同传中的两个操作**（在终端里）：
- 直接按**回车**：丢掉还没播出的译音和正在翻的这一句，从此刻听到的内容接着翻。讲者说错重来、或译音落后太多时用。
- 输入一个方向（如 `zh-en`）再回车：**不重启切换方向**。已听到的内容先说完，换识别模型约 1–3 秒，这段时间里的话不翻。问答环节换人换语言时用。要切去的语言没装识别模型时会提示，当前方向不受影响。

**听到什么**（`--layout`）：
- `dual`（默认）：两只耳朵都是译文。
- `stereo`：左耳是原声、右耳是译文，适合边听原声边对照。
- `mono`：单声道译文。

**用自己的声音说译文**：
```bash
dragoman live --direction en --clone-audio me.wav --clone-text "参考音频里说的每一个字"
```
- 参考音：8–15 秒、只有你一个人、安静、语速平稳、结尾落在完整的句子上。
- 逐字稿要准确，错字会直接影响音色。只给 `--clone-audio` 不给稿子也能用，相似度略低但更稳。
- 参考音和译文**同语种**最像本人；跨语种（中文参考音说英文）系统会自动改用更稳的方式，想两个方向都像你，中英各录一条。
- 参考音的语种由逐字稿自动判断（有汉字算中文，否则算英文）；西班牙语等其他语种的参考音加 `--clone-lang es`。

**术语表**（人名、机构名、行话）：
```bash
dragoman live --direction zh --glossary terms.tsv
```
`terms.tsv` 每行一个术语：`源语言里的写法<TAB>译法`，`#` 开头的行是注释。只写源语言那一半也行（只帮识别，不管译法）。
```
京多安	Gundogan
世界大学气候变化联盟	Global Alliance of Universities on Climate
KinyaBERT
```
- 它同时做两件事：让识别更倾向于听出这些词，并在这些词出现时告诉翻译该怎么译。
- 写会上真会出现的专名和行话，几十到一两百条；不要把日常词放进去（会让识别把相近的音误听成它）。
- 源语言一栏要写成**说出来被转写的样子**（中文术语写汉字；英文缩写按大小写写，如 `BERT`）。
- `dragoman file` 和 `dragoman serve` 也接受 `--glossary`；`dragoman file` 用的识别模型不支持热词，术语表只作用于翻译那一半。

**测试模式**（不用麦克风）：`dragoman live --direction en --source-wav talk.wav`，文件须是 16k 单声道 wav，按实时速度喂入。

屏幕上会滚动打印识别文本（`[asr]`）和译文（`[译]`）；`--quiet` 关掉。

**留下记录**：`dragoman live --direction en --record ~/dragoman-sessions` 在该目录下建一个按时间命名的文件夹，结束（Ctrl-C）时里面有 `source.wav`（麦克风原声，16kHz）、`interp.wav`（播出的译音，24kHz）、`transcript.txt`（时间、`src` 原文定稿 / `out` 译文，按时间排在一起）、`source.srt` 和 `interp.srt`。时间都按麦克风的采样时钟；译文的时间是它生成的时刻，比出声早一点（合成和排队的时间）。声音是边录边写的，中途崩了也留得住已录的部分。`dragoman broadcast` 也有同样的 `--record DIR`；音源由浏览器扩展推来时，`source.wav` 只包含推来的那些声音，音源断开的时间不占长度，所以断开过的场次里原声和译音的时间轴会错开。

**外放（实验）**：`dragoman live --direction en --aec` 会把自己播出的声音从麦克风信号里减掉。仿真房间里（30 句英文讲话叠加等响的译音回声）识别错词率从 65% 降回 21%（无回声时 17%），收敛要约 10 秒。**没有在真实的扬声器和麦克风上验证过**——真实设备有非线性失真和两端时钟漂移，仿真里都没有。请先戴耳机用；愿意试外放的话，把结果告诉我们。

### 译音用谁的声音

没给 `--clone-audio` 时由 `--voices` 决定（`dragoman live`、`dragoman serve`、扩展弹窗里都能选）：

| `--voices` | 效果 |
|---|---|
| `pool`（默认）| 自动听出讲者换人和性别，每位讲者固定分到一个同性别的预设合成音色（女：vivian、serena；男：ryan、aiden）。参考音在 `src/dragoman/assets/voices/`，可以试听 |
| `speaker` | 同上，但听够某位讲者约 5 秒后，改用**他本人的声音**说译文（跨语种克隆，像但不会很像；背景音乐或噪声大时音色会脏）|
| `fixed` | 全程一个音色（`src/dragoman/assets/ref_<语种>.wav`）|

- 换人后的第一小段可能还是上一位的音色（判断要用最近 2.5 秒的语音）。
- 新讲者刚开口、还听不出性别时，第一句译音最多多等 1 秒；极少数情况下（约 3–5%）第一句的性别仍会判错，第二句起纠正。
- 性别靠音高判断：嗓音很低的女声、很高的男声、儿童可能判错。
- 想整体换一个固定音色：`--clone-audio 你的参考音.wav --clone-text "逐字稿"`。想换音色池里的音色：改 `src/dragoman/voices.py` 的 `POOL`，重跑 `python bench/make_voices.py`。

### 缩写

IBM、MIT、GPU 这类字母缩写默认**保持原样**不翻译。国家和联盟（US、UK、EU、UN）、NATO、WHO 等仍按中文习惯译。想让某个缩写翻成中文，在术语表里加一行（如 `IMF<TAB>国际货币基金组织`），术语表优先。

## 2. 离线同传 `dragoman file`

```bash
dragoman file talk.m4a --direction zh
```
输入任意 ffmpeg 能读的格式；`--direction` 填**音频里的语言**。默认生成三个文件（在输入文件旁边）：

| 文件 | 内容 |
|---|---|
| `talk.interp.wav` | 24 kHz 立体声：左声道原声、右声道译文（`--layout dual` 双声道译文，`mono` 单声道译文） |
| `talk.interp.zh.srt` | 原文字幕 |
| `talk.interp.en.srt` | 译文字幕，与译文语音同一套时间轴 |

**时间轴怎么对**：每句译文从原句开口的时刻开始。译文比原句长、放不下时，先把这句**提速**（默认上限 1.3 倍，`--max-speed` 可调），仍放不下才把后面的句子顺延，两句译文永不重叠。中→英时英文天然更长，提速会比英→中多；想保持自然语速可以把 `--max-speed` 设成 1.0，代价是时间轴逐渐落后。

离线模式用的识别模型比实时更准（R2T2），整句翻译并带上前一句作上下文，所以质量高于实时。75 秒的文件约 1 分钟。

`--clone-audio/--clone-text` 同 `live`。`--no-srt` 不出字幕。

## 3. WebSocket 服务 `dragoman serve`

依赖 `websockets`（`pip install -e .` 已装）。

```bash
dragoman serve                                   # ws://127.0.0.1:8765，默认 en→zh、dual
dragoman serve --direction zh --layout stereo --port 9000
```
一个连接 = 一路同传；客户端可在 URL 上覆盖默认值：`ws://127.0.0.1:8765/?direction=zh-en&layout=stereo&voices=speaker`。写了不认识的值会收到 `{"kind": "error"}` 然后连接关闭。

| 方向 | 帧 | 内容 |
|---|---|---|
| 客户端 → 服务端 | 二进制 | 16 kHz 单声道 int16 PCM，块长任意 |
| 客户端 → 服务端 | 文本 `EOS` | 说完了；服务端把剩余译文发完后关闭 |
| 客户端 → 服务端 | 文本 `CANCEL` | 丢掉还没播出的译音和正在翻的这一句 |
| 客户端 → 服务端 | 文本 `DIRECTION zh-en` | 不断开连接切换方向；服务端回 `{"kind": "direction", "direction": "zh", "target": "en"}` |
| 服务端 → 客户端 | 二进制 | 24 kHz int16 PCM，每 100 ms 一帧；stereo/dual 为左右交错，mono 单声道 |
| 服务端 → 客户端 | 文本 JSON `{"kind": "ready"}` | 模型加载完了（热启动约 3 秒，冷启动约 12 秒）。**在它之前发来的音频会被丢弃**——直播的声音停不下来，排队只会让开头几句晚十几秒一起涌出来。推文件的客户端等到它再开始发 |
| 服务端 → 客户端 | 文本 JSON | `{"kind": "partial"|"final"|"interp", "text": "...", "src": 秒}`，可做字幕 |
| 服务端 → 客户端 | 文本 JSON `{"kind": "error", "text": "..."}` | 出错了（识别进程死了、不认识的指令或方向）|

已实测：客户端按实时速度推一段 wav，收到连续的音频帧和字幕事件，`EOS` 后服务端把余下译文发完再关闭。

给图形界面用的三个参数（命令行里一般用不到）：

- `dragoman serve --warm --port 0`：启动时就加载翻译模型；就绪后在标准输出打一行 `{"kind": "listening", "port": N}`（N 是系统分配的端口）；标准输入关闭时退出，并停掉它自己拉起的翻译 server（本来就在跑的不动）。已实测（2026-12-18）：同传进行到一半时关掉它的标准输入，进程正常退出，识别、TTS、翻译三个子进程都没留下。
- `dragoman setup --json`：进度按行输出 JSON：`plan`、`progress`（每个文件至多每 0.5 秒一条）、`retry`、`unpack`，最后是 `done` 或 `failed`。
- `dragoman check --json`：每一项带 `needs`（`live` / `file` / `optional`），外加 `live_ready`。

翻译 server 用 `DRAGOMAN_MT_PORT` 换端口后，它的 PID 和日志文件是 `/tmp/dragoman-mt-<端口>.pid` / `.log`；`dragoman stop` 只停当前端口上的那个。

### 会议广播 `dragoman broadcast`

一路音源做一路同传，同一局域网里的人用手机打开网页就能听译音、听原声、看双语字幕。

```bash
dragoman broadcast                                   # 什么都不给：在主持人页面里选方向、音源、口令（见下）
dragoman broadcast --list-devices                    # 看本机有哪些输入设备
dragoman broadcast --direction en --input-device 2   # 调音台 / 声卡的线路输入做音源
dragoman broadcast --direction en                    # 不给设备：等 Chrome 扩展把会议网页的声音推过来
dragoman broadcast --direction en --key 一串口令      # 听众网址带上 ?key=…，没有口令的人进不来
```
启动后终端打印听众网址（`http://<本机局域网 IP>:8770/`）和它的二维码。听众打开后先能看到字幕，点"开始收听"才出声（手机浏览器要求用户点一下），之后可切"听译音 / 听原声 / 只看字幕"。字幕可以往回翻，翻上去以后不再跟着滚，点"回到最新"回来；右上角的 A 换字号。选中的那一路上方有四根小条，有声音时跳动、停顿时是四个点，用来分清"讲者没说话"和"没声了"；浏览器把声音停掉时（来电话、锁屏之后），底部会出现"点这里恢复声音"。

**主持人页面**：终端还会打印 `http://127.0.0.1:8770/host`，只能在跑 `dragoman broadcast` 的这台电脑上打开。上面有听众入口的二维码和网址（开场前可以把它投到屏幕上）、听众人数（按听译音 / 听原声 / 只看字幕分）、音源的电平（8 秒没有信号、或者响到要削波时会标红）、译音的电平和排队秒数（排到 6 秒以上标红）、最近几句原话和译文。同传进程出错时顶上有一行红字。

页面下半部分是**设置**，命令行参数能定的（除了端口和 `--clone-audio`）这里都能在运行中改，参数只是它们的初始值：
- **语言方向**：启动时没给 `--direction` 就先在这里选，选了才加载模型（约半分钟）。运行中换方向是热切换，几秒钟，期间进来的声音不译。
- **音源**：选一个输入设备，或"等浏览器扩展推流"。同一时间只有一个音源：选了设备，正在推流的扩展会被断开。
- **译音音色**、**术语表**（填这台电脑上的文件路径，留空是不用）：改了要重新加载模型，约半分钟，期间没有译音。
- **收听口令**：改了以后二维码和网址跟着变，**正在听的人会被断开**，要重新扫码（有听众时要点两次才生效）；大屏那个页面的网址也带口令，同样要重开。
- **会场大屏**：是否显示原文、字号。大屏那台电脑上不用再动鼠标；在主持人页面设过一次之后，大屏以这里为准。

设置不存盘：下次启动回到命令行参数给的值。

**锁屏**：页面把声音交给一个 `<audio>` 元素播放，为的是手机锁屏后不断声；这一点还没有在真手机上验证过，所以页面底部"保持屏幕常亮"的提示还留着。如果某台手机因此出不了声，在网址后面加 `?direct`（已有 `?key=…` 时加 `&direct`）换回原来的直接播放。

**会场大屏**：终端还会打印一个带 `?stage` 的网址，在接投影的电脑上用浏览器打开并全屏：深色底、大字，默认只有译文。动一下鼠标，右上角出现几个按钮：显示原文（在译文下方加一栏原文）、字号小一号 / 大一号（七档，也可以按 `+` / `-`）、全屏；三秒不动鼠标按钮和光标都隐去。选过的设置记在这个浏览器里，下次打开还在；`?stage=both` 可以直接指定带原文。在跑 `dragoman broadcast` 的那台电脑上用 `127.0.0.1` 打开时，页面会让屏幕保持常亮；从别的电脑打开时做不到（http 不允许），要自己把那台电脑设成不休眠。

- **音源是线上会议**：用浏览器开会（Zoom / 腾讯会议 / Meet 的网页版），把扩展的"服务地址"改成 `ws://127.0.0.1:8770`，在会议标签页上点开始。桌面版会议软件的声音要先装虚拟声卡（如 BlackHole）变成一个输入设备，再用 `--input-device`。
- **流量**：每位听众 100–190 kbit/s（8 位 mu-law，静音不发）；200 人约 25–40 Mbit/s，普通千兆路由够，别用手机热点带全场。
- **听众要戴耳机**；整场一个方向，换方向要重启。
- **谁能听、谁能推音频**：不加 `--key` 时同一局域网里谁都能打开收听页；加了以后终端打印的网址里带着口令，把这个网址发给听众。推音频（当音源）只接受本机上的程序或浏览器扩展发起的连接，别的机器、普通网页都推不了。口令在 http 上是明文传的，防的是"顺手连进来"，不是有心的窃听。
- 收听页的界面语言跟随手机浏览器（中文 / 英文）。
- 页面走普通 http，手机锁屏后声音可能断，收听时保持亮屏。iOS Safari / 安卓上的实际表现还没在真机上验过。

### 同传网页里的声音（Chrome 扩展）

`extension/` 是一个 Chrome 扩展：抓当前标签页的声音送进 `dragoman serve`，在浏览器里播放译音，并在页面底部显示字幕。

1. 终端里 `dragoman serve`，保持运行。
2. Chrome 打开 `chrome://extensions` → 右上角打开"开发者模式" → "加载已解压的扩展程序" → 选仓库里的 `extension` 目录（只需一次）。
3. 打开要听的网页，点工具栏上的扩展图标，选方向，点"同传这个标签页"。几秒后开始出译音；再点一次图标可停止。

扩展的界面跟随 Chrome 的语言（中文 / 英文）；方向里有全部六个语言对（西语要先 `dragoman setup --lang es`）。

"译音音色"见上文《译音用谁的声音》。"原声"有三档，同传中可随时切换：压低到 15% 与译音混在一起（默认）；左耳原声、右耳译音（戴耳机）；静音只听译音。方向在一次同传中固定，要换先停止。

- 译音比画面晚 2–4 秒，直播没法对齐。
- 字幕在全屏视频里也显示；`chrome://` 开头的页面和 Chrome 应用商店页面抓不了。
- 一次只同传一个标签页。背景音乐重、多人抢话的内容识别会明显变差。

## 4. 在自己的程序里用（Python）

```python
from dragoman.api import LiveInterpreter
from dragoman.offline import interpret_file

li = LiveInterpreter("en", layout="stereo", on_text=print, glossary="terms.tsv").start()   # glossary 可省
li.feed(pcm16k_float32)      # 任意块长
frames = li.read(2400)       # [帧, 声道] float32 @24k，按你自己的播放时钟拉
li.cancel()                  # 丢掉还没播出的译音和正在翻的这一句
li.switch("zh-en")           # 不重启换方向（TTS 和翻译 server 不重载）
li.close()

interpret_file("talk16k.wav", "zh", "out.wav", layout="stereo")   # 离线，输入须为 16k 单声道
```
两个用途、各个方向各用什么模型，在 `src/dragoman/profiles.py` 里配置；`LiveInterpreter(..., profile=...)` 可逐次覆盖。
识别进程如果死了，`on_text` 会收到 `{"kind": "error"}`，之后的 `feed()` 抛异常（`li.error`），不会无声地卡住。

## 5. 常见问题

| 现象 | 处理 |
|---|---|
| `⚠ 麦克风近乎静音` | 系统设置 → 声音 → 输入，检查设备和音量；仍不行 `sudo killall coreaudiod` |
| 译文在翻译它自己说的话 | 没戴耳机（外放可试 `--aec`，实验性）|
| 启动报 `port 8090 is taken by a server running …` | 8090 上跑着别的模型的 llama-server。停掉它，或用 `DRAGOMAN_MT_PORT` 换个端口 |
| 想把翻译 server 停掉 | `dragoman stop` |
| 帮助是英文的 / 想要英文 | `DRAGOMAN_LANG=zh` / `DRAGOMAN_LANG=en` |
| 译文越来越落后 | GPU 被别的应用占着（视频、浏览器）或在用电池。关掉占 GPU 的应用、插电 |
| 启动报 `llama-server did not start` | 看 `/tmp/dragoman-mt.log`（换了端口则是 `/tmp/dragoman-mt-<端口>.log`）；`dragoman check` 确认 llama.cpp 那一项打勾 |
| 人名、术语总是听错 | 写进术语表（`--glossary`，见 §1）。没进术语表的生僻专名仍是识别模型的短板 |
| 译文语速忽快忽慢 | 译文排队超过 1 秒时系统会把后面的段加速（最多 1.3 倍）来追上讲者；讲者停顿后恢复 |
| 音色越说越不像 | 不应发生；若出现，确认没有把 `tts_context_chain` 打开 |
| 离线输出里某句明显快 | 那句被提速了（译文比原句长）。调低 `--max-speed` 或接受顺延 |
| 终端刷 `Creating a resampler` | 无害 |

## 6. 已知局限

- 从听到一段话的开头到译出它的开头（EVS），在自带的合成测试录音上中位：中→英约 2.4 秒，英→中约 4.2 秒（英→中有意多等一会儿，避免在分句中间断开）。公开研究里人工同传约 3–4.6 秒。
- 只在朗读语音和合成语音上验证过；口音、远场、多人、真实会议未测。
- 回声消除（`--aec`）只在仿真里验证过；戴耳机仍是唯一验证过的用法。
- 西班牙语：只在 30 句朗读语音（FLEURS）上量过延迟和 chrF，没有做过评审打分；热词（术语表的识别那一半）和讲者性别判断没在西语上验证；西语的预设音色是用同一批合成音色念西语生成的，没有人听过。
- `dragoman broadcast` 的口令是明文的（http），只在可信的网络里用。
- 只支持 Apple Silicon：TTS 跑在 MLX 上。别的平台需要换一套 TTS 后端，还没做。
- 实时模式的真麦克风路径只做过"假扬声器"验证。
