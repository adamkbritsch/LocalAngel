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
    case working, waiting, failed, choose, review, ready, rendered, queued

    /// SF Symbol for the phase. `working` is drawn as a PulseDot instead, because motion is the one
    /// signal that says "this is moving right now" without any colour.
    var glyph: String {
        switch self {
        case .working:  return "circle.fill"
        case .waiting:  return "hourglass"
        case .failed:   return "exclamationmark.triangle.fill"
        case .choose:   return "slider.horizontal.3"
        case .review:   return "checklist"
        case .ready:    return "film"
        case .rendered: return "checkmark.circle.fill"
        case .queued:   return "circle.dashed"
        }
    }

    static func of(_ film: FilmDTO, current: Bool) -> FilmPhase {
        let pipe = film.pipeline
        if film.isFailed || (pipe?.error != nil && !current) { return .failed }
        if current { return pipe?.waiting != nil ? .waiting : .working }
        // Waiting for the choices comes before every other resting state: nothing else about the
        // film is true yet, and it is the one thing only a person can move.
        if film.awaitsChoices { return .choose }
        switch film.state ?? "" {
        case "awaiting_review":                                     return .review
        case "ready_for_pass_2", "pass2_queued", "awaiting_mask_qc": return .ready
        case "done":                                                return .rendered
        default:                                                    return .queued
        }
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
        let phase = FilmPhase.of(film, current: isCurrent(film))
        let pipe = film.pipeline
        switch phase {
        case .working:
            return (pipe?.summary).flatMap { $0.isEmpty ? nil : $0 } ?? "starting"
        case .waiting:
            let w = pipe?.waiting
            return "Waiting \(Fmt.duration(Fmt.since(w?.since))): \(w?.reason ?? "")"
        case .failed:
            return pipe?.error?.message ?? film.note ?? film.state_detail ?? "failed"
        case .choose:
            return (film.decide ?? "") == "checking"
                ? "looking this title up on VidAngel"
                : "choose what to filter"
        case .review:
            let review = (pipe?.steps ?? []).first { $0.key == "review" }
            return review?.detail ?? (film.undecided > 0 ? "\(film.undecided) to decide" : "ready to send to render")
        case .ready:
            return isArmed ? "next in line to render" : "ready to render; pipeline off"
        case .rendered:
            return "filtered edition written"
        case .queued:
            return isArmed ? "queued to scan" : "queued; activate the pipeline to scan"
        }
    }
}

// MARK: - sidebar

struct FilmsSidebar: View {
    @ObservedObject var store: AppStore
    static let width: CGFloat = 260

