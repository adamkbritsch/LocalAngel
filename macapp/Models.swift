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
    /// The whole-transcript innuendo read the engine's submit gate waits for (Transcript tab).
    var transcript_pending: Bool?
    /// The live step-by-step record (engine/progress.py): what it is on, how far, why it waits.
    var pipeline: PipelineDTO?
    /// DECIDE FIRST (user-dictated 2026-12-27). `decide` is what the lookup found: "checking",
    /// "needed" (VidAngel has a list, so the choices are made before anything is downloaded) or
    /// "none". `plan` is the saved choices, and `needs_decision` is the engine's own verdict that
    /// this film is waiting for them — the app never works that out for itself.
    var decide: String?
    var plan: PlanDTO?
    var needs_decision: Bool?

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

    /// SUBMITTING IS THE STEP THE WHOLE DESIGN TURNS ON. Pass 2 is driven by a durable work list
    /// that a separate daemon drains, and the only thing that puts a film on that list is a
    /// submitted review. Offered only when the film is actually ready, because a submit that
    /// silently does nothing teaches the user that the button is decorative.
    var canSubmit: Bool {
        (state ?? "") == "awaiting_review" && undecided == 0 && !(transcript_pending ?? false)
    }

    var submitBlockedReason: String? {
        guard (state ?? "") == "awaiting_review" else { return nil }
        if undecided > 0 { return "\(undecided) still to decide" }
        return (transcript_pending ?? false) ? "transcript not yet read for innuendo" : nil
    }

    var isFailed: Bool { (state ?? "") == "failed" }

    /// Waiting for the choices, before any processing.
    var awaitsChoices: Bool { needs_decision ?? false }
    /// The choices were made up front, so this film has no review stop.
    var isPlanned: Bool { plan != nil }
    /// The choices can still be changed: the engine refuses once a render has started.
    var choicesOpen: Bool {
        guard (decide ?? "") == "needed" || plan != nil else { return false }
        return ["unscanned", "pass1_queued", "awaiting_review", "ready_for_pass_2", "failed", ""].contains(state ?? "")
    }

    /// Total moments still needing a decision in the buckets that gate Pass 2.
    var undecided: Int {
        let gating = ["high_confidence", "review"]
        return gating.reduce(0) { sum, key in
            let c = counts?[key]
            return sum + max(0, (c?.total ?? 0) - (c?.decided ?? 0))
        }
    }
}

/// Paths to FILM CONTENT. Every one of these is a picture of the thing the app exists to cover, so
/// anything that renders one must go through `FilmImage` (or honour `AppStore.mayShow`) rather than
/// loading it directly — that view is where the cover is enforced, by not reading the file at all.
///
/// Only `representative` is drawn today. `filmstrip` and `preview` are carried by the engine and
/// displayed by nothing, and this codebase's recurring failure is a field that gets wired up months
/// later by someone reading the DTO and not the rule — so the rule is written on the DTO.
struct ReviewAssetsDTO: Decodable {
    var representative: String?
    var filmstrip: [String]?
    var preview: String?
}

/// The subtitle line a language moment was READ in (engine/subtitles.py, 2026-10-07). `agreed` true =
/// the transcript heard the same word there; false = read but not heard, placed by `how` (and
/// `refined` when the window was heard again and the word found in it).
struct SubtitleRefDTO: Decodable {
    var text: String?
    var track: String?
    var role: String?
    var start_cs: Double?
    var end_cs: Double?
    var how: String?
    var refined: Bool?
    /// True: the line was played again (refined says whether the word was found). False or absent:
    /// it never was — no audio, the window limit, or whisper failed — so the card must not claim it.
    var reheard: Bool?
    var censored: Bool?
    var agreed: Bool?
}

struct MomentDTO: Decodable, Identifiable {
    var id: String?
    var category: String?
    var label: String?
    var start_frame: Int?
    var end_frame: Int?
    var shot_id: Int?
    var severity: Int?
    var confidence: Double?
    var bucket: String?
    var sources: [String]?
    var suggested_decision: String?
    var decision: String?
    var decision_source: String?
    var note: String?
    var text: String?
    var also: [String]?
    var subtitle: SubtitleRefDTO?
    /// Words of this (possibly merged) moment that were READ in the subtitles but never heard.
    var unheard: Int?
    var shot_extended: Bool?
    var review_assets: ReviewAssetsDTO?
    /// The representative box, normalised against the ACTIVE picture area, as [x, y, w, h].
    /// Active-area-relative rather than frame-relative so a letterboxed source and a clean one
    /// carry the same numbers; the box editor draws in these coordinates directly.
    var box: [Double]?
    var manual_box: Bool?
    /// WHERE THE RENDER WOULD PUT BLACK, as fractions of the WHOLE frame — already padded by the
    /// renderer's own PAD_FRACTION and floored at MIN_BOX, already offset for the active area, and
    /// already collapsed to the full picture where the moment escalates to a blackout. The engine
    /// computes it with tracks.pad/enforce_min so the preview cannot drift from the renderer. Note
    /// this is a DIFFERENT space from `box` above, which is active-area-relative.
    var mask_boxes: [[Double]]?
    /// What is SAID during a picture moment (engine/dialogue.py), which is what picks between the
    /// two treatments: black screen with the sound kept, or black screen and muted.
    var dialogue: DialogueDTO?

