import SwiftUI
import AppKit

// THE LIVE PIPELINE (user-dictated 2026-10-06: "update the app's ui, like completely rethink it, I
// want to see what's happening"). Until this file the app showed a film's coarse state — scan,
// review, ready, render, done — and a one-word header readout. A film downloading at full speed, a
// film parked behind a Plex stream for an hour and a film whose worker had died all read the same:
// "scan". The engine now keeps a record per film (engine/progress.py) of every step, how far it
// has got, how long it took, why it is waiting and what broke, and this is what draws it.
//
// Layout: a sidebar of the films, each row saying in one line what that film is doing; the
// selected film's detail on the right with its step timeline above the review. The timeline folds
// to one line once Pass 1 is behind the film, so the review is what you see when there is review to
// do — and it unfolds by itself whenever the film is working again.

// MARK: - formatting

enum Fmt {
    static func duration(_ s: Double) -> String {
        let t = max(0, Int(s.rounded()))
        if t < 60 { return "\(t)s" }
        if t < 3600 { return "\(t / 60)m \(String(format: "%02d", t % 60))s" }
        return "\(t / 3600)h \(String(format: "%02d", (t / 60) % 60))m"
    }

    /// How much of a step is done, in the step's own unit.
    static func amount(_ done: Double, _ total: Double, unit: String?) -> String {
        switch unit ?? "" {
        case "bytes":
            let gb = 1_000_000_000.0
            if total >= gb { return String(format: "%.1f of %.1f GB", done / gb, total / gb) }
            return String(format: "%.0f of %.0f MB", done / 1_000_000, total / 1_000_000)
        case "":
            return "\(Int(done)) of \(Int(total))"
        default:
            return "\(grouped(done)) of \(grouped(total)) \(unit ?? "")"
        }
    }

    static func grouped(_ v: Double) -> String {
        let f = NumberFormatter()
        f.numberStyle = .decimal
        return f.string(from: NSNumber(value: Int(v))) ?? "\(Int(v))"
    }

    static func since(_ epoch: Double?, now: Date = Date()) -> Double {
        guard let e = epoch else { return 0 }
        return max(0, now.timeIntervalSince1970 - e)
    }

    static func clock(_ epoch: Double?) -> String {
        guard let e = epoch else { return "" }
        let f = DateFormatter()
        f.dateFormat = "HH:mm:ss"
        return f.string(from: Date(timeIntervalSince1970: e))
    }
}

// MARK: - what a film is doing, in one word

enum FilmPhase {
    /// checking: VidAngel is being asked. unavailable: it has no filters for the title.
    /// ready: the filters are there and nothing is running; Start is the next thing.
    /// queued: started, in line behind another film.
    case checking, unavailable, ready, queued, working, waiting, failed, done

    /// SF Symbol for the phase. `working` is drawn as a PulseDot instead, because motion is the one
    /// signal that says "this is moving right now" without any colour.
    var glyph: String {
        switch self {
        case .working:     return "circle.fill"
        case .waiting:     return "hourglass"
        case .failed:      return "exclamationmark.triangle.fill"
        case .checking:    return "magnifyingglass"
        case .unavailable: return "minus.circle"
        case .ready:       return "play.circle"
        case .queued:      return "circle.dashed"
        case .done:        return "checkmark.circle.fill"
        }
    }

    static func of(_ film: FilmDTO, current: Bool, armed: Bool) -> FilmPhase {
        let pipe = film.pipeline
        if film.isFailed || (pipe?.error != nil && !current) { return .failed }
        if current { return pipe?.waiting != nil ? .waiting : .working }
        if (film.state ?? "") == "done" { return .done }
        if film.plan == nil {
            if (film.decide ?? "") == "checking" { return .checking }
            if film.unavailable == true || (film.decide ?? "") == "none" { return .unavailable }
            return .ready
        }
        // Started (its filters are saved): in line while the pipeline is on, and one press of
        // Start away while it is off.
        return armed ? .queued : .ready
    }
}

