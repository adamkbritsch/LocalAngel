// VidAngel's titles: Browse, a list, Search and a title's page, from its API alone. Each title says
// where it stands, and which still has to be downloaded before it can be processed. Laid out like VidAngel's
// pages, in our own style, without its banners (decided 2026-12-28: catalog.py). Nothing here downloads, or offers to.

import { h, icon, choice, button, note, picture, still, toggle } from "./dom.js";
import { draw, catalogue, addFilm, forget, films, filmAt } from "./store.js";
import { filmKey, sentence, runtime, size, clock, duration, plural, madeAt } from "./words.js";
import { SLOT_S, covered } from "./picks.js";
import { go, here, link } from "./places.js";
import { hero, lineOf } from "./films.js";

const KINDS = [["", "All"], ["movie", "Movies"], ["show", "TV Shows"]];

const MARK = { queued: ["done", "In your films"], here: ["drive", "On the NAS"], away: ["away", "Not downloaded"], shared: ["none", "Two episodes in one file"], unmarked: ["none", "No filters yet"] };
const mark = (status) => MARK[status] && h("span", { class: "mark " + status }, icon(MARK[status][0]), MARK[status][1]);

function tile(w) {
  return h("a", { class: "title", href: link("title", { kind: w.type, slug: w.slug }), key: w.type + w.slug },
    picture(w.poster, "poster"), h("b", null, w.title), mark(w.status));
}
const grid = (works, key = "grid") => still(key, [works], () => h("div", { class: "grid" }, works.map(tile)));

// Each address keeps what it was answered, so coming back to it is at once; asked again when that is
// a minute old, or a film was added.
const pages = new Map();
function pageAt(name, q, first) {
  const id = link(name, q);
  if (!pages.has(id)) pages.set(id, { got: null, asked: 0, ...first });
  return pages.get(id);
}
let stale = 0;
export const outOfDate = () => { stale = Date.now(); forget(); };

function ask(p, query, take) {
  if (p.busy || (p.asked > stale && Date.now() - p.asked < 60000)) return;
  p.busy = true;
  const at = Date.now();
  catalogue(query, p.asked > 0).then((got) => {
    p.busy = false; p.asked = at;
    if (got.ok || !p.got) (take || ((x) => { p.got = x; }))(got);
    draw();
  });
}
const again = (p) => () => { p.asked = 0; p.got = null; draw(); };
const nasNote = (got) => got && got.library_error && h("p", { class: "nas" }, icon("fault"), "The NAS did not answer, so what is on it is not known for certain.");
const failed = (p) => note(sentence(p.got.reason || "There is nothing here"), false, again(p));

// ---- the ratings ----

const RATINGS = ["G", "PG", "PG-13", "R"], FIRST = ["PG-13", "R"];

/// Which are on, out of a page's address. One that names none of them, as an old one does, is like a first visit.
function ratingsOn(q) {
  const said = (q.ratings || "").split(","), on = RATINGS.filter((r) => said.includes(r));
  return on.length || q.ratings === "none" ? on : FIRST;
}

/// The tabs on top of Browse, of its lists and of Your Library: each is a switch for itself. They look like the pill
/// of kinds beside them (`choice`), of which one is on. `beside`: what else stands in their line.
function ratingTabs(name, q, beside) {
  const on = ratingsOn(q);
  const turn = (r) => {
    const next = RATINGS.filter((x) => (x === r ? !on.includes(x) : on.includes(x))).join();
    go(name, { ...q, ratings: next === FIRST.join() ? null : next || "none" }, true);
  };
  return h("div", { class: "bar-top" }, h("div", { class: "choice pill", role: "group", "aria-label": "Ratings" },
    RATINGS.map((r) => h("button", { type: "button", key: r, "aria-pressed": String(on.includes(r)), onclick: () => turn(r) }, r))), beside);
}
const NONE_ON = "No rating is on.";

// ---- Browse ----

