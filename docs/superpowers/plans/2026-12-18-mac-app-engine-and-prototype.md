# Mac App 第 1 块（上）：引擎侧改动 + 原型 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让引擎能被一个图形界面的 App 驱动（机器可读的安装进度和自检、互不干扰的翻译 server、能预热且随父进程退出的 `serve`），并用一个可以扔掉的原型回答规格里的五个未知问题。

**Architecture:** 引擎侧是五处小改动，全部在现有模块里，协议不变，命令行的现有行为不变。原型分两半：A 半用 `uv` 在空目录里把引擎装起来并跑通；B 半是一个最小的 Swift 程序，量采音和播放两段延迟、看权限和输出设备。App 本体的计划等原型出结果后另写。

**Tech Stack:** Python 3.12（conda `asr-cn`，`unittest`）、`websockets`、`uv`、Swift 6.2（SwiftPM，命令行工具即可，不需要 Xcode）、AVFoundation / Core Audio。

**规格：** `docs/superpowers/specs/2026-12-18-mac-app-block1-design.md`

**约定（来自 `AGENTS.md`）：**
- `PY=/Users/yisiliu/miniconda3/envs/asr-cn/bin/python`；单测在仓库根目录跑：`$PY -m unittest discover -s tests`（现在 434 个，全过）。
- 没有 pytest / ruff / mypy，不要安装任何东西到 `asr-cn`。
- 父进程不能 import mlx（`tests/test_no_mlx_in_parent.py` 守着）。
- 面向用户的文字都走 `t("中文", "English")`；`tests/test_i18n.py` 会检查。
- 提交信息用英文，写为什么；结尾加 `Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>`。只提交到本地 `main`，不推送。
- 不要自动播放音频。不要并发跑基准。

## 文件结构

| 文件 | 改动 |
|---|---|
| `src/dragoman/mt_server.py` | PID / 日志文件名按端口（Task 1） |
| `src/dragoman/cli.py` | `stop` 用新文件名（Task 1）；`check --json`（Task 2）；`setup --json`（Task 3）；`serve --warm`（Task 4） |
| `src/dragoman/setup_models.py` | `run()` 发事件，`fetch()` 报进度，失败带路径（Task 3） |
| `src/dragoman/ws_server.py` | `serve(warm=…)`：预热、`listening` 行、标准输入关闭即退出（Task 4） |
| `tests/test_mt_server.py`、`tests/test_cli.py`、`tests/test_setup_models.py`、新建 `tests/test_serve_warm.py` | 各任务的单测 |
| `docs/MANUAL.md`、`docs/DEVELOPMENT.md` | 新参数（Task 5） |
| `docs/working-notes/mac-app.md`（新建） | 原型的方法和结果（Task 6–8） |

原型代码放在草稿目录 `/private/tmp/claude-501/s/928362319933/scratchpad/proto/`，不进仓库。

---

## Part A：引擎侧改动

### Task 1: 翻译 server 的 PID 文件和日志按端口分开

App 用自己的端口跑翻译 server。现在 PID 文件固定是 `/tmp/dragoman-mt.pid`，App 一 `stop` 会把命令行在 8090 上用的那个也停掉。

**Files:**
- Modify: `src/dragoman/mt_server.py`（常量 `LOG_FILE` / `PID_FILE`、`ensure`、`_read_pid`）
- Modify: `src/dragoman/cli.py`（`cmd_stop`）
- Test: `tests/test_mt_server.py`

- [ ] **Step 1: 写失败的测试**（加到 `tests/test_mt_server.py` 末尾，`if __name__` 之前）

```python
class FilesPerPortTest(unittest.TestCase):
    def test_the_default_port_keeps_the_names_people_already_know(self):
        self.assertEqual(mt_server.pid_file(8090), "/tmp/dragoman-mt.pid")
        self.assertEqual(mt_server.log_file(8090), "/tmp/dragoman-mt.log")

    def test_another_port_gets_its_own_files(self):
        self.assertEqual(mt_server.pid_file(8190), "/tmp/dragoman-mt-8190.pid")
        self.assertEqual(mt_server.log_file(8190), "/tmp/dragoman-mt-8190.log")
```

- [ ] **Step 2: 跑，确认失败**

Run: `$PY -m unittest tests.test_mt_server -v`
Expected: 两个新测试 ERROR，`AttributeError: module 'dragoman.mt_server' has no attribute 'pid_file'`

- [ ] **Step 3: 实现**

在 `src/dragoman/mt_server.py` 里，把

```python
LOG_FILE = "/tmp/dragoman-mt.log"
PID_FILE = "/tmp/dragoman-mt.pid"
```

换成

```python
def _file(port, ext):
    # one set of files per port: an application that runs its own server on another port must
    # not have `dragoman stop` signal the one a terminal session started on 8090
    return f"/tmp/dragoman-mt.{ext}" if port == 8090 else f"/tmp/dragoman-mt-{port}.{ext}"


def pid_file(port=MT_PORT):
    return _file(port, "pid")


def log_file(port=MT_PORT):
    return _file(port, "log")
```

在 `ensure` 里：`open(LOG_FILE, "w")` → `open(log_file(port), "w")`；`open(PID_FILE, "w")` → `open(pid_file(port), "w")`；末尾的 `f"llama-server did not start; see {LOG_FILE}"` → `f"llama-server did not start; see {log_file(port)}"`。