/// What a failed film's page and row say. Seen 2026-12-28 on the Ally: a finished edition
/// refused by a gate put the gate's whole reading on the page in red ("output rejected: mask
/// QC failed: 1 of 216 probe(s) disagree ... reads Y=70 Cb=511 Cr=512 ..."), four lines of
/// numbers before anybody was told the one thing that matters: the edition was made, it was
/// not uploaded, and Start again makes it again. The reading is kept, under that, for whoever
/// is looking for the fault.
enum FilmFailure {
    static let refusedLead = "output rejected:"

    /// (what happened in plain words, the engine's own account when that is something else).
    static func words(_ message: String?) -> (said: String, detail: String?) {
        // The runner ends a film it set aside with "Activate to try again." Under it the page
        // has Start again, which does it for this film alone.
        let m = (message ?? "").replacingOccurrences(of: "Activate to try again.", with: "")
            .trimmingCharacters(in: .whitespacesAndNewlines)
        guard !m.isEmpty else { return ("It failed.", nil) }
        guard m.hasPrefix(refusedLead) else { return (sentence(m), nil) }
        let rest = m.dropFirst(refusedLead.count).trimmingCharacters(in: .whitespaces)
        return ("The edition was made, but it did not pass its checks and was not uploaded.",
                rest.isEmpty ? nil : rest)
    }

    /// The engine's reasons are written to follow a colon; on the page they stand alone.
    static func sentence(_ s: String) -> String {
        guard let first = s.first else { return s }
        let end = s.last.map { ".!?".contains($0) } ?? true
        return first.uppercased() + s.dropFirst() + (end ? "" : ".")
    }
}

/// What was made, from the engine's own note on a finished film ("rendered <file name>"). The
/// level is read off the file and never off the film's row: the row's level can have been moved
/// since, for another edition, and the page would then name one that does not exist.
enum FilmMade {
    static func words(_ detail: String?) -> (said: String, file: String?) {
        let plain = "The filtered edition is written."
        let lead = "rendered "
        guard let d = detail, d.hasPrefix(lead) else { return (plain, nil) }
        let file = String(d.dropFirst(lead.count)).trimmingCharacters(in: .whitespaces)
        guard !file.isEmpty else { return (plain, nil) }
        for level in ["PG-13", "PG", "G"] where
            file.contains("{edition-Filtered \(level)}") || file.contains("{edition-Filtered \(level) ") {
            return ("The \(level) edition is written.", file)
        }
        return (plain, file)
    }
}

extension AppStore {
    /// Whether the runner is on this film right now.
    func isCurrent(_ film: FilmDTO) -> Bool {
        guard isRunning, let c = automation.current, c.count >= 2 else { return false }
        if let p = film.remote_path { return p == c[1] }
        return (film.source_name ?? "") == URL(fileURLWithPath: c[1]).lastPathComponent
    }

    /// The one line under a film's name in the sidebar.
    func line(for film: FilmDTO) -> String {
        let phase = FilmPhase.of(film, current: isCurrent(film), armed: isArmed)
        let pipe = film.pipeline
        switch phase {
        case .working:
            return (pipe?.summary).flatMap { $0.isEmpty ? nil : $0 } ?? "starting"
        case .waiting:
            let w = pipe?.waiting
            return "Waiting \(Fmt.duration(Fmt.since(w?.since))): \(w?.reason ?? "")"
        case .failed:
            return FilmFailure.words(pipe?.error?.message ?? film.note ?? film.state_detail ?? "failed").said
        case .checking:
            return film.unreached == true ? "VidAngel could not be reached; asking again"
                                          : "looking this title up on VidAngel"
        case .unavailable:
            return "VidAngel has no filters for this title"
        case .ready:
            return film.plan == nil ? "set the filters and press Start" : "stopped; press Start to carry on"
        case .queued:
            return "in line"
        case .done:
            return "filtered edition written"
        }
    }
}

