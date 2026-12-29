import AppKit
import SwiftUI

// AN ENGINE MADE OF PAPER (2026-12-28). Every request the app makes inside a build is answered
// here: nothing leaves this Mac, and nobody asks a live engine or VidAngel. With it the app's own
// asking can be held to account (checks, below) and the whole window can be drawn from the real
// RootView. An address nobody gave an answer for is an engine that is not there.

final class PaperEngine: URLProtocol {
    struct Answer {
        var code = 200
        var body = "{}"
        var after = 0.0
    }
    /// (path, what was sent) -> the answer, or nil for "nothing there".
    static var answers: (String, [String: Any]) -> Answer? = { _, _ in nil }

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func stopLoading() {}

    override func startLoading() {
        let url = request.url!
        let sent = Self.sent(request)
        guard let a = Self.answers(url.path, sent) else {
            client?.urlProtocol(self, didFailWithError: URLError(.cannotConnectToHost))
            return
        }
        DispatchQueue.global().asyncAfter(deadline: .now() + a.after) { [self] in
            let resp = HTTPURLResponse(url: url, statusCode: a.code, httpVersion: "HTTP/1.1", headerFields: nil)!
            client?.urlProtocol(self, didReceive: resp, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: Data(a.body.utf8))
            client?.urlProtocolDidFinishLoading(self)
        }
    }

    /// A POST's body: URLSession hands a protocol the stream, never `httpBody`.
    private static func sent(_ request: URLRequest) -> [String: Any] {
        guard let s = request.httpBodyStream else { return [:] }
        s.open()
        defer { s.close() }
        var data = Data()
        var buf = [UInt8](repeating: 0, count: 4096)
        while case let n = s.read(&buf, maxLength: buf.count), n > 0 { data.append(buf, count: n) }
        return (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] ?? [:]
    }
}

/// What the app does with an engine's answers, asserted. Returns what is wrong.
@MainActor func checks() async -> [String] {
    var wrong: [String] = []
    func want(_ ok: Bool, _ what: String) { if !ok { wrong.append(what) } }
    let state = #"{"status_line": "Off.", "queue": [{"remote_path": "/M/a.mkv", "title": "a.mkv"}]}"#
    func engine(_ f: @escaping (String, [String: Any]) -> PaperEngine.Answer?) { PaperEngine.answers = f }

    // WHAT THE PAGE SAYS, from the engine's own notes.
    let made = FilmMade.words("rendered Drive (2011) {edition-Filtered G (Theatrical)} [2160p].mkv")
    want(made.said == "The G edition is written." && made.file == "Drive (2011) {edition-Filtered G (Theatrical)} [2160p].mkv",
         "a finished film names its level and its file: \(made)")
    want(FilmMade.words("rendered A (1994) {edition-Filtered PG-13}.mkv").said == "The PG-13 edition is written.", "PG-13 is not PG")
    want(FilmMade.words(nil).said == "The filtered edition is written." && FilmMade.words(nil).file == nil, "a finished film with no note")
    want(FilmFailure.words("not enough room: 60 GB free").said == "Not enough room: 60 GB free.", "a reason is a sentence")
    want(FilmFailure.words("no room. Activate to try again.").said == "No room.", "Start again is under it: Activate is not sent for")
    want(FilmFailure.words("output rejected: mask QC failed").detail == "mask QC failed", "a refused edition keeps its reading")

    // HOW THE ENGINE IS DOING. A refused token used to decode as a state with nothing in it: "No
    // films yet", and a header with no words.
    let store = AppStore()
    want(store.link == .looking && store.linkLine != nil, "before the first answer the header says what it is doing")
    engine { _, _ in .init(body: state) }
    await store.refresh()
    want(store.link == .up && store.linkLine == nil && store.state.queue?.count == 1, "a good answer is shown")
    engine { _, _ in .init(code: 403, body: #"{"error": "unauthorized"}"#) }
    await store.refresh()
    want(store.link == .refused && (store.linkLine ?? "").contains("token"), "a refused token is said")
    want(store.state.queue?.count == 1, "a refusal does not empty the list of films")
    await store.fetchPreflight()
    want(store.preflight == nil, "a refusal is not a Setup with nothing wrong")
    engine { _, _ in .init(body: "<html>somebody else's server</html>") }
    await store.refresh()
    want(store.link == .unreadable, "an answer that is not the engine's is said")
    engine { _, _ in nil }
    await store.refresh()
    want(store.link == .offline, "no answer is offline")

    // ONE ANSWER OVERTAKING ANOTHER: the slow one was asked for first, so it is the older news.
    var n = 0
    engine { _, _ in
        n += 1
        return n == 1 ? .init(body: #"{"status_line": "old"}"#, after: 0.4)
                      : .init(body: #"{"status_line": "new"}"#)
    }
    async let slow: Void = store.refresh()
    try? await Task.sleep(nanoseconds: 100_000_000)
    await store.refresh()
    await slow
    want(store.state.status_line == "new", "an older answer never replaces a newer one")

    // A PRESS THE ENGINE REFUSES is said, and one it takes moves the window on.
    let no = #"{"ok": false, "reason": "already in the queue"}"#
    engine { path, _ in path == "/api/state" ? .init(body: state) : .init(code: 400, body: no) }
    var why = await store.addFilm(path: "/M/b.mkv", tier: "PG")
    want(why == "already in the queue" && store.focusKey == nil, "a refused add says why and changes nothing")
    let film = try! JSONDecoder().decode(FilmDTO.self, from: Data(#"{"remote_path": "/M/a.mkv", "title": "a.mkv"}"#.utf8))
    for (what, press) in [("level", { await store.setTier(film, "G") }),
                          ("remove", { await store.removeFilm(film) }),
                          ("setting", { await store.saveSettings(["plex_throttle": true]) }),
                          ("switch", { await store.setAutomation(true) })] as [(String, () async -> Void)] {
        store.notice = nil
        await press()
        want((store.notice ?? "").contains("already in the queue"), "a refused \(what) says why")
    }
    why = await store.startFilm(path: "/M/a.mkv", groups: [:], tags: [:])
    want((why ?? "").contains("already in the queue"), "a refused Start says why")
    engine { path, _ in .init(body: path == "/api/state" ? state : #"{"ok": true, "reason": "added"}"#) }
    await store.setTier(film, "PG")
    want(store.notice == nil, "a press that worked clears the last refusal")
    why = await store.addFilm(path: "/M/a.mkv", tier: "PG")
    want(why == nil && store.selectedFilm?.key == "/M/a.mkv", "a film just added is the one on screen")
    engine { _, _ in nil }
    why = await store.addFilm(path: "/M/c.mkv", tier: "PG")
    want(why != nil && store.focusKey == "/M/a.mkv", "an add nobody answered is not an add")
    return wrong
}
