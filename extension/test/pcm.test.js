import assert from "node:assert/strict";
import { test } from "node:test";
import { Chunker, Ring, toFloat32 } from "../pcm.js";

test("capture audio leaves in fixed-size int16 chunks, the remainder waits", () => {
  const c = new Chunker(4);
  assert.deepEqual(c.push(new Float32Array([0, 0.5, -0.5])), []);
  const out = c.push(new Float32Array([1, -1, 2]));        // 2 is clipped
  assert.deepEqual(out.map((a) => [...a]), [[0, 16384, -16384, 32767]]);
  assert.deepEqual(c.push(new Float32Array([0, 0])).map((a) => [...a]), [[-32768, 32767, 0, 0]]);
});

test("int16 frames from the server become floats", () => {
  assert.deepEqual([...toFloat32(new Int16Array([0, 16384, -32768]).buffer)], [0, 0.5, -1]);
});

test("the player stays silent until the cushion is filled, then plays in order", () => {
  const r = new Ring({ capacity: 16, cushion: 4, max: 12, trimTo: 4 });
  r.push(new Float32Array([1, 2]));
  const out = new Float32Array(2);
  r.pull(out);
  assert.deepEqual([...out], [0, 0]);
  r.push(new Float32Array([3, 4]));
  r.pull(out);
  assert.deepEqual([...out], [1, 2]);
  r.pull(out);
  assert.deepEqual([...out], [3, 4]);
});

test("running dry pads with silence and waits for the cushion again", () => {
  const r = new Ring({ capacity: 16, cushion: 2, max: 12, trimTo: 4 });
  r.push(new Float32Array([1, 2, 3]));
  const out = new Float32Array(4);
  r.pull(out);
  assert.deepEqual([...out], [1, 2, 3, 0]);
  r.push(new Float32Array([4]));
  r.pull(out);
  assert.deepEqual([...out], [0, 0, 0, 0]);
});

test("a pile-up loses its silence, not its speech", () => {
  const r = new Ring({ capacity: 16, cushion: 1, max: 6, trimTo: 2, block: 2 });
  r.push(new Float32Array([1, 2, 0, 0, 3, 4, 0, 0]));
  const out = new Float32Array(6);
  r.pull(out);
  assert.deepEqual([...out], [1, 2, 3, 4, 0, 0]);
});

test("silence is dropped from the old end, and only until the delay is back at trimTo", () => {
  const r = new Ring({ capacity: 16, cushion: 1, max: 6, trimTo: 4, block: 2 });
  r.push(new Float32Array([0, 0, 0, 0, 0, 0, 1, 2]));
  const out = new Float32Array(4);
  r.pull(out);
  assert.deepEqual([...out], [0, 0, 1, 2]);
});

test("speech with no pause in it is kept whole; the next pause pays the delay back", () => {
  const r = new Ring({ capacity: 16, cushion: 1, max: 4, trimTo: 2, block: 2 });
  r.push(new Float32Array([1, 2, 3, 4, 5, 6]));
  r.push(new Float32Array([0, 0, 7, 8]));
  const out = new Float32Array(8);
  r.pull(out);
  assert.deepEqual([...out], [1, 2, 3, 4, 5, 6, 7, 8]);
});

test("the ring wraps around", () => {
  const r = new Ring({ capacity: 4, cushion: 1, max: 4, trimTo: 4 });
  const out = new Float32Array(3);
  r.push(new Float32Array([1, 2, 3]));
  r.pull(out);
  r.push(new Float32Array([4, 5, 6]));
  r.pull(out);
  assert.deepEqual([...out], [4, 5, 6]);
});
