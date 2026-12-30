// What the engine says and what is sent to it. The engine holds everything; this page is a view of
// it. Nothing is kept in the browser.

import { filmKey, phaseOf, sentence } from "./words.js";

export const store = {
  state: {}, link: "looking", refused: null, notice: null, preflight: null, checking: false, skew: 0,
  // Where a film was just added or opened from another page, before the poll that lists it.
  expects: null,
};

let drawn = false, drawer = () => {};
export const onDraw = (f) => { drawer = f; };
/// Draw soon, once, however many asked. Not on an animation frame: a page in the background has none.
export function draw() {
  if (drawn) return;
  drawn = true;
  queueMicrotask(() => { drawn = false; drawer(); });
}

export const auto = () => store.state.automation || {};
export const films = () => store.state.queue || [];
export const settings = () => store.state.settings || {};
export const isRunning = () => auto().running === true;
export const now = () => Date.now() / 1000 + store.skew;
export const since = (epoch) => (epoch ? Math.max(0, now() - epoch) : 0);

export function isCurrent(f) {
  const c = auto().current;
  if (!isRunning() || !c || c.length < 2) return false;
  return f.remote_path ? f.remote_path === c[1] : f.source_name === c[1].split("/").pop();
}
export const phase = (f) => phaseOf(f, isCurrent(f));
export const visionaryHere = () => !!(store.state.visionary || {}).present;
export const visionaryPaused = () => isRunning() && !!auto().current && !!(auto().lease || {}).held;
/// A protection switched off: the settings button comes forward, so it is never forgotten.
export const protectionOff = () => settings().plex_throttle === false || (visionaryHere() && settings().yield_to_visionary === false);

/// Why nothing below is certain, or null while the engine answers.
export function linkLine() {
  switch (store.link) {
    case "up": return null;
    case "looking": return "Asking the engine.";
    case "refused": return store.refused ? sentence(store.refused) : "The engine did not let this device in. It opens for its owner’s own Tailscale devices.";
    case "unreadable": return "The engine answered in a way this page cannot read. Load the page again.";
    default: return navigator.onLine === false ? "This device is offline." : "The engine cannot be reached. The Ally may be asleep, or Tailscale off on this device.";
  }
}

// ---- asking ----

async function ask(path, { body, wait = 30000 } = {}) {
  const r = await fetch(path, {
    method: body ? "POST" : "GET", body: body && JSON.stringify(body), cache: "no-store",
    headers: body ? { "Content-Type": "application/json" } : {}, signal: AbortSignal.timeout(wait),
  });
  let json = null;
  try { json = await r.json(); } catch { /* not an answer of the engine's */ }
  return { status: r.status, json, date: r.headers.get("Date") };
}

let asked = 0, shown = 0;
/// Polls overlap: every press asks again at once. An answer asked for before the one on screen is
/// dropped, or a switch just moved would jump back for a moment.
export async function refresh() {
  const mine = ++asked;
  let link = "offline", got = null;
  try {
    const r = await ask("/api/state", { wait: 10000 });
    link = r.status === 403 ? "refused" : r.status !== 200 ? "offline" : r.json ? "up" : "unreadable";
    // Why, in the engine's own words: a Tailscale that did not answer it for a moment is no stranger.
    if (link === "refused") store.refused = (r.json || {}).error || null;
    if (link === "up") {
      got = r.json;
      const there = Date.parse(r.date || "");
      if (there) store.skew = Math.abs(there - Date.now()) > 3000 ? (there - Date.now()) / 1000 : 0;
    }
  } catch { /* offline */ }
  if (mine < shown) return;
  shown = mine;
  const back = link === "up" && store.link !== "up";
  store.link = link;
  if (got) store.state = got;
  if (back) for (const f of comeback) f();
  if (link === "up" && !store.preflight && !store.checking) check();
  draw();
}
const comeback = [];
/// Called when the engine answers again after it did not (a deploy, a dropped connection).
export const onBack = (f) => comeback.push(f);

