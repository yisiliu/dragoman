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

## 3. 原型到此为止（2026-12-18，Claude 的判断，用户说"你来帮我判断"）

剩下三项没做（麦克风输入段延迟、ad-hoc App 的授权、耳机识别），都挪到 App 本体的验收里，用真的 App 做一次。理由：

- 原型要回答的是"哪条不成立就得改骨架"。能改骨架的两条（引擎能不能在空目录里装起来、Swift 播放路径会不会拖慢）已经有答案，都成立。
- 授权：规格已经按最坏情况写了（每次更新 App 都要重新授权）。实测只可能比这好，不会让设计变。
- 耳机识别：规格已经有退路（识别不了就在开始前问一句）。先按"能识别就拦，识别不了就问"实现。
- 输入段延迟：瓶颈是系统给的采音缓冲（通常约 100 ms），换不换成 App 都一样；要量也该在真的 App 里量。

这三项都需要用户在场，原型和真的 App 各做一遍是重复劳动。

## 4. 改成 web app 之后的验证（2026-12-19）

用户改定为 web app（规格 `docs/superpowers/specs/2026-12-19-web-app-block1-design.md`）。§2 的 Swift 数字不再有用；§1 的安装结论照旧。

### 本机生成的脚本应用包

`Test.app/Contents/MacOS/Test` 是一个 shell 脚本，加一个 `Info.plist`，没有签名。macOS 26.3，各一次：

- 没有隔离标记；`open` 直接执行脚本，没有任何系统提示。（`spctl -a` 说 rejected，但它只在有隔离标记时才被问到。）
- 脚本里 `nohup … &` 起的子进程在脚本退出后还活着。
- **第一次 `open` 脚本被执行了两遍**（同一秒两行记录），第二次 `open` 一遍。启动脚本要加锁。

### 浏览器里取麦克风、采音、播放

临时页面由 `python -m http.server` 在 `http://127.0.0.1:8780` 提供，用扩展的 `pcm.js` 和两个 worklet（加了计量的副本），连 `serve --warm`。无头 Chrome 160，临时配置目录，假麦克风播放 `fixtures/en_declaration.wav`（转成 48 kHz 立体声 16 位），自动同意授权，静音。电池供电，桌面在用。

| 问题 | 结果 |
|---|---|
| 是安全来源吗 | `isSecureContext` 为 true，`getUserMedia` 成功，两个 `AudioWorklet` 都在跑 |
| 识别出来的原文 | 60 秒 4 个 final，和 Python 客户端直推同一段的 4 个 final 逐句对得上（浏览器那边少了开头 2.6 秒：模型加载完之前的音频按协议被丢掉，假麦克风停不下来） |
| 译文段数 | 18（Python 直推 15） |
| 输入：一块音频采满 → 交给 WebSocket | 测不出来：主线程的时钟分辨率是 8 ms，605 块全部读数为 0。也就是不到 8 ms。块长 100 ms，和 `dragoman live` 的采音块一样长 |
| 输出：一帧译音到达时前面还排着多少 | 中位 97 ms、p95 100 ms、最大 103 ms（605 帧）。这是播放 worklet 有意留的缓冲；`dragoman live` 的播放块也是 100 ms |

结论：浏览器这条路不比命令行多出可见的延迟，原定的门（输入 ≤ 100 ms、输出 ≤ 150 ms）都过。

没解释清楚的一件事：换成可读的录音后的第一次 60 秒运行只出了 5 段译文（4 个 final），紧接着同样参数的一次是 18 段。那次没有记录原文，无从比较。实现端到端测试时要连跑几次看这是不是偶发。

没验证的：

- 真的授权弹窗和"授权是否被记住"：用的是自动同意的测试开关，要真人在自己的 Chrome 里点一次。
- 真麦克风（假麦克风没有系统的输入处理链）。
- Safari、Edge。

踩过的坑（写端到端测试时用得上）：

- 假麦克风的文件必须是 Chrome 能读的 wav，而且音频进程的沙箱读不到 `/private/tmp` 下的文件，表现为送进去的全是静音、日志里一行 `Failed to read … as input to the fake device`。测试实例要加 `--disable-features=AudioServiceSandbox`，或者把文件放到沙箱读得到的地方。
- 无头 Chrome 的 `console.log` 用 `--enable-logging=stderr` 才看得到。

## 5. 网页界面第 1 块：实现时的发现（2026-12-19）

数字在 `docs/TECH-STACK.md` 的"2026-12-19：网页界面"。这里记过程里绕的路。

