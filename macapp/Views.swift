import SwiftUI
import AppKit

// MARK: - Decisions
//
// Five parallel decisions, distinguished by GLYPH plus brightness on the steel ramp — never by
// hue. Visionary's rule ("state is brightness, never hue") holds because its states are one
// progression; Discretion's are not, and five hues would have been the easy breach. SF Symbol
// names are verified at build time by DecisionKind.allCases rendering in the palette below: an
// unknown systemName renders BLANK rather than failing, so an untested one would ship invisible.

enum DecisionKind: String, CaseIterable {
    case blackBox     = "black_box"
    case blackout     = "blackout"
    case skip         = "skip"
    case doesntCount  = "doesnt_count"
    case mute         = "mute"
    case pending      = "pending"

    var glyph: String {
        switch self {
        case .blackBox:    return "rectangle.inset.filled"   // a box covering part of the frame
        case .blackout:    return "rectangle.fill"           // the whole frame filled
        case .skip:        return "forward.end.fill"         // jump past it
        case .doesntCount: return "slash.circle"             // no action taken
        case .mute:        return "speaker.slash.fill"       // silenced
        case .pending:     return "questionmark.circle"      // not yet decided
        }
    }

    var label: String {
        switch self {
        case .blackBox:    return "Black box"
        case .blackout:    return "Blackout"
        case .skip:        return "Skip"
        case .doesntCount: return "Doesn't count"
        case .mute:        return "Mute"
        case .pending:     return "Undecided"
        }
    }

    /// Brightness on the steel ramp. Decided moments sit forward; undecided sits back, so an
    /// unreviewed queue reads as dim at a glance without any colour being involved.
    var tone: Color {
        switch self {
        case .pending:     return DS.steelDim
        case .doesntCount: return DS.steel
        default:           return DS.steelBright
        }
    }

    /// The single key that applies this decision. Chosen so the hand never leaves the home row.
    var key: String {
        switch self {
        case .blackBox:    return "b"
        case .blackout:    return "f"
        case .skip:        return "s"
        case .doesntCount: return "d"
        case .mute:        return "m"
        case .pending:     return "u"
        }
    }

    static func of(_ raw: String?) -> DecisionKind { DecisionKind(rawValue: raw ?? "") ?? .pending }
}


// MARK: - Header
//
// Visionary's HeaderBar, for a review tool. The same grammar: the mark and the name on the left, a
// bare-text READOUT of the one number that matters, bare-glyph ways IN that open popovers (never
// actions competing on the bar), and exactly ONE lit action. In Visionary that action is Activate;
// here it is sending the reviewed film to render, because that is the step the whole design turns
// on and the app had no control for it at all.

struct HeaderBar: View {
    @ObservedObject var store: AppStore

    /// ONLY `off`. An `unmeasured` label IS being looked for — what it lacks is evidence behind
    /// its floor — and counting it here made the header warn about the label firing most
    /// permissively of all. Under a recall-first calibration that gets worse rather than better:
    /// nothing is off, so `unmeasured` would be the only thing left to count.
    private var offLabels: Int {
        (store.state.calibration?.labels ?? []).filter { $0.verdict == "off" }.count
    }

