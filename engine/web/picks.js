// The filter switches of one film as they stand on the page: one action per kind of thing, plus the
// single entries set against their kind. Plain values and pure functions.

export const total = (g) => Math.max((g.tags || []).length, g.count || 0);
export const onAction = (g) => (g.actions || []).find((a) => a !== "keep") || "filter";

/// As the engine has them.
export function fromGroups(groups) {
  const p = { kinds: {}, singles: {} };
  for (const g of groups || []) {
    const c = g.choice || g.default || "keep";
    p.kinds[g.key] = c;
    for (const t of g.tags || []) if ((t.choice || c) !== c) p.singles[t.id] = t.choice;
  }
  return p;
}

export const kindOf = (p, g) => p.kinds[g.key] || g.choice || g.default || "keep";
const entryOf = (p, g, t) => p.singles[t.id] || kindOf(p, g);
export const isOn = (p, g, t) => entryOf(p, g, t) !== "keep";

export function onCount(p, g) {
  const tags = g.tags || [];
  if (!tags.length) return kindOf(p, g) !== "keep" ? g.count || 0 : 0;
  return tags.reduce((n, t) => n + (isOn(p, g, t) ? 1 : 0), 0);
}

/// A kind's own switch sets every entry under it, as VidAngel's does.
export function setKind(p, g, on) {
  const singles = { ...p.singles };
  for (const t of g.tags || []) delete singles[t.id];
  return { kinds: { ...p.kinds, [g.key]: on ? onAction(g) : "keep" }, singles };
}

export function setEntry(p, g, t, on) {
  const want = on ? onAction(g) : "keep";
  const singles = { ...p.singles };
  if (want === kindOf(p, g)) delete singles[t.id]; else singles[t.id] = want;
  const next = { kinds: { ...p.kinds }, singles };
  // Every entry now says the same thing: that is the kind's switch, not so many exceptions to it.
  const tags = g.tags || [];
  if (tags.length && tags.every((x) => entryOf(next, g, x) === want)) {
    next.kinds[g.key] = want;
    for (const x of tags) delete singles[x.id];
  }
  return next;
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

/// What the edition will be with the switches as they stand: {black: seconds, words, sounds}.
export function outcome(p, groups) {
  const spans = [];
  let words = 0, sounds = 0;
  for (const g of groups) {
    if (g.kind === "scene") {
      for (const t of g.tags || []) if (isOn(p, g, t)) spans.push([t.start || 0, endOf(t)]);
    } else if (g.kind === "sound") sounds += onCount(p, g);
    else words += onCount(p, g);
  }
  return { black: covered(spans), words, sounds };
}
