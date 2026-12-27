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
    // V4 (docs/VIDANGEL.md): cut decisions — the whole point of the VidAngel update. The engine
    // has accepted these since V3 (segmap.DECISIONS); until they existed here a suggested
    // "cut"/"cut+mask" card fell back to .pending, so seeded scenes opened showing "Undecided".
    case cut          = "cut"
    case cutMask      = "cut+mask"
    case pending      = "pending"

    var glyph: String {
        switch self {
        case .blackBox:    return "rectangle.inset.filled"   // a box covering part of the frame
        case .blackout:    return "rectangle.fill"           // the whole frame filled
        case .skip:        return "forward.end.fill"         // jump past it
        case .doesntCount: return "slash.circle"             // no action taken
        case .mute:        return "speaker.slash.fill"       // silenced
        case .cut:         return "scissors"                 // removed from the picture
        // V4: no cut+mask symbol exists in this macOS's set (scissors.badge.viewfinder,
        // scissors.and.rectangle and friends all verified absent 2026-12-26); the ellipsis badge
        // stands for "and the mask is on top of it".
        case .cutMask:     return "scissors.badge.ellipsis"   // removed AND covered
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
        case .cut:         return "Cut"
        case .cutMask:     return "Cut + mask"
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
    /// V4 exception: cut takes "c" and cut+mask "x" — e/p/j/k are already the cursor and reveal
    /// keys in the review flow, so the cut pair sits on the next-open home-row keys instead.
    var key: String {
        switch self {
        case .blackBox:    return "b"
        case .blackout:    return "f"
        case .skip:        return "s"
        case .doesntCount: return "d"
        case .mute:        return "m"
        case .cut:         return "c"
        case .cutMask:     return "x"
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
    /// The join cannot be trusted where it extrapolates: zones are the (lo, hi) second-pairs from
    /// align.unreliable_zones, and a single zone starting at 0 is the whole-film sentinel — no
    /// anchors at all, everything scaled. Both cases light the glyph, because both mean a cut
    /// landed there has no local evidence under it.
    private var vidAngelUnreliable: Bool {
        guard let v = store.state.vidangel, v.matched == true else { return false }
        if let z = v.zones, z.count == 1, z.first?.count == 2, (z.first?[0] ?? 1) <= 0 { return true }
        return (v.zones?.isEmpty ?? true) == false
    }
    private var vidAngelHelp: String {
        guard let v = store.state.vidangel else { return "VidAngel — not joined for this film" }
        if v.matched != true { return "VidAngel — \(v.reason ?? "not joined")" }
        let stance = vidAngelUnreliable
            ? "alignment unreliable in places"
            : "alignment holds across the film"
        return "VidAngel — \((v.title ?? "?")) (\(v.year.map(String.init) ?? "?")), \(v.seeded ?? 0) seeded, \(stance)"
    }

    var body: some View {
        HStack(spacing: 14) {
            Image(nsImage: NSApp.applicationIconImage)
                .resizable().interpolation(.high)
                .frame(width: 30, height: 30)
            VStack(alignment: .leading, spacing: 1) {
                Text("Expurgate").font(.system(size: 16, weight: .bold))
                    .foregroundStyle(DS.text)
                // WHAT IT IS DOING, in a sentence (2026-10-06, "I want to see what's happening").
                // The engine composes it, so it says the same thing the timeline does.
                Text(store.reachable
                     ? (store.state.status_line ?? "")
                     // NAME WHERE IT TRIES TO GO (2026-12-26): a blank "engine offline" sends people
                     // to check the engine on a Mac that was never the target — the address is the
                     // first thing to check when a remote connection fails.
                     : (store.isRemoteEngine
                        ? "Engine offline: the app cannot reach it at \(store.engineBaseInUse)."
                        : "Engine offline: the app cannot reach it on :8766."))
                    .font(.system(size: 11))
                    .foregroundStyle(store.reachable ? DS.steel : DS.fault)
                    .lineLimit(1).truncationMode(.tail)
                    .help(store.state.status_line ?? "")
            }
            Spacer(minLength: 16)
            readout
            RevealToggle(revealed: store.revealed,
                         individually: store.revealedIDs.count) { store.toggleReveal() }
            // THE VIDANGEL JOIN, as a disclosure beside the calibration: the join is invisible in
            // the review itself (a seeded card looks exactly like a scanned one), so this is where
            // a reviewer finds out whether the film was joined at all and, more than that, WHERE
            // the alignment is extrapolation — the fact that changes how much to trust a card.
            // Brightness carries the signal: forward while the alignment is not trustworthy, back
            // when anchors hold it (V4).
            Button { store.showVidAngel.toggle() } label: {
                Image(systemName: "sparkles")
                    .font(.system(size: 15, weight: .regular))
                    .foregroundStyle(vidAngelUnreliable ? DS.steelBright : DS.steel)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .help(vidAngelHelp)
            .popover(isPresented: $store.showVidAngel, arrowEdge: .bottom) {
                VidAngelCard(info: store.state.vidangel)
                    .padding(14).frame(width: 520)
                    .background(DS.bgBase)
            }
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
            // THE GEAR, as in Visionary: a bare glyph between the ways in and the one lit action. It
            // carries one signal by brightness — forward while a protection (Plex throttle, Pause
            // Visionary) is switched off, so that is never forgotten — and turns `fault` only when
            // Setup has a check that blocks work, the one thing here that may shout.
            Button { store.showSettings.toggle() } label: {
                Image(systemName: "gearshape.fill")
                    .font(.system(size: 15, weight: .regular))
                    .foregroundStyle(store.setupBroken ? DS.fault
                                     : (store.protectionOff ? DS.steelBright : DS.steel))
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .help(store.setupBroken ? "Settings — Setup needs attention"
                  : (store.protectionOff ? "Settings — a protection is switched off" : "Settings"))
            .popover(isPresented: $store.showSettings, arrowEdge: .bottom) {
                SettingsPopover(store: store)
            }
            // THE ONE LIT ACTION, as Activate is in Visionary — and until now it did not exist at
            // all. The engine has had /api/automation and a fully wired supervisor the whole time;
            // nothing in the app could start it, so a queued film simply sat there with no way to
            // begin its scan. Send-to-render moved to the pipeline card, where the review-to-ready
            // transition it performs actually lives, so the two are not competing on this bar.
            Button { Task { await store.setAutomation(!store.isArmed) } } label: {
                HStack(spacing: 7) {
                    Image(systemName: "power").font(.system(size: 11, weight: .bold))
                    Text(store.isArmed ? "Activated" : (store.isRunning ? "Stopping" : "Activate"))
                        .font(.system(size: 13, weight: .semibold))
                }
            }
            .buttonStyle(SteelButtonStyle(lit: store.isArmed))
            .help(activateHelp)
        }
        // Top tighter than bottom: the traffic lights overlay this bar (.fullSizeContentView) and
        // symmetric padding left them floating above the elements. Same numbers as Visionary.
        .padding(.leading, 84).padding(.trailing, 20)
        .padding(.top, 2).padding(.bottom, 14)
        .frame(maxWidth: .infinity)
        .background(DS.bg)
        .overlay(alignment: .bottom) { DS.line.frame(height: 1) }
    }

    /// The Activate button's tooltip. One place for every case (review 2026-10-07: the nested
    /// version dropped the switched-itself-off message on a Mac without Visionary, and claimed
    /// "Visionary paused" from the setting rather than from a lease actually held).
    private var activateHelp: String {
        let here = store.visionaryHere
        if store.isArmed {
            if !here { return "Working the queue. Deactivating stops the work now; Activate continues from where it stopped." }
            if store.settings.yield_to_visionary == false {
                return "Working the queue, sharing the machine with Visionary (Pause Visionary is off in Settings). Deactivating stops the work now; Activate continues from where it stopped."
            }
            if store.visionaryPaused {
                return "Working the queue, with Visionary paused while it does. Deactivating stops the work and hands Visionary back at once; Activate continues from where it stopped."
            }
            return "Working the queue. Visionary is not paused right now. Deactivating stops the work now; Activate continues from where it stopped."
        }
        if store.isRunning {
            return here
                ? "Deactivated: stopping the work in progress. Activate continues from where it stopped."
                : "Deactivated: stopping the work in progress. Activate continues from where it stopped."
        }
        if store.automation.stopped?.auto == true && (store.automation.waiting ?? 0) == 0 {
            return "Switched itself off: everything it can do on its own is done, and what is left needs you. Send to render starts it again by itself."
        }
        return "Work the queue: scan every film that needs it, then render the ones review has released. It switches itself off when only your part is left."
    }

    /// BARE TEXT, no capsule: a readout, not a control. The sentence beside the title says what
    /// the pipeline is doing; this says the one thing about the MACHINE that it does not.
    @ViewBuilder private var readout: some View {
        if store.visionaryPaused {
            HStack(spacing: 4) {
                Image(systemName: "pause.circle").font(.system(size: 10))
                Text("Visionary paused")
            }
            .font(.system(size: 12, weight: .medium))
            .foregroundStyle(DS.steelDim)
            .help("Visionary is yielding the machine to this pass. It resumes when the pass ends or you deactivate.")
        }
    }
}

/// VidAngel's pinned stats row, mirrored (2026-12-26): plain dim label, bold bright number,
/// sitting above the film band — "Filters 12/18" and "Skipped Time 4:32" over there.
private struct FilterStatsRow: View {
    let decided: Int
    let total: Int
    let skipped: String

    var body: some View {
        HStack(spacing: 16) {
            stat(label: "Filters", value: total == 0 ? "—" : "\(decided)/\(total)")
            stat(label: "Skipped Time", value: skipped)
            Spacer()
        }
    }

    private func stat(label: String, value: String) -> some View {
        HStack(spacing: 5) {
            Text(label).font(.system(size: 10)).foregroundStyle(DS.steelDim)
            Text(value).font(.system(size: 11, weight: .semibold))
                .monospacedDigit().foregroundStyle(DS.steelBright)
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

    static let listWidth: CGFloat = 280

    /// Sized so the focused frame fills the WIDTH of its pane in the 1280x800 window:
    ///
    ///   1280 − 260 (sidebar) − 40 (detail padding) − 32 (Card padding) = 948 card interior
    ///   948 − 280 (list) − 12 (spacing)                                = 656 pane width
    ///   656 / (16/9)                                                   = 369 pt of picture
    ///   + 8 spacing + 26 facts row + 8 spacing + 30 decisions          = 441
    static let bodyHeight: CGFloat = 441

    private var shown: [MomentDTO] { store.shownMoments }

    /// VidAngel's "Skipped Time", computed the way theirs is: the footage the enabled decisions
    /// REMOVE (skip / cut / cut+mask — mute and box keep the timeline, so they add nothing here),
    /// frames converted with the measured rate and printed m:ss the way their bundle prints it.
    private var skippedTime: String {
        var frames = 0
        for m in shown {
            switch DecisionKind.of(m.decision) {
            case .skip, .cut, .cutMask: frames += max(0, (m.end_frame ?? 0) - (m.start_frame ?? 0))
            default: break
            }
        }
        let n = max(1, store.state.coverage?.rate_num ?? 24000)
        let d = max(1, store.state.coverage?.rate_den ?? 1001)
        let secs = Int(Int64(frames) * Int64(d) / Int64(n))
        return String(format: "%d:%02d", secs / 60, secs % 60)
    }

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
            // THE EDITOR'S OWN CONTROLS (2026-12-26, Adam: "the tiers should be there, but
            // inside the editor as fixed presets ... just copy vidangel's current editor").
            if !store.showTranscript { EditorToolbar(store: store) }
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
                // THE VIDANGEL FILTER SCREEN, top to bottom (2026-12-26): the pinned stats row
                // ("Filters N/M", "Skipped Time m:ss"), then the flat film band, then the work
                // below it — the focused moment's trim handles and the list kept beside because a
                // short moment at film scale is sub-point wide and the band cannot answer
                // "which one is next" on its own.
                VStack(spacing: 8) {
                    FilterStatsRow(decided: shown.filter { $0.isDecided }.count,
                                   total: shown.count,
                                   skipped: skippedTime)
                    FilmTimeline(store: store, shown: shown)
                        .frame(height: 26)
                    HStack(alignment: .top, spacing: 12) {
                        VStack(spacing: 6) {
                            SegmentEditor(store: store, moment: store.focusedMoment)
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
                }
                // DEFINITE, and it has to be. The column scrolls as a whole now, and a ScrollView
                // gives its content unbounded height — so the moment list's OWN ScrollView would
                // expand to fit every row instead of scrolling, which is the exact failure that
                // pushed the coverage strip off the bottom of the window before. Giving the body a
                // fixed height bounds the inner list and lets the card size itself around it.
                // The total did NOT grow for the band: the window is 1280x800 and the 441 budget
                // was set by it, so the band and editor take their room out of the picture, which
                // FocusedMoment's .fit shrinks to — the image was never the fixed part.
                .frame(height: ReviewScreen.bodyHeight)
            }
            }
        }
        .sheet(item: $store.editing) { m in
            BoxEditor(moment: m, store: store) { store.editing = nil }
        }
        .sheet(isPresented: Binding(get: { store.addingAt != nil },
                                    set: { if !$0 { store.addingAt = nil } })) {
            if let at = store.addingAt {
                ManualMomentSheet(startFrame: at.0, endFrame: at.1, store: store)
            }
        }
    }
}

// THE EDITOR'S OWN TOOLBAR, VidAngel's arrangement (2026-12-26, Adam: "the tiers should be
// there, but inside the editor as fixed presets, and the editor itself needs to be more in
// depth and intuitive. Just copy vidangel's current editor"). Fixed tier buttons on the left —
// tiers live HERE, not only in the add sheet, because a tier is a property of a copy the engine
// re-derives pending moments under (server.py's queue "tier" action), so switching one must show
// the list change the way their preset buttons do — then the tab's category chips with their
// counts, the flattened version of VidAngel's filter tree. ONE row: every extra row takes its
// ~30pt out of the fixed 441 body budget.
private struct EditorToolbar: View {
    @ObservedObject var store: AppStore
    @State private var guideOpen = false

    var body: some View {
        HStack(spacing: 6) {
            ForEach(["G", "PG", "PG-13"], id: \.self) { t in
                let film = store.selectedFilm
                Button {
                    if let film, film.tier != t { Task { await store.setTier(film, t) } }
                } label: {
                    Text(t).font(.system(size: 10, weight: .semibold))
                }
                .buttonStyle(SteelButtonStyle(lit: film?.tier == t))
                .disabled(film == nil || film?.remote_path == nil)
                .help(TierGuide.blurb(t))
            }
            Button { guideOpen.toggle() } label: {
                Image(systemName: "info.circle").font(.system(size: 11))
            }
            .buttonStyle(SteelButtonStyle(lit: guideOpen))
            .help("What this tier cuts, category by category")
            .popover(isPresented: $guideOpen, arrowEdge: .bottom) {
                TierGuideCard(tier: store.selectedFilm?.tier ?? "PG")
            }
            Rectangle().fill(DS.steelDim).frame(width: 1, height: 14)
            ForEach(store.activeLeafOrder, id: \.self) { leaf in
                let n = store.leafCount(leaf, language: store.showLanguage)
                let on = store.activeLeafFilter.contains(leaf)
                Button { store.toggleLeaf(leaf) } label: {
                    Text("\(leaf) (\(n))").font(.system(size: 10))
                }
                .buttonStyle(SteelButtonStyle(lit: on))
                .disabled(n == 0 && !on)
                .help("Filter the list to \(leaf)")
            }
            if !store.activeLeafFilter.isEmpty {
                Button { store.clearLeafFilter() } label: {
                    Text("clear").font(.system(size: 9))
                }
                .buttonStyle(SteelButtonStyle(lit: false))
                .help("Show every category again")
            }
            Spacer()
        }
    }
}

// The breakdown itself, one click from the tier buttons — a popover rather than inline rows so
// the fixed 441pt body budget keeps every row on screen (Adam's window is 1280x800).
private struct TierGuideCard: View {
    let tier: String
    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            Text("\(tier) cuts")
                .font(.system(size: 11, weight: .semibold))
                .foregroundStyle(DS.steelBright)
            ForEach(TierGuide.lines[tier] ?? []) { line in
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    Text(line.category)
                        .font(.system(size: 9, weight: .semibold))
                        .foregroundStyle(DS.steelBright)
                    Text(line.treatment)
                        .font(.system(size: 9))
                        .foregroundStyle(DS.steelDim)
                }
            }
            Text(TierGuide.footnote)
                .font(.system(size: 9, weight: .medium))
                .foregroundStyle(DS.muted)
                .padding(.top, 3)
        }
        .padding(10)
        .frame(width: 360)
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
                    if moment.readOnlyPart {
                        // Read in the subtitles, never heard: the one language row worth a listen.
                        Image(systemName: "captions.bubble").font(.system(size: 8))
                            .help("In the subtitles, not in the transcript")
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
                } else if let url = store.movieURL(path: store.selectedFilm?.remote_path ?? "") {
                    // THE FILM ITSELF (2026-12-27): one representative frame is not enough to judge
                    // a cut, so the picture section streams the actual movie through the engine's
                    // /api/movie. The still stays as the fallback for a film whose remote_path the
                    // engine has not given back.
                    MoviePlayer(store: store, moment: m, url: url)
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                } else {
                    FilmImage(path: m.review_assets?.representative,
                              revealed: store.mayShow(m),
                              height: nil, contentMode: .fit,
                              caption: m.label,
                              masks: store.showMasks ? (m.mask_boxes ?? []) : [],
                              onReveal: { store.reveal(m) },
                              store: store)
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
            // THE SUBTITLE LINE it was read in (2026-10-07), and — for a word read but never heard —
            // how it was placed, so the reviewer knows to listen before trusting the mute's position.
            if let sub = m.subtitle, let line = sub.text, !line.isEmpty {
                Text("\u{201C}\(line)\u{201D}")
                    .font(.system(size: 12)).foregroundStyle(DS.steel)
                    .multilineTextAlignment(.center).lineLimit(3)
                    .padding(.horizontal, 20)
                if m.readOnlyPart {
                    Text(sub.refined == true
                         ? "Not in the transcript. Heard when that line was played again, so the mute is placed on the word."
                         : (sub.reheard == true
                            ? "Not in the transcript, and not found when the line was played again: placed \(sub.how ?? "from the subtitle"). Listen before deciding."
                            : "Not in the transcript: placed \(sub.how ?? "from the subtitle"). The line was not played again. Listen before deciding."))
                        .font(.system(size: 10)).foregroundStyle(DS.steelDim)
                        .multilineTextAlignment(.center).padding(.horizontal, 24)
                }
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
            if m.isLexiconLanguage {
                // Heard, read, or both: brightness and glyph, never hue.
                Pill(systemImage: m.readOnlyPart ? "captions.bubble" : (m.read ? "checkmark.bubble" : "waveform"),
                     text: m.readOnlyPart ? (m.heard ? "partly subtitles only" : "subtitles only")
                         : (m.read ? "heard + subtitles" : "heard only"))
            }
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
            // LAYOUT C (2026-10-06): every film down the left with what it is doing, the selected
            // film on the right — its step timeline first, its review under it.
            HStack(spacing: 0) {
                FilmsSidebar(store: store)
                FilmDetail(store: store)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
        .background(
            DS.bg.ignoresSafeArea()
        )
        .tint(Color.brand)
        .onAppear { store.start() }
        .onReceive(NotificationCenter.default.publisher(for: .expurgateOpenSettings)) { _ in
            store.showSettings = true
        }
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
        // NO REVIEW ON SCREEN, NO DECISIONS. A focused film with no moments drawn (unscanned, or
        // the select still in flight) would otherwise let a bare key decide a moment of the
        // engine's OTHER selected film, out of sight.
        guard store.reviewMatchesFocus else {
            if key == "e" { store.toggleReveal() }
            return
        }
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
        // `e` for eye. b/f/s/d/m/c/x/u are decisions and j/k move the cursor, so this is the only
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
    /// Settings… in the app menu. A notification because AppDelegate holds no AppStore — it is a
    /// @StateObject inside RootView — the same route the bare decision keys take.
    static let expurgateOpenSettings = Notification.Name("expurgate.openSettings")
}