    var body: some View {
        let film = store.selectedFilm
        HStack(spacing: 14) {
            Image(nsImage: NSApp.applicationIconImage)
                .resizable().interpolation(.high)
                .frame(width: 30, height: 30)
            VStack(alignment: .leading, spacing: 1) {
                Text("Expurgate").font(.system(size: 16, weight: .bold))
                    .foregroundStyle(DS.text)
                Text("Content filter").font(.system(size: 11)).foregroundStyle(.secondary)
            }
            Spacer()
            readout
            RevealToggle(revealed: store.revealed,
                         individually: store.revealedIDs.count) { store.toggleReveal() }
            Button { store.showCalibration.toggle() } label: {
                // Brightness carries the one at-a-glance signal: a calibration that has switched
                // labels OFF is something a reviewer must know before reading an empty queue as a
                // clean film, so the glyph comes forward when that is the case and sits back when
                // the detector is looking for everything.
                Image(systemName: "chart.bar")
                    .font(.system(size: 15, weight: .regular))
                    .foregroundStyle(offLabels > 0 ? DS.steelBright : DS.steel)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .help(offLabels > 0
                  ? "Calibration — \(offLabels) label\(offLabels == 1 ? "" : "s") not looked for"
                  : "Calibration — what the detector was told to look for")
            .popover(isPresented: $store.showCalibration, arrowEdge: .bottom) {
                CalibrationCard(calibration: store.state.calibration, asPopover: true)
                    .padding(14).frame(width: 520)
                    .background(DS.bgBase)
            }
            // THE ONE LIT ACTION, as Activate is in Visionary — and until now it did not exist at
            // all. The engine has had /api/automation and a fully wired supervisor the whole time;
            // nothing in the app could start it, so a queued film simply sat there with no way to
            // begin its scan. Send-to-render moved to the pipeline card, where the review-to-ready
            // transition it performs actually lives, so the two are not competing on this bar.
            Button { Task { await store.setAutomation(!store.isRunning) } } label: {
                HStack(spacing: 7) {
                    Image(systemName: "power").font(.system(size: 11, weight: .bold))
                    Text(store.isRunning ? "Activated" : "Activate")
                        .font(.system(size: 13, weight: .semibold))
                }
            }
            .buttonStyle(SteelButtonStyle(lit: store.isRunning))
            .help(store.isRunning
                  ? "Working the queue. Deactivating stops it after the current film, never mid-render."
                  : "Work the queue: scan every film that needs it, then render the ones review has released.")
        }
        // Top tighter than bottom: the traffic lights overlay this bar (.fullSizeContentView) and
        // symmetric padding left them floating above the elements. Same numbers as Visionary.
        .padding(.leading, 84).padding(.trailing, 20)
        .padding(.top, 2).padding(.bottom, 14)
        .frame(maxWidth: .infinity)
        .background(DS.bg)
        .overlay(alignment: .bottom) { DS.line.frame(height: 1) }
    }

    /// BARE TEXT, no capsule: a readout, not a control. Grouping by spacing, not separators.
    @ViewBuilder private var readout: some View {
        HStack(spacing: 13) {
            if !store.reachable {
                Text("engine offline")
            } else {
                if store.state.visionary_held == true {
                    HStack(spacing: 4) {
                        Image(systemName: "pause.circle").font(.system(size: 10))
                        Text("Visionary held")
                    }
                }
                // THE ONE NUMBER: what is left to decide on the film in front of you. Visionary's
                // readout is the percentage of the item nearest to shipping; this is its analogue.
                // The queue count lives on the Films card, where the queue is.
                if let e = store.automation.last_error, !e.isEmpty {
                    Text(e).foregroundStyle(DS.fault).lineLimit(1)
                } else if store.isRunning {
                    // What it is actually on. "Armed and idle" is a real and confusing state —
                    // the queue it drains is the work list, and a film present only as a segment
                    // map gives it nothing to do — so it is named rather than left blank.
                    if let c = store.automation.current, c.count >= 2 {
                        Text("\(c[0]): \(URL(fileURLWithPath: c[1]).lastPathComponent)").lineLimit(1)
                    } else {
                        Text((store.automation.waiting ?? 0) > 0 ? "starting" : "armed, nothing to scan")
                    }
                } else if (store.automation.waiting ?? 0) > 0 {
                    Text("\(store.automation.waiting ?? 0) waiting to scan")
                } else if let f = store.selectedFilm {
                    if f.isFailed {
                        Text("failed").foregroundStyle(DS.fault)
                    } else if f.undecided > 0 {
                        Text("\(f.undecided) to decide")
                    } else if (f.state ?? "") == "awaiting_review" {
                        Text("all decided")
                    }
                }
            }
        }
        .font(.system(size: 12, weight: .medium))
        .monospacedDigit()
        .foregroundStyle(DS.steelDim)
    }
}

// MARK: - Films
//
// Visionary's Current-series card: a segmented nav across the top (the mode bar) and, under it, the
// pipeline strip showing where the current item is. Here the segments are the queued films and the
// strip is the film's state machine — scan, review, ready, render, done — which is the same shape
// as download → topaz → resolve → remux → upload and deserves the same treatment: a progression you
// read at a glance, with the live step lit.

private struct FilmStage { let key: String; let name: String; let symbol: String }
private let FILM_STAGES: [FilmStage] = [
    FilmStage(key: "scan",   name: "Scan",   symbol: "magnifyingglass"),
    FilmStage(key: "review", name: "Review", symbol: "checklist"),
    FilmStage(key: "ready",  name: "Ready",  symbol: "checkmark.seal"),
    FilmStage(key: "render", name: "Render", symbol: "film"),
    FilmStage(key: "done",   name: "Done",   symbol: "tray.and.arrow.up"),
]

/// Visionary's PipelineCard, for a film rather than an episode: where the SELECTED film is in its
/// own state machine, at the top of the column where the pipeline belongs. It is pure progress —
/// the controls that act on a film (tier, removal) live with the films, on the card below.
struct PipelineCard: View {
    @ObservedObject var store: AppStore

