// @ts-check
// What the page decides without touching the DOM, so `node --test` can run it.

/** Which of the page's faces to show. @param {{phase: string} | null} state @param {boolean} connected */
export function view(state, connected) {
  if (!connected) return "gone";
  if (!state) return "loading";
  return { "need-setup": "setup", installing: "installing", failed: "failed" }[state.phase] || "main";
}

/** @param {{bytes: number} | null} plan @param {{total_done?: number, path?: string, kind?: string} | null} last */
export function progress(plan, last) {
  const total = plan ? plan.bytes : 0;
  const done = last && typeof last.total_done === "number" ? last.total_done : 0;
  return {
    fraction: total > 0 ? Math.min(1, done / total) : 0, done, total, file: last && last.path ? last.path : "",
    waiting: last && last.kind === "retry" ? last.reason || "" : "",   // why nothing moves, while a download is retried
  };
}

/**
 * Seconds left, from the bytes that arrived in the last 30 s; null while there is too little to say.
 * @param {[number, number][]} samples [seconds, bytes done], oldest first @param {number} total
 */
export function eta(samples, total) {
  if (samples.length < 2) return null;
  const [t1, d1] = samples[samples.length - 1];
  const first = samples.find(([t]) => t1 - t <= 30) || samples[0];
  const [t0, d0] = first;
  if (t1 - t0 < 3 || d1 <= d0) return null;
  return (total - d1) / ((d1 - d0) / (t1 - t0));
}

/** @param {number} bytes */
export function human(bytes) {
  return bytes >= 1e9 ? `${(bytes / 1e9).toFixed(1)} GB` : `${Math.round(bytes / 1e6)} MB`;
}

/** @param {number} seconds @param {boolean} zh */
export function duration(seconds, zh) {
  const m = Math.round(seconds / 60);
  if (m < 1) return zh ? "不到 1 分钟" : "under a minute";
  if (m < 60) return zh ? `约 ${m} 分钟` : `about ${m} min`;
  const h = Math.floor(m / 60), rest = m % 60;
  return zh ? `约 ${h} 小时 ${rest} 分钟` : `about ${h} h ${rest} min`;
}

/** @param {{phase: string, busy?: string | null} | null} state @param {string} session "idle" | "asking" | "loading" | "running" */
export function canStart(state, session) {
  return !!state && state.phase === "ready" && session === "idle" && !state.busy;
}

/** The direction can change before a session and while one runs, not while its models load. */
export function canSwitch(session) {
  return session === "idle" || session === "running";
}

/**
 * The two columns. A partial is replaced by the next partial or by its final.
 * @param {{heard: string[], partial: string, spoken: string[]}} tr @param {{kind: string, text?: string}} ev
 */
export function apply(tr, ev) {
  const text = (ev.text || "").trim();
  if (ev.kind === "partial") return { ...tr, partial: text };
  if (ev.kind === "final") return { ...tr, heard: text ? [...tr.heard, text] : tr.heard, partial: "" };
  if (ev.kind === "interp" && text) return { ...tr, spoken: [...tr.spoken, text] };
  return tr;
}

/** The latest event over what is known: a retry or an unpack carries no total_done, and the bar must not fall to zero. */
export function merge(last, ev) {
  return { ...(last || {}), ...ev };
}

/** Units of speech as one paragraph: a space between two only where neither side is Chinese. @param {string[]} units */
export function joined(units) {
  const han = (c) => /[\u3000-\u303f\u4e00-\u9fff\uff00-\uffef]/.test(c);
  return units.reduce((out, u) => (out && !han(out[out.length - 1]) && !han(u[0]) ? `${out} ${u}` : out + u), "");
}

// ---- the file page ----

/**
 * Which face of the file page. @param {any} state the service's snapshot
 * @param {{uploading?: boolean, opened?: string | null}} local what this tab is doing
 */
export function fileView(state, local) {
  if (local.uploading) return "upload";
  const job = state.job;
  if (job && job.state === "running") return "run";
  if (local.opened) return "done";
  if (job && job.state === "failed") return "failed";
  if (!state.file_ready) return "notready";
  return "empty";
}

// The share of a job's time each stage takes, measured on the fixtures and a 10-minute talk
// (docs/TECH-STACK.md): listening is most of it, translating almost nothing.
const STAGES = [["transcribe", 0.6], ["translate", 0.05], ["synthesize", 0.35], ["align", 0]];

/** 0..1 over the whole job. @param {{stage: string, done: number, total: number}} job */
export function jobFraction(job) {
  let before = 0;
  for (const [name, share] of STAGES) {
    if (name === job.stage) return Math.min(1, before + (job.total > 0 ? share * Math.min(1, job.done / job.total) : 0) + (name === "align" && job.done ? 1 - before : 0));
    before += share;
  }
  return 0;
}

