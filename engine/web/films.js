// His films: the list, and a film's page, which is VidAngel's title page with Activate in place of
// Play: it starts the processing (decided 2026-12-27; in every film's own pane since 2026-12-29). The switches are
// the page's own until then; the engine holds them from there on.

import { h, icon, pulse, spinner, bar, toggleMany, choice, three, button, note, picture, still } from "./dom.js";
import { store, draw, films, auto, isCurrent, phase, since, act, press, choices, forget, linkLine, onBack, settings } from "./store.js";
import { filmKey, shortTitle, failure, made, madeAt, sentence, duration, clock, runtime, amount, plural, timeOfDay, GLYPH, LEVELS, SETTING_SAYS, sillySays, SILLY, shotsAt, shotsSay, WORDINGS, EVERY_LEVEL, modeSays, byRating, selective, positions, leftIn, censored, sides, LATER, BY_HAND, LOCKED, starred, starredTag } from "./words.js";
import * as pick from "./picks.js";
import { go, link } from "./places.js";
import { openAdd, openRemove } from "./panels.js";

const SHELVES = ["Language", "Sex & Nudity", "Violence", "Other"];

// ---- the list ----

const stepsOf = (f) => ((f.pipeline || {}).steps || []).filter((s) => s.pass > 0 && !s.moot);
const begun = (f) => stepsOf(f).some((s) => s.status === "done" || s.status === "running");
const failedSay = (f) => { const e = (f.pipeline || {}).error; return failure((e && e.message) || f.note || f.state_detail).said; };
const afterSay = (f) => (f.after ? `Starts after ${f.after}` : "Starts next");

export function lineOf(f) {
  const p = f.pipeline || {}, mine = pages.get(filmKey(f));
  switch (phase(f)) {
    case "stopping": return "Stopping";
    case "working": return p.summary || "Starting";
    case "waiting": return `Waiting ${duration(since(p.waiting.since))}: ${p.waiting.reason || ""}`;
    case "failed": return f.cannot ? sentence(f.cannot) : failedSay(f);
    case "checking": return f.unreached ? "The filter list could not be reached; asking again" : "Looking this title up";
    case "unavailable": return f.refused ? "More than one episode in this file" : "There are no filters for this title";
    case "ready": return begun(f) ? "Stopped; it carries on from there" : (f.editions || []).length ? `${madeAt(f.editions)}. Not active` : `Not active. ${!pick.equal(mine && moved(mine) ? mine.picks : pick.fromPlan(f.plan), pick.fromPlan(null)) ? "Filters as you set them" : `Filters as ${f.tier || "PG"} sets them`}`;
    case "queued": return afterSay(f);
    default: return madeAt(f.editions);
  }
}

const runningStep = (f) => ((f.pipeline || {}).steps || []).find((s) => s.status === "running");
const fraction = (s) => (s && s.total > 0 ? Math.min(1, Math.max(0, (s.done || 0) / s.total)) : null);

/// The way to each film's page, at every width: a row says how the film stands, and its button is on its page alone.
export function filmList(selected) {
  prune();
  const all = films(), cap = store.state.max_queue || 5;
  return h("section", { class: "films", "aria-label": "Films" },
    h("div", { class: "films-head" }, h("h2", null, "Films"), store.link === "up" && h("span", null, `${all.length} of ${cap}`),
      store.link === "up" && all.length < cap && button("Add", openAdd, { glyph: "plus", cls: "quiet" })),
    all.map((f) => {
      const key = filmKey(f), ph = phase(f), cur = isCurrent(f), at = fraction(runningStep(f));
      return h("div", { key, class: "film" + (key === selected ? " chosen" : "") + (ph === "failed" ? " failed" : "") },
        h("a", { href: link("film", { path: key }), "aria-current": key === selected ? "page" : null },
          h("span", { class: "sign" }, ph === "working" ? pulse() : icon(GLYPH[ph])),
          h("span", { class: "what" }, h("b", null, shortTitle(f)), h("span", null, lineOf(f)), cur && at != null && bar(at))),
        // Hidden while it is worked on: removing a film in the middle of a pass orphans the work.
        store.link === "up" && !cur && !["pass1_running", "pass2_running"].includes(f.state) &&
          h("button", { type: "button", class: "x", "aria-label": `Remove ${shortTitle(f)}`, onclick: () => openRemove(f) }, icon("close")));
    }));
}

