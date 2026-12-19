# Web App 第 1 块 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 粘贴一行命令装好 Dragoman，之后在浏览器的本机网页里下载模型、开始和停止实时同传。

**Architecture:** 新命令 `dragoman app` 是一个只听 `127.0.0.1:8780` 的长驻服务：提供一个网页，把 `dragoman setup --json` 当子进程跑并转发进度，模型齐了就拉起翻译 server，然后在 `/live` 上复用 `ws_server` 的会话。网页用扩展已有的采音/播放 worklet。`install.sh` 用 `uv` 装引擎并在本机生成一个只有脚本的应用图标。

**Tech Stack:** Python 3.12（`unittest`，`websockets` 17.2）、无构建的 HTML/JS（`node --test`）、POSIX sh、`uv`。

**规格：** `docs/superpowers/specs/2026-12-19-web-app-block1-design.md`。**已验证的事实和踩过的坑：** `docs/working-notes/mac-app.md` §1、§4。

**说明：** 这份计划由写它的同一个会话执行，所以只把接口、测试和判定标准写死，实现代码不在这里重抄一遍。每个任务都是：先写失败的测试 → 看它失败 → 实现 → 全部单测 → 提交。

**约定（`AGENTS.md`）：** `PY=/Users/yisiliu/miniconda3/envs/asr-cn/bin/python`；单测 `$PY -m unittest discover -s tests`（现在 450 个）和 `node --test extension/test/pcm.test.js`；父进程不 import mlx；面向用户的文字走 `t("中文", "English")`；提交信息英文、写为什么；只提交到本地 `main`。不自动播放音频；基准和端到端测试不并发跑。

## 文件结构

| 文件 | 职责 |
|---|---|
| `src/dragoman/config.py`、`mt_server.py` | `llama-server` 的路径在用的时候才解析（Task 1） |
| `src/dragoman/ws_server.py` | 会话函数改成公开的 `session`（Task 2） |
| `src/dragoman/webapp.py`（新） | 纯逻辑（请求放行、指令、状态机、空闲计时、静态文件表）和 `serve()` 的接线（Task 3、4） |
| `src/dragoman/cli.py` | `dragoman app` 子命令；它的翻译端口默认 8790（Task 4） |
| `src/dragoman/web/js/`（新） | `pcm.js`、`capture-worklet.js`、`player-worklet.js`（和扩展里的逐字节相同），`app-logic.js`（页面里和 DOM 无关的逻辑）（Task 5） |
| `src/dragoman/web/app.html`（新） | 页面（Task 6） |
| `bench/app_e2e.py`（新） | 无头 Chrome + 假麦克风的端到端检查（Task 7） |
| `install.sh`（新，仓库根目录） | 安装和生成图标（Task 8） |
| `tests/test_webapp.py`、`tests/test_webapp_server.py`、`tests/test_web_js.py`、`extension/test/app-logic.test.js`（新） | 单测 |
| `docs/MANUAL.md`、`docs/DEVELOPMENT.md`、`docs/TECH-STACK.md`、`AGENTS.md`、`pyproject.toml` | 文档和打包（Task 9） |

---

### Task 1: `llama-server` 的路径在用的时候才解析

`config.LLAMA_SERVER` 在 import 时用 `os.path.exists` 定值。`dragoman app` 在模型还没下载时就启动，装完后它仍然指向 PATH 里的 `llama-server`。

- [ ] 测试（`tests/test_mt_server.py`）：`config.llama_server(exists=…)` 在构建存在时返回 `<MODELS>/tools/llama-b11064/llama-server`，不存在时返回 `"llama-server"`；`mt_server.ensure` 启动时调用的是这个函数（给 `ensure` 加一个可注入的 `spawn`，或 patch `subprocess.Popen`，断言 argv[0]）。
- [ ] 实现：`config.llama_server(exists=os.path.exists)`；`LLAMA_SERVER` 这个名字留着（`tests/test_setup_models.py:91` 在 patch 它），值不变；`mt_server.ensure` 改用 `llama_server()`。
- [ ] `grep -rn "LLAMA_SERVER" src bench tests`，逐个看是否该换。
- [ ] 全部单测，提交。

### Task 2: `ws_server.session`

