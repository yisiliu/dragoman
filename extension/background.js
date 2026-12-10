// @ts-check
// Owns the session state: which tab is being interpreted, and the offscreen document that
// does the audio. State lives in storage.session so the popup can show it and so it
// survives this service worker being put to sleep.

const IDLE = { status: "idle", error: "", tabId: null };

async function setState(patch) {
  const { state = IDLE } = await chrome.storage.session.get("state");
  await chrome.storage.session.set({ state: { ...state, ...patch } });
}

async function stop(patch = {}) {
  const { state = IDLE } = await chrome.storage.session.get("state");
  if (await chrome.offscreen.hasDocument()) {
    await chrome.runtime.sendMessage({ target: "offscreen", type: "stop" }).catch(() => {});
    await chrome.offscreen.closeDocument();
  }
  if (state.tabId !== null) chrome.tabs.sendMessage(state.tabId, { target: "overlay", type: "stop" }).catch(() => {});
  await chrome.storage.session.set({ state: { ...IDLE, ...patch } });
}

async function start({ tabId, streamId, direction, mode, voices, url }) {
  await stop();
  await setState({ status: "connecting", tabId });
  // subtitles are optional: pages like chrome:// refuse scripts, the audio still works
  await chrome.scripting.executeScript({ target: { tabId }, files: ["overlay.js"] }).catch(() => {});
  await chrome.offscreen.createDocument({
    url: "offscreen.html",
    reasons: [chrome.offscreen.Reason.USER_MEDIA],
    justification: "Capture the tab's audio and play its interpretation",
  });
  await chrome.runtime.sendMessage({ target: "offscreen", type: "start", streamId, direction, mode, voices, url });
}

chrome.runtime.onMessage.addListener((msg) => {
  if (msg.target !== "background") return;
  if (msg.type === "start") start(msg).catch((err) => stop({ status: "error", error: String(err) }));
  if (msg.type === "stop") stop();
  if (msg.type === "status") {
    if (msg.status === "running") setState({ status: "running" });
    else stop({ status: msg.status === "error" ? "error" : "idle", error: msg.error });
  }
  if (msg.type === "text") {
    chrome.storage.session.get("state").then(({ state = IDLE }) => {
      if (state.tabId !== null) {
        chrome.tabs.sendMessage(state.tabId, { target: "overlay", type: "text", event: msg.event }).catch(() => {});
      }
    });
  }
});

chrome.tabs.onRemoved.addListener(async (tabId) => {
  const { state = IDLE } = await chrome.storage.session.get("state");
  if (state.tabId === tabId) stop();
});