export function browsePage(q) {
  const p = pageAt("browse", q, { at: {}, ends: {} });
  ask(p, { page: "home", kind: q.kind, ratings: q.ratings });
  shownRows = p;
  return h("div", { class: "page wide" }, ratingTabs("browse", q),
    h("div", { class: "bar-top" }, choice("Show", KINDS, q.kind || "", (kind) => go("browse", { ...q, kind }, true), "pill")), nasNote(p.got),
    !p.got ? note("Loading.", true) : !p.got.ok ? failed(p) : !p.got.rows.length ? note(ratingsOn(q).length ? "Nothing here has this rating." : NONE_ON) : p.got.rows.map((r) => {
      const ends = p.ends[r.slug] || "start";
      return still(r.slug, [r.works, ends], () => row(p, q, r, ends));
    }));
}

function row(p, q, r, ends) {
  const step = (way) => (e) => { const s = e.currentTarget.parentNode.querySelector(".strip"); s.scrollBy({ left: way * s.clientWidth * 0.85, behavior: "smooth" }); };
  const moved = (e) => {
    const s = e.currentTarget, left = s.scrollLeft;
    p.at[r.slug] = left;
    const now = left < 8 ? "start" : left > s.scrollWidth - s.clientWidth - 8 ? "end" : "middle";
    if (now !== (p.ends[r.slug] || "start")) { p.ends[r.slug] = now; draw(); }
  };
  return h("section", { class: "row-of", "aria-label": r.name },
    h("h2", null, h("a", { href: link("list", { genre: r.slug, kind: q.kind, ratings: q.ratings }) }, r.name, icon("right"))),
    h("div", { class: "strip-box" },
      h("div", { class: "strip", "data-row": r.slug, onscroll: moved }, r.works.map(tile)),
      ends !== "start" && h("button", { type: "button", class: "edge left", key: "l", "aria-label": `Earlier in ${r.name}`, onclick: step(-1) }, icon("left")),
      ends !== "end" && h("button", { type: "button", class: "edge right", key: "r", "aria-label": `Further along ${r.name}`, onclick: step(1) }, icon("right"))));
}
let shownRows = null;
/// After a draw: a row that was just put on the page goes to where it was left.
export function settleRows() {
  for (const s of document.querySelectorAll(".strip")) {
    if (s._settled) continue;
    s._settled = true;
    const left = shownRows && shownRows.at[s.dataset.row];
    if (left) s.scrollLeft = left;
  }
}

// ---- a list ----

export function listPage(q) {
  const p = pageAt("list", q, { works: [], next: 0, more: false, stopped: false });
  const query = { page: "titles", kind: q.kind, genre: q.genre, order: q.order, ratings: q.ratings };
  if (!p.loadingMore) ask(p, query, (got) => {
    p.got = got;
    if (!got.ok) return;
    if (p.works.length > got.works.length) markAgain(p, query, got);
    else { p.works = got.works; p.next = got.next; p.more = got.more; p.stopped = got.stopped; }
  });
  const o = (p.got && p.got.offers) || offers;
  if (p.got && p.got.offers) offers = p.got.offers;
  const set = (more) => go("list", { ...q, ...more }, true);
  const genre = o && o.genres.find((g) => g.value === q.genre);
  return h("div", { class: "page wide" }, h("h1", { class: "list-name" }, genre ? genre.name : "All titles"), ratingTabs("list", q),
    h("div", { class: "bar-top" }, choice("Show", KINDS, q.kind || "", (kind) => set({ kind }), "pill"),
      o && picker("Genre", [["", "Every genre"], ...o.genres.map((g) => [g.value, g.name])], q.genre || "", (genre) => set({ genre })),
      o && picker("Order", o.orders.map((x) => [x.value, x.name]), q.order || "-popularity", (order) => set({ order }))),
    nasNote(p.got),
    !p.got ? note("Loading.", true) : !p.got.ok ? failed(p) : !p.works.length ? note(ratingsOn(q).length ? "Nothing here is all of these at once." : NONE_ON) : grid(p.works),
    p.got && p.more && h("div", { class: "row center" }, h("button", { type: "button", class: "btn", "data-more": "1", "aria-busy": p.loadingMore ? "true" : null, onclick: () => further(p, query) }, p.loadingMore ? "Getting more" : "More"), p.noMore && h("p", { class: "dim" }, p.noMore)),
    // VidAngel goes 2,600 titles deep in every order but by name.
    p.got && p.stopped && h("div", { class: "row center" }, h("p", { class: "dim" }, "The list goes no further in this order."), button("See them all by name", () => set({ order: "title" }))));
}
let offers = null;