- [ ] `_session` 改名 `session`（保留 `_session = session` 一行别名没有必要：`grep -rn "_session" src bench tests` 确认只有本模块用）。行为不变；全部单测；提交。

### Task 3: `webapp.py` 的纯逻辑

全部不碰网络、不碰模型。测试在 `tests/test_webapp.py`。

- [ ] `request_verdict(host_header, path, port=8780)` → `("serve", None)` | `("redirect", "http://127.0.0.1:8780<path>")` | `("forbidden", None)`。
  - `127.0.0.1:8780` → serve；`localhost:8780` → redirect（带原路径和查询串）；`evil.example:8780`、缺失、`127.0.0.1:9999` → forbidden。
- [ ] `origin_ok(origin, port=8780)`：只有恰好 `http://127.0.0.1:8780` 为真；`None`、`http://localhost:8780`、`http://127.0.0.1:8781`、`null` 都为假。
- [ ] `command(raw)` → `"install" | "retry" | "quit" | None`：只认 `{"do": …}` 这三个值；坏 JSON、别的值、非对象 → `None`。
- [ ] `STATIC`：路径 → (文件名, Content-Type) 的白名单：`/`、`/js/pcm.js`、`/js/capture-worklet.js`、`/js/player-worklet.js`、`/js/app-logic.js`。`/js/../cli.py`、`/js/x.js` 不在表里。测试断言表里每个文件都存在于 `src/dragoman/web/` 下（Task 5、6 之后才会全绿，先写成 Task 6 的验收）。
- [ ] `class State`：
  - `phase` ∈ `need-setup | installing | starting | ready | failed`；`snapshot()` 返回要发给网页的 dict（`kind: "state"`, `phase`, 以及 `missing_bytes`、`free_bytes`、`error`、`last`（最近一条安装事件，新开的网页靠它恢复进度条））。
  - 转移：`begin(report)`（按 `check_report` 的 `live_ready` 进 `starting` 或 `need-setup`）；`install()`（只在 `need-setup` / `failed` 有效）；`setup_event(ev)`（`done` → `starting`，`failed` → `failed` 并记下原因，其余只更新 `last`）；`mt_ready()` → `ready`；`mt_failed(text)` → `failed`。
  - 无效转移不改状态、返回 False（比如 `installing` 时再来一个 `install`）。
  - 每次状态变化调用构造时给的 `on_change(snapshot)`。
- [ ] `idle_expired(phase, clients, idle_since, now, limit=600)`：`clients > 0` 或 `phase in ("installing", "starting")` → False；否则 `now - idle_since >= limit`。
- [ ] 全部单测，提交。

### Task 4: `serve()` 接线和 `dragoman app`

- [ ] `cli.py`：
  - `app` 子命令，参数只有隐藏的 `--port`（默认 8780，测试用）和 `--idle`（默认 600 秒，测试用）。
  - `main()` 在 `build_parser()` 之前：`if sys.argv[1:2] == ["app"]: os.environ.setdefault("DRAGOMAN_MT_PORT", "8790")`（`config.MT_PORT` 是 import 时读的）。抽成 `app_env(argv, env)` 以便测试。
- [ ] `webapp.serve(port, idle)`：
  - `process_request`：先 `request_verdict`；`/id` → JSON `{"app": "dragoman", "version": importlib.metadata.version("dragoman")}`；静态文件带 `Cache-Control: no-store` 和 `Content-Security-Policy: frame-ancestors 'none'`；WebSocket 升级请求放行给 handler。
  - handler：`origin_ok` 不过 → 关闭 1008。`/control`：先发 `snapshot()`，再收指令。`/live`：已有一路 → `{"kind": "error"}` + 关闭；`phase != "ready"` → 同样；否则 `ws_server.session(ws, direction, "mono", None, None, None, "pool")`（`session_params` 解析查询串）。
  - 安装：`asyncio.create_subprocess_exec(sys.executable, "-m", "dragoman", "setup", "--json", stdout=PIPE)`，逐行 `json.loads` → `state.setup_event` → 广播给所有 `/control`。进程以非零码结束而没发过 `failed`：补一条 `failed`。
  - `starting`：`mt_server.stop()`（清上次留下的；它只动 PID 文件里记的、确实是 llama-server 的进程）→ `asyncio.to_thread(mt_server.ensure, log=…)` → `state.mt_ready()`；异常 → `mt_failed(str(e))`。
  - 空闲：每 5 秒看一次 `idle_expired`。
  - 退出（`quit` 指令、空闲、SIGTERM）：杀安装子进程；`mt_server.stop()` 并删 PID 文件；结束进程。用 Task 4 已有的"从事件循环回调里抛 `SystemExit`"的路（`ws_server.serve` 的 `leave()`）。
