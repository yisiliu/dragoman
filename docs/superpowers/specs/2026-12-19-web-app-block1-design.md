# Dragoman Web App：第 1 块设计（一行安装 + 网页里装模型 + 听对面的人说话）

日期：2026-12-19。状态：方向由用户决定（见"已定的前提"），本文待用户确认，尚未实现。经一轮对照代码的审阅后修订（10 条，都已改入）。

取代 `2026-12-18-mac-app-block1-design.md`（原生 Swift App，已作废）。那一轮做的引擎改动和原型结论仍然有效，见"已有的东西"。

标了"（未验证）"的是我没有实测也没有查证的事，都列在"已经验证的和还没验证的"里。标了"（转述）"的浏览器和系统行为来自审阅代理的记忆，没有查文档。

## 目标

让普通人能用 Dragoman：在终端里粘贴一行命令，之后的一切（装模型、选方向、开始、停止）都在浏览器里的本机网页上点。

## 已定的前提（用户决定）

- 不做 Apple 签名和公证（2026-12-18）。
- 界面是 web app，不是原生 App（2026-12-19）。引擎仍然全部在本机运行，网页只是界面，不上云。
- 第一次安装接受在终端里粘贴一行命令，只此一次（2026-12-19）。
- 最终要有四个功能：听对面的人说话、翻译文件、给一屋子人同传、听电脑里的声音（2026-12-18）。

打包解决不了的限制不变：只能在 Apple Silicon 上跑；运行时内存约 24 GB，README 的最低配置 32 GB 是推算，更小的机器没测过。`mlx 0.32.5` 只有 macOS 14 及以上的安装包，所以最低系统版本是 macOS 14。

## 为什么从原生 App 换成 web app

- 不签名的原生 App，每次更新都要重新授权麦克风；浏览器的授权是给本机网址的，一次就行。
- 不需要 Xcode 和第二门语言；这台机器的命令行工具连 Swift 都编不了。
- 广播模式已经有一套网页（`src/dragoman/web/`）和一个同时提供网页与 WebSocket 的服务（`broadcast.py`）；Chrome 扩展里已经有浏览器端的采音和播放代码（`extension/capture-worklet.js`、`player-worklet.js`、`pcm.js`，有单测）。
- 界面可以用 Chrome 自动化从头测到尾，不需要人在场。

换来的代价：

- 抓不全电脑里的声音（桌面版会议软件），那一块仍然要靠 Chrome 扩展或虚拟声卡。
- 判断不了用户戴没戴耳机，只能问。
- 用户要碰一次终端。

## 五块和顺序

1. **一行安装 + 网页里装模型 + 听对面的人说话**（本文档）。
2. 翻译文件：把文件拖进网页，出译音和字幕。ffmpeg 怎么办在这一块决定。
3. 给一屋子人同传：把现有的主持人页接进同一个网页。
4. 听电脑里的声音：浏览器的标签页/屏幕声音，加上现有的 Chrome 扩展。能做到哪一步先调查再定。
5. 发布：Release 文件自动化、网站上的安装说明、网页里的"有新版本"。

## 已有的东西

- 用 `uv` 在空目录里装引擎走得通：Python 3.12 加 50 个带哈希的依赖，没有编译步骤，570 MB（`docs/working-notes/mac-app.md` §1；那台机器装过命令行工具，不算干净）。
- `dragoman setup --json`：下载进度一行一个 JSON，失败是一行 `failed` 加非零退出码（已实现，有单测）。web app 把它当子进程跑，见下。
- `cli.check_items()` 和 `check_report(items, mt_state)`：每一项谁需要、实时同传是否就绪（已实现）。
- 翻译 server 的 PID / 日志按端口分开（已实现）。
- **本机生成的脚本应用包能直接打开**（2026-12-19 实测，macOS 26.3，各一次）：没有隔离标记，`open` 两次脚本都执行了，脚本用 `nohup … &` 起的子进程在脚本退出后还活着。注意：第一次打开时脚本被执行了两遍，所以启动脚本要加锁。
- `serve --warm`（已实现）在这条路线上用不到：web app 自己就是那个长驻进程。留着，不删。

## 组成

| 部分 | 职责 | 位置 |
|---|---|---|
| `install.sh` | 检查机器，装 `uv`、Python、引擎，生成"应用程序"里的图标，第一次启动 | 仓库根目录；用户粘贴的那一行命令下载并运行它 |
| `dragoman app`（新命令） | 一个长驻的本机服务：提供网页，装模型，跑同传 | 新模块 `src/dragoman/webapp.py` |
| 网页（HTML/JS，无构建） | 欢迎和安装进度、主界面、设置 | `src/dragoman/web/app.html`，以及从扩展搬来共用的三个 JS 文件 |
| Dragoman 图标 | 双击：服务没在跑就启动它，然后打开浏览器 | `install.sh` 在本机生成的 `~/Applications/Dragoman.app`（一个只有脚本的应用包） |

