// @ts-check
// Injected into the interpreted tab: shows the interpretation as subtitles.
(() => {
  if (window["__dragomanOverlay"]) return;
  window["__dragomanOverlay"] = true;

  // an ink plate with paper-coloured serif text, the phrase being spoken in vermilion: the demo page's look, readable over any video
  const box = document.createElement("div");
  box.style.cssText = [
    "position:fixed", "left:50%", "bottom:8%", "transform:translateX(-50%)", "max-width:min(80%,46em)", "width:max-content",
    "z-index:2147483647", "padding:10px 20px 11px", "border-radius:3px", "background:rgba(28,24,20,.86)",
    "color:#f3eee4", "font:400 24px/1.45 'Iowan Old Style','Palatino Linotype',Palatino,'Songti SC','Noto Serif CJK SC',serif",
    "text-align:center", "text-wrap:balance", "pointer-events:none", "display:none",
  ].join(";");
  const done = box.appendChild(document.createElement("span"));
  const now = box.appendChild(document.createElement("span"));
  now.style.color = "#ff9a7a";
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
    const sep = /[一-鿿]/.test(msg.event.text) ? "" : " ";
    while (units.join(sep).length > 80 && units.length > 1) units.shift();   // keep about two lines
    done.textContent = units.length > 1 ? units.slice(0, -1).join(sep) + sep : "";
    now.textContent = units[units.length - 1];
    box.style.display = "block";
    hide = setTimeout(() => {
      units = [];
      box.style.display = "none";
    }, 8000);
  });
})();