`_read_pid` 里：`open(PID_FILE)` → `open(pid_file())`。

模块顶部文档字符串里的 "recorded in PID_FILE" → "recorded in pid_file()"。

在 `src/dragoman/cli.py` 的 `cmd_stop` 里：

```python
    if state == "stopped" and os.path.exists(mt_server.PID_FILE):
        os.remove(mt_server.PID_FILE)
```

→

```python
    if state == "stopped" and os.path.exists(mt_server.pid_file()):
        os.remove(mt_server.pid_file())
```

- [ ] **Step 4: 找出其他用到旧常量的地方**

Run: `grep -rn "LOG_FILE\|PID_FILE" src bench tests`
Expected: 没有输出。有的话逐个改成 `log_file()` / `pid_file()`。

- [ ] **Step 5: 跑全部单测**

Run: `$PY -m unittest discover -s tests 2>&1 | tail -3`
Expected: `OK`（436 个测试）

- [ ] **Step 6: 提交**

```bash
git add src/dragoman/mt_server.py src/dragoman/cli.py tests/test_mt_server.py
git commit -m "mt_server: one pid and log file per port

An application that runs its own translation server on another port would
have had \`dragoman stop\` signal the server a terminal session started on
8090: both recorded their pid in /tmp/dragoman-mt.pid. The default port
keeps the old file names.

Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"
```

### Task 2: `dragoman check --json`，每一项标明谁需要它

`check` 把 ffmpeg / ffprobe 算作必需，但只有 `dragoman file` 用它们。App 第 1 块只做实时同传，需要知道"实时同传需要的东西齐了没有"。

**Files:**
- Modify: `src/dragoman/cli.py`（新函数 `needed_by`、`check_report`；`cmd_check`；`build_parser` 里 `check` 那个子命令）
- Test: `tests/test_cli.py`

- [ ] **Step 1: 写失败的测试**（加到 `tests/test_cli.py` 末尾，`if __name__` 之前；文件顶部的 import 改成 `from dragoman.cli import build_parser, check_items, check_report, needed_by`）

```python
class CheckReportTest(unittest.TestCase):
    def setUp(self):
        self.all = check_items(exists=lambda p: True, which=lambda n: n, has=lambda m: object())

    def test_what_only_file_mode_uses_is_marked_file(self):
        marks = {n: needed_by(n) for n, _, _ in self.all}
        self.assertEqual(marks["ffmpeg"], "file")
        self.assertEqual(marks["ffprobe"], "file")
        self.assertEqual([m for n, m in marks.items() if "R2T2" in n], ["file"])

    def test_optional_items_are_marked_optional_and_websockets_is_needed_live(self):
        marks = {n: needed_by(n) for n, _, _ in self.all}
        self.assertEqual(sorted(m for n, m in marks.items() if "可选" in n or "optional" in n), ["optional", "optional"])
        self.assertEqual([m for n, m in marks.items() if "websockets" in n], ["live"])

    def test_live_is_ready_without_ffmpeg(self):
        items = check_items(exists=lambda p: True, which=lambda n: None, has=lambda m: object())
        report = check_report(items, "start")
        self.assertTrue(report["live_ready"])
        self.assertEqual(report["mt"], "start")
        self.assertEqual(set(report["items"][0]), {"name", "ok", "hint", "needs"})

    def test_live_is_not_ready_without_a_model_or_with_a_foreign_server_on_the_port(self):
        from dragoman.config import MT_MODEL
        items = check_items(exists=lambda p: p != MT_MODEL, which=lambda n: n, has=lambda m: object())
        self.assertFalse(check_report(items, "start")["live_ready"])
        self.assertFalse(check_report(self.all, "wrong")["live_ready"])
```

- [ ] **Step 2: 跑，确认失败**

Run: `$PY -m unittest tests.test_cli -v 2>&1 | tail -5`
Expected: `ImportError: cannot import name 'check_report'`

- [ ] **Step 3: 实现**

在 `src/dragoman/cli.py` 的 `missing_required` 后面加：

```python
def needed_by(name):
    """Which use needs a check item: "optional", "file" (only `dragoman file`), else "live"."""
    if any(mark in name for mark in ("可选", "optional")):
        return "optional"
    return "file" if any(mark in name for mark in ("ffmpeg", "ffprobe", "R2T2")) else "live"


def check_report(items, mt_state):
    """What `check --json` prints: an application gates on live_ready, not on the exit code
    (ffmpeg is required by `check`, and live interpretation never runs it)."""
    return {"items": [dict(name=n, ok=ok, hint=h, needs=needed_by(n)) for n, ok, h in items],
            "mt": mt_state,
            "live_ready": mt_state != "wrong" and all(ok for n, ok, _ in items if needed_by(n) == "live")}
```

`cmd_check` 改签名并在开头处理 `--json`（`_args` → `args`；函数里其余部分不动）：

```python
def cmd_check(args):
    from dragoman import mt_server
    items = check_items()
    state = mt_server.verdict(served := mt_server.serving(), mt_server.MT_MODEL)
    if getattr(args, "json", False):
        print(json.dumps(check_report(items, state), ensure_ascii=False))
        return 0
    for name, ok, hint in items:
```

