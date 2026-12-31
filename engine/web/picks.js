// What he switched himself on one film's page: a whole kind, a single entry, one of the settings a level changes
// (`set`, plan.SETTINGS), or the Trust toggle beside the level (`set.trust`, there only where it is off). Every other
// entry stands where its setting was moved to, else where the film's level starts it (`default`, plan.starts), which a
// level's change moves and he need not have touched. Plain values and pure functions.

/// The positions between Shown and Censored: the engine decides for each entry by how bad it is for that rating, whatever the
/// film's level is (plan.judged). Its answers are on the entries: `judged` is the rating the level starts one on, "PG-13" and
/// "PG" say what each does with it and `plain` what is done without, each only where it is not the default.
export const RATED = ["PG-13", "PG"];
export const isRated = (at) => RATED.includes(at);
/// The rating the toggle beside the levels puts a switch on: the level's own. G is none, and PG is the nearest to it.
export const ratingOf = (level) => (isRated(level) ? level : "PG");

export const total = (g) => Math.max((g.tags || []).length, g.count || 0);
export const onAction = (g) => (g.actions || []).find((a) => a !== "keep") || "filter";

/// Is an entry a rating's own to decide: a scene the film's reading answers for (`open` before, `why` after it), standing on
/// one? What he sets there by hand is kept even where the estimate says the same.
const given = (p, g, t) => !t.locked && (!!t.open || t.why !== undefined) && (g.key in p.kinds ? isRated(p.kinds[g.key]) : !!weighed(p, t));
export const byRating = (p, g, t) => given(p, g, t) && !(t.id in p.singles);
/// Not decided yet: that happens while the film is processed, and what its switches say until then is an estimate.
export const undecided = (p, g, t) => !!t.open && byRating(p, g, t);
export const openIn = (p, groups, key) => groups.some((g) => (g.tags || []).some((t) => (key === undefined || t.set === key) && undecided(p, g, t)));

/// As the engine has them (plan_view's `plan`).
export const fromPlan = (plan) => ({ kinds: { ...((plan || {}).groups || {}) }, singles: { ...((plan || {}).tags || {}) }, set: { ...((plan || {}).set || {}) } });

/// The rating an entry stands on by its setting, or null.
function weighed(p, t) {
  const own = t.set ? p.set[t.set] : undefined;
  return isRated(own) ? own : own === undefined && t.judged && p.set.trust !== false ? t.judged : null;
}

/// Where an entry stands that he did not switch itself (plan.stands).
function starts(p, g, t) {
  const own = t.set ? p.set[t.set] : undefined;
  if (typeof own === "boolean") return own ? onAction(g) : "keep";
  const by = weighed(p, t);
  return (by ? t[by] : t.judged ? t.plain : null) || t.default || g.default || "keep";
}
const kindOf = (p, g, t) => (isRated(p.kinds[g.key]) ? (t && t[p.kinds[g.key]]) || (t || g).default || "keep" : p.kinds[g.key]);
/// One that is `locked` (plan.locked) stands on its filter, whatever is set for it or above it.
const entryOf = (p, g, t) => (t.locked ? onAction(g) : p.singles[t.id] || kindOf(p, g, t) || starts(p, g, t));
export const isOn = (p, g, t) => entryOf(p, g, t) !== "keep";

export function onCount(p, g) {
  const tags = g.tags || [];
  if (!tags.length) return (kindOf(p, g) || g.default || "keep") !== "keep" ? g.count || 0 : 0;
  return tags.reduce((n, t) => n + (isOn(p, g, t) ? 1 : 0), 0);
}

/// true, false or "part": how a switch over `all` entries stands with `on` of them on. Pressed, one that is
/// partly on goes on whole, and the next press takes it all off.
/// Is most of this heard (a word, a sound), or seen (a scene, a word that only stands in the picture)? As many of each are
/// seen, and so is nothing at all. `key`: only what stands under that setting.
export function mostlyHeard(groups, key) {
  let more = 0;
  for (const g of groups) {
    for (const t of g.tags || []) if (key === undefined || t.set === key) more += heardOne(g, t) ? 1 : -1;
    if (key === undefined && !(g.tags || []).length) more += total(g) * (g.kind === "scene" ? -1 : 1);
  }
  return more > 0;
}
export const heardOne = (g, t) => g.kind !== "scene" && (!t.seen || !!t.said);

export const stands = (on, all) => (on === 0 ? false : on < all ? "part" : true);

/// The rating a kind stands on by the settings its entries are under. Null where they stand on none, or not all on one.
const starting = (p, g) => { const by = [...new Set((g.tags || []).filter((t) => t.set && !t.locked).map((t) => weighed(p, t)))]; return by.length === 1 ? by[0] : null; };

/// Is there nothing in a kind that a switch could move?
export const immovable = (g) => (g.tags || []).length > 0 && g.tags.every((t) => t.locked);

/// The position of a kind: true, false or one of RATED, as he put it or as all its entries stand. Null where they differ.
export function rowOf(p, g) {
  if (immovable(g)) return true;
  if (g.key in p.kinds) return isRated(p.kinds[g.key]) ? p.kinds[g.key] : p.kinds[g.key] !== "keep";
  const on = onCount(p, g);
  return starting(p, g) ?? (on === 0 ? false : on === total(g) ? true : null);
}

