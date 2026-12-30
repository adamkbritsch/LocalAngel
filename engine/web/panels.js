// What opens over the page: settings with the setup check, adding a film from the NAS, and removing
// one. A sheet from the bottom on a phone, a panel in the middle elsewhere. Every one has its X.

import { h, icon, toggle, choice, button, spinner } from "./dom.js";
import { store, draw, settings, save, press, addFilm, browse, folders, check, since, visionaryHere, visionaryPaused, isRunning, auto } from "./store.js";
import { filmKey, shortTitle, duration, size, plural, timeOfDay, typed, LEVELS, LEVEL_SAYS } from "./words.js";
import { go } from "./places.js";
import { outOfDate } from "./titles.js";

let panel = null;
export const close = () => { if (panel) { panel = null; draw(); } };
const open = (p) => { panel = p; draw(); };

/// The one <dialog>: opened and shut to match `panel`. The browser keeps the focus in it, and its
/// own Escape or back gesture shuts it.
export function dialog() {
  return h("dialog", { id: "panel", class: panel ? panel.kind : "", "aria-label": panel ? panel.name : null, onclose: close,
    onclick: (e) => { if (e.target === e.currentTarget) close(); } },
    panel && h("div", { class: "sheet", key: panel.kind }, h("div", { class: "sheet-head" }, h("h2", null, panel.name),
      h("button", { type: "button", class: "x", "aria-label": "Close", onclick: close }, icon("close"))), panel.draw()));
}
export function settlePanel() {
  const d = document.getElementById("panel");
  if (panel && !d.open) d.showModal(); else if (!panel && d.open) d.close();
}

// ---- settings ----

const local = { advanced: false, setup: null, tries: null, places: false, held: null, pick: null, no: null, going: null };
export function openSettings() { local.pick = local.no = null; check(); placesNow(); open({ kind: "settings", name: "Settings", draw: settingsPanel }); }

const row = (name, says, control, now) => h("div", { class: "setting" }, h("div", null, h("b", null, name), h("p", null, says), now && h("p", { class: "now" }, now)), control);
const flip = (key, name, on, says, now) => row(name, says, toggle(on, name, (v) => save({ [key]: v })), now);

function settingsPanel() {
  const s = settings(), plex = store.state.plex || {};
  const link = s.nas_network || "ethernet", throttle = s.plex_throttle ?? true, yields = s.yield_to_visionary ?? true, sums = s.ai_summaries ?? true, fill = s.sound_fill ?? true;
  return [setup(), places(),
    flip("plex_throttle", "Plex throttle", throttle, throttle
      ? "While anyone is watching Plex, no film starts downloading or uploading, and a transfer already running slows to 25 MB/s, so the stream never stutters."
      : "Off: downloads and uploads run at full speed even while someone is watching Plex.",
      plex.at && `Last check ${duration(since(plex.at))} ago: ${plex.why || (plex.busy ? "streaming" : "no stream")}.`),
    h("div", { class: "setting tall" }, h("div", null, h("b", null, "NAS network"), h("p", null, {
      wifi: "Films move over Wi-Fi when it reaches the NAS, and over the cable only when it does not.",
      ethernet_only: "Films move over the cable or not at all: with it unplugged, a download or upload waits rather than crawl over the air.",
    }[link] || "Films move over the cable whenever it reaches the NAS, falling back to Wi-Fi, then to the configured route.")),
      choice("NAS network", [["ethernet", "Ethernet first"], ["wifi", "Wi-Fi first"], ["ethernet_only", "Ethernet only"]], link, (v) => save({ nas_network: v }))),
    // Only where there is a Visionary: a switch for a sibling that is not on that machine is inert.
    visionaryHere() && flip("yield_to_visionary", "Pause Visionary while working", yields, yields
      ? "While a film is scanned or rendered, Visionary stands its upscaling down so the two never fight over the machine. It picks up again when the pass ends or you deactivate the film."
      : "Off: Visionary keeps upscaling while LocalAngel works. Both share the machine, and each runs slower.",
      isRunning() && auto().current && (visionaryPaused() ? "Now: Visionary is paused for this pass." : "Now: Visionary is not paused.")),
    flip("ai_summaries", "AI summaries", sums, sums
      ? "Under the reason, each black screen says what is happening behind it, a sentence at a time, so the plot can still be followed. Applies to films rendered from now on."
      : "Off: a black screen shows only the reason it is black. Applies to films rendered from now on."),
    flip("sound_fill", "Fill muted words", fill, fill
      ? "Where a word is muted, a clean word is said in the same voice, or the room, traffic or music behind it carries on. The word is as gone as before: nothing from the moment it is said is used. Applies to films rendered from now on."
      : "Off: a muted word is plain silence. Applies to films rendered from now on."),
    savedLists(store.state.backup),
    advanced(s),
    h("p", { class: "foot" }, "These apply to every film. What a film is filtered to lives on the film.")];
}

