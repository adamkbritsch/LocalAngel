import SwiftUI

// VIDANGEL'S OWN PAGES, WITH ONE THING ADDED. Adam, 2026-12-28: "Expurgate should have nearly all
// of vidangel's pages (when vidangel is signed in), it should have a navigator for titles able ot
// be processed by vidangel, and a signifier that the user still needs to download the movie, then
// it can process it".
//
// Browse, Movies, TV shows, Search and a title's page are drawn here, from the lists VidAngel's
// site draws them from (the engine asks: engine/catalog.py), and every title says where it stands:
// in the films already, on the NAS, or not downloaded. The pages that belong to an account
// (watchlist, history, requests, account and whatever they lead to) are VidAngel's site itself
// (VidAngelWeb.swift).
//
// Nothing here downloads anything or offers to: the mark is the whole of it.

// MARK: - the engine's shapes (GET /api/catalog)

struct TitleCountsDTO: Decodable {
    var f_words: Double?
    var profanity: Double?
    var blasphemy: Double?
    var sex_nudity_minutes: Double?
    var extreme_violence_minutes: Double?
}

struct TitleEpisodeDTO: Decodable, Identifiable {
    var id: Int?
    var number: Int?
    var title: String?
    var description: String?
    var runtime: Double?
    var status: String?
    var path: String?
}

struct TitleSeasonDTO: Decodable {
    var number: Int?
    var title: String?
    var episodes: [TitleEpisodeDTO]?
}

/// One title: a card in a list, and with the later fields its page.
struct TitleDTO: Decodable, Identifiable {
    var id: Int?
    var slug: String?
    var type: String?
    var title: String?
    var year: Int?
    var rating: String?
    var poster: String?
    var status: String?
    var path: String?
    var backdrop: String?
    var description: String?
    var runtime: Double?
    var genres: [String]?
    var counts: TitleCountsDTO?
    var seasons: [TitleSeasonDTO]?
    /// The film's files on the NAS; nil with `status` "here" = the folder could not be read.
    var files: [LibraryRowDTO]?

    var key: String { "\(type ?? "")/\(slug ?? "")" }
    var ref: TitleRef { TitleRef(kind: type ?? "movie", slug: slug ?? "") }
    var mark: TitleMark { TitleMark(status) }
}

struct TitleRowDTO: Decodable {
    var name: String?
    var slug: String?
    var works: [TitleDTO]?
}

struct CatalogDTO: Decodable {
    var ok: Bool?
    var reason: String?
    var rows: [TitleRowDTO]?
    var works: [TitleDTO]?
    var more: Bool?
    var next: Int?
    var title: TitleDTO?
    /// The NAS did not answer, so the marks are old, or missing.
    var library_error: String?

    static func failed(_ why: String) -> CatalogDTO {
        var d = CatalogDTO()
        d.ok = false
        d.reason = why
        return d
    }
}

/// Where a title stands. `unknown` is drawn as nothing at all: not known is not "not here".
enum TitleMark {
    case queued, here, away, unmarked, unknown

    init(_ status: String?) {
        switch status {
        case "queued":   self = .queued
        case "here":     self = .here
        case "away":     self = .away
        case "unmarked": self = .unmarked
        default:         self = .unknown
        }
    }

    var glyph: String {
        switch self {
        case .queued:   return "checkmark.circle.fill"
        case .here:     return "externaldrive.fill"
        case .away:     return "arrow.down.circle"
        case .unmarked: return "minus.circle"
        case .unknown:  return ""
        }
    }

    var words: String {
        switch self {
        case .queued:   return "In your films"
        case .here:     return "On the NAS"
        case .away:     return "Not downloaded"
        case .unmarked: return "No filters yet"
        case .unknown:  return ""
        }
    }

    /// Brightness, not hue: what can be processed now is the bright one.
    var ink: Color { self == .here || self == .queued ? DS.steelBright : DS.steelDim }
}

struct MarkLine: View {
    let mark: TitleMark
    var size: CGFloat = 10
    var body: some View {
        if mark != .unknown {
            HStack(spacing: 4) {
                Image(systemName: mark.glyph).font(.system(size: size - 1, weight: .semibold))
                Text(mark.words).font(.system(size: size, weight: mark == .away ? .regular : .semibold))
            }
            .foregroundStyle(mark.ink)
            .lineLimit(1)
        }
    }
}

// MARK: - where the window is

struct TitleRef: Hashable {
    var kind: String
    var slug: String
}

struct TitleListAsk: Hashable {
    var name: String
    var category: String?
    var kind: String?
}

