// What he switched himself on one film's page: a whole kind, a single entry, or one of the settings a level
// changes (`set`, plan.SETTINGS). Every other entry stands where its setting was moved to, else where the film's
// level starts it (`default`, plan.starts), which a level's change moves and he need not have touched. Plain values
// and pure functions.

export const total = (g) => Math.max((g.tags || []).length, g.count || 0);
export const onAction = (g) => (g.actions || []).find((a) => a !== "keep") || "filter";

/// As the engine has them (plan_view's `plan`).
export const fromPlan = (plan) => ({ kinds: { ...((plan || {}).groups || {}) }, singles: { ...((plan || {}).tags || {}) }, set: { ...((plan || {}).set || {}) } });

/// Where an entry stands that he did not switch itself (plan.stands).
function starts(p, g, t) {
  const own = t.set ? p.set[t.set] : null;
  return typeof own === "boolean" ? (own ? onAction(g) : "keep") : t.default || g.default || "keep";
}
const entryOf = (p, g, t) => p.singles[t.id] || p.kinds[g.key] || starts(p, g, t);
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
  if (!(tags.length ? tags.every((t) => entryOf(p, g, t) === starts(p, g, t)) : p.kinds[g.key] === (g.default || "keep"))) return p;
  const next = { ...p, kinds: { ...p.kinds }, singles: { ...p.singles } };
  delete next.kinds[g.key];
  for (const t of tags) delete next.singles[t.id];
  return next;
}

/// A kind's own switch sets every entry under it, as VidAngel's does.
export function setKind(p, g, on) {
  const singles = { ...p.singles };
  for (const t of g.tags || []) delete singles[t.id];
  return tidy({ ...p, kinds: { ...p.kinds, [g.key]: on ? onAction(g) : "keep" }, singles }, g);
}

export function setEntry(p, g, t, on) {
  const want = on ? onAction(g) : "keep";
  const singles = { ...p.singles };
  if (want === (p.kinds[g.key] || starts(p, g, t))) delete singles[t.id]; else singles[t.id] = want;
  return tidy({ ...p, kinds: { ...p.kinds }, singles }, g);
}

/// How one setting `s` ({key, at: the levels it is on at}) stands: as its entries do, and where the film has none, as it was put
/// itself or as `level` has it. {all, on, is: true, false or "part"}.
export function settingOf(p, groups, s, level) {
  let all = 0, on = 0;
  for (const g of groups) for (const t of g.tags || []) if (t.set === s.key) { all += 1; if (isOn(p, g, t)) on += 1; }
  return { all, on, is: all ? stands(on, all) : p.set[s.key] ?? s.at.includes(level) };
}

/// Moves every entry under the setting, and takes back what he had switched there singly. A kind he had switched
/// whole keeps its other entries as they stood.
export function moveSetting(p, groups, s, on, level) {
  const next = { kinds: { ...p.kinds }, singles: { ...p.singles }, set: { ...p.set } };
  if (on === s.at.includes(level)) delete next.set[s.key]; else next.set[s.key] = on;
  for (const g of groups) {
    const tags = g.tags || [];
    if (!tags.some((t) => t.set === s.key)) continue;
    const was = g.key in p.kinds;
    delete next.kinds[g.key];
    for (const t of tags) {
      if (t.set === s.key) delete next.singles[t.id];
      else if (was) { const a = entryOf(p, g, t); if (a === starts(next, g, t)) delete next.singles[t.id]; else next.singles[t.id] = a; }
    }
  }
  return next;
}

/// The level whose wording a line gets (plan.wording).
export const wording = (p, level) => p.set.wording ?? level;
export function setWording(p, to, level) {
  const { wording: _, ...set } = p.set;
  return { ...p, set: to === level ? set : { ...set, wording: to } };
}

/// Once a level is picked: every setting stands where that level has it (plan.leveled). The list's switches stay.
export const leveled = (p) => ({ ...p, set: {} });

const flat = (o) => Object.keys(o).sort().map((k) => k + "=" + o[k]).join("|");
export const equal = (a, b) => flat(a.kinds) === flat(b.kinds) && flat(a.singles) === flat(b.singles) && flat(a.set) === flat(b.set);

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
