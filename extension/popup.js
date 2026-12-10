// @ts-check
const $ = (id) => /** @type {any} */ (document.getElementById(id));
const DEFAULTS = { direction: "en", mode: "duck", voices: "pool", url: "ws://127.0.0.1:8765" };
const LABEL = { idle: "", connecting: "正在加载模型（3–12 秒）…", running: "同传中", error: "" };

let state = { status: "idle", error: "", tabId: null };

function render() {
  const busy = state.status === "connecting" || state.status === "running";
  $("toggle").textContent = busy ? "停止" : "同传这个标签页";
  $("direction").disabled = $("voices").disabled = $("url").disabled = busy;   // fixed per connection
  $("status").textContent = state.error || LABEL[state.status];
  $("status").className = state.error ? "error" : "";
}

async function settings() {
  const s = { direction: $("direction").value, mode: $("mode").value, voices: $("voices").value, url: $("url").value.replace(/\/+$/, "") };
  await chrome.storage.local.set({ settings: s });
  return s;
}

$("toggle").onclick = async () => {
  if (state.status === "connecting" || state.status === "running") {
    chrome.runtime.sendMessage({ target: "background", type: "stop" });
    return;
  }
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  try {
    // must be asked for here: opening the popup is the user gesture that grants the capture
    const streamId = await chrome.tabCapture.getMediaStreamId({ targetTabId: tab.id });
    chrome.runtime.sendMessage({ target: "background", type: "start", tabId: tab.id, streamId, ...(await settings()) });
  } catch (err) {
    state = { ...state, status: "error", error: `这个页面抓不了声音：${err}` };
    render();
  }
};

$("mode").onchange = async () => {
  const { mode } = await settings();
  chrome.runtime.sendMessage({ target: "offscreen", type: "mode", mode }).catch(() => {});
};

chrome.storage.onChanged.addListener((changes, area) => {
  if (area === "session" && changes.state) {
    state = changes.state.newValue;
    render();
  }
});

const saved = { ...DEFAULTS, ...(await chrome.storage.local.get("settings")).settings };
$("direction").value = saved.direction;
$("mode").value = saved.mode;
$("voices").value = saved.voices;
$("url").value = saved.url;
state = (await chrome.storage.session.get("state")).state ?? state;
render();