    var body: some View {
        let film = store.selectedFilm
        Card(title: "Pipeline", systemImage: "arrow.triangle.branch",
             hint: film?.shortTitle,
             // Offered only when the film is genuinely ready, because a submit that silently does
             // nothing teaches the user the control is decorative. It sits here rather than on the
             // header bar because this IS the review-to-ready transition the strip below draws.
             accessory: (film?.canSubmit ?? false) ? AnyView(
                Button { if let f = film { Task { await store.submitReview(f) } } } label: {
                    HStack(spacing: 5) {
                        Image(systemName: "film").font(.system(size: 10, weight: .semibold))
                        Text("send to render").font(.system(size: 11, weight: .medium))
                    }
                }
                .buttonStyle(SteelButtonStyle(lit: false))
                .help("Release this film for rendering — Pass 2 runs while you review the next one")) : nil) {
            if let film {
                StageStrip(film: film)
            } else {
                Text("No film selected")
                    .font(.system(size: 12)).foregroundStyle(DS.steelDim)
            }
        }
    }
}

struct FilmCard: View {
    @ObservedObject var store: AppStore

    var body: some View {
        let films = store.state.queue ?? []
        let cap = store.state.max_queue ?? 5
        Card(title: "Films", hint: films.isEmpty ? nil : "\(films.count) of \(cap)",
             accessory: AnyView(
                HStack(spacing: 8) {
                    if let film = store.selectedFilm {
                        FilmControls(film: film,
                                     onTier: { t in Task { await store.setTier(film, t) } })
                    }
                    if films.count < cap {
                        Button { store.addingFilm = true } label: {
                            HStack(spacing: 4) {
                                Image(systemName: "plus").font(.system(size: 10, weight: .semibold))
                                Text("add a film").font(.system(size: 11, weight: .medium))
                            }
                            .foregroundStyle(DS.steelDim)
                        }
                        .buttonStyle(.plain)
                        .help("Browse the library and queue a film — at most \(cap) at once")
                    }
                })) {
            if films.isEmpty {
                Text("No films queued")
                    .font(.system(size: 12)).foregroundStyle(DS.steelDim)
            } else {
                nav(films)
            }
        }
    }