/// Asked again far down a list: every title stays where it is, and each page that was loaded marks its
/// own anew. Without that a film added from the second page went on saying it was not.
async function markAgain(p, query, got) {
  for (let page = got; page.ok; page = await catalogue({ ...query, offset: page.next })) {
    const now = new Map(page.works.map((w) => [w.type + w.slug, w]));
    p.works = p.works.map((w) => now.get(w.type + w.slug) || w);
    draw();
    if (!page.more || page.next >= p.next) return;
  }
}

function further(p, query) {
  if (p.loadingMore) return;
  p.loadingMore = true; p.noMore = null; draw();
  catalogue({ ...query, offset: p.next }).then((got) => {
    p.loadingMore = false;
    if (got.ok) {
      const have = new Set(p.works.map((w) => w.type + w.slug));
      p.works = [...p.works, ...got.works.filter((w) => !have.has(w.type + w.slug))];
      p.next = got.next; p.more = got.more; p.stopped = got.stopped;
    } else { p.asked = Date.now(); p.noMore = sentence(got.reason); }
    draw();
  });
}
/// The next page is asked for as the end of this one comes near; the button is there for when not.
const nearing = new IntersectionObserver((seen) => { for (const s of seen) if (s.isIntersecting) s.target.click(); }, { rootMargin: "900px" });
export function settleMore() {
  for (const b of document.querySelectorAll("[data-more]")) if (!b._seen) { b._seen = true; nearing.observe(b); }
}

function picker(label, options, now, pick) {
  return h("label", { class: "picker" }, h("span", { class: "sr" }, label),
    h("select", { value: now, onchange: (e) => pick(e.target.value) }, options.map(([v, name]) => h("option", { value: v, selected: v === now }, name))), icon("down"));
}

// ---- Your Library ----

/// What is said under a title that is on the NAS as they all are: how far it is, at which levels it was made, or
/// that there is nothing to filter it with.
function standing(w) {
  if (w.queued.length && w.type === "show") return ["done", `${plural(w.queued.length, "episode")} in your films`];
  const f = w.queued.length && filmAt(w.queued[0]);
  if (w.queued.length) return ["done", f ? lineOf(f) : "In your films"];
  if (w.levels.length) return ["done", madeAt(w.levels)];
  return w.filters ? null : ["none", "No filters"];
}

function ownTile(w, says) {
  const in_ = [picture(w.poster, "poster"), h("b", null, w.title), says && h("span", { class: "mark told" + (says[0] === "none" ? " unmarked" : "") }, icon(says[0]), h("span", null, says[1]))];
  const cls = "title" + (w.filters || w.queued.length ? "" : " unfiltered");
  return w.slug ? h("a", { class: cls, href: link("title", { kind: w.type, slug: w.slug }), key: w.path }, in_) : h("div", { class: cls, key: w.path }, in_);
}