enum Place: Hashable {
    case films
    case rows(String?)              // Browse (nil), Movies ("movie"), TV shows ("show")
    case search
    case list(TitleListAsk)         // everything in one of the rows
    case title(TitleRef)
    case web(String)                // a page of VidAngel's site, by its path

    /// One view per page, except that the site is ONE view whatever page of it is open.
    var slot: Place {
        if case .web = self { return .web("") }
        return self
    }
}

/// Which page the window shows, and what has been fetched for it. Not part of AppStore, which
/// publishes on every poll: three hundred posters are not to be laid out again every 1.5 s.
@MainActor final class Catalog: ObservableObject {
    /// The pages one behind another: the last is on screen and the others keep their place, so
    /// Back returns to where the list was scrolled to. Empty = the films.
    @Published private(set) var stack: [Place] = []
    let web = VidAngelSession()
    /// The rows pages as last seen, so going back to one shows it at once and freshens it after.
    var kept: [String?: CatalogDTO] = [:]
    unowned let store: AppStore

    init(store: AppStore) { self.store = store }

    var place: Place { stack.last ?? .films }
    /// What the sidebar lights: the page everything on screen was opened from.
    var root: Place { stack.first ?? .films }

    func open(_ p: Place) {
        stack = p == .films ? [] : [p]
        if case .web(let path) = p { web.open(path) }
    }
    func push(_ p: Place) { if stack.last != p { stack.append(p) } }
    func back() { if !stack.isEmpty { stack.removeLast() } }

    func ask(_ query: [String: String]) async -> CatalogDTO { await store.catalog(query) }

    /// Into the queue, and onto its page. nil = it is there now.
    func add(_ path: String) async -> String? {
        let why = await store.addFilm(path: path, tier: "PG")
        if why == nil { open(.films) }
        return why
    }

    /// A film that is in the queue already.
    func show(_ path: String?) {
        if let path { store.focusKey = path }
        open(.films)
    }
}

// MARK: - pictures

/// Posters, kept at the size they are drawn at. The site's are 600 by 900, and a page has three
/// hundred of them.
@MainActor private enum Pictures {
    static let kept: NSCache<NSString, NSImage> = {
        let c = NSCache<NSString, NSImage>()
        c.countLimit = 900
        return c
    }()

    private static func key(_ address: String, _ points: CGFloat) -> NSString { "\(Int(points))|\(address)" as NSString }

    static func held(_ address: String?, points: CGFloat) -> NSImage? {
        address.flatMap { kept.object(forKey: key($0, points)) }
    }

    static func at(_ address: String, points: CGFloat) async -> NSImage? {
        if let img = held(address, points: points) { return img }
        guard address.hasPrefix("https://"), let url = URL(string: address),
              let (data, _) = try? await URLSession.shared.data(from: url) else { return nil }
        let small = await Task.detached(priority: .utility) { () -> CGImage? in
            guard let src = CGImageSourceCreateWithData(data as CFData, nil) else { return nil }
            return CGImageSourceCreateThumbnailAtIndex(src, 0, [
                kCGImageSourceCreateThumbnailFromImageAlways: true,
                kCGImageSourceCreateThumbnailWithTransform: true,
                kCGImageSourceThumbnailMaxPixelSize: points * 2,
            ] as CFDictionary)
        }.value
        guard let small else { return nil }
        let img = NSImage(cgImage: small, size: .zero)
        kept.setObject(img, forKey: key(address, points))
        return img
    }
}

struct Poster: View {
    let address: String?
    let width: CGFloat
    @State private var image: NSImage?

    init(address: String?, width: CGFloat) {
        self.address = address
        self.width = width
        _image = State(initialValue: Pictures.held(address, points: width * 1.5))
    }

    var body: some View {
        ZStack {
            Rectangle().fill(DS.bg3)
            if let image {
                Image(nsImage: image).resizable().scaledToFill()
            } else {
                Image(systemName: "film").font(.system(size: 20)).foregroundStyle(DS.steelDim)
            }
        }
        .frame(width: width, height: width * 1.5)
        .clipped()
        .overlay(Rectangle().strokeBorder(DS.line, lineWidth: 1).allowsHitTesting(false))
        .task(id: address) {
            guard let address else { return }
            image = await Pictures.at(address, points: width * 1.5)
        }
    }
}

// MARK: - shared pieces

struct TitleCard: View {
    let work: TitleDTO
    let open: () -> Void
    static let width: CGFloat = 132

