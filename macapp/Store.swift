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
    /// The Transcript tab (Transcript.swift). Decision keys do nothing while it shows: reading the
    /// dialogue must never write a decision onto whatever moment the cursor last sat on.
    @Published var showTranscript = false
    @Published var transcript: TranscriptDTO?

    // MARK: cover state
    //
    // DELIBERATELY NOT PERSISTED. Every other preference in an app like this would reasonably be
    // remembered, and remembering THIS one would defeat the only thing it is for: Adam asked for a
    // cover "so I don't accidentally see a bunch of nudity when I immediately open the app", and a
    // stored `revealed = true` means the next launch does exactly that. So it is plain session state
    // with a false default, and there is no code path that writes it to disk. If that ever feels
    // inconvenient, the inconvenience IS the feature.
    @Published var revealed = false

    /// Cards revealed one at a time while the global state is still covered. Reviewing requires
    /// seeing the frame, and needing to uncover the whole grid to judge one card would mean the
    /// cover gets switched off and left off — which is the same as not having it.
    @Published var revealedIDs: Set<String> = []

    /// Whether this moment's frame may be drawn right now.
    func mayShow(_ m: MomentDTO) -> Bool { revealed || revealedIDs.contains(m.identity) }

    /// Global toggle. Covering again also drops every individual reveal, so "covered" means covered
    /// rather than covered-except-the-eleven-you-opened-earlier.
    func toggleReveal() {
        revealed.toggle()
        if !revealed { revealedIDs.removeAll() }
    }

    func reveal(_ m: MomentDTO) { revealedIDs.insert(m.identity) }

    // MARK: bulk selection state
    //
    // Held here, not in BulkBar, for the same reason the tab is: the bar is recreated whenever the
    // review screen redraws, and a predicate that silently reset to "everything" between the
    // preview and the apply is the exact shape of an accident that touches a whole film.
    @Published var bulkLabel: String?
    @Published var bulkBucket: String?
    @Published var bulkDecision: String?
    @Published var bulkSelected: Int = 0
    @Published var bulkPending: String?
    @Published var bulkPreviewResult: BulkPreviewDTO?
    @Published var addingFilm = false
    /// The film whose removal is waiting on a confirmation. Held here rather than in FilmCard for
    /// the same reason the bulk predicate is: the card is rebuilt on every 1.5 s poll, and a
    /// confirmation that reset itself mid-read would either vanish under the pointer or, worse,
    /// re-target whichever film happened to be first.
    @Published var confirmingRemoval: FilmDTO?
    /// Header popover, like Visionary's gear: a way IN, never an action competing on the bar.
    @Published var showCalibration = false
    /// V4: the same kind of way IN for the VidAngel join — which work the free tag timeline matched,
    /// how much of it landed, and where the alignment is unreliable. Not persisted: like the
    /// calibration popover it is opened to answer a question, not a working state.
    @Published var showVidAngel = false
    /// The Settings popover on the header gear (and Settings… on Cmd-, in the app menu).
    @Published var showSettings = false
    /// The Setup section's checks. Fetched once at launch and again on Recheck — never on the poll,
    /// because running them takes about a second.
    @Published var preflight: PreflightDTO?
    /// The bulk bar is a disclosure. It is what you use BEFORE working through the moments, and a
    /// row of three menus sitting above the list for the whole of a review is dead space once
    /// the selection is made.
    @Published var showBulk = false
    /// Set when an undo restored what it could and held back moments Adam decided again himself.
    @Published var undoNeedsForce: String?
    @Published var addingAt: (Int, Int)?

    var undoAvailable: Int { state.undo_depth ?? 0 }
    var labelsPresent: [String] { state.labels_present ?? [] }

    // The engine's address and the remote token (2026-12-26, remote movies). The base is saved in
    // Settings because the app is routinely run over Tailscale rather than loopback; the token
    // defaults to the one /api/state publishes (a loopback caller is trusted and may read it there)
    // and a manually saved one wins.
    private static let baseKey = "engineBase"
    private static let tokenKey = "engineToken"

    private var base: String {
        let s = UserDefaults.standard.string(forKey: AppStore.baseKey)?
            .trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        return s.isEmpty ? "http://127.0.0.1:8766" : s
    }

    private var token: String {
        let saved = UserDefaults.standard.string(forKey: AppStore.tokenKey)?
            .trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        return saved.isEmpty ? (state.remote?.token ?? "") : saved
    }

    /// The base actually in use, default included, for the Settings row's "pointing at" line.
    var engineBaseInUse: String { base }

    /// True when the configured engine is NOT loopback — the connection-state display uses this to
    /// say "remote" rather than the bare offline error (2026-12-26).
    var isRemoteEngine: Bool {
        let b = base.lowercased()
        return !(b.contains("127.0.0.1") || b.contains("localhost") || b.contains("[::1]"))
    }

    /// Every request carries the token: the engine trusts loopback callers outright, and a request
    /// from anywhere else must present it or get a 403 back.
    private func auth(_ req: URLRequest) -> URLRequest {
        var req = req
        if !token.isEmpty { req.setValue(token, forHTTPHeaderField: "X-Expurgate-Token") }
        return req
    }

    // Review assets over HTTP (2026-12-26, the Ally move). The engine may run on another machine,
    // where the paths it publishes are not local files; /api/asset serves exactly the two roots it
    // writes, so this is the same bytes a local engine would have read off disk. Cached by path —
    // the grid asks for the same frame on every re-render.
    private let assetCache = NSCache<NSString, NSImage>()

    /// A value made safe for a query string. `.urlQueryAllowed` alone leaves `&`, `+`, `=` and `#`
    /// as they are, and the engine reads `+` as a space and `&` as the next parameter — so every
    /// picture of a film whose name has "HDR10+" or "&" in it came back 404 from a remote engine
    /// (review 2026-12-27; a local engine hid it, because local files are read off disk first).
    static func queryValue(_ raw: String) -> String {
        var allowed = CharacterSet.urlQueryAllowed
        allowed.remove(charactersIn: "&+=?#")
        return raw.addingPercentEncoding(withAllowedCharacters: allowed) ?? ""
    }

    func assetImage(path: String) async -> NSImage? {
        if let hit = assetCache.object(forKey: path as NSString) { return hit }
        let enc = AppStore.queryValue(path)
        guard let url = URL(string: base + "/api/asset?path=" + enc) else { return nil }
        do {
            let (data, resp) = try await URLSession.shared.data(for: auth(URLRequest(url: url)))
            guard (resp as? HTTPURLResponse)?.statusCode == 200, let img = NSImage(data: data) else { return nil }
            assetCache.setObject(img, forKey: path as NSString)
            return img
        } catch {
            return nil
        }
    }

    // PLAYING THE FILM IN THE REVIEW (2026-12-27). The player gets the scan's own review proxy —
    // 480p H.264 with stereo sound, written by the same decode that samples the frames — through
    // /api/asset, which answers Range requests. NOT the film off the NAS: the first version asked
    // /api/movie for the source, and AVFoundation cannot open an MKV at all, so the picture pane
    // was a black box for every film in the library. AVPlayer issues its OWN requests, which never
    // pass auth() above, so for a remote engine the token rides in the query string (the engine
    // accepts that on this route only). Built here, not in the view: base and token are private.
    var proxyURL: URL? {
        guard let path = state.proxy, !path.isEmpty else { return nil }
        var s = base + "/api/asset?path=" + AppStore.queryValue(path)
        if !token.isEmpty { s += "&token=" + AppStore.queryValue(token) }
        return URL(string: s)
    }

    // The values as SAVED, for the Settings fields: blank means the default, so the field can show
    // the empty state rather than pasting the default back into itself (2026-12-26).
    var savedEngineBase: String { UserDefaults.standard.string(forKey: AppStore.baseKey) ?? "" }
    var savedEngineToken: String { UserDefaults.standard.string(forKey: AppStore.tokenKey) ?? "" }

    /// Saves the engine address from Settings. Empty means default: the loopback base, and a token
    /// taken from what the engine publishes. Re-polls immediately so a changed address takes effect
    /// without a restart.
    func saveEngineAddress(base: String, token: String) {
        UserDefaults.standard.set(base, forKey: AppStore.baseKey)
        UserDefaults.standard.set(token, forKey: AppStore.tokenKey)
        Task { await refresh() }
    }

    private var polling = false

    func start() {
        guard !polling else { return }
        polling = true
        Task { await pollLoop() }
        Task { await fetchPreflight() }
    }

    private func pollLoop() async {
        while true {
            await refresh()
            // THE LAUNCH FETCH CAN BEAT THE ENGINE (review 2026-10-06): the app asks before the
            // server is listening, the fetch fails, and Setup would read "checking" for good with
            // the gear never able to turn red. Retried from here until it lands.
            if reachable, preflight == nil { await fetchPreflight() }
            try? await Task.sleep(nanoseconds: 1_500_000_000)
        }
    }

    func refresh() async {
        guard let url = URL(string: base + "/api/state") else { return }
        do {
            let (data, _) = try await URLSession.shared.data(for: auth(URLRequest(url: url)))
            state = try JSONDecoder().decode(StateDTO.self, from: data)
            reachable = true
            lastError = nil
            PipelineStatus.working = state.automation?.running == true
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
        req = auth(req)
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

    func loadTranscript() async {
        guard let fp = state.selected,
              let url = URL(string: base + "/api/transcript?fingerprint=\(fp)") else { return }
        if transcript?.fingerprint == fp { return }
        do {
            let (data, _) = try await URLSession.shared.data(for: auth(URLRequest(url: url)))
            transcript = try JSONDecoder().decode(TranscriptDTO.self, from: data)
        } catch {
            transcript = TranscriptDTO(error: error.localizedDescription)
        }
    }

    /// A phrase muted by hand. True when the engine recorded it; the transcript is re-read so the
    /// new mute shows struck through.
    func muteSpan(first: Int, last: Int, reason: String) async -> Bool {
        guard let fp = state.selected else { return false }
        let ok = await postChecked("/api/transcript/mute",
                                   ["fingerprint": fp, "first": first, "last": last, "reason": reason])
        transcript = nil
        await loadTranscript()
        return ok
    }

    func markTranscriptRead() async {
        guard let fp = state.selected else { return }
        _ = await postChecked("/api/transcript/read", ["fingerprint": fp])
        transcript = nil
        await loadTranscript()
    }

    func unmuteSpan(_ moment: String) async {
        guard let fp = state.selected else { return }
        _ = await postChecked("/api/transcript/unmute", ["fingerprint": fp, "moment": moment])
        transcript = nil
        await loadTranscript()
    }

    /// Like post(), but reads the engine's `ok` — a refused mute (no reason, bad range) must not
    /// look like a recorded one.
    private func postChecked(_ path: String, _ body: [String: Any]) async -> Bool {
        guard let url = URL(string: base + path) else { return false }
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try? JSONSerialization.data(withJSONObject: body)
        req = auth(req)
        do {
            let (data, _) = try await URLSession.shared.data(for: req)
            let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any]
            // "reason" for the verdict-style refusals, "error" for the action endpoints (box, trim,
            // moment) — both are the engine telling the reviewer why nothing happened (2026-12-26).
            if (obj?["ok"] as? Bool) != true {
                lastError = (obj?["reason"] as? String) ?? (obj?["error"] as? String) ?? "not recorded"
            }
            await refresh()
            return (obj?["ok"] as? Bool) == true
        } catch {
            lastError = error.localizedDescription
            return false
        }
    }

    func select(_ film: FilmDTO) async {
        // An unscanned film has no fingerprint to select BY, and there is nothing to show for it
        // beyond what the queue row already carries — so this is a no-op rather than a failed POST.
        guard let fp = film.fingerprint else { return }
        cursor = 0
        // RE-COVER ON EVERY FILM CHANGE. Moment ids are per-film ordinals — m0000, m0001 — so a
        // card revealed in one film would arrive already revealed in the next, and a new film's
        // grid coming up uncovered is exactly the ambush the cover exists to prevent. Both the
        // global reveal and the individual ones reset; E brings them back for the film you chose.
        revealed = false
        revealedIDs.removeAll()
        transcript = nil
        await post("/api/select", ["fingerprint": fp])
    }

    /// Cover everything. Called when the window goes away, because this app minimises to the Dock on
    /// close and restoring it from there is "opening the app" in every sense Adam meant.
    func coverAll() {
        revealed = false
        revealedIDs.removeAll()
    }

    func submitReview(_ film: FilmDTO) async {
        guard let fp = film.fingerprint else { return }
        await post("/api/submit", ["fingerprint": fp])
    }

    // MARK: - bulk
    //
    // Three separate calls on purpose. Counting is cheap and runs as the predicate is built;
    // PREVIEW is a deliberate second step that names what would change and what the engine refuses;
    // APPLY is the only one that writes. Collapsing them would put the whole film one click away.

    private var predicate: [String: Any] {
        var p: [String: Any] = [:]
        if let l = bulkLabel { p["label"] = l }
        if let b = bulkBucket { p["bucket"] = b }
        if let d = bulkDecision { p["decision"] = d }
        return p
    }

    private func postJSON<T: Decodable>(_ path: String, _ body: [String: Any],
                                        as type: T.Type) async -> T? {
        guard let url = URL(string: base + path) else { return nil }
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try? JSONSerialization.data(withJSONObject: body)
        req = auth(req)
        do {
            let (data, _) = try await URLSession.shared.data(for: req)
            return try JSONDecoder().decode(T.self, from: data)
        } catch {
            lastError = error.localizedDescription
            return nil
        }
    }

    func bulkCount() async {
        guard let film = state.selected else { bulkSelected = 0; return }
        clearBulkPreview()
        // An EMPTY predicate selects nothing rather than everything. The engine enforces this too,
        // but the count the user reads has to agree with it or the guard is invisible.
        if predicate.isEmpty { bulkSelected = 0; return }
        var body: [String: Any] = ["fingerprint": film, "action": "count"]
        body["predicate"] = predicate
        let r = await postJSON("/api/bulk", body, as: BulkPreviewDTO.self)
        bulkSelected = r?.would_change ?? 0
    }

    func bulkPreview(_ decision: String) async {
        guard let film = state.selected, !predicate.isEmpty else { return }
        bulkPending = decision
        var body: [String: Any] = ["fingerprint": film, "action": "preview", "decision": decision]
        body["predicate"] = predicate
        bulkPreviewResult = await postJSON("/api/bulk", body, as: BulkPreviewDTO.self)
    }

    func bulkApply(_ decision: String) async {
        guard let film = state.selected, !predicate.isEmpty else { return }
        var body: [String: Any] = ["fingerprint": film, "action": "apply", "decision": decision]
        body["predicate"] = predicate
        _ = await postJSON("/api/bulk", body, as: BulkResultDTO.self)
        clearBulkPreview()
        await refresh()
    }

    func bulkUndo(force: Bool = false) async {
        guard let film = state.selected else { return }
        var body: [String: Any] = ["fingerprint": film, "action": "undo"]
        if force { body["force"] = true }
        let r = await postJSON("/api/bulk", body, as: BulkResultDTO.self)
        // The engine's own sentence, shown verbatim. It already names how many were held back and
        // why, and rewording it here would be a second description of the same fact that could
        // drift from the first.
        undoNeedsForce = (r?.needs_force == true) ? (r?.message ?? "some decisions were kept") : nil
        await refresh()
    }

    func clearBulkPreview() {
        bulkPending = nil
        bulkPreviewResult = nil
    }

    // MARK: - the queue
    //
    // The engine has enforced a five-slot limit and accepted add/remove/tier since Phase 6, and
    // nothing here called any of it — so the queue card displayed a queue there was no way to fill.

    // mode "tv" (2026-12-26, Visionary parity) lists series with no path and a show's episodes
    // with its path; movies mode is the old directory browse and needs its path as before.
    func browseLibrary(path: String? = nil, mode: String = "movies") async -> LibraryDTO? {
        var body: [String: Any] = ["action": "browse", "mode": mode]
        if let p = path { body["path"] = p }
        return await postJSON("/api/library", body, as: LibraryDTO.self)
    }

    /// The tier travels WITH the film, because it is a property of this copy rather than a global
    /// setting: the same source can legitimately yield a G and a PG-13 edition.
    var automation: AutomationDTO { state.automation ?? AutomationDTO() }
    var isRunning: Bool { automation.running == true }
    /// Activated: running and not asked to stop. After Deactivate the runner can still be finishing
    /// a step, which is `isRunning && !isArmed` and is drawn as Stopping.
    var isArmed: Bool { automation.enabled ?? isRunning }
    /// Visionary is actually yielding to us right now.
    var visionaryPaused: Bool { isRunning && automation.current != nil && (automation.lease?.held ?? false) }

    /// Arm or disarm the supervisor. Arming STARTS it; disarming signals it and it finishes the
    /// unit of work it is on rather than being killed mid-render — the same courtesy Visionary's
    /// pause extends, and the reason this is a toggle rather than a stop button.
    func setAutomation(_ on: Bool) async {
        await post("/api/automation", ["enabled": on])
    }

    func addFilm(path: String, tier: String) async {
        await post("/api/queue", ["action": "add", "remote_path": path, "tier": tier])
    }

    /// BOTH identifiers, because the queue holds two kinds of row. A scanned film is identified by
    /// its fingerprint; one queued but never scanned has only a remote path. This used to send
    /// `source_name` — a bare filename — against an engine field holding a full NAS path, so it
    /// matched nothing and the engine answered "not queued" while the UI showed no error at all.
    func removeFilm(_ film: FilmDTO) async {
        var body: [String: Any] = ["action": "remove"]
        if let fp = film.fingerprint { body["fingerprint"] = fp }
        if let rp = film.remote_path { body["remote_path"] = rp }
        // The file name as well, and only for cancellation: a map-derived row carries no remote path,
        // so the name is the only thing the engine can match against the pass it is running.
        if let sn = film.source_name { body["source_name"] = sn }
        guard body.count > 1 else { return }
        await post("/api/queue", body)
    }

    func setTier(_ film: FilmDTO, _ tier: String) async {
        // remote_path, NOT source_name — `worklist.set_tier` matches on the full NAS path, and
        // sending a bare file name against it was the same mismatch that made the x do nothing.
        // A map-derived row has no path and no work list entry to carry a tier, so it is left alone.
        guard let p = film.remote_path else { return }
        await post("/api/queue", ["action": "tier", "remote_path": p, "tier": tier])
    }

    // MARK: - settings

    var settings: SettingsDTO { state.settings ?? SettingsDTO() }
    /// Visionary is on this Mac. Unknown (no answer from the engine yet) counts as ABSENT: the
    /// Visionary controls can do nothing without a live engine anyway, and showing them on a Mac
    /// without Visionary until the first poll lands was the inert control the house rule forbids.
    var visionaryHere: Bool { state.visionary?.present ?? false }

    /// A protection switched off — the gear comes forward so it is never forgotten. Pause Visionary
    /// only counts where there is a Visionary to pause.
    var protectionOff: Bool {
        settings.plex_throttle == false || (visionaryHere && settings.yield_to_visionary == false)
    }
    /// Setup has a check that blocks work.
    var setupBroken: Bool { preflight?.hard_ok == false }

    /// Write settings and re-read the state, as Visionary's saveSettings does: not optimistic, so a
    /// switch only ever shows what the engine actually saved.
    func saveSettings(_ body: [String: Any]) async {
        await post("/api/settings", body)
    }

    private var preflightInFlight = false

    func fetchPreflight() async {
        guard !preflightInFlight, let url = URL(string: base + "/api/preflight") else { return }
        preflightInFlight = true
        defer { preflightInFlight = false }
        do {
            let (data, _) = try await URLSession.shared.data(for: auth(URLRequest(url: url)))
            preflight = try JSONDecoder().decode(PreflightDTO.self, from: data)
        } catch {
            lastError = error.localizedDescription
        }
    }

    // MARK: - the choices (decide first)

    /// VidAngel's list for one film as choices (GET /api/plan). Needs only the title and year in
    /// the path, so it answers for a film that has not been downloaded. Nil = the engine could
    /// not be asked; a film VidAngel does not carry answers with `matched` false and a reason.
    func loadChoices(path: String) async -> PlanViewDTO? {
        guard let url = URL(string: base + "/api/plan?path=" + AppStore.queryValue(path)) else { return nil }
        do {
            let (data, resp) = try await URLSession.shared.data(for: auth(URLRequest(url: url)))
            guard (resp as? HTTPURLResponse)?.statusCode == 200 else { return nil }
            return try JSONDecoder().decode(PlanViewDTO.self, from: data)
        } catch {
            return nil
        }
    }

    /// Save the choices. postChecked, not post: the engine refuses a film that is already
    /// rendering, and a refusal must be said rather than look like a save.
    @discardableResult
    func saveChoices(path: String, groups: [String: String]) async -> Bool {
        await postChecked("/api/plan", ["remote_path": path, "plan": ["groups": groups]])
    }

    /// Whose choices are open in the panel (a film's `key`). The film waiting for them opens by
    /// itself; this is for looking at, or changing, choices already made.
    @Published var choicesFor: String?

    /// Scan a film again after a failure that happened before it had a map (worklist.retry).
    func retry(_ film: FilmDTO) async {
        guard let p = film.remote_path else { return }
        await post("/api/queue", ["action": "retry", "remote_path": p])
    }

    // MARK: - manual moments

    /// The gesture that catches what the detector missed. See add_manual_moment in the engine:
    /// a region that never became a card cannot be found any other way.
    func addMoment(startFrame: Int, endFrame: Int, category: String, note: String) async {
        guard let film = state.selected else { return }
        await post("/api/moment", ["fingerprint": film, "category": category,
                                   "start_frame": startFrame, "end_frame": endFrame,
                                   "note": note])
        addingAt = nil
    }

    /// The decider's trim handles (2026-12-26): the first way to move a moment's bounds at all.
    /// A moment that started or ended the wrong frame had nowhere to be fixed before this.
    /// postChecked, not post — a refused trim (bounds outside the film, inverted span) must not
    /// silently leave the handles drawn where the engine refuses to put them.
    @discardableResult
    func trim(_ moment: MomentDTO, startFrame: Int, endFrame: Int) async -> Bool {
        guard let mid = moment.id, let film = state.selected else { return false }
        return await postChecked("/api/trim", ["fingerprint": film, "moment": mid,
                                               "start_frame": startFrame, "end_frame": endFrame])
    }

    // MARK: - derived

    var moments: [MomentDTO] { state.queue == nil ? [] : (state.moments ?? []) }

    /// Falls back to the FIRST film, which is what the engine does too (`if sel is None and rows`).
    /// A film that has never been scanned has no fingerprint — that identity is minted by Pass 1 —
    /// so selection by fingerprint cannot match it and the pipeline card read "No film selected"
    /// while the queue plainly held one. That is the state every newly added film is in, which is
    /// to say the state the app is in the first time anyone uses it.
    var selectedFilm: FilmDTO? {
        let q = state.queue ?? []
        if let k = focusKey, let f = q.first(where: { $0.key == k }) { return f }
        return q.first { $0.fingerprint != nil && $0.fingerprint == state.selected } ?? q.first
    }

    /// The sidebar's selection, kept HERE rather than only on the engine: an unscanned film has no
    /// fingerprint to post, and it still has a pipeline worth watching.
    @Published var focusKey: String?

    /// The moments on screen belong to the engine's selected map; a focused film that is not that
    /// map (unscanned, or the select is still in flight) has none to show yet.
    var reviewMatchesFocus: Bool {
        guard let f = selectedFilm, let fp = f.fingerprint else { return false }
        return fp == state.selected
    }

    func choose(_ film: FilmDTO) async {
        focusKey = film.key
        if film.fingerprint != nil, film.fingerprint != state.selected { await select(film) }
    }

    /// The moment under the cursor on the active tab, or nil.
    var focusedMoment: MomentDTO? {
        let list = shownMoments
        return cursor < list.count ? list[cursor] : nil
    }

    var visualMoments: [MomentDTO] { moments.filter { !$0.isLanguage } }
    var languageMoments: [MomentDTO] { moments.filter { $0.isLanguage } }

    // MARK: folding away what does not count
    //
    // THE PROFILE DECIDES MOST OF THE FILM AND THEN THE LIST SHOWS IT ANYWAY. Measured on Mad Men
    // S01E01: 142 moments, of which the profile had already dismissed 124 — so eighteen judgements
    // sat scattered through a hundred and forty-two rows, and walking to the next one meant j/k
    // through eight or nine already-settled ones (user-dictated 2026-09-24: "hide all doesn't count
    // things in a collapsable thing").
    //
    // FOLDED, NOT DROPPED. They are still decisions on the film and they still have to be reachable
    // — a profile can be wrong, and the only way to find out is to look at what it dismissed.

    /// Whether the dismissed moments are folded away. Per session, per the whole review.
    @Published var hideDismissed = true

    /// ONLY `doesnt_count` (user-dictated 2026-09-24). A black box or a mute is a decision that
    /// produces something in the output and stays in the list where it can be checked; `doesnt_count`
    /// is the one verdict whose whole meaning is "nothing happens here".
    func isDismissed(_ m: MomentDTO) -> Bool { (m.decision ?? "pending") == "doesnt_count" }

    /// The list the cursor indexes, the keys act on, and the view draws.
    ///
    /// ONE LIST, COMPUTED ONCE, because the cursor is an INDEX. The key handler at the root and the
    /// review screen used to each derive their own list; when they were the same expression that was
    /// merely duplication, but a filter that one applied and the other did not would mean `d` landing
    /// on a different moment than the one the cursor is drawn around. That is the same class of bug
    /// as the tab mix-up that silenced sixteen seconds of dialogue.
    var shownMoments: [MomentDTO] {
        let all = showLanguage ? languageMoments : visualMoments
        var list = hideDismissed ? all.filter { !isDismissed($0) } : all
        // The editor's category chips (2026-12-26) narrow this SAME list the cursor indexes, so
        // the keys, bulk selection and the strip follow a chip with no extra plumbing. An empty
        // set means no filter; a moment whose label is not in the tree ("paired" merge spans,
        // hand-made moments) hides only while a chip is lit.
        let chips = showLanguage ? languageLeafFilter : visualLeafFilter
        if !chips.isEmpty {
            list = list.filter { EditorLeaves.of($0).map(chips.contains) == true }
        }
        return list
    }

    /// How many of the ACTIVE tab's moments the fold is holding. Zero hides the control entirely.
    var dismissedCount: Int {
        (showLanguage ? languageMoments : visualMoments).filter(isDismissed).count
    }

    /// Keeps the focused moment focused across the toggle where it can.
    ///
    /// The cursor is an index into a list whose length is about to change by a hundred and
    /// twenty-four, so leaving it alone would point it at an unrelated moment and swap the picture
    /// under the reviewer's eyes. Falls back to the top when the focused moment is the one being
    /// folded away, which is the only case where it cannot be kept.
    func toggleDismissed() {
        let keep = focusedMoment?.identity
        hideDismissed.toggle()
        if let k = keep, let i = shownMoments.firstIndex(where: { $0.identity == k }) {
            cursor = i
        } else {
            cursor = 0
        }
    }

    // MARK: - category chips, the editor's own filter tree
    //
    // Adam, 2026-12-26: "the editor itself needs to be more in depth and intuitive. Just copy
    // vidangel's current editor." VidAngel's editor narrows its list with a tree of category
    // leaves under a row of fixed tier presets; these chips are that tree flattened to one row,
    // carrying the leaf names VidAngel's own editor lists (engine/vidangel.py ROOT_MAP, the
    // same names TierGuide speaks).

    /// Per-tab selections, because the two tabs list different moments and a chip lit on one
    /// tab must not silently filter the other. Empty means no filter.
    @Published var visualLeafFilter: Set<String> = []
    @Published var languageLeafFilter: Set<String> = []

    var activeLeafFilter: Set<String> { showLanguage ? languageLeafFilter : visualLeafFilter }
    var activeLeafOrder: [String] { showLanguage ? EditorLeaves.language : EditorLeaves.visual }

    /// How many moments the tab's LIST holds under a leaf — counted from the same fold the tab
    /// counts use, so the chips and the tab numbers add up. VidAngel counts its tree the same way.
    func leafCount(_ leaf: String, language: Bool) -> Int {
        let all = language ? languageMoments : visualMoments
        let base = hideDismissed ? all.filter { !isDismissed($0) } : all
        return base.filter { EditorLeaves.of($0) == leaf }.count
    }

    /// Toggle a chip, keeping the focused moment focused exactly the way toggleDismissed does.
    func toggleLeaf(_ leaf: String) {
        let keep = focusedMoment?.identity
        if showLanguage {
            if languageLeafFilter.contains(leaf) { languageLeafFilter.remove(leaf) } else { languageLeafFilter.insert(leaf) }
        } else {
            if visualLeafFilter.contains(leaf) { visualLeafFilter.remove(leaf) } else { visualLeafFilter.insert(leaf) }
        }
        if let k = keep, let i = shownMoments.firstIndex(where: { $0.identity == k }) {
            cursor = i
        } else {
            cursor = 0
        }
    }

    /// Deselect every chip on the active tab — one click back out of a narrowed list, keeping
    /// the focused moment when the widened list still holds it.
    func clearLeafFilter() {
        let keep = focusedMoment?.identity
        if showLanguage { languageLeafFilter = [] } else { visualLeafFilter = [] }
        if let k = keep, let i = shownMoments.firstIndex(where: { $0.identity == k }) {
            cursor = i
        } else {
            cursor = 0
        }
    }

    /// Move the review cursor to whatever is nearest a frame on the strip. Nearest rather than
    /// exact: clicking a bin picks a RANGE of frames, and most bins contain no moment at all, so an
    /// exact match would make the commonest click do nothing.
    func focusNear(frame: Int) {
        let list = shownMoments
        guard !list.isEmpty else { return }
        var best = 0
        var bestDistance = Int.max
        for (i, m) in list.enumerated() {
            let a = m.start_frame ?? 0
            let b = m.end_frame ?? a
            let d = frame < a ? a - frame : (frame > b ? frame - b : 0)
            if d < bestDistance { bestDistance = d; best = i }
        }
        cursor = best
    }

    /// Where the cursor goes after a decision.
    ///
    /// A DECISION THAT FOLDS THE ROW AWAY HAS ALREADY ADVANCED THE LIST. `decide` awaits the
    /// refresh, so by the time it returns a `doesnt_count` row is gone from `shownMoments` and the
    /// next moment sits AT the cursor — advancing again would step straight over it. The clamp still
    /// has to run for the last row in the list, which is what a zero delta does.
    ///
    /// Shared by the keyboard and the buttons on purpose: they were advancing by different rules
    /// already (the buttons counted the unfiltered list), and two rules for "what is selected now"
    /// is how the cursor ends up pointing at a moment the reviewer is not looking at.
    func advanceAfter(_ decision: String) {
        let folded = hideDismissed && decision == "doesnt_count"
        moveCursor(folded ? 0 : 1, within: shownMoments.count)
    }

    /// How many moments a tab will LIST, which is not how many it holds once the fold is on.
    func visibleCount(language: Bool) -> Int {
        let all = language ? languageMoments : visualMoments
        return hideDismissed ? all.filter { !isDismissed($0) }.count : all.count
    }

    func moveCursor(_ delta: Int, within count: Int) {
        guard count > 0 else { cursor = 0; return }
        cursor = min(max(0, cursor + delta), count - 1)
    }
}