/// A kind that stands where the level starts it is one he did not switch. Censored where a rating censors all of it is not that.
function tidy(p, g) {
  const tags = g.tags || [];
  if (g.key in p.kinds && (isRated(p.kinds[g.key]) ? p.kinds[g.key] : null) !== starting(p, g)) return p;
  if (!(tags.length ? tags.every((t) => t.locked || entryOf(p, g, t) === starts(p, g, t) && !(t.id in p.singles && given(p, g, t))) : p.kinds[g.key] === (g.default || "keep"))) return p;
  const next = { ...p, kinds: { ...p.kinds }, singles: { ...p.singles } };
  delete next.kinds[g.key];
  for (const t of tags) delete next.singles[t.id];
  return next;
}

/// A kind's own switch sets every entry under it, as VidAngel's does. `to`: true, false or one of RATED.
export function setKind(p, g, to) {
  const singles = { ...p.singles };
  for (const t of g.tags || []) delete singles[t.id];
  return tidy({ ...p, kinds: { ...p.kinds, [g.key]: isRated(to) ? to : to ? onAction(g) : "keep" }, singles }, g);
}

/// A shelf's: every kind on it. Where they differ `is` is null and `some` has the positions there are.
export const setShelf = (p, rows, to) => rows.reduce((x, g) => setKind(x, g, to), p);
export function shelfOf(p, rows) {
  const at = rows.map((g) => rowOf(p, g)), some = [...new Set(at)];
  return some.length === 1 && some[0] !== null ? { is: some[0], some: [] } : { is: null, some: some.map((x) => x ?? true) };
}

export function setEntry(p, g, t, on) {
  if (t.locked) return p;
  const want = on ? onAction(g) : "keep";
  const singles = { ...p.singles };
  if (!given(p, g, t) && want === (kindOf(p, g, t) || starts(p, g, t))) delete singles[t.id]; else singles[t.id] = want;
  return tidy({ ...p, kinds: { ...p.kinds }, singles }, g);
}

/// A press on one of an entry's two sides puts it there by hand. The side it was put on, pressed again, gives it back.
export function pressEntry(p, g, t, on) {
  if (t.locked) return p;
  if (undecided(p, g, t) || isOn(p, g, t) !== on) return setEntry(p, g, t, on);
  if (!(t.id in p.singles)) return p;
  const singles = { ...p.singles };
  delete singles[t.id];
  return tidy({ ...p, kinds: { ...p.kinds }, singles }, g);
}

/// Where `level` starts a setting `s` ({key, starts, without: {level: true, false or one of RATED}}, plan.started), by the toggle.
const startOf = (p, s, level) => ((p.set.trust === false ? s.without : s.starts) || {})[level];

/// How one setting stands: {all, on, about: `on` is an estimate, is: true, false or one of RATED}. It is where it was put, whatever single entries were
/// switched under it: `on` of `all` says the rest. Only where the kinds it is made of were all switched whole, and alike,
/// does it stand as they do.
export function settingOf(p, groups, s, level) {
  let all = 0, on = 0;
  const whole = new Set();
  for (const g of groups) for (const t of g.tags || []) if (t.set === s.key) { all += 1; if (isOn(p, g, t)) on += 1; if (!t.locked) whole.add(g.key in p.kinds && !(t.id in p.singles) ? rowOf(p, g) : null); }
  const [alike] = whole;
  return { all, on, about: openIn(p, groups, s.key), is: whole.size === 1 && alike !== null ? alike : p.set[s.key] ?? startOf(p, s, level) ?? false };
}

/// Moves every entry under the setting, and takes back what he had switched there singly. A kind he had switched
/// whole keeps its other entries as they stood.
export function moveSetting(p, groups, s, on, level) {
  const next = { kinds: { ...p.kinds }, singles: { ...p.singles }, set: { ...p.set } };
  if (on === startOf(p, s, level)) delete next.set[s.key]; else next.set[s.key] = on;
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

/// The toggle beside the level, over the settings that start on a rating at any level: true, false or "part". Null in a film
/// that has nothing under them.
const five = (settings) => settings.filter((s) => Object.values(s.starts || {}).some(isRated));
export function trustIs(p, groups, settings, level) {
  const at = five(settings).map((s) => isRated(settingOf(p, groups, s, level).is));
  return at.length ? stands(at.filter(Boolean).length, at.length) : null;
}

/// On: each of them that stands on no rating goes to the level's. Off: nothing is judged any more, so what was put on one by hand
/// goes back as well. Every other switch stays, and so does the wording, which is called by a level too.
export function trustAll(p, groups, settings, on, level) {
  const { trust: _, ...set } = p.set;
  if (on) return five(settings).reduce((x, s) => (isRated(settingOf(x, groups, s, level).is) ? x : moveSetting(x, groups, s, ratingOf(level), level)), { ...p, set });
  const rest = (o) => Object.fromEntries(Object.entries(o).filter(([k, v]) => k === "wording" || !isRated(v)));
  return { ...p, kinds: rest(p.kinds), set: { ...rest(set), ...(settings.some((s) => isRated((s.starts || {})[level])) && { trust: false }) } };
}

/// The level whose wording a line gets (plan.wording).
export const wording = (p, level) => p.set.wording ?? level;
export function setWording(p, to, level) {
  const { wording: _, ...set } = p.set;
  return { ...p, set: to === level ? set : { ...set, wording: to } };
}

/// Once a level is picked: every switch stands where that level has it, the toggle too (plan.leveled). The single entries he
/// switched stay.
export const leveled = (p) => ({ ...p, kinds: {}, set: {} });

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