// MARK: - sidebar

struct FilmsSidebar: View {
    @ObservedObject var store: AppStore
    @ObservedObject var catalog: Catalog
    static let width: CGFloat = 260

    var body: some View {
        let films = store.state.queue ?? []
        let cap = store.state.max_queue ?? 5
        VStack(alignment: .leading, spacing: 0) {
            CatalogNav(catalog: catalog)
            HStack(spacing: 8) {
                Text("FILMS").font(.system(size: 11, weight: .semibold)).tracking(0.8)
                    .foregroundStyle(DS.steelDim)
                Text("\(films.count) of \(cap)").font(.system(size: 11)).monospacedDigit()
                    .foregroundStyle(.tertiary)
                Spacer()
                if films.count < cap {
                    Button { store.addingFilm = true } label: {
                        HStack(spacing: 4) {
                            Image(systemName: "plus").font(.system(size: 10, weight: .semibold))
                            Text("add").font(.system(size: 11, weight: .medium))
                        }
                        .foregroundStyle(DS.steel)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .help("Browse the library and queue a film, at most \(cap) at once")
                }
            }
            .padding(.horizontal, 16).padding(.top, 14).padding(.bottom, 10)

            ScrollView {
                VStack(spacing: 2) {
                    ForEach(films, id: \.key) { film in
                        let current = store.isCurrent(film)
                        // REMOVE LIVES ON THE FILM'S ROW (user-dictated 2026-12-27, drawn on a
                        // screenshot: out of the page's header, onto the row in this list).
                        // Hidden while the film is being worked on, not greyed: removing a film
                        // mid-pass orphans the work in flight, and an inert control is hidden by
                        // house rule.
                        let removable = !film.isRunning && !current
                        Button { catalog.open(.films); Task { await store.choose(film) } } label: {
                            FilmRow(film: film, selected: catalog.root == .films && film.key == store.selectedFilm?.key,
                                    current: current,
                                    phase: FilmPhase.of(film, current: current, armed: store.isArmed),
                                    line: store.line(for: film), removable: removable)
                        }
                        .buttonStyle(.plain)
                        // Over the row, not inside its label: a button inside a button's label
                        // never gets the click.
                        .overlay(alignment: .trailing) {
                            if removable {
                                Button { store.confirmingRemoval = film } label: {
                                    Image(systemName: "xmark")
                                        .font(.system(size: 9, weight: .bold))
                                        .foregroundStyle(DS.steel)
                                        .frame(width: FilmRow.removeWidth, height: FilmRow.removeWidth)
                                        .background(RoundedRectangle(cornerRadius: DS.radiusControl,
                                                                     style: .continuous).fill(DS.bg3))
                                        .overlay(RoundedRectangle(cornerRadius: DS.radiusControl,
                                                                  style: .continuous)
                                            .strokeBorder(DS.lineStrong, lineWidth: 1))
                                        .contentShape(Rectangle())
                                }
                                .buttonStyle(.plain)
                                .padding(.trailing, FilmRow.removeInset)
                                .help("Remove \(film.shortTitle) from the queue")
                                .accessibilityLabel("Remove \(film.shortTitle) from the queue")
                            }
                        }
                    }
                }
                .padding(.horizontal, 8).padding(.bottom, 10)
            }
        }
        .frame(width: Self.width)
        .frame(maxHeight: .infinity, alignment: .top)
        .background(DS.bg2)
        .overlay(alignment: .trailing) { DS.line.frame(width: 1) }
        // HERE, with the button that opens it. It used to hang off the review, which the new layout
        // does not draw for an unscanned film — and SwiftUI honours one sheet per view.
        .sheet(isPresented: $store.addingFilm) {
            AddFilmSheet(store: store) { store.addingFilm = false }
        }
    }
}

private struct FilmRow: View {
    let film: FilmDTO
    let selected: Bool
    let current: Bool
    let phase: FilmPhase
    let line: String
    /// The row carries a Remove button over its right edge (FilmsSidebar), so its words stop
    /// short of it.
    var removable: Bool = false
    static let removeWidth: CGFloat = 22
    static let removeInset: CGFloat = 9

