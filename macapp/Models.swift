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

    var id: String { fingerprint ?? source_name ?? UUID().uuidString }

    var display: String { title ?? source_name ?? "unknown" }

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

    var identity: String { id ?? "\(start_frame ?? 0)-\(label ?? "?")" }
    var isLanguage: Bool { category == "language" }
    var isDecided: Bool { (decision ?? "pending") != "pending" }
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
