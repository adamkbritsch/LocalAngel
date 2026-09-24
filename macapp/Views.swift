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

// MARK: - Queue

struct QueueCard: View {
    @ObservedObject var store: AppStore

    var body: some View {
        Card(title: "Queue") {
            VStack(alignment: .leading, spacing: 10) {
                let films = store.state.queue ?? []
                let cap = store.state.max_queue ?? 5
                if films.isEmpty {
                    Text("No films queued")
                        .font(.system(size: 12))
                        .foregroundStyle(DS.steelDim)
                } else {
                    ForEach(films) { film in
                        QueueRow(film: film,
                                 selected: film.fingerprint == store.state.selected,
                                 onSelect: { Task { await store.select(film) } },
                                 onSubmit: { Task { await store.submitReview(film) } },
                                 onRemove: { Task { await store.removeFilm(film) } },
                                 onTier: { t in Task { await store.setTier(film, t) } })
                    }
                }
                Text("\(films.count) of \(cap)")
                    .font(.system(size: 11))
                    .foregroundStyle(DS.steelDim.opacity(0.8))
            }
        }
    }
}

private struct QueueRow: View {
    let film: FilmDTO
    let selected: Bool
    let onSelect: () -> Void
    let onSubmit: () -> Void
    let onRemove: () -> Void
    let onTier: (String) -> Void

    /// SUBMITTING IS THE STEP THE WHOLE DESIGN TURNS ON, and it had no control at all: the app
    /// could scan a film and review it and never render it. Pass 2 is driven by a durable work
    /// list that a separate daemon drains, and the only thing that puts a film on that list is a
    /// submitted review — which is also what lets Pass 2 run while the next film is being
    /// reviewed. Offered only when the film is actually ready, because a submit that silently does
    /// nothing teaches the user that the button is decorative.
    private var canSubmit: Bool {
        (film.state ?? "") == "awaiting_review" && film.undecided == 0
    }

    private var submitBlockedReason: String? {
        guard (film.state ?? "") == "awaiting_review" else { return nil }
        return film.undecided > 0 ? "\(film.undecided) still to decide" : nil
    }

