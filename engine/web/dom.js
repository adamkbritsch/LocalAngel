// The page's drawing: h() makes elements, morph() changes what is on screen into what was just made
// and touches nothing else, so a poll every second and a half never closes a list, moves the
// scroll, steals the caret or loads a picture again.

const SVG = "http://www.w3.org/2000/svg";
const SHAPES = new Set(["svg", "path", "circle", "rect"]);

/// An element. `key` ties it to the same thing on the next draw. `on…` are handlers; `style` is
/// set through the style object, because the page's policy refuses style attributes.
export function h(tag, props, ...kids) {
  const el = SHAPES.has(tag) ? document.createElementNS(SVG, tag) : document.createElement(tag);
  el._on = {};
  for (const [name, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (name === "key") el._key = v;
    else if (name.startsWith("on")) { el[name] = v; el._on[name] = v; }
    else if (name === "style") { for (const [k, x] of Object.entries(v)) el.style.setProperty(k, x); }
    else if (name === "value") el._value = v;
    else el.setAttribute(name, v === true ? "" : v);
  }
  add(el, kids);
  if (el._value !== undefined) el.value = el._value;         // after its options, for a <select>
  return el;
}

/// A large part of the page that is made again only when one of `deps` is another value: hundreds
/// of posters, or of single entries, are not rebuilt for a poll that changed a percentage.
export function still(key, deps, make) {
  const el = document.createElement("x-still");
  el._key = key; el._deps = deps; el._make = make;
  return el;
}
function grown(el) {
  if (!el._make) {
    if (el.querySelectorAll) for (const x of el.querySelectorAll("x-still")) x.replaceWith(grown(x));
    return el;
  }
  const real = grown(el._make());
  real._key = el._key; real._deps = el._deps;
  return real;
}
const unchanged = (a, b) => a._deps && a._deps.length === b._deps.length && a._deps.every((x, i) => x === b._deps[i]);

function add(el, kids) {
  for (const k of kids) {
    if (k == null || k === false || k === "") continue;
    if (Array.isArray(k)) add(el, k);
    else el.append(k instanceof Node ? k : String(k));
  }
}

export function morph(a, b) {
  if (a.nodeType === 3) { if (a.data !== b.data) a.data = b.data; return; }
  for (const { name } of [...a.attributes]) if (!b.hasAttribute(name) && name !== "open") a.removeAttribute(name);
  for (const { name, value } of b.attributes) if (a.getAttribute(name) !== value) a.setAttribute(name, value);
  for (const name of Object.keys(a._on || {})) if (!(name in b._on)) a[name] = null;
  for (const [name, f] of Object.entries(b._on || {})) a[name] = f;
  a._on = b._on;
  children(a, b);
  // What is being typed is the person's; the page's own value goes in only when the page changed it.
  if (b._value !== undefined && b._value !== a._value) { a._value = b._value; if (a.value !== b._value) a.value = b._value; }
}

function same(x, y) { return x.nodeName === y.nodeName && x._key === y._key; }

function children(a, b) {
  const keyed = new Map();
  for (const c of a.childNodes) if (c._key != null) keyed.set(c._key, c);
  let at = a.firstChild;
  for (let want of [...b.childNodes]) {
    const have = want._key != null ? keyed.get(want._key) : at;
    if (want._make) {
      if (have && unchanged(have, want)) { if (have === at) at = at.nextSibling; else a.insertBefore(have, at); continue; }
      want = grown(want);
      if (have) have._deps = want._deps;
    }
    if (have && same(have, want)) {
      if (have === at) at = at.nextSibling; else a.insertBefore(have, at);
      morph(have, want);
    } else {
      a.insertBefore(grown(want), at);
    }
  }
  while (at) { const next = at.nextSibling; at.remove(); at = next; }
}

// The icons: 24 by 24, drawn as lines, by the engine's own hand (no icon font, no other site).
const ICONS = {
  films: "M5 7h14v13H5z M7 4h10",
  browse: "M4 4h7v7H4z M13 4h7v7h-7z M4 13h7v7H4z M13 13h7v7h-7z",
  library: "M5 4h4v16H5z M9 7h4v13H9z M14.3 6.2l3.7-1 3.7 13.6-3.7 1z",
  search: "M10.5 4a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13z M15.5 15.5 20 20",
  gear: "M4 7h9 M19 7h1 M16 4.5v5 M4 17h1 M11 17h9 M8 14.5v5",
  power: "M12 3v9 M7 6.5a7.5 7.5 0 1 0 10 0",
  plus: "M12 5v14 M5 12h14",
  minus: "M5 12h14",
  close: "M6 6l12 12 M18 6 6 18",
  left: "M15 5l-7 7 7 7",
  right: "M9 5l7 7-7 7",
  up: "M5 15l7-7 7 7",
  down: "M5 9l7 7 7-7",
  check: "M5 12.5l4.5 4.5L19 7.5",
  done: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z M8 12.3l2.8 2.8L16 9.6",
  fault: "M12 4 2.8 20h18.4z M12 10v4.5 M12 17.2v.3",
  wait: "M7 3h10 M7 21h10 M8 3c0 5 8 6 8 9s-8 4-8 9 M16 3c0 5-8 6-8 9s8 4 8 9",
  line: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z",
  none: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z M8 12h8",
  ready: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z M10 8.5v7l5.5-3.5z",
  drive: "M4 6h16v12H4z M4 13h16 M16 15.6h1",
  away: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z M12 7.5v8 M8.8 12.6 12 15.8l3.2-3.2",
  folder: "M3 6h6l2 2h10v11H3z",
  film: "M4 5h16v14H4z M8 5v14 M16 5v14 M4 12h16",
  pause: "M9 6v12 M15 6v12",
};

export function icon(name, cls) {
  return h("svg", { viewBox: "0 0 24 24", class: "i" + (cls ? " " + cls : ""), "aria-hidden": "true" },
    h("path", { d: ICONS[name] }));
}

export const pulse = () => h("span", { class: "pulse", "aria-hidden": "true" });
export const spinner = () => h("span", { class: "spin", "aria-hidden": "true" });
export const bar = (f, cls) => h("div", { class: "bar" + (cls ? " " + cls : ""), role: "progressbar", "aria-valuemin": 0, "aria-valuemax": 100, "aria-valuenow": Math.round(f * 100) },
  h("div", { style: { width: (f * 100).toFixed(2) + "%" } }));

/// A switch: brightness says on. The label is what it switches.
export function toggle(on, label, change) {
  return h("button", { type: "button", role: "switch", class: "switch", "aria-checked": String(!!on), "aria-label": label,
    onclick: (e) => { e.stopPropagation(); change(!on); } }, h("span"));
}

/// One over many: true, false or "part". Only a checkbox can say "mixed" to a screen reader. `gold`: what it switches
/// stands on Trust. `named`: its label stands beside it.
export function toggleMany(on, label, change, { gold, named } = {}) {
  return h("button", { type: "button", role: "checkbox", class: "switch" + (gold ? " gold" : "") + (named ? " labelled" : ""), "aria-checked": on === "part" ? "mixed" : String(!!on),
    "aria-label": label, onclick: (e) => { e.stopPropagation(); change(on !== true); } }, h("span"), named && h("b", null, label));
}

/// One of a few, all of them in sight. `again`: what a press on the one already picked does, where it does anything;
/// the second click of a double click is none, nor is a key held down. An option's third is a class of its own. `fixed`: it stands
/// where it stands, greyed out, and nothing moves it.
export function choice(label, options, now, pick, cls, again, going, fixed) {
  return h("div", { class: "choice" + (cls ? " " + cls : ""), role: "radiogroup", "aria-label": label }, options.map(([value, name, own]) =>
    h("button", { type: "button", role: "radio", class: own || null, "aria-checked": String(value === now), "aria-busy": going === value ? "true" : null, disabled: !!fixed,
      onkeydown: again && ((e) => { if (e.repeat && e.key !== "Tab") e.preventDefault(); }),
      onclick: (e) => { if (value !== now) pick(value); else if (again && !(e && e.detail > 1)) again(value); } }, name)));
}

/// The positions of a filter's switch (words.positions, words.sides). The one it stands on, pressed again, takes back what was
/// switched under it. `some`: the positions there are where it stands on none of its own. A rating's name is its value, and gold.
export const three = (label, now, pick, { positions, some = [], fixed }) =>
  choice(label, positions.map(([v, name]) => [v, name, [typeof v === "string" && "trust", some.includes(v) && "some"].filter(Boolean).join(" ")]), now, pick, "three", pick, undefined, fixed);

export const button = (name, press, { lit, glyph, busy, cls, label } = {}) =>
  h("button", { type: "button", class: "btn" + (lit ? " lit" : "") + (cls ? " " + cls : ""), onclick: press, "aria-busy": busy ? "true" : null, "aria-label": label },
    glyph && icon(glyph), name);

export const note = (text, busy, again) => h("div", { class: "note", role: "status" }, busy && spinner(), h("p", null, text),
  again && button("Try again", again));

/// A picture that fades nothing and says nothing when it is missing: the box it stands in stays.
export function picture(src, cls, { lazy = true, alt = "" } = {}) {
  const at = typeof src === "string" ? src : "", ours = at.startsWith("/api/poster?");
  return h("div", { class: "pic " + cls, "data-wants": ours && !had.has(at) ? at : null }, icon("film"), (at.startsWith("https://") || had.has(at)) && image(at, alt, lazy));
}
const image = (src, alt, lazy) => h("img", { key: src, src, alt, loading: lazy ? "lazy" : null, decoding: "async", onerror: (e) => { e.target.hidden = true; } });

// The engine makes the small posters it has not kept yet one by one, on the NAS that plays films: the page asks for
// one at a time, and only for those whose place is in view just then.
const had = new Set(), due = new Set();
let asking = false;
let inView = null;
const watch = () => new IntersectionObserver((seen) => {
  for (const s of seen) if (s.isIntersecting) due.add(s.target); else due.delete(s.target);
  nextPicture();
}, { rootMargin: "200px" });

function nextPicture() {
  if (asking) return;
  for (const box of due) {
    due.delete(box);
    const src = box.isConnected && box.dataset.wants;
    if (!src) continue;
    const img = new Image();
    asking = true;
    img.onload = img.onerror = (e) => {
      asking = false;
      if (e.type === "load") {
        had.add(src);
        if (box.dataset.wants === src) { inView.unobserve(box); box.removeAttribute("data-wants"); box.append(image(src, "", false)); }
      }
      nextPicture();
    };
    img.src = src;
    return;
  }
}
/// After a draw: the places that wait for such a poster are watched.
export function settlePictures() {
  for (const box of document.querySelectorAll("[data-wants]")) if (!box._seen) { box._seen = true; (inView = inView || watch()).observe(box); }
}
