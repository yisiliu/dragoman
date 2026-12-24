# 广播的声音走 WebRTC

2026-12-24。状态：**已实现**。下面"做什么"是审阅前的稿；两份审阅（一份对着稿子和 aiortc 源码挑错并跑了实验，一份没看稿子、从代码独立推导）改掉的地方列在最后一节，以那一节和代码为准。前情：`2026-12-22-web-app-block3-4-design.md`（页面里的广播：`room.py` 的听众口）。用户已同意：加 aiortc 依赖、加保活、保留 WebSocket 当退路、缓冲调大、听众页去掉"保持亮屏"。

## 为什么

听众页现在收的是 8 位 mu-law（24 kHz，每 100 ms 一帧），经 WebSocket，由页面脚本一帧一帧排进 Web Audio。

原型量到的（`scratchpad/rtc/`，插电，每格单次；两台真机在用户家的 Wi-Fi 上）：

| | Pixel 10 Pro / Chrome 159 | iPhone / Safari |
|---|---|---|
| 现在的做法，锁屏 | 5 s 后连接被掐 | 没测 |
| WebRTC，锁屏 | 5 s 后收不到包 | 没测 |
| 现在的做法 + 保活，锁屏 | 能响（只锁了 12 s） | **断**（`AudioContext` 变成 `interrupted`） |
| WebRTC + 保活，锁屏 | 能响（143 s，收到 98% 的包，约 3.5 s 是补偿出来的） | **能响**（用户听到的；锁屏时脚本停了，没有数字） |

- **保活** = 循环播放一段 10 s 的静音 WAV（`<audio loop>`，blob 地址）+ `mediaSession` 标题。
- iPhone 上只有 WebRTC 能在锁屏后继续：推断是因为现在的做法要靠脚本排声音，WebRTC 由系统解码播放。
- 带宽：Opus 约 23 kbit/s，现在约 190 kbit/s。
- 亮屏时 WebRTC 在 Pixel 上比现在的做法卡（24 s 里 5 s 有补偿；包到得不匀，默认缓冲 36 ms 吸收不了，现在的做法有 250 ms 缓冲）。
- aiortc 默认每个听众各编一次码：200 人 4.1 核、听众只收到一半。**只编一次、同一份包发给所有人：200 人 0.33 核、不丢**（听众是本机模拟的）。
- aiortc 默认问 `stun.l.google.com`：连上要 6 s，而且是往外发的请求。不配任何 ICE 服务器：1.4 s。

## 做什么

### 服务端：`src/dragoman/rtc.py`（新）+ `room.py`

1. **一个泵，20 ms 一拍，两个频道。** `Room._play` 从每 100 ms 读一次改成每 20 ms 读一次：
   - 译音：`li.read(480)`（24 kHz）。
   - 原声：主持人页面送来的 16 kHz 块先进一个环形缓冲（上限 0.5 s，超了丢最旧的），每拍取 320 个采样，不够补零。
   - 每个频道一个 libopus 编码器（PyAV，`application=voip`，24 kbit/s，20 ms 帧；Opus 直接吃 24 kHz / 16 kHz，不用重采样）。包的时间戳自己写：第 n 拍 = `n*960`（1/48000），两个频道对齐，切频道时时间戳连续。
   - **静音也发**（Opus 把静音编得很小）：流不断，抖动缓冲不用重新收敛，ICE 的保活也不靠它。
   - 攒够 5 拍照旧交给 `Hub.pcm`（mu-law，100 ms），退路不变。
2. **每个听众一个 `RTCPeerConnection`**，轨道是个只出 `av.Packet` 的 `MediaStreamTrack`（aiortc 的发送端对 Packet 只打包不编码）。每人一个 10 包的队列，满了丢最旧的。
3. `RTCConfiguration(iceServers=[])`：不联系任何外部服务器；单测守着。应答的 SDP 里只留绑定的那个局域网地址的候选（别的网卡的地址不告诉听众；没有匹配的就全留）。
4. **信令走现有的 `/listen` WebSocket**（已经过了口令和 Origin 检查）：
   - `hello` 里多一项 `"rtc": true`（aiortc 装着时）。
   - 页面发 `{"rtc": {"sdp","type"}}` → 服务端回 `{"kind":"rtc","id","sdp","type"}`，这个听众的 mu-law 频道改成 `none`（字幕照发）。
   - 页面发 `{"rtc": null}`：放弃，关掉这条连接，mu-law 恢复。
   - `{"ch": …}`：有 WebRTC 连接时改的是它的频道。
   - WebSocket 断了**不关** WebRTC 连接（锁屏的手机会断 WebSocket）；它在自己的状态变成 failed / closed 时、或广播结束时才关。页面重连时带 `&pc=<id>` 认领。
   - `max_size` 从 4096 提到 16384（一份 offer 约 2–3 KB）。
   - 上限：WebRTC 连接数同样 200。听众数 = WebSocket 听众 + 没有 WebSocket 的 WebRTC 连接。
5. aiortc 在 `Room.open` 里才 import；装不上（旧安装）时 `hello` 不带 `rtc`，一切照旧。

### 听众页：`web/listen.html`

`dragoman broadcast` 命令行也用这一页；它的 `hello` 没有 `rtc`，所以对它行为不变（除了保活和文案）。