- [ ] 测试（`tests/test_webapp_server.py`，起真的服务，但不碰模型）：子进程跑 `python -m dragoman app --port <空闲端口> --idle 2`，`DRAGOMAN_MODELS=<空的临时目录>`。断言：
  - `GET /id` 返回 `app == "dragoman"`；`Host: evil` → 403；`Host: localhost:<端口>` → 302。
  - `/control` 不带正确 `Origin` 被拒；带上后第一条消息是 `phase: "need-setup"`，`missing_bytes > 0`。
  - `/live` 在 `need-setup` 时收到 `error` 并被关闭。
  - 没有连接 2 秒后进程自己退出，退出码 0。
  - 这个测试要 1–4 秒。它是这套单测里唯一起服务的，和 `test_no_mlx_in_parent` 一样用子进程。
- [ ] `tests/test_no_mlx_in_parent.py` 的 import 列表加上 `dragoman.webapp`。
- [ ] 手工：本机（模型齐全）`$PY -m dragoman app --port 8780`，另一个终端 `curl -s http://127.0.0.1:8780/id`；用 20 行 Python 连 `/control`（带 Origin），看到 `starting` → `ready`；发 `{"do": "quit"}`，进程退出，`pgrep -f "llama-server.*--port 8790"` 无输出，8090 上的没被动。
- [ ] 全部单测，提交。

### Task 5: 共用的 JS

- [ ] `extension/{pcm.js,capture-worklet.js,player-worklet.js}` 复制到 `src/dragoman/web/js/`。`tests/test_web_js.py`：三个文件两处逐字节相同（改一处忘了另一处，这个测试会红）。
- [ ] `pyproject.toml` 的 package-data 加 `"web/js/*"`；测试：`uv build --wheel` 太慢，不进单测，放到 Task 8 的验收里看 wheel 里有没有这四个 JS。
- [ ] `src/dragoman/web/js/app-logic.js`（纯函数，`node --test extension/test/app-logic.test.js`）：
  - `view(state)` → `"setup" | "installing" | "main" | "failed" | "gone"`（`gone` = 连不上 `/control`）。
  - `progress(plan, ev)` → `{fraction, file}`；`eta(samples, total)`：用最近 30 秒的 `(时刻, total_done)` 算剩余秒数，样本不够返回 `null`。
  - `human(bytes)`、`duration(seconds)` 的显示（"12.3 GB"、"约 8 分钟"），中英文。
  - `canStart(state, session)`、`canSwitch(session)`。
- [ ] 提交。

### Task 6: `app.html`

设计沿用 `site/index.html` 的字体、配色、排版和措辞口径（先读它的 CSS 变量和文案）。一个文件，内联 CSS，`<script type="module">` 引 `./js/app-logic.js`。

- [ ] 三个样子：要安装 / 安装中 / 主界面，加"失败"和"Dragoman 没有在运行"两个状态。文字中英文跟随 `navigator.language`。
- [ ] 主界面的行为按规格"主界面的行为"一节逐条实现：耳机确认（本次打开只问一次）、授权前的提醒、`getUserMedia`（关掉回声消除/降噪/自动增益）、`/live`、`ready` 前"正在加载模型"、停止 = `CANCEL` + 关连接、`DIRECTION`、事件进左右两栏、连接断开回到停止。
- [ ] 不是 Chrome / Edge：页面顶部一行说明。
- [ ] 设置区：模型文件夹位置、内存占用说明、"退出 Dragoman"。
- [ ] 验收：Task 3 的 `STATIC` 文件存在性测试变绿；在 Chrome 里（Claude 的浏览器工具）对着 `dragoman app` 看三个样子的截图，安装中的样子用 `?demo=installing` 这样的调试参数喂假事件。
- [ ] 提交。

