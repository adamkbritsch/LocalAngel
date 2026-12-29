import Foundation

// DTOs mirroring engine/dashboard/server.py's JSON.
//
// EVERY field is Optional and every name is snake_case, matching Visionary's convention for the
// same reason: the engine is the source of truth for its own shape, so no keyDecodingStrategy is
// needed and an engine that gains a field never breaks a running app. A non-Optional field here
// would make the whole poll fail the first time the engine omitted it.

struct BucketCount: Decodable {
    var total: Int?
    var decided: Int?
}

struct FilmDTO: Decodable, Identifiable {
    var fingerprint: String?
    var source_name: String?
    var title: String?
    var state: String?
    var state_detail: String?
    var tier: String?
    var duration_s: Double?
    var dv_profile: String?
    var counts: [String: BucketCount]?
    var progress: Double?
    var stage: String?
    var remote_path: String?
    /// The scan's own error text, kept on the worklist item because a film that failed before
    /// producing a map has nowhere else to put it. "failed" with no reason is a dead end.
    var note: String?
    /// The live step-by-step record (engine/progress.py): what it is on, how far, why it waits.
    var pipeline: PipelineDTO?
    /// THE FILTERS COME FIRST (user-dictated 2026-12-27). `decide` is what the lookup found:
    /// "checking", "needed" (VidAngel has filters for the title) or "none". `plan` is the
    /// switches as saved by Start; nil means Start has not been pressed.
    var decide: String?
    var plan: PlanDTO?
    /// VidAngel has no filters for this title, so there is nothing to switch and nothing to start.
    var unavailable: Bool?
    /// VidAngel has not answered yet: still "checking", and the engine asks again by itself.
    var unreached: Bool?

    var id: String { fingerprint ?? source_name ?? UUID().uuidString }

    /// What the sidebar selects BY. Not the fingerprint: a film has none until Pass 1 mints it, and
    /// a selection keyed on it would jump away from the film the moment its scan finished.
    var key: String { remote_path ?? fingerprint ?? source_name ?? "" }

    var isRunning: Bool { ["pass1_running", "pass2_running"].contains(state ?? "") }

    var display: String { title ?? source_name ?? "unknown" }

    /// The name without the release tags and extension — what fits on a chip. The full string is
    /// still on the stage strip, where there is room for it.
    var shortTitle: String {
        var t = display
        if let r = t.range(of: " [") { t = String(t[..<r.lowerBound]) }
        if let r = t.range(of: ".", options: .backwards), t.distance(from: r.lowerBound, to: t.endIndex) <= 5 {
            t = String(t[..<r.lowerBound])
        }
        return t
    }

    var isFailed: Bool { (state ?? "") == "failed" }
}

/// The saved choices (engine/plan.py): one action per group key, plus per-tag exceptions.
struct PlanDTO: Decodable {
    var groups: [String: String]?
    var tags: [String: String]?
}

/// One single entry under a filter: one marked word or one marked scene, with its own switch.
/// `start`/`end` are VidAngel's seconds, each the start of a 6-second slot.
struct PlanTagDTO: Decodable, Identifiable {
    var id: String
    var start: Double?
    var end: Double?
    var choice: String?
}

/// One filter: a word family or a kind of scene, with how much of it the film has. `section` is
/// the shelf it sits on (Language, Sex & Nudity, Violence) and `root` is VidAngel's own heading
/// for it (Profanity, Blasphemy, Graphic Violence).
struct PlanGroupDTO: Decodable, Identifiable {
    var key: String?
    var kind: String?
    var category: String?
    var section: String?
    var root: String?
    var title: String?
    var count: Int?
    var seconds: Double?
    var actions: [String]?
    var `default`: String?
    var choice: String?
    var tags: [PlanTagDTO]?
    var id: String { key ?? title ?? "" }

    /// What "on" means for this filter: mute for a word, filter for a scene.
    var onAction: String { (actions ?? []).first { $0 != "keep" } ?? "filter" }
}

/// What VidAngel's own record says about the title, for the film's page.
struct WorkDTO: Decodable {
    var title: String?
    var year: Int?
    var rating: String?
    var runtime: Double?
    var description: String?
    var tagline: String?
    var poster_url: String?
    var backdrop_url: String?
}

/// GET /api/plan: VidAngel's filters for one film, before anything is processed.
struct PlanViewDTO: Decodable {
    var ok: Bool?
    var matched: Bool?
    /// VidAngel did not answer, so `matched` false says nothing about whether it has the title.
    var unreachable: Bool?
    var remote_path: String?
    var title: String?
    var year: Int?
    var tier: String?
    var queued: Bool?
    var plan: PlanDTO?
    var groups: [PlanGroupDTO]?
    var reason: String?
    var work: WorkDTO?
}

/// One step of a film's pipeline. `done`/`total` are in `unit` (frames, bytes, segments).
struct StepDTO: Decodable, Identifiable {
    var key: String?
    var title: String?
    var pass: Int?
    var status: String?
    var started: Double?
    var finished: Double?
    var seconds: Double?
    var done: Double?
    var total: Double?
    var unit: String?
    var eta_seconds: Double?
    var detail: String?
    /// Not run: a finished output from an earlier run was reused (engine/resume.py).
    var reused: Bool?
    /// Skipped because this film has no use for it (engine: progress.moot). Not drawn.
    var moot: Bool?