export function filmsPage() {
  const why = linkLine();
  if (why && !films().length) return note(why, store.link === "looking");
  if (films().length) return h("div", { class: "page narrow" }, filmList(null));
  return h("div", { class: "empty" }, icon("films"), h("h1", null, "No films yet"),
    h("p", null, "Choose a title in Browse, or add one from the NAS. It opens on its filters and its Activate button."),
    h("div", { class: "row" }, button("Browse", () => go("browse"), { lit: true }), button("Add from the NAS", openAdd)));
}

// ---- a film's page ----

const pages = new Map();
function pageOf(f) {
  const key = filmKey(f);
  if (!pages.has(key)) {
    pages.set(key, { key, view: null, loading: true, picks: pick.fromPlan(null), saved: pick.fromPlan(null), again: null, going: null, late: [],
      opened: new Set(), unfolded: null, steps: null, more: false, busy: false, refused: null, asked: null, timer: null });
  }
  return pages.get(key);
}
/// A film that was removed takes its page with it: added again it starts from its level.
function prune() {
  if (store.link !== "up") return;
  const here = new Set(films().map(filmKey));
  for (const [key, p] of pages) if (!here.has(key)) { clearTimeout(p.timer); pages.delete(key); }
}
/// Switches moved and not started, on any film: a new version of the page waits for them.
const moved = (p) => !!(p.view && p.view.matched && !pick.equal(p.picks, p.saved));
export const unsaved = () => [...pages.values()].some(moved);
/// What the engine has of a film that its page depends on: with another one the page asks again.
const held = (f) => JSON.stringify([f.tier, f.decide, f.plan, isCurrent(f), stepsOf(f).some((s) => s.key === "read" && s.status === "done")]);

async function load(p, f) {
  clearTimeout(p.timer);
  const mine = (p.turn = (p.turn || 0) + 1);
  p.loading = !p.view;
  if (!waits(f) || isCurrent(f) || p.again === f.tier) p.again = null;
  const got = f.remote_path ? await choices(f.remote_path, p.again) : { matched: false, reason: "" };
  if (mine !== p.turn) return;
  p.loading = false;
  // The level picked before the first Start is the engine's now and its switches are here: they move together.
  if (got && got.matched && p.going === got.tier) arrive(p, got.groups);
  // Asked again by itself while there is nothing to show: the engine did not answer, or VidAngel
  // did not. What is on the page stays there, switches and all.
  if (!got || got.unreachable) p.timer = setTimeout(() => { if (onScreen === p.key && !document.hidden) load(p, f); else p.asked = null; }, got ? 20000 : 4000);
  if (got) {
    // What he switched and did not start is kept when the page asks again, and at another level too: a
    // level moves only what he did not switch.
    const kept = got.matched && moved(p), had = p.view && p.picks;
    p.view = got;
    p.saved = pick.fromPlan(got.plan);
    if (!kept) {
      p.picks = p.saved;
      // A kind he switched a single entry of opens by itself: a setting nobody can see is none.
      if (!had || !pick.equal(had, p.saved)) p.opened = new Set((got.groups || []).filter((g) => (g.tags || []).some((t) => p.picks.singles[t.id])).map((g) => g.key));
    }
  }
  draw();
}
let onScreen = null;
onBack(() => { for (const p of pages.values()) p.asked = null; });

/// The settings that filter nothing: they say what stands in a sound's place, and need the sounds to be made at all.
const HOW = ["silly", "shots"];

/// Everything the page works out from the film, its filters and the switches, once a draw.
function reading(f, p) {
  const v = p.view, groups = (v && v.groups) || [], cur = isCurrent(f);
  let ph = phase(f);
  if (v) {
    // The page asked for the filters itself, and its answer is newer than the row's. No filters, no
    // Start: it would send an empty set over the ones the film was started with.
    if (ph === "checking" && v.matched) ph = "ready";
    else if (ph === "ready" && !p.loading && !v.matched) ph = v.unreachable ? "checking" : "unavailable";
  }
  const editable = !cur && !!(v && v.matched) && ["unscanned", "pass1_queued", "awaiting_review", "ready_for_pass_2", "failed", "done", "", undefined, null].includes(f.state);
  const dirty = !pick.equal(p.picks, p.saved) || !!(p.again && p.again !== f.tier);
  const steps = stepsOf(f);
  // Where he can change nothing, the page shows what the engine has, not a switch he moved too late.
  const picks = editable ? p.picks : p.saved, base = (v && v.tier) || f.tier || "PG", fill = settings().sound_fill ?? true;
  const moves = ((v && v.settings) || []).map((s) => ({ ...s, ...pick.settingOf(picks, groups, s, base) })).filter((s) => (HOW.includes(s.key) ? fill && (s.key === "silly" || s.heard) : s.all || s.heard));
  return { v, groups, cur, ph, editable, dirty, steps, picks, base, moves, trust: pick.trustIs(picks, groups, moves, base),
    another: ph === "done" && editable && (dirty || v.as_made === false),
    begun: begun(f),
    level: p.again || base,
    filtersOpen: p.unfolded ?? (ph === "ready" || ph === "failed") };
}