/// The category leaves the editor's chips carry — VidAngel's own editor names, so a chip and a
/// tier row speak the same vocabulary as the filter tree Adam knows (engine/vidangel.py ROOT_MAP).
/// `of` returns nil for anything outside the tree: the engine's "paired" merge spans (pass2.py)
/// carry no lexicon label, and a hand-made moment carries whatever category it was added as.
enum EditorLeaves {
    static let visual = ["Nudity & Immodesty", "Violence & Gore", "Sex"]
    static let language = ["Profanity", "Blasphemy", "Racial & Bigoted Slurs", "Sexual Reference", "Crude & Bodily"]

    static func of(_ m: MomentDTO) -> String? {
        switch m.category ?? "" {
        case "language":
            switch m.label ?? "" {
            case "slur": return "Racial & Bigoted Slurs"
            case "deity": return "Blasphemy"
            case "profanity": return "Profanity"
            case "sexual": return "Sexual Reference"
            case "crude": return "Crude & Bodily"
            default: return nil
            }
        case "nudity": return "Nudity & Immodesty"
        case "violence": return "Violence & Gore"
        case "sexual": return "Sex"
        default: return nil
        }
    }
}


/// What the app delegate needs to know at Quit, written by every poll. AppDelegate holds no AppStore
/// (it is a @StateObject inside RootView), so the one fact Quit turns on is shared here.
enum PipelineStatus {
    /// The runner is doing (or finishing) work. Unknown (no poll yet, engine down) reads as idle, so a
    /// dead engine never stops the app from quitting.
    static var working = false
}