    var body: some View {
        HStack(alignment: .top, spacing: 10) {
            Group {
                if phase == .working {
                    PulseDot(color: DS.steelBright)
                } else {
                    Image(systemName: phase.glyph).font(.system(size: 11, weight: .semibold))
                        .foregroundStyle(phase == .failed ? DS.fault
                                         : ([.queued, .unavailable].contains(phase) ? DS.steelDim : DS.steel))
                }
            }
            .frame(width: 14, height: 16)
            VStack(alignment: .leading, spacing: 4) {
                Text(film.shortTitle)
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(selected || current ? DS.steelBright : DS.steel)
                    .lineLimit(2)
                    .multilineTextAlignment(.leading)
                Text(line)
                    .font(.system(size: 10))
                    .foregroundStyle(phase == .failed ? DS.fault : DS.steelDim)
                    .lineLimit(2)
                    .multilineTextAlignment(.leading)
                if current, let step = film.pipeline?.running, let f = step.fraction {
                    SteelBar(completed: f, live: f).padding(.top, 2)
                }
            }
            Spacer(minLength: 0)
        }
        .padding(.leading, 10).padding(.vertical, 9)
        .padding(.trailing, removable ? Self.removeWidth + Self.removeInset + 8 : 10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: DS.radiusControl, style: .continuous)
            .fill(selected ? DS.bg4 : Color.clear))
        .overlay(RoundedRectangle(cornerRadius: DS.radiusControl, style: .continuous)
            .strokeBorder(selected ? DS.lineStrong : Color.clear, lineWidth: 1)
            .allowsHitTesting(false))
        .contentShape(Rectangle())
        .help(film.display)
    }
}

// MARK: - detail

struct FilmDetail: View {
    @ObservedObject var store: AppStore
    /// To VidAngel's titles, from an empty window.
    var browse: () -> Void = {}