/// Every film and every show on the NAS, by title. The switch takes away the ones that say "No filters", and is there
/// where there are any. It is on until he turns it off, which the address then says.
export function libraryPage(q) {
  const p = pageAt("library", {}, {});
  ask(p, { page: "library" });
  const on = ratingsOn(q), hide = q.filters !== "all", bare = (w) => (standing(w) || [])[0] === "none";
  const rated = p.got && p.got.ok ? p.got.works.filter((w) => on.includes(w.group)) : [];
  const works = hide ? rated.filter((w) => !bare(w)) : rated, says = works.map(standing);
  return h("div", { class: "page wide" }, h("h1", { class: "list-name" }, "Your Library"),
    ratingTabs("library", q, rated.some(bare) && h("label", { class: "beside" },
      toggle(hide, "Hide titles without filters", (v) => go("library", { ...q, filters: v ? null : "all" }, true)), "Hide titles without filters")),
    nasNote(p.got),
    !p.got ? note("Loading.", true) : !p.got.ok ? failed(p) : p.got.no_folders ? note("No library folder is chosen yet. Add one in Settings, Library folders.") : !works.length ? note(!on.length ? NONE_ON : rated.length ? "Nothing here has filters." : "Nothing on the NAS has this rating.")
      : still("own", [p.got, on.join(), hide, says.map((s) => s && s[1]).join("|")], () => h("div", { class: "grid" }, works.map((w, i) => ownTile(w, says[i])))));
}

// ---- Search ----

const search = { q: "", got: null, at: 0, turn: 0, timer: null, busy: false };

export function searchPage(q) {
  const s = search;
  // The address holds the words without the space he may just have typed.
  if ((q.q || "") !== s.q.trim() && !s.timer) { s.q = q.q || ""; seek(); }
  else if (s.got && s.at < stale && !s.busy) seek();
  if (!offers && !s.offers) { s.offers = true; catalogue({ page: "home" }).then((got) => { if (got.offers) offers = got.offers; draw(); }); }
  return h("div", { class: "page wide search" }, h("h1", null, "Find a title"),
    h("div", { class: "ask" },
      h("div", { class: "ask-line" }, icon("search"),
        h("input", { type: "search", value: s.q, placeholder: "Every title there are filters for", "aria-label": "Search titles", autocapitalize: "off", autocomplete: "off", spellcheck: "false", enterkeyhint: "search",
          oninput: (e) => { s.q = e.target.value; clearTimeout(s.timer); s.timer = setTimeout(() => { s.timer = null; if (here().name !== "search") return; go("search", { q: s.q.trim() }, true); seek(); }, 350); },
          onkeydown: (e) => { if (e.key === "Enter") e.target.blur(); } })),
      !s.q && offers && h("div", { class: "genres" }, offers.genres.map((g) => h("a", { href: link("list", { genre: g.value }) }, g.name)))),
    nasNote(s.got),
    s.q.trim() && (s.busy && !s.got ? note("Loading.", true) : s.got && !s.got.ok ? note(sentence(s.got.reason), false, seek)
      : s.got && (s.got.works.length ? grid(s.got.works) : note("There are no filters for a title called that."))));
}

function seek() {
  const s = search, words = s.q.trim(), mine = ++s.turn, at = Date.now();
  if (!words) { s.got = null; s.busy = false; draw(); return; }
  s.busy = true; draw();
  catalogue({ page: "search", q: words }).then((got) => { if (mine !== s.turn) return; s.busy = false; s.got = got; s.at = at; draw(); });
}

// ---- a title's page ----