export function filmPage(key) {
  prune();
  const f = films().find((x) => filmKey(x) === key);
  if (!f) {
    const why = linkLine();
    if (why) return note(why, store.link === "looking");
    if (store.expects === key) return note("Adding it to your films.", true);
    return h("div", { class: "empty" }, icon("films"), h("h1", null, "This film is not in your films any more"), button("Your films", () => go("films"), { lit: true }));
  }
  if (store.expects === key) store.expects = null;
  const p = pageOf(f);
  // The switches saved for it too: Start pressed on the phone changes what the computer's page shows.
  // And what is being made is made with what the engine has.
  const id = held(f);
  onScreen = key;
  if (p.asked !== id) { p.asked = id; load(p, f); }
  const r = reading(f, p), w = (r.v && r.v.work) || {};
  const year = w.year || (r.v && r.v.year), name = w.title || shortTitle(f);
  const facts = [year && (w.title || !name.includes(year)) ? year : null, w.rating, (w.runtime || f.duration_s) > 0 && runtime(w.runtime || f.duration_s), f.dv_profile && `Dolby Vision ${f.dv_profile}`];
  const [now, thumb] = action(f, p, r);
  return h("div", { key, class: "page" + (thumb ? " startable" : "") },
    hero({ poster: w.poster_url, backdrop: w.backdrop_url, name, facts, text: w.description, more: p.more, onMore: () => { p.more = !p.more; draw(); } }, h("div", { class: "action" }, now, thumb, p.refused && h("p", { class: "bad", role: "alert" }, p.refused))),
    r.steps.length > 0 && (r.ph !== "ready" || r.begun) && !["checking", "unavailable"].includes(r.ph) && progress(f, p, r),
    r.v && r.v.matched && filters(f, p, r),
    log());
}

/// The top of a title's page: the picture, the name, the facts, three lines and "More", and what
/// can be done with it.
export function hero({ poster, backdrop, logo, name, facts, text, more, onMore, extra }, act) {
  const long = (text || "").length > 190;
  return h("header", { class: "hero" },
    backdrop && backdrop.startsWith("https://") && h("img", { class: "backdrop", key: "b", src: backdrop, alt: "", decoding: "async" }),
    picture(poster, "poster", { lazy: false }),
    h("div", { class: "about" },
      logo ? h("h1", { class: "logo" }, h("img", { src: logo, alt: name })) : h("h1", null, name),
      h("p", { class: "facts" }, facts.filter(Boolean).map((x, i) => [i > 0 && h("i", { "aria-hidden": "true" }, "·"), h("span", null, x)])),
      text && h("p", { class: "text" + (long && !more ? " cut" : "") }, text),
      long && h("button", { type: "button", class: "more", onclick: onMore }, more ? "Less" : "More"),
      extra, act));
}

/// [what is said, the bar with the button]. The bar stands under the thumb on a phone, whatever the film is
/// doing; a film that cannot be started has the reason in its place.
function action(f, p, r) {
  const wait = (text) => h("p", { class: "wait" }, spinner(), text), up = store.link === "up";
  // Gone while no engine answers, like everything else that needs one; the switches stay as set.
  const foot = (says, first) => up && h("div", { class: "startbar" }, h("div", { class: "presses" }, first, power(f, p, r.ph)), says && h("p", null, says));
  if (f.cannot && ["ready", "failed"].includes(r.ph)) return [[h("p", { class: "bad" }, sentence(f.cannot)), h("p", null, "The button is here again as soon as that has changed.")], null];
  switch (r.ph) {
    case "checking":
      return [wait(f.unreached || (r.v && r.v.unreachable) ? "The filter list could not be reached. It is asked again by itself." : "Looking this title up."), null];
    case "unavailable":
      return [h("p", null, f.refused ? sentence(f.refused) : "There are no filters for this title, so there is nothing to filter it with. LocalAngel looks again every day."), null];
    case "ready":
      if (p.loading) return [wait("Getting this film’s filters."), null];
      if (!r.v) return [wait("The engine could not be asked for this film’s filters. Asking again."), null];
      return [r.begun && h("p", null, r.dirty ? "Stopped. The filters below have changed since." : "Stopped. It carries on from there."), foot(outcomeLine(p, r))];
    case "queued":
      if (r.dirty && r.editable) return [h("p", null, `${afterSay(f)}. The filters below have changed since it was activated.`),
        foot(outcomeLine(p, r), button("Apply filters", () => begin(f, p), { lit: true, glyph: "check", busy: p.busy, cls: "start" }))];
      return [null, foot(`${afterSay(f)}.`)];
    case "working": case "waiting": case "stopping":
      return [nowDoing(f, r), foot(null)];
    case "failed":
      return [[h("p", { class: "bad" }, failedSay(f)), (!r.v || r.v.unreachable) && wait("Getting this film’s filters.")], r.v && r.v.matched && foot(outcomeLine(p, r))];
    default: {
      const m = made(f.state_detail);
      return [[h("p", { class: "good" }, icon("done"), m.said), m.file && h("p", { class: "file" }, starredTag(m.file)),
        r.another && h("p", null, (r.dirty ? "" : "What this level filters has changed since the edition was made. ") + "Activate makes another edition.")], r.another && foot(outcomeLine(p, r))];
    }
  }
}