    var body: some View {
        Button(action: open) {
            VStack(alignment: .leading, spacing: 4) {
                Poster(address: work.poster, width: Self.width)
                Text(work.title ?? "").font(.system(size: 11, weight: .semibold))
                    .foregroundStyle(DS.steelBright).lineLimit(1)
                MarkLine(mark: work.mark)
            }
            .frame(width: Self.width, alignment: .leading)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .help([work.title ?? "", work.year.map(String.init) ?? "", work.rating ?? "", work.mark.words]
            .filter { !$0.isEmpty }.joined(separator: ", "))
    }
}

/// A page with nothing on it yet: asking, or why not and a way to ask again.
struct CatalogNote: View {
    let busy: Bool
    let words: String
    var again: (() -> Void)?

    var body: some View {
        VStack(spacing: 10) {
            if busy { ProgressView().controlSize(.small).tint(DS.steelDim) }
            Text(words).font(.system(size: 12)).foregroundStyle(DS.steel)
                .multilineTextAlignment(.center).frame(maxWidth: 420)
            if !busy, let again {
                Button("Try again", action: again).buttonStyle(SteelButtonStyle(lit: false))
                    .font(.system(size: 12, weight: .medium))
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .padding(30)
    }
}

/// The marks need the NAS. When it does not answer this says why there are none, or that they
/// are the last ones known.
private struct LibraryNote: View {
    let error: String?
    var body: some View {
        if error != nil {
            HStack(spacing: 6) {
                Image(systemName: "externaldrive.badge.questionmark").font(.system(size: 11))
                Text("The NAS did not answer, so what is on it is not known for certain.").font(.system(size: 11))
            }
            .foregroundStyle(DS.steel)
            .help(error ?? "")
        }
    }
}

private struct PageHead<Trailing: View>: View {
    let title: String
    var back: (() -> Void)?
    var error: String?
    @ViewBuilder var trailing: () -> Trailing

    var body: some View {
        HStack(spacing: 12) {
            if let back { BackButton(back: back) }
            Text(title).font(.system(size: 20, weight: .bold)).foregroundStyle(DS.text).lineLimit(1)
            LibraryNote(error: error)
            Spacer(minLength: 12)
            trailing()
        }
        .padding(.horizontal, 20).padding(.vertical, 14)
        .overlay(alignment: .bottom) { DS.line.frame(height: 1) }
    }
}

struct BackButton: View {
    let back: () -> Void
    var body: some View {
        Button(action: back) {
            HStack(spacing: 4) {
                Image(systemName: "chevron.left").font(.system(size: 11, weight: .semibold))
                Text("Back").font(.system(size: 12, weight: .medium))
            }
        }
        .buttonStyle(SteelButtonStyle(lit: false))
        .keyboardShortcut("[", modifiers: .command)
        .help("Back")
    }
}

// MARK: - Browse, Movies, TV shows

struct RowsPage: View {
    @ObservedObject var catalog: Catalog
    let kind: String?
    @State private var page: CatalogDTO?
    @State private var busy = false

    init(catalog: Catalog, kind: String?) {
        self.catalog = catalog
        self.kind = kind
        _page = State(initialValue: catalog.kept[kind])
    }

    private var name: String { kind == "movie" ? "Movies" : kind == "show" ? "TV shows" : "Browse" }

    var body: some View {
        VStack(spacing: 0) {
            PageHead(title: name, error: page?.library_error) { EmptyView() }
            if let rows = page?.rows, !rows.isEmpty {
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 22) {
                        ForEach(Array(rows.enumerated()), id: \.offset) { _, row in
                            TitleShelf(catalog: catalog, row: row, kind: kind)
                        }
                    }
                    .padding(.vertical, 18)
                }
            } else if busy || page == nil {
                CatalogNote(busy: true, words: "Asking VidAngel.")
            } else {
                CatalogNote(busy: false, words: page?.reason.map(sentence) ?? "VidAngel lists nothing here just now.") {
                    Task { await load() }
                }
            }
        }
        .task { await load() }
    }

    private func load() async {
        busy = true
        defer { busy = false }
        var q = ["page": "home"]
        if let kind { q["kind"] = kind }
        let got = await catalog.ask(q)
        // A page that is up is never replaced by a refusal.
        if got.ok == true || page?.rows == nil { page = got }
        if got.ok == true { catalog.kept[kind] = got }
    }
}

/// One row, with the arrows the site has: a mouse without a sideways wheel has no other way along.
private struct TitleShelf: View {
    let catalog: Catalog
    let row: TitleRowDTO
    let kind: String?
    @State private var at: String?
    private static let step = 6