/// VidAngel's lists are kept by the engine too (engine/vabackup.py): how many, and when it last looked.
const savedLists = (b) => b && h("div", { class: "setting" }, h("div", null, h("b", null, "Filter lists"), h("p", null,
  `${plural(b.films, "movie")}${b.shows ? ` and ${plural(b.shows, "show")}` : ""} saved here${b.left ? `, ${b.left.toLocaleString("en-US")} still to ask about` : ""}. `
  + (b.refused ? `Refused when it last asked, ${duration(since(b.refused))} ago.` : b.looked ? `Last looked ${duration(since(b.looked))} ago.` : "Not looked yet."))));

const fold = (name, isOpen, says, press, cls) => h("button", { type: "button", class: "fold" + (cls ? " " + cls : ""), "aria-expanded": String(isOpen), onclick: press }, icon(isOpen ? "down" : "right"), h("b", null, name), says && h("span", null, says));

function setup() {
  const pf = store.preflight, needs = ((pf && pf.checks) || []).filter((c) => c.ok === false), broken = pf && pf.hard_ok === false;
  const isOpen = local.setup ?? !!broken;
  return h("div", { class: "group" }, fold("Setup", isOpen, !pf ? "checking" : broken ? "needs attention" : needs.length ? plural(needs.length, "warning") : "complete", () => { local.setup = !isOpen; draw(); }, broken ? "bad" : ""),
    isOpen && h("div", { class: "inside" },
      !pf ? h("p", null, "Checking the tools, the models and the disk.") : !needs.length
        ? h("p", null, `All ${pf.checks.length} checks pass: tools, the detection worker, models, word list, calibration and disk space.`)
        : needs.map((c) => h("div", { class: "check" + ((c.severity || "fail") === "fail" ? " bad" : ""), key: c.id }, icon("fault"), h("div", null, h("b", null, c.id), c.detail && h("p", null, c.detail), c.fix && h("p", { class: "fix" }, c.fix)))),
      button(store.checking ? "Checking" : "Recheck everything", check, { busy: store.checking })));
}

// ---- where the library is ----

const PLACES = [["movies", "Movie folders", "Add a movie folder"], ["shows", "TV show folders", "Add a TV show folder"], ["finished", "Finished films", "Choose a folder for finished films"]];

async function placesNow() {
  const got = await folders();
  if (got.ok) local.held = got; else if (!local.held) local.no = got.reason;
  draw();
}
/// One folder more or less. The answer is what stands then; every page that says what is on the NAS asks again.
async function change(kind, action, path) {
  if (local.going) return;
  local.going = action + path; local.no = null; draw();
  const got = await folders({ kind, action, path });
  local.going = null;
  if (got.ok) { local.held = got; local.pick = null; outOfDate(); }
  else if (local.pick && action === "add") local.pick.error = got.reason;
  else local.no = got.reason;
  draw();
}
async function into(p, path) {
  const mine = ++p.turn;
  p.busy = true; p.error = null; p.typed = null; draw();
  const got = await folders({ action: "browse", path });
  if (mine !== p.turn) return;
  p.busy = false;
  p.error = got.error || got.reason || null;
  if (!p.error) Object.assign(p, { path: got.path, name: got.name, rows: got.rows });
  draw();
}

function places() {
  const held = local.held, away = held && PLACES.some(([k]) => held[k].some((f) => f.away));
  return h("div", { class: "group" }, fold("Library folders", local.places, away ? "one cannot be read" : held && !held.movies.length && !held.shows.length ? "none chosen yet" : null, () => { local.places = !local.places; draw(); }, away ? "bad" : ""),
    local.places && h("div", { class: "inside places" },
      local.no && h("p", { class: "bad", role: "alert" }, local.no),
      !held && !local.no && h("p", { class: "wait" }, spinner(), "Reading the NAS."),
      held && PLACES.map(([kind, name, add]) => h("div", { class: "place", key: kind }, h("h4", null, name),
        kind === "finished" && h("p", null, held.finished.length ? "Plex shows them only if this folder is in one of its libraries." : "Beside the original film."),
        h("ul", { class: "folders" }, held[kind].map((f) => h("li", { key: f.path }, icon("folder"), h("span", null, f.name,
          f.away ? h("i", { class: "bad" }, "cannot be read") : f.titles != null && h("i", null, plural(f.titles, "title"))),
          (kind === "finished" || held[kind].length > 1) && h("button", { type: "button", class: "x", "aria-label": `Take ${f.name} off the list`, "aria-busy": local.going === "remove" + f.path ? "true" : null, onclick: () => change(kind, "remove", f.path) },
            local.going === "remove" + f.path ? spinner() : icon("close"))))),
        local.pick && local.pick.kind === kind ? picker(local.pick, add)
          : button(kind !== "finished" ? "Add a folder" : held.finished.length ? "Choose another folder" : "Choose a folder", () => { local.pick = { kind, turn: 0, path: "/", name: "/", rows: null }; into(local.pick, "/"); }, { glyph: kind === "finished" ? "folder" : "plus" }))),
      held && h("p", { class: "foot" }, "Taking a folder off a list deletes nothing. Films that are in line already stay where they are.")));
}