    /// The mode bar's pattern: a recessed track, the selected film a raised chip that SLIDES.
    private func nav(_ films: [FilmDTO]) -> some View {
        HStack(spacing: 4) {
            ForEach(films) { film in
                let on = film.fingerprint != nil && film.fingerprint == store.state.selected
                // A PLAIN ROW OF TWO BUTTONS. Everything clever here was removed after the x
                // refused to work: the chip used to be an animated, matchedGeometryEffect
                // container with the x as an overlay inside it, and a click on the x reached a
                // button but never presented anything. The sliding-chip flourish is also the sort
                // of thing the flat language explicitly bans, so it went rather than being
                // debugged — the selected chip is now just a filled rectangle, which is what a
                // flat UI wanted anyway.
                HStack(spacing: 0) {
                    Button {
                        if !on { Task { await store.select(film) } }
                    } label: {
                        HStack(spacing: 6) {
                            PulseDot(color: film.isFailed ? DS.fault
                                     : (on ? DS.steelBright : DS.steelDim.opacity(DS.dotQuiet)))
                            Text(film.shortTitle)
                                .font(.system(size: 12, weight: .semibold))
                                .lineLimit(1).truncationMode(.tail)
                            if film.undecided > 0 {
                                Text("\(film.undecided)")
                                    .font(.system(size: 10, weight: .medium)).monospacedDigit()
                                    .foregroundStyle(on ? DS.steel : DS.steelDim)
                            }
                            Spacer(minLength: 6)
                        }
                        .foregroundStyle(on ? DS.steelBright : DS.steelDim)
                        .padding(.leading, 8)
                        .padding(.vertical, 7)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .help(film.display)

                    // Hidden while a pass is running, not greyed: removing a film mid-render would
                    // orphan the work in flight, and the house rule is to hide an inert control.
                    if !["pass1_running", "pass2_running"].contains(film.state ?? "") {
                        Button {
                            store.confirmingRemoval = film
                        } label: {
                            Image(systemName: "xmark")
                                .font(.system(size: 10, weight: .semibold))
                                .foregroundStyle(on ? DS.steel : DS.muted)
                                .frame(width: 30, height: 30)
                                .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .help("Remove \(film.shortTitle) from the queue")
                    }
                }
                .frame(maxWidth: .infinity)
                .background(on ? DS.bg4 : Color.clear)
                .overlay(Rectangle().strokeBorder(on ? DS.lineStrong : Color.clear, lineWidth: 1)
                    .allowsHitTesting(false))
            }
        }
        .padding(4)
        .panel(DS.radiusControl, inset: true)
    }
}

/// The film's state machine as a strip. The live step is lit and carries its detail; the steps
/// behind it sit at `steel`, the ones ahead at `steelDim` — brightness, never hue, except a failure.
private struct StageStrip: View {
    let film: FilmDTO

    var body: some View {
        let (at, live) = film.step
        HStack(spacing: 6) {
            ForEach(Array(FILM_STAGES.enumerated()), id: \.offset) { i, st in
                let isLive = live && i == at
                let behind = i < at || (i == at && !live && film.isFailed)
                let tone: Color = isLive ? DS.steelBright : (behind ? DS.steel : DS.steelDim)
                HStack(spacing: 5) {
                    Image(systemName: st.symbol).font(.system(size: 11, weight: .medium))
                    Text(st.name.uppercased()).font(.system(size: 9, weight: .semibold)).tracking(0.6)
                    if isLive, let d = detail(i) {
                        Text(d).font(.system(size: 10)).foregroundStyle(DS.steel).monospacedDigit()
                    }
                }
                .foregroundStyle(tone)
                .padding(.horizontal, 9).padding(.vertical, 6)
                .background {
                    if isLive {
                        RoundedRectangle(cornerRadius: DS.radiusChip, style: .continuous)
                            .fill(DS.bg3)
                            .overlay(RoundedRectangle(cornerRadius: DS.radiusChip, style: .continuous)
                                .strokeBorder(DS.lineStrong, lineWidth: 1))
                    }
                }
                if i < FILM_STAGES.count - 1 {
                    Image(systemName: "chevron.right").font(.system(size: 9)).foregroundStyle(.tertiary)
                }
            }
            if film.isFailed, let note = film.note, !note.isEmpty {
                // The reason, not just the word. "failed" alone is a dead end.
                Text(note).font(.system(size: 10)).foregroundStyle(DS.fault)
                    .lineLimit(1).truncationMode(.tail)
            } else if !film.isFailed, (film.state ?? "") == "unscanned" {
                Text("waiting to scan").font(.system(size: 10)).foregroundStyle(DS.steelDim)
            }
            Spacer(minLength: 8)
            // What the film IS, beside where it has got to — both are properties of this one film,
            // and keeping them together reclaims a whole row from the card below.
            Pill(systemImage: "slider.horizontal.3", text: film.tier ?? "PG")
            if let dv = film.dv_profile { Pill(systemImage: "sparkles.tv", text: "DV \(dv)") }
            if let d = film.duration_s, d > 0 {
                Pill(systemImage: "clock", text: Timecode.duration(d))
            }
        }
    }

    private func detail(_ i: Int) -> String? {
        switch i {
        case 0: return film.step.live ? "scanning" : nil
        case 1: return film.undecided > 0 ? "\(film.undecided) to decide" : "all decided"
        case 2: return "queued for render"
        case 3: return film.step.live ? "rendering" : nil
        default: return nil
        }
    }

}

/// What the selected film IS and what may be done to it. Beside the films, not on the pipeline:
/// the pipeline says where the work has got to, which is a different question from how the film is
/// configured. Hidden rather than disabled, each for its own reason — a tier change re-derives the
/// film's suggestions, so it is offered only before a scan, and removing a film mid-render would
/// orphan the work in flight.
private struct FilmControls: View {
    let film: FilmDTO
    let onTier: (String) -> Void

    var body: some View {
        HStack(spacing: 6) {
            if (film.state ?? "") == "unscanned" {
                Menu {
                    ForEach(["G", "PG", "PG-13"], id: \.self) { t in Button(t) { onTier(t) } }
                } label: { Text("tier").font(.system(size: 10)) }
                .menuStyle(.borderlessButton).fixedSize()
            }
        }
    }
}

// MARK: - Review
//
// A LIST and a FOCUSED MOMENT, not a grid of small cards. The review is keyboard-driven — j/k
// walk the list, one letter decides — so what the eye needs is the moment under the cursor,
// large enough to judge where a black box sits on a body, and a dense list beside it that shows
// where you are. The grid gave the frame 124pt and cut the card's own label off below the fold.

struct ReviewScreen: View {
    @ObservedObject var store: AppStore

    static let listWidth: CGFloat = 300

    /// Sized so the focused frame still fills the WIDTH of its pane — the thing the taller window
    /// bought, kept now that the window is back to Visionary's 620 and the column scrolls instead.
    ///
    ///   1080 − 40 (RootView padding 20) − 32 (Card padding)  = 1008 card interior
    ///   1008 − 300 (list) − 12 (spacing)                     =  696 pane width
    ///   696 / (16/9)                                         =  392 pt of picture
    ///   + 8 spacing + 26 facts row + 8 spacing + 30 decisions =  464
    ///
    /// So the review card is taller than the viewport and you scroll to it, which is the trade
    /// Adam took: a frame at full pane width beats one that fits above the fold.
    static let bodyHeight: CGFloat = 464

    private var shown: [MomentDTO] { store.shownMoments }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 8) {
                // WHAT THE TAB WILL LIST, not what it holds. With the fold on, a tab reading 142
                // beside a list of 18 rows invites a hunt for 124 rows that are deliberately away;
                // the fold under the list carries the rest of the number.
                TabButton(title: "Visual (\(store.visibleCount(language: false)))",
                          on: !store.showLanguage && !store.showTranscript) {
                    store.showLanguage = false; store.showTranscript = false; store.cursor = 0 }
                TabButton(title: "Language (\(store.visibleCount(language: true)))",
                          on: store.showLanguage && !store.showTranscript) {
                    store.showLanguage = true; store.showTranscript = false; store.cursor = 0 }
                TabButton(title: "Transcript", on: store.showTranscript) {
                    store.showTranscript = true; store.showLanguage = false }
                Spacer()
                if !store.showLanguage, !store.showTranscript, !shown.isEmpty {
                    Button { store.showBulk.toggle() } label: {
                        HStack(spacing: 4) {
                            Image(systemName: "checklist").font(.system(size: 10))
                            Text(store.bulkSelected > 0 ? "select · \(store.bulkSelected)" : "select")
                                .font(.system(size: 11, weight: .medium))
                        }
                    }
                    .buttonStyle(SteelButtonStyle(lit: store.showBulk))
                    .help("Decide many moments at once — pick a label, bucket or state, preview, then apply")
                }
            }
            if store.showBulk, !store.showLanguage, !store.showTranscript { BulkBar(store: store) }
            if store.showTranscript {
                TranscriptPane(store: store)
                    .frame(height: ReviewScreen.bodyHeight)
            } else {
            // NOT JUST `shown.isEmpty`. A film the profile settled entirely has an empty list and a
            // full fold, and collapsing to the bare message took the fold control away with the
            // list — leaving the 142 folded moments with nothing on screen that could unfold them.
            if shown.isEmpty, store.dismissedCount == 0 {
                Text("Nothing to review")
                    .font(.system(size: 12))
                    .foregroundStyle(DS.steelDim)
                    .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .center)
            } else {
                HStack(alignment: .top, spacing: 12) {
                    VStack(spacing: 6) {
                        MomentList(store: store, shown: shown)
                        if store.dismissedCount > 0 {
                            DismissedFold(count: store.dismissedCount, folded: store.hideDismissed) {
                                store.toggleDismissed()
                            }
                        }
                    }
                    .frame(width: ReviewScreen.listWidth)
                    FocusedMoment(store: store, moment: store.focusedMoment)
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                }
                // DEFINITE, and it has to be. The column scrolls as a whole now, and a ScrollView
                // gives its content unbounded height — so the moment list's OWN ScrollView would
                // expand to fit every row instead of scrolling, which is the exact failure that
                // pushed the coverage strip off the bottom of the window before. Giving the body a
                // fixed height bounds the inner list and lets the card size itself around it.
                .frame(height: ReviewScreen.bodyHeight)
            }
            }
        }
        .sheet(item: $store.editing) { m in
            BoxEditor(moment: m, store: store) { store.editing = nil }
        }
        .sheet(isPresented: $store.addingFilm) {
            AddFilmSheet(store: store) { store.addingFilm = false }
        }
        .sheet(isPresented: Binding(get: { store.addingAt != nil },
                                    set: { if !$0 { store.addingAt = nil } })) {
            if let at = store.addingAt {
                ManualMomentSheet(startFrame: at.0, endFrame: at.1, store: store)
            }
        }
    }
}