function nowDoing(f, r) {
  const s = runningStep(f), at = fraction(s), w = (f.pipeline || {}).waiting;
  return h("div", { class: "doing" },
    f.tier && h("p", null, `Making the ${f.tier} edition`),
    h("p", { class: "step" }, r.ph === "waiting" ? icon("wait") : pulse(), h("b", null, (s && s.title) || "Starting"),
      at != null && h("span", null, `${Math.round(at * 100)}%`), r.ph === "working" && s && s.eta_seconds != null && h("span", null, `about ${duration(s.eta_seconds)} left`)),
    at != null && bar(at, "wide"),
    r.ph === "waiting" && h("p", null, `Waiting ${duration(since(w.since))}: ${w.reason || ""}`));
}

/// What the edition will be, before any of it is made.
function outcomeLine(p, r) {
  const o = pick.outcome(r.picks, r.groups), parts = [], about = pick.openIn(r.picks, r.groups);
  if (o.black > 0) parts.push(`black screen for ${about ? "about" : "up to"} ${duration(o.black)}`);
  if (o.words > 0) parts.push(`${plural(o.words, "word")} muted`);
  if (o.seen > 0) parts.push(`${plural(o.seen, "word")} covered in the picture`);
  if (o.sounds > 0) parts.push(`${plural(o.sounds, "other sound")} muted`);
  if (!parts.length) return about ? "What is censored is decided during processing." : "Nothing is censored: the edition would be the film as it is.";
  const said = parts.join(", ");
  return said[0].toUpperCase() + said.slice(1) + "." + (o.black || o.seen ? (o.words || o.sounds ? "" : " No word is muted.") : about ? "" : " The picture is untouched.");
}

/// The film's own button, on its page and nowhere else: Activate starts it with the switches as they stand there,
/// or puts it in line behind the film that is being made; Deactivate stops this film alone.
function power(f, p, ph) {
  const on = ["queued", "working", "waiting"].includes(ph), busy = p.busy || (ph === "stopping" && "Stopping"), name = busy || (on ? "Deactivate" : "Activate");
  return button(name, () => (busy ? null : on ? halt(f, p) : begin(f, p)), { lit: !on && ph !== "stopping", glyph: "power", busy, cls: "start" });
}

async function halt(f, p) {
  p.busy = "Stopping"; p.refused = null; draw();
  const why = await act("/api/stop", { remote_path: f.remote_path });
  p.busy = null;
  p.refused = why && `It was not deactivated: ${why.replace(/\.$/, "")}.`;
  draw();
}

async function begin(f, p) {
  if (p.busy || !f.remote_path) return;
  // The engine's switches have changed (another device) and the page has no answer yet: those are the ones.
  const open = p.view && p.view.matched && (p.asked === held(f) || moved(p)), groups = open ? p.view.groups : [];
  // Only what he switched: the rest is the level's, decided for each entry where the film is scanned.
  // A level pressed a moment ago goes with it, though the page does not show its switches yet.
  const sent = !open ? pick.fromPlan(f.plan) : p.going ? there(p, groups) : p.picks, tier = open && waits(f) && (p.going || p.again);
  const body = { remote_path: f.remote_path, plan: { groups: sent.kinds, tags: sent.singles, set: sent.set, rule: open ? p.view.rule : (f.plan || {}).rule } };
  if (tier) body.tier = tier;
  p.busy = "Activating"; p.refused = null; draw();
  if (await p.posting) { p.busy = null; draw(); return; }
  const why = await act("/api/start", body);
  p.busy = null;
  p.refused = why && `It was not activated: ${why.replace(/\.$/, "")}.`;
  if (!why) { p.saved = sent; p.again = null; p.unfolded = null; forget(); }
  draw();
}

