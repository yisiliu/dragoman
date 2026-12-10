// @ts-check
// Audio plumbing without any browser API, so `node --test` can run it.

/** Float samples in, fixed-size int16 chunks out (what `dragoman serve` reads). */
export class Chunker {
  /** @param {number} size samples per chunk */
  constructor(size) {
    this.buf = new Int16Array(size);
    this.n = 0;
  }

  /** @param {Float32Array} samples @returns {Int16Array[]} */
  push(samples) {
    const out = [];
    for (const s of samples) {
      const c = Math.max(-1, Math.min(1, s));
      this.buf[this.n++] = Math.round(c < 0 ? c * 32768 : c * 32767);
      if (this.n === this.buf.length) {
        out.push(this.buf.slice());
        this.n = 0;
      }
    }
    return out;
  }
}

/** @param {ArrayBuffer} int16le @returns {Float32Array} */
export function toFloat32(int16le) {
  const src = new Int16Array(int16le);
  const out = new Float32Array(src.length);
  for (let i = 0; i < src.length; i++) out[i] = src[i] / 32768;
  return out;
}

/**
 * Jitter buffer for the interpretation: the server sends 100 ms frames at real-time pace.
 * Playback waits for `cushion` samples (again after every underrun) so that a late frame
 * does not click. Every hiccup on the way (a late burst of frames, a stalled page) leaves
 * its length behind as delay; beyond `max` the queue is squeezed back towards `trimTo` by
 * dropping `block`-sized stretches of silence, oldest first. Speech is never dropped for
 * this - cutting the oldest 0.7 s blindly swallowed the end of a sentence whenever the
 * interpretation had no pause in it - only when `capacity` itself is full.
 */
export class Ring {
  /** @param {{capacity: number, cushion: number, max: number, trimTo: number, block?: number, quiet?: number}} o */
  constructor({ capacity, cushion, max, trimTo, block = 240, quiet = 0.003 }) {
    this.block = block;
    this.quiet = quiet;
    this.buf = new Float32Array(capacity);
    this.cushion = cushion;
    this.max = max;
    this.trimTo = trimTo;
    this.read = 0;
    this.size = 0;
    this.playing = false;
  }

  /** @param {Float32Array} samples */
  push(samples) {
    const cap = this.buf.length;
    for (const s of samples) {
      if (this.size === cap) {
        this.read = (this.read + 1) % cap;
        this.size--;
      }
      this.buf[(this.read + this.size++) % cap] = s;
    }
    if (this.size > this.max) this.squeeze();
  }

  /** Drops silent blocks, oldest first, until no more than `trimTo` samples are queued. */
  squeeze() {
    const cap = this.buf.length;
    const kept = new Float32Array(this.size);
    let n = 0;
    let excess = this.size - this.trimTo;
    for (let at = 0; at < this.size; at += this.block) {
      const len = Math.min(this.block, this.size - at);
      let loud = len < this.block || excess < len;
      for (let i = 0; i < len && !loud; i++) loud = Math.abs(this.buf[(this.read + at + i) % cap]) >= this.quiet;
      if (!loud) {
        excess -= len;
        continue;
      }
      for (let i = 0; i < len; i++) kept[n++] = this.buf[(this.read + at + i) % cap];
    }
    this.buf.set(kept.subarray(0, n));
    this.read = 0;
    this.size = n;
  }

  /** @param {Float32Array} out filled completely; silence where there is no audio */
  pull(out) {
    if (!this.playing && this.size >= this.cushion) this.playing = true;
    let i = 0;
    if (this.playing) {
      for (; i < out.length && this.size > 0; i++, this.size--) {
        out[i] = this.buf[this.read];
        this.read = (this.read + 1) % this.buf.length;
      }
      if (this.size === 0 && i < out.length) this.playing = false;
    }
    out.fill(0, i);
  }
}