function picker(p, name) {
  const up = p.path !== "/" ? parent(p.path) : null, adding = local.going === "add" + p.path;
  return h("div", { class: "pick" }, h("div", { class: "row spread" }, h("b", null, name), h("button", { type: "button", class: "x", "aria-label": "Close", onclick: () => { local.pick = null; draw(); } }, icon("close"))),
    h("form", { class: "row path", onsubmit: (e) => { e.preventDefault(); into(p, p.typed ?? p.path); } },
      h("input", { value: p.typed ?? p.name, "aria-label": "Folder on the NAS", autocapitalize: "off", autocomplete: "off", spellcheck: "false", enterkeyhint: "go", oninput: (e) => { p.typed = e.target.value; } }), h("button", { type: "submit", class: "btn" }, "Open")),
    p.error && h("p", { class: "bad", role: "alert" }, p.error),
    h("div", { class: "files" },
      up != null && h("button", { type: "button", key: "..", onclick: () => into(p, up) }, icon("up"), h("span", null, "Up one folder")),
      p.busy && h("p", { class: "wait", key: "wait" }, spinner(), "Reading the NAS."),
      !p.busy && p.rows && !p.rows.length && h("p", { class: "dim", key: "none" }, "No folders in this one."),
      !p.busy && (p.rows || []).map((r) => h("button", { type: "button", key: r.path, onclick: () => into(p, r.path) }, icon("folder"), h("span", null, r.name)))),
    up != null && !p.busy && button("Use this folder", () => change(p.kind, "add", p.path), { lit: true, busy: adding }));
}

function advanced(s) {
  const tries = local.tries ?? s.download_attempts ?? 3;
  const issues = (store.state.events || []).filter((e) => /_failed$/.test(e.kind || "") || ["error", "map_unusable"].includes(e.kind)).slice(-6).reverse();
  // A press shows at once and the next one steps from it: five quick presses are five.
  const set = async (n) => { local.tries = n; draw(); await save({ download_attempts: n }); if (local.tries === n) { local.tries = null; draw(); } };
  return h("div", { class: "group" }, fold("Advanced settings", local.advanced, null, () => { local.advanced = !local.advanced; draw(); }),
    local.advanced && h("div", { class: "inside" },
      row("Download tries", `A film whose download fails ${tries === 1 ? "once" : `${tries} times in a row`} is set aside and the run moves on to the next. Activate on its page tries it again.`,
        h("div", { class: "number" }, h("button", { type: "button", class: "x" + (tries > 1 ? "" : " gone"), "aria-label": "Fewer tries", disabled: tries <= 1, onclick: () => set(tries - 1) }, icon("minus")), h("b", null, tries),
          h("button", { type: "button", class: "x" + (tries < 20 ? "" : " gone"), "aria-label": "More tries", disabled: tries >= 20, onclick: () => set(tries + 1) }, icon("plus")))),
      issues.length > 0 && h("div", null, h("h4", null, "Recent issues"), h("ol", { class: "log bad" }, issues.map((e) => h("li", null, h("time", null, timeOfDay(e.at)), h("span", null, e.text || e.kind)))))));
}

// ---- add a film ----

const ROOT = "";       // the engine opens the first of the movie folders
export function openAdd() {
  const a = { tv: false, path: ROOT, rows: null, error: null, busy: false, find: "", tier: "PG", turn: 0, adding: null };
  open({ kind: "add", name: "Add from the NAS", draw: () => addPanel(a) });
  look(a, ROOT);
}