    private var works: [TitleDTO] { row.works ?? [] }
    private var index: Int { works.firstIndex { $0.key == at } ?? 0 }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 10) {
                Text(row.name ?? "").font(.system(size: 14, weight: .semibold)).foregroundStyle(DS.steelBright)
                if let slug = row.slug {
                    Button("See all") {
                        catalog.push(.list(TitleListAsk(name: row.name ?? "", category: slug, kind: kind)))
                    }
                    .buttonStyle(.plain).font(.system(size: 11, weight: .medium)).foregroundStyle(DS.steelDim)
                }
                Spacer()
                if works.count > Self.step {
                    arrow("chevron.left", "Earlier in \(row.name ?? "this row")", index - Self.step)
                    arrow("chevron.right", "Further along \(row.name ?? "this row")", index + Self.step)
                }
            }
            .padding(.horizontal, 20)
            ScrollView(.horizontal, showsIndicators: false) {
                LazyHStack(alignment: .top, spacing: 12) {
                    ForEach(works, id: \.key) { w in
                        TitleCard(work: w) { catalog.push(.title(w.ref)) }
                    }
                }
                .scrollTargetLayout()
                .padding(.horizontal, 20)
            }
            .scrollPosition(id: $at, anchor: .leading)
            .frame(height: TitleCard.width * 1.5 + 38)
        }
    }

    private func arrow(_ glyph: String, _ help: String, _ to: Int) -> some View {
        Button {
            withAnimation(.easeOut(duration: 0.25)) { at = works[min(max(to, 0), works.count - 1)].key }
        } label: {
            Image(systemName: glyph).font(.system(size: 11, weight: .semibold))
                .foregroundStyle(DS.steel).frame(width: 24, height: 20).contentShape(Rectangle())
        }
        .buttonStyle(.plain).help(help).accessibilityLabel(help)
    }
}

// MARK: - Search, and everything in a row

/// What VidAngel's search page can be narrowed by (engine/catalog.py asks for the same ones).
enum TitleFilters {
    static let kinds: [(String?, String)] = [(nil, "All"), ("movie", "Movies"), ("show", "TV shows")]
    static let orders = [("-popularity", "Popular"), ("-published_at", "Recent"), ("title", "A to Z"), ("-title", "Z to A")]
    static let ratings = [("G", "G"), ("PG", "PG"), ("PG-13", "PG-13 and TV-14"), ("R", "R and TV-MA"), ("Y", "TV-Y")]
    static let genres = [
        ("action-and-adventure", "Action & Adventure"), ("animation", "Animation"), ("comedy", "Comedy"),
        ("crime", "Crime"), ("documentary", "Documentary"), ("drama", "Drama"), ("family", "Family"),
        ("history", "History"), ("horror", "Horror"), ("kids", "Kids"), ("music", "Music"), ("mystery", "Mystery"),
        ("reality", "Reality"), ("romance", "Romance"), ("sci-fi-and-fantasy", "Sci-Fi & Fantasy"),
        ("thriller", "Thriller"), ("war-and-politics", "War & Politics"), ("western", "Western")]
}

struct TitlesPage: View {
    @ObservedObject var catalog: Catalog
    /// nil = Search: every title, with a box to type in.
    let of: TitleListAsk?

    struct Ask: Hashable {
        var words = ""
        var kind: String?
        var genre: String?
        var rating: String?
        var order = "-popularity"
    }
    @State private var ask = Ask()
    @State private var works: [TitleDTO] = []
    @State private var next = 0
    @State private var more = false
    @State private var busy = true
    @State private var why: String?
    @State private var libraryError: String?
    @FocusState private var typing: Bool

    private var searching: Bool { !ask.words.trimmingCharacters(in: .whitespaces).isEmpty }

    var body: some View {
        VStack(spacing: 0) {
            PageHead(title: of?.name ?? "Search", back: of == nil ? nil : { catalog.back() }, error: libraryError) {
                // A search is by name alone, as VidAngel's is: the menus would do nothing to it.
                if !searching { menus }
            }
            if of == nil { box }
            if !works.isEmpty {
                ScrollView {
                    LazyVGrid(columns: [GridItem(.adaptive(minimum: TitleCard.width), spacing: 12, alignment: .topLeading)],
                              alignment: .leading, spacing: 18) {
                        ForEach(works, id: \.key) { w in
                            TitleCard(work: w) { catalog.push(.title(w.ref)) }
                                .onAppear { if more, !busy, w.key == works.last?.key { Task { await page() } } }
                        }
                    }
                    .padding(20)
                    if more { ProgressView().controlSize(.small).tint(DS.steelDim).padding(.bottom, 20) }
                }
                .id(ask)
            } else if busy {
                CatalogNote(busy: true, words: "Asking VidAngel.")
            } else {
                CatalogNote(busy: false, words: why.map(sentence) ?? (searching
                    ? "VidAngel has no filters for a title called that."
                    : "Nothing on VidAngel is all of these at once."), again: why == nil ? nil : { Task { await fresh() } })
            }
        }
        .onAppear { if of == nil { typing = true } }
        .task(id: ask) {
            if searching { try? await Task.sleep(nanoseconds: 300_000_000) }     // while he is typing
            if !Task.isCancelled { await fresh() }
        }
    }

