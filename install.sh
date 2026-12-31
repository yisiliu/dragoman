#!/bin/sh
# Dragoman installer for Apple Silicon Macs.
#
#   curl -fsSL https://raw.githubusercontent.com/yisiliu/dragoman/main/install.sh | sh
#
# Puts the engine (its own Python, no admin rights, nothing outside your home folder) in
# ~/Library/Application Support/Dragoman and a Dragoman icon in ~/Applications. The models
# (about 27 GB) are downloaded afterwards, from the page the icon opens. Run it again to upgrade
# the engine; the models stay. In mainland China: `... | DRAGOMAN_MIRROR=1 sh` (remembered by
# later runs; `DRAGOMAN_MIRROR=0` turns it off again).
#
# For testing: DRAGOMAN_HOME (where to install), DRAGOMAN_APPS (where the icon goes),
# DRAGOMAN_ENGINE (where engine.json is; file:// works), DRAGOMAN_UV (a uv already on this
# machine instead of downloading one), DRAGOMAN_NO_OPEN=1 (do not open the icon at the end).
#
# Everything is inside main, called on the last line: a download cut off half way runs nothing.

set -eu

UV_VERSION=0.6.3
UV_SHA256=51b84818bbfe08358a298ba3389c6d448d3ddc0f2601a2d63c5a62cb7b704062
UV_URL="https://github.com/astral-sh/uv/releases/download/$UV_VERSION/uv-aarch64-apple-darwin.tar.gz"
ENGINE_URL="https://github.com/yisiliu/dragoman/releases/download/engine/engine.json"
PORT=8780

case "$(defaults read -g AppleLocale 2>/dev/null || echo "${LANG:-}")" in zh*) ZH=1 ;; *) ZH= ;; esac
t() { if [ -n "$ZH" ]; then printf '%s\n' "$1"; else printf '%s\n' "$2"; fi; }
step() { printf '\n==> '; t "$1" "$2"; }
die() {
  printf '\n'; t "$1" "$2" >&2
  t "没装完。解决后把同一行命令再运行一次，会接着来。" "Not installed. Once that is fixed, run the same line again: it picks up from here." >&2
  exit 1
}
sha() { shasum -a 256 "$1" | cut -d' ' -f1; }
fetch() {   # fetch <url> <file> <sha256>
  curl -fsSL --retry 3 -o "$2" "$1" || die "下载失败：$1" "Download failed: $1"
  [ "$(sha "$2")" = "$3" ] || die "下载到的文件不对（校验和不符）：$1" "The downloaded file is not the expected one (checksum mismatch): $1"
}
field() { plutil -extract "$1" raw -o - "$2" 2>/dev/null || die "engine.json 里没有 $1" "engine.json has no $1"; }

