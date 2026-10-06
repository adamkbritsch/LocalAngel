import AppKit
import SwiftUI

// THE FINAL CHECK, done by a person (user-dictated 2026-10-06: the final review "should be able to be
// conducted by the user (user is either me or ai)"). A title's answer key is final once every chunk of
// every other frame has been looked at by someone. Claude's reviews arrive through the engine's
// importer; this window is the other reviewer, writing into the same store as judge "human" — the app
// has no way to claim a review was Claude's.
//
// ITS OWN WINDOW, because the review it serves is about resolution: the main window is a fixed
// 1080x620 appliance and a 4K frame fitted into it would be the thumbnail this check exists to get
// past. This one resizes and goes full screen, where a 16" panel shows a 4K frame at ~90% of native.

// MARK: - DTOs (engine/dashboard/server.py: final_checks_view, final_check_get, final_check_record)

struct FCProgressDTO: Decodable {
    var chunks: Int?
    var checked: Int?
    var unchecked: Int?
    var by_judge: [String: Int]?
    var frames: Int?
    var frames_checked: Int?
    var findings: Int?
    var complete: Bool?
}

struct FinalCheckRowDTO: Decodable, Identifiable {
    var fingerprint: String?
    var source_name: String?
    var progress: FCProgressDTO?
    var id: String { fingerprint ?? source_name ?? "?" }
}

struct FCFrameDTO: Decodable {
    var frame: Int
    var path: String
}

struct FCChunkDTO: Decodable {
    var id: String
    var index: Int?
    var frames: [FCFrameDTO]
    var reviewed_by: [String]?
}

struct FCPayloadDTO: Decodable {
    var fingerprint: String?
    var source_name: String?
    var progress: FCProgressDTO?
    var labels: [String]?
    var chunk: FCChunkDTO?
    var ok: Bool?
    var reason: String?
    var error: String?
}

// MARK: - labels

/// Number keys, in the order a reviewer meets them. `0` is never used: a key next to `1` that wrote
/// nothing would be the kind of near-miss the bare-key decisions taught us to avoid.
enum FCLabel: String, CaseIterable {
    case breast   = "FEMALE_BREAST_EXPOSED"
    case buttocks = "BUTTOCKS_EXPOSED"
    case femaleG  = "FEMALE_GENITALIA_EXPOSED"
    case maleG    = "MALE_GENITALIA_EXPOSED"
    case anus     = "ANUS_EXPOSED"
    case gore     = "gore"

    var key: String { String((FCLabel.allCases.firstIndex(of: self) ?? 0) + 1) }
    var name: String {
        switch self {
        case .breast:   return "Breast"
        case .buttocks: return "Buttocks"
        case .femaleG:  return "Female genitalia"
        case .maleG:    return "Male genitalia"
        case .anus:     return "Anus"
        case .gore:     return "Gore"
        }
    }
}

// MARK: - store

@MainActor
final class FinalCheckStore: ObservableObject {
    let fingerprint: String
    @Published var title: String
    @Published var progress: FCProgressDTO?
    @Published var chunk: FCChunkDTO?
    @Published var position = 0
    /// Positions in this chunk that have been ON SCREEN UNCOVERED. A frame stepped past while the
    /// cover was up was not seen, and a chunk is recorded only once every frame has been — the
    /// engine refuses anything less, and `seen` is what it is told. Live-caught 2026-10-06: two
    /// chunks were recorded five seconds apart, which only a held key does, with nothing to say the
    /// frames had been uncovered.
    @Published var viewed: Set<Int> = []
    var seen: Int { viewed.count }
    /// Labels per frame position in this chunk.
    @Published var marks: [Int: Set<FCLabel>] = [:]
    @Published var message: String?
    @Published var busy = false
    /// THE COVER, as in the main window: false on every open, never persisted, and the image view
    /// does not read the file while it is false.
    @Published var revealed = false

    private let base = "http://127.0.0.1:8766"

    init(fingerprint: String, title: String) {
        self.fingerprint = fingerprint
        self.title = title
    }

    var frames: [FCFrameDTO] { chunk?.frames ?? [] }
    var current: FCFrameDTO? { position < frames.count ? frames[position] : nil }
    var allSeen: Bool { !frames.isEmpty && viewed.count >= frames.count }
    var here: Set<FCLabel> { marks[position] ?? [] }

    func load(chunkID: String? = nil) async {
        var q = "fingerprint=\(fingerprint)"
        if let c = chunkID { q += "&chunk=\(c)" }
        guard let url = URL(string: base + "/api/finalcheck?" + q) else { return }
        do {
            let (data, _) = try await URLSession.shared.data(from: url)
            let p = try JSONDecoder().decode(FCPayloadDTO.self, from: data)
            apply(p, carry: [])
            message = p.error
        } catch {
            message = error.localizedDescription
        }
    }

    private func apply(_ p: FCPayloadDTO, carry: Set<FCLabel>) {
        if let t = p.source_name { title = t }
        progress = p.progress ?? progress
        chunk = p.chunk
        position = 0
        viewed = (chunk != nil && revealed) ? [0] : []
        marks = carry.isEmpty ? [:] : [0: carry]
    }