    private var box: some View {
        HStack(spacing: 8) {
            Image(systemName: "magnifyingglass").font(.system(size: 13)).foregroundStyle(DS.steelDim)
            TextField("Every title VidAngel can filter", text: $ask.words)
                .textFieldStyle(.plain).font(.system(size: 14)).focused($typing)
            if !ask.words.isEmpty {
                Button { ask.words = "" } label: {
                    Image(systemName: "xmark").font(.system(size: 10, weight: .semibold)).foregroundStyle(DS.steel)
                        .frame(width: 20, height: 20).contentShape(Rectangle())
                }
                .buttonStyle(.plain).help("Clear the search")
            }
        }
        .padding(.horizontal, 12).padding(.vertical, 9)
        .panel(inset: true)
        .padding(.horizontal, 20).padding(.top, 14)
    }

    private var menus: some View {
        HStack(spacing: 8) {
            if of?.kind == nil {
                pick("Movies and TV", TitleFilters.kinds.map { ($0.0, $0.1) }, $ask.kind)
            }
            if of == nil {
                pick("Genre", [(nil, "Every genre")] + TitleFilters.genres.map { (Optional($0.0), $0.1) }, $ask.genre)
                pick("Rating", [(nil, "Every rating")] + TitleFilters.ratings.map { (Optional($0.0), $0.1) }, $ask.rating)
            }
            pick("Order", TitleFilters.orders.map { (Optional($0.0), $0.1) },
                 Binding(get: { ask.order }, set: { ask.order = $0 ?? "-popularity" }))
        }
    }

    private func pick(_ what: String, _ from: [(String?, String)], _ to: Binding<String?>) -> some View {
        Menu {
            ForEach(from, id: \.1) { value, words in
                Button { to.wrappedValue = value } label: {
                    if to.wrappedValue == value { Label(words, systemImage: "checkmark") } else { Text(words) }
                }
            }
        } label: {
            HStack(spacing: 5) {
                Text(from.first { $0.0 == to.wrappedValue }?.1 ?? what).font(.system(size: 12, weight: .medium))
                Image(systemName: "chevron.down").font(.system(size: 9, weight: .semibold))
            }
            .foregroundStyle(DS.steelBright)
            .padding(.horizontal, 10).padding(.vertical, 6)
            .panel(inset: true)
            .contentShape(Rectangle())
        }
        .menuStyle(.button).buttonStyle(.plain).menuIndicator(.hidden).fixedSize()
        .help(what)
    }

    private func query(_ offset: Int) -> [String: String] {
        if searching { return ["page": "search", "q": ask.words] }
        var q = ["page": "titles", "order": ask.order, "offset": String(offset)]
        if let k = of?.kind ?? ask.kind { q["kind"] = k }
        if let c = of?.category { q["category"] = c }
        if let g = ask.genre { q["genre"] = g }
        if let r = ask.rating { q["ratings"] = r }
        return q
    }

    private func fresh() async {
        busy = true
        let mine = ask
        let got = await catalog.ask(query(0))
        guard !Task.isCancelled, mine == ask else { return }
        busy = false
        works = got.works ?? []
        (more, next) = (got.more ?? false, got.next ?? 0)
        why = got.ok == true ? nil : (got.reason ?? "no answer")
        libraryError = got.library_error
        // A page can be all titles nobody has marked, and then nothing on it asks for the next.
        if works.isEmpty, more { await page() }
    }

    private func page() async {
        busy = true
        let mine = ask
        let got = await catalog.ask(query(next))
        guard mine == ask else { return }
        busy = false
        // A page that did not come is asked for again when the end is next scrolled to.
        guard got.ok == true else { return }
        let had = Set(works.map(\.key))
        works += (got.works ?? []).filter { !had.contains($0.key) }
        (more, next) = (got.more ?? false, got.next ?? 0)
        if (got.works ?? []).isEmpty, more { await page() }
    }
}