    var id: String { key ?? title ?? "" }
    var fraction: Double? {
        guard let t = total, t > 0 else { return nil }
        return min(1, max(0, (done ?? 0) / t))
    }
}

struct WaitDTO: Decodable {
    var reason: String?
    var since: Double?
}

struct PipelineErrorDTO: Decodable {
    var step: String?
    var message: String?
    var at: Double?
}

struct PipelineDTO: Decodable {
    var steps: [StepDTO]?
    var waiting: WaitDTO?
    var error: PipelineErrorDTO?
    var updated: Double?
    var summary: String?

    var running: StepDTO? { (steps ?? []).first { $0.status == "running" } }
}

/// What Visionary last said about the yield lease. `held` is read from the grant's own wording,
/// because a refused lease still reports ok (refusal is benign by design).
struct LeaseDTO: Decodable {
    var held: Bool?
    var why: String?
    var at: Double?
}

/// One line of the runner's event ring, already formatted by the engine.
struct EventDTO: Decodable, Identifiable {
    var kind: String?
    var text: String?
    var at: Double?
    var id: String { "\(at ?? 0)-\(kind ?? "")" }
}

/// Why the pipeline is off when it switched itself off (runners auto_stop, 2026-10-07): everything
/// it could do on its own is done, and `left` counts what is waiting on a person.
struct StoppedDTO: Decodable {
    var auto: Bool?
    var why: String?
    var left: [String: Int]?
    var at: Double?
}

struct AutomationDTO: Decodable {
    var running: Bool?
    var stopped: StoppedDTO?
    /// ARMED: running and not asked to stop. Visionary keys its yield on this.
    var enabled: Bool?
    var lease: LeaseDTO?
    var current: [String]?
    var last_error: String?
    var queued: Int?
    var waiting: Int?
    /// Films waiting for their choices before anything is processed.
    var undecided: Int?
}

/// engine/settings.py, validated by the engine before it is served, so a hand-edited file can never
/// put a string where these decode a Bool. Every default is ON.
struct SettingsDTO: Decodable {
    var plex_throttle: Bool?
    var yield_to_visionary: Bool?
    var nas_network: String?        // "ethernet" | "wifi" | "ethernet_only" (engine/naslink.py)
    // The one number of Visionary's Advanced settings that means the same on any machine the
    // engine runs on (2026-12-27; engine/settings.py RANGES).
    var download_attempts: Int?     // failed downloads in a row before a film is set aside
    // The line under the reason on a black screen that says what is going on (engine/describe.py;
    // user-dictated 2026-12-27: "make the ai summaries optional behind a swatch in settings").
    var ai_summaries: Bool?
    // What a muted word leaves: the background carried through it, or silence
    // (engine/soundfill.py, 2026-12-28).
    var sound_fill: Bool?
}

/// What the stream gate last saw (streamgate.last). The poll never asks the NAS itself.
struct PlexDTO: Decodable {
    var busy: Bool?
    var why: String?
    var at: Double?
}

/// One preflight check (engine/preflight.py): `ok` false means it needs attention, and `severity`
/// says whether that blocks work ("fail") or only warns.
struct CheckDTO: Decodable, Identifiable {
    var id: String
    var ok: Bool?
    var severity: String?
    var detail: String?
    var fix: String?
}

struct PreflightDTO: Decodable {
    var hard_ok: Bool?
    var failed: Int?
    var warned: Int?
    var checks: [CheckDTO]?
}

/// Is Visionary on this Mac (server.visionary_presence). Expurgate works completely without it
/// (user-dictated 2026-10-07); the app only hides what would mean nothing.
struct VisionaryDTO: Decodable {
    var installed: Bool?
    var running: Bool?
    var present: Bool?
}

struct StateDTO: Decodable {
    var status: String?
    var visionary: VisionaryDTO?
    var settings: SettingsDTO?
    var plex: PlexDTO?
    /// The one sentence under the title: on or off, what it is doing, and if nothing, why.
    var status_line: String?
    var events: [EventDTO]?
    var generated_at: String?
    var queue: [FilmDTO]?
    var max_queue: Int?
    var selected: String?
    var message: String?
    var automation: AutomationDTO?
    /// Where this engine can be reached besides loopback, plus the token a remote caller must
    /// present (2026-12-26, remote movies). The local app is loopback-trusted and reads the token
    /// from here, so Settings can offer it without being pasted twice.
    var remote: RemoteDTO?
}

struct RemoteDTO: Decodable {
    /// Reachable base URLs, e.g. http://192.168.1.50:8766 (LAN) or http://100.x.y.z:8766 (Tailscale).
    var urls: [String]?
    var port: Int?
    /// The token non-loopback callers present as X-Expurgate-Token; "" when the file is missing.
    var token: String?
}
