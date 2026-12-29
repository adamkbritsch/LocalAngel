import AppKit
import SwiftUI

// THE FILM'S PAGE, ACTUALLY DRAWN, in every build. A typecheck and a clean compile both passed
// on a view that aborted the whole app the first time it was put on screen (live-caught
// 2026-12-27: the review player linked SwiftUI's video overlay without AVKit under it, and only
// drawing it showed that). The player is gone; the lesson is not. This decodes the engine's own
// JSON shapes, draws the real FilmPage in each state a film goes through in a window that is
// never shown, and exits 0. An abort, a shape that no longer decodes, or a page that draws
// nothing is the build failing.
//
// No Dock icon, no focus, nothing on screen. Given a folder as its argument it also leaves a
// PNG of each state there, which is how the page is looked at without taking the screen.

func say(_ line: String) { FileHandle.standardError.write((line + "\n").data(using: .utf8)!) }

// The engine's shapes (GET /api/plan and a /api/state queue row), with a made-up title.
let planJSON = """
{"ok": true, "matched": true, "remote_path": "/Media/Movies/A Film (2001)/A Film (2001).mkv",
 "title": "A Film", "year": 2001, "tier": "PG", "queued": true, "plan": null, "reason": null,
 "work": {"title": "A Film", "year": 2001, "rating": "R", "runtime": 6000,
          "description": "Two people talk for a hundred minutes, and one of them drives. The talk goes badly, the driving goes worse, and by the end nobody is where they meant to be."},
 "groups": [
  {"key": "word:fuck", "kind": "word", "category": "language", "section": "Language", "root": "Profanity",
   "title": "fuck", "count": 3, "seconds": 0, "actions": ["mute", "keep"], "default": "mute", "choice": "mute", "locked": false,
   "tags": [{"id": "1", "start": 288, "end": 288, "choice": "mute"}, {"id": "2", "start": 600, "end": 600, "choice": "keep"},
            {"id": "3", "start": 3900, "end": 3900, "choice": "mute"}]},
  {"key": "word:hell", "kind": "word", "category": "language", "section": "Language", "root": "Profanity",
   "title": "hell", "count": 1, "seconds": 0, "actions": ["mute", "keep"], "default": "keep", "choice": "keep", "locked": false,
   "tags": [{"id": "4", "start": 306, "end": 306, "choice": "keep"}]},
  {"key": "words:Racial & Bigoted Slurs", "kind": "word", "category": "language", "section": "Language",
   "root": "Racial & Bigoted Slurs", "title": "Racial & Bigoted Slurs, other words", "count": 2, "seconds": 0,
   "actions": ["mute", "keep"], "default": "mute", "choice": "mute", "locked": false,
   "tags": [{"id": "5", "start": 1308, "end": 1308, "choice": "mute"}, {"id": "6", "start": 1400, "end": 1400, "choice": "mute"}]},
  {"key": "scene:Nudity & Immodesty", "kind": "scene", "category": "nudity", "section": "Sex & Nudity",
   "root": "Nudity & Immodesty", "title": "Nudity & Immodesty", "count": 2, "seconds": 36,
   "actions": ["filter", "keep"], "default": "filter", "choice": "filter", "locked": false,
   "tags": [{"id": "7", "start": 3852, "end": 3870, "choice": "filter"}, {"id": "8", "start": 4000, "end": 4000, "choice": "filter"}]},
  {"key": "immodesty:Nudity & Immodesty", "kind": "scene", "category": "nudity", "section": "Sex & Nudity",
   "root": "Nudity & Immodesty", "title": "Nudity & Immodesty, immodesty", "count": 1, "seconds": 12,
   "actions": ["filter", "keep"], "default": "filter", "choice": "filter", "locked": false,
   "tags": [{"id": "16", "start": 4992, "end": 4998, "choice": "filter"}]},
  {"key": "scene:Graphic Violence", "kind": "scene", "category": "violence", "section": "Violence",
   "root": "Graphic Violence", "title": "Graphic Violence", "count": 1, "seconds": 36,
   "actions": ["filter", "keep"], "default": "filter", "choice": "filter", "locked": false,
   "tags": [{"id": "9", "start": 2532, "end": 2562, "choice": "filter"}]},
  {"key": "gesture:Sex", "kind": "scene", "category": "nudity", "section": "Sex & Nudity", "root": "Sex",
   "title": "Sex, crude gesture", "count": 1, "seconds": 6, "actions": ["filter", "keep"],
   "default": "filter", "choice": "filter", "locked": false,
   "tags": [{"id": "10", "start": 1266, "end": 1266, "choice": "filter"}]},
  {"key": "sound:Nudity & Immodesty", "kind": "sound", "category": "nudity", "section": "Sex & Nudity",
   "root": "Nudity & Immodesty", "title": "Nudity & Immodesty, sound only", "count": 2, "seconds": 0,
   "actions": ["mute", "keep"], "default": "mute", "choice": "mute", "locked": false,
   "tags": [{"id": "11", "start": 4100, "end": 4100, "choice": "mute"}, {"id": "12", "start": 4200, "end": 4200, "choice": "mute"}]},
  {"key": "scene:Drugs & Alcohol", "kind": "scene", "category": "violence", "section": "Other",
   "root": "Drugs & Alcohol", "title": "Drugs & Alcohol", "count": 2, "seconds": 30,
   "actions": ["filter", "keep"], "default": "filter", "choice": "filter", "locked": false,
   "tags": [{"id": "13", "start": 1848, "end": 1866, "choice": "filter"}, {"id": "14", "start": 2022, "end": 2022, "choice": "filter"}]},
  {"key": "scene:unnamed", "kind": "scene", "category": "violence", "section": "Other",
   "root": "Other marked scenes", "title": "Other marked scenes", "count": 1, "seconds": 12,
   "actions": ["filter", "keep"], "default": "filter", "choice": "filter", "locked": false,
   "tags": [{"id": "15", "start": 5262, "end": 5268, "choice": "filter"}]}
 ]}
"""

