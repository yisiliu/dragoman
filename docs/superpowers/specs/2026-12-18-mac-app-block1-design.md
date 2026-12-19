# Dragoman Mac App：第 1 块设计（壳 + 首次安装 + 听对面的人说话）

**已作废（2026-12-19）**：用户改定为 web app，见 `2026-12-19-web-app-block1-design.md`。这份文档里引擎侧的改动已经实现并保留；Swift 壳没有做。

日期：2026-12-18。状态：设计已由用户口头同意，尚未实现。经过两轮审阅后修订（一轮对照代码，一轮只查 Apple 和 uv 的官方资料）。

标了"（转述）"的事实来自审阅代理查到的官方文档，我没有自己复核；原型阶段要确认的都列在"开工前的原型"里。

## 目标

让不碰终端的人能用 Dragoman：下载一个 App，双击打开，第一次启动时带进度条装好一切，之后在窗口里点"开始"。

现在的安装要 git、Python 3.12、venv、`pip install`、ffmpeg、`dragoman setup`，全部在终端里。这份文档只管第 1 块；整件事拆成五块，各自出规格和计划。

## 已定的前提（用户决定，2026-12-18）

- 目标用户：完全不碰终端的人。
- **不做 Apple 签名和公证。** 后果见"不签名的后果"。
- 第一版 App 最终要有四个功能：听对面的人说话、翻译文件、给一屋子人同传、听电脑里的声音。
- 骨架：薄的原生壳（Swift）+ 首次启动时安装引擎（Python），引擎不打进 App。

打包解决不了的限制：只能在 Apple Silicon 上跑；运行时内存约 24 GB（`docs/TECH-STACK.md`，M3 Max 128 GB 上测的），README 写的最低配置 32 GB 是推算，更小的机器没测过。

## 五块和顺序

1. **壳 + 首次安装 + 听对面的人说话**（本文档）。
2. 翻译文件：拖进来，出译音和字幕。ffmpeg 怎么办在这一块决定。
3. 给一屋子人同传：窗口里放现有的主持人页（`src/dragoman/web/host.html`）和二维码。
4. 听电脑里的声音：抓系统声音，且不能把自己播出去的译音抓回来。新功能，风险最大。
5. 发布：GitHub Actions 出 dmg 和引擎 wheel、下载页（配图讲怎么放行未签名 App）、App 的版本检查。

## 为什么是这个骨架

落选的两个：

- 把 Python 整个打进 App（PyInstaller / py2app + pywebview）：App 有 1–2 GB；MLX 这类包打包常出问题（普遍经验，未验证）；第 4 块要调原生音频 API，经 pyobjc 最脆弱。
- 不做 App，双击安装脚本 + 浏览器界面：浏览器抓不到桌面版会议软件的声音，第 4 块做不全。

选中的做法里，App 是 `dragoman serve` 的又一个客户端，和 Chrome 扩展同一个位置。

## 组成

| 部分 | 职责 | 位置 |
|---|---|---|
| Dragoman.app（Swift） | 窗口、机器检查、安装引擎、启停引擎进程、采音和播放 | 仓库新目录 `app/` |
| 界面（HTML/JS，无构建） | 欢迎、安装进度、主界面、设置；设计沿用演示页（`site/`） | `app/` 内，随 App 打包，WKWebView 加载 |
| 引擎（现有 Python 包） | `dragoman serve`，协议见 `docs/MANUAL.md` §3 | `~/Library/Application Support/Dragoman/engine/` |
| 模型 | `setup_models.ITEMS`，27 GB | `~/Library/Application Support/Dragoman/models/` |

App 拉起引擎的任何命令时都设这几个环境变量，不依赖引擎的默认值：

- `DRAGOMAN_MODELS` = 上表的模型目录。（引擎默认会优先用 `~/Workspace/models/dragoman`，`config.py` 的 `models_dir()`；开发机上想复用已有模型，用 App 的一个隐藏设置项改这个路径，不进界面。）
- `DRAGOMAN_MT_PORT` = App 专用的端口（不是 8090），这样 App 和命令行互不干扰。
- `DRAGOMAN_LANG` = 界面语言。

Swift 侧的单元，每个一件事：