1. 点"开始收听"时（用户手势里）：
   - 起保活（静音 WAV 循环 + `mediaSession`）。
   - `hello.rtc` 且浏览器有 `RTCPeerConnection`：建连接（`recvonly` 音频），等候选收齐（最多 1 s），经 WebSocket 发 offer；`ontrack` 把流挂到一个 `<audio>` 上播放。
   - `receiver.jitterBufferTarget = 250`（有这个属性的浏览器）。
   - 发出 offer 后 3 s 内没连上，或之后变成 failed：关掉，发 `{"rtc": null}`，用 mu-law。下次 WebSocket 重连时再试一次。
2. 电平表：WebRTC 时从 `createMediaStreamSource(stream)` 接到分析器，不接输出。
3. 文案：去掉"锁屏后声音可能中断，收听时请保持屏幕常亮"。

### 不做

- `dragoman broadcast` 命令行的服务端不加 WebRTC（没人要求；它的听众页会得到保活）。
- 不做 TURN / 跨网段。
- 不做每个听众的码率自适应。

## 怎么验

- 单测：编码器（时间戳每包 +960，两个频道）；SDP 候选过滤；`iceServers` 为空；信令的各条消息；**一个 aiortc 客户端在进程里连上 `Room`，收到有能量的声音**；WebSocket 断开后连接还在、能认领；切频道；放弃后 mu-law 恢复。
- `bench/cast_e2e.py`：加一个 aiortc 听众；加一个无头 Chrome 打开真听众页，点开始，读 `getStats`（收到的包、能量）。
- `bench/rtc_scale.py`（新）：10 / 50 / 100 / 200 个 aiortc 听众连真的 `Room`（假的同传器），量服务进程的 CPU、事件循环最坏延迟、每个听众收到的帧数。
- 用户：两台手机连真广播，亮屏、锁屏、切到别的 App。

## 已知的风险

- aioice 在每块网卡上都开 UDP 端口（不只绑定的那个地址）。能在上面建立连接的只有拿到 SDP 的人（要口令），但端口是开着的。
- 锁屏后 iPhone 上 WebSocket 是否还活着不知道：字幕可能停，声音不受影响。
- 亮屏时的卡顿靠 `jitterBufferTarget` 解决，Safari 是否支持不知道；不支持时退回浏览器自己的自适应缓冲。
- 20 ms 一拍的泵跑在事件循环上；200 人时循环最坏卡过 65 ms（原型），之后补发。

## 审阅之后改了什么

两份审阅都读了 aiortc / aioice 的源码；标"审阅实验"的是审阅者在回环上跑出来的，我没有重跑，但每条都有对应的单测或端到端检查。

- **只发不收**（审阅实验：`addTrack` 建的是 sendrecv，带视频和数据通道的 offer 会让本机起解码线程、建 SCTP）。改成 `addTransceiver(track, direction="sendonly")`；offer 必须恰好一个 `m=audio`，否则拒绝。
- **只用 Opus**（审阅实验：只带 PCMU 的 offer 能连上，听众听到的是噪声）。`setCodecPreferences([opus])`，offer 里没有 Opus 就拒绝。
- **不采纳听众的候选**：offer 里的 `a=candidate` 全部丢掉。否则本机会向听众写的任意地址发 STUN，还会为 `.local` 名字开 mDNS。听众的连通性检查打到我们应答里的那一个地址，本机由此知道它在哪。无头 Chrome 上 0.3 s 连上；**iPhone / Pixel 上还没试**。
- **只绑一个地址**：不再过滤应答里的候选，而是替换 `aioice.ice.get_host_addresses`，UDP 端口只开在听众口的那个地址上（原稿的"已知风险"第一条因此消失；`local_only` 留着当第二道）。
- **没人接的 offer 10 s 后收走**：丢掉候选以后 ICE 自己永远不会失败（审阅实验：100 s 后仍是 connecting）。
- **座位**：id 是 `secrets.token_urlsafe(6)`；页面带着 id 回来就接管座位，哪怕旧连接还没被发现已断；旧连接收尾时不动已经不属于它的座位；满员时认领自己的座位不受 200 的限制；认领后 mu-law 一定是关的；连接断了（失败、超时、放弃）而页面还连着时 mu-law 自动恢复。
- **原声的缓冲要先攒 200 ms**，断流后重新攒；上限 1 s。
- **文件描述符**：`Room.open` 把上限提到 4096（launchd 只给 256）。
- **听众页**：WebRTC 那条路不建 `AudioContext`（和真机上试过的配置一致），电平表读 `getStats` 的 `audioLevel`；锁屏界面按了暂停会出现"点这里恢复声音"；"锁屏后声音可能中断"**只在走退路时显示**（用户说可以删，但退路上它是真的，尤其 iPhone）。
- 没采纳：在用户手势里先对空的 `MediaStream` 调 `play()`（真机上试过的是 `ontrack` 里再 `play()`，没有证据说换个顺序更好）；先出 mu-law、连上再切（要在 WebRTC 那条路上也建 `AudioContext`，同样偏离试过的配置）；`fec` / 60 ms 帧 / DTX（没有丢包数据，先不调）。
