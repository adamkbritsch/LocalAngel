// What opens over the page: settings with the setup check, adding a film from the NAS, and removing
// one. A sheet from the bottom on a phone, a panel in the middle elsewhere. Every one has its X.

import { h, icon, toggle, choice, button, spinner } from "./dom.js";
import { store, draw, settings, save, press, addFilm, browse, check, since, visionaryHere, visionaryPaused, isRunning, auto } from "./store.js";
import { filmKey, shortTitle, duration, size, plural, timeOfDay, LEVELS, LEVEL_SAYS } from "./words.js";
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

const local = { advanced: false, setup: null, tries: null };
export function openSettings() { check(); open({ kind: "settings", name: "Settings", draw: settingsPanel }); }

const row = (name, says, control, now) => h("div", { class: "setting" }, h("div", null, h("b", null, name), h("p", null, says), now && h("p", { class: "now" }, now)), control);
const flip = (key, name, on, says, now) => row(name, says, toggle(on, name, (v) => save({ [key]: v })), now);

function settingsPanel() {
  const s = settings(), plex = store.state.plex || {};
  const link = s.nas_network || "ethernet", throttle = s.plex_throttle ?? true, yields = s.yield_to_visionary ?? true, sums = s.ai_summaries ?? true, fill = s.sound_fill ?? true;
  return [setup(),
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
      ? "While a film is scanned or rendered, Visionary stands its upscaling down so the two never fight over the machine. It picks up again when the pass ends or you deactivate."
      : "Off: Visionary keeps upscaling while Expurgate works. Both share the machine, and each runs slower.",
      isRunning() && auto().current && (visionaryPaused() ? "Now: Visionary is paused for this pass." : "Now: Visionary is not paused.")),
    flip("ai_summaries", "AI summaries", sums, sums
      ? "Under the reason, each black screen says in one sentence what is happening behind it, so the plot can still be followed. Applies to films rendered from now on."
      : "Off: a black screen shows only the reason it is black. Applies to films rendered from now on."),
    flip("sound_fill", "Fill muted words", fill, fill
      ? "Where a word is muted, a clean word is said in the same voice, or the room, traffic or music behind it carries on. The word is as gone as before: nothing from the moment it is said is used. Applies to films rendered from now on."
      : "Off: a muted word is plain silence. Applies to films rendered from now on."),
    savedLists(store.state.backup),
    advanced(s),
    h("p", { class: "foot" }, "These apply to every film. What a film is filtered to lives on the film.")];
}

/// VidAngel's lists are kept by the engine too (engine/vabackup.py): how many, and when it last looked.
const savedLists = (b) => b && h("div", { class: "setting" }, h("div", null, h("b", null, "VidAngel's lists"), h("p", null,
  `${plural(b.films, "movie")}${b.shows ? ` and ${plural(b.shows, "show")}` : ""} saved here${b.left ? `, ${b.left.toLocaleString("en-US")} still to ask about` : ""}. `
  + (b.refused ? `VidAngel refused to hand over more ${duration(since(b.refused))} ago.` : b.looked ? `Last looked ${duration(since(b.looked))} ago.` : "Not looked yet."))));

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

function advanced(s) {
  const tries = local.tries ?? s.download_attempts ?? 3;
  const issues = (store.state.events || []).filter((e) => /_failed$/.test(e.kind || "") || ["error", "map_unusable"].includes(e.kind)).slice(-6).reverse();
  // A press shows at once and the next one steps from it: five quick presses are five.
  const set = async (n) => { local.tries = n; draw(); await save({ download_attempts: n }); if (local.tries === n) { local.tries = null; draw(); } };
  return h("div", { class: "group" }, fold("Advanced settings", local.advanced, null, () => { local.advanced = !local.advanced; draw(); }),
    local.advanced && h("div", { class: "inside" },
      row("Download tries", `A film whose download fails ${tries === 1 ? "once" : `${tries} times in a row`} is set aside and the run moves on to the next. Start again on its page tries it again.`,
        h("div", { class: "number" }, h("button", { type: "button", class: "x" + (tries > 1 ? "" : " gone"), "aria-label": "Fewer tries", disabled: tries <= 1, onclick: () => set(tries - 1) }, icon("minus")), h("b", null, tries),
          h("button", { type: "button", class: "x" + (tries < 20 ? "" : " gone"), "aria-label": "More tries", disabled: tries >= 20, onclick: () => set(tries + 1) }, icon("plus")))),
      issues.length > 0 && h("div", null, h("h4", null, "Recent issues"), h("ol", { class: "log bad" }, issues.map((e) => h("li", null, h("time", null, timeOfDay(e.at)), h("span", null, e.text || e.kind)))))));
}

// ---- add a film ----

const ROOT = "/Media/Movies";
export function openAdd() {
  const a = { tv: false, path: ROOT, rows: null, error: null, busy: false, find: "", tier: "PG", turn: 0, adding: null };
  open({ kind: "add", name: "Add from the NAS", draw: () => addPanel(a) });
  look(a, ROOT);
}

async function look(a, path) {
  const mine = ++a.turn;
  a.busy = true; a.error = null; draw();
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
  const find = a.find.trim().toLowerCase(), rows = (a.rows || []).filter((r) => !find || (r.name || "").toLowerCase().includes(find));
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
  const up = a.tv ? (a.rows && a.rows.some((r) => !r.dir) ? "" : null) : a.path !== "/" ? parent(a.path) : null;
  return [h("div", { class: "row spread" }, choice("Kind", [["movies", "Movies"], ["tv", "TV"]], a.tv ? "tv" : "movies", kindOf),
      h("div", { class: "row" }, h("span", { class: "dim" }, "Level"), choice("Level", LEVELS.map((l) => [l, l]), a.tier, (l) => { a.tier = l; draw(); }))),
    h("p", { class: "dim" }, LEVEL_SAYS[a.tier]),
    !a.tv && h("form", { class: "row path", onsubmit: (e) => { e.preventDefault(); look(a, a.typed ?? a.path); a.typed = null; } },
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
        f.plan && says("gear", `The switches set for it are not kept. Adding it back starts them from ${f.tier || "PG"} again.`)),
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