- `MachineCheck`：芯片、内存、磁盘剩余、系统版本、App 是否在"应用程序"里 → 一份结论。
- `EngineInstaller`：跑 `uv` 和 `dragoman setup --json`，把进度变成事件；暂停 = 结束子进程，继续 = 重跑（已下完的文件跳过，`.part` 续传）。
- `EngineProcess`：拉起 `serve`，等它就绪，监视它活着；退出时收掉它和翻译 server；启动时清掉上次崩溃留下的翻译 server（按 App 专用端口的 PID 文件找）。`serve` 自己不会留下：见引擎侧改动第 4 条。
- `AudioIO`：麦克风 → 16 kHz 单声道 int16；24 kHz int16 → 选定的输出设备；报告当前输出设备。
- `Session`：一条 WebSocket 连接，把 `AudioIO` 和引擎接起来，把引擎的事件转给界面。
- `Bridge`：界面和上面这些之间的消息（`WKScriptMessageHandler`）。

界面不直接连引擎，只和 `Bridge` 说话；这样界面可以在普通浏览器里用假 `Bridge` 打开来做设计和测试。

引擎的可执行入口是 `<engine>/venv/bin/python -m dragoman`，不用 `bin/dragoman` 脚本（路径里有空格，脚本的 shebang 不可靠）。

## 引擎侧的改动

协议不改。加五样小东西：

1. **`dragoman setup --json`**。标准输出只有 JSON，每行一个对象；不再接着跑 `check`；所有失败（包括磁盘不够、重试用尽，现在是 `SystemExit` 的文字）都变成一条 `failed` 再以非零码退出。
   - `{"kind": "plan", "files": N, "bytes": B}`
   - `{"kind": "progress", "path": "...", "done": d, "size": s, "total_done": D}`，至多每 0.5 秒一条
   - `{"kind": "retry", "path": "...", "reason": "..."}`
   - `{"kind": "unpack", "path": "..."}`
   - `{"kind": "done"}` / `{"kind": "failed", "path": "...", "reason": "..."}`
2. **`dragoman check --json`**。输出 `check_items()` 的每一项，加一个字段说明谁需要它：`live`、`file`、`optional`（西班牙语识别、重新生成测试录音用的音色）。现在 ffmpeg / ffprobe 被算作必需，但只有 `dragoman file` 用它们；App 这一块只看 `live` 的项。命令行的 `check` 行为不变。
3. **翻译 server 的 PID 文件和日志文件名带端口**（端口不是默认的 8090 时；文件名从 `ensure()` 收到的端口算，不用导入时的常量）。现在它们固定是 `/tmp/dragoman-mt.pid` 和 `/tmp/dragoman-mt.log`，App 一 `stop` 会把命令行正在用的 server 也停掉。
4. **`dragoman serve --warm`**：启动时就拉起翻译 server（现在要等第一个连接，约 20 秒），就绪后在标准输出打一行 `{"kind": "listening", "port": N}`。App 靠这一行判断 `serve` 就绪，并从中读出端口。
   - App 用 `--port 0` 启动它，由系统分配空闲端口；默认的 8765 留给命令行和 Chrome 扩展。
   - 带 `--warm` 时，标准输入一关（父进程没了）它就退出，并停掉自己拉起的翻译 server。这样 App 崩溃后不会留下占着内存的孤儿进程。
   - 标准输出上其他非 JSON 的行（现有的提示文字）App 一律忽略。
5. **`dragoman stop` 认 `DRAGOMAN_MT_PORT`**（随第 3 条）。

## 引擎怎么装

带哈希的锁文件里不能有 git 地址，干净的 Mac 上也没有 git（会弹出安装命令行工具的窗口）。所以：

- 每个引擎版本在 GitHub Release 上放三个文件：`dragoman-<版本>-py3-none-any.whl`（纯 Python，含音色资源）、`requirements.lock`（所有依赖，`==` 加哈希）、`engine.json`（版本号、前两个文件的地址和 sha256）。
- App 里只写死一个地址：固定标签 `engine` 那个 Release 里的 `engine.json`（和将来放 dmg 的 Release 分开，发 App 不会影响它）。安装和升级都从它开始。这样修引擎不用重发 App。
- `engine.json` 里有一个 `min_app`：这个引擎要求的最低 App 版本。App 版本低于它时不装这个引擎，提示去下载新的 App；已装的旧引擎照常用。
- 步骤（`uv` 随 App 打包，版本钉死；`UV_PYTHON_INSTALL_DIR` 和 `UV_CACHE_DIR` 都指到 `engine/` 下面，不碰用户主目录别处）：
  1. 取 `engine.json`。
  2. `uv venv --python 3.12`（`uv` 自己下载独立的 Python，不需要机器上有任何别的东西（转述））。
  3. `uv pip install --require-hashes -r requirements.lock`。
  4. 校验 wheel 的 sha256，`uv pip install --no-deps <wheel>`。
  5. 把版本号写进 `engine/VERSION`。