private struct MomentList: View {
    @ObservedObject var store: AppStore
    let shown: [MomentDTO]

    var body: some View {
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(spacing: 2) {
                    if shown.isEmpty {
                        // Reached when the fold holds everything. The panel would otherwise be a
                        // blank bordered box, which reads as a failure rather than as a choice.
                        Text("all folded away")
                            .font(.system(size: 11))
                            .foregroundStyle(DS.steelDim)
                            .frame(maxWidth: .infinity, alignment: .center)
                            .padding(.vertical, 18)
                    }
                    ForEach(Array(shown.enumerated()), id: \.element.identity) { idx, m in
                        MomentRow(moment: m, focused: idx == store.cursor,
                                  num: store.state.coverage?.rate_num, den: store.state.coverage?.rate_den)
                            .id(idx)
                            .onTapGesture { store.cursor = idx }
                    }
                }
                .padding(4)
            }
            .panel(DS.radiusControl, inset: true)
            .onChange(of: store.cursor) { _, new in
                withAnimation(.easeOut(duration: 0.15)) { proxy.scrollTo(new, anchor: .center) }
            }
        }
    }
}

/// The fold under the moment list: everything the profile (or Adam) has settled as "doesn't count".
///
/// A ROW, NOT A CHIP IN THE HEADER. It is the last line of the list and it reads as one — the count
/// it carries plus the tab's count is the film's total, so the two numbers on screen add up and
/// nothing looks lost. Absent entirely at zero, per the universal rule about inert controls.
///
/// Says what it is HOLDING rather than what the click does, the same way the cover and mask controls
/// do, because the question at a glance is "is there anything I am not being shown".
private struct DismissedFold: View {
    let count: Int
    let folded: Bool
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: 6) {
                Image(systemName: folded ? "chevron.right" : "chevron.down")
                    .font(.system(size: 9, weight: .semibold))
                    .frame(width: 10)
                Image(systemName: DecisionKind.doesntCount.glyph).font(.system(size: 10))
                Text(count == 1 ? "1 doesn\u{2019}t count" : "\(count) don\u{2019}t count")
                    .font(.system(size: 10, weight: folded ? .regular : .semibold))
                Spacer(minLength: 0)
                if !folded {
                    Text("in the list").font(.system(size: 9)).foregroundStyle(DS.steelDim)
                }
            }
            .foregroundStyle(folded ? DS.steel : DS.steelBright)
            .padding(.horizontal, 8).padding(.vertical, 6)
            .background(
                RoundedRectangle(cornerRadius: DS.radiusControl, style: .continuous)
                    .fill(folded ? DS.bg3 : DS.bg4)
            )
            .overlay(
                RoundedRectangle(cornerRadius: DS.radiusControl, style: .continuous)
                    .strokeBorder(folded ? DS.line : DS.steelBright.opacity(0.35), lineWidth: 1)
            )
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .help(folded
              ? "\(count) moment(s) settled as doesn\u{2019}t count are folded away. Click to put them back in the list — a profile can be wrong, and this is how you check."
              : "Showing the settled moments. Click to fold them away again.")
    }
}