/// Is a level picked here the page's until Start, as the switches are? On a film that was started or is finished,
/// yes: its scan was made at a level, and only Start has it scanned again. Before the first Start it is the engine's.
const waits = (f) => !!f.plan || phase(f) === "done";

async function setLevel(f, p, tier) {
  if (p.going === tier) return;
  p.refused = null;
  p.pickedAt = Date.now();
  // Until the engine has answered, the level pressed is only marked: it, its settings and the list move in one draw.
  p.going = tier; p.late = []; draw();
  const mine = waits(f);
  if (!mine) {
    p.again = null;
    const posting = p.posting = press("The level was not changed", "/api/queue", { action: "tier", remote_path: f.remote_path, tier });
    const why = await posting;
    if (p.posting === posting) p.posting = null;
    if (why) { if (p.going === tier) { p.going = null; draw(); } return; }
    if (p.going !== tier) return;
  }
  const got = await choices(f.remote_path, tier);
  if (p.going !== tier) return;
  if (!got || !got.matched) { p.going = null; p.refused = `The engine could not be asked where ${tier} starts the switches.`; draw(); return; }
  if (mine) { p.again = tier; p.unfolded = true; }
  p.view = { ...p.view, groups: got.groups, tier: got.tier };
  arrive(p, got.groups);
  draw();
}

/// The switches at the level on its way: its own settings, then what he moved after he pressed it.
const there = (p, groups) => p.late.reduce((x, make) => make(x, groups, p.going), pick.leveled(p.picks));
function arrive(p, groups) {
  p.picks = there(p, groups);
  p.going = null; p.late = [];
}

/// The level it already stands on, pressed again: everything he switched goes back to that level's own (user-dictated
/// 2026-12-29). Not in the moment he picked it: a finger's double tap comes as two single ones.
function reset(f, p, level) {
  if (p.going && waits(f)) { p.going = null; p.late = []; draw(); return; }        // he stays where he is
  if (p.going) return setLevel(f, p, level);                                       // the other one is the engine's already
  if (Date.now() - (p.pickedAt || 0) < 600) return;
  p.picks = pick.fromPlan(null); p.refused = null;
  draw();
}

// ---- the filters ----

function filters(f, p, r) {
  const all = r.groups.reduce((n, g) => n + pick.total(g), 0), on = r.groups.reduce((n, g) => n + pick.onCount(r.picks, g), 0);
  return h("section", { class: "card filters" },
    h("div", { class: "card-head" }, h("h2", null, "Filters"),
      h("span", null, (!r.editable ? `Started from ${(r.v && r.v.tier) || f.tier} · ` : "") + censored({ on, all, about: pick.openIn(r.picks, r.groups) })),
      r.ph !== "ready" && button(r.filtersOpen ? "Hide" : "Show", () => { p.unfolded = !r.filtersOpen; draw(); }, { cls: "quiet", glyph: r.filtersOpen ? "up" : "down" })),
    r.editable && h("div", { class: "level" }, h("span", null, "Starting from"), h("div", null,
      choice("Starting from", LEVELS.map((l) => [l, l]), r.level, (l) => setLevel(f, p, l), null, () => reset(f, p, r.level), p.going),
      r.trust !== null && toggleMany(r.trust, selective(r.base), (on) => move(p, r, (x, groups, level) => pick.trustAll(x, groups, r.moves, on, level)), { gold: r.trust !== false, named: true }))),
    moves(p, r),
    r.filtersOpen && h("div", { class: "shelves" }, SHELVES.map((name) => {
      const rows = r.groups.filter((g) => (g.section || "") === name);
      return name === "Other" && !rows.length ? null : shelf(name, rows, p, r);
    })));
}

/// `make(picks, groups, level)` moves something. While a level is on its way it is done again at that one (there).
function move(p, r, make) {
  p.picks = make(p.picks, r.groups, r.base);
  if (p.going) p.late.push(make);
  draw();
}

