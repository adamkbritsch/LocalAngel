import SwiftUI

// THE FILM'S PAGE IS VIDANGEL'S TITLE PAGE (user-dictated 2026-12-27): "the experience of
// expurgate should mirror the experience in vidangel, except when you 'start' the movie in
// expurgate, you're starting processing instead of the movie."
//
// So a film opens on what it is (poster, title, year, rating, length, description) and one lit
// button, Start. Under it are the filters, laid out the way VidAngel lays them out: three shelves
// (Language, Sex & Nudity, Violence; a fourth, Other, under Violence for a film with a drug or a
// medical scene), each with a switch for the whole shelf; on a shelf, one
// switch per kind of thing ("fuck, 31 times"; "Graphic Violence, 18 scenes"); and a kind opens to
// every single entry with its own switch. Nothing is asked about HOW a filtered thing is treated,
// because that is not a preference: a word is silenced where it is said, and a scene is a black
// screen for its length (a sex scene always muted, PG-13-level violence never; anything else
// keeps its sound while someone speaks: engine/dialogue.py).
//
// Start saves the switches as they stand and switches the pipeline on, in one press
// (engine: start_film). From then on the page shows the work instead of the button, until the
// filtered edition is written.
//
// What this page replaced, the same day: a per-moment review list with covered stills, a player,
// bulk select and a transcript tab. None of it is VidAngel's experience, and the player was a
// debugger ("get rid of the player, it's basically a debugger").

/// The switches as they stand: one action per kind, plus the single entries set against their
/// kind. A value, so "has anything changed since it was saved" is one comparison.
struct FilterPicks: Equatable {
    var kinds: [String: String] = [:]
    var singles: [String: String] = [:]

    init() {}

    /// As the engine has them: each kind's setting, and each entry that differs from its kind.
    init(groups: [PlanGroupDTO]) {
        for g in groups {
            guard let k = g.key else { continue }
            let c = g.choice ?? g.default ?? "keep"
            kinds[k] = c
            for t in g.tags ?? [] where (t.choice ?? c) != c { singles[t.id] = t.choice ?? c }
        }
    }

    func kind(_ g: PlanGroupDTO) -> String { kinds[g.key ?? ""] ?? g.choice ?? g.default ?? "keep" }
    func entry(_ t: PlanTagDTO, in g: PlanGroupDTO) -> String { singles[t.id] ?? kind(g) }
    func isOn(_ t: PlanTagDTO, in g: PlanGroupDTO) -> Bool { entry(t, in: g) != "keep" }

    /// How many entries a kind has. From the entries themselves; `count` is for an engine that
    /// sends none.
    func total(_ g: PlanGroupDTO) -> Int { max((g.tags ?? []).count, g.count ?? 0) }

    func onCount(_ g: PlanGroupDTO) -> Int {
        let tags = g.tags ?? []
        if tags.isEmpty { return kind(g) != "keep" ? (g.count ?? 0) : 0 }
        return tags.filter { isOn($0, in: g) }.count
    }

    /// A kind's own switch sets every entry under it, as VidAngel's does.
    mutating func set(_ g: PlanGroupDTO, on: Bool) {
        guard let k = g.key else { return }
        kinds[k] = on ? g.onAction : "keep"
        for t in g.tags ?? [] { singles[t.id] = nil }
    }

    mutating func set(_ t: PlanTagDTO, in g: PlanGroupDTO, on: Bool) {
        let want = on ? g.onAction : "keep"
        singles[t.id] = (want == kind(g)) ? nil : want
        // Every entry now says the same thing: that is the kind's switch, not N exceptions to it.
        let tags = g.tags ?? []
        guard let k = g.key, let first = tags.first else { return }
        let a = entry(first, in: g)
        if tags.allSatisfy({ entry($0, in: g) == a }) {
            kinds[k] = a
            for x in tags { singles[x.id] = nil }
        }
    }
}