/// One line per moment: the decision as a glyph, the label, severity, and where it is. No frame —
/// the focused moment beside the list carries the picture, and a list you walk with j/k has no use
/// for thirteen thumbnails that are each also a place the cover has to be enforced.
private struct MomentRow: View {
    let moment: MomentDTO
    let focused: Bool
    let num: Int?
    let den: Int?
    private var decision: DecisionKind { DecisionKind.of(moment.decision) }

    var body: some View {
        HStack(spacing: 8) {
            Image(systemName: decision.glyph)
                .font(.system(size: 11, weight: .semibold))
                .foregroundStyle(decision.tone)
                .frame(width: 16)
            VStack(alignment: .leading, spacing: 1) {
                Text(moment.text ?? moment.label ?? "—")
                    .font(.system(size: 11, weight: focused ? .semibold : .medium))
                    .foregroundStyle(focused ? DS.steelBright : DS.steel)
                    .lineLimit(1)
                HStack(spacing: 6) {
                    Text(Timecode.label(moment.start_frame ?? 0, num: num, den: den))
                        .font(.system(size: 9)).monospacedDigit()
                    Text("sev \(moment.severity ?? 0)").font(.system(size: 9))
                    if moment.shot_extended == true {
                        Image(systemName: "arrow.left.and.right").font(.system(size: 8))
                    }
                }
                .foregroundStyle(DS.steelDim)
            }
            Spacer(minLength: 0)
        }
        .padding(.horizontal, 8).padding(.vertical, 5)
        .background(
            RoundedRectangle(cornerRadius: DS.radiusChip, style: .continuous)
                .fill(focused ? DS.bg4 : Color.clear)
        )
        .overlay(
            RoundedRectangle(cornerRadius: DS.radiusChip, style: .continuous)
                .strokeBorder(focused ? DS.steelBright.opacity(0.35) : .clear, lineWidth: 1)
        )
        .contentShape(Rectangle())
    }
}

/// The moment under the cursor, at the size the judgement needs, with the decisions as buttons.
/// The buttons ARE the legend: each carries its key, so the palette that used to sit in the tab
/// row as a strip of tiny glyphs is now the thing you can also click.
private struct FocusedMoment: View {
    @ObservedObject var store: AppStore
    let moment: MomentDTO?

