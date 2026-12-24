// @ts-check
import assert from "node:assert/strict";
import { test } from "node:test";

import { kept, pasted, termsFor, transcript, joined, merge, apply, canStart, canSwitch, duration, eta, human, progress, view } from "../../src/dragoman/web/js/app-logic.js";

test("the page shows what the service's phase calls for", () => {
  assert.equal(view(null, false), "gone");
  assert.equal(view({ phase: "ready" }, false), "gone");
  assert.equal(view(null, true), "loading");
  assert.equal(view({ phase: "need-setup" }, true), "setup");
  assert.equal(view({ phase: "installing" }, true), "installing");
  assert.equal(view({ phase: "failed" }, true), "failed");
  assert.equal(view({ phase: "starting" }, true), "main");
  assert.equal(view({ phase: "ready" }, true), "main");
});

test("progress is the share of the plan's bytes", () => {
  assert.deepEqual(progress({ bytes: 200 }, { total_done: 50, path: "mt/a.gguf" }),
    { fraction: 0.25, done: 50, total: 200, file: "mt/a.gguf", waiting: "" });
  assert.equal(progress(null, null).fraction, 0);
  assert.equal(progress({ bytes: 0 }, { total_done: 0 }).fraction, 0);
  assert.equal(progress({ bytes: 10 }, { kind: "unpack", path: "tools/x.tar.gz" }).file, "tools/x.tar.gz");
});

test("time left comes from the last thirty seconds, and is withheld until there is enough to say", () => {
  assert.equal(eta([], 100), null);
  assert.equal(eta([[0, 0], [1, 10]], 100), null);            // one second is no basis
  assert.equal(eta([[0, 0], [10, 0]], 100), null);            // nothing arrived
  assert.equal(eta([[0, 0], [10, 20]], 100), 40);             // 2 a second, 80 to go
  assert.equal(eta([[0, 0], [100, 10], [130, 70]], 100), 15); // the slow start is forgotten
});

test("sizes and times read like a person would say them", () => {
  assert.equal(human(18236702880), "18.2 GB");
  assert.equal(human(643854), "1 MB");
  assert.equal(duration(20, true), "不到 1 分钟");
  assert.equal(duration(480, true), "约 8 分钟");
  assert.equal(duration(5400, false), "about 1 h 30 min");
});

test("start is for a ready service with no session; the direction cannot change while models load", () => {
  assert.equal(canStart({ phase: "ready" }, "idle"), true);
  assert.equal(canStart({ phase: "starting" }, "idle"), false);
  assert.equal(canStart({ phase: "ready" }, "running"), false);
  assert.equal(canStart(null, "idle"), false);
  assert.equal(canSwitch("idle"), true);
  assert.equal(canSwitch("running"), true);
  assert.equal(canSwitch("loading"), false);
});

test("a partial is replaced by the next one and then by its final; interpretation accumulates", () => {
  let tr = { heard: [], partial: "", spoken: [] };
  tr = apply(tr, { kind: "partial", text: "The committee" });
  tr = apply(tr, { kind: "partial", text: "The committee will meet" });
  assert.deepEqual(tr, { heard: [], partial: "The committee will meet", spoken: [] });
  tr = apply(tr, { kind: "interp", text: "委员会将" });
  tr = apply(tr, { kind: "final", text: "The committee will meet again." });
  tr = apply(tr, { kind: "interp", text: " " });
  tr = apply(tr, { kind: "ready" });
  assert.deepEqual(tr, { heard: ["The committee will meet again."], partial: "", spoken: ["委员会将"] });
});

test("a retry keeps the bar where it was and says why it waits", () => {
  const last = merge({ kind: "progress", path: "a", total_done: 11 }, { kind: "retry", path: "a", reason: "timed out" });
  assert.deepEqual(progress({ bytes: 22 }, last), { fraction: 0.5, done: 11, total: 22, file: "a", waiting: "timed out" });
  assert.equal(progress({ bytes: 22 }, merge(last, { kind: "progress", path: "a", total_done: 12 })).waiting, "");
});

