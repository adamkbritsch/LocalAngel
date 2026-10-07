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

    var id: String { fingerprint ?? source_name ?? UUID().uuidString }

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

    /// Where the film is, as a step on the strip: 0 scan, 1 review, 2 ready, 3 render, 4 done.
    /// (`stage` is the engine's own field — the running pass's stage name — so this is `step`.)
    /// `live` is whether that step is doing something right now, as opposed to waiting.
    var step: (index: Int, live: Bool) {
        switch state ?? "" {
        case "pass1_running":                    return (0, true)
        case "awaiting_review":                  return (1, true)
        case "ready_for_pass_2", "pass2_queued": return (2, true)
        case "pass2_running", "awaiting_mask_qc": return (3, true)
        case "done":                             return (4, true)
        default:                                 return (0, false)   // unscanned / queued / failed
        }
    }

    var isFailed: Bool { (state ?? "") == "failed" }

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

    var identity: String { id ?? "\(start_frame ?? 0)-\(label ?? "?")" }
    var isLanguage: Bool { category == "language" }
    var isDecided: Bool { (decision ?? "pending") != "pending" }
}

/// The runner. Expurgate is semi-automatic: films are hand-picked, then ONE supervisor drains the
/// queue — Pass 1 for everything, then Pass 2 for whatever review has released. `queued` and
/// `waiting` are what it would actually find to do, which the UI needs in order to say why arming
/// it changed nothing: the queue it drains is the WORK LIST, and a film can appear in the app as a
/// segment map with no work-list entry at all — real work to review, nothing to scan.
struct AutomationDTO: Decodable {
    var running: Bool?
    var current: [String]?
    var last_error: String?
    var queued: Int?
    var waiting: Int?
}

struct StateDTO: Decodable {
    var status: String?
    var generated_at: String?
    var queue: [FilmDTO]?
    var max_queue: Int?
    var selected: String?
    var moments: [MomentDTO]?
    var message: String?
    var visionary_held: Bool?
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
}
