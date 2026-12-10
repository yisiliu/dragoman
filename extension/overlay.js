// @ts-check
// Injected into the interpreted tab: shows the interpretation as subtitles.
(() => {
  if (window["__dragomanOverlay"]) return;
  window["__dragomanOverlay"] = true;

  const box = document.createElement("div");
  box.style.cssText = [
    "position:fixed", "left:50%", "bottom:8%", "transform:translateX(-50%)", "max-width:80%",
    "z-index:2147483647", "padding:8px 16px", "border-radius:8px", "background:rgba(0,0,0,.75)",
    "color:#fff", "font:500 22px/1.5 system-ui,sans-serif", "text-align:center",
    "pointer-events:none", "display:none",
  ].join(";");
  const home = () => (document.fullscreenElement || document.documentElement).appendChild(box);
  home();
  document.addEventListener("fullscreenchange", home);   // a fullscreen video hides everything outside it

  /** @type {string[]} */
  let units = [];
  let hide = 0;

  chrome.runtime.onMessage.addListener((msg) => {
    if (msg.target !== "overlay") return;
    clearTimeout(hide);
    if (msg.type === "stop") {
      units = [];
      box.style.display = "none";
      return;
    }
    if (msg.event.kind !== "interp") return;
    units.push(msg.event.text);
    let text = units.join(/[一-鿿]/.test(msg.event.text) ? "" : " ");
    while (text.length > 80 && units.length > 1) {   // keep about two lines
      units.shift();
      text = units.join(/[一-鿿]/.test(msg.event.text) ? "" : " ");
    }
    box.textContent = text;
    box.style.display = "block";
    hide = setTimeout(() => {
      units = [];
      box.style.display = "none";
    }, 8000);
  });
})();