    var body: some View {
        if let film = store.selectedFilm {
            ScrollView {
                VStack(spacing: 16) {
                    // .id: the switches are the page's own state, and one film's must never be
                    // drawn over another's.
                    FilmPage(store: store, film: film).id(film.key)
                    RunnerLog(events: store.state.events ?? [])
                }
                .padding(20)
            }
            .defaultScrollAnchor(.top)
        } else if let line = store.linkLine {
            // Nobody has said yet whether there are films: "No films yet" would be a guess.
            VStack(spacing: 10) {
                if store.link == .looking { ProgressView().controlSize(.small).tint(DS.steelDim) }
                Text(line).font(.system(size: 12)).foregroundStyle(DS.steel)
                    .multilineTextAlignment(.center).frame(maxWidth: 420)
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        } else {
            VStack(spacing: 10) {
                Image(systemName: "film.stack").font(.system(size: 28)).foregroundStyle(DS.steelDim)
                Text("No films yet").font(.system(size: 14, weight: .semibold)).foregroundStyle(DS.steel)
                Text("Choose one from VidAngel's titles, or add one from the NAS on the left. It opens on its filters and a Start button.")
                    .font(.system(size: 11)).foregroundStyle(DS.steelDim)
                Button("Browse", action: browse).buttonStyle(SteelButtonStyle(lit: true))
                    .font(.system(size: 12, weight: .semibold)).padding(.top, 4)
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
    }
}

// MARK: - the timeline

private struct StepGroup {
    let title: String
    let steps: [StepDTO]

    var status: String {
        if steps.contains(where: { $0.status == "failed" }) { return "failed" }
        if steps.contains(where: { $0.status == "running" }) { return "running" }
        if !steps.isEmpty, steps.allSatisfy({ $0.status == "done" || $0.status == "skipped" }) { return "done" }
        if steps.contains(where: { $0.status == "done" }) { return "running" }
        return "pending"
    }

    var seconds: Double { steps.reduce(0) { $0 + ($1.seconds ?? 0) } }
}

struct PipelineTimeline: View {
    let film: FilmDTO
    let current: Bool
    /// nil = decide from the film: folded once Pass 1 is behind it and nothing is running.
    @State private var unfolded: Bool?

    /// `unfolded` is for the off-screen drawing alone (macapp/smoke: live-<n>-steps.png), which
    /// has nobody to press "show steps". The page never passes it.
    init(film: FilmDTO, current: Bool, unfolded: Bool? = nil) {
        self.film = film
        self.current = current
        _unfolded = State(initialValue: unfolded)
    }

    // A step this film has no use for is not a row (hide what is inert, user-dictated): on a
    // VidAngel film "Detect nudity" and "Gore and audio checks" only ever said "not needed".
    private var steps: [StepDTO] { (film.pipeline?.steps ?? []).filter { $0.moot != true } }
    private var groups: [StepGroup] {
        // The work only, in the order the film goes through it. The engine's table also has a
        // person's steps (pass 0: the filters, and an older review stop); the filters are the
        // page itself, and nothing stops for review any more (2026-12-27).
        [StepGroup(title: "Prepare", steps: steps.filter { $0.pass == 1 }),
         StepGroup(title: "Make the edition", steps: steps.filter { $0.pass == 2 })]
            .filter { !$0.steps.isEmpty }
    }
    private var autoFolded: Bool {
        !current && film.pipeline?.error == nil
            && groups.first?.status == "done"
    }
    private var folded: Bool { !(unfolded ?? !autoFolded) }

    var body: some View {
        Card(title: "Progress", systemImage: "arrow.triangle.branch",
             hint: current ? (film.pipeline?.waiting != nil ? "waiting" : "working") : nil,
             accessory: AnyView(
                Button { unfolded = folded } label: {
                    HStack(spacing: 4) {
                        Image(systemName: folded ? "chevron.down" : "chevron.up")
                            .font(.system(size: 9, weight: .semibold))
                        Text(folded ? "show steps" : "hide steps").font(.system(size: 11, weight: .medium))
                    }
                    .foregroundStyle(DS.steelDim)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain))) {
            VStack(alignment: .leading, spacing: 10) {
                // SAID ONCE. What a film waits for, and why it failed, are at the top of its page
                // in full; here they were a second time in a box and a third on the step's row
                // (seen 2026-12-28, the first time these states were drawn). What is left for
                // this card is the one thing the top does not say: a refused edition's reading.
                // (Being worked on again with an error still noted: the top shows the step it is
                // on, so the reason is said here.)
                if let e = film.pipeline?.error,
                   let reading = FilmFailure.words(e.message).detail ?? (current ? e.message : nil) {
                    Banner(text: "\(title(of: e.step)): \(reading)")
                }
                if folded {
                    HStack(spacing: 8) {
                        ForEach(Array(groups.enumerated()), id: \.offset) { i, g in
                            GroupChip(group: g, film: film)
                            if i < groups.count - 1 {
                                Image(systemName: "chevron.right").font(.system(size: 9)).foregroundStyle(.tertiary)
                            }
                        }
                        Spacer(minLength: 0)
                    }
                } else {
                    VStack(alignment: .leading, spacing: 12) {
                        ForEach(Array(groups.enumerated()), id: \.offset) { _, g in
                            VStack(alignment: .leading, spacing: 2) {
                                Text(g.title.uppercased()).font(.system(size: 9, weight: .semibold))
                                    .tracking(0.8).foregroundStyle(DS.steelDim)
                                    .padding(.bottom, 2)
                                ForEach(g.steps) { s in StepRow(step: s, live: current) }
                            }
                        }
                    }
                }
            }
        }
    }

    private func title(of key: String?) -> String {
        steps.first { $0.key == key }?.title ?? "Checks"
    }
}

private struct GroupChip: View {
    let group: StepGroup
    let film: FilmDTO

    var body: some View {
        let st = group.status
        HStack(spacing: 6) {
            Image(systemName: glyph(st)).font(.system(size: 10, weight: .semibold))
                .foregroundStyle(st == "failed" ? DS.fault : (st == "pending" ? DS.steelDim : DS.steel))
            Text(group.title.uppercased()).font(.system(size: 9, weight: .semibold)).tracking(0.6)
            if let d = detail(st) {
                Text(d).font(.system(size: 10)).monospacedDigit().foregroundStyle(DS.steel)
            }
        }
        .foregroundStyle(st == "pending" ? DS.steelDim : DS.steelBright)
        .padding(.horizontal, 9).padding(.vertical, 6)
        .background(RoundedRectangle(cornerRadius: DS.radiusChip, style: .continuous)
            .fill(st == "running" ? DS.bg4 : DS.bg3))
        .overlay(RoundedRectangle(cornerRadius: DS.radiusChip, style: .continuous)
            .strokeBorder(st == "running" ? DS.lineStrong : DS.line, lineWidth: 1))
    }

    private func glyph(_ st: String) -> String {
        switch st {
        case "done":    return "checkmark"
        case "failed":  return "xmark"
        case "running": return "circle.fill"
        default:        return "circle"
        }
    }

    private func detail(_ st: String) -> String? {
        if st == "done", group.seconds > 0 { return Fmt.duration(group.seconds) }
        return nil
    }
}

private struct StepRow: View {
    let step: StepDTO
    let live: Bool

    var body: some View {
        let st = step.status ?? "pending"
        HStack(spacing: 10) {
            Group {
                if st == "running" && live {
                    PulseDot(color: DS.steelBright)
                } else {
                    Image(systemName: glyph(st)).font(.system(size: 10, weight: .semibold))
                        .foregroundStyle(st == "failed" ? DS.fault : (st == "pending" ? DS.muted : DS.steel))
                }
            }
            .frame(width: 14)
            Text(step.title ?? step.key ?? "")
                .font(.system(size: 12, weight: st == "running" ? .semibold : .regular))
                .foregroundStyle(st == "running" ? DS.steelBright : (st == "pending" ? DS.steelDim : DS.steel))
                .frame(width: 170, alignment: .leading)
            trailing(st)
            Spacer(minLength: 0)
        }
        .padding(.vertical, 4)
    }

    @ViewBuilder private func trailing(_ st: String) -> some View {
        switch st {
        case "running":
            // A ONE-SECOND CLOCK so elapsed time moves between the 1.5 s polls; nothing else ticks.
            TimelineView(.periodic(from: .now, by: 1)) { tl in
                HStack(spacing: 10) {
                    if let f = step.fraction {
                        SteelBar(completed: f, live: f).frame(width: 200)
                        Text("\(Int((f * 100).rounded()))%").monospacedDigit()
                            .foregroundStyle(DS.steelBright)
                        Text(Fmt.amount(step.done ?? 0, step.total ?? 0, unit: step.unit))
                            .monospacedDigit()
                        if let eta = step.eta_seconds, live {
                            Text("about \(Fmt.duration(eta)) left").monospacedDigit()
                        }
                        // A note on a running step — today, the Plex throttle slowing a transfer.
                        // One line, and the first thing to give way: a row that grew a second line
                        // each time a stream started made the timeline jump (review 2026-10-06).
                        if let d = step.detail, !d.isEmpty {
                            Text(d).foregroundStyle(DS.steel)
                                .lineLimit(1).truncationMode(.tail)
                                .layoutPriority(-1)
                                .help(d)
                        }
                    } else if let d = step.detail {
                        Text(d)
                    }
                    if live, step.started != nil {
                        Text("\(Fmt.duration(Fmt.since(step.started, now: tl.date))) so far").monospacedDigit()
                    } else if !live {
                        Text("stopped part-way")
                    }
                }
            }
            .font(.system(size: 11)).foregroundStyle(DS.steelDim)
        case "done":
            HStack(spacing: 10) {
                // REUSED says so instead of a near-zero duration, which read as a step that broke.
                if step.reused == true {
                    Text("reused").foregroundStyle(DS.steel)
                } else if let s = step.seconds {
                    Text(Fmt.duration(s)).monospacedDigit()
                }
                // One line, the whole of it on hover: the VidAngel step's line is the film's
                // numbers (words found, scenes placed, words nobody heard) and runs past the
                // window's width (2026-12-28).
                if let d = step.detail {
                    Text(d).lineLimit(1).truncationMode(.tail).help(d)
                }
            }
            .font(.system(size: 11)).foregroundStyle(DS.steelDim)
        case "failed":
            // Why is at the top of the page (or in the box above, for a refused edition).
            Text("failed").font(.system(size: 11)).foregroundStyle(DS.fault)
                .help(step.detail ?? "")
        case "skipped":
            Text(step.detail ?? "skipped").font(.system(size: 11)).foregroundStyle(DS.steelDim)
        default:
            EmptyView()
        }
    }

    private func glyph(_ st: String) -> String {
        switch st {
        case "done":    return "checkmark"
        case "failed":  return "xmark"
        case "skipped": return "minus"
        case "running": return "circle.fill"
        default:        return "circle"
        }
    }
}

/// Why an edition was refused, in the gate's own numbers, above the steps.
private struct Banner: View {
    let text: String

    var body: some View {
        HStack(alignment: .top, spacing: 8) {
            Image(systemName: "exclamationmark.triangle.fill").font(.system(size: 11, weight: .semibold))
            Text(text).font(.system(size: 12, weight: .medium)).textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 8)
        }
        .foregroundStyle(DS.fault)
        .padding(.horizontal, 10).padding(.vertical, 8)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: DS.radiusControl, style: .continuous).fill(DS.bg3))
        .overlay(RoundedRectangle(cornerRadius: DS.radiusControl, style: .continuous)
            .strokeBorder(DS.fault.opacity(0.5), lineWidth: 1))
    }
}