// MARK: - a title's page

struct TitlePage: View {
    @ObservedObject var catalog: Catalog
    let ref: TitleRef
    @State private var page: CatalogDTO?
    @State private var refused: String?
    @State private var busy = false
    /// nil = the first season with an episode that can be processed, else the first.
    @State private var season: Int?

    var body: some View {
        VStack(spacing: 0) {
            HStack { BackButton { catalog.back() }; LibraryNote(error: page?.library_error); Spacer() }
                .padding(.horizontal, 20).padding(.vertical, 12)
                .overlay(alignment: .bottom) { DS.line.frame(height: 1) }
            if let t = page?.title {
                ScrollView {
                    VStack(alignment: .leading, spacing: 16) {
                        hero(t)
                        if let c = t.counts, t.mark != .unmarked { counts(c) }
                        if let s = t.seasons, !s.isEmpty { episodes(s) }
                    }
                    .padding(20)
                }
            } else if page == nil {
                CatalogNote(busy: true, words: "Asking VidAngel.")
            } else {
                CatalogNote(busy: false, words: sentence(page?.reason ?? "no answer")) { Task { await load() } }
            }
        }
        .task {
            await load()
            // A film being downloaded turns up by itself: the engine reads the NAS again after
            // two minutes.
            while !Task.isCancelled {
                try? await Task.sleep(nanoseconds: 125_000_000_000)
                if !Task.isCancelled, page?.title?.mark != .queued { await load() }
            }
        }
    }

    private func load() async {
        let got = await catalog.ask(["page": "title", "kind": ref.kind, "slug": ref.slug])
        if got.ok == true || page?.title == nil { page = got }
    }