### Task 7: 端到端

- [ ] `bench/app_e2e.py`：起 `dragoman app`（8780 被占就报错退出），无头 Chrome（临时配置目录；`--use-fake-device-for-media-stream --use-fake-ui-for-media-stream --use-file-for-fake-audio-capture=<48 kHz 立体声 16 位 wav> --disable-features=AudioServiceSandbox --mute-audio --enable-logging=stderr`）打开 `http://127.0.0.1:8780/?e2e=en`；页面在这个参数下自动点开始、60 秒后停止，并把 `final` 数、`interp` 数、最后一句译文打到 console。脚本解析后打印，退出时关掉服务。
- [ ] 连跑 3 次（顺序跑，不并发）。判定：每次 `final ≥ 3` 且 `interp ≥ 10`。出现过一次 5 段的异常（笔记 §4）：这次若再出现，记下那次的原文和时间线再判断，不要重跑到绿为止。
- [ ] 结果写进 `docs/working-notes/mac-app.md`，提交。

### Task 8: `install.sh` 和图标

- [ ] `install.sh`（POSIX sh，正文在 `main` 里）：按规格"`install.sh`"一节的六步和启动脚本的四步。可覆盖的变量：`DRAGOMAN_HOME`（安装位置，默认 `~/Library/Application Support/Dragoman`）、`DRAGOMAN_APPS`（图标放哪，默认 `~/Applications`）、`DRAGOMAN_ENGINE`（`engine.json` 的地址，默认 GitHub Release；测试时给 `file://`）、`DRAGOMAN_MIRROR`、`DRAGOMAN_NO_OPEN`（测试时不启动图标）。
- [ ] 做出 Release 的三个文件到草稿目录：`uv build --wheel`、`uv pip compile … --generate-hashes`（不要 `--python-platform`，见笔记 §1）、`engine.json`（版本、两个文件名、两个 sha256、`min` 字段先不要：YAGNI）。
- [ ] 验收：
  - `sh -n install.sh`；`shellcheck` 没装就不跑，不安装它。
  - `env -i HOME=<空目录> PATH=/usr/bin:/bin DRAGOMAN_HOME=… DRAGOMAN_APPS=… DRAGOMAN_ENGINE=file://… DRAGOMAN_NO_OPEN=1 sh install.sh` 走通；wheel 里有四个 JS 和 `app.html`。
  - **`uv` 的下载**（约 20 MB，来自 `github.com/astral-sh/uv` 的 Release）是这一步新增的下载，**先问用户**；没同意前用 `DRAGOMAN_UV=<本机已有的 uv>` 走其余步骤，并把"uv 下载这一步没验证"写进结果。
  - 生成的图标：`open` 它 → `/id` 有应答 → 再 `open` 一次不会起第二个服务（`pgrep` 计数为 1）→ 用 `/control` 发 `quit` 收尾。用 `DRAGOMAN_MODELS` 指向本机已有的模型，不重下。
  - 规格里"还没验证"的第 2 条：服务在启动脚本退出后还活着；`--idle` 调小后确实自己退出并停掉 8790 上的翻译 server。
- [ ] 提交。

### Task 9: 文档和收尾

- [ ] `docs/MANUAL.md`：新的一节"网页界面 `dragoman app`"，放在 §1 之前；`docs/DEVELOPMENT.md`：怎么跑、怎么测、排障；`docs/TECH-STACK.md`：现状里加一段（带实测数字）；`AGENTS.md` 的 Commands 加一行。README 的"快速开始"先不动：那一行命令要等 Release 和推送之后才有效。
- [ ] 全部单测 + `node --test extension/test/`；`git status` 干净；没有留下的进程（8780、8790、8190）。
- [ ] 请一个没看过实现过程的审阅代理读 `webapp.py`、`install.sh`、`app.html`（重点：谁能连、退出时的清理、安装脚本在半途失败时的状态）。修掉确认的问题。
- [ ] 向用户报告：做了什么、每一项的验证结果、没验证的（真的授权弹窗、真麦克风、干净的 Mac、uv 下载如果没批准）、需要用户动手的三件事（发 Release、同意推送、自己在 Chrome 里试一次）。