数据都在 `~/Library/Application Support/Dragoman/`：`engine/`（venv、Python、uv）、`models/`、`app.log`。

### `dragoman app`

和 `broadcast.py` 同样的做法（`websockets` 的 `process_request` 提供网页，同一个端口上跑 WebSocket），只听 `127.0.0.1`。

**端口**

- 网页和 WebSocket：固定 8780。浏览器的麦克风授权是按"网址 + 端口"记的，端口一变就要重新授权。端口被占：启动失败并说明，不换端口。
- 翻译 server：8790，不和命令行的 8090 抢。`dragoman app` 在 import `config` 之前自己把 `DRAGOMAN_MT_PORT` 的默认值设成 8790（`config.MT_PORT` 是 import 时读的），所以手工运行 `dragoman app` 和双击图标是同一个端口。

**启动时不加载任何模型**，所以模型还没下载时它也能起来，网页才能显示安装进度。这带出一处必须改的现有代码：`config.LLAMA_SERVER` 在 import 时用 `os.path.exists` 决定路径；服务启动时模型目录还是空的，装完之后它仍然指向 PATH 里的 `llama-server`。改成用的时候再解析（`mt_server.ensure` 里）。

**路由**

- `GET /` → `app.html`；`GET /js/<名字>` → 白名单里的三个 JS 文件，`Content-Type: text/javascript`（模块脚本要求）；`GET /id` → `{"app": "dragoman", "version": …}`，给启动脚本确认"8780 上是不是 Dragoman"。
- `WS /control` → 网页和服务之间的状态与指令（JSON）。
- `WS /live?direction=…` → 现有的 `dragoman serve` 协议，复用 `ws_server` 的会话函数和 `session_params`（把 `_session` 改成公开的名字）。**同一时间只允许一路**：第二个连接收到 `{"kind": "error"}` 后被关闭（两个标签页各开一路会加载两套模型）。

**`/control`**

- 服务 → 网页：
  - `{"kind": "state", "phase": "need-setup" | "installing" | "starting" | "ready" | "failed", …}`，状态一变就发，新连接进来先发一次；`need-setup` 带上还缺多少字节和磁盘剩余；
  - 安装中原样转发 `setup --json` 的每一行（`plan` / `progress` / `retry` / `unpack` / `done` / `failed`）；
  - `{"kind": "check", …}`：`check_report()` 的结果，给"复制诊断信息"用。
- 网页 → 服务：`{"do": "install"}`、`{"do": "retry"}`、`{"do": "quit"}`。

**安装是一个子进程**：`<同一个 python> -m dragoman setup --json`，逐行读它的标准输出。这样下载的重试、续传、失败都是已经测过的那套；退出服务时杀掉子进程即可，下次打开从 `.part` 接着下。不做"暂停"按钮：关掉重开就是暂停。

**装完之后**进入 `starting`：先看 8790 的 PID 文件，有上次崩溃留下的翻译 server 就先停掉；再拉起翻译 server（约 20 秒）；就绪后进入 `ready`。

**什么时候退出**：网页上点"退出"；或者在 `ready` / `failed` / `need-setup` 状态下没有任何网页连着超过 10 分钟（占着约 18 GB 内存不该没人用还留着）。**`installing` 和 `starting` 期间不计时**：下载 27 GB 远超过 10 分钟，关掉网页不能让它停。退出时按 PID 文件停掉 8790 上的翻译 server。

**谁能连**（一个固定端口上的本机服务，别的网页也够得着）：

- 每个请求都检查 `Host` 必须是 `127.0.0.1:8780`。`localhost:8780` 重定向到 `127.0.0.1:8780`（两者对浏览器是两个来源，授权不通用）；其他一律 403。这挡住 DNS 重绑定。
- 两条 WebSocket 路由都要求 `Origin` 恰好是 `http://127.0.0.1:8780`，缺了也不行。`broadcast.py` 的 `host_origin_ok` 接受缺失的 Origin 和任意本机端口，这里不能照搬。
- 网页带 `Content-Security-Policy: frame-ancestors 'none'`，别的网站不能把它嵌进去骗用户点"开始下载"。
- `GET` 只返回静态内容，不触发任何动作。
- 不做登录：同一台机器上的其他本地程序本来就能做任何事。

### 网页

一个页面，三种样子，由 `state.phase` 决定：