（原来在 `for` 循环后面的那行 `state = mt_server.verdict(...)` 删掉，因为已经提前算了。`getattr` 是因为 `cmd_setup` 也会用自己的 `args` 调 `cmd_check`。）

文件顶部没有 `import json` 的话加上。

在 `build_parser` 里找到 `sub.add_parser("check", ...)`，把它的返回值接住并加参数：

```python
    s = sub.add_parser("check", ...)   # 原有参数不动
    s.add_argument("--json", action="store_true",
                   help=t("输出 JSON：每一项、谁需要它、实时同传是否就绪", "print JSON: every item, what needs it, whether live interpretation is ready"))
```

- [ ] **Step 4: 跑测试**

Run: `$PY -m unittest tests.test_cli tests.test_i18n tests.test_setup_models -v 2>&1 | tail -3`
Expected: `OK`

- [ ] **Step 5: 在真环境里看一眼**

Run: `$PY -m dragoman check --json | $PY -c "import json,sys; r=json.load(sys.stdin); print(r['live_ready'], r['mt'], [i['name'] for i in r['items'] if not i['ok']])"`
Expected: 第一个值 `True`；列表里只有本机确实没有的可选项。

Run: `$PY -m dragoman check | tail -2`
Expected: 和改动前一样的文字输出（`就绪。` 或缺项列表）。

- [ ] **Step 6: 提交**

```bash
git add src/dragoman/cli.py tests/test_cli.py
git commit -m "check --json: every item with what needs it, and whether live interpretation is ready

\`check\` counts ffmpeg and ffprobe as required, and only \`dragoman file\`
runs them. A graphical front end that offers live interpretation needs to
know whether that part is complete without parsing localized text.

Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"
```

### Task 3: `dragoman setup --json`，进度是一行一个 JSON

**Files:**
- Modify: `src/dragoman/setup_models.py`（新类 `Failed`；`fetch` 加 `progress` / `retry`；`run` 加 `events`）
- Modify: `src/dragoman/cli.py`（`cmd_setup`；`build_parser` 里 `setup` 子命令）
- Test: `tests/test_setup_models.py`

- [ ] **Step 1: 写失败的测试**（加到 `tests/test_setup_models.py` 末尾，`if __name__` 之前；文件顶部加 `import contextlib, io, json, tempfile`）

```python
class EventsTest(unittest.TestCase):
    def setUp(self):
        self.it = sm.Item("x", ("甲", "X"), files=[("u/a", "d/a", 10), ("u/b", "d/b", 20)])

    def run_with(self, fetch):
        got = []
        with tempfile.TemporaryDirectory() as root, mock.patch.object(sm, "select", return_value=[self.it]), \
                mock.patch.object(sm, "fetch", fetch):
            sm.run(root, log=lambda *a: None, events=got.append)
        return got

    def test_a_run_reports_its_plan_each_file_and_the_end(self):
        def fetch(url, path, size, tries=8, log=print, progress=None, retry=None):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(b"0" * size)
            progress(size)

        got = self.run_with(fetch)
        self.assertEqual([e["kind"] for e in got], ["plan", "progress", "progress", "done"])
        self.assertEqual(got[0], {"kind": "plan", "files": 2, "bytes": 30})
        self.assertEqual(got[1], {"kind": "progress", "path": "d/a", "done": 10, "size": 10, "total_done": 10})
        self.assertEqual(got[2]["total_done"], 30)

    def test_an_interruption_is_reported_with_its_file(self):
        def fetch(url, path, size, tries=8, log=print, progress=None, retry=None):
            retry("timed out")
            raise sm.Failed("download failed", path)

        with self.assertRaises(sm.Failed) as failed:
            self.run_with(fetch)
        self.assertTrue(failed.exception.path.endswith("d/a"))

    def test_without_events_nothing_changes(self):
        seen = []

        def fetch(url, path, size, tries=8, log=print, progress=None, retry=None):
            seen.append((progress, retry))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(b"0" * size)

        with tempfile.TemporaryDirectory() as root, mock.patch.object(sm, "select", return_value=[self.it]), \
                mock.patch.object(sm, "fetch", fetch):
            sm.run(root, log=lambda *a: None)
        self.assertEqual(seen, [(None, None), (None, None)])


class SetupJsonTest(unittest.TestCase):
    def call(self, run):
        from dragoman.cli import cmd_setup
        out = io.StringIO()
        args = build_parser().parse_args(["setup", "--json"])
        with mock.patch.object(sm, "run", run), contextlib.redirect_stdout(out):
            code = cmd_setup(args)
        return code, [json.loads(line) for line in out.getvalue().splitlines()]

    def test_stdout_is_json_lines_only_and_check_does_not_follow(self):
        def run(root, dev=False, log=print, langs=(), events=None):
            log("text that must not reach stdout")
            events({"kind": "plan", "files": 0, "bytes": 0})
            events({"kind": "done"})

        code, lines = self.call(run)
        self.assertEqual((code, [e["kind"] for e in lines]), (0, ["plan", "done"]))

    def test_a_failure_is_one_failed_line_and_a_non_zero_exit(self):
        def run(root, dev=False, log=print, langs=(), events=None):
            raise sm.Failed("磁盘空间不够", "")

        code, lines = self.call(run)
        self.assertEqual((code, lines), (1, [{"kind": "failed", "path": "", "reason": "磁盘空间不够"}]))

    def test_the_file_a_failure_names_is_relative_like_every_other_path(self):
        def run(root, dev=False, log=print, langs=(), events=None):
            raise sm.Failed("download failed", os.path.join(MODELS, "d", "a"))

        self.assertEqual(self.call(run)[1][0]["path"], "d/a")

    def test_a_broken_archive_or_a_full_disk_is_a_failed_line_too(self):
        def run(root, dev=False, log=print, langs=(), events=None):
            raise OSError("No space left on device")

        code, lines = self.call(run)
        self.assertEqual((code, lines[0]["kind"], lines[0]["reason"]), (1, "failed", "No space left on device"))
```