    private func hero(_ t: TitleDTO) -> some View {
        HStack(alignment: .top, spacing: 20) {
            Poster(address: t.poster, width: 140)
            VStack(alignment: .leading, spacing: 10) {
                Text(t.title ?? "").font(.system(size: 28, weight: .bold)).foregroundStyle(DS.text).lineLimit(2)
                Text(facts(t)).font(.system(size: 12, weight: .medium)).foregroundStyle(DS.steel)
                if let d = t.description, !d.isEmpty {
                    Text(d).font(.system(size: 12)).foregroundStyle(DS.steel).lineSpacing(2).lineLimit(6)
                        .fixedSize(horizontal: false, vertical: true)
                        .frame(maxWidth: 620, alignment: .leading)
                }
                Spacer(minLength: 6)
                action(t)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .padding(20)
        .frame(maxWidth: .infinity, minHeight: 250, alignment: .topLeading)
        .background {
            ZStack {
                DS.bg2
                if let b = t.backdrop, let url = URL(string: b) {
                    AsyncImage(url: url) { $0.resizable().scaledToFill() } placeholder: { Color.clear }
                        .frame(minWidth: 0, maxWidth: .infinity, minHeight: 0, maxHeight: .infinity)
                        .clipped().opacity(0.22)
                }
            }
        }
        .clipped()
        .overlay(Rectangle().strokeBorder(DS.line, lineWidth: 1).allowsHitTesting(false))
    }

    private func facts(_ t: TitleDTO) -> String {
        var bits = [t.year.map(String.init), t.rating].compactMap { $0 }
        if let r = t.runtime, r > 0 { bits.append(FilmPage.length(r)) }
        if let s = t.seasons, !s.isEmpty { bits.append(s.count == 1 ? "1 season" : "\(s.count) seasons") }
        if let g = t.genres, !g.isEmpty { bits.append(g.joined(separator: ", ")) }
        return bits.joined(separator: "   ")
    }

    // WHERE IT STANDS, and what can be done about it from here.
    @ViewBuilder private func action(_ t: TitleDTO) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            let show = t.type == "show"
            switch t.mark {
            case .queued:
                HStack(spacing: 14) {
                    Button("Open") { catalog.show(t.path) }.buttonStyle(SteelButtonStyle(lit: true))
                    MarkLine(mark: .queued, size: 12)
                }
            case .here where show:
                MarkLine(mark: .here, size: 12)
            case .here:
                copies(t)
            case .away:
                HStack(spacing: 7) {
                    Image(systemName: TitleMark.away.glyph).font(.system(size: 13, weight: .semibold))
                    Text(show ? "This show still has to be downloaded." : "This film still has to be downloaded.")
                        .font(.system(size: 13, weight: .semibold))
                }
                .foregroundStyle(DS.steelBright)
                Text(show ? "Once an episode is on the NAS, its filters can be chosen here."
                          : "Once it is on the NAS, its filters can be chosen here.")
                    .font(.system(size: 11)).foregroundStyle(DS.steelDim)
            case .unmarked:
                MarkLine(mark: .unmarked, size: 12)
                Text("VidAngel lists this title and has no filters for it yet.")
                    .font(.system(size: 11)).foregroundStyle(DS.steelDim)
            case .unknown:
                unread
            }
            if let refused {
                Text(refused).font(.system(size: 12, weight: .medium)).foregroundStyle(DS.fault)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private var unread: some View {
        HStack(spacing: 14) {
            Button("Look again") { Task { await load() } }.buttonStyle(SteelButtonStyle(lit: false))
            Text("The NAS could not be read, so it is not known whether this is on it.")
                .font(.system(size: 11)).foregroundStyle(DS.steelDim)
        }
    }

    @ViewBuilder private func copies(_ t: TitleDTO) -> some View {
        if let files = t.files, let first = files.first {
            if files.count == 1 {
                HStack(spacing: 14) {
                    addButton(first.path)
                    MarkLine(mark: .here, size: 12)
                }
            } else {
                // Two versions of a film are two films to the queue, so which one is his to say.
                Text("\(files.count) versions on the NAS. Choose the one to filter.")
                    .font(.system(size: 11)).foregroundStyle(DS.steelDim)
                ForEach(files) { f in
                    HStack(spacing: 12) {
                        addButton(f.path)
                        Text(f.name ?? "").font(.system(size: 11)).foregroundStyle(DS.steel)
                            .lineLimit(1).truncationMode(.middle).help(f.name ?? "")
                        Text(f.sizeLabel).font(.system(size: 11)).foregroundStyle(DS.steelDim).fixedSize()
                    }
                }
            }
        } else {
            unread
        }
    }

    private func addButton(_ path: String?) -> some View {
        Button("Choose filters") {
            guard let path, !busy else { return }
            busy = true
            refused = nil
            Task {
                let why = await catalog.add(path)
                busy = false
                refused = why.map { "Not added: \($0)." }
            }
        }
        .buttonStyle(SteelButtonStyle(lit: true))
        .font(.system(size: 13, weight: .semibold))
        .help("Adds it to your films, where its filters and Start are")
    }

    private func counts(_ c: TitleCountsDTO) -> some View {
        Card(title: "What VidAngel can filter") {
            HStack(alignment: .top, spacing: 0) {
                ForEach(Self.tally(c), id: \.0) { name, value in
                    VStack(alignment: .leading, spacing: 3) {
                        Text(value).font(.system(size: 18, weight: .semibold)).monospacedDigit().foregroundStyle(DS.steelBright)
                        Text(name).font(.system(size: 11)).foregroundStyle(DS.steelDim)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
        }
    }

    /// VidAngel's five numbers under its own names for them.
    static func tally(_ c: TitleCountsDTO) -> [(String, String)] {
        func n(_ v: Double?) -> String { v.map { String(Int($0.rounded())) } ?? "0" }
        func m(_ v: Double?) -> String {
            let s = Int(((v ?? 0) * 60).rounded())
            return s >= 60 ? "\(s / 60) min" + (s % 60 > 0 ? " \(s % 60) s" : "") : "\(s) s"
        }
        return [("F-words", n(c.f_words)), ("Profanity", n(c.profanity)), ("Blasphemy", n(c.blasphemy)),
                ("Sex/Nudity", m(c.sex_nudity_minutes)), ("Violence", m(c.extreme_violence_minutes))]
    }

    private func episodes(_ seasons: [TitleSeasonDTO]) -> some View {
        let ready = seasons.firstIndex { ($0.episodes ?? []).contains { ["here", "queued"].contains($0.status ?? "") } }
        let at = min(season ?? ready ?? 0, seasons.count - 1)
        return VStack(alignment: .leading, spacing: 10) {
            if seasons.count > 1 {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 6) {
                        ForEach(seasons.indices, id: \.self) { i in
                            Button(seasons[i].title ?? "Season \(i + 1)") { season = i }
                                .buttonStyle(SteelButtonStyle(lit: i == at)).font(.system(size: 11, weight: .medium))
                        }
                    }
                }
            }
            LazyVStack(spacing: 0) {
                ForEach(Array((seasons[at].episodes ?? []).enumerated()), id: \.offset) { i, e in
                    if i > 0 { DS.line.frame(height: 1) }
                    HStack(alignment: .top, spacing: 14) {
                        Text("\(e.number ?? 0)").font(.system(size: 13, weight: .semibold)).monospacedDigit()
                            .foregroundStyle(DS.steelDim).frame(width: 24, alignment: .trailing)
                        VStack(alignment: .leading, spacing: 3) {
                            Text(e.title ?? "").font(.system(size: 12, weight: .semibold)).foregroundStyle(DS.steelBright)
                            if let d = e.description, !d.isEmpty {
                                Text(d).font(.system(size: 11)).foregroundStyle(DS.steelDim).lineLimit(2)
                            }
                        }
                        Spacer(minLength: 12)
                        switch TitleMark(e.status) {
                        case .here:   addButton(e.path)
                        case .queued: Button("Open") { catalog.show(e.path) }.buttonStyle(SteelButtonStyle(lit: false))
                        case let m:   MarkLine(mark: m, size: 11).padding(.top, 1)
                        }
                    }
                    .padding(.horizontal, 14).padding(.vertical, 11)
                }
            }
            .panel(DS.radiusCard)
        }
    }
}

/// The engine's reason as a sentence on a page.
func sentence(_ why: String) -> String {
    guard let first = why.first else { return "" }
    return first.uppercased() + why.dropFirst() + (why.hasSuffix(".") ? "" : ".")
}

// MARK: - the pages on top of the films

/// Everything the sidebar and a title lead to. The films stay underneath, with whatever switches
/// were moved on the open one, and each page keeps its place under the one opened from it.
struct MainPane: View {
    @ObservedObject var store: AppStore
    @ObservedObject var catalog: Catalog

    var body: some View {
        ZStack {
            FilmDetail(store: store, browse: { catalog.open(.rows(nil)) })
                .modifier(OnTop(yes: catalog.stack.isEmpty))
            ForEach(Array(catalog.stack.enumerated()), id: \.element.slot) { i, place in
                page(place)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .background(DS.bg)
                    .modifier(OnTop(yes: i == catalog.stack.count - 1))
            }
        }
    }

    @ViewBuilder private func page(_ p: Place) -> some View {
        switch p {
        case .films:           EmptyView()
        case .rows(let kind):  RowsPage(catalog: catalog, kind: kind)
        case .search:          TitlesPage(catalog: catalog, of: nil)
        case .list(let of):    TitlesPage(catalog: catalog, of: of)
        case .title(let ref):  TitlePage(catalog: catalog, ref: ref)
        case .web:             VidAngelPage(catalog: catalog, session: catalog.web)
        }
    }
}

private struct OnTop: ViewModifier {
    let yes: Bool
    func body(content: Content) -> some View {
        content.opacity(yes ? 1 : 0).allowsHitTesting(yes).disabled(!yes).accessibilityHidden(!yes)
    }
}

/// VidAngel's pages, down the left above the films.
struct CatalogNav: View {
    @ObservedObject var catalog: Catalog

    static let entries: [(String, String, Place)] = [
        ("Browse", "square.grid.2x2", .rows(nil)), ("Movies", "film", .rows("movie")),
        ("TV shows", "tv", .rows("show")), ("Search", "magnifyingglass", .search),
        ("Watchlist", "bookmark", .web("/watchlist")), ("History", "clock", .web("/history")),
        ("Requests", "tray", .web("/requests")), ("Account", "person.crop.circle", .web("/account"))]

    var body: some View {
        VStack(alignment: .leading, spacing: 1) {
            Text("VIDANGEL").font(.system(size: 11, weight: .semibold)).tracking(0.8)
                .foregroundStyle(DS.steelDim).padding(.horizontal, 8).padding(.bottom, 7)
            ForEach(Self.entries, id: \.0) { name, glyph, place in
                let on = catalog.root == place
                Button { catalog.open(place) } label: {
                    HStack(spacing: 10) {
                        Image(systemName: glyph).font(.system(size: 12, weight: .medium)).frame(width: 18)
                        Text(name).font(.system(size: 12, weight: on ? .semibold : .medium))
                        Spacer(minLength: 0)
                    }
                    .foregroundStyle(on ? DS.steelBright : DS.steel)
                    .padding(.horizontal, 8).padding(.vertical, 6)
                    .background(RoundedRectangle(cornerRadius: DS.radiusControl, style: .continuous)
                        .fill(on ? DS.bg4 : Color.clear))
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
            }
        }
        .padding(.horizontal, 8).padding(.top, 14).padding(.bottom, 12)
        .overlay(alignment: .bottom) { DS.line.frame(height: 1) }
    }
}