    var identity: String { id ?? "\(start_frame ?? 0)-\(label ?? "?")" }
    var isLanguage: Bool { category == "language" }
    /// Heard (transcript), read (subtitles), or both — only for LEXICON language moments: an innuendo
    /// mute or a hand-added moment (sources "me"/"ai") is neither, and must not wear either label
    /// (review 2026-10-07: every innuendo row showed the subtitles-only marker).
    var isLexiconLanguage: Bool {
        isLanguage && (sources ?? ["asr"]).contains { $0 == "asr" || $0 == "subtitle" }
    }
    var heard: Bool { (sources ?? ["asr"]).contains("asr") }
    var read: Bool { (sources ?? []).contains("subtitle") }
    /// Any part of this card is a subtitle reading the transcript never heard — the one language card
    /// worth a listen, even when merged with a heard neighbour.
    var readOnlyPart: Bool { isLexiconLanguage && ((unheard ?? 0) > 0 || (read && !heard)) }
    var isDecided: Bool { (decision ?? "pending") != "pending" }
}

/// engine/dialogue.py's reading of one picture moment. `why` is the engine's own sentence and is
/// shown verbatim: a second wording here would drift from the rule that made the choice.
struct DialogueDTO: Decodable {
    var method: String?
    var why: String?
    var speech_words: Int?
    var lines: [String]?
    var sexual_sounds: [String]?
    var noises: Int?
    var source: String?
}

/// The saved choices (engine/plan.py): one action per group key, plus per-tag exceptions.
struct PlanDTO: Decodable {
    var groups: [String: String]?
    var tags: [String: String]?
}

/// One row of the choices: a word family or a kind of scene, with how much of it the film has.
struct PlanGroupDTO: Decodable, Identifiable {
    var key: String?
    var kind: String?
    var category: String?
    var title: String?
    var count: Int?
    var seconds: Double?
    var actions: [String]?
    var `default`: String?
    /// The tier already keeps these words, so there is nothing to choose.
    var locked: Bool?
    var choice: String?
    var id: String { key ?? title ?? "" }
}

/// GET /api/plan: VidAngel's list for one film as choices, before anything is processed.
struct PlanViewDTO: Decodable {
    var ok: Bool?
    var matched: Bool?
    var remote_path: String?
    var title: String?
    var year: Int?
    var tier: String?
    var queued: Bool?
    var plan: PlanDTO?
    var groups: [PlanGroupDTO]?
    var reason: String?
}

/// The runner. Expurgate is semi-automatic: films are hand-picked, then ONE supervisor drains the
/// queue — Pass 1 for everything, then Pass 2 for whatever review has released. `queued` and
/// `waiting` are what it would actually find to do, which the UI needs in order to say why arming
/// it changed nothing: the queue it drains is the WORK LIST, and a film can appear in the app as a
/// segment map with no work-list entry at all — real work to review, nothing to scan.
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

/// The VidAngel join for the SELECTED film (engine/vidalign.py, stored as sm["vidangel"]). What
/// the free no-auth tag timeline matched, how well, and where on the local timeline the alignment
/// is not trustworthy. All fields optional: an unmatched film still carries matched=false plus a
/// reason, and older state files carry nothing at all.
struct VidAngelDTO: Decodable {
    var matched: Bool?
    var title: String?
    var year: Int?
    var reason: String?
    var tags: Int?
    var unmapped_tags: Int?
    var seeded: Int?
    var work_id: Int?
    var match_score: Double?
    var match_reason: String?
    /// THE VERSION CHECK (engine/slotfit.py): "fits", "different_cut", "no_match" or "unverified".
    var verdict: String?
    /// How many of VidAngel's listed words could be checked against the transcript at all.
    var typed: Int?
    var chance: Double?
    var scale: Double?
    var offset: Double?
    var n_anchors: Int?
    var mad: Double?
    var confidence: Double?
    var reasons: [String]?
    var unreliable: [Double]?
    var zones: [[Double]]?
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
    var moments: [MomentDTO]?
    var message: String?
    var automation: AutomationDTO?
    /// The coverage strip for the SELECTED film only. Sent with the poll rather than fetched
    /// separately because it is small, it changes on every decision, and a second round trip would
    /// let the strip disagree with the grid it sits under.
    var coverage: CoverageDTO?
    var labels_present: [String]?
    var undo_depth: Int?
    /// What the measurements decided about each detector label. See CalibrationCard: a calibration
    /// that silently disables a label looks exactly like a clean film unless something says so.
    var calibration: CalibrationDTO?
    /// The VidAngel join for the selected film, or nothing when the film was scanned before V4 or
    /// the join was never possible. See VidAngelCard.
    var vidangel: VidAngelDTO?
    /// The selected film's review proxy (480p H.264, written by the scan), as a path for
    /// /api/asset. The player plays this: AVFoundation cannot open the MKV the film itself is.
    var proxy: String?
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