- [ ] **Step 2: 跑，确认失败**

Run: `$PY -m unittest tests.test_setup_models -v 2>&1 | tail -8`
Expected: 新测试 ERROR（`run() got an unexpected keyword argument 'events'`、`no attribute 'Failed'`、`unrecognized arguments: --json`）

- [ ] **Step 3: 实现 `setup_models.py`**

在 `_size` 前面加：

```python
class Failed(SystemExit):
    """Setup cannot go on. A SystemExit, so the command line still ends with its text; `path` is
    the file it was about, for a front end that shows progress per file."""

    def __init__(self, text, path=""):
        super().__init__(text)
        self.path = path
```

`fetch` 的签名改成 `def fetch(url, path, size, tries=8, log=print, progress=None, retry=None):`，函数体里改四处：

1. `done, shown = (have if resumed else 0), time.monotonic()` → `done, shown, told = (have if resumed else 0), time.monotonic(), time.monotonic()`
2. 在 `done += len(chunk)` 后面加：

```python
                            if progress and time.monotonic() - told > 0.5:
                                told = time.monotonic()
                                progress(done)
```

3. `except (...) as e:` 分支里，`log(...)` 那行后面加：

```python
                if retry:
                    retry(str(e))
```

4. `os.replace(part, path)` 后面加（在 `return` 之前）：

```python
            if progress:
                progress(size)
```

并把函数末尾的 `raise SystemExit(t(...))` 改成 `raise Failed(t(...), path)`（文字不变）。

`run` 整个换成：

```python
def run(root, dev=False, log=print, langs=(), events=None):
    """`events`, if given, is called with one dict per step (see `dragoman setup --json`); paths in
    them are relative to the models folder."""
    say = events or (lambda e: None)
    items = select(dev, langs)
    todo = pending(items, root)
    need = sum(size for _, path, size in todo) - sum(_size(path + ".part") or 0 for _, path, _ in todo)
    os.makedirs(root, exist_ok=True)
    free = shutil.disk_usage(root).free
    log(t(f"模型目录 {root}：还要下载 {len(todo)} 个文件，{need / 1e9:.1f} GB（可用 {free / 1e9:.0f} GB）",
          f"models folder {root}: {len(todo)} files to download, {need / 1e9:.1f} GB ({free / 1e9:.0f} GB free)"))
    if need > free:
        raise Failed(t("磁盘空间不够。用 DRAGOMAN_MODELS 换一个目录。", "Not enough disk space. Set DRAGOMAN_MODELS to another folder."))
    say({"kind": "plan", "files": len(todo), "bytes": sum(size for _, _, size in todo)})
    finished = 0
    for it in items:
        mine = pending([it], root)
        if not mine and not to_unpack(it, root):
            log(f"  ✓ {t(*it.label)}")
            continue
        log(f"  ↓ {t(*it.label)}")
        for url, path, size in mine:
            rel = os.path.relpath(path, root)
            log(f"    {rel} ({size / 1e6:.0f} MB)")
            if events:
                fetch(url, path, size, log=log,
                      progress=lambda done, rel=rel, size=size, base=finished: say(
                          {"kind": "progress", "path": rel, "done": done, "size": size, "total_done": base + done}),
                      retry=lambda reason, rel=rel: say({"kind": "retry", "path": rel, "reason": reason}))
            else:
                fetch(url, path, size, log=log)
            finished += size
        if it.unpack:
            archive = os.path.join(root, it.files[0][1])
            say({"kind": "unpack", "path": it.files[0][1]})
            with tarfile.open(archive) as tar:
                tar.extractall(os.path.join(root, it.unpack), filter="tar")
            os.remove(archive)
            if it.rename:
                os.rename(*(os.path.join(root, it.unpack, name) for name in it.rename))
    say({"kind": "done"})
```

（`if it.unpack:` 之后的部分除了新增的 `say({"kind": "unpack", ...})` 一行外和原来一样；对照原文件确认没有丢行。）

- [ ] **Step 4: 实现 `cli.py`**

`cmd_setup` 里，在 `setup_models.run(MODELS, dev=args.dev, langs=args.lang)` 这一行前面加：

```python
    if args.json:
        def emit(event):
            print(json.dumps(event, ensure_ascii=False), flush=True)

        try:
            setup_models.run(MODELS, dev=args.dev, langs=args.lang, log=lambda *a: None, events=emit)
        except setup_models.Failed as e:
            emit({"kind": "failed", "path": os.path.relpath(e.path, MODELS) if e.path else "", "reason": str(e.code)})
            return 1
        except (OSError, tarfile.TarError) as e:   # unpacking, renaming: no traceback on a front end's pipe
            emit({"kind": "failed", "path": "", "reason": str(e)})
            return 1
        return 0
```