test("units are joined by what they are, whatever the direction is now", () => {
  assert.equal(joined(["技术发展", "一再改变了"]), "技术发展一再改变了");
  assert.equal(joined(["Technology has", "changed it."]), "Technology has changed it.");
  assert.equal(joined(["用", "AI", "证明"]), "用AI证明");
});

// ---- the file page ----
import { baseName, clock, cueAt, fileView, jobEta, jobFraction, looksLikeVideo, volumes } from "../../src/dragoman/web/js/app-logic.js";

test("a busy service cannot start a live session", () => {
  assert.equal(canStart({ phase: "ready", busy: "job" }, "idle"), false);
  assert.equal(canStart({ phase: "ready", busy: "upload" }, "idle"), false);
  assert.equal(canStart({ phase: "ready", busy: null }, "idle"), true);
});

test("the file page shows what the job calls for", () => {
  const ready = { phase: "ready", file_ready: true, busy: null, job: null };
  assert.equal(fileView(ready, {}), "empty");
  assert.equal(fileView({ ...ready, file_ready: false }, {}), "notready");
  assert.equal(fileView(ready, { uploading: true }), "upload");
  assert.equal(fileView({ ...ready, busy: "job", job: { state: "running" } }, {}), "run");
  assert.equal(fileView({ ...ready, job: { state: "failed" } }, {}), "failed");
  assert.equal(fileView({ ...ready, job: { state: "done", id: "a" } }, { opened: "a" }), "done");
  assert.equal(fileView(ready, { opened: "b" }), "done");               // an older file, opened from the list
  assert.equal(fileView({ ...ready, job: { state: "running" } }, { opened: "b" }), "run");   // work under way comes first
  assert.equal(fileView({ ...ready, job: { state: "failed" } }, { opened: "b" }), "done");   // looking at an old one
});

test("a job's progress adds up its stages by how long each takes", () => {
  assert.equal(jobFraction({ stage: "prepare", done: 0, total: 0 }), 0);
  assert.equal(jobFraction({ stage: "transcribe", done: 30, total: 60 }), 0.3);
  assert.equal(jobFraction({ stage: "translate", done: 0, total: 10 }), 0.6);
  assert.ok(Math.abs(jobFraction({ stage: "synthesize", done: 5, total: 10 }) - 0.825) < 1e-9);
  assert.equal(jobFraction({ stage: "align", done: 1, total: 1 }), 1);
  assert.equal(jobFraction({ stage: "transcribe", done: 0, total: 0 }), 0);
});

test("time left is said only once there is something to go by", () => {
  assert.equal(jobEta({ stage: "transcribe", done: 1, total: 600, elapsed: 3 }), null);
  assert.equal(jobEta({ stage: "prepare", done: 0, total: 0, elapsed: 60 }), null);
  assert.equal(jobEta({ stage: "transcribe", done: 300, total: 600, elapsed: 90 }), 210);   // half of 0.6 in 90 s
  // a retry that kept what was heard starts at the speaking: 30 s for a tenth of it, 270 s to go
  assert.equal(jobEta({ stage: "synthesize", done: 10, total: 100, elapsed: 30, stage_elapsed: 30 }), 270);
  assert.equal(jobEta({ stage: "synthesize", done: 50, total: 100, elapsed: 900, stage_elapsed: 100 }), 100);
});

test("the sentence being said at a moment", () => {
  const s = [{ start: 1, end: 3 }, { start: 4, end: 6 }, { start: 6.5, end: 9 }];
  assert.equal(cueAt(s, 0.5), -1);
  assert.equal(cueAt(s, 1), 0);
  assert.equal(cueAt(s, 3.5), 0);     // between two: the one just said stays lit
  assert.equal(cueAt(s, 4.2), 1);
  assert.equal(cueAt(s, 100), 2);
  assert.equal(cueAt([], 3), -1);
});