- **端到端第一次跑：第 1 轮过，第 2、3 轮页面没有回报。** 原因在服务端：页面"停止"是 `CANCEL` 加断开，`session` 把它当 `EOS` 去排空，没人读，永远等。先写了复现它的测试（真 socket、假的解释器，挂到超时），再修。
- **修完再跑：三轮都是 0 句，`microphone: 0 chunks`。** 以为是页面的问题，先后加了 `resume()` 和"留住节点引用防垃圾回收"，都没用，已撤掉（没有证据的修复不留）。真正的原因是用一句话就能查出来的：早上能通的原型页也不通了，页面的 `AudioContext.currentTime` 停在 0.016 不走，浏览器外用 sounddevice 开输入/输出流 2 秒也是 0 帧——电脑 09:09 空闲休眠后处在 DarkWake，macOS 不跑音频。`caffeinate -u` 唤醒后恢复（2 秒 96256 帧），`caffeinate -d` 下三轮全过。教训：换了三处代码之前，应该先重跑一个已知能通的东西。
- 原型阶段那次"只出 5 段译文"的运行没有再出现（今天 3/3 都是 17 段），原因仍不知道。
- 空闲退出原先是在自己的任务里 `raise SystemExit`，日志里留一段 `Task exception was never retrieved` 的堆栈；改成和 quit 一样从事件循环里退出。
- `env -i PATH=/usr/bin:/bin` 下没有 `sysctl`（在 `/usr/sbin`）：安装脚本里写了全路径。
- 重跑安装时今天解析出的锁文件和昨天差三个包（filelock、regex、typer 各升了一个小版本）：锁文件是发布时定的，不是安装时。

## 待办：音频输入的预处理（用户 2026-12-19 提出）

用户原话："然后考虑对我们的音频输入要不要做一些 preprocessing，比如说 VAD/降噪/等等。" 排在 web app 第 1 块之后。第一轮测量做了（`bench/prebench.py`，数字在 `docs/TECH-STACK.md` §2026-12-19 音量、噪声、混响）：电平只在 −65 dBFS 以下伤英文；稳态噪声 10 dB 信噪比以下、混响 0.8 s 以上、任何背景人声才有明显代价；VAD 在背景人声下收不了句。第一遍把噪声按整条流的平均功率加，英文全是 60–80% 的假数字——FLEURS 英文句子电平分两堆，差 35 dB，轻的被直接埋掉；改成每句先拉齐。第二轮（用户同意下载 GTCRN、浏览器对比要短）：GTCRN 在每个条件上都让识别更差，不采用；Chrome 的自动增益把 −65 dBFS 的英文从 35.5% 救回 16.3%，降噪没量出帮助。剩下一个候选：页面打开 `autoGainControl`，等真麦克风验证。用户同意预处理排在第 2 块（文件翻译）之后。要回答的是"哪一种预处理在哪种输入上让识别变好或变差"，按先量后改做，不凭感觉加。

## 第 2 块（文件翻译）进度（2026-12-20 起）

设计：`docs/superpowers/specs/2026-12-20-web-app-block2-design.md`（用户同意三项决定；两份审阅合并后的定稿）。`av==19.1.0` 已装进 asr-cn（用户同意）。

任务顺序（做完一项在这里打勾）：

- [x] 1. `media.py`（decode / stretch / write_m4a）+ 单测；`offline*.py` 不再调 ffmpeg；`check` 去 ffmpeg、加 av 和 `file_ready`；`pyproject` 加 av、版本 0.2.0
- [x] 2. 任务模式（落地为 `python -m dragoman.filejob <dir>`）：进度回调、检查点（sentences / translations）、输出（两个 m4a、两个 srt、meta.json 最后写）、错误代码、stdin EOF 退出、不自己起翻译 server、单句合成失败留空
- [x] 3.（57 分钟和 trim_head 没量，见 TECH-STACK 2026-12-20）量：75 s / 10 min / 60 min 的用时和内存；不停顿或带音乐的录音；`trim_head` 开关
- [x] 4. `jobs.py` + `webapp.py`：占用标记、`/file` 上传、`GET /files/…`、子进程管理（caffeinate、finally 清理）、快照、空闲退出
- [x] 5. 页面：实时 / 文件切换、文件页五种样子、播放器、`app-logic.js` + JS 单测
- [x] 6. `bench/file_e2e.py`（--restart PASS）；wheel 0.2.0 + 锁文件已打并用安装脚本装过（scratchpad/release3，未发布）；文档（已改）；`install.sh`（已改）；重打 wheel 和锁文件并用安装脚本装一遍
- [ ] 7. 带译音的视频文件（可砍）
- [x] 8.（审阅 + 修完；发布等用户）独立审阅、修、向用户报告（发布要用户点头）
