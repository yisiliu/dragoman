// @ts-check
import assert from "node:assert/strict";
import { test } from "node:test";

import { joined, merge, apply, canStart, canSwitch, duration, eta, human, progress, view } from "../../src/dragoman/web/js/app-logic.js";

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