struct FilmPage: View {
    @ObservedObject var store: AppStore
    let film: FilmDTO
    /// The filters as already fetched, for the off-screen draw in every build (macapp/smoke):
    /// with one the page asks nobody. The app never passes it.
    var seed: PlanViewDTO? = nil
    /// For that same draw alone: a finished film's page with its level menu already moved.
    var seedAgain: String? = nil

    @State private var view: PlanViewDTO?
    /// ANOTHER EDITION of a finished film: the level its menu has been moved to, nil while it
    /// stands where the finished edition was made. Local until Start, like the switches.
    @State private var again: String?
    @State private var loading = true
    @State private var picks = FilterPicks()
    /// What the engine holds, to tell whether a switch has been moved since.
    @State private var saved = FilterPicks()
    @State private var opened: Set<String> = []
    /// nil = follow the film: open while the filters are the next thing to do, folded once the
    /// work has started.
    @State private var unfolded: Bool?
    @State private var busy = false
    @State private var refused: String?

    static let shelves = ["Language", "Sex & Nudity", "Violence"]
    /// What VidAngel offers that is none of the three (Drugs & Alcohol, Medical & Body
    /// Process: the engine's plan.OTHER_SECTION). Drawn only for a film that has such a
    /// filter, under the Violence shelf, which is nearly always the short one.
    static let otherShelf = "Other"

    private var groups: [PlanGroupDTO] { view?.groups ?? [] }
    private var current: Bool { store.isCurrent(film) }
    private var phase: FilmPhase {
        let p = FilmPhase.of(film, current: current, armed: store.isArmed)
        guard let v = view else { return p }
        // The page asked for the filters itself, and its answer is newer than the row's.
        if p == .checking, v.matched == true { return .ready }
        // No filters on the page: no Start either, whatever was saved before. It would send an
        // empty set of switches over the ones the film was started with. NO ANSWER IS NOT "NO":
        // a VidAngel that could not be reached is still being asked (2026-12-28).
        if p == .ready, !loading, v.matched != true {
            return v.unreachable == true ? .checking : .unavailable
        }
        return p
    }

    /// The switches can still be moved: not while the film is being worked on, and not once its
    /// render has started (the engine refuses then). A FINISHED film's can (2026-12-28): on
    /// VidAngel a title's filters are changed and the film played again as often as you like,
    /// and here a second level of the same film took Remove, add and Start again. Moved, they
    /// are another edition (`another`); the engine puts the finished one's record away.
    private var editable: Bool {
        guard !current, view?.matched == true else { return false }
        return ["unscanned", "pass1_queued", "awaiting_review", "ready_for_pass_2", "failed", "done", ""]
            .contains(film.state ?? "")
    }
    private var dirty: Bool { picks != saved }
    /// A finished film whose switches or level no longer say what its edition was made with.
    /// Only then is there anything to start: the same edition again is the file it already has.
    private var another: Bool {
        phase == .done && editable && (dirty || (again != nil && again != film.tier))
    }
    /// The level menu is on the page: before the first Start, and again once a film is finished.
    private var levelOffered: Bool { editable && (film.plan == nil || phase == .done) }
    private var hasProgress: Bool {
        (film.pipeline?.steps ?? []).contains { ($0.pass ?? 0) > 0 && ["done", "running"].contains($0.status ?? "") }
    }
    private var hasSteps: Bool {
        (film.pipeline?.steps ?? []).contains { ($0.pass ?? 0) > 0 }
    }
    private var filtersOpen: Bool { unfolded ?? (phase == .ready || phase == .failed) }

    private var totalFilters: Int { groups.reduce(0) { $0 + picks.total($1) } }
    private var filtersOn: Int { groups.reduce(0) { $0 + picks.onCount($1) } }

