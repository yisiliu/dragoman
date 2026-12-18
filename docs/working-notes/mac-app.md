# Mac App：原型笔记

规格：`docs/superpowers/specs/2026-12-18-mac-app-block1-design.md`。计划：`docs/superpowers/plans/2026-12-18-mac-app-engine-and-prototype.md`。原型代码在草稿目录，不进仓库。

## 1. 用 uv 在空目录里装引擎（2026-12-18，单次）

**结论：走得通。** 没有编译步骤；装出来的引擎自检通过、能同传。

做法：`uv 0.6.3`（本机已装的那个，不是随 App 打包的）；环境用 `env -i` 清空，只留 `HOME=<空目录> PATH=/usr/bin:/bin UV_PYTHON_INSTALL_DIR UV_CACHE_DIR`。

| 步骤 | 结果 |
|---|---|
| `uv build --wheel` | `dragoman-0.1.0-py3-none-any.whl`，6.6 MB，25 个音色文件都在里面 |
| `uv pip compile pyproject.toml --generate-hashes --python-version 3.12` | 50 个包，全部带哈希 |
| `uv venv --python 3.12` | uv 自己下了 CPython 3.12.9（47 MB） |
| `uv pip install --require-hashes -r requirements.lock` | 成功，日志里没有任何 `Building`（全是现成的 wheel） |
| `uv pip install --no-deps <wheel>` | 成功 |
| 大小 | venv 523 MB + Python 47 MB = 570 MB；uv 缓存另占 555 MB（装完可以删） |
| `python -m dragoman check --json` | `live_ready: true`；没过的只有 `ffmpeg`、`ffprobe`（`needs: file`），正是精简 PATH 下应有的样子 |
| `serve --warm --port 0`（翻译端口 8190） | 4 秒内打出 `listening`（模型在系统缓存里；冷启动没量） |
| 推 `fixtures/en_declaration.wav` 前 30 秒 | `ready` 2.7 秒；9 段译文、2 个 final、0 个错误、33.8 秒译音 |
| 管道关闭后 | 退出码 0，8190 上没有留下进程 |

顺带发现：

- **锁文件不能按 `--python-platform aarch64-apple-darwin` 生成**：那个目标是 macOS 12，而 `mlx 0.32.5` 只有 macOS 14 及以上的 wheel。按本机平台生成就行。这也说明 App 的最低系统版本不可能低于 14。
- **llama-server 自带 ad-hoc 签名**（`flags=0x20002(adhoc,linker-signed)`），本机这份没有隔离标记，直接能跑。规格里"不能跑就补签"的退路这次没用上。
- `uv build` 在仓库里留下了 `build/` 目录（已在 `.gitignore` 里）。

**这次没验证的：**

- **机器不干净。** 这台机器装了命令行工具，`/usr/bin` 里有 `git`、`clang`；`env -i` 排除了 Homebrew 和 conda，排除不了它们。没有编译步骤这一点降低了风险，但"什么都没装的 Mac"仍然没试过。
- 模型是复用本机已有的，`setup --json` 的真实下载没跑。
- 用的是本机的 `uv 0.6.3`，不是将来随 App 打包的版本。
- 镜像开关（`UV_DEFAULT_INDEX`、`UV_PYTHON_INSTALL_MIRROR`、`HF_ENDPOINT`）没试。

## 2. Swift 音频路径加多少延迟（2026-12-18）

做法：一个单文件 Swift 程序连 `serve --warm`（翻译端口 8190），收到的 24 kHz 译音帧用 `AVAudioPlayerNode.scheduleBuffer` 排进播放队列，混音器音量 0（不出声）。对每一帧记录"收到时，队列里还有多少没播的"，也就是这一帧要等多久才开始播。

**输出段（单次，60 秒，`fixtures/en_declaration.wav` 按实时速度推入，电池供电，桌面在用）：**

| | 结果 | 门 |
|---|---|---|
| 帧数 | 638（15 段译文） | |
| 中位 | 62.7 ms | |
| p95 | 66.7 ms | ≤ 150 ms，**过** |
| 最大 | 68.0 ms | |
| 队列播空的次数 | 0 | |

另加设备自身的 `presentationLatency` 1.5 ms（内置输出，48 kHz）。蓝牙耳机的设备延迟会大得多，但那是耳机的，`dragoman live` 也一样要付。

**输入段：还没量。** 要麦克风权限，得用户在终端里跑。

构建环境的坑：

- 这台机器的命令行工具是坏的：`/Library/Developer/CommandLineTools/usr/include/swift/` 里留着一个 2023 年的 `module.modulemap`，和新的 `bridging.modulemap` 重复定义了 `SwiftBridging`，`swiftc` 和 `swift build` 一 import Foundation 就失败。原型用一个 VFS overlay 把旧文件遮掉才编过（`-vfsoverlay` 加 `-Xcc -ivfsoverlay`），没有动系统文件。**写 App 本体需要 Xcode**，或者修好命令行工具（删掉那个旧文件，要 sudo）。