let timer = null;
async function poll() {
  clearTimeout(timer);
  if (document.hidden) return;                    // a phone in a pocket asks nothing
  await refresh();
  clearTimeout(timer);
  timer = setTimeout(poll, store.link === "up" ? 1500 : 3000);
}
let version = null;
/// A page added to a phone's Home Screen stays open for days: when the engine has a newer one it
/// loads itself again, unless switches have been moved and not started.
async function freshen(busy) {
  try {
    const { json } = await ask("/healthz", { wait: 8000 });
    if (!json || !json.web) return;
    if (version && version !== json.web && !busy()) location.reload();
    version = version || json.web;
  } catch { /* the poll says so */ }
}
export function start(busy) {
  document.addEventListener("visibilitychange", () => { if (!document.hidden) { poll(); freshen(busy); } });
  window.addEventListener("online", poll);
  onBack(() => freshen(busy));
  setInterval(() => { if (!document.hidden && auto().current) draw(); }, 1000);
  poll();
}

// ---- pressing ----

/// One press. null = done; otherwise why it was not, in the engine's own words where it gave any.
export async function act(path, body) {
  let why;
  try {
    const { status, json } = await ask(path, { body, wait: 60000 });
    if (status === 403) why = (json && json.error) || "the engine did not let this device in";
    else if (json && json.ok === true) why = null;
    else why = (json && (json.reason || json.error)) || "the engine did not say why";
  } catch { why = "the engine could not be reached"; }
  await refresh();
  return why;
}

/// The same, for a press with nowhere of its own to say no: the reason stands under the name.
export async function press(what, path, body) {
  const why = await act(path, body);
  const said = why ? `${what}: ${why.replace(/\.$/, "")}.` : null;
  store.notice = said;
  draw();
  if (said) setTimeout(() => { if (store.notice === said) { store.notice = null; draw(); } }, 8000);
  return why;
}

export const save = (body) => press("Not saved", "/api/settings", body);

export async function addFilm(path, tier) {
  const why = await act("/api/queue", { action: "add", remote_path: path, tier });
  if (!why) store.expects = path;
  return why;
}

export async function check() {
  store.checking = true;
  draw();
  try {
    const { status, json } = await ask("/api/preflight", { wait: 60000 });
    if (status === 200 && json && json.checks) store.preflight = json;
  } catch { /* asked again from the poll */ }
  store.checking = false;
  draw();
}

/// VidAngel's filters for one film, or null when the engine could not be asked. With `tier`: where
/// that level would start every switch; nothing is changed by asking.
export async function choices(path, tier) {
  try {
    const { status, json } = await ask("/api/plan?" + new URLSearchParams(tier ? { path, tier } : { path }), { wait: 90000 });
    return status === 200 ? json : null;
  } catch { return null; }
}

export async function browse(body) {
  try { return (await ask("/api/library", { body: { action: "browse", ...body }, wait: 60000 })).json; } catch { return null; }
}

/// Where the library is (Settings). With a body: look into a folder, or change one list. Always an answer, its
/// `reason` where it is a no.
export async function folders(body) {
  try {
    const { status, json } = await ask("/api/folders", { body, wait: 60000 });
    if (json && (status === 200 || json.reason)) return json;
    return { ok: false, reason: (json && json.error) || "The engine did not say why." };
  } catch { return { ok: false, reason: "The engine could not be reached." }; }
}

const kept = new Map();
let forgotten = 0;
/// One of VidAngel's pages, always an answer: {ok: false, reason} says why there is none. Kept a
/// minute, so going back to a page shows it at once.
export async function catalogue(query, fresh) {
  const q = new URLSearchParams(Object.entries(query).filter(([, v]) => v != null && v !== "")).toString();
  const was = kept.get(q);
  if (was && !fresh && Date.now() - was.at < 60000) return was.got;
  const at = Date.now();
  let got;
  try {
    const { status, json } = await ask("/api/catalog?" + q, { wait: 90000 });
    got = status === 200 && json ? json : { ok: false, reason: status === 403 ? (json && json.error) || "the engine did not let this device in" : "the engine could not make this page" };
  } catch { got = { ok: false, reason: "the engine could not be reached" }; }
  // One asked for before a film was added says nothing of it, whenever it comes.
  if (got.ok && at > forgotten) { kept.set(q, { at, got }); if (kept.size > 60) kept.delete(kept.keys().next().value); }
  return got;
}
/// A film was added or removed: every mark that was kept is out of date.
export const forget = () => { forgotten = Date.now(); kept.clear(); };

export const filmAt = (key) => films().find((f) => filmKey(f) === key);
export { sentence };