// MARK: - log

/// The runner's own event ring, newest first, folded away by default: it is for when the timeline
/// is not enough, not the first thing to read.
struct RunnerLog: View {
    let events: [EventDTO]
    @State private var open: Bool

    /// `open` is for the off-screen drawing alone, which has nobody to press "show".
    init(events: [EventDTO], open: Bool = false) {
        self.events = events
        _open = State(initialValue: open)
    }

    var body: some View {
        if !events.isEmpty {
            Card(title: "Runner log", systemImage: "list.bullet.rectangle",
                 hint: open ? nil : "\(events.count) recent",
                 accessory: AnyView(
                    Button { open.toggle() } label: {
                        HStack(spacing: 4) {
                            Image(systemName: open ? "chevron.up" : "chevron.down")
                                .font(.system(size: 9, weight: .semibold))
                            Text(open ? "hide" : "show").font(.system(size: 11, weight: .medium))
                        }
                        .foregroundStyle(DS.steelDim)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain))) {
                if open {
                    VStack(alignment: .leading, spacing: 3) {
                        ForEach(Array(events.reversed().enumerated()), id: \.offset) { _, e in
                            HStack(alignment: .top, spacing: 10) {
                                Text(Fmt.clock(e.at)).monospacedDigit().foregroundStyle(DS.steelDim)
                                    .frame(width: 60, alignment: .leading)
                                Text(e.text ?? e.kind ?? "").foregroundStyle(DS.steel)
                                    .textSelection(.enabled)
                                    .fixedSize(horizontal: false, vertical: true)
                            }
                            .font(.system(size: 11))
                        }
                    }
                }
            }
        }
    }
}