文件顶部加 `import tarfile`。

`build_parser` 里 `setup` 子命令的参数后面加：

```python
    s.add_argument("--json", action="store_true",
                   help=t("进度按行输出 JSON（给图形界面用），下完不跑 check", "print progress as JSON lines (for a front end); check is not run afterwards"))
```

- [ ] **Step 5: 跑测试**

Run: `$PY -m unittest tests.test_setup_models tests.test_i18n -v 2>&1 | tail -3`
Expected: `OK`

- [ ] **Step 6: 在真环境里看一眼**（本机模型齐全，不会下载任何东西）

Run: `$PY -m dragoman setup --json`
Expected: 恰好两行：`{"kind": "plan", "files": 0, "bytes": 0}` 和 `{"kind": "done"}`

Run: `$PY -m dragoman setup --list | tail -1`
Expected: `还缺 0 个文件，0.0 GB → …`

- [ ] **Step 7: 全部单测，提交**

Run: `$PY -m unittest discover -s tests 2>&1 | tail -3`
Expected: `OK`

```bash
git add src/dragoman/setup_models.py src/dragoman/cli.py tests/test_setup_models.py
git commit -m "setup --json: progress as one JSON object per line

For a front end with a progress bar: the plan, bytes per file at most twice
a second, retries, unpacking, and the end. Failures that were SystemExit
text (no disk space, retries used up) arrive as a \`failed\` line with the
file they were about. Without --json nothing changes.

Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"
```

### Task 4: `dragoman serve --warm`

App 启动时就要把翻译 server 拉起来（约 20 秒），要知道 `serve` 绑在哪个端口，并且 App 崩溃后 `serve` 和翻译 server 不能留在后台。

**Files:**
- Modify: `src/dragoman/mt_server.py`（新函数 `end`）
- Modify: `src/dragoman/ws_server.py`（`serve`）
- Modify: `src/dragoman/cli.py`（`cmd_serve`；`build_parser` 里 `serve` 子命令）
- Create: `tests/test_serve_warm.py`

- [ ] **Step 1: 写失败的测试**（新文件 `tests/test_serve_warm.py`）

```python
import contextlib
import io
import json
import sys
import unittest
from unittest import mock

from dragoman import mt_server, ws_server


class FakeStdin:
    def __init__(self):
        self.buffer = io.BytesIO(b"")   # already at its end: the parent is gone


class WarmTest(unittest.TestCase):
    def run_warm(self, started):
        calls, out = [], io.StringIO()
        with mock.patch.object(mt_server, "ensure", lambda **kw: calls.append("ensure") or started), \
                mock.patch.object(mt_server, "end", lambda proc: calls.append(("end", proc))), \
                mock.patch.object(sys, "stdin", FakeStdin()), contextlib.redirect_stdout(out), \
                self.assertRaises(SystemExit):
            ws_server.serve("127.0.0.1", 0, "en", "mono", warm=True)   # leaves: stdin is closed
        return calls, [json.loads(line) for line in out.getvalue().splitlines() if line.startswith("{")]

    def test_it_starts_the_translation_server_says_where_it_listens_and_leaves_with_its_parent(self):
        calls, lines = self.run_warm("proc")
        self.assertEqual([e["kind"] for e in lines], ["listening"])
        self.assertGreater(lines[0]["port"], 0)
        self.assertEqual(calls, ["ensure", ("end", "proc")])

    def test_a_translation_server_that_was_already_there_is_left_alone(self):
        self.assertEqual(self.run_warm(None)[0], ["ensure"])


class EndTest(unittest.TestCase):
    def test_it_terminates_the_process_and_forgets_its_pid(self):
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            pid = os.path.join(d, "x.pid")
            open(pid, "w").close()
            proc = mock.Mock()
            with mock.patch.object(mt_server, "pid_file", lambda port=0: pid):
                mt_server.end(proc)
            proc.terminate.assert_called_once()
            self.assertFalse(os.path.exists(pid))


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: 跑，确认失败**

Run: `$PY -m unittest tests.test_serve_warm -v 2>&1 | tail -6`
Expected: ERROR：`module 'dragoman.mt_server' has no attribute 'end'`

- [ ] **Step 3: 实现**

`src/dragoman/mt_server.py`，在 `stop` 后面加：

```python
def end(proc, port=MT_PORT):
    """End a server `ensure` started (its return value), and drop its pid record."""
    proc.terminate()
    if os.path.exists(pid_file(port)):
        os.remove(pid_file(port))
