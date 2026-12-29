// Which page is on. The address after # says it, so the phone's own back gesture, a bookmark and
// "Open in new tab" all work, and the engine is asked for one page only.

import { draw } from "./store.js";

export const SITE = "https://www.vidangel.com";
/// Where a title VidAngel has no filters for is asked for: on its own site, with his sign-in there.
export const REQUESTS = SITE + "/requests";

export function link(name, q) {
  const s = new URLSearchParams(Object.entries(q || {}).filter(([, v]) => v != null && v !== "")).toString();
  return "#/" + name + (s ? "?" + s : "");
}

export function here() {
  const [name, q] = location.hash.replace(/^#\/?/, "").split("?");
  return { name: name || "films", q: Object.fromEntries(new URLSearchParams(q || "")) };
}

/// `replace`: the same page saying something else (a search being typed), not a step to go back over.
export function go(name, q, replace) {
  if (replace) { history.replaceState(history.state, "", link(name, q)); draw(); }
  else location.hash = link(name, q).slice(1);
}

/// Back where he came from, or to `name` when this page was opened by itself.
export function back(name, q) {
  if (history.state && history.state.n > 1) history.back(); else go(name, q);
}

// Where each step was scrolled to: a list is found again where it was left.
const scrolls = new Map();
let step = 0, last = 0, want = null;

function arrive() {
  const n = history.state && history.state.n;
  want = n ? scrolls.get(n) || 0 : 0;
  step = n || ++last;
  if (!n) history.replaceState({ n: step }, "");
  last = Math.max(last, step);
}

/// After a draw: go to where the page was, as soon as it is long enough to have that place.
export function settle() {
  if (want == null) return;
  if (want === 0 || document.documentElement.scrollHeight - innerHeight >= want) { scrollTo(0, want); want = null; }
}

export function follow(changed) {
  history.scrollRestoration = "manual";
  arrive();
  addEventListener("hashchange", () => { arrive(); changed(); });
  addEventListener("scroll", () => { if (want == null) scrolls.set(step, scrollY); }, { passive: true });
  for (const e of ["wheel", "touchmove"]) addEventListener(e, () => { want = null; }, { passive: true });
}