    func step(_ delta: Int) {
        guard !frames.isEmpty else { return }
        let next = max(0, min(frames.count - 1, position + delta))
        if next == position { return }
        // A frame met for the FIRST time inherits whatever is lit on the frame before it: nudity
        // and gore persist across a scene, so one keypress marks the scene rather than thirty.
        if next > position, !viewed.contains(next), marks[next] == nil,
           let lit = marks[position], !lit.isEmpty {
            marks[next] = lit
        }
        position = next
        if revealed { viewed.insert(position) }
    }

    func toggle(_ l: FCLabel) {
        var s = marks[position] ?? []
        if s.contains(l) { s.remove(l) } else { s.insert(l) }
        marks[position] = s
    }

    /// Records the whole chunk as judge human and moves to the next unchecked one. Labels still lit
    /// on the last frame carry into the next chunk only when it continues straight on from this one.
    func submit() async {
        guard allSeen, let c = chunk, !busy else { return }
        busy = true
        defer { busy = false }
        var findings: [[String: Any]] = []
        for (i, set) in marks {
            guard i < c.frames.count else { continue }
            for l in set { findings.append(["frame": c.frames[i].frame, "label": l.rawValue]) }
        }
        let lastLit = marks[c.frames.count - 1] ?? []
        let lastFrame = c.frames.last?.frame ?? -1
        guard let url = URL(string: base + "/api/finalcheck/record") else { return }
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try? JSONSerialization.data(withJSONObject: [
            "fingerprint": fingerprint, "chunk": c.id, "findings": findings, "seen": seen])
        do {
            let (data, _) = try await URLSession.shared.data(for: req)
            let p = try JSONDecoder().decode(FCPayloadDTO.self, from: data)
            if p.ok == true {
                let continues = (p.chunk?.frames.first?.frame ?? -1) == lastFrame + 2
                apply(p, carry: continues ? lastLit : [])
                message = nil
            } else {
                message = p.reason ?? p.error ?? "not recorded"
            }
        } catch {
            message = error.localizedDescription
        }
    }

    func reveal(_ on: Bool) {
        revealed = on
        if on, chunk != nil { viewed.insert(position) }
    }

    /// `isRepeat` is a held key's auto-repeat. It may STEP — holding the arrow to move through a
    /// static shot is fine — but it never RECORDS: the end of every chunk takes a deliberate press.
    func handle(_ key: String, isRepeat: Bool = false) {
        switch key {
        case " ", "\u{F703}":
            if key == " ", position == frames.count - 1, allSeen {
                if !isRepeat { Task { await submit() } }
            } else { step(1) }
        case "\u{F702}": step(-1)
        case "\r": if !isRepeat { Task { await submit() } }
        case "e": if !isRepeat { reveal(!revealed) }
        default:
            if let l = FCLabel.allCases.first(where: { $0.key == key }) { toggle(l) }
        }
    }
}

// MARK: - window

enum FinalCheckWindow {
    /// The window keys are routed by (main.swift). Only one final check is open at a time.
    static weak var window: NSWindow?
    static var store: FinalCheckStore?

    @MainActor
    static func open(fingerprint: String, title: String) {
        if let w = window, let s = store, s.fingerprint == fingerprint {
            w.makeKeyAndOrderFront(nil)
            return
        }
        window?.close()
        let s = FinalCheckStore(fingerprint: fingerprint, title: title)
        let w = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1400, height: 860),
                         styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView],
                         backing: .buffered, defer: false)
        w.title = "Final check"
        w.titlebarAppearsTransparent = true
        w.appearance = NSAppearance(named: .darkAqua)
        w.collectionBehavior = [.fullScreenPrimary]
        w.minSize = NSSize(width: 900, height: 560)
        w.isReleasedWhenClosed = false
        w.contentView = NSHostingView(rootView: FinalCheckView(store: s))
        w.center()
        // COVER ON THE WAY OUT, exactly as the main window does: a closed or minimised window is
        // reopened later, and it must come back covered.
        for name in [NSWindow.willCloseNotification, NSWindow.willMiniaturizeNotification] {
            NotificationCenter.default.addObserver(forName: name, object: w, queue: .main) { _ in
                MainActor.assumeIsolated { s.reveal(false) }
            }
        }
        window = w
        store = s
        w.makeKeyAndOrderFront(nil)
        Task { await s.load() }
    }
}

// MARK: - the review view

struct FinalCheckView: View {
    @ObservedObject var store: FinalCheckStore

    var body: some View {
        VStack(spacing: 12) {
            header
            if let f = store.current {
                FilmImage(path: f.path, revealed: store.revealed, height: nil, contentMode: .fit,
                          caption: "frame \(f.frame)", onReveal: { store.reveal(true) })
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                strip
                labels
            } else if store.progress?.complete == true {
                done
            } else {
                Spacer()
                Text(store.message ?? "Loading…").foregroundStyle(DS.steelDim)
                Spacer()
            }
            footer
        }
        .padding(.horizontal, 18).padding(.top, 34).padding(.bottom, 14)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(DS.bg.ignoresSafeArea())
        .onReceive(NotificationCenter.default.publisher(for: .expurgateFinalKey)) { note in
            if let k = note.object as? String {
                store.handle(k, isRepeat: (note.userInfo?["repeat"] as? Bool) ?? false)
            }
        }
    }

