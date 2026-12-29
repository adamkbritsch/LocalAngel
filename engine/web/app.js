// The page: a bar across the top that says what the engine is doing and holds its switch, the films
// and VidAngel's titles, and one page beside them. On a phone the way round is along the bottom.

import { h, morph, icon, button } from "./dom.js";
import { store, start, onDraw, draw, films, isArmed, isRunning, activate, linkLine, protectionOff, visionaryPaused, auto } from "./store.js";
import { here, link, follow, settle, steady, back, SITE } from "./places.js";
import { filmKey } from "./words.js";
import { filmList, filmPage, filmsPage, unsaved } from "./films.js";
import { browsePage, listPage, searchPage, titlePage, vidangelPage, settleRows, settleMore, THEIRS } from "./titles.js";
import { openSettings, dialog, settlePanel, close } from "./panels.js";

const wide = matchMedia("(min-width: 900px)");
wide.addEventListener("change", draw);

function header() {
  const why = linkLine(), broken = store.preflight && store.preflight.hard_ok === false, armed = isArmed();
  const bad = (why && store.link !== "looking") || store.notice, now = !why && !store.notice && store.state.at_work;
  return h("header", { class: "top" },
    h("a", { class: "brand", href: link("films"), "aria-label": "Expurgate, your films" }, h("img", { src: "/icon-192.png", alt: "", width: 28, height: 28 }), h("b", null, "Expurgate")),
    h("p", { class: "status" + (bad ? " bad" : now ? " now" : ""), role: store.notice ? "alert" : null },
      now ? [h("span", { class: "whole" }, now.film + "."), now.step && h("span", null, now.step), now.count && h("b", null, now.count)]
        : why || store.notice || store.state.status_line || ""),
    visionaryPaused() && h("span", { class: "readout" }, icon("pause"), "Visionary paused"),
    h("button", { type: "button", class: "x gear" + (broken ? " bad" : protectionOff() ? " forward" : ""), "aria-label": broken ? "Settings, Setup needs attention" : protectionOff() ? "Settings, a protection is switched off" : "Settings", onclick: openSettings }, icon("gear")),
    // The switch for the whole line. A film's Start turns it on by itself; here is where the work is
    // stopped, and carried on from where it stopped. Gone while no engine answers.
    store.link === "up" && button(armed ? "Activated" : isRunning() ? "Stopping" : "Activate", () => activate(!armed), { lit: armed, glyph: "power", cls: "power" }));
}

const PLACES = [["browse", "Browse", "browse"], ["search", "Search", "search"]];
const rootOf = (name) => ({ film: "films", list: "browse", title: "browse" }[name] || name);
let from = "browse";                              // the tab a title's page was opened from

function side(at) {
  const on = PLACES.some(([n]) => n === rootOf(at.name)) ? null : at.name === "film" ? at.q.path : films()[0] && filmKey(films()[0]);
  return h("nav", { class: "side", "aria-label": "Pages" },
    h("ul", null, PLACES.map(([name, says, glyph]) => h("li", null, h("a", { href: link(name), "aria-current": at.name === name ? "page" : null }, icon(glyph), says)))),
    h("h2", null, "On VidAngel’s site"),
    h("ul", null, THEIRS.map(([name, path]) => h("li", null, h("a", { href: SITE + path, target: "_blank", rel: "noreferrer" }, icon("out"), name)))),
    filmList(at.name === "vidangel" ? null : on));
}

function tabs(at) {
  const root = at.name === "title" ? from : rootOf(at.name);
  return h("nav", { class: "tabs", "aria-label": "Pages" }, [["films", "Films", "films"], ...PLACES, ["vidangel", "VidAngel", "out"]].map(([name, says, glyph]) =>
    h("a", { href: link(name), "aria-current": root === name ? "page" : null }, icon(glyph), says)));
}

function page(at) {
  switch (at.name) {
    case "film": return filmPage(at.q.path || "");
    case "browse": return browsePage(at.q);
    case "list": return listPage(at.q);
    case "search": return searchPage(at.q);
    case "title": return titlePage(at.q);
    case "vidangel": return vidangelPage();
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
  if (["browse", "search", "list"].includes(at.name)) from = rootOf(at.name);
  steady(() => { morph(document.getElementById("app"), h("div", { id: "app" }, header(),
    h("div", { class: "frame" }, wide.matches && side(at),
      h("main", { key: at.name + (at.q.path || at.q.slug || "") },
        b && !(wide.matches && at.name === "film") && h("button", { type: "button", class: "back", key: "back", onclick: () => back(b[0]) }, icon("left"), b[1]), page(at))),
    !wide.matches && tabs(at), dialog()));
  settlePanel(); settleRows(); settleMore(); });
  settle();
  if (came && at.name === "search" && keys.matches) document.querySelector(".ask input").focus({ preventScroll: true });
}

onDraw(paint);
follow(() => { close(); draw(); });
start(() => unsaved() || !!auto().busy);
draw();