main() {
  H="${DRAGOMAN_HOME:-$HOME/Library/Application Support/Dragoman}"
  APPS="${DRAGOMAN_APPS:-$HOME/Applications}"
  ENGINE="${DRAGOMAN_ENGINE:-$ENGINE_URL}"
  case "$H" in /*) ;; *) die "安装位置必须是绝对路径：$H" "The install folder must be an absolute path: $H" ;; esac
  E="$H/engine"
  APP="$APPS/Dragoman.app"

  step "检查这台电脑" "Checking this computer"
  [ "$(uname -s)" = Darwin ] && [ "$(uname -m)" = arm64 ] ||
    die "Dragoman 只能在 Apple 芯片（M 系列）的 Mac 上运行。" "Dragoman runs on Macs with Apple silicon (M series) only."
  os=$(sw_vers -productVersion) || die "读不到系统版本。" "Could not read the macOS version."
  [ "${os%%.*}" -ge 14 ] || die "需要 macOS 14 或更新的系统，这台是 $os。" "macOS 14 or later is needed; this is $os."
  if curl -s -m 2 "http://127.0.0.1:$PORT/id" 2>/dev/null | grep -q '"app": "dragoman"'; then
    die "Dragoman 正开着。先在它的网页里点“设置 → 退出 Dragoman”。" "Dragoman is running. Quit it first: Settings → Quit Dragoman on its page."
  fi
  mkdir -p "$H" "$APPS" || die "建不了文件夹：$H" "Could not create the folder: $H"
  rm -rf "$H"/install.??????   # left by a run that was killed
  kb=$(df -k "$H" | awk 'NR==2 {print $4}')
  [ -n "$kb" ] || die "读不到磁盘剩余空间。" "Could not read the free disk space."
  free=$((kb / 1048576))
  if [ -d "$H/models" ] || [ -d "$HOME/Workspace/models/dragoman" ]; then need=3; else need=35; fi
  [ "$free" -ge "$need" ] ||
    die "磁盘空间不够：需要 $need GB，只剩 $free GB，还差 $((need - free)) GB。" "Not enough disk space: $need GB needed, $free GB free, $((need - free)) GB short."
  mem=$(($(/usr/sbin/sysctl -n hw.memsize) / 1073741824))
  [ "$mem" -ge 32 ] ||
    t "注意：这台电脑内存 $mem GB。同传时 Dragoman 约占 27 GB，可能跑不动。继续安装。" "Note: this computer has $mem GB of memory. Dragoman takes about 27 GB while interpreting and may not run. Going on."

  # the mirror choice of the first install stays until it is turned off
  case "${DRAGOMAN_MIRROR-keep}" in
  keep) [ -f "$APP/Contents/Resources/hf-endpoint" ] && MIRROR=1 || MIRROR= ;;
  0 | "") MIRROR= ;;
  *) MIRROR=1 ;;
  esac

  TMP=$(mktemp -d "$H/install.XXXXXX") || die "建不了临时文件夹。" "Could not create a temporary folder."
  trap 'rm -rf "$TMP"' EXIT

  if [ -n "${DRAGOMAN_UV:-}" ]; then
    UV="$DRAGOMAN_UV"
  else
    UV="$E/bin/uv"
    if [ "$("$UV" --version 2>/dev/null | cut -d' ' -f2)" != "$UV_VERSION" ]; then
      step "下载安装工具 uv $UV_VERSION（约 20 MB）" "Downloading the installer tool, uv $UV_VERSION (about 20 MB)"
      fetch "$UV_URL" "$TMP/uv.tar.gz" "$UV_SHA256"
      mkdir -p "$E/bin" && tar -xzf "$TMP/uv.tar.gz" -C "$TMP" && mv "$TMP/uv-aarch64-apple-darwin/uv" "$UV" ||
        die "解不开 uv。" "Could not unpack uv."
    fi
  fi

  step "取 Dragoman 引擎" "Fetching the Dragoman engine"
  curl -fsSL --retry 3 -o "$TMP/engine.json" "$ENGINE" || die "取不到 $ENGINE" "Could not get $ENGINE"
  version=$(field version "$TMP/engine.json")
  wheel=$(field wheel "$TMP/engine.json")
  lock=$(field lock "$TMP/engine.json")
  case "$wheel$lock" in */*) die "engine.json 里的文件名不对。" "engine.json names a file outside its own folder." ;; esac
  wheel_sha=$(field wheel_sha256 "$TMP/engine.json")
  lock_sha=$(field lock_sha256 "$TMP/engine.json")
  fetch "${ENGINE%/*}/$wheel" "$TMP/$wheel" "$wheel_sha"
  fetch "${ENGINE%/*}/$lock" "$TMP/$lock" "$lock_sha"

  step "安装 Dragoman $version 和它自己的 Python（约 600 MB，几分钟）" "Installing Dragoman $version with its own Python (about 600 MB, a few minutes)"
  # only-managed: its own Python, never one of Homebrew's or conda's that an upgrade there would take away
  export UV_PYTHON_INSTALL_DIR="$E/python" UV_CACHE_DIR="$E/cache" UV_NO_CONFIG=1 UV_PYTHON_PREFERENCE=only-managed
  if [ -n "$MIRROR" ]; then
    export UV_DEFAULT_INDEX="https://pypi.tuna.tsinghua.edu.cn/simple"
    export UV_PYTHON_INSTALL_MIRROR="https://registry.npmmirror.com/-/binary/python-build-standalone"
  fi
  "$UV" venv --quiet --allow-existing --python 3.12 "$E/venv" || die "建不了 Python 环境。" "Could not set up Python."
  # The dependencies and the engine in one verified step (sync: an upgrade also removes what the
  # new version no longer uses). Everything is downloaded before anything installed is touched, so
  # a network failure leaves the previous engine working. The wheel is named relative to the
  # folder: a requirements line cannot hold the space of "Application Support".
  { cat "$TMP/$lock" && printf './%s --hash=sha256:%s\n' "$wheel" "$wheel_sha"; } > "$TMP/all.lock"
  (cd "$TMP" && "$UV" pip sync --quiet --python "$E/venv/bin/python" --require-hashes all.lock) ||
    die "安装时出错（多半是网络）。" "The installation failed (most often the network)."
  "$E/venv/bin/python" -c "import dragoman.webapp, av" || die "装好的引擎运行不了。" "The installed engine does not run."
  rm -rf "$E/cache"

  step "放图标：$APP" "Placing the icon: $APP"
  mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
  printf '%s\n' "$H" > "$APP/Contents/Resources/home"
  if [ -n "$MIRROR" ]; then
    printf '%s\n' "https://hf-mirror.com" > "$APP/Contents/Resources/hf-endpoint"
  else
    rm -f "$APP/Contents/Resources/hf-endpoint"
  fi
  cat > "$APP/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>io.github.yisiliu.dragoman</string>