    var body: some View {
        let films = store.state.queue ?? []
        let cap = store.state.max_queue ?? 5
        VStack(alignment: .leading, spacing: 0) {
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

            if films.isEmpty {
                Text("No films queued. Add one and activate the pipeline to scan it.")
                    .font(.system(size: 11)).foregroundStyle(DS.steelDim)
                    .padding(.horizontal, 16)
            }
            ScrollView {
                VStack(spacing: 2) {
                    ForEach(films, id: \.key) { film in
                        Button { Task { await store.choose(film) } } label: {
                            FilmRow(film: film, selected: film.key == store.selectedFilm?.key,
                                    current: store.isCurrent(film), line: store.line(for: film))
                        }
                        .buttonStyle(.plain)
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
    let line: String

    var body: some View {
        let phase = FilmPhase.of(film, current: current)
        HStack(alignment: .top, spacing: 10) {
            Group {
                if phase == .working {
                    PulseDot(color: DS.steelBright)
                } else {
                    Image(systemName: phase.glyph).font(.system(size: 11, weight: .semibold))
                        .foregroundStyle(phase == .failed ? DS.fault
                                         : (phase == .queued ? DS.steelDim : DS.steel))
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
        .padding(.horizontal, 10).padding(.vertical, 9)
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

    var body: some View {
        if let film = store.selectedFilm {
            ScrollViewReader { proxy in
            ScrollView {
                VStack(spacing: 16) {
                    FilmHeader(store: store, film: film)
                    // THE CHOICES COME FIRST (user-dictated 2026-12-27). While a film waits for
                    // them the card is the step itself and sits above everything; afterwards it
                    // opens only when asked for, from the header, and can be put away again.
                    if film.awaitsChoices, (film.decide ?? "") != "checking" {
                        ChoicesCard(store: store, film: film, onClose: nil)
                    } else if store.choicesFor == film.key, film.choicesOpen {
                        ChoicesCard(store: store, film: film) { store.choicesFor = nil }
                    }
                    PipelineTimeline(film: film, current: store.isCurrent(film))
                        .id(film.key)
                    if showsReview(film) {
                        Card(title: "Review") { ReviewScreen(store: store) }
                            .id("review")
                        if !store.showLanguage, !store.showTranscript, store.state.coverage != nil {
                            CoverageStripView(
                                coverage: store.state.coverage,
                                onSeek: { frame in store.focusNear(frame: frame) },
                                onAdd: { a, b in store.addingAt = (a, b) })
                        }
                    }
                    RunnerLog(events: store.state.events ?? [])
                }
                .padding(20)
            }
            // ANCHORED TO THE TOP: the moment list's ScrollViewReader centres the cursor, and
            // scrollTo asks every ancestor scroll view to follow — so without this the window opened
            // on the middle of the review with the timeline scrolled off.
            .defaultScrollAnchor(.top)
            // AUTO-OPEN THE REVIEW (Adam, 2026-12-26): when a film's scan finishes it arrives at
            // awaiting_review and the review is where Adam's attention is supposed to land — but the
            // window stayed parked on the timeline. Fire on the TRANSITION only, so an already-open
            // review is never yanked back; the scrollTo is deferred a runloop turn because the card
            // appears in the very same update this onChange runs in.
            .onChange(of: film.state ?? "") { _, new in
                guard new == "awaiting_review", store.reviewMatchesFocus else { return }
                Task { @MainActor in
                    proxy.scrollTo("review", anchor: .top)
                }
            }
            }
        } else {
            VStack(spacing: 10) {
                Image(systemName: "film.stack").font(.system(size: 28)).foregroundStyle(DS.steelDim)
                Text("No films yet").font(.system(size: 14, weight: .semibold)).foregroundStyle(DS.steel)
                Text("Add a film on the left, then activate the pipeline. Each step shows here as it runs.")
                    .font(.system(size: 11)).foregroundStyle(DS.steelDim)
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
    }

    /// The review only when it belongs to this film and there is something in it. During a first
    /// scan there are no moments yet, and an empty review card under a running timeline says less
    /// than nothing.
    private func showsReview(_ film: FilmDTO) -> Bool {
        guard store.reviewMatchesFocus else { return false }
        return (film.state ?? "") == "awaiting_review" || !store.moments.isEmpty
    }
}

/// What the film IS and what may be done to it: name, tier, format, removal, send to render.
private struct FilmHeader: View {
    @ObservedObject var store: AppStore
    let film: FilmDTO

    var body: some View {
        HStack(alignment: .center, spacing: 12) {
            VStack(alignment: .leading, spacing: 6) {
                Text(film.shortTitle)
                    .font(.system(size: 18, weight: .bold)).foregroundStyle(DS.text)
                    .lineLimit(1).truncationMode(.tail)
                    .help(film.display)
                HStack(spacing: 6) {
                    // A tier change re-derives the film's suggestions, so it is offered only before a
                    // scan; afterwards the tier is a fact about this copy and shows as one.
                    if (film.state ?? "") == "unscanned", !store.isCurrent(film) {
                        Menu {
                            ForEach(["G", "PG", "PG-13"], id: \.self) { t in
                                Button(t) { Task { await store.setTier(film, t) } }
                            }
                        } label: {
                            Text("Tier \(film.tier ?? "PG")").font(.system(size: 11, weight: .medium))
                        }
                        .menuStyle(.borderlessButton).fixedSize()
                        // Not just the letter: hover says what the tier cuts, in the same words
                        // the Add sheet's breakdown uses (Adam, 2026-12-26 — filters must explain).
                        .help(TierGuide.blurb(film.tier ?? "PG"))
                    } else {
                        Pill(systemImage: "slider.horizontal.3", text: film.tier ?? "PG")
                            .help(TierGuide.blurb(film.tier ?? "PG"))
                    }
                    if let dv = film.dv_profile { Pill(systemImage: "sparkles.tv", text: "DV \(dv)") }
                    if let d = film.duration_s, d > 0 { Pill(systemImage: "clock", text: Timecode.duration(d)) }
                }
            }
            Spacer(minLength: 8)
            if let why = film.submitBlockedReason {
                Text(why).font(.system(size: 11)).foregroundStyle(DS.steelDim)
            }
            // ONLY a scan that failed before a map existed: that failure is the work-list item's
            // own record and nothing else clears it. A render failure lives on the map and is not
            // this button's to undo, so it is hidden there rather than offered and refused.
            if film.isFailed, film.fingerprint == nil, film.remote_path != nil {
                Button { Task { await store.retry(film) } } label: {
                    HStack(spacing: 6) {
                        Image(systemName: "arrow.clockwise").font(.system(size: 11, weight: .semibold))
                        Text("Retry scan").font(.system(size: 12, weight: .semibold))
                    }
                }
                .buttonStyle(SteelButtonStyle(lit: true))
                .help("Scan this film again. It downloads afresh; the failed attempt left nothing behind.")
            }
            // The choices, for a film that has some and has not started rendering: a mistake made
            // before the scan must be fixable without removing the film. Hidden while the film
            // waits for them (the card is already open) and while the runner is on it.
            if film.choicesOpen, !film.awaitsChoices, !store.isCurrent(film), store.choicesFor != film.key {
                Button { store.choicesFor = film.key } label: {
                    HStack(spacing: 5) {
                        Image(systemName: "slider.horizontal.3").font(.system(size: 10, weight: .semibold))
                        Text("Choices").font(.system(size: 11, weight: .medium))
                    }
                }
                .buttonStyle(SteelButtonStyle(lit: false))
                .help("See or change what is filtered in this film")
            }
            if film.canSubmit {
                Button { Task { await store.submitReview(film) } } label: {
                    HStack(spacing: 6) {
                        Image(systemName: "film").font(.system(size: 11, weight: .semibold))
                        Text("Send to render").font(.system(size: 12, weight: .semibold))
                    }
                }
                .buttonStyle(SteelButtonStyle(lit: true))
                .help("Release this film for rendering. Pass 2 runs while you review the next one.")
            }
            // Hidden while it is being worked on, not greyed: removing a film mid-pass orphans the
            // work in flight (the engine cancels it), and an inert control is hidden by house rule.
            if !film.isRunning, !store.isCurrent(film) {
                Button { store.confirmingRemoval = film } label: {
                    HStack(spacing: 5) {
                        Image(systemName: "xmark").font(.system(size: 10, weight: .semibold))
                        Text("Remove").font(.system(size: 11, weight: .medium))
                    }
                }
                .buttonStyle(SteelButtonStyle(lit: false))
                .help("Remove \(film.shortTitle) from the queue")
            }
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

    private var steps: [StepDTO] { film.pipeline?.steps ?? [] }
    private var groups: [StepGroup] {
        // In the order the film goes through them. "decide" and "review" are both a person's
        // work (pass 0 in the engine's table), but they are at opposite ends of the scan.
        [StepGroup(title: "Choose", steps: steps.filter { $0.key == "decide" }),
         StepGroup(title: "Scan", steps: steps.filter { $0.pass == 1 }),
         StepGroup(title: "Review", steps: steps.filter { $0.pass == 0 && $0.key != "decide" }),
         StepGroup(title: "Render", steps: steps.filter { $0.pass == 2 })]
            .filter { !$0.steps.isEmpty }
    }
    private var autoFolded: Bool {
        !current && film.pipeline?.error == nil
            && groups.first(where: { $0.title == "Scan" })?.status == "done"
    }
    private var folded: Bool { !(unfolded ?? !autoFolded) }

    var body: some View {
        Card(title: "Pipeline", systemImage: "arrow.triangle.branch",
             hint: current ? "working" : nil,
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
                if current, let w = film.pipeline?.waiting {
                    Banner(glyph: "hourglass",
                           text: "Waiting: \(w.reason ?? "")",
                           sinceEpoch: w.since, fault: false)
                }
                if let e = film.pipeline?.error {
                    Banner(glyph: "exclamationmark.triangle.fill",
                           text: "Failed at \(title(of: e.step)): \(e.message ?? "")",
                           sinceEpoch: nil, fault: true)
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
        (steps.first { $0.key == key }?.title ?? key ?? "a step").lowercased()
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
        if group.title == "Review" || group.title == "Choose" { return group.steps.first?.detail }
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
                    if live {
                        Text("\(Fmt.duration(Fmt.since(step.started, now: tl.date))) so far").monospacedDigit()
                    } else {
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
                if let d = step.detail { Text(d).lineLimit(1) }
            }
            .font(.system(size: 11)).foregroundStyle(DS.steelDim)
        case "failed":
            Text(step.detail ?? "failed").font(.system(size: 11)).foregroundStyle(DS.fault)
                .lineLimit(2).textSelection(.enabled)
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

/// A wait or a failure, said in full above the steps. A wait carries its own clock, because "how
/// long has it been stuck" is the question a wait raises.
private struct Banner: View {
    let glyph: String
    let text: String
    let sinceEpoch: Double?
    let fault: Bool

    var body: some View {
        HStack(alignment: .top, spacing: 8) {
            Image(systemName: glyph).font(.system(size: 11, weight: .semibold))
            Text(text).font(.system(size: 12, weight: .medium)).textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 8)
            if let since = sinceEpoch {
                TimelineView(.periodic(from: .now, by: 1)) { tl in
                    Text("for \(Fmt.duration(Fmt.since(since, now: tl.date)))")
                        .font(.system(size: 11)).monospacedDigit().foregroundStyle(DS.steelDim)
                }
            }
        }
        .foregroundStyle(fault ? DS.fault : DS.steelBright)
        .padding(.horizontal, 10).padding(.vertical, 8)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: DS.radiusControl, style: .continuous).fill(DS.bg3))
        .overlay(RoundedRectangle(cornerRadius: DS.radiusControl, style: .continuous)
            .strokeBorder(fault ? DS.fault.opacity(0.5) : DS.lineStrong, lineWidth: 1))
    }
}

// MARK: - log

/// The runner's own event ring, newest first, folded away by default: it is for when the timeline
/// is not enough, not the first thing to read.
struct RunnerLog: View {
    let events: [EventDTO]
    @State private var open = false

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