    private var header: some View {
        HStack(spacing: 12) {
            Text(store.title).font(.system(size: 13, weight: .semibold)).foregroundStyle(DS.text)
                .lineLimit(1)
            Spacer()
            if let p = store.progress {
                let human = p.by_judge?["human"] ?? 0, ai = p.by_judge?["claude"] ?? 0
                Text("\(p.checked ?? 0) of \(p.chunks ?? 0) chunks checked · you \(human) · Claude \(ai)")
                    .font(.system(size: 11)).foregroundStyle(DS.steelDim)
            }
            Button(store.revealed ? "Cover" : "Reveal") { store.reveal(!store.revealed) }
                .buttonStyle(SteelButtonStyle(lit: store.revealed))
        }
    }

    /// One tick per frame of the chunk: bright where seen, a notch where something is marked, the
    /// current one outlined. The whole state of the chunk at a glance.
    private var strip: some View {
        HStack(spacing: 2) {
            ForEach(store.frames.indices, id: \.self) { i in
                let marked = !(store.marks[i] ?? []).isEmpty
                Rectangle()
                    .fill(marked ? DS.silverBright : (store.viewed.contains(i) ? DS.steelDim : DS.bg3))
                    .frame(height: marked ? 10 : 6)
                    .overlay(Rectangle().strokeBorder(i == store.position ? DS.text : .clear, lineWidth: 1))
            }
        }
        .frame(height: 12)
    }

    private var labels: some View {
        HStack(spacing: 8) {
            ForEach(FCLabel.allCases, id: \.self) { l in
                let on = store.here.contains(l)
                Button { store.toggle(l) } label: {
                    HStack(spacing: 6) {
                        Text(l.key).font(.system(size: 10, weight: .bold, design: .monospaced))
                        Text(l.name).font(.system(size: 12, weight: .medium))
                    }
                }
                .buttonStyle(SteelButtonStyle(lit: on))
            }
            Spacer()
            if let c = store.chunk {
                Text("frame \(store.position + 1) of \(c.frames.count) · seen \(store.seen)")
                    .font(.system(size: 11, design: .monospaced)).foregroundStyle(DS.steelDim)
                    .help("Frames seen uncovered. A chunk is recorded only when all of them have been.")
            }
            if store.allSeen {
                Button("Record chunk") { Task { await store.submit() } }
                    .buttonStyle(SteelButtonStyle(lit: true))
            }
        }
    }

    private var done: some View {
        VStack(spacing: 8) {
            Spacer()
            Image(systemName: "checkmark.seal").font(.system(size: 28)).foregroundStyle(DS.text)
            Text("Every chunk of this title has been checked.").foregroundStyle(DS.text)
            Spacer()
        }
        .frame(maxWidth: .infinity)
    }

    private var footer: some View {
        HStack {
            Text("Space next · ← back · 1–6 mark the frame (a lit mark carries forward) · Return records the chunk · E reveal")
                .font(.system(size: 10)).foregroundStyle(DS.steelDim)
            Spacer()
            if let m = store.message {
                Text(m).font(.system(size: 10)).foregroundStyle(DS.fault).lineLimit(1)
            }
        }
    }
}

// MARK: - the list, in the main window

/// Titles with final-check frames, each with how far the check has got and who did it. Shown only
/// when there is at least one, so a library without any answer-key work carries no inert card.
struct FinalChecksCard: View {
    let rows: [FinalCheckRowDTO]

    var body: some View {
        Card(title: "Final checks", hint: "every other frame, reviewed by you or Claude") {
            VStack(spacing: 8) {
                ForEach(rows) { r in
                    let p = r.progress
                    let total = Double(max(1, p?.chunks ?? 1))
                    let done = Double(p?.checked ?? 0)
                    HStack(spacing: 12) {
                        VStack(alignment: .leading, spacing: 4) {
                            Text(r.source_name ?? r.id).font(.system(size: 12, weight: .medium))
                                .foregroundStyle(DS.text).lineLimit(1)
                            SteelBar(completed: done / total, live: done / total)
                            Text("\(p?.checked ?? 0) of \(p?.chunks ?? 0) chunks · you \(p?.by_judge?["human"] ?? 0) · Claude \(p?.by_judge?["claude"] ?? 0)\((p?.complete ?? false) ? " · final" : "")")
                                .font(.system(size: 10)).foregroundStyle(DS.steelDim)
                        }
                        Button("Open") {
                            if let fp = r.fingerprint {
                                FinalCheckWindow.open(fingerprint: fp, title: r.source_name ?? fp)
                            }
                        }
                        .buttonStyle(SteelButtonStyle(lit: false))
                    }
                }
            }
        }
    }
}

extension Notification.Name {
    static let expurgateFinalKey = Notification.Name("expurgate.finalKey")
}
