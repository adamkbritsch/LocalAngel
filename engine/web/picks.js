// What he switched himself on one film's page: a whole kind, or a single entry. Every other entry stands
// where the film's level starts it (`default`, plan.starts), which a level's change moves and he need not
// have touched. Plain values and pure functions.

export const total = (g) => Math.max((g.tags || []).length, g.count || 0);
export const onAction = (g) => (g.actions || []).find((a) => a !== "keep") || "filter";

/// As the engine has them (plan_view's `plan`).
export const fromPlan = (plan) => ({ kinds: { ...((plan || {}).groups || {}) }, singles: { ...((plan || {}).tags || {}) } });

const starts = (g, t) => t.default || g.default || "keep";
const entryOf = (p, g, t) => p.singles[t.id] || p.kinds[g.key] || starts(g, t);
export const isOn = (p, g, t) => entryOf(p, g, t) !== "keep";

export function onCount(p, g) {
  const tags = g.tags || [];
  if (!tags.length) return (p.kinds[g.key] || g.default || "keep") !== "keep" ? g.count || 0 : 0;
  return tags.reduce((n, t) => n + (isOn(p, g, t) ? 1 : 0), 0);
}

/// true, false or "part": how a switch over `all` entries stands with `on` of them on. Pressed, one that is
/// partly on goes on whole, and the next press takes it all off.
export const stands = (on, all) => (on === 0 ? false : on < all ? "part" : true);

/// A kind that stands where the level starts it is one he did not switch.
function tidy(p, g) {
  const tags = g.tags || [];
  if (!(tags.length ? tags.every((t) => entryOf(p, g, t) === starts(g, t)) : p.kinds[g.key] === (g.default || "keep"))) return p;
  const next = { kinds: { ...p.kinds }, singles: { ...p.singles } };
  delete next.kinds[g.key];
  for (const t of tags) delete next.singles[t.id];
  return next;
}

/// A kind's own switch sets every entry under it, as VidAngel's does.
export function setKind(p, g, on) {
  const singles = { ...p.singles };
  for (const t of g.tags || []) delete singles[t.id];
  return tidy({ kinds: { ...p.kinds, [g.key]: on ? onAction(g) : "keep" }, singles }, g);
}

export function setEntry(p, g, t, on) {
  const want = on ? onAction(g) : "keep";
  const singles = { ...p.singles };
  if (want === (p.kinds[g.key] || starts(g, t))) delete singles[t.id]; else singles[t.id] = want;
  return tidy({ kinds: { ...p.kinds }, singles }, g);
}

const flat = (o) => Object.keys(o).sort().map((k) => k + "=" + o[k]).join("|");
export const equal = (a, b) => flat(a.kinds) === flat(b.kinds) && flat(a.singles) === flat(b.singles);

/// VidAngel marks time in six-second slots: an entry runs from the start of its first to the end of
/// its last.
export const SLOT_S = 6;
export const endOf = (t) => Math.max(t.end ?? t.start ?? 0, t.start ?? 0) + SLOT_S;

/// How long the screen is black for these [from, to] stretches. Scenes under different headings
/// overlap, and the screen is black once for the stretch.
export function covered(spans) {
  let sum = 0, end = -Infinity;
  for (const [a, b] of [...spans].sort((x, y) => x[0] - y[0])) {
    if (a > end) { sum += b - a; end = b; } else if (b > end) { sum += b - end; end = b; }
  }
  return sum;
}

/// Two black screens of scenes a slot apart are one: what is between them is black too (edges.joined). In
/// VidAngel's times the hole is a whole slot.
const joined = (spans) => {
  const out = [];
  for (const [a, b] of [...spans].sort((x, y) => x[0] - y[0])) {
    const last = out[out.length - 1];
    if (last && a - last[1] <= SLOT_S) last[1] = Math.max(last[1], b); else out.push([a, b]);
  }
  return out;
};

/// How many of a row's words are in the picture: all of them, and the ones that are on. A flag is no word.
export const seenIn = (p, g) => {
  const seen = (g.tags || []).filter((t) => t.seen && !t.symbol);
  return { all: seen.length, on: seen.filter((t) => isOn(p, g, t)).length };
};

/// What the edition will be with the switches as they stand: {black: seconds, words, seen, sounds}.
export function outcome(p, groups) {
  const spans = [], flags = [];
  let words = 0, seen = 0, sounds = 0;
  for (const g of groups) {
    if (g.kind === "scene") {
      for (const t of g.tags || []) if (isOn(p, g, t)) spans.push([t.start || 0, endOf(t)]);
    } else if (g.kind === "sound") sounds += onCount(p, g);
    else {
      // One that is in the picture is muted too only where it is also said.
      const silent = (g.tags || []).filter((t) => t.seen && !t.said && isOn(p, g, t)).length;
      for (const t of g.tags || []) if (t.symbol && isOn(p, g, t)) flags.push([t.start || 0, endOf(t)]);
      seen += seenIn(p, g).on; words += onCount(p, g) - silent;
    }
  }
  return { black: covered([...joined(spans), ...flags]), words, seen, sounds };
}
