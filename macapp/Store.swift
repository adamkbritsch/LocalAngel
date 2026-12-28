import Foundation
import SwiftUI

/// Polls the engine and POSTs actions. Same shape as Visionary's AppStore — the engine owns all
/// pipeline logic and this is a thin client over it — but on port 8766 (Visionary owns 8765).
///
/// THE ENGINE IS ON ANOTHER MACHINE (user-dictated 2026-12-27: "the entire backend should be on
/// the ally, only a thin front should be on the mac"). Nothing here reads a file the engine
/// wrote or starts a process: every fact comes from /api/state and every picture from
/// /api/asset, at the address saved in Settings.
@MainActor
final class AppStore: ObservableObject {
    @Published var state = StateDTO()
    @Published var lastError: String?
    @Published var reachable = false

    @Published var addingFilm = false
    /// The film whose removal is waiting on a confirmation. Held here rather than in the page:
    /// the page is rebuilt on every 1.5 s poll, and a confirmation that reset itself mid-read
    /// would either vanish under the pointer or re-target whichever film happened to be first.
    @Published var confirmingRemoval: FilmDTO?
    /// The Settings popover on the header gear (and Settings… on Cmd-, in the app menu).
    @Published var showSettings = false
    /// The Setup section's checks. Fetched once at launch and again on Recheck — never on the poll,
    /// because running them takes about a second.
    @Published var preflight: PreflightDTO?
    // The engine's address and the token it asks a caller from another machine for (2026-12-26).
    // Both are saved in Settings. A blank address means an engine on THIS machine, which the app
    // no longer starts: it is only where to look when somebody runs one here by hand, and there
    // the token is the one /api/state publishes (a loopback caller is trusted and may read it).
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

    /// A value made safe for a query string. `.urlQueryAllowed` alone leaves `&`, `+`, `=` and `#`
    /// as they are, and the engine reads `+` as a space and `&` as the next parameter — so every
    /// picture of a film whose name has "HDR10+" or "&" in it came back 404 from a remote engine
    /// (review 2026-12-27; a local engine hid it, because local files are read off disk first).
    static func queryValue(_ raw: String) -> String {
        var allowed = CharacterSet.urlQueryAllowed
        allowed.remove(charactersIn: "&+=?#")
        return raw.addingPercentEncoding(withAllowedCharacters: allowed) ?? ""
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

    /// Like post(), but reads the engine's `ok` — a refusal must not look like a success.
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

    // MARK: - the filters, and Start

    /// VidAngel's filters for one film, with the title's own facts (GET /api/plan). Needs only the title and year in
    /// the path, so it answers for a film that has not been downloaded. Nil = the engine could
    /// not be asked; a film VidAngel does not carry answers with `matched` false and a reason.
    /// With `tier`: where THAT level would start every switch, the film's saved choices left
    /// out (a finished film's level menu, FilmPage.level). The engine changes nothing for it.
    func loadChoices(path: String, tier: String? = nil) async -> PlanViewDTO? {
        let level = tier.map { "&tier=" + AppStore.queryValue($0) } ?? ""
        guard let url = URL(string: base + "/api/plan?path=" + AppStore.queryValue(path) + level) else { return nil }
        do {
            let (data, resp) = try await URLSession.shared.data(for: auth(URLRequest(url: url)))
            guard (resp as? HTTPURLResponse)?.statusCode == 200 else { return nil }
            return try JSONDecoder().decode(PlanViewDTO.self, from: data)
        } catch {
            return nil
        }
    }

    /// START (FilmPage). One call saves the switches as they stand, puts a failed film back in
    /// line and switches the pipeline on (engine: start_film). nil = started; otherwise the
    /// engine's own reason for refusing, to be said on the page rather than look like a start.
    /// `tier` is sent only for another edition of a finished film, at another level.
    func startFilm(path: String, groups: [String: String], tags: [String: String],
                   tier: String? = nil) async -> String? {
        lastError = nil
        var body: [String: Any] = ["remote_path": path, "plan": ["groups": groups, "tags": tags]]
        if let tier { body["tier"] = tier }
        let ok = await postChecked("/api/start", body)
        return ok ? nil : (lastError ?? "the engine did not start it")
    }

    /// Scan a film again after a failure that happened before it had a map (worklist.retry).
    func retry(_ film: FilmDTO) async {
        guard let p = film.remote_path else { return }
        await post("/api/queue", ["action": "retry", "remote_path": p])
    }

    // MARK: - derived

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

    func choose(_ film: FilmDTO) async {
        focusKey = film.key
    }
}