```

`src/dragoman/ws_server.py`：确认文件顶部有 `import json`、`import sys`、`import threading`，没有的加上；加 `from dragoman import mt_server`（它只 import `config` 和 `i18n`，不会带进 mlx）。

`serve` 的签名加 `warm=False`，并把里面的 `main()` 换成：

```python
    async def main():
        async with websockets.serve(handler, host, port, max_size=None) as server:
            bound = server.sockets[0].getsockname()[1]   # port 0: whatever the system gave
            print(f">>> ws://{host}:{bound}  direction={direction} layout={layout}"
                  + t("（?direction=&layout= 可覆盖）", " (?direction=&layout= override them)"), flush=True)
            started = None
            if warm:
                # for a front end that owns this process: load the translation model now (~20 s)
                # and not at the first session, say where to connect, and leave nothing behind
                # when the front end goes away - also when it crashed (its end of stdin closes)
                started = await asyncio.to_thread(mt_server.ensure, log=lambda *a: None)
                print(json.dumps({"kind": "listening", "port": bound}), flush=True)
                loop = asyncio.get_running_loop()

                def leave():
                    raise SystemExit(0)   # from a loop callback: the way SIGTERM ends this process

                def watch():
                    sys.stdin.buffer.read()
                    loop.call_soon_threadsafe(leave)

                # a daemon thread, not to_thread: an executor thread blocked in read() is joined
                # at exit and would keep a SIGTERMed process alive
                threading.Thread(target=watch, daemon=True).start()
            try:
                await asyncio.Future()
            finally:   # stdin closed, SIGTERM, Ctrl-C: only a server this process started
                if started:
                    mt_server.end(started)
```

（最后的 `asyncio.run(main())` 不动。）

两点说明：
- 只停自己拉起的翻译 server。端口上本来就有一个时（`ensure` 返回 `None`）不动它；App 上次崩溃留下的那个由 App 启动时用 `dragoman stop` 清。
- 退出走的是和 SIGTERM 一样的路：`SystemExit` 从事件循环里抛出，`asyncio.run` 取消所有任务（包括正在进行的同传会话），Python 退出时带走识别和 TTS 子进程。App 必须给 `serve --warm` 的标准输入接一根管道；接 `/dev/null` 的话它一就绪就退出。

- [ ] **Step 4: 实现 `cli.py`**

`cmd_serve` 里的调用加一个参数：

```python
    serve(args.host, args.port, args.direction, args.layout, args.clone_audio, args.clone_text, args.glossary,
          args.voices, args.clone_lang, warm=args.warm)
```

`build_parser` 里 `serve` 子命令加：

```python
    s.add_argument("--warm", action="store_true",
                   help=t("给图形界面用：启动时就加载翻译模型，就绪后输出一行 {\"kind\": \"listening\", \"port\": N}，标准输入关闭时退出并停掉翻译 server",
                          "for a front end: load the translation model at once, print {\"kind\": \"listening\", \"port\": N} when "
                          "ready, and exit, stopping the translation server, when standard input closes"))
```

`--port` 的定义不用改：`type=int` 已经接受 0。

- [ ] **Step 5: 跑测试**

Run: `$PY -m unittest tests.test_serve_warm tests.test_i18n tests.test_no_mlx_in_parent -v 2>&1 | tail -3`
Expected: `OK`

- [ ] **Step 6: 真跑一次**（会在 8190 端口再加载一份 18 GB 的翻译模型，约 20 秒；先确认没有基准在跑）

Run:
```bash
(sleep 60) | DRAGOMAN_MT_PORT=8190 $PY -m dragoman serve --warm --port 0 2>&1 | grep -v "Creating a resampler" &
sleep 45; cat /tmp/dragoman-mt-8190.pid; echo; pgrep -f "llama-server.*--port 8190" | wc -l
sleep 25; pgrep -f "llama-server.*--port 8190" | wc -l; ls /tmp/dragoman-mt-8190.pid 2>/dev/null; pgrep -f "dragoman serve --warm" | wc -l
```
Expected: 输出里有一行 `{"kind": "listening", "port": <非零>}`；第一次计数 `1`；`sleep 60` 结束（标准输入关闭）后第二次计数 `0`，PID 文件没了，`serve` 进程数 `0`；8090 上原有的 server（如果有）没被动。

再跑一次，这次在 `listening` 之后用一个客户端连上并开始推音频（Task 6 Step 4 的 `push.py` 那样的客户端，或 `docs/MANUAL.md` §3 的协议手写 20 行），让标准输入在会话进行中关闭。
Expected: `serve` 在几秒内退出，没有留下 `dragoman` 的子进程（`pgrep -fl "dragoman|asr_worker|tts_worker"` 无输出）。如果它挂住不退，停下来报告：这是审阅时指出、没有实际验证过的风险。

- [ ] **Step 7: 全部单测，提交**

Run: `$PY -m unittest discover -s tests 2>&1 | tail -3`
Expected: `OK`

```bash
git add src/dragoman/mt_server.py src/dragoman/ws_server.py src/dragoman/cli.py tests/test_serve_warm.py
git commit -m "serve --warm: for a front end that owns the process

Loads the translation model at start instead of at the first session
(~20 s), prints the port it bound (so --port 0 works and 8765 stays with the
command line and the extension), and exits when standard input closes,
stopping the translation server: a front end that crashed leaves no 18 GB
process behind.

Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"
```

### Task 5: 文档

**Files:**
- Modify: `docs/MANUAL.md`（§3 `dragoman serve` 的表格后；§0 或命令表里 `setup` / `check` 的说明）
- Modify: `docs/DEVELOPMENT.md`、`docs/MANUAL.md`（排障表里各有一行提到 `/tmp/dragoman-mt.log`）

- [ ] **Step 1: `docs/MANUAL.md` §3**，在"已实测：客户端按实时速度推一段 wav…"那一段后面加：

```markdown
给图形界面用的三个参数（命令行里一般用不到）：