export function titlePage(q) {
  const p = pageAt("title", q, { more: false, busy: false, refused: null, season: null, episode: null, filters: {}, on: {}, related: null, adding: null });
  ask(p, { page: "title", kind: q.kind, slug: q.slug });
  if (!p.got) return note("Loading.", true);
  if (!p.got.ok) return failed(p);
  const t = p.got.title, show = t.type === "show";
  if (!p.related || p.relatedAt <= stale) {
    p.related = p.related || { busy: true }; p.relatedAt = Date.now();
    catalogue({ page: "related", id: t.id }).then((got) => { if (got.ok || !p.related.ok) p.related = got; draw(); });
  }
  // A film is added from here and its own page opens; the mark follows at once, before VidAngel or
  // the NAS is asked again.
  const facts = [t.year, t.rating, t.runtime > 0 && runtime(t.runtime), show && t.seasons && plural(t.seasons.length, "season"), t.score && `${t.score} on TMDB`];
  const extra = h("dl", { class: "extra" },
    t.genres && t.genres.length > 0 && [h("dt", null, "Genres"), h("dd", null, t.genres.join(", "))],
    t.rating_reason && [h("dt", null, "Rated"), h("dd", null, t.rating_reason)],
    p.more && t.cast && t.cast.length > 0 && [h("dt", null, "Cast"), h("dd", null, t.cast.map((c) => c.actor).join(", "))]);
  const long = (t.description || "").length > 190;
  return h("div", { class: "page", key: t.type + t.slug }, nasNote(p.got),
    hero({ poster: t.poster, backdrop: t.backdrop, logo: t.logo, name: t.title, facts, text: t.description, more: p.more, onMore: () => { p.more = !p.more; draw(); }, extra: (p.more || !long) && extra }, titleAction(p, t, show)),
    !show && t.status !== "unmarked" && h("section", { class: "available" }, h("h2", null, "Available Filters"), available(p, t.id, "this movie")),
    show && seasons(p, t),
    p.related && p.related.ok && p.related.works.length > 0 && h("section", { class: "related" }, h("h2", null, "More Like This"), grid(p.related.works, "related")));
}

const isQueued = (path) => path && films().some((f) => filmKey(f) === path);

function titleAction(p, t, show) {
  const out = [];
  if (t.status === "queued") out.push(h("div", { class: "row" }, button("Open", () => go(t.path ? "film" : "films", t.path ? { path: t.path } : null), { lit: true, cls: "start" }), mark("queued")));
  else if (t.status === "here" && show) out.push(mark("here"));
  else if (t.status === "here") out.push(copies(p, t));
  else if (t.status === "away") out.push(h("p", { class: "missing" }, icon("away"), h("b", null, show ? "This show still has to be downloaded" : "This movie still has to be downloaded")),
    h("p", null, show ? "Once an episode is on the NAS, its filters can be chosen here." : "Once it is on the NAS, its filters can be chosen here."));
  else if (t.status === "unmarked") out.push(mark("unmarked"), h("p", null, "There are no filters for this title yet."));
  else out.push(unread(p));
  if (p.refused) out.push(h("p", { class: "bad", role: "alert" }, p.refused));
  return h("div", { class: "action" }, out);
}

const unread = (p) => h("div", { class: "row" }, button("Look again", () => { forget(); p.asked = 0; draw(); }), h("p", null, "The NAS could not be read, so it is not known whether this is on it."));

function copies(p, t) {
  const files = t.files || [];
  if (!files.length) return unread(p);
  if (files.length === 1) return h("div", { class: "row" }, choose(p, files[0].path, true), mark("here"));
  return h("div", { class: "copies" }, h("p", null, `${files.length} versions on the NAS. Choose the one to filter.`),
    files.map((f) => h("div", { class: "copy", key: f.path }, h("span", null, f.name, h("i", null, size(f.size))), choose(p, f.path))));
}

function choose(p, path, big) {
  if (isQueued(path)) return button("Open", () => go("film", { path }), { cls: big ? "start" : "" });
  return button(p.adding === path ? "Adding" : "Choose filters", async () => {
    if (p.adding) return;
    p.adding = path; p.refused = null; draw();
    const why = await addFilm(path, "PG");
    p.adding = null;
    if (why) { p.refused = `Not added: ${why.replace(/\.$/, "")}.`; draw(); } else { outOfDate(); go("film", { path }); }
  }, { lit: true, busy: p.adding === path, cls: big ? "start" : "" });
}