/**
 * Seconds left, or null while there is too little to go by: from how fast the stage under way is
 * going (a retry starts part-way, so the time since the start says nothing), the later stages by their share.
 * @param {{stage: string, done: number, total: number, elapsed: number, stage_elapsed?: number}} job
 */
export function jobEta(job) {
  const i = STAGES.findIndex(([name]) => name === job.stage);
  if (i < 0 || !(job.total > 0) || !STAGES[i][1]) return null;
  const p = Math.min(1, job.done / job.total), spent = job.stage_elapsed ?? job.elapsed;
  if (p < 0.05 || spent < 10) return null;
  const whole = spent / p, later = STAGES.slice(i + 1).reduce((sum, [, share]) => sum + share, 0);
  return Math.round(whole * (1 - p) + whole * later / STAGES[i][1]);
}

/** Index of the sentence being said at `time`, or the one just said; -1 before the first. @param {{start: number}[]} sentences */
export function cueAt(sentences, time) {
  let at = -1;
  for (let i = 0; i < sentences.length && sentences[i].start <= time; i++) at = i;
  return at;
}

/** @param {number} balance 0 = only the original, 1 = only the interpretation; both at full in the middle */
export function volumes(balance) {
  return { source: Math.min(1, 2 * (1 - balance)), interp: Math.min(1, 2 * balance) };
}

/** @param {number} seconds */
export function clock(seconds) {
  const s = Math.floor(seconds), h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60;
  const two = (n) => String(n).padStart(2, "0");
  return h ? `${h}:${two(m)}:${two(s % 60)}` : `${m}:${two(s % 60)}`;
}

/** A finished file or broadcast as text to read: the time, what was said, what it was interpreted as. */
export function transcript(sentences) {
  return sentences.map((sn) => `[${clock(sn.a)}]\n${sn.src || ""}\n${sn.text || ""}\n`).join("\n");
}

/** A file's name without its extension. @param {string} name */
export function baseName(name) {
  const dot = name.lastIndexOf(".");
  return dot > 0 ? name.slice(0, dot) : name;
}

/** @param {string} name */
export function looksLikeVideo(name) {
  return /\.(mp4|mov|m4v|mkv|webm|avi|ts|mpg|mpeg|wmv|flv)$/i.test(name);
}

// ---- the sound of the computer ----

// The level of the original under the interpretation; the same three ways as the Chrome extension.
const ORIGINAL = { duck: 0.15, mute: 0, split: 1 };

/**
 * How loud the page replays the captured sound, and whether original and interpretation go to
 * separate ears. @param {string} mode "duck" | "mute" | "split"
 * @param {boolean} ready the models are loaded: before that nothing is interpreted
 * @param {boolean} suppressed Chrome silenced the source for us (a tab); otherwise it still plays by itself
 */
export function hearing(mode, ready, suppressed) {
  if (!suppressed) return { gain: 0, split: false };
  if (!ready) return { gain: 1, split: false };
  return { gain: ORIGINAL[mode] ?? ORIGINAL.duck, split: mode === "split" };
}

// ---- glossaries ----

const HAN = /[\u3400-\u9fff]/;

/**
 * Rows pasted from a spreadsheet or a text file -> terms. A cell with Chinese characters is the
 * Chinese side, wherever it stands; with none in a line, the first cell is English and the second
 * the Chinese (a name written the same in both). @param {string} text
 * @returns {{en: string, zh: string}[]}
 */
export function pasted(text) {
  const out = [];
  for (const line of text.split(/\r?\n/)) {
    const cells = line.split("\t").map((c) => c.trim()).filter(Boolean);
    if (!cells.length || cells[0].startsWith("#")) continue;
    const [a, b = ""] = cells;
    if (HAN.test(a) && !HAN.test(b)) out.push({ en: b, zh: a });
    else out.push({ en: a, zh: b });
  }
  return out;
}

/** The rows of the editor as they would be kept: trimmed, the empty ones gone. @param {{en: string, zh: string}[]} rows */
export function kept(rows) {
  return rows.map((r) => ({ en: r.en.trim(), zh: r.zh.trim() })).filter((r) => r.en || r.zh);
}

/**
 * What a session can use of a glossary. @param {any} g an entry of state.glossaries
 * @param {string} direction the language heard @param {boolean} file a file: its recognizer takes a prompt of limited length
 * @returns {{all: number, usable: number, prompted: number | null}}
 */
export function termsFor(g, direction, file) {
  const u = (g.usable || {})[direction] || { terms: 0, prompt: 0 };
  return { all: g.terms, usable: u.terms, prompted: file && u.prompt < u.terms ? u.prompt : null };
}