test("the balance slider: both at full in the middle, one fading to nothing at either end", () => {
  assert.deepEqual(volumes(0), { source: 1, interp: 0 });
  assert.deepEqual(volumes(1), { source: 0, interp: 1 });
  assert.deepEqual(volumes(0.5), { source: 1, interp: 1 });
  assert.deepEqual(volumes(0.75), { source: 0.5, interp: 1 });
});

test("clock, names", () => {
  assert.equal(clock(0), "0:00");
  assert.equal(clock(75.4), "1:15");
  assert.equal(clock(3723), "1:02:03");
  assert.equal(baseName("讲话 talk.final.mp4"), "讲话 talk.final");
  assert.equal(baseName("notes"), "notes");
  assert.equal(baseName(".hidden"), ".hidden");
  assert.equal(looksLikeVideo("a.MP4"), true);
  assert.equal(looksLikeVideo("a.m4a"), false);
  assert.equal(looksLikeVideo("a"), false);
});

// ---- the sound of the computer ----
import { hearing } from "../../src/dragoman/web/js/app-logic.js";

test("how loud the original plays, and in which ear", () => {
  assert.deepEqual(hearing("duck", true, true), { gain: 0.15, split: false });
  assert.deepEqual(hearing("mute", true, true), { gain: 0, split: false });
  assert.deepEqual(hearing("split", true, true), { gain: 1, split: true });
  assert.deepEqual(hearing("nonsense", true, true), { gain: 0.15, split: false });
});

test("until the models are loaded nothing is interpreted, so the original plays as it was", () => {
  assert.deepEqual(hearing("mute", false, true), { gain: 1, split: false });
  assert.deepEqual(hearing("split", false, true), { gain: 1, split: false });
});

test("a source Chrome could not silence still plays by itself: the page adds nothing to it", () => {
  assert.deepEqual(hearing("duck", true, false), { gain: 0, split: false });
  assert.deepEqual(hearing("split", false, false), { gain: 0, split: false });
});

test("a finished recording as text: the time, the original, the interpretation", () => {
  const text = transcript([{ a: 0.5, src: "Good afternoon.", text: "下午好。" }, { a: 75, src: "Thank you.", text: "" }]);
  assert.equal(text, "[0:00]\nGood afternoon.\n下午好。\n\n[1:15]\nThank you.\n\n");
});

test("rows pasted from a table: the Chinese side is the one with Chinese in it", () => {
  assert.deepEqual(pasted("named entity recognition\t命名实体识别\r\n周家伟\tZhou Jiawei\n\n# a note\nKinyaBERT\n嵌入\nBERT\tBERT\n"), [
    { en: "named entity recognition", zh: "命名实体识别" }, { en: "Zhou Jiawei", zh: "周家伟" }, { en: "KinyaBERT", zh: "" },
    { en: "", zh: "嵌入" }, { en: "BERT", zh: "BERT" }]);
  assert.deepEqual(pasted("  \n"), []);
});

test("what the editor keeps: trimmed rows that say something", () => {
  assert.deepEqual(kept([{ en: " BPE ", zh: "" }, { en: "", zh: " " }, { en: "", zh: "嵌入" }]), [{ en: "BPE", zh: "" }, { en: "", zh: "嵌入" }]);
});

test("what a session can use of a glossary, and how much of it a file's recognizer is prompted with", () => {
  const g = { terms: 60, usable: { en: { terms: 58, prompt: 31 }, zh: { terms: 40, prompt: 40 } } };
  assert.deepEqual(termsFor(g, "en", false), { all: 60, usable: 58, prompted: null });
  assert.deepEqual(termsFor(g, "en", true), { all: 60, usable: 58, prompted: 31 });
  assert.deepEqual(termsFor(g, "zh", true), { all: 60, usable: 40, prompted: null });
  assert.deepEqual(termsFor({ terms: 3 }, "en", true), { all: 3, usable: 0, prompted: null });
});