<key>CFBundleName</key><string>Dragoman</string>
<key>CFBundleExecutable</key><string>Dragoman</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>$version</string>
<key>LSUIElement</key><true/>
</dict></plist>
EOF
  cat > "$APP/Contents/MacOS/Dragoman" <<'EOF'
#!/bin/sh
# Starts the Dragoman service if it is not running, opens its page, and exits.
R="$(cd "$(dirname "$0")/../Resources" && pwd)"
H="$(cat "$R/home")"
URL=http://127.0.0.1:8780
LOG="$H/app.log"
case "$(defaults read -g AppleLocale 2>/dev/null)" in zh*) ZH=1 ;; *) ZH= ;; esac
tell() {
  if [ -n "$ZH" ]; then m="$1"; else m="$2"; fi
  osascript -e 'on run argv' -e 'display dialog (item 1 of argv) with title "Dragoman" buttons {"OK"} default button 1' -e 'end run' "$m" >/dev/null 2>&1
}

# macOS sometimes runs this script twice in a row: the second one leaves. A lock left by a
# launcher that was killed is taken over after a minute.
if [ ! -x "$H/engine/venv/bin/python" ]; then
  tell "Dragoman 的引擎不在了（$H/engine）。把安装命令再运行一次。" "The Dragoman engine is gone ($H/engine). Run the install line again."
  exit 1
fi
LOCK="$H/launch.lock"
[ -n "$(find "$LOCK" -maxdepth 0 -mmin +1 2>/dev/null)" ] && rmdir "$LOCK" 2>/dev/null
mkdir "$LOCK" 2>/dev/null || exit 0
trap 'rmdir "$LOCK" 2>/dev/null' EXIT

answer="$(curl -s -m 2 "$URL/id" 2>/dev/null)"
code=$?
case "$answer" in
*'"app": "dragoman"'*) ;;
*)
  if [ "$code" -eq 28 ]; then   # something took the connection and never answered: most likely Dragoman itself, stuck
    tell "8780 端口上的程序没有应答。如果是卡住的 Dragoman：打开“活动监视器”，搜 dragoman，结束那个 Python 进程，再双击图标。日志在：$LOG" "The program on port 8780 does not answer. If it is a stuck Dragoman: open Activity Monitor, search for dragoman, quit that Python process and open the icon again. The log is at: $LOG"
    exit 1
  fi
  if [ "$code" -ne 7 ]; then   # 7: nothing listens there. Anything else: something that is not Dragoman does
    tell "另一个程序占用了 8780 端口，Dragoman 打不开。退出那个程序后再试。" "Another program is using port 8780, so Dragoman cannot open. Quit that program and try again."
    exit 1
  fi
  [ -f "$R/hf-endpoint" ] && export HF_ENDPOINT="$(cat "$R/hf-endpoint")"
  # In the default place the engine finds the models by itself (also a folder an earlier command-line
  # install already filled); an install somewhere else keeps its models next to it.
  [ "$H" = "$HOME/Library/Application Support/Dragoman" ] || export DRAGOMAN_MODELS="${DRAGOMAN_MODELS:-$H/models}"
  export DRAGOMAN_FILES="${DRAGOMAN_FILES:-$H/files}"   # the files the page interprets and their results
  export DRAGOMAN_GLOSSARIES="${DRAGOMAN_GLOSSARIES:-$H/glossaries}"   # the glossaries the page keeps
  [ -f "$LOG" ] && mv -f "$LOG" "$LOG.1"   # the run before this one: what a "did not start" is usually about
  nohup "$H/engine/venv/bin/python" -m dragoman app > "$LOG" 2>&1 < /dev/null &
  n=0
  until curl -s -m 1 "$URL/id" 2>/dev/null | grep -q '"app": "dragoman"'; do
    n=$((n + 1))
    if [ "$n" -gt 150 ]; then   # 30 s: the first start after a reboot reads 500 MB of Python packages from disk
      tell "Dragoman 没有启动起来。日志在：$LOG" "Dragoman did not start. The log is at: $LOG"
      exit 1
    fi
    sleep 0.2
  done
  ;;
esac
# Chrome or Edge if there is one: the page is only tested there
for b in "Google Chrome" "Microsoft Edge"; do
  open -a "$b" "$URL/" 2>/dev/null && exit 0
done
open "$URL/"
EOF
  chmod +x "$APP/Contents/MacOS/Dragoman"

  step "装好了" "Installed"
  t "以后双击“应用程序”里的 Dragoman 就行（在你的个人文件夹下的“应用程序”，或用聚焦搜索 Dragoman）。" \
    "From now on, double-click Dragoman in Applications (the one in your home folder; or find it with Spotlight)."
  t "第一次打开要在网页里下载模型，约 27 GB。" "The first time, the page downloads the models, about 27 GB."
  [ -n "${DRAGOMAN_NO_OPEN:-}" ] || open "$APP"
}

main "$@" < /dev/null
