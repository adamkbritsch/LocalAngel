import SwiftUI

// Putting a film into the queue.
//
// Until this existed the app could not add a film to its own queue. The engine enforced a five-slot
// limit, /api/queue accepted add, remove and tier, and nothing in the UI called any of it — so the
// queue card displayed a queue there was no way to populate, which is the entire tool. It was found
// by asking which Store methods existed rather than by looking at the screen, where an absent
// control looks exactly like a control somebody has not scrolled to.
//
// It browses rather than searches. A library is a tree, the films are one directory down, and a
// search needs an index this app has no reason to build and no safe place to refresh — /api/state
// must never touch the NAS, because a cold cache during an outage would hang every poll for the
// length of the outage. Browsing is an explicit action, so it is allowed to be slow and allowed to
// fail, and it says which of those happened.

struct LibraryRowDTO: Decodable, Identifiable {
    var name: String?
    var size: Int?
    var dir: Bool?
    var path: String?
    // The episode key ("S03E07") the TV browse sends; absent on movie rows. Optional on purpose —
    // the engine ships the movie shape unchanged, and a newer engine's extra key must not break an
    // older build's decode (the DTO convention this file's header describes).
    var ep: String?
    var id: String { path ?? name ?? UUID().uuidString }

    var sizeLabel: String {
        let b = Double(size ?? 0)
        if b <= 0 { return "" }
        // The same GB as the film's progress ("19.4 of 47.4 GB") and as Finder.
        if b >= 1_000_000_000 { return String(format: "%.1f GB", b / 1_000_000_000) }
        return String(format: "%.0f MB", b / 1_000_000)
    }
}

struct LibraryDTO: Decodable {
    var path: String?
    var rows: [LibraryRowDTO]?
    var error: String?
}

struct AddFilmSheet: View {
    @ObservedObject var store: AppStore
    var onClose: () -> Void

    @State private var path = "/Media/Movies"
    @State private var rows: [LibraryRowDTO] = []
    @State private var error: String?
    @State private var busy = false
    @State private var filter = ""
    @State private var tier = "PG"
    /// Which listing was asked for last. A folder on the NAS can take seconds, and a slower
    /// answer to an earlier press (or to the other mode) must not replace the one on screen.
    @State private var turn = 0
    // Visionary's split, on the same endpoint: Movies browses the directory tree; TV lists series
    // from the configured TV roots, then a show's episodes, and queues the exact file each row
    // carries (retrieval and send-back, no dir map). Chosen 2026-12-26.
    @State private var tv = false

    private var shown: [LibraryRowDTO] {
        guard !filter.isEmpty else { return rows }
        return rows.filter { ($0.name ?? "").localizedCaseInsensitiveContains(filter) }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text(tv ? "Add an episode" : "Add a film")
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(DS.steelBright)
                Spacer()
                // The Movies|TV toggle: switching reloads that mode's own listing, because the two
                // modes' paths mean different things (a directory vs. a show) and mixing them in
                // one list would offer rows the current mode cannot open.
                ForEach(["Movies", "TV"], id: \.self) { m in
                    let isTV = m == "TV"
                    Button {
                        guard tv != isTV else { return }
                        tv = isTV
                        rows = []
                        error = nil
                        if isTV { browseRoot() } else { browse("/Media/Movies") }
                    } label: { Text(m).font(.system(size: 10)) }
                        .buttonStyle(SteelButtonStyle(lit: tv == isTV))
                }
                // The tier is chosen HERE, with the film, because it is a property of this copy and
                // not a global setting — the same source can legitimately yield a G and a PG-13.
                // The breakdown under these buttons moved into the editor on 2026-12-26 (Adam:
                // "the tiers should be there, but inside the editor as fixed presets"), so the
                // sheet keeps only the picker and its hover help.
                ForEach(["G", "PG", "PG-13"], id: \.self) { t in
                    Button { tier = t } label: { Text(t).font(.system(size: 10)) }
                        .buttonStyle(SteelButtonStyle(lit: tier == t))
                        .help(TierGuide.blurb(t))
                }
                Button { onClose() } label: { Image(systemName: "xmark").font(.system(size: 11)) }
                    .buttonStyle(SteelButtonStyle(lit: false))
            }

            HStack(spacing: 6) {
                TextField("Folder on the NAS", text: $path)
                    .textFieldStyle(.roundedBorder).font(.system(size: 11))
                    .onSubmit { browse(path) }
                Button { tv ? browseRoot() : browse(path) } label: {
                    Text(tv ? "All shows" : "Open").font(.system(size: 10))
                }
                .buttonStyle(SteelButtonStyle(lit: true))
                if !rows.isEmpty {
                    TextField("Find in this list", text: $filter)
                        .textFieldStyle(.roundedBorder).font(.system(size: 11))
                        .frame(width: 140)
                }
            }

