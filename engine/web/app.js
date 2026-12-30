// The page: a bar across the top that says what the engine is doing and holds its switch, the films
// and VidAngel's titles, and one page beside them. On a phone the way round is along the bottom.

import { h, morph, icon, button, settlePictures } from "./dom.js";
import { store, start, onDraw, draw, films, linkLine, protectionOff, visionaryPaused, auto } from "./store.js";
import { here, link, follow, settle, steady, back } from "./places.js";
import { filmKey } from "./words.js";
import { filmList, filmPage, filmsPage, unsaved } from "./films.js";
import { browsePage, listPage, searchPage, libraryPage, titlePage, settleRows, settleMore } from "./titles.js";
import { openSettings, dialog, settlePanel, close } from "./panels.js";

const wide = matchMedia("(min-width: 900px)");
wide.addEventListener("change", draw);

function header() {
  const why = linkLine(), broken = store.preflight && store.preflight.hard_ok === false;
  const bad = (why && store.link !== "looking") || store.notice, now = !why && !store.notice && store.state.at_work;
  const says = why || store.notice || store.state.status_line;
  return h("header", { class: "top" },
    h("a", { class: "brand", href: link("films"), "aria-label": "LocalAngel, your films" }, h("img", { src: "/icon-192.png?halo", alt: "", width: 28, height: 28 }), h("b", null, "LocalAngel")),
    // What is being done, and the way to that film's pane, where it is stopped. Nothing where no film is active.
    now ? h("a", { class: "status now", href: link("film", { path: now.path }) },
      h("span", { class: "whole" }, now.film + ":"), h("span", null, now.step), now.count && h("b", null, now.count))
      : says && h("p", { class: "status" + (bad ? " bad" : ""), role: store.notice ? "alert" : null }, says),
    visionaryPaused() && h("span", { class: "readout" }, icon("pause"), "Visionary paused"),
    h("button", { type: "button", class: "x gear" + (broken ? " bad" : protectionOff() ? " forward" : ""), "aria-label": broken ? "Settings, Setup needs attention" : protectionOff() ? "Settings, a protection is switched off" : "Settings", onclick: openSettings }, icon("gear")));
}

// Its name in the side bar, its icon, and on a phone's tab where that is shorter.
const PLACES = [["browse", "Browse", "browse"], ["library", "Your Library", "library", "Library"], ["search", "Search", "search"]];
const rootOf = (name) => ({ film: "films", list: "browse", title: "browse" }[name] || name);
let from = "browse";                              // the tab a title's page was opened from

function side(at) {
  const on = PLACES.some(([n]) => n === rootOf(at.name)) ? null : at.name === "film" ? at.q.path : films()[0] && filmKey(films()[0]);
  return h("nav", { class: "side", "aria-label": "Pages" },
    h("ul", null, PLACES.map(([name, says, glyph]) => h("li", null, h("a", { href: link(name), "aria-current": at.name === name ? "page" : null }, icon(glyph), says)))),
    filmList(on));
}

function tabs(at) {
  const root = at.name === "title" ? from : rootOf(at.name);
  return h("nav", { class: "tabs", "aria-label": "Pages" }, [["films", "Films", "films"], ...PLACES].map(([name, says, glyph, short]) =>
    h("a", { href: link(name), "aria-current": root === name ? "page" : null }, icon(glyph), short || says)));
}

function page(at) {
  switch (at.name) {
    case "film": return filmPage(at.q.path || "");
    case "browse": return browsePage(at.q);
    case "list": return listPage(at.q);
    case "library": return libraryPage(at.q);
    case "search": return searchPage(at.q);
    case "title": return titlePage(at.q);
    // With the list beside it, "Films" is the first film's page.
    default: return wide.matches && films().length ? filmPage(filmKey(films()[0])) : filmsPage();
  }
}

const BACK = { film: ["films", "Films"], list: ["browse", "Browse"], title: ["browse", "Back"] };

// Where there are real keys, Search is typed into at once. On a phone the keyboard would jump up.
const keys = matchMedia("(hover: hover) and (pointer: fine)");
let shown = null;

function paint() {
  const at = here(), b = BACK[at.name], came = at.name !== shown;
  shown = at.name;
  if (["browse", "library", "search", "list"].includes(at.name)) from = rootOf(at.name);
  steady(() => { morph(document.getElementById("app"), h("div", { id: "app" }, header(),
    h("div", { class: "frame" }, wide.matches && side(at),
      h("main", { key: at.name + (at.q.path || at.q.slug || "") },
        b && !(wide.matches && at.name === "film") && h("button", { type: "button", class: "back", key: "back", onclick: () => back(b[0]) }, icon("left"), b[1]), page(at))),
    !wide.matches && tabs(at), dialog()));
  settlePanel(); settleRows(); settleMore(); settlePictures(); });
  settle();
  if (came && at.name === "search" && keys.matches) document.querySelector(".ask input").focus({ preventScroll: true });
}

onDraw(paint);
follow(() => { close(); draw(); });
start(() => unsaved() || !!auto().busy);
draw();
