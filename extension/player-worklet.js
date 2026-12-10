// @ts-check
// Runs in a 24 kHz AudioContext (the server's output rate): plays the interpretation frames.
import { Ring, toFloat32 } from "./pcm.js";

const SR = 24000;

class Player extends AudioWorkletProcessor {
  constructor() {
    super();
    // 0.15 s cushion: the server paces frames with a sleep, they do not arrive exactly 100 ms apart
    // beyond 1 s queued, pauses are squeezed out (10 ms blocks) until 0.3 s is left; speech is kept
    this.ring = new Ring({ capacity: 10 * SR, cushion: 0.15 * SR, max: 1.0 * SR, trimTo: 0.3 * SR, block: 0.01 * SR });
    this.port.onmessage = (e) => this.ring.push(toFloat32(e.data));
  }

  process(_inputs, outputs) {
    this.ring.pull(outputs[0][0]);
    return true;
  }
}

registerProcessor("player", Player);