    var body: some View {
        if let m = moment {
            VStack(alignment: .leading, spacing: 8) {
                if m.isLanguage {
                    languageBody(m)
                } else {
                    FilmImage(path: m.review_assets?.representative,
                              revealed: store.mayShow(m),
                              height: nil, contentMode: .fit,
                              caption: m.label,
                              masks: store.showMasks ? (m.mask_boxes ?? []) : [],
                              onReveal: { store.reveal(m) })
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                }
                facts(m)
                decisions(m)
            }
        } else {
            Text("No moment selected")
                .font(.system(size: 12)).foregroundStyle(DS.steelDim)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
    }

    private func languageBody(_ m: MomentDTO) -> some View {
        VStack(spacing: 6) {
            Text(m.text ?? m.label ?? "—")
                .font(.system(size: 26, weight: .semibold))
                .foregroundStyle(DS.steelBright)
            if let also = m.also, !also.isEmpty {
                Text(also.joined(separator: " · "))
                    .font(.system(size: 11)).foregroundStyle(DS.steelDim)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .panel(DS.radiusControl, inset: true)
    }

    private func facts(_ m: MomentDTO) -> some View {
        let num = store.state.coverage?.rate_num, den = store.state.coverage?.rate_den
        return HStack(spacing: 6) {
            Pill(systemImage: "tag", text: m.label ?? "—")
            Pill(systemImage: "gauge.medium", text: "sev \(m.severity ?? 0)")
            Pill(systemImage: "percent", text: String(format: "%.2f", m.confidence ?? 0))
            if m.shot_extended == true { Pill(systemImage: "arrow.left.and.right", text: "whole shot") }
            Text("\(Timecode.label(m.start_frame ?? 0, num: num, den: den)) – \(Timecode.label(m.end_frame ?? 0, num: num, den: den))")
                .font(.system(size: 10)).monospacedDigit().foregroundStyle(DS.steelDim)
            if let src = m.decision_source, src != "me", (m.decision ?? "pending") != "pending" {
                Text("decided by \(src)").font(.system(size: 10)).foregroundStyle(DS.steelDim)
            }
            Spacer(minLength: 0)
            // ON THE FACTS ROW, not over the picture. An overlay control would sit on top of the
            // very pixels being judged, and the row is already the strip that describes this frame.
            let boxes = m.mask_boxes ?? []
            if store.mayShow(m), !boxes.isEmpty {
                MaskToggle(showing: store.showMasks, count: boxes.count) {
                    store.toggleMasks()
                }
            }
        }
    }

    private func decisions(_ m: MomentDTO) -> some View {
        let current = DecisionKind.of(m.decision)
        return HStack(spacing: 6) {
            ForEach(DecisionKind.allCases.filter { $0 != .pending }, id: \.rawValue) { d in
                Button {
                    Task {
                        await store.decide(m, d.rawValue)
                        store.advanceAfter(d.rawValue)
                    }
                } label: {
                    HStack(spacing: 5) {
                        Image(systemName: d.glyph).font(.system(size: 10))
                        Text(d.label).font(.system(size: 11, weight: .medium))
                        Text(d.key.uppercased()).font(.system(size: 9, weight: .semibold))
                            .foregroundStyle(current == d ? DS.graphiteText.opacity(0.7) : DS.steelDim)
                    }
                }
                .buttonStyle(SteelButtonStyle(lit: current == d))
                .help("\(d.label) — press \(d.key.uppercased())")
            }
            Spacer(minLength: 0)
            if !m.isLanguage {
                Button { store.editing = m } label: {
                    HStack(spacing: 4) {
                        Image(systemName: "rectangle.dashed").font(.system(size: 10))
                        Text("edit box").font(.system(size: 11, weight: .medium))
                    }
                }
                .buttonStyle(SteelButtonStyle(lit: false))
                .help("Move or resize the box, and carry the change through the shot")
            }
        }
    }
}

/// Creating a moment the detector never produced. Deliberately small: the expensive part of finding
/// a miss is noticing it on the strip, and a long form between noticing and recording it is how a
/// noticed miss gets forgotten.
struct ManualMomentSheet: View {
    let startFrame: Int
    let endFrame: Int
    @ObservedObject var store: AppStore
    @State private var category = "nudity"
    @State private var note = ""

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Add a moment the scan missed")
                .font(.system(size: 12, weight: .semibold))
                .foregroundStyle(DS.steelBright)
            Text("frames \(startFrame)-\(endFrame)")
                .font(.system(size: 10)).foregroundStyle(DS.steelDim)
            HStack(spacing: 6) {
                ForEach(["nudity", "violence", "sexual", "language"], id: \.self) { c in
                    Button { category = c } label: { Text(c).font(.system(size: 10)) }
                        .buttonStyle(SteelButtonStyle(lit: category == c))
                }
            }
            TextField("what is here", text: $note)
                .textFieldStyle(.roundedBorder)
                .font(.system(size: 11))
            HStack {
                Spacer()
                Button { store.addingAt = nil } label: { Text("cancel").font(.system(size: 10)) }
                    .buttonStyle(SteelButtonStyle(lit: false))
                Button {
                    Task { await store.addMoment(startFrame: startFrame, endFrame: endFrame,
                                                 category: category, note: note) }
                } label: { Text("add").font(.system(size: 10, weight: .semibold)) }
                    .buttonStyle(SteelButtonStyle(lit: true))
            }
        }
        .padding(14)
        .frame(width: 380)
        .background(DS.bgBase)
    }
}

private struct TabButton: View {
    let title: String
    let on: Bool
    let action: () -> Void
    var body: some View {
        Button(action: action) {
            Text(title).font(.system(size: 11, weight: on ? .semibold : .regular))
        }
        .buttonStyle(SteelButtonStyle(lit: on))
    }
}


// MARK: - Root

struct RootView: View {
    @StateObject private var store = AppStore()

