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

/** @param {{phase: string} | null} state @param {string} session "idle" | "asking" | "loading" | "running" */
export function canStart(state, session) {
  return !!state && state.phase === "ready" && session === "idle";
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