    var body: some View {
        VStack(spacing: 16) {
            hero
            // The steps, once there is work to show: before Start the page is the title and its
            // filters and nothing else.
            if hasSteps, phase != .ready || hasProgress, phase != .checking, phase != .unavailable {
                PipelineTimeline(film: film, current: current)
            }
            if view?.matched == true { filters }
        }
        // The tier is where the switches start, so a tier change asks again; so does the lookup
        // finishing, which is when the engine first has an answer for this title.
        .task(id: "\(film.key)|\(film.tier ?? "")|\(film.decide ?? "")") {
            await load()
            // ASKED AGAIN BY ITSELF while there is nothing to show: the engine did not answer,
            // or VidAngel did not. It used to say so once and stay that way.
            while seed == nil, view == nil || view?.unreachable == true, !Task.isCancelled {
                try? await Task.sleep(nanoseconds: view == nil ? 4_000_000_000 : 20_000_000_000)
                if !Task.isCancelled { await load() }
            }
        }
        // THE ENGINE CAME BACK (a restart, a dropped link): its list may not be the one on the
        // page any more. Switches moved and not yet started are kept (load).
        .onChange(of: store.reachable) { _, up in
            if up { Task { await load() } }
        }
    }

    // MARK: - the title

    private var hero: some View {
        HStack(alignment: .top, spacing: 20) {
            poster
            VStack(alignment: .leading, spacing: 10) {
                HStack(alignment: .firstTextBaseline, spacing: 12) {
                    Text(view?.work?.title ?? film.shortTitle)
                        .font(.system(size: 28, weight: .bold)).foregroundStyle(DS.text)
                        .lineLimit(2).help(film.display)
                    // Remove is on the film's row in the sidebar (Pipeline.swift, user-dictated
                    // 2026-12-27), not here.
                    Spacer(minLength: 8)
                }
                HStack(spacing: 8) {
                    if !facts.isEmpty {
                        Text(facts).font(.system(size: 12, weight: .medium)).foregroundStyle(DS.steel)
                    }
                    if let dv = film.dv_profile { Pill(systemImage: "sparkles.tv", text: "DV \(dv)") }
                }
                if let d = view?.work?.description, !d.isEmpty {
                    Text(d).font(.system(size: 12)).foregroundStyle(DS.steel)
                        .lineSpacing(2).lineLimit(5)
                        .fixedSize(horizontal: false, vertical: true)
                        .frame(maxWidth: 620, alignment: .leading)
                }
                Spacer(minLength: 6)
                action
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .padding(20)
        .frame(maxWidth: .infinity, minHeight: 250, alignment: .topLeading)
        .background {
            ZStack {
                DS.bg2
                // VidAngel's own backdrop for the title, held well back: flat dimming, no ramp.
                if let url = url(view?.work?.backdrop_url) {
                    AsyncImage(url: url) { img in
                        img.resizable().scaledToFill()
                    } placeholder: { Color.clear }
                    .frame(minWidth: 0, maxWidth: .infinity, minHeight: 0, maxHeight: .infinity)
                    .clipped()
                    .opacity(0.22)
                }
            }
        }
        .clipped()
        .overlay(Rectangle().strokeBorder(DS.line, lineWidth: 1).allowsHitTesting(false))
    }

    private var poster: some View {
        ZStack {
            Rectangle().fill(DS.bg3)
            if let url = url(view?.work?.poster_url) {
                AsyncImage(url: url) { img in
                    img.resizable().scaledToFill()
                } placeholder: {
                    Image(systemName: "film").font(.system(size: 22)).foregroundStyle(DS.steelDim)
                }
            } else {
                Image(systemName: "film").font(.system(size: 22)).foregroundStyle(DS.steelDim)
            }
        }
        .frame(width: 140, height: 210)
        .clipped()
        .overlay(Rectangle().strokeBorder(DS.line, lineWidth: 1))
    }

    /// Year, rating and length on one line, from VidAngel's record; the file's own length when
    /// VidAngel gave none.
    private var facts: String {
        var bits: [String] = []
        // Without VidAngel's own title the heading is the folder's name, which has the year in it.
        if let y = view?.work?.year ?? view?.year,
           view?.work?.title != nil || !film.shortTitle.contains(String(y)) { bits.append(String(y)) }
        if let r = view?.work?.rating, !r.isEmpty { bits.append(r) }
        if let s = view?.work?.runtime ?? film.duration_s, s > 0 { bits.append(Self.length(s)) }
        return bits.joined(separator: "   ")
    }

    private func url(_ s: String?) -> URL? {
        guard let s, s.hasPrefix("https://") else { return nil }
        return URL(string: s)
    }

    // MARK: - Start, and what takes its place

    @ViewBuilder private var action: some View {
        VStack(alignment: .leading, spacing: 8) {
            switch phase {
            case .checking:
                note(film.unreached == true || view?.unreachable == true
                     ? "VidAngel could not be reached. It is asked again by itself."
                     : "Looking this title up on VidAngel.", spinner: true)
            case .unavailable:
                // The engine's own account of the lookup is a line of matching arithmetic: it is
                // there on hover for whoever wants it, and not what the page says.
                note("VidAngel has no filters for this title, so there is nothing to filter it with.")
                    .help(view?.reason ?? "")
            case .ready:
                if loading {
                    note("Getting this film's filters.", spinner: true)
                } else if view == nil {
                    note("The engine could not be asked for this film's filters. Asking again.",
                         spinner: true)
                } else {
                    HStack(spacing: 14) {
                        startButton(hasProgress ? "Continue" : "Start")
                        Text(outcome).font(.system(size: 11)).foregroundStyle(DS.steelDim)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
            case .queued:
                HStack(spacing: 14) {
                    if dirty, editable { startButton("Apply filters") }
                    note(dirty && editable
                         ? "In line. The switches below have changed since it was started."
                         : "In line. It starts when the pipeline reaches it.")
                }
            case .working, .waiting:
                progress
            case .failed:
                let failure = FilmFailure.words(film.pipeline?.error?.message ?? film.note ?? film.state_detail)
                // The gate's own reading is in the Progress card under this (its banner and the
                // failed step), which a refused edition always has: said once, there.
                Text(failure.said)
                    .font(.system(size: 12, weight: .medium)).foregroundStyle(DS.fault)
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
                    .help(failure.detail ?? "")
                if view?.matched == true {
                    startButton("Start again")
                } else if view == nil || view?.unreachable == true {
                    note("Getting this film's filters.", spinner: true)
                }
            case .done:
                let made = FilmMade.words(film.state_detail)
                HStack(spacing: 8) {
                    Image(systemName: "checkmark.circle.fill").font(.system(size: 13))
                    Text(made.said).font(.system(size: 12, weight: .medium))
                }
                .foregroundStyle(DS.steelBright)
                // The name it has on the NAS, for finding it there.
                if let file = made.file {
                    Text(file).font(.system(size: 11)).foregroundStyle(DS.steelDim)
                        .textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
                }
                if another {
                    HStack(spacing: 14) {
                        startButton("Start another edition")
                        Text(outcome).font(.system(size: 11)).foregroundStyle(DS.steelDim)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
            if let refused {
                Text(refused).font(.system(size: 11)).foregroundStyle(DS.fault)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private func startButton(_ title: String) -> some View {
        Button { start() } label: {
            HStack(spacing: 8) {
                Image(systemName: "play.fill").font(.system(size: 11, weight: .bold))
                Text(busy ? "Starting" : title).font(.system(size: 14, weight: .semibold))
            }
            .padding(.horizontal, 10).padding(.vertical, 3)
        }
        .buttonStyle(SteelButtonStyle(lit: true))
        .help("Make the filtered edition with the switches as they are. Nothing is played: this starts the processing.")
    }

    private func note(_ text: String, spinner: Bool = false) -> some View {
        HStack(spacing: 8) {
            if spinner { ProgressView().controlSize(.small).tint(DS.steelDim) }
            Text(text).font(.system(size: 12)).foregroundStyle(DS.steel)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    /// The step it is on, in place of the button: its name, how far, and how long is left.
    @ViewBuilder private var progress: some View {
        let step = film.pipeline?.running
        VStack(alignment: .leading, spacing: 7) {
            HStack(spacing: 10) {
                if phase == .waiting {
                    Image(systemName: "hourglass").font(.system(size: 11, weight: .semibold))
                        .foregroundStyle(DS.steel)
                } else {
                    PulseDot(color: DS.steelBright)
                }
                Text(step?.title ?? "Starting").font(.system(size: 14, weight: .semibold))
                    .foregroundStyle(DS.steelBright)
                if let f = step?.fraction {
                    Text("\(Int((f * 100).rounded()))%").font(.system(size: 12)).monospacedDigit()
                        .foregroundStyle(DS.steel)
                }
                if phase == .working, let eta = step?.eta_seconds {
                    Text("about \(Fmt.duration(eta)) left").font(.system(size: 11)).monospacedDigit()
                        .foregroundStyle(DS.steelDim)
                }
            }
            if let f = step?.fraction {
                SteelBar(completed: f, live: f).frame(maxWidth: 520)
            }
            if phase == .waiting, let w = film.pipeline?.waiting {
                TimelineView(.periodic(from: .now, by: 1)) { tl in
                    Text("Waiting \(Fmt.duration(Fmt.since(w.since, now: tl.date))): \(w.reason ?? "")")
                        .font(.system(size: 11)).monospacedDigit().foregroundStyle(DS.steel)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
    }

    /// What the edition will be with the switches as they stand, before any of it is made.
    private var outcome: String {
        var spans: [(Double, Double)] = []
        var muted = 0
        var sounds = 0
        for g in groups {
            if g.kind == "scene" {
                for t in g.tags ?? [] where picks.isOn(t, in: g) {
                    let a = t.start ?? 0
                    spans.append((a, a + Self.slotLength(t)))
                }
            } else if g.kind == "sound" {
                // Where VidAngel takes the sound and leaves the picture: a mute, but not a word.
                sounds += picks.onCount(g)
            } else {
                muted += picks.onCount(g)
            }
        }
        // Scenes under different headings overlap (a sex scene is also nudity): the screen is
        // black once for the stretch, so the lengths are merged before they are added up.
        // Pulp Fiction at its PG defaults: 40m 24s summed, 33m 42s merged (2026-12-27).
        var black = 0.0
        var end = -Double.infinity
        for (a, b) in spans.sorted(by: { $0.0 < $1.0 }) {
            if a > end { black += b - a; end = b }
            else if b > end { black += b - end; end = b }
        }
        var parts: [String] = []
        if black > 0 { parts.append("black screen for up to \(Fmt.duration(black))") }
        if muted > 0 { parts.append("\(muted) word\(muted == 1 ? "" : "s") muted") }
        if sounds > 0 { parts.append("\(sounds) other sound\(sounds == 1 ? "" : "s") muted") }
        if parts.isEmpty { return "Every filter is off: the edition would be the film as it is." }
        let line = parts.joined(separator: ", ")
        let said = line.prefix(1).uppercased() + line.dropFirst() + "."
        if black == 0 { return said + " The picture is untouched." }
        if muted == 0 && sounds == 0 { return said + " No word is muted." }
        return said
    }

    // MARK: - the filters

    /// The level a started film is being made at, in the Filters header where the level menu
    /// stood before Start. Seen 2026-12-28 on a real page of a running film: once Start is
    /// pressed the menu goes (it would move no switch) and nothing on the page said whether
    /// the edition being made was the G, the PG or the PG-13 one. Words, not a control.
    private var startedFrom: String {
        if levelOffered { return "" }
        guard let tier = view?.tier ?? film.tier, !tier.isEmpty else { return "" }
        return "Started from \(tier) \u{00B7} "
    }

    private var filters: some View {
        Card(title: "Filters", systemImage: "slider.horizontal.3",
             hint: startedFrom + "\(filtersOn) of \(totalFilters) on",
             accessory: AnyView(HStack(spacing: 12) {
                // Where the switches start. Offered before the first Start, and again on a
                // finished film (another edition). In between the switches themselves are the
                // record, and a tier change would not move them.
                if levelOffered {
                    Menu {
                        ForEach(["G", "PG", "PG-13"], id: \.self) { t in
                            Button(t) {
                                Task {
                                    // Before the first Start the level is the engine's at once;
                                    // on a finished film it is the page's until Start.
                                    if phase == .done { await level(t) } else { await store.setTier(film, t) }
                                }
                            }
                        }
                    } label: {
                        Text("Starting from \(again ?? view?.tier ?? film.tier ?? "PG")")
                            .font(.system(size: 11, weight: .medium))
                    }
                    .menuStyle(.borderlessButton).fixedSize()
                    .help(TierGuide.blurb(again ?? view?.tier ?? film.tier ?? "PG"))
                }
                if phase != .ready {
                    Button { unfolded = !filtersOpen } label: {
                        HStack(spacing: 4) {
                            Image(systemName: filtersOpen ? "chevron.up" : "chevron.down")
                                .font(.system(size: 9, weight: .semibold))
                            Text(filtersOpen ? "hide" : "show").font(.system(size: 11, weight: .medium))
                        }
                        .foregroundStyle(DS.steelDim).contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                }
             })) {
            if filtersOpen {
                HStack(alignment: .top, spacing: 12) {
                    ForEach(Self.shelves, id: \.self) { name in
                        if name == Self.shelves.last, hasOther {
                            VStack(spacing: 12) { shelf(name); shelf(Self.otherShelf) }
                        } else {
                            shelf(name)
                        }
                    }
                }
            }
        }
    }

    private var hasOther: Bool { groups.contains { ($0.section ?? "") == Self.otherShelf } }

    private func shelf(_ name: String) -> some View {
        let rows = groups.filter { ($0.section ?? "") == name }
        let total = rows.reduce(0) { $0 + picks.total($1) }
        let on = rows.reduce(0) { $0 + picks.onCount($1) }
        return VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 8) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(name).font(.system(size: 14, weight: .semibold))
                        .foregroundStyle(on > 0 ? DS.steelBright : DS.steel)
                    Text(rows.isEmpty ? "nothing marked in this film" : "\(on) of \(total) on")
                        .font(.system(size: 10)).monospacedDigit().foregroundStyle(DS.steelDim)
                }
                Spacer(minLength: 6)
                if editable, !rows.isEmpty {
                    SteelSwitch(isOn: on > 0, label: name) { v in
                        for g in rows { picks.set(g, on: v) }
                    }
                }
            }
            if !rows.isEmpty { DS.line.frame(height: 1) }
            ForEach(blocks(rows), id: \.root) { block in
                VStack(alignment: .leading, spacing: 6) {
                    if let h = block.heading {
                        Text(h.uppercased()).font(.system(size: 9, weight: .semibold)).tracking(0.8)
                            .foregroundStyle(DS.steelDim)
                    }
                    ForEach(block.rows) { g in row(g, label: label(g, alone: block.heading == nil)) }
                }
            }
        }
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .topLeading)
        .panel(DS.radiusCard, inset: true)
    }

    private struct Block {
        let root: String
        let heading: String?
        let rows: [PlanGroupDTO]
    }

    /// A shelf's filters under VidAngel's own headings (Profanity, Blasphemy), in the order the
    /// engine sent them. A heading with one filter that IS the heading (Graphic Violence) is
    /// drawn as that one row, without repeating its name above it.
    private func blocks(_ rows: [PlanGroupDTO]) -> [Block] {
        var order: [String] = []
        var by: [String: [PlanGroupDTO]] = [:]
        for g in rows {
            let r = g.root ?? g.title ?? ""
            if by[r] == nil { order.append(r) }
            by[r, default: []].append(g)
        }
        return order.map { r in
            let list = by[r] ?? []
            let lone = list.count == 1
                && [r, "\(r), other words"].contains(list[0].title ?? "")
            return Block(root: r, heading: lone ? nil : r, rows: list)
        }
    }

    private func label(_ g: PlanGroupDTO, alone: Bool) -> String {
        let title = g.title ?? g.key ?? ""
        let root = g.root ?? ""
        if root.isEmpty || alone {
            return title == "\(root), other words" ? root : title
        }
        // Under its heading a row says only what sets it apart: "other words", "sound only",
        // "black screen", "crude gesture"; and the heading's own scenes are "scenes" once
        // they share it.
        if title == root { return g.kind == "scene" ? "scenes" : title }
        if title.hasPrefix("\(root), ") { return String(title.dropFirst(root.count + 2)) }
        return title
    }

    private func row(_ g: PlanGroupDTO, label: String) -> some View {
        let key = g.key ?? label
        let total = picks.total(g)
        let on = picks.onCount(g)
        let isOpen = opened.contains(key)
        let hasEntries = !(g.tags ?? []).isEmpty
        return VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 8) {
                Button {
                    if isOpen { opened.remove(key) } else { opened.insert(key) }
                } label: {
                    HStack(alignment: .top, spacing: 6) {
                        if hasEntries {
                            Image(systemName: isOpen ? "chevron.down" : "chevron.right")
                                .font(.system(size: 9, weight: .semibold)).foregroundStyle(DS.steelDim)
                                .frame(width: 10, height: 15)
                        }
                        VStack(alignment: .leading, spacing: 1) {
                            Text(label).font(.system(size: 12, weight: .medium))
                                .foregroundStyle(on > 0 ? DS.steelBright : DS.steelDim)
                                .lineLimit(1)
                            Text(amount(g, on: on, total: total))
                                .font(.system(size: 10)).monospacedDigit().foregroundStyle(DS.steelDim)
                        }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .help(hasEntries ? "Show every one, each with its own switch" : "")
                if editable {
                    SteelSwitch(isOn: on > 0, label: label) { v in picks.set(g, on: v) }
                } else {
                    // Plain words where the switch can no longer be moved (house rule: an inert
                    // control is hidden, not dimmed).
                    Text(on == 0 ? "off" : (on == total ? "on" : "\(on) on"))
                        .font(.system(size: 11, weight: .medium))
                        .foregroundStyle(on > 0 ? DS.steelBright : DS.steelDim)
                }
            }
            if isOpen, hasEntries { entries(g) }
        }
    }

    /// Every single entry of a kind. VidAngel gives a description beside each; its free listing
    /// carries only the time, so the time is what is shown.
    private func entries(_ g: PlanGroupDTO) -> some View {
        let scene = g.kind == "scene"
        let cols = scene ? [GridItem(.flexible())]
                         : [GridItem(.flexible(), spacing: 10), GridItem(.flexible())]
        return LazyVGrid(columns: cols, alignment: .leading, spacing: 5) {
            ForEach(g.tags ?? []) { t in
                let on = picks.isOn(t, in: g)
                HStack(spacing: 6) {
                    Text(scene ? "\(Self.clock(t.start ?? 0)) to \(Self.clock((t.end ?? t.start ?? 0) + 6))"
                               : Self.clock(t.start ?? 0))
                        .font(.system(size: 11)).monospacedDigit()
                        .foregroundStyle(on ? DS.steel : DS.steelDim)
                    Spacer(minLength: 2)
                    if editable {
                        SteelSwitch(isOn: on, label: Self.clock(t.start ?? 0)) { v in
                            picks.set(t, in: g, on: v)
                        }
                        .scaleEffect(0.8)
                    } else {
                        Text(on ? "on" : "off").font(.system(size: 10))
                            .foregroundStyle(on ? DS.steel : DS.steelDim)
                    }
                }
            }
        }
        .padding(.leading, 16)
        .padding(.bottom, 2)
    }

    private func amount(_ g: PlanGroupDTO, on: Int, total: Int) -> String {
        let partial = on > 0 && on < total
        if g.kind == "scene" {
            let noun = "scene\(total == 1 ? "" : "s")"
            if partial { return "\(on) of \(total) \(noun)" }
            return "\(total) \(noun), \(Fmt.duration(g.seconds ?? 0))"
        }
        if partial { return "\(on) of \(total) times" }
        return "\(total) time\(total == 1 ? "" : "s")"
    }

    // MARK: - asking and starting

    private func load() async {
        guard let path = film.remote_path else {
            loading = false
            return
        }
        loading = view == nil
        let got: PlanViewDTO?
        if let seed { got = seed } else { got = await store.loadChoices(path: path) }
        guard !Task.isCancelled else { return }
        loading = false
        // Nobody answered: what is on the page stays there, switches and all.
        guard let got else { return }
        // SWITCHES MOVED AND NOT STARTED ARE KEPT when the page asks again (the lookup's answer
        // reached the queue, the engine came back). Only another level starts them over.
        let moved = view?.matched == true && got.matched == true && (dirty || again != nil)
            && got.tier == view?.tier
        view = got
        saved = FilterPicks(groups: got.groups ?? [])
        if moved { return }
        picks = saved
        again = seed != nil ? seedAgain : nil
        // A kind with entries switched against it opens by itself: "2 of 3" with the odd one
        // out of sight would be a setting nobody can see.
        opened = Set((got.groups ?? []).compactMap { g in
            let on = picks.onCount(g)
            return (on > 0 && on < picks.total(g)) ? g.key : nil
        })
    }

    /// A finished film's level menu was moved: show where THAT level starts every switch
    /// (the engine is asked, and changes nothing). `saved` stays what the finished edition was
    /// made with, so the page knows these switches are another edition. The filters open,
    /// because a menu that moved switches nobody can see would be a setting out of sight.
    private func level(_ tier: String) async {
        guard let path = film.remote_path, seed == nil else { return }
        guard let got = await store.loadChoices(path: path, tier: tier), got.matched == true else {
            refused = "The engine could not be asked where \(tier) starts the switches."
            return
        }
        refused = nil
        // Only the switches are taken: the title's facts and the finished edition's own level
        // stay as they were fetched.
        view?.groups = got.groups
        picks = FilterPicks(groups: got.groups ?? [])
        again = tier
        opened = []
        unfolded = true
    }

    private func start() {
        guard let path = film.remote_path, !busy else { return }
        // EVERY kind is sent, not only the ones touched: the saved record is then what was on
        // screen when Start was pressed, and a later change to where a tier starts its switches
        // cannot quietly change a film that was already started.
        var kinds: [String: String] = [:]
        for g in groups { if let k = g.key { kinds[k] = picks.kind(g) } }
        let sent = picks
        busy = true
        refused = nil
        // Another edition of a finished film goes at the level its menu stands on; any other
        // film's level is already the engine's.
        let level = phase == .done ? again : nil
        Task {
            let why = await store.startFilm(path: path, groups: kinds, tags: sent.singles, tier: level)
            busy = false
            refused = why
            if why == nil { saved = sent; again = nil }
        }
    }

    // MARK: - small formats

    /// A place in the film, as VidAngel's player would show it.
    static func clock(_ seconds: Double) -> String {
        let s = max(0, Int(seconds.rounded()))
        if s >= 3600 { return String(format: "%d:%02d:%02d", s / 3600, (s % 3600) / 60, s % 60) }
        return String(format: "%d:%02d", s / 60, s % 60)
    }

    /// A film's length the way a title page gives it: "1 hr 40 min".
    static func length(_ seconds: Double) -> String {
        let m = max(1, Int((seconds / 60).rounded()))
        if m < 60 { return "\(m) min" }
        return m % 60 == 0 ? "\(m / 60) hr" : "\(m / 60) hr \(m % 60) min"
    }

    /// VidAngel marks time in 6-second slots: an entry runs from the start of its first slot to
    /// the end of its last.
    static func slotLength(_ t: PlanTagDTO) -> Double {
        max(0, (t.end ?? t.start ?? 0) - (t.start ?? 0)) + 6
    }
}
