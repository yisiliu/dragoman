// @ts-check
// The pages' own scripts are not unit-tested, but they must at least parse: one name declared twice
// and nothing on the page runs (2026-12-24: an import that clashed with a variable; only the
// end-to-end run in a browser noticed).
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";

const WEB = new URL("../../src/dragoman/web/", import.meta.url);

for (const page of ["app.html", "listen.html", "host.html"]) {
  test(`the script of ${page} parses`, () => {
    const html = readFileSync(new URL(page, WEB), "utf8");
    const scripts = [...html.matchAll(/<script([^>]*)>([\s\S]*?)<\/script>/g)].filter((m) => !/\bsrc=/.test(m[1]) && m[2].trim());
    assert.ok(scripts.length > 0);
    const dir = mkdtempSync(join(tmpdir(), "dragoman-page-"));
    scripts.forEach((m, i) => {
      const file = join(dir, `${i}.${/type="module"/.test(m[1]) ? "mjs" : "js"}`);
      writeFileSync(file, m[2]);
      execFileSync(process.execPath, ["--check", file], { stdio: "pipe" });
    });
  });
}
