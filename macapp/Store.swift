import Foundation
import SwiftUI

/// Polls the engine and POSTs actions. Same shape as Visionary's AppStore — the engine owns all
/// pipeline logic and this is a thin client over it — but on port 8766, because Visionary owns
/// 8765 and both are expected to be running.
@MainActor
final class AppStore: ObservableObject {
    @Published var state = StateDTO()
    @Published var lastError: String?
    @Published var reachable = false

    /// The moment the review screen has focus on. Kept HERE rather than in the view, because a
    /// SwiftUI view is recreated on tab switch and would lose it (Visionary learned this the hard
    /// way with its mode views).
    @Published var cursor: Int = 0
    // Which review tab is showing. This lives here rather than in ReviewScreen because the key
    // handler is at the ROOT and cannot see a child's @State — and when it could not, it indexed
    // the visual list unconditionally. Pressing `m` on the fourth flagged WORD wrote a mute onto
    // the fourth NUDITY moment: sixteen seconds of dialogue silenced, the nudity left visible, and
    // the film reporting ready for render (found 2026-09-23). The engine now refuses an inert
    // decision outright, but the tab still has to be knowable from where the keys are read.
    @Published var showLanguage = false

    private let base = "http://127.0.0.1:8766"
    private var polling = false

    func start() {
        guard !polling else { return }
        polling = true
        Task { await pollLoop() }
    }

    private func pollLoop() async {
        while true {
            await refresh()
            try? await Task.sleep(nanoseconds: 1_500_000_000)
        }
    }

    func refresh() async {
        guard let url = URL(string: base + "/api/state") else { return }
        do {
            let (data, _) = try await URLSession.shared.data(from: url)
            state = try JSONDecoder().decode(StateDTO.self, from: data)
            reachable = true
            lastError = nil
        } catch {
            reachable = false
            lastError = error.localizedDescription
        }
    }

    // MARK: - actions

    @discardableResult
    private func post(_ path: String, _ body: [String: Any]) async -> Bool {
        guard let url = URL(string: base + path) else { return false }
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try? JSONSerialization.data(withJSONObject: body)
        do {
            _ = try await URLSession.shared.data(for: req)
            await refresh()
            return true
        } catch {
            lastError = error.localizedDescription
            return false
        }
    }

    /// One decision on one moment. The engine writes it into the segment map and re-derives the
    /// gating counts, so the UI never computes readiness itself.
    func decide(_ moment: MomentDTO, _ decision: String) async {
        guard let mid = moment.id, let film = state.selected else { return }
        await post("/api/decision", ["fingerprint": film, "moment": mid, "decision": decision])
    }

    /// Apply one decision to every moment sharing this label in this film — the bulk action that
    /// makes a 200-row queue tractable ("male chest -> doesn't count", for the whole film).
    func decideAllLike(_ moment: MomentDTO, _ decision: String) async {
        guard let label = moment.label, let film = state.selected else { return }
        await post("/api/decision", ["fingerprint": film, "label": label,
                                     "decision": decision, "scope": "label"])
    }

    func select(_ film: FilmDTO) async {
        guard let fp = film.fingerprint else { return }
        cursor = 0
        await post("/api/select", ["fingerprint": fp])
    }

    func submitReview(_ film: FilmDTO) async {
        guard let fp = film.fingerprint else { return }
        await post("/api/submit", ["fingerprint": fp])
    }

    // MARK: - derived

    var moments: [MomentDTO] { state.queue == nil ? [] : (state.moments ?? []) }

    var visualMoments: [MomentDTO] { moments.filter { !$0.isLanguage } }
    var languageMoments: [MomentDTO] { moments.filter { $0.isLanguage } }

    func moveCursor(_ delta: Int, within count: Int) {
        guard count > 0 else { cursor = 0; return }
        cursor = min(max(0, cursor + delta), count - 1)
    }
}