            if let e = error {
                HStack(spacing: 5) {
                    Image(systemName: "exclamationmark.triangle").font(.system(size: 10))
                    Text(e).font(.system(size: 10)).lineLimit(2)
                }
                .foregroundStyle(DS.fault)
            }

            ScrollView {
                LazyVStack(alignment: .leading, spacing: 2) {
                    // No ".." in TV mode: the show list's root is not a directory, and its way
                    // back is the go button (which reloads the root) — parent() of a series path
                    // would be a movie-tree location the TV browse cannot list.
                    if !tv && path != "/" {
                        row(name: "..", isDir: true, size: "", action: { browse(parent(path)) })
                    }
                    if busy && rows.isEmpty {
                        HStack(spacing: 8) {
                            ProgressView().controlSize(.small).tint(DS.steelDim)
                            Text("Reading the NAS.").font(.system(size: 11)).foregroundStyle(DS.steelDim)
                        }
                        .padding(.vertical, 3).padding(.horizontal, 6)
                    }
                    ForEach(shown) { r in
                        // TV rows show their episode key where the movie list shows a file size.
                        row(name: r.name ?? "", isDir: r.dir == true,
                            size: tv ? (r.ep ?? "") : r.sizeLabel) {
                            if r.dir == true {
                                browse(r.path ?? path)
                            } else if let p = r.path {
                                // Refused (it is in the queue already, the queue is full): the
                                // sheet stays, and says why.
                                guard !busy else { return }
                                busy = true
                                Task {
                                    let why = await store.addFilm(path: p, tier: tier)
                                    busy = false
                                    if let why { error = "Not added: \(why)." } else { onClose() }
                                }
                            }
                        }
                    }
                }
            }
            .frame(height: 300)

            Text(tv ? "A show opens. An episode is added to the queue at \(tier)."
                    : "A folder opens. A film is added to the queue at \(tier).")
                .font(.system(size: 9)).foregroundStyle(DS.steelDim)
        }
        .padding(14)
        .frame(width: 620)
        .background(DS.bgBase)
        .onAppear { if rows.isEmpty { browse(path) } }
    }

    private func row(name: String, isDir: Bool, size: String,
                     action: @escaping () -> Void) -> some View {
        Button(action: action) {
            HStack(spacing: 8) {
                Image(systemName: isDir ? "folder" : "film")
                    .font(.system(size: 10))
                    .foregroundStyle(DS.steelDim)
                    .frame(width: 14)
                Text(name).font(.system(size: 11))
                    .foregroundStyle(isDir ? DS.steel : DS.steelBright)
                    .lineLimit(1)
                Spacer()
                Text(size).font(.system(size: 9)).foregroundStyle(DS.steelDim)
            }
            .contentShape(Rectangle())
            .padding(.vertical, 3)
            .padding(.horizontal, 6)
        }
        .buttonStyle(.plain)
    }

    /// The parent of a remote path. Kept here rather than asking the engine: it is string work, and
    /// a round trip to go up one level would make browsing feel broken over a slow link.
    private func parent(_ p: String) -> String {
        let trimmed = p.hasSuffix("/") ? String(p.dropLast()) : p
        guard let i = trimmed.lastIndex(of: "/"), i != trimmed.startIndex else { return "/" }
        return String(trimmed[trimmed.startIndex..<i])
    }

    private func browse(_ p: String) {
        list(asked: p) { await store.browseLibrary(path: p, mode: tv ? "tv" : "movies") }
    }

    private func list(asked: String, _ ask: @escaping () async -> LibraryDTO?) {
        turn += 1
        let mine = turn
        busy = true
        error = nil
        Task { @MainActor in
            let got = await ask()
            guard mine == turn else { return }
            busy = false
            path = got?.path ?? asked
            rows = got?.rows ?? []
            // No listing at all is not an empty folder.
            error = got?.error ?? (got?.rows == nil ? "The engine did not answer. Try it again." : nil)
            filter = ""
        }
    }

    /// The TV root listing (2026-12-26): no path — the engine probes the NAS, lists every series
    /// across the configured TV roots, and answers with the root it used, which becomes the path
    /// the text field shows. The engine decides the root, not this client, so the roots stay a
    /// settings matter and not something hardcoded in the sheet.
    private func browseRoot() {
        list(asked: "") { await store.browseLibrary(mode: "tv") }
    }
}
