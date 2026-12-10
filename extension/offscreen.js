// @ts-check
// The audio side of the extension. A service worker cannot hold a MediaStream, so this
// offscreen document does: tab audio -> dragoman serve -> interpretation back out.

/** Original-audio level per mode. A captured tab is silent unless we play it back ourselves. */
const ORIGINAL_GAIN = { duck: 0.15, mute: 0, split: 1 };

/** @type {null | {stream: MediaStream, ws: WebSocket, contexts: AudioContext[], route: (mode: string) => void}} */
let session = null;

function report(status, error = "") {
  chrome.runtime.sendMessage({ target: "background", type: "status", status, error });
}

async function start({ streamId, direction, mode, voices, url }) {
  const stream = await navigator.mediaDevices.getUserMedia({
    // @ts-expect-error Chrome's tab-capture constraints are not in the DOM typings
    audio: { mandatory: { chromeMediaSource: "tab", chromeMediaSourceId: streamId } },
    video: false,
  });

  // three contexts, one per sample rate: Chrome resamples at each MediaStream / output boundary
  const capture = new AudioContext({ sampleRate: 16000 });
  const original = new AudioContext();
  const interp = new AudioContext({ sampleRate: 24000 });
  const contexts = [capture, original, interp];
  await Promise.all([
    capture.audioWorklet.addModule("capture-worklet.js"),
    interp.audioWorklet.addModule("player-worklet.js"),
  ]);

  const ws = new WebSocket(`${url}/?direction=${direction}&layout=mono&voices=${voices}`);
  ws.binaryType = "arraybuffer";

  const mic = new AudioWorkletNode(capture, "capture", {
    numberOfInputs: 1, numberOfOutputs: 0, channelCount: 1, channelCountMode: "explicit",
  });
  capture.createMediaStreamSource(stream).connect(mic);
  mic.port.onmessage = (e) => {
    if (ws.readyState === WebSocket.OPEN) ws.send(e.data);
  };

  const player = new AudioWorkletNode(interp, "player", {
    numberOfInputs: 0, numberOfOutputs: 1, outputChannelCount: [1],
  });
  const source = original.createMediaStreamSource(stream);
  const gain = new GainNode(original);
  const toMono = new GainNode(original, { channelCount: 1, channelCountMode: "explicit" });
  const left = new ChannelMergerNode(original, { numberOfInputs: 2 });
  const right = new ChannelMergerNode(interp, { numberOfInputs: 2 });
  source.connect(gain);

  /** duck / mute: both centred; split: original in the left ear, interpretation in the right */
  function route(mode) {
    gain.gain.value = ORIGINAL_GAIN[mode];
    for (const node of [gain, toMono, left, player, right]) node.disconnect();
    if (mode === "split") {
      gain.connect(toMono).connect(left, 0, 0);
      left.connect(original.destination);
      player.connect(right, 0, 1);
      right.connect(interp.destination);
    } else {
      gain.connect(original.destination);
      player.connect(interp.destination);
    }
  }
  route(mode);

  ws.onmessage = (e) => {
    if (typeof e.data === "string") {
      const event = JSON.parse(e.data);
      // the server drops audio until its models are loaded, and says when they are
      if (event.kind === "ready") report("running");
      else if (event.kind === "error") report("error", event.text);   // an unknown direction, or the recognizer died
      else chrome.runtime.sendMessage({ target: "background", type: "text", event });
    } else {
      player.port.postMessage(e.data, [e.data]);
    }
  };
  ws.onerror = () => report("error", `cannot-connect ${url}`);   // popup.js words it in the user's language
  ws.onclose = () => {
    if (session && session.ws === ws) report("stopped");
  };
  stream.getAudioTracks()[0].onended = () => report("stopped");   // the tab was closed

  await Promise.all(contexts.map((c) => c.resume()));
  session = { stream, ws, contexts, route };
}

function stop() {
  if (!session) return;
  const { stream, ws, contexts } = session;
  session = null;
  if (ws.readyState === WebSocket.OPEN) ws.send("EOS");
  ws.close();
  stream.getTracks().forEach((t) => t.stop());
  contexts.forEach((c) => c.close());
}

chrome.runtime.onMessage.addListener((msg) => {
  if (msg.target !== "offscreen") return;
  if (msg.type === "start") start(msg).catch((err) => report("error", String(err)));
  if (msg.type === "mode" && session) session.route(msg.mode);
  if (msg.type === "stop") stop();
});
