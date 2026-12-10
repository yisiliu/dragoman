// @ts-check
// Runs in a 16 kHz AudioContext: the browser has already resampled and downmixed the tab's
// audio, this only packs it into 100 ms int16 chunks for the WebSocket.
import { Chunker } from "./pcm.js";

class Capture extends AudioWorkletProcessor {
  constructor() {
    super();
    this.chunker = new Chunker(1600);
  }

  process(inputs) {
    const mono = inputs[0][0];
    if (mono) {
      for (const chunk of this.chunker.push(mono)) this.port.postMessage(chunk.buffer, [chunk.buffer]);
    }
    return true;
  }
}

registerProcessor("capture", Capture);