    var body: some View {
        Button(action: onSelect) {
            HStack(spacing: 10) {
                PulseDot(color: selected ? DS.steelBright : DS.steelDim)
                VStack(alignment: .leading, spacing: 2) {
                    MarqueeText(text: film.display, size: 12, weight: .medium)
                        .foregroundStyle(selected ? DS.steelBright : DS.steel)
                    HStack(spacing: 6) {
                        Pill(systemImage: "slider.horizontal.3", text: film.tier ?? "PG")
                        Pill(systemImage: "circle.dashed", text: stateLabel)
                        if film.undecided > 0 {
                            Pill(systemImage: "questionmark.circle", text: "\(film.undecided) to review")
                        }
                        if let dv = film.dv_profile {
                            Pill(systemImage: "sparkles.tv", text: "DV \(dv)")
                        }
                    }
                    // The reason, not just the word. A film that says "failed" and nothing else is
                    // a dead end for anyone trying to fix it, and the scan already wrote down why.
                    if let note = film.note, !note.isEmpty {
                        Text(note)
                            .font(.system(size: 9))
                            .foregroundStyle(film.state == "failed" ? DS.fault : DS.steelDim)
                            .lineLimit(2)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                Spacer()
            }
            .padding(.vertical, 4)
        }
        .buttonStyle(.plain)
        .overlay(alignment: .trailing) { controls }
    }

    /// Hidden rather than disabled, per the house rule — and each is hidden for its own reason.
    /// A tier change re-derives the film's suggestions, so it is offered only before a scan has
    /// happened; removing a film mid-render would orphan the work in flight.
    @ViewBuilder private var controls: some View {
        HStack(spacing: 6) {
            if let why = submitBlockedReason {
                Text(why).font(.system(size: 9)).foregroundStyle(DS.steelDim)
            }
            if canSubmit {
                Button(action: onSubmit) {
                    Text("send to render").font(.system(size: 10, weight: .semibold))
                }
                .buttonStyle(SteelButtonStyle(lit: true))
            }
            if (film.state ?? "") == "unscanned" {
                Menu {
                    ForEach(["G", "PG", "PG-13"], id: \.self) { t in
                        Button(t) { onTier(t) }
                    }
                } label: {
                    Text("tier").font(.system(size: 10))
                }
                .menuStyle(.borderlessButton).fixedSize()
            }
            if !["pass1_running", "pass2_running"].contains(film.state ?? "") {
                Button(action: onRemove) {
                    Image(systemName: "minus.circle").font(.system(size: 11))
                }
                .buttonStyle(SteelButtonStyle(lit: false))
            }
        }
    }

    private var stateLabel: String {
        switch film.state ?? "" {
        case "pass1_queued":     return "queued"
        case "pass1_running":    return "scanning"
        case "awaiting_review":  return "review"
        case "ready_for_pass_2": return "ready"
        case "pass2_running":    return "rendering"
        case "done":             return "done"
        case "failed":           return "failed"
        default:                 return film.state ?? "—"
        }
    }
}

// MARK: - Review

struct ReviewScreen: View {
    @ObservedObject var store: AppStore


    private var shown: [MomentDTO] {
        store.showLanguage ? store.languageMoments : store.visualMoments
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: 8) {
                TabButton(title: "Visual (\(store.visualMoments.count))",
                          on: !store.showLanguage) { store.showLanguage = false; store.cursor = 0 }
                TabButton(title: "Language (\(store.languageMoments.count))",
                          on: store.showLanguage) { store.showLanguage = true; store.cursor = 0 }
                Spacer()
                DecisionPalette()
            }
            // Bulk sits ABOVE the grid, coverage BELOW it. That is not decoration: the bar is
            // what you use before working through the cards, and the strip is what you use after,
            // to find what never became a card at all.
            if !store.showLanguage { BulkBar(store: store) }
            if shown.isEmpty {
                Text("Nothing to review")
                    .font(.system(size: 12))
                    .foregroundStyle(DS.steelDim)
                    .frame(maxWidth: .infinity, alignment: .center)
                    .padding(.vertical, 40)
            } else {
                ScrollViewReader { proxy in
                    ScrollView {
                        LazyVGrid(columns: [GridItem(.adaptive(minimum: 240), spacing: 12)],
                                  spacing: 12) {
                            ForEach(Array(shown.enumerated()), id: \.element.identity) { idx, m in
                                MomentCard(moment: m, focused: idx == store.cursor, store: store)
                                    .id(idx)
                                    .onTapGesture { store.cursor = idx }
                            }
                        }
                        .padding(.vertical, 2)
                    }
                    .onChange(of: store.cursor) { _, new in
                        withAnimation(.easeOut(duration: 0.15)) { proxy.scrollTo(new, anchor: .center) }
                    }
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

/// The legend. Also the build-time check that every glyph resolves: an unknown SF Symbol name
/// renders blank instead of failing, so a wrong one would ship as an invisible control.
private struct DecisionPalette: View {
    var body: some View {
        HStack(spacing: 10) {
            ForEach(DecisionKind.allCases.filter { $0 != .pending }, id: \.rawValue) { d in
                HStack(spacing: 3) {
                    Image(systemName: d.glyph).font(.system(size: 10))
                    Text(d.key.uppercased()).font(.system(size: 9, weight: .semibold))
                }
                .foregroundStyle(DS.steelDim)
            }
        }
    }
}

struct MomentCard: View {
    let moment: MomentDTO
    let focused: Bool
    @ObservedObject var store: AppStore

    private var decision: DecisionKind { DecisionKind.of(moment.decision) }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            ZStack(alignment: .topTrailing) {
                // The card stays fully WORKABLE while covered — label, severity, confidence and the
                // decision glyph are metadata, not pixels — so a card can be judged and decided
                // without uncovering it at all. Only the frame itself waits to be asked for.
                FilmImage(path: moment.review_assets?.representative,
                          revealed: store.mayShow(moment),
                          caption: moment.text ?? moment.label,
                          onReveal: { store.reveal(moment) })
                Image(systemName: decision.glyph)
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(decision.tone)
                    .padding(5)
            }
            VStack(alignment: .leading, spacing: 3) {
                Text(moment.text ?? moment.label ?? "—")
                    .font(.system(size: 11, weight: .medium))
                    .foregroundStyle(focused ? DS.steelBright : DS.steel)
                    .lineLimit(1)
                HStack(spacing: 5) {
                    Pill(systemImage: "gauge.medium", text: "sev \(moment.severity ?? 0)")
                    Pill(systemImage: "percent", text: String(format: "%.2f", moment.confidence ?? 0))
                    if moment.shot_extended == true { Pill(systemImage: "arrow.left.and.right", text: "shot") }
                }
            }
        }
        .padding(8)
        .background(
            RoundedRectangle(cornerRadius: DS.radiusCard, style: .continuous)
                .fill(Color.white.opacity(focused ? 0.07 : 0.03))
        )
        .overlay(
            RoundedRectangle(cornerRadius: DS.radiusCard, style: .continuous)
                .strokeBorder(focused ? DS.steelBright.opacity(0.5) : Color.white.opacity(0.06),
                              lineWidth: focused ? 1.5 : 1)
        )
    }
}

// MARK: - Root

struct RootView: View {
    @StateObject private var store = AppStore()

    var body: some View {
        VStack(spacing: 0) {
            HStack {
                Text("Discretion")
                    .font(.system(size: 14, weight: .semibold))
                    .foregroundStyle(DS.badge)
                Spacer()
                if !store.reachable {
                    Pill(systemImage: "bolt.horizontal.circle", text: "engine offline")
                } else if store.state.visionary_held == true {
                    Pill(systemImage: "pause.circle", text: "Visionary held")
                }
                // In the title bar, not on the review screen: it answers "can this window show me
                // nudity right now", which is a property of the WINDOW, and it has to be true
                // wherever you are when you want to check it.
                RevealToggle(revealed: store.revealed,
                             individually: store.revealedIDs.count) { store.toggleReveal() }
            }
            .padding(.horizontal, 16)
            .padding(.vertical, 10)

            // NO OUTER SCROLL VIEW. The window is a fixed 1080x620 appliance pane, and wrapping
            // the whole column in one gave the moment grid's own ScrollView an unbounded height:
            // it expanded to fit every card, which pushed the coverage strip below the fold where
            // it could only be reached by scrolling past the entire grid. That is precisely
            // backwards — the strip is the one instrument that shows what the grid CANNOT, because
            // a region the detector missed never becomes a card at all. So the grid scrolls inside
            // its card and the strip is pinned to the bottom of the window, always visible.
            VStack(alignment: .leading, spacing: 14) {
                QueueCard(store: store)
                    .overlay(alignment: .topTrailing) {
                        // Hidden at five, not disabled: worklist refuses a sixth and an inert
                        // control that looks live is the house rule's specific complaint.
                        if (store.state.queue?.count ?? 0) < (store.state.max_queue ?? 5) {
                            Button { store.addingFilm = true } label: {
                                HStack(spacing: 4) {
                                    Image(systemName: "plus").font(.system(size: 10))
                                    Text("add a film").font(.system(size: 10))
                                }
                            }
                            .buttonStyle(SteelButtonStyle(lit: true))
                            .padding(14)
                        }
                    }
                CalibrationCard(calibration: store.state.calibration)
                    .padding(.horizontal, 2)
                Card(title: "Review") { ReviewScreen(store: store) }
            }
            .padding(.horizontal, 16)
            .frame(maxWidth: 1080, maxHeight: .infinity, alignment: .top)

            if !store.showLanguage, store.state.coverage != nil {
                CoverageStripView(
                    coverage: store.state.coverage,
                    onSeek: { frame in store.focusNear(frame: frame) },
                    onAdd: { a, b in store.addingAt = (a, b) })
                    .padding(.horizontal, 16)
                    .padding(.bottom, 12)
                    .padding(.top, 4)
            }
        }
        .background(
            LinearGradient(colors: [DS.bgTop, DS.bgBase, DS.bgBottom],
                           startPoint: .top, endPoint: .bottom).ignoresSafeArea()
        )
        .tint(Color.brand)
        .onAppear { store.start() }
        .onReceive(NotificationCenter.default.publisher(for: .discretionKey)) { note in
            guard let key = note.object as? String else { return }
            handle(key)
        }
    }

    private func handle(_ key: String) {
        // The ACTIVE tab's list, not always the visual one — see AppStore.showLanguage.
        let list = store.showLanguage ? store.languageMoments : store.visualMoments
        switch key {
        case "\u{F701}", "j": store.moveCursor(1, within: list.count)
        case "\u{F700}", "k": store.moveCursor(-1, within: list.count)
        // `e` for eye. b/f/s/d/m/u are decisions and j/k move the cursor, so this is the only
        // mnemonic letter left that cannot be confused with an action on a moment.
        case "e": store.toggleReveal()
        default:
            guard let kind = DecisionKind.allCases.first(where: { $0.key == key }),
                  store.cursor < list.count else { return }
            let m = list[store.cursor]
            Task {
                await store.decide(m, kind.rawValue)
                store.moveCursor(1, within: list.count)
            }
        }
    }
}

extension Notification.Name {
    static let discretionKey = Notification.Name("discretion.key")
}