/// What a level changes, each with a switch of its own (user-dictated 2026-12-29): always in sight, moved by a level
/// and movable alone. One that is a filter has three positions (words.positions), and says how many of its entries are
/// censored where the position does not (2026-12-30).
function moves(p, r) {
  if (!r.moves.length) return null;
  const now = pick.wording(r.picks, r.base);
  const row = (key, name, says, on, control, cls) => h("div", { class: "kind" + (on ? " on" : "") + (cls ? " " + cls : ""), key }, h("div", { class: "kind-row" },
    h("div", { class: "opens" }, h("span", null, h("b", null, name), ...[says].flat())), control));
  const say = (text) => h("span", null, text), fixed = (s, text) => h("span", { class: "fixed" + (s.is === pick.TRUST ? " gold" : "") }, s.is === pick.TRUST ? byRating(r.base) : text);
  const heard = (s) => (s.all ? pick.mostlyHeard(r.groups, s.key) : !!s.heard);
  const to = (s) => (v) => move(p, r, (x, groups, level) => pick.moveSetting(x, groups, s, v, level));
  const silly = (s) => row(s.key, s.name, say(sillySays(s.is)), true, r.editable ? three(s.name, !!s.is, to(s), { positions: SILLY }) : fixed(s, s.is ? "silly" : "plain"));
  const one = (s) => row(s.key, s.name.replace("'", "’"), [s.all > 0 && (s.is === pick.TRUST || (s.is ? s.on < s.all : s.on > 0)) && h("span", { class: "count" + (s.is === pick.TRUST ? " gold" : "") }, censored(s, s.is === pick.TRUST && r.base)), say(SETTING_SAYS[s.key])], s.is,
    r.editable ? three(s.name, s.is, to(s), { positions: positions(heard(s), r.base) }) : fixed(s, s.is ? "censored" : leftIn(heard(s)).toLowerCase()));
  const shots = (s) => row(s.key, s.name, say(shotsSay(s.is)), true,
    r.editable ? three(s.name, s.is, to(s), { positions: shotsAt(r.base) }) : fixed(s, shotsAt(r.base).find(([v]) => v === s.is)[1].toLowerCase()), "wording");
  const [, called, example] = WORDINGS.find(([l]) => l === now) || WORDINGS[1];
  return [h("div", { class: "moves", key: "moves" }, r.moves.filter((s) => !HOW.includes(s.key)).map(one), h("p", null, `${EVERY_LEVEL} ${modeSays(r.base)}`)),
    h("div", { class: "moves", key: "how" }, h("h3", null, "How it is told"), r.moves.filter((s) => s.key === "silly").map(silly), r.moves.filter((s) => s.key === "shots").map(shots),
      row("wording", "Wording", say(settings().ai_summaries ?? true ? `A black screen says: ${example}` : "How plainly a black screen says what it covers."), true,
        r.editable ? choice("Wording", WORDINGS.map(([l, name]) => [l, name]), now, (l) => move(p, r, (x, _groups, level) => pick.setWording(x, l, level)))
          : h("span", { class: "fixed" }, called.toLowerCase()), "wording"))];
}

function shelf(name, rows, p, r) {
  const all = rows.reduce((n, g) => n + pick.total(g), 0), on = rows.reduce((n, g) => n + pick.onCount(r.picks, g), 0);
  const roots = [...new Set(rows.map((g) => g.root || g.title || ""))];
  const at = pick.shelfOf(r.picks, rows), trust = at.is === pick.TRUST;
  return h("div", { class: "shelf", key: name },
    h("div", { class: "shelf-head" + (on ? " on" : "") }, h("div", null, h("h3", null, name),
      h("span", { class: "count" + (trust ? " gold" : "") }, !rows.length ? "nothing marked in this film" : censored({ on, all, about: pick.openIn(r.picks, rows) }, trust && r.base))),
      r.editable && rows.length > 0 && three(name, at.is, (to) => move(p, r, (x, groups) => pick.setShelf(x, groups.filter((g) => (g.section || "") === name), to)), { positions: positions(pick.mostlyHeard(rows), r.base), some: at.some })),
    roots.map((root) => {
      const list = rows.filter((g) => (g.root || g.title || "") === root);
      // A heading with one filter that IS the heading is that one row, its name said once.
      const lone = list.length === 1 && [root, `${root}, other words`].includes(list[0].title);
      return h("div", { class: "block", key: root }, !lone && h("h4", null, root), list.map((g) => kind(g, starred(label(g, lone)), p, r)));
    }));
}

/// Under its heading a row says only what sets it apart.
function label(g, alone) {
  const title = g.title || g.key || "", root = g.root || "";
  if (!root || alone) return title === `${root}, other words` ? root : title;
  if (title === root) return g.kind === "scene" ? "scenes" : title;
  return title.startsWith(`${root}, `) ? title.slice(root.length + 2) : title;
}