function seasons(p, t) {
  const all = t.seasons || [];
  if (!all.length) return null;
  const ready = all.findIndex((s) => (s.episodes || []).some((e) => ["here", "queued"].includes(e.status)));
  const at = Math.min(p.season ?? Math.max(ready, 0), all.length - 1);
  return h("section", { class: "episodes" }, h("div", { class: "bar-top" }, h("h2", null, "Episodes"),
    all.length > 1 && picker("Season", all.map((s, i) => [String(i), s.title || `Season ${s.number}`]), String(at), (v) => { p.season = Number(v); p.episode = null; draw(); })),
    (all[at].episodes || []).map((e) => {
      const open = p.episode === e.id;
      return h("div", { class: "episode" + (open ? " open" : ""), key: e.id },
        h("button", { type: "button", class: "opens", "aria-expanded": String(open), onclick: () => { p.episode = open ? null : e.id; draw(); } },
          h("i", null, e.number), h("span", null, h("b", null, e.title), h("span", { class: open ? "" : "cut" }, e.description)), icon(open ? "up" : "down")),
        h("div", { class: "episode-state" }, e.status === "here" ? choose(p, e.path) : e.status === "queued" ? button("Open", () => go("film", { path: e.path })) : mark(e.status)),
        open && h("div", { class: "available" }, h("h3", null, "Available Filters"), available(p, e.id, "this episode")));
    }));
}

/// VidAngel's tiles: what it marks, how often, and, for the ones that are lit, where. Looking only:
/// what a film is filtered to is set on its own page.
function available(p, id, what) {
  if (!p.filters[id]) { p.filters[id] = { busy: true }; catalogue({ page: "filters", id }).then((got) => { p.filters[id] = got; draw(); }); }
  const f = p.filters[id];
  if (f.busy) return note("Loading.", true);
  if (!f.ok) return note(sentence(f.reason), false, () => { p.filters[id] = null; draw(); });
  if (!f.tiles.length) return h("p", null, `Nothing is marked in ${what}.`);
  const on = p.on[id] || (p.on[id] = new Set()), lit = f.tiles.filter((t) => on.has(t.name));
  const black = lit.flatMap((t) => t.black), mute = lit.flatMap((t) => t.mute);
  const end = f.runtime || Math.max(...f.tiles.flatMap((t) => [...t.mute, ...t.black.map((b) => b[1])]));
  const x = (s) => ((Math.min(Math.max(s, 0), end) / end) * 1000).toFixed(1);
  return [h("p", { class: "tell" }, `Select tiles to see where they fall in ${what}.`),
    h("div", { class: "timeline" }, h("svg", { viewBox: "0 0 1000 40", preserveAspectRatio: "none", role: "img", "aria-label": lit.length ? `${lit.map((t) => t.name).join(", ")} through ${what}` : "Nothing selected" },
      h("path", { class: "at-mute", d: mute.map((s) => `M${x(s)} 12V28`).join("") }),
      h("path", { class: "at-black", d: black.map(([a, b]) => `M${x(a)} 0H${Math.max(Number(x(b)), Number(x(a)) + 1.5)}V40H${x(a)}Z`).join("") })),
      h("div", { class: "legend" }, h("span", null, "0:00"),
        h("span", { class: "key" }, h("i", { class: "k-mute" }), mute.length ? `Muted, ${mute.length}` : "Muted"),
        h("span", { class: "key" }, h("i", { class: "k-black" }), black.length ? `Black screen, ${duration(covered(black))}` : "Black screen"),
        h("span", null, clock(end)))),
    h("div", { class: "tiles" }, f.tiles.map((t) => h("button", { type: "button", key: t.name, "aria-pressed": String(on.has(t.name)), onclick: () => { if (on.has(t.name)) on.delete(t.name); else on.add(t.name); draw(); } },
      t.icon && h("img", { src: t.icon, alt: "", loading: "lazy" }), h("b", null, t.count), h("span", null, t.name))))];
}

export { SLOT_S };