    var body: some View {
        VStack(spacing: 0) {
            HeaderBar(store: store)

            // VISIONARY'S SHAPE: the header is fixed and everything else is one scrolling column of
            // cards, pipeline first. The previous layout refused an outer ScrollView because the
            // moment grid's own ScrollView then had unbounded height and pushed the coverage strip
            // off the bottom; ReviewScreen.bodyHeight bounds it instead, so the column may scroll.
            ScrollView {
                VStack(spacing: 16) {
                    PipelineCard(store: store)
                    FilmCard(store: store)
                    if let rows = store.state.final_checks, !rows.isEmpty {
                        FinalChecksCard(rows: rows)
                    }
                    Card(title: "Review") { ReviewScreen(store: store) }
                    // Below the review, where it is used: the bulk bar is what you reach for BEFORE
                    // working through the moments and the strip is what you reach for after, to find
                    // what never became a moment at all.
                    if !store.showLanguage, !store.showTranscript, store.state.coverage != nil {
                        CoverageStripView(
                            coverage: store.state.coverage,
                            onSeek: { frame in store.focusNear(frame: frame) },
                            onAdd: { a, b in store.addingAt = (a, b) })
                    }
                }
                .padding(20)
                .frame(maxWidth: 1080)
                .frame(maxWidth: .infinity)
            }
            // ANCHORED TO THE TOP. The moment list inside has its own ScrollViewReader keeping the
            // cursor centred, and scrollTo asks every ANCESTOR scroll view to bring the target into
            // view too — so centring row 0 on appear dragged this column to the bottom and the
            // window opened on the middle of the review card, with the pipeline and the films
            // scrolled off entirely. The pipeline being first is the whole point of the layout.
            .defaultScrollAnchor(.top)
        }
        .background(
            DS.bg.ignoresSafeArea()
        )
        .tint(Color.brand)
        .onAppear { store.start() }
        .onReceive(NotificationCenter.default.publisher(for: .expurgateKey)) { note in
            guard let key = note.object as? String else { return }
            handle(key)
        }
        // COVER BEFORE THE WINDOW GOES TO THE DOCK. Close and Cmd-Q both minimise rather than quit,
        // so clicking the Dock icon later IS "opening the app" — and it came back exactly as it
        // was left, revealed grid and all. willMiniaturize fires before the Dock thumbnail is
        // captured too, so the miniature in the Dock and in Mission Control is of the covered grid.
        .onReceive(NotificationCenter.default.publisher(for: NSWindow.willMiniaturizeNotification)) { _ in
            store.coverAll()
        }
        // PRESENTED FROM RootView, not from ReviewScreen where the other three live. SwiftUI honours
        // ONE sheet modifier per view: ReviewScreen already stacks the box editor, the add-a-film
        // browser and the manual-moment form, and a fourth simply never appeared. The x's action ran
        // — verified by temporarily pointing it at select(), which moved the selection — so the
        // button was never the problem; the presentation was.
        .sheet(item: $store.confirmingRemoval) { film in
            RemoveFilmSheet(film: film,
                            onCancel: { store.confirmingRemoval = nil },
                            onConfirm: {
                                store.confirmingRemoval = nil
                                Task { await store.removeFilm(film) }
                            })
        }
    }

    private func handle(_ key: String) {
        // ON THE TRANSCRIPT TAB ONLY THE COVER KEY WORKS. Every other bare key is a decision on the
        // moment under the cursor, and that moment is not on screen while the dialogue is.
        if store.showTranscript {
            if key == "e" { store.toggleReveal() }
            return
        }
        // The ACTIVE tab's list, with the fold applied — the same list the cursor is drawn against.
        let list = store.shownMoments
        switch key {
        case "\u{F701}", "j": store.moveCursor(1, within: list.count)
        case "\u{F700}", "k": store.moveCursor(-1, within: list.count)
        // `e` for eye. b/f/s/d/m/u are decisions and j/k move the cursor, so this is the only
        // mnemonic letter left that cannot be confused with an action on a moment.
        case "e": store.toggleReveal()
        // `p` for peek. `b` and `m` would both be better mnemonics for a mask and both are already
        // decisions — and a key that WRITES a decision must never be within a typo of one that only
        // changes what is drawn (live-caught 2026-09-24: a stray keystroke wrote `m0000 -> black_box`).
        case "p": store.toggleMasks()
        default:
            guard let kind = DecisionKind.allCases.first(where: { $0.key == key }),
                  store.cursor < list.count else { return }
            let m = list[store.cursor]
            Task {
                await store.decide(m, kind.rawValue)
                store.advanceAfter(kind.rawValue)
            }
        }
    }
}

extension Notification.Name {
    static let expurgateKey = Notification.Name("expurgate.key")
}