/// A title VidAngel does not carry, as the engine answers for one.
let noPlanJSON = """
{"ok": true, "matched": false, "remote_path": "/Media/Movies/A Film (2001)/A Film (2001).mkv",
 "title": "A Film", "year": 2001, "tier": "PG", "queued": true, "plan": null, "groups": [],
 "reason": "no VidAngel work matched 'A Film'", "work": null}
"""

func filmJSON(_ extra: String) -> String {
    """
    {"fingerprint": null, "source_name": "A Film (2001).mkv", "title": "A Film (2001).mkv", "tier": "PG",
     "remote_path": "/Media/Movies/A Film (2001)/A Film (2001).mkv", "dv_profile": "8.1", \(extra)}
    """
}

/// VidAngel did not answer (engine: vidangel.unreachable).
let unreachedPlanJSON = """
{"ok": true, "matched": false, "unreachable": true, "title": "A Film", "year": 2001, "tier": "PG",
 "remote_path": "/Media/Movies/A Film (2001)/A Film (2001).mkv", "queued": true, "plan": null, "groups": [],
 "reason": "VidAngel could not be reached (URLError: no route to host)", "work": null}
"""

/// A film that is waiting, or that failed at a step, in the words the engine has for it.
func pipelineJSON(waiting: String? = nil, step: String = "download", failed: String? = nil) -> String {
    let w = waiting.map { #"{"reason": "\#($0)", "since": \#(Date().timeIntervalSince1970 - 252)}"# } ?? "null"
    let e = failed.map { #"{"step": "\#(step)", "message": "\#($0)"}"# } ?? "null"
    let order = [("download", "Download", 1), ("transcribe", "Transcribe", 1), ("vidangel", "Match VidAngel's list", 1),
                 ("render", "Render", 2), ("upload", "Upload", 2)]
    let at = order.firstIndex { $0.0 == step } ?? 0
    let rows = order.enumerated().map { i, s in
        let st = i < at ? "done" : (i > at ? "pending" : (failed == nil ? "running" : "failed"))
        let more = i < at ? #", "seconds": 311"# : (i == at && failed != nil ? #", "detail": "\#(failed!)""# : "")
        return #"{"key": "\#(s.0)", "title": "\#(s.1)", "pass": \#(s.2), "status": "\#(st)"\#(more)}"#
    }
    return #""pipeline": {"waiting": \#(w), "error": \#(e), "summary": "", "steps": [\#(rows.joined(separator: ", "))]}"#
}

let started = #""decide": "needed", "plan": {"groups": {}, "tags": {}}, "#
/// The engine's own refusals (engine/slotfit.py, diskroom.py, runners.py), word for word.
let wrongVersion = "VidAngel's filters could not be confirmed for this file: VidAngel's timestamps do not line up with this file at any offset: the best one places 9 of 214 marked words on a heard word, and 7 would land by chance. Nothing was filtered."
let noRoom = "not enough room: this film is 43 GB and a render holds about 4 times that, so it still needs about 172 GB, and the disk Expurgate works on has 60 GB free."
let notFound = "download failed 3 times: not found on the NAS (SIZE refused)."

let steps = """
"pipeline": {"waiting": null, "error": null, "summary": "downloading, 41%", "steps": [
  {"key": "decide", "title": "Filters", "pass": 0, "status": "done"},
  {"key": "download", "title": "Download", "pass": 1, "status": "running", "done": 19.4e9, "total": 47.4e9, "unit": "bytes", "eta_seconds": 420},
  {"key": "transcribe", "title": "Transcribe", "pass": 1, "status": "pending"},
  {"key": "render", "title": "Render", "pass": 2, "status": "pending"}]}
"""

/// Each state a film goes through, as the engine would describe it.
let states: [(name: String, film: String, running: Bool)] = [
    ("checking", filmJSON(#""state": "unscanned", "decide": "checking", "plan": null, "needs_decision": true"#), false),
    ("unreached", filmJSON(#""state": "unscanned", "decide": "checking", "unreached": true, "plan": null, "needs_decision": true"#), false),
    ("queued", filmJSON(#""state": "unscanned", "decide": "needed", "plan": {"groups": {}, "tags": {}}"#), false),
    ("stopped", filmJSON(#""state": "unscanned", "# + started + pipelineJSON(step: "transcribe")), false),
    ("waiting", filmJSON(#""state": "unscanned", "# + started + pipelineJSON(waiting: "someone is streaming from Plex")), true),
    ("wrong-version", filmJSON(#""state": "failed", "note": "\#(wrongVersion)", "# + started + pipelineJSON(step: "vidangel", failed: wrongVersion)), false),
    ("no-room", filmJSON(#""state": "unscanned", "# + started + pipelineJSON(failed: noRoom)), false),
    ("not-found", filmJSON(#""state": "unscanned", "# + started + pipelineJSON(failed: notFound)), false),
    ("ready", filmJSON(#""state": "unscanned", "decide": "needed", "plan": null, "needs_decision": true"#), false),
    ("working", filmJSON(#""state": "unscanned", "decide": "needed", "plan": {"groups": {"word:fuck": "mute"}, "tags": {"2": "keep"}}, "#
                         + steps), true),
    ("unavailable", filmJSON(#""state": "unscanned", "decide": "none", "plan": null, "unavailable": true"#), false),
    ("failed", filmJSON(#""state": "failed", "decide": "needed", "plan": {"groups": {}, "tags": {}}, "note": "VidAngel's filters could not be confirmed for this file: too few of the listed words were found. Nothing was filtered.""#), false),
    ("done", filmJSON(#""state": "done", "state_detail": "rendered A Film (2001) {edition-Filtered PG} [2160p].mkv", "decide": "needed", "plan": {"groups": {}, "tags": {}}"#), false),
    // An edition a gate refused, in the engine's own words (the Ally, 2026-12-28).
    ("refused", filmJSON(#""state": "failed", "decide": "needed", "plan": {"groups": {}, "tags": {}}, "pipeline": {"waiting": null, "summary": "", "error": {"step": "qc", "message": "output rejected: mask QC failed: 1 of 216 probe(s) disagree with the approved mask across 1 of 8 moment(s) — mask QC: moment m0047 frame 94590 (before_start) probe centre at (0.5000, 0.5000) reads Y=70 Cb=511 Cr=512, which is black where nothing was approved — and the source reads Y=79 Cb=513 Cr=510 there, so this black is not the film's own: the black screen covers a frame outside its scene (shipped nothing)"}, "steps": [{"key": "decide", "title": "Filters", "pass": 0, "status": "done"}, {"key": "render", "title": "Render", "pass": 2, "status": "done"}, {"key": "qc", "title": "Checks", "pass": 2, "status": "failed", "detail": "output rejected: mask QC failed"}]}"#), false),
    // A finished film whose level menu has been moved: another edition is one press away.
    ("another", filmJSON(#""state": "done", "decide": "needed", "plan": {"groups": {}, "tags": {}}"#), false),
]

/// The gear's popover, from the engine's own state shape: a stream on with one recent failure,
/// and a quiet engine with the throttle off, one download try, AI summaries and the fill off and no failures.
let settingsStates: [(name: String, state: String)] = [
    ("settings", #"""
     {"settings": {"plex_throttle": true, "yield_to_visionary": true, "nas_network": "ethernet",
                   "download_attempts": 3, "pause_for_ai_session": true, "deliver_to": "",
                   "ai_summaries": true, "sound_fill": true},
      "plex": {"busy": true, "why": "someone is streaming from Plex", "at": 1798403765.0},
      "visionary": {"present": true},
      "events": [{"kind": "download_failed", "at": 1798403000.0,
                  "text": "download failed: path a.mkv, why not found on the NAS (SIZE refused)"}]}
     """#),
    ("settings-quiet", #"""
     {"settings": {"plex_throttle": false, "nas_network": "ethernet_only", "download_attempts": 1,
                   "ai_summaries": false, "sound_fill": false},
      "visionary": {"present": false}, "events": []}
     """#),
]

/// The sidebar's rows, from the engine's own state shape: a film being worked on (no Remove on
/// its row: removing it would orphan the work), one waiting whose long name wraps, one done.
func rowJSON(_ name: String, _ extra: String) -> String {
    """
    {"fingerprint": null, "source_name": "\(name).mkv", "title": "\(name).mkv", "tier": "PG",
     "remote_path": "/Media/Movies/\(name)/\(name).mkv", "dv_profile": "8.1", \(extra)}
    """
}

let preflightJSON = """
{"hard_ok": false, "failed": 1, "warned": 1, "checks": [
 {"id": "tool:x265", "ok": true, "severity": "fail", "detail": "present", "fix": ""},
 {"id": "disk", "ok": false, "severity": "fail", "detail": "60 GB free where the engine works", "fix": "a film needs about four times its own size"},
 {"id": "model:describer", "ok": false, "severity": "warn", "detail": "the describing model is not there", "fix": "worker/lib/fetch_describer.py"}]}
"""

let libraryJSON = """
{"path": "/Media/Movies", "error": null, "rows": [
 {"name": "A Film (2001)", "dir": true, "path": "/Media/Movies/A Film (2001)"},
 {"name": "Another Film (2011)", "dir": true, "path": "/Media/Movies/Another Film (2011)"},
 {"name": "A Film (2001) [2160p UHD BluRay HDR10 DV HEVC 10bit TrueHD 7.1 Atmos].mkv", "dir": false, "size": 47400494055, "path": "/Media/Movies/x.mkv"}]}
"""

let sidebarJSON = """
{"max_queue": 5, "status_line": "Preparing A Film (2001). Download 41%",
 "events": [
  {"kind": "pass1_start", "at": 1798403000.0, "text": "scan started: A Film (2001).mkv"},
  {"kind": "download_parked", "at": 1798403765.0, "text": "set aside: Another Film (2011).mkv, not enough room"}],
 "automation": {"running": true, "enabled": true, "current": ["pass1", "/Media/Movies/A Film (2001)/A Film (2001).mkv"]},
 "queue": [
  \(rowJSON("A Film (2001)", #""state": "unscanned", "decide": "needed", "plan": {"groups": {}, "tags": {}}, "# + steps)),
  \(rowJSON("A Much Longer Film Title That Has To Wrap Onto A Second Line (1994)", #""state": "unscanned", "decide": "needed", "plan": {"groups": {}, "tags": {}}"#)),
  \(rowJSON("Another Film (2011)", #""state": "done", "decide": "needed", "plan": {"groups": {}, "tags": {}}"#))
 ]}
"""

// VidAngel's pages, as the engine answers them (engine/catalog.py): one title of each mark, and
// one the NAS could not be asked about.
func workJSON(_ title: String, _ year: Int, _ status: String, _ slug: String, _ kind: String = "movie") -> String {
    """
    {"id": 1, "slug": "\(slug)", "type": "\(kind)", "title": "\(title)", "year": \(year), "rating": "R",
     "poster": null, "tags": 9, "path": null, "status": \(status)}
    """
}
let worksJSON = "[" + [("A Film", 2001, "\"queued\""), ("Another Film", 2011, "\"here\""), ("A Much Longer Title Than Fits", 1994, "\"away\""),
                       ("Unmarked", 2020, "null"), ("Fifth", 1999, "\"away\""), ("Sixth", 1999, "\"away\""), ("Seventh", 1999, "\"away\""),
                       ("Eighth", 1999, "\"away\"")].enumerated().map { workJSON($1.0, $1.1, $1.2, "t-\($0)") }.joined(separator: ",") + "]"
let homeJSON = """
{"ok": true, "library_error": null, "rows": [{"name": "New on VidAngel", "slug": "new", "works": \(worksJSON)},
 {"name": "Top 10 Movies Today", "slug": "top", "works": \(worksJSON)}, {"name": "Trending Comedies", "slug": null, "works": \(worksJSON)}]}
"""
let listJSON = #"{"ok": true, "more": false, "next": 100, "library_error": "no route to host", "works": "# + worksJSON + "}"
func titlePageJSON(_ status: String, _ more: String, kind: String = "movie") -> String {
    """
    {"ok": true, "library_error": null, "title": {"id": 1249, "slug": "drive-6bfce", "type": "\(kind)", "title": "A Film", "year": 2001,
     "rating": "R", "poster": null, "tags": 85, "runtime": 6000, "genres": ["Crime", "Drama"], "status": \(status), "path": "/M/A Film (2001)",
     "description": "Two people talk for a hundred minutes, and one of them drives. The talk goes badly and the driving goes worse.",
     "counts": {"f_words": 31, "profanity": 12, "blasphemy": 3, "sex_nudity_minutes": 1.58, "extreme_violence_minutes": 4.75}\(more)}}
    """
}
let titleJSON = titlePageJSON("\"here\"", #", "files": [{"name": "A Film (2001) {edition-Theatrical} [2160p UHD BluRay HDR10 DV HEVC 10bit TrueHD 7.1 Atmos].mkv", "size": 47400494055, "path": "/M/a.mkv"}, {"name": "A Film (2001) [1080p].mkv", "size": 9400494055, "path": "/M/b.mkv"}]"#)
let titleStates: [(String, String)] = [
    ("title-one", titlePageJSON("\"here\"", #", "files": [{"name": "A Film (2001).mkv", "size": 47400494055, "path": "/M/a.mkv"}]"#)),
    ("title-two", titleJSON), ("title-queued", titlePageJSON("\"queued\"", "")), ("title-away", titlePageJSON("\"away\"", "")),
    ("title-unmarked", titlePageJSON("\"unmarked\"", "")), ("title-unknown", titlePageJSON("null", "")),
    ("title-show", titlePageJSON("\"here\"", """
     , "seasons": [{"number": 1, "title": "Season 1", "episodes": [
       {"id": 1, "number": 1, "title": "Freedom Day", "description": "A plan is thrown off course.", "status": "here", "path": "/T/1.mkv"},
       {"id": 2, "number": 2, "title": "Holston's Pick", "description": "Somebody new.", "status": "queued", "path": "/T/2.mkv"},
       {"id": 3, "number": 3, "title": "Machines", "description": "", "status": "away", "path": null},
       {"id": 4, "number": 10, "title": "Outside", "description": null, "status": "unmarked", "path": null}]},
      {"number": 2, "title": "Season 2", "episodes": []}]
     """, kind: "show"))]

/// The window at one of VidAngel's pages.
@MainActor func windowAt(_ places: [Place], _ state: StateDTO) -> some View {
    let store = AppStore()
    store.link = .up
    store.state = state
    let catalog = Catalog(store: store)
    if let first = places.first { catalog.open(first) }
    places.dropFirst().forEach { catalog.push($0) }
    return VStack(spacing: 0) {
        HeaderBar(store: store)
        HStack(spacing: 0) { FilmsSidebar(store: store, catalog: catalog); MainPane(store: store, catalog: catalog) }
    }
}

@MainActor func run() {
    let out = CommandLine.arguments.count > 1 ? URL(fileURLWithPath: CommandLine.arguments[1]) : nil
    let decoder = JSONDecoder()
    guard let plan = try? decoder.decode(PlanViewDTO.self, from: Data(planJSON.utf8)),
          let noPlan = try? decoder.decode(PlanViewDTO.self, from: Data(noPlanJSON.utf8)),
          let unreached = try? decoder.decode(PlanViewDTO.self, from: Data(unreachedPlanJSON.utf8)) else {
        say("page smoke FAILED: the engine's filter shape no longer decodes")
        exit(1)
    }
    var hosts: [(String, NSHostingView<AnyView>, NSWindow)] = []
    for (i, st) in states.enumerated() {
        guard let film = try? decoder.decode(FilmDTO.self, from: Data(st.film.utf8)) else {
            say("page smoke FAILED: the engine's film shape no longer decodes (\(st.name))")
            exit(1)
        }
        let store = AppStore()
        if st.name == "queued", let s = try? decoder.decode(StateDTO.self, from: Data(#"{"automation": {"running": true, "enabled": true, "current": ["pass1", "/Media/Movies/Another.mkv"]}}"#.utf8)) {
            store.state = s
        }
        if st.running, let path = film.remote_path {
            // The runner is on this film: what the engine's state says while it works.
            let auto = #"{"automation": {"running": true, "enabled": true, "current": ["pass1", "\#(path)"]}}"#
            if let s = try? decoder.decode(StateDTO.self, from: Data(auto.utf8)) { store.state = s }
        }
        // ALWAYS seeded: a page with no seed asks the engine on this Mac, which asks VidAngel,
        // and a build must reach neither (the first draft of this did, for the unavailable state).
        let page = FilmPage(store: store, film: film,
                            seed: ["unavailable": noPlan, "checking": noPlan, "unreached": unreached][st.name] ?? plan,
                            seedAgain: st.name == "another" ? "G" : nil)
            .padding(20).frame(width: 1020).background(DS.bg)
        let host = NSHostingView(rootView: AnyView(page))
        let window = NSWindow(contentRect: NSRect(x: -30000, y: -30000 - CGFloat(i) * 1200, width: 1020, height: 900),
                              styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentView = host
        window.orderBack(nil)
        hosts.append((st.name, host, window))
    }

    for (i, st) in settingsStates.enumerated() {
        guard let state = try? decoder.decode(StateDTO.self, from: Data(st.state.utf8)) else {
            say("page smoke FAILED: the engine's state shape no longer decodes (\(st.name))")
            exit(1)
        }
        let store = AppStore()
        store.state = state
        let host = NSHostingView(rootView: AnyView(SettingsPopover(store: store, forDrawing: true)))
        let window = NSWindow(contentRect: NSRect(x: -32000, y: -30000 - CGFloat(i) * 1400, width: 430, height: 1200),
                              styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentView = host
        window.orderBack(nil)
        hosts.append((st.name, host, window))
    }

    guard let listed = try? decoder.decode(StateDTO.self, from: Data(sidebarJSON.utf8)),
          (listed.queue ?? []).count == 3 else {
        say("page smoke FAILED: the engine's state shape no longer decodes (sidebar)")
        exit(1)
    }
    do {
        let store = AppStore()
        store.state = listed
        let side = FilmsSidebar(store: store, catalog: Catalog(store: store)).frame(height: 620).background(DS.bg)
        let host = NSHostingView(rootView: AnyView(side))
        let window = NSWindow(contentRect: NSRect(x: -34000, y: -30000, width: FilmsSidebar.width, height: 620),
                              styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentView = host
        window.orderBack(nil)
        hosts.append(("sidebar", host, window))
    }

    // THE WINDOW, from the app's own RootView asking the paper engine as it asks the real one: a
    // working queue, and the first time anybody opens it. Then the pieces a picture of the
    // window cannot show: the bar when something is wrong, the sheets, the log.
    func draw(_ name: String, _ view: some View, width: CGFloat, height: CGFloat? = nil) {
        let host = NSHostingView(rootView: AnyView(view.frame(width: width).frame(height: height)
            .background(DS.bg).environment(\.colorScheme, .dark)))
        let window = NSWindow(contentRect: NSRect(x: -42000, y: -30000 - CGFloat(hosts.count) * 1300,
                                                  width: width, height: height ?? 400),
                              styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.appearance = NSAppearance(named: .darkAqua)
        window.contentView = host
        window.orderBack(nil)
        hosts.append((name, host, window))
    }
    draw("window", RootView(), width: AppWindow.width, height: AppWindow.height)
    do {
        let store = AppStore()
        store.link = .up
        store.state = (try? decoder.decode(StateDTO.self, from: Data(#"{"status_line": "Off. No films yet.", "queue": [], "max_queue": 5}"#.utf8))) ?? StateDTO()
        draw("window-empty", windowAt([], store.state), width: AppWindow.width, height: AppWindow.height)
    }
    // VIDANGEL'S PAGES, each in the window it is seen in.
    draw("browse", windowAt([.rows(nil)], listed), width: AppWindow.width, height: AppWindow.height)
    draw("search", windowAt([.search], listed), width: AppWindow.width, height: AppWindow.height)
    draw("list", windowAt([.rows("movie"), .list(TitleListAsk(name: "Trending Comedies", category: "tc", kind: "movie"))], listed),
         width: AppWindow.width, height: AppWindow.height)
    draw("site", windowAt([.web("/movie/drive-6bfce")], listed), width: AppWindow.width, height: 420)
    draw("browse-old-engine", windowAt([.rows("show")], listed), width: AppWindow.width, height: 420)
    for (name, _) in titleStates {
        draw(name, windowAt([.rows(nil), .title(TitleRef(kind: "movie", slug: name))], listed),
             width: AppWindow.width, height: name == "title-show" ? AppWindow.height : 640)
    }
    draw("window-refused", VStack(spacing: 0) {
        let store = headerStore("refused", StateDTO())
        HeaderBar(store: store)
        HStack(spacing: 0) { FilmsSidebar(store: store, catalog: Catalog(store: store)); FilmDetail(store: store) }
    }, width: AppWindow.width, height: 420)
    draw("headers", VStack(spacing: 14) {
        ForEach(["looking", "offline", "refused", "unreadable", "notice", "working"], id: \.self) { name in
            HeaderBar(store: headerStore(name, listed))
        }
    }, width: AppWindow.width)
    if let film = (listed.queue ?? []).first {
        draw("remove", RemoveFilmSheet(film: film, onCancel: {}, onConfirm: {}), width: 430)
    }
    if let film = (listed.queue ?? []).first(where: { $0.state == "done" }) {
        draw("remove-done", RemoveFilmSheet(film: film, onCancel: {}, onConfirm: {}), width: 430)
    }
    draw("add", AddFilmSheet(store: AppStore(), onClose: {}), width: 620)
    draw("log", RunnerLog(events: listed.events ?? [], open: true), width: 980)

    // VIDANGEL'S REAL PAGES, for a look by hand: EXPURGATE_CATALOG names a folder of answers from
    // GET /api/catalog (home.json, titles.json, title.json, show.json). The posters are fetched
    // from VidAngel then, and never in a build.
    if ProcessInfo.processInfo.environment["EXPURGATE_CATALOG"] != nil {
        for (name, places) in [("live-browse", [Place.rows(nil)]), ("live-search", [.search]),
                               ("live-title", [.title(TitleRef(kind: "movie", slug: "live"))]),
                               ("live-show", [.title(TitleRef(kind: "show", slug: "live"))])] {
            draw(name, windowAt(places, listed), width: AppWindow.width, height: AppWindow.height)
        }
    }

    // THE ENGINE'S REAL ANSWERS, when they are given (2026-12-28): after the folder, a file
    // holding GET /api/state and one file per film holding its GET /api/plan. Every film in
    // that state is drawn with its own filters, and the sidebar from the same state, as
    // live-<n>.png (its steps, opened, as live-<n>-steps.png) and live-sidebar.png. The made-up shapes above are what this file's author
    // believed the engine says; these are what it says, and a real answer that does not
    // decode fails here instead of leaving the app's window empty. Never part of a build.
    let live = Array(CommandLine.arguments.dropFirst(2))
    if let statePath = live.first {
        guard let data = FileManager.default.contents(atPath: statePath),
              let state = try? decoder.decode(StateDTO.self, from: data) else {
            say("page smoke FAILED: the engine's real state does not decode (\(statePath))")
            exit(1)
        }
        var plans: [String: PlanViewDTO] = [:]
        for path in live.dropFirst() {
            guard let data = FileManager.default.contents(atPath: path) else {
                say("page smoke FAILED: cannot read \(path)")
                exit(1)
            }
            do {
                let plan = try decoder.decode(PlanViewDTO.self, from: data)
                if let rp = plan.remote_path { plans[rp] = plan }
            } catch {
                say("page smoke FAILED: the engine's real filters do not decode (\(path)): \(error)")
                exit(1)
            }
        }
        for (i, film) in (state.queue ?? []).enumerated() {
            let store = AppStore()
            store.state = state
            let seed = film.remote_path.flatMap { plans[$0] } ?? noPlan
            let page = FilmPage(store: store, film: film, seed: seed)
                .padding(20).frame(width: 1020).background(DS.bg)
            let host = NSHostingView(rootView: AnyView(page))
            let window = NSWindow(contentRect: NSRect(x: -36000, y: -30000 - CGFloat(i) * 2400, width: 1020, height: 900),
                                  styleMask: [.borderless], backing: .buffered, defer: false)
            window.isReleasedWhenClosed = false
            window.contentView = host
            window.orderBack(nil)
            hosts.append(("live-\(i + 1)", host, window))
            // Its steps, opened: a finished film's page folds them away, and what each row
            // says (how long, what it found, what went up) is where a wording goes wrong.
            let steps = PipelineTimeline(film: film, current: false, unfolded: true)
                .padding(20).frame(width: 1020).background(DS.bg)
            let stepsHost = NSHostingView(rootView: AnyView(steps))
            let stepsWindow = NSWindow(contentRect: NSRect(x: -40000, y: -30000 - CGFloat(i) * 2400, width: 1020, height: 900),
                                       styleMask: [.borderless], backing: .buffered, defer: false)
            stepsWindow.isReleasedWhenClosed = false
            stepsWindow.contentView = stepsHost
            stepsWindow.orderBack(nil)
            hosts.append(("live-\(i + 1)-steps", stepsHost, stepsWindow))
        }
        let store = AppStore()
        store.state = state
        let side = FilmsSidebar(store: store, catalog: Catalog(store: store)).frame(height: 620).background(DS.bg)
        let host = NSHostingView(rootView: AnyView(side))
        let window = NSWindow(contentRect: NSRect(x: -38000, y: -30000, width: FilmsSidebar.width, height: 620),
                              styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentView = host
        window.orderBack(nil)
        hosts.append(("live-sidebar", host, window))
    }

    // Every view is laid out FIRST and the wait counted from there: laying them all out takes
    // longer than the wait did, so whether a sheet's first listing was in the picture was luck.
    Task { @MainActor in
        for h in hosts { h.1.layoutSubtreeIfNeeded() }
        try? await Task.sleep(nanoseconds: PaperEngine.pictures ? 9_000_000_000 : 1_200_000_000)
        do {
            for (name, host, window) in hosts {
                host.layoutSubtreeIfNeeded()
                let size = host.fittingSize
                guard size.width > 100, size.height > 40 else {
                    say("page smoke FAILED: the \(name) page drew nothing (\(Int(size.width)) x \(Int(size.height)))")
                    exit(1)
                }
                window.setContentSize(size)
                host.layoutSubtreeIfNeeded()
                if let out, let rep = host.bitmapImageRepForCachingDisplay(in: host.bounds) {
                    host.cacheDisplay(in: host.bounds, to: rep)
                    try? rep.representation(using: .png, properties: [:])?
                        .write(to: out.appendingPathComponent(name.hasPrefix("live-") ? "\(name).png" : "page-\(name).png"))
                }
            }
            print("page smoke: the film's page drawn in \(states.count) states, Settings in \(settingsStates.count), "
                  + "the window, its sheets and its bar; the app's answers to the engine checked")
            exit(0)
        }
    }
}

/// GET /api/catalog on paper.
func catalogAnswer(_ sent: [String: Any]) -> PaperEngine.Answer? {
    let page = sent["page"] as? String ?? "", slug = sent["slug"] as? String ?? ""
    if let dir = ProcessInfo.processInfo.environment["EXPURGATE_CATALOG"], sent["kind"] == nil || slug == "live" {
        let name = page == "title" ? (sent["kind"] as? String == "show" ? "show" : "title") : page
        if let s = try? String(contentsOfFile: "\(dir)/\(name).json", encoding: .utf8) { return .init(body: s) }
    }
    switch page {
    case "home":  return sent["kind"] as? String == "show" ? .init(code: 404) : .init(body: homeJSON)
    case "title": return .init(body: titleStates.first { $0.0 == slug }?.1 ?? titleStates[0].1)
    default:      return .init(body: listJSON)
    }
}

/// The bar across the top with the engine in each state it can be in.
@MainActor func headerStore(_ name: String, _ listed: StateDTO) -> AppStore {
    let store = AppStore()
    store.state = listed
    store.state.status_line = "Rendering A Film (2001). Render 41%"
    store.link = ["looking": .looking, "offline": .offline, "refused": .refused,
                  "unreadable": .unreadable][name] ?? .up
    if name == "notice" { store.notice = "The level was not changed: not queued." }
    return store
}

MainActor.assumeIsolated {
    // An engine on another machine, as Adam's is, for the sentences that name its address. In
    // this process's memory only.
    UserDefaults.standard.register(defaults: ["engineBase": "http://100.0.0.1:8766"])
    URLProtocol.registerClass(PaperEngine.self)
    VidAngelSession.paper = true
    NSApplication.shared.setActivationPolicy(.prohibited)
    Task { @MainActor in
        let wrong = await checks()
        guard wrong.isEmpty else {
            for w in wrong { say("page smoke FAILED: not true of the app: \(w)") }
            exit(1)
        }
        PaperEngine.pictures = ProcessInfo.processInfo.environment["EXPURGATE_CATALOG"] != nil
        PaperEngine.answers = { path, sent in
            switch path {
            case "/api/state": return .init(body: sidebarJSON)
            case "/api/plan": return .init(body: planJSON)
            case "/api/preflight": return .init(body: preflightJSON)
            case "/api/library": return .init(body: libraryJSON)
            case "/api/catalog": return catalogAnswer(sent)
            default: return nil
            }
        }
        run()
    }
    NSApplication.shared.run()
}