- `dragoman serve --warm --port 0`：启动时就加载翻译模型；就绪后在标准输出打一行 `{"kind": "listening", "port": N}`（N 是系统分配的端口）；标准输入关闭时退出，并停掉它自己拉起的翻译 server（本来就在跑的不动）。
- `dragoman setup --json`：进度按行输出 JSON：`plan`、`progress`（每个文件至多每 0.5 秒一条）、`retry`、`unpack`，最后是 `done` 或 `failed`。
- `dragoman check --json`：每一项带 `needs`（`live` / `file` / `optional`），外加 `live_ready`。

翻译 server 用 `DRAGOMAN_MT_PORT` 换端口后，它的 PID 和日志文件是 `/tmp/dragoman-mt-<端口>.pid` / `.log`；`dragoman stop` 只停当前端口上的那个。
```

- [ ] **Step 2: 排障表**。`grep -n "dragoman-mt.log" docs/DEVELOPMENT.md docs/MANUAL.md` 找到的每一处（现在各一处），在"看 `/tmp/dragoman-mt.log`"后面补一句"（换了端口则是 `/tmp/dragoman-mt-<端口>.log`）"。

- [ ] **Step 3: 提交**

```bash
git add docs/MANUAL.md docs/DEVELOPMENT.md
git commit -m "docs: the three switches a graphical front end drives the engine with

Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"
```

---

## Part B：原型

原型只回答规格"开工前的原型"里的问题，代码不进仓库。**这一部分不写完整代码**：它是探索，每个任务给出要回答的问题、做法、用到的接口和判定标准；结果（包括失败）写进 `docs/working-notes/mac-app.md`。

任何一条的结论和规格的假设不符：停下来，把结果告诉用户，改规格，不要绕过去。

### Task 6: 用 `uv` 在空目录里把引擎装起来（规格的原型第 4、5 条）

**会下载东西，开工前要用户同意**：Python 3.12 独立构建（约 20 MB，来自 GitHub 的 python-build-standalone）和 `pyproject.toml` 里钉死的依赖（来自 PyPI，估计 1 GB 上下，实际大小装完后报告）。全部落在草稿目录里。模型不重下，复用本机已有的。

- [ ] **Step 1: 做出 Release 要放的三个文件**

```bash
P=/private/tmp/claude-501/s/928362319933/scratchpad/proto; mkdir -p $P/release
cd /Users/yisiliu/Workspace/gcc/dragoman
uv build --wheel --out-dir $P/release
uv pip compile pyproject.toml --generate-hashes --python-version 3.12 --python-platform aarch64-apple-darwin -o $P/release/requirements.lock
unzip -l $P/release/dragoman-0.1.0-py3-none-any.whl | grep -c "assets/voices/"
```
Expected: wheel 生成；锁文件每个包都有 `--hash=sha256:`；最后一条的计数等于 `ls src/dragoman/assets/voices | wc -l`。

- [ ] **Step 2: 在只有系统自带路径的环境里安装**

```bash
E=$P/engine; mkdir -p $E
ENVV=(HOME=$P/home PATH=/usr/bin:/bin UV_PYTHON_INSTALL_DIR=$E/python UV_CACHE_DIR=$E/cache)
env -i $ENVV ~/.local/bin/uv venv --python 3.12 $E/venv
env -i $ENVV VIRTUAL_ENV=$E/venv ~/.local/bin/uv pip install --require-hashes -r $P/release/requirements.lock
env -i $ENVV VIRTUAL_ENV=$E/venv ~/.local/bin/uv pip install --no-deps $P/release/dragoman-0.1.0-py3-none-any.whl
du -sh $E
```
Expected: 三条都成功，没有任何编译步骤（日志里不出现 `Building`）。出现编译就记下是哪个包：干净的 Mac 上没有编译器，这会是硬伤。

- [ ] **Step 3: 装出来的引擎能自检、能起 `serve`**

```bash
M=/Users/yisiliu/Workspace/models/dragoman
env -i HOME=$P/home PATH=/usr/bin:/bin DRAGOMAN_MODELS=$M DRAGOMAN_MT_PORT=8190 $E/venv/bin/python -m dragoman check --json
(sleep 60) | env -i HOME=$P/home PATH=/usr/bin:/bin DRAGOMAN_MODELS=$M DRAGOMAN_MT_PORT=8190 $E/venv/bin/python -m dragoman serve --warm --port 0
codesign -dv $M/tools/llama-b11064/llama-server 2>&1 | head -3
```
Expected: `live_ready` 为 true；`serve` 打出 `listening` 行，60 秒后自己退出；`codesign` 的输出说明 llama-server 有没有签名、是哪种。

- [ ] **Step 4: 用装出来的引擎推一段 wav，确认真的能同传**

写一个 30 行以内的 Python 客户端（放在 `$P/push.py`，用 `$E/venv/bin/python` 跑）：连上 `serve`（`?direction=en&layout=mono&voices=pool`），等 `ready`，按实时速度推 `bench/fixtures/en_declaration.wav` 的前 30 秒，发 `EOS`，统计收到的 `interp` 事件数和音频总时长。
Expected: `interp` 事件 > 0，音频总时长 > 5 秒。

- [ ] **Step 5: 记录**

在 `docs/working-notes/mac-app.md` 写下：每一步的命令、结果、装出来的目录大小、下载量、llama-server 的签名情况。**注明这台机器不是干净的**（装了命令行工具，`/usr/bin` 里有 `git`、`clang` 等）：`env -i` 加精简的 `PATH` 排除了 Homebrew 和 conda，排除不了命令行工具。

- [ ] **Step 6: 提交笔记**

```bash
git add docs/working-notes/mac-app.md
git commit -m "notes: the engine installs with uv into an empty folder and interprets (prototype)

Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"
```

### Task 7: Swift 采音和播放的两段延迟（规格的原型第 2 条）

**Files:** `$P/audioproto/`（SwiftPM 可执行包，`swift build` 就能编，不需要 Xcode）

- [ ] **Step 1: 建包**。`Package.swift`：一个 `executableTarget`，平台 `.macOS(.v14)`。源码一个文件。

- [ ] **Step 2: 输入段**。`AVAudioEngine` 的 `inputNode.installTap(onBus:bufferSize:format:)`，缓冲取能拿到的最小值；用 `AVAudioConverter` 转成 16 kHz 单声道 int16；用 `URLSessionWebSocketTask` 发给 Task 6 起的 `serve`。对每个缓冲记录"`AVAudioTime.hostTime`（采到的时刻）→ `send` 的完成回调（发出的时刻）"的差，用 `mach_absolute_time` 同一个时钟。
   - 这一步会弹麦克风权限窗口。**权限窗口由用户点，不要代点。** 命令行程序的权限算在终端头上，所以这一步只量延迟；App 的权限行为在 Task 8 看。

- [ ] **Step 3: 输出段**。收到的 24 kHz int16 帧转成 `AVAudioPCMBuffer`，`AVAudioPlayerNode.scheduleBuffer`。对每一帧记录"收到的时刻 → 它将被播放的时刻"（`playerNode.lastRenderTime` 换算出的当前播放位置 + 已排队未播的时长）。**`engine.mainMixerNode.outputVolume = 0`，不出声。**

- [ ] **Step 4: 跑 60 秒**（用户对着麦克风说话，或放着不管，输入段的数字不依赖说了什么；输出段需要有译音，所以要有人说英文，或把 Step 2 的麦克风换成按实时速度读 `bench/fixtures/en_declaration.wav` 的模式再跑一次）。打印两段各自的中位数、p95、最大值，和样本数。

- [ ] **Step 5: 判定并记录**

| 段 | 门 |
|---|---|
| 输入 | p95 ≤ 100 ms |
| 输出 | p95 ≤ 150 ms |

写进 `docs/working-notes/mac-app.md`：数字、样本数、缓冲大小、机器状态（插电、桌面在用）。不过门就写明差多少、瓶颈在哪一步，停下来报告。

### Task 8: 未签名 App 的权限，和"戴没戴耳机"（规格的原型第 1、3 条）

这一条大部分要用户动手，Claude 准备好东西和说明。

- [ ] **Step 1: 把 Task 7 的程序包成一个 .app**。手工建 `Proto.app/Contents/{MacOS,Info.plist}`；`Info.plist` 里有 `CFBundleIdentifier`、`CFBundleExecutable`、`NSMicrophoneUsageDescription`；`codesign -s - --force Proto.app`。给它加一个最小的窗口（一个 `NSWindow`、一行状态文字），否则没有界面的程序弹不出权限窗口。

- [ ] **Step 2: 请用户做**（给出逐步说明）：
  1. 双击 `Proto.app`，看到麦克风权限窗口，点允许。记录：窗口是否出现、系统设置里显示的名字。
  2. 退出再开：是否还要授权。
  3. Claude 改一行代码重新构建、重新 ad-hoc 签名后，用户再开：是否要重新授权。
  4. 把 `Proto.app` 压成 zip，用浏览器从本机下载一次（带上隔离标记），解压后双击：记录系统拦截的原话，以及"系统设置 → 隐私与安全性"里放行的步骤数。

- [ ] **Step 3: 输出设备**。程序里加一个按钮或启动参数，打印默认输出设备的 `kAudioDevicePropertyTransportType` 和 `kAudioDevicePropertyDataSource`（四字符码），并监听默认输出设备变化。请用户依次用：内置扬声器、3.5 mm 耳机、蓝牙耳机、（有的话）外接显示器或 USB 声卡，每种记一行。

- [ ] **Step 4: 写结论**。在 `docs/working-notes/mac-app.md` 写一张表（设备 → 两个属性的值 → 能否判定为"外放"），和权限的三个答案。据此在规格里把"（转述）""原型里确认"的地方改成实测结论；判断不了耳机的情况就按规格的退路（开始前问一句）改定。

- [ ] **Step 5: 提交**

```bash
git add docs/working-notes/mac-app.md docs/superpowers/specs/2026-12-18-mac-app-block1-design.md
git commit -m "notes: prototype results for the Mac app (permissions, audio path delay, output device)

Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"
```

### Task 9: 收尾

- [ ] 全部单测：`$PY -m unittest discover -s tests 2>&1 | tail -3` → `OK`；`node --test extension/test/pcm.test.js` → 全过。
- [ ] `git status` 干净；8190 端口上没有留下的 llama-server（`pgrep -f "llama-server.*--port 8190"` 无输出）。
- [ ] 把原型的五个答案汇报给用户，说明规格哪些地方因此改了；App 本体的实施计划据此另写。