- 启动时比较 `engine/VERSION` 和 `engine.json`：有新版本就在主界面提示"引擎有更新"，用户点了才装。不自动装，因为引擎更新可能改变延迟和质量。离线时跳过这一步，照常用。
- 第 1 块里这三个文件手工做（`uv build` + 导出锁文件）并手工传到 Release；自动化是第 5 块。打标签和发 Release 由用户做。

## 第一次打开

1. **检查机器。**
   - 不是 Apple Silicon：说明不能用，结束。
   - 系统低于 macOS 14.2（第 4 块的系统声音接口要它（转述）；现在定下，免得以后抬门槛）：说明要升级，结束。
   - 内存 < 32 GB：说明没测过、可能很慢或跑不动，允许继续。
   - 磁盘剩余 < 35 GB：说明差多少，不能继续。
   - App 不在"应用程序"文件夹里（从 dmg 或"下载"里直接打开）：请用户先拖过去再开。从下载位置直接运行的 App 会被系统放到一个随机的只读路径下运行（转述）。
2. **装引擎**（上一节）。
3. **下模型。** `setup --json`。一个总进度条加当前文件名和剩余时间。可暂停；断了自动重试；关掉 App 再打开接着下。
4. **自检。** `check --json` 里 `live` 需要的项全过才进主界面；没过就显示缺什么，给"重试"。

设置里的"使用镜像"开关设三个变量：`HF_ENDPOINT`、`UV_DEFAULT_INDEX`（PyPI 镜像）、`UV_PYTHON_INSTALL_MIRROR`。GitHub 上还有六样东西没有镜像：llama.cpp、VAD、说话人模型（`setup_models.py`），以及引擎的三个 Release 文件；国内可能慢，进度照实显示。

下载下来的可执行文件（llama-server、Python、各个 `.so`）：Apple Silicon 上没有签名的代码不能运行，ad-hoc 签名就够（转述）。安装完成后检查 llama-server 能否启动；不能就用系统自带的 `codesign -s -` 补签。App 的 Info.plist 不设 `LSFileQuarantineEnabled`，这样 App 自己下载的文件不带隔离标记。

## 主界面

- 方向开关（中→英 / 英→中）、开始/停止、左右两栏文字（转录 / 转译）。
- 音色：预置音色按讲者性别配（`voices=pool`）。克隆不在这一块。
- **App 启动后（安装已完成时）立即拉起 `serve --warm`**，界面显示"正在准备"；就绪后"开始"按钮才可点。这样每次点开始只需等这一路同传自己的模型加载（约 3–12 秒），不用再等翻译 server 的 20 秒。代价是 App 开着就占约 18 GB 内存，设置里写明。
- 点开始：`Session` 连上（`layout=mono`，耳机里只有译音）→ 收到 `ready` 之前显示"正在加载模型" → 开始送麦克风音频。
- 点停止：发 `CANCEL`（丢掉没播出的译音）再关连接。用户按停止要的是立刻安静。
- 运行中切方向：发 `DIRECTION`，收到 `{"kind": "direction"}` 后界面才切换。收到 `ready` 之前方向开关不可点（引擎在那之前会丢掉所有消息，`ws_server.py`）；没开始时切方向只改下一次连接的参数。
- 引擎事件的处理：`partial` / `final` 进左栏，`interp` 进右栏；`error` 只显示它的 `text`，这一路同传继续（引擎对"不认识的指令""切换失败"就是这么做的）；连接断开或 `serve` 进程死掉才回到停止状态。
- **输出是扬声器时不让开始**，提示接耳机，可以手动忽略。外放的译音会被麦克风收回去再翻一遍。怎么可靠地区分内置扬声器和插在耳机孔上的耳机，原型里确认；分不清的情况下退回成开始前问一句"戴好耳机了吗"。
- 设置：输入设备、输出设备、使用镜像、模型文件夹的位置（只显示，带"在访达中显示"）、内存占用说明。
- 退出 App：停掉 `serve` 和 App 自己那个端口上的翻译 server。启动时如果发现上次留下的这两个进程（App 崩溃过），先收掉。