async function look(a, path) {
  const mine = ++a.turn;
  a.busy = true; a.error = null; a.typed = null; a.show = a.tv && !!path; draw();
  const got = await browse(a.tv ? { mode: "tv", ...(path ? { path } : {}) } : { mode: "movies", path });
  if (mine !== a.turn) return;
  a.busy = false;
  a.path = (got && got.path) || path || "";
  a.rows = (got && got.rows) || [];
  a.error = got ? got.error : "The engine did not answer. Try it again.";
  a.find = "";
  draw();
}
const parent = (p) => p.replace(/\/+$/, "").replace(/\/[^/]*$/, "") || "/";

function addPanel(a) {
  const find = typed(a.find), rows = (a.rows || []).filter((r) => (find ? typed(r.name).includes(find) : !r.mild));
  const kindOf = (v) => { const tv = v === "tv"; if (tv === a.tv) return; a.tv = tv; a.rows = null; look(a, tv ? "" : ROOT); };
  const take = async (r) => {
    if (r.dir) return look(a, r.path);
    if (a.adding) return;
    a.adding = r.path; a.error = null; draw();
    const why = await addFilm(r.path, a.tier);
    a.adding = null;
    if (why) { a.error = `Not added: ${why.replace(/\.$/, "")}.`; draw(); return; }
    outOfDate(); close(); go("film", { path: r.path });
  };
  const up = a.tv ? (a.show ? "" : null) : a.path !== "/" ? parent(a.path) : null;
  return [h("div", { class: "row spread" }, choice("Kind", [["movies", "Movies"], ["tv", "TV"]], a.tv ? "tv" : "movies", kindOf),
      h("div", { class: "row" }, h("span", { class: "dim" }, "Level"), choice("Level", LEVELS.map((l) => [l, l]), a.tier, (l) => { a.tier = l; draw(); }))),
    h("p", { class: "dim" }, LEVEL_SAYS[a.tier]),
    !a.tv && h("form", { class: "row path", onsubmit: (e) => { e.preventDefault(); look(a, a.typed ?? a.path); } },
      h("input", { value: a.path, "aria-label": "Folder on the NAS", autocapitalize: "off", autocomplete: "off", spellcheck: "false", enterkeyhint: "go", oninput: (e) => { a.typed = e.target.value; } }), h("button", { type: "submit", class: "btn" }, "Open")),
    (a.rows || []).length > 8 && h("input", { type: "search", value: a.find, placeholder: "Find in this list", "aria-label": "Find in this list", autocomplete: "off", oninput: (e) => { a.find = e.target.value; draw(); } }),
    a.error && h("p", { class: "bad", role: "alert" }, icon("fault"), a.error),
    h("div", { class: "files" },
      up != null && h("button", { type: "button", key: "..", onclick: () => look(a, up) }, icon("up"), h("span", null, a.tv ? "All shows" : "Up one folder")),
      a.busy && h("p", { class: "wait", key: "wait" }, spinner(), "Reading the NAS."),
      !a.busy && a.rows && !rows.length && !a.error && h("p", { class: "dim", key: "none" }, find ? "Nothing here is called that." : "Nothing to filter in this folder."),
      rows.map((r) => h("button", { type: "button", key: r.path || r.name, "aria-busy": a.adding === r.path ? "true" : null, onclick: () => take(r) }, icon(r.dir ? "folder" : "film"), h("span", null, r.name), h("i", null, a.adding === r.path ? "Adding" : a.tv ? r.ep : r.dir ? "" : size(r.size))))),
    h("p", { class: "foot" }, a.tv ? `A show opens. An episode is added at ${a.tier}.` : `A folder opens. A film is added at ${a.tier}.`)];
}

// ---- remove a film ----

export function openRemove(f) {
  open({ kind: "remove", name: "Remove this film?", draw: () => {
    const says = (glyph, text) => h("li", null, icon(glyph), text);
    return [h("p", { class: "named" }, f.title || f.source_name),
      h("ul", { class: "facts-of" }, says("films", "It frees one of the five places."),
        f.state === "done" && says("done", "Its filtered edition stays on the NAS."),
        Object.keys(f.counts || {}).length ? says("drive", "Its scan is archived, not deleted.") : f.state !== "done" && says("drive", "Nothing has been scanned yet, so there is nothing to keep."),
        f.plan && says("gear", "The switches set for it are not kept.")),
      h("div", { class: "row end" }, button("Keep it", close), button("Remove", async () => {
        close();
        const body = { action: "remove" };
        for (const k of ["fingerprint", "remote_path", "source_name"]) if (f[k]) body[k] = f[k];
        await press(`${shortTitle(f)} was not removed`, "/api/queue", body);
        outOfDate();
        if (location.hash.includes(new URLSearchParams({ path: filmKey(f) }).toString())) go("films", null, true);
      }, { lit: true }))];
  } });
}