1. **要安装**：还缺什么、要下多少、磁盘够不够；一个"开始下载"按钮。
2. **安装中**：总进度条、当前文件名、剩余时间；失败时是哪个文件、原因、"重试"。关掉网页不影响下载，再打开接着看。
3. **主界面**：方向开关（中→英 / 英→中）、开始/停止、左右两栏文字（转录 / 转译）；"正在准备"期间按钮不可点。

主界面的行为：

- 点开始：先问一句"戴好耳机了吗"（外放的译音会被麦克风收回去再翻一遍；浏览器判断不了输出设备）。答过一次后在本次打开期间不再问。
- 然后 `getUserMedia` 取麦克风（浏览器在这时弹授权），16 kHz 的 `AudioContext` + `capture-worklet` 采音，连 `/live`（`layout=mono`、`voices=pool`），收到 `ready` 前显示"正在加载模型"，之后开始送音频；收到的 24 kHz 译音用 `player-worklet` 播放。
- 取麦克风时关掉浏览器的回声消除、降噪、自动增益（`echoCancellation: false` 等）：它们是为通话设计的，会改变送给识别器的声音。浏览器自带的回声消除能不能让外放可用，是单独的实验，不在这一块。
- 点停止：发 `CANCEL` 再关连接。
- 运行中切方向：发 `DIRECTION`，收到 `{"kind": "direction"}` 后界面才切换；`ready` 之前开关不可点。
- 引擎事件：`partial` / `final` 进左栏，`interp` 进右栏；`error` 只显示文字，这一路继续；连接断开才回到停止状态。
- 设置：模型文件夹位置（只显示）、内存占用说明、"退出 Dragoman"。输入设备用系统默认的（换设备在系统设置里换），这一块不做选择器。
- 麦克风被拒：说明怎么在浏览器地址栏里重新允许。授权窗口里要选"每次访问时都允许"，选"仅这次允许"的话下次还会再问（转述），页面在弹窗前提醒一句。

设计沿用演示页（`site/`）的字体、配色和排版；文字中英文跟随浏览器语言，措辞短、像人说的话。

三个共用的 JS 文件（`pcm.js`、`capture-worklet.js`、`player-worklet.js`）原样搬到 `src/dragoman/web/js/`（必须在同一个目录：worklet 里是 `import "./pcm.js"`），扩展改成引用同一份（扩展是无构建的，用符号链接还是复制加一条"两份必须相同"的单测，在计划里定；不能出现两份各改各的）。

### `install.sh`

用户粘贴的命令：

```
curl -fsSL https://raw.githubusercontent.com/yisiliu/dragoman/main/install.sh | sh
```

它做的事，每一步失败都用人话说明并停下。脚本是 POSIX sh，正文包在一个 `main` 函数里最后才调用（下载到一半断了不会执行半个脚本），子进程的标准输入接 `/dev/null`（脚本自己是从管道读进来的）：

1. 检查：Apple Silicon、macOS 14 以上、磁盘剩余 35 GB 以上（不够就说差多少）。内存不到 32 GB：说明没测过，继续。
2. 把固定版本的 `uv` 下载到 `engine/bin/`，校验 sha256。
3. 从固定标签 `engine` 的 GitHub Release 取 `engine.json`（版本号、wheel 和锁文件的地址与 sha256），取这两个文件并校验。
4. `uv venv --python 3.12` → `uv pip install --require-hashes -r requirements.lock` → `uv pip install --no-deps <wheel>`。`UV_PYTHON_INSTALL_DIR`、`UV_CACHE_DIR` 都在 `engine/` 下，装完删缓存。
5. 生成 `~/Applications/Dragoman.app`：`Contents/MacOS/Dragoman`（一个 shell 脚本）和 `Info.plist`。第 1 块不做自己的图标，用系统给的默认图标。
6. 启动一次图标，网页打开，接下来在网页里下载模型。

启动脚本做的事：

1. 拿锁（`mkdir` 一个锁目录，退出时删）：系统有时会把脚本连着执行两遍。
2. 问 `http://127.0.0.1:8780/id`。是 Dragoman：直接到第 4 步。有别的东西占着端口：用系统对话框（`osascript`）说明，退出。没人应答：第 3 步。
3. 在后台启动 `engine/venv/bin/python -m dragoman app`（`nohup`，带上 `DRAGOMAN_MODELS`，输出写到 `app.log`），然后每 0.2 秒问一次 `/id`，最多等 15 秒；等不到就用对话框说明并给出 `app.log` 的位置。
4. `open http://127.0.0.1:8780/`，退出。