function kind(g, name, p, r) {
  const all = pick.total(g), on = pick.onCount(r.picks, g), open = p.opened.has(g.key), some = on > 0 && on < all;
  // A word that is only seen is not muted: the row says how many of its times are in the picture.
  const seen = pick.seenIn(r.picks, g), inPicture = seen.all > 0 ? `, ${seen.on ? `${seen.on} covered` : seen.all} in the picture` : "";
  const at = pick.rowOf(r.picks, g), trust = at === pick.TRUST;
  const says = trust ? censored({ on, all, about: pick.openIn(r.picks, [g]) }, r.base) + inPicture : g.kind === "scene"
    ? (some ? `${on} of ${plural(all, "scene")} censored` : `${plural(all, "scene")}, ${duration(g.seconds)}`)
    : (some ? `${on} of ${plural(all, "time")} censored` : plural(all, "time")) + inPicture;
  return h("div", { class: "kind" + (on ? " on" : ""), key: g.key },
    h("div", { class: "kind-row" },
      h("button", { type: "button", class: "opens", "aria-expanded": String(open), onclick: () => { if (open) p.opened.delete(g.key); else p.opened.add(g.key); draw(); } },
        icon(open ? "down" : "right"), h("span", null, h("b", null, name), h("span", { class: "count" + (trust ? " gold" : "") }, says))),
      r.editable ? three(name, at, (to) => move(p, r, (x, groups) => groups.filter((now) => now.key === g.key).reduce((y, now) => pick.setKind(y, now, to), x)), { positions: positions(pick.mostlyHeard([g]), r.base), some: at === null ? [true] : [], fixed: pick.immovable(g) }) : h("span", { class: "fixed" + (trust ? " gold" : "") }, trust ? byRating(r.base) : on === 0 ? leftIn(pick.mostlyHeard([g])).toLowerCase() : on === all ? "censored" : `${on} censored`)),
    open && still("e", [r.picks, r.editable, g.tags], () => entries(g, p, r)));
}

/// Every single one, each a switch of its own: when it is, and what VidAngel's people wrote of it.
/// A sentence gets a line to itself. A word stands beside its time, unless the whole row is that
/// one word and the row has just said so.
function entries(g, p, r) {
  const scene = g.kind === "scene", all = g.tags || [], said = new Set(all.map((t) => t.description || ""));
  if (((r.v && r.v.settings) || []).some((s) => s.read && all.some((t) => t.set === s.key))) return h("div", { class: "entries told sided" }, all.map((t) => sceneOf(g, t, p, r)));
  const told = [...said].some((s) => s.length > 16), worded = !told && (scene ? !said.has("") : said.size > 1);
  return h("div", { class: "entries" + (told ? " told" : scene ? " scenes" : worded ? " words" : "") }, all.map((t) => {
    const on = pick.isOn(r.picks, g, t), time = scene ? `${clock(t.start)} to ${clock(pick.endOf(t))}` : clock(t.start);
    const is = t.locked ? LOCKED : on ? "Censored" : leftIn(pick.heardOne(g, t));
    const what = (told || worded) && t.description ? starred(t.description) : "";
    const where = t.seen && (t.said ? "also " : "") + (!on ? "in the picture" : t.symbol ? "black screen" : "covered in the picture");
    const at = told ? [h("span", null, what || time), (what || where || t.locked) && h("small", null, [what && time, where, t.locked && LOCKED.toLowerCase()].filter(Boolean).join(", "))]
      : [time, what, where].filter(Boolean).join(" ");
    return r.editable
      ? h("button", { key: t.id, class: t.seen ? "seen" : "", type: "button", title: is, "aria-pressed": String(on), disabled: !!t.locked, onclick: () => { p.picks = pick.setEntry(p.picks, g, t, !on); draw(); } }, at)
      : h("span", { key: t.id, class: (on ? "on" : "") + (t.seen ? " seen" : ""), title: is }, at);
  }));
}

