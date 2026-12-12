// @ts-check
const $ = (id) => /** @type {any} */ (document.getElementById(id));
const DEFAULTS = { direction: "en-zh", mode: "duck", voices: "pool", url: "ws://127.0.0.1:8765" };
const msg = chrome.i18n.getMessage;   // _locales/: Chinese for a Chinese browser, English otherwise
const LABEL = { idle: "", connecting: msg("connecting"), running: msg("running"), error: "" };
for (const el of document.querySelectorAll("[data-i18n]")) el.textContent = msg(/** @type {HTMLElement} */ (el).dataset.i18n);
const UNREACHABLE = "cannot-connect ";   // offscreen.js has no chrome.i18n: it reports a code, said here

/** @param {string} error */
function said(error) {
  return error.startsWith(UNREACHABLE) ? msg("cannotConnect", error.slice(UNREACHABLE.length)) : error;
}

let state = { status: "idle", error: "", tabId: null };

function render() {
  const busy = state.status === "connecting" || state.status === "running";
  $("toggle").textContent = busy ? msg("stop") : msg("start");
  $("direction").disabled = $("voices").disabled = $("url").disabled = busy;   // fixed per connection
  $("status").textContent = said(state.error || "") || LABEL[state.status];
  $("toggle").className = busy ? "busy" : "";
  $("status").className = state.error ? "error" : state.status === "running" ? "live" : "";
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
    state = { ...state, status: "error", error: msg("cannotCapture", String(err)) };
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
$("direction").value = { en: "en-zh", zh: "zh-en" }[saved.direction] ?? saved.direction;   // settings saved before pairs existed
$("mode").value = saved.mode;
$("voices").value = saved.voices;
$("url").value = saved.url;
state = (await chrome.storage.session.get("state")).state ?? state;
render();
