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
    var id: String { path ?? name ?? UUID().uuidString }

    var sizeLabel: String {
        let b = Double(size ?? 0)
        if b <= 0 { return "" }
        if b >= 1_073_741_824 { return String(format: "%.1f GB", b / 1_073_741_824) }
        return String(format: "%.0f MB", b / 1_048_576)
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

    private var shown: [LibraryRowDTO] {
        guard !filter.isEmpty else { return rows }
        return rows.filter { ($0.name ?? "").localizedCaseInsensitiveContains(filter) }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text("Add a film").font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(DS.steelBright)
                Spacer()
                // The tier is chosen HERE, with the film, because it is a property of this copy and
                // not a global setting — the same source can legitimately yield a G and a PG-13.
                ForEach(["G", "PG", "PG-13"], id: \.self) { t in
                    Button { tier = t } label: { Text(t).font(.system(size: 10)) }
                        .buttonStyle(SteelButtonStyle(lit: tier == t))
                }
                Button { onClose() } label: { Image(systemName: "xmark").font(.system(size: 11)) }
                    .buttonStyle(SteelButtonStyle(lit: false))
            }

            HStack(spacing: 6) {
                TextField("remote path", text: $path)
                    .textFieldStyle(.roundedBorder).font(.system(size: 11))
                    .onSubmit { browse(path) }
                Button { browse(path) } label: {
                    Text(busy ? "…" : "go").font(.system(size: 10))
                }
                .buttonStyle(SteelButtonStyle(lit: true))
                if !rows.isEmpty {
                    TextField("filter", text: $filter)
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
                    if path != "/" {
                        row(name: "..", isDir: true, size: "", action: { browse(parent(path)) })
                    }
                    ForEach(shown) { r in
                        row(name: r.name ?? "", isDir: r.dir == true, size: r.sizeLabel) {
                            if r.dir == true {
                                browse(r.path ?? path)
                            } else if let p = r.path {
                                Task {
                                    await store.addFilm(path: p, tier: tier)
                                    onClose()
                                }
                            }
                        }
                    }
                }
            }
            .frame(height: 300)

            Text("A folder opens. A film is added to the queue at \(tier).")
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
        busy = true
        error = nil
        Task {
            let got = await store.browseLibrary(path: p)
            await MainActor.run {
                busy = false
                path = got?.path ?? p
                rows = got?.rows ?? []
                error = got?.error
                filter = ""
            }
        }
    }
}