脚本自己不长驻，所以每次双击都会重新打开网页。

重跑同一行命令 = 升级引擎（模型不动）。它不需要 sudo，不改系统设置，不装到主目录以外。

**国内网络**在安装时定，不在网页里切换：`DRAGOMAN_MIRROR=1 sh` 这样运行时，PyPI 和 Python 下载走镜像（`UV_DEFAULT_INDEX`、`UV_PYTHON_INSTALL_MIRROR`），并把 `HF_ENDPOINT` 写进启动脚本，模型也走镜像（`setup_models` 是在 import 时读 `HF_ENDPOINT` 的，所以只能在进程启动前定）。没有镜像的：`uv` 本身、`engine.json`、wheel、锁文件，以及模型清单里放在 GitHub 上的三个文件（llama.cpp、VAD、说话人模型）。

## 出错时

| 情况 | 用户看到的 |
|---|---|
| `install.sh` 任一步失败 | 终端里一句人话 + 重跑会接着来的提示 |
| 8780 被别的程序占着 | 系统对话框说明（启动脚本问 `/id` 得不到 Dragoman 的回答） |
| 下载失败 | 网页：哪个文件、原因、"重试" |
| 翻译 server 起不来 | 网页："翻译引擎没有启动" + "复制诊断信息"（`app.log` 尾部、翻译 server 日志尾部、`check_report()`） |
| 服务不在了（网页连不上 `/control`） | 网页："Dragoman 没有在运行，双击应用程序里的图标重新打开" |
| 麦克风被拒 | 网页里的说明 |

## 已经验证的和还没验证的

2026-12-19 实测（做法和数字在 `docs/working-notes/mac-app.md` §4）：

- 本机生成的脚本应用包能直接打开，后台子进程在脚本退出后还活着。
- `http://127.0.0.1:8780` 在 Chrome 160 里是安全来源，`getUserMedia` 和两个 `AudioWorklet` 都能用；用扩展现有的三个 JS 文件，60 秒录音识别出的句子和 Python 客户端直推的逐句对得上。
- 浏览器采音和播放不比命令行多出可见的延迟：输入不到 8 ms（测量的分辨率），输出排队中位 97 ms、p95 100 ms，和 `dragoman live` 的 100 ms 播放块相当。

还没验证，实现时做：

1. 真的授权弹窗，以及授权是否被记住（上面用的是自动同意的测试开关）。要用户在自己的 Chrome 里点一次。**第 1 块只承诺 Chrome 和 Edge**；用别的浏览器打开时页面说明这一点。
2. 双击图标起的服务确实长驻，"10 分钟没人连就退出"确实会停掉 8790 上的翻译 server。
3. 有一次 60 秒运行只出了 5 段译文，重跑是 18 段，原因不明。端到端测试要连跑几次。

## 怎么验证

- Python 单测（不加载模型、不联网）：`webapp` 的状态机（need-setup → installing → starting → ready，以及失败和重试；安装子进程用假的）、`/control` 的指令解析、`Host` 和 `Origin` 检查、空闲退出的计时（假时钟，且安装中不计时）、同时只允许一路、`llama-server` 路径在用的时候才解析。
- JS 单测（`node --test`）：搬过去的 `pcm.js` 原有测试照跑；页面里和 DOM 无关的逻辑（状态 → 显示什么、进度和剩余时间的计算）抽成一个模块来测。
- `install.sh`：`sh -n` 语法检查；在空目录和精简环境（`env -i HOME=<空目录> PATH=/usr/bin:/bin`）里完整跑一遍，装到临时位置（脚本接受 `DRAGOMAN_HOME` 改安装位置，测试用）。
- 端到端（Chrome 自动化）：打开网页 → 主界面 → 假麦克风推 `bench/fixtures/` 的 wav → 页面上出现转录和转译文字 → 停止。安装中的画面用一个假的事件源走一遍。
- 需要用户做的：戴耳机真人说话听一遍；找一台没装过开发环境的 Mac 粘贴那一行命令。

## 这一块不做

文件翻译（和 ffmpeg）、广播、电脑里的声音、克隆音色、术语表、西班牙语方向、Release 自动化、网站上的安装说明、网页里的升级提示、回声消除实验、卸载脚本、暂停下载的按钮、输入设备选择器、网页里的镜像开关、自己的图标、Safari。

## 需要用户动手的事

- 发 GitHub Release（标签 `engine`，三个文件）。第 1 块里这三个文件由我在本机做好，你上传。
- `install.sh` 要在公开仓库的 `main` 上，那一行命令才有效，也就是要推送一次。
- 一台干净的 Apple Silicon Mac 做最终验证（发布前）。