/// One the rating may decide on has both its sides in sight: none is chosen before it is decided.
function sceneOf(g, t, p, r) {
  const open = pick.undecided(r.picks, g, t), on = pick.isOn(r.picks, g, t), heard = pick.heardOne(g, t), time = `${clock(t.start)} to ${clock(pick.endOf(t))}`;
  const what = t.description ? starred(t.description) : time;
  const why = t.locked ? LOCKED : open ? LATER : t.id in r.picks.singles ? BY_HAND : pick.byRating(r.picks, g, t) ? starred(t.why || "") : "";
  return h("div", { key: t.id, class: on && !open ? "on" : "" },
    h("div", null, h("span", null, what), what !== time && h("small", null, time), why && h("small", { class: open ? "gold" : null }, why)),
    r.editable ? three(`${what}, ${time}`, open ? null : on, (to) => { p.picks = pick.pressEntry(p.picks, g, t, to); draw(); }, { positions: sides(heard), fixed: t.locked })
      : !open && h("span", { class: "fixed" }, (on ? "Censored" : leftIn(heard)).toLowerCase()));
}

// ---- the work ----

function groupStatus(steps) {
  const has = (s) => steps.some((x) => x.status === s);
  if (has("failed")) return "failed";
  if (has("running")) return "running";
  if (steps.every((s) => s.status === "done" || s.status === "skipped")) return "done";
  return has("done") ? "running" : "pending";
}
const SIGN = { done: "check", failed: "close", skipped: "minus", running: "line", pending: "line" };

function progress(f, p, r) {
  const parts = [["Prepare", 1], ["Make the edition", 2]].map(([name, n]) => ({ name, steps: r.steps.filter((s) => s.pass === n) })).filter((g) => g.steps.length);
  const e = (f.pipeline || {}).error;
  const folded = !(p.steps ?? !(!r.cur && !e && groupStatus(parts[0].steps) === "done"));
  // Why it failed is at the top of the page; what is left for here is a refused edition's own
  // reading, or an error still noted on a film that is being worked on again.
  const reading = e && (failure(e.message).detail || (r.cur ? e.message : null));
  const of = e && r.steps.find((s) => s.key === e.step);
  return h("section", { class: "card" },
    h("div", { class: "card-head" }, h("h2", null, "Progress"), r.cur && h("span", null, r.ph),
      button(folded ? "Show steps" : "Hide steps", () => { p.steps = folded; draw(); }, { cls: "quiet", glyph: folded ? "down" : "up" })),
    reading && h("p", { class: "reading" }, icon("fault"), h("span", null, `${of ? of.title : "Checks"}: ${reading}`)),
    folded ? h("div", { class: "parts" }, parts.map((g) => {
      const st = groupStatus(g.steps), took = g.steps.reduce((n, s) => n + (s.seconds || 0), 0);
      return h("span", { class: "part " + st }, icon(SIGN[st]), g.name, st === "done" && took > 0 && h("i", null, duration(took)));
    })) : parts.map((g) => h("div", { class: "steps", key: g.name }, h("h4", null, g.name), g.steps.map((s) => stepRow(s, r.cur)))));
}

function stepRow(s, live) {
  const st = s.status || "pending", at = fraction(s), bits = [];
  if (st === "running") {
    if (at != null) {
      bits.push(`${Math.round(at * 100)}%`, amount(s.done || 0, s.total || 0, s.unit));
      if (live && s.eta_seconds != null) bits.push(`about ${duration(s.eta_seconds)} left`);
    }
    if (s.detail) bits.push(s.detail);
    if (live && s.started) bits.push(`${duration(since(s.started))} so far`);
    if (!live) bits.push("stopped part-way");
  } else if (st === "done") {
    if (s.reused) bits.push("reused"); else if (s.seconds != null) bits.push(duration(s.seconds));
    if (s.detail) bits.push(s.detail);
  } else if (st === "failed") bits.push("failed");
  else if (st === "skipped") bits.push(s.detail || "skipped");
  return h("div", { class: "a-step " + st, key: s.key }, h("span", { class: "sign" }, st === "running" && live ? pulse() : icon(SIGN[st])),
    h("b", null, s.title || s.key), h("div", null, st === "running" && at != null && bar(at), bits.map((x) => h("span", null, x))));
}

let logOpen = false;
/// The runner's own notes, newest first, folded away: for when the steps are not enough.
export function log() {
  const events = store.state.events || [];
  if (!events.length) return null;
  return h("section", { class: "card" },
    h("div", { class: "card-head" }, h("h2", null, "Runner log"), !logOpen && h("span", null, `${events.length} recent`),
      button(logOpen ? "Hide" : "Show", () => { logOpen = !logOpen; draw(); }, { cls: "quiet", glyph: logOpen ? "up" : "down" })),
    logOpen && h("ol", { class: "log" }, [...events].reverse().map((e) => h("li", null, h("time", null, timeOfDay(e.at)), h("span", null, e.text || e.kind)))));
}