界面文字中英文跟随系统，措辞按演示页的口径：短，像人说的话。

## 出错时

| 情况 | 界面 |
|---|---|
| 下载失败 | 哪个文件、原因、"重试" |
| 引擎起不来 / 中途死掉 | "翻译引擎没有启动" + "复制诊断信息"（`serve` 的输出尾部、翻译 server 日志尾部、`check --json`） |
| 麦克风权限被拒 | 说明 + 打开系统设置对应页面的按钮 |
| 运行中输出设备变了（耳机被拔掉） | 立即停止播放并提示 |

## 不签名的后果

- 第一次打开：双击 → 系统拦住 → 到"系统设置 → 隐私与安全性"点"仍要打开" → 输登录密码 → 再确认。这个按钮只在尝试打开后约一小时内出现；右键"打开"从 macOS 15 起不再管用（转述）。公司管理的 Mac 可能根本不允许放行（转述，未确认）。下载页的图文说明是第 5 块的事。
- App 用 ad-hoc 签名。系统按签名认 App，ad-hoc 签名每次构建都不同，所以**每次更新 App 后麦克风权限都要重新授权**（转述，原型里确认）。因此 App 要尽量少更新：引擎从 Release 装，不随 App 发。
- 没有正规的自动更新，第 5 块只做"有新版本，去下载"。
- Info.plist 要有 `NSMicrophoneUsageDescription`；不开 App Sandbox（要启动子进程、写 Application Support）。

## 开工前的原型（半天到一天）

原型只回答下面的问题，代码可以扔。任何一条不成立，回来改设计，不硬做。

1. ad-hoc 签名的 App：麦克风首次授权是否正常；重新构建后是否要重授。
2. Swift 采音 → `serve` → Swift 播放：输入和输出两段各加多少延迟（量法见"怎么验证"）。
3. 能否可靠地判断输出是扬声器还是耳机（内置扬声器、3.5 mm 耳机、蓝牙耳机、外接显示器各试一次）。
4. 用随 App 打包的 `uv`，在只设了本文那几个环境变量的空目录里，装 Python、装带哈希的依赖、装 wheel，然后 `python -m dragoman check --json` 能跑。下载的 llama-server 是否自带签名、能否直接启动。
5. 第 4 条在一台没装过开发环境的 Mac 上重做一遍。需要用户提供机器。

## 怎么验证

- Python：`setup --json`、`check --json`、带端口的 PID 文件、`serve --warm` 的单测（照 `tests/test_setup_models.py`，假下载器，不联网、不加载模型）。
- Swift：`MachineCheck` 的判定、重采样、协议解析、`EngineInstaller` 对进度行的解析，各有单测。
- 界面：浏览器里用假 `Bridge` 走一遍四个画面。
- **延迟门**。App 相对 `dragoman live` 多出来的只有两段，直接量这两段，不拿两次完整运行的出声时刻相减（翻译耗时两次运行之间能差 2 倍，会把差别淹掉）：
  - 输入段：一块音频从采到，到发上 WebSocket。p95 ≤ 100 ms。
  - 输出段：一帧译音从收到，到排定的播放时刻。p95 ≤ 150 ms。
  - 测试模式用 `bench/fixtures/` 的 wav 按实时速度代替麦克风，走完整的 Swift 音频路径，记录这两段。
- 另跑一次不设门的对照：同一个 `serve`、同样的参数，一个 Python 客户端和 App 的测试模式先后推同一段 wav，报告两边译音各段开始时刻的差，只作参考。
- 需要用户做的：戴耳机真人说话听一遍；干净 Mac 上的首次安装。

## 这一块不做

文件翻译（和 ffmpeg）、广播、系统声音、克隆音色、术语表、西班牙语方向、dmg、下载页、App 的版本检查、发布自动化、回声消除。

## 需要用户动手的事

- 安装 Xcode（这台机器只有命令行工具；`xcodebuild` 不可用）。
- 提供一台干净的 Apple Silicon Mac 做首次安装验证。
- 打版本标签、发 GitHub Release（引擎从 Release 安装）。
