import SwiftUI

// DECIDE FIRST (user-dictated 2026-12-27): "the deciding happens before everything, then all the
// processing happens until it spits out the final file."
//
// VidAngel's list for a title needs only the title and year in the file's path, so the choices
// can be put before a single byte is downloaded: which KINDS of scene to filter and which word
// families to mute. The engine turns them into a decision on every moment (engine/plan.py), and a
// film decided this way is scanned and rendered straight through, with no review stop.
//
// One row per kind, never per moment: Saw has 93 marked stretches of graphic violence, and 93
// switches would be the review all over again. A row says how much of the film it is, which is
// the fact the choice turns on.
//
// A scene has two answers (filter, keep) and a word family has two (mute, keep). HOW a filtered
// scene is treated is not asked here, because it is not a preference: the whole screen goes
// black, and the sound goes with it only where the subtitles say nothing is being spoken or the
// sound itself is the problem (engine/dialogue.py).

struct ChoicesCard: View {
    @ObservedObject var store: AppStore
    let film: FilmDTO
    /// Nil while the film is WAITING for these choices: that card is the step itself and cannot be
    /// put away. Set when the choices were opened to look at or change, and then it has an X.
    var onClose: (() -> Void)?

    @State private var view: PlanViewDTO?
    @State private var picks: [String: String] = [:]
    @State private var loading = true
    @State private var saving = false

    private var groups: [PlanGroupDTO] { view?.groups ?? [] }
    private var scenes: [PlanGroupDTO] { groups.filter { $0.kind == "scene" } }
    private var words: [PlanGroupDTO] { groups.filter { $0.kind != "scene" } }

    private func choice(_ g: PlanGroupDTO) -> String {
        picks[g.key ?? ""] ?? g.choice ?? g.default ?? "keep"
    }

    /// The black-screen total and the muted-word total for the choices as they stand: what the
    /// edition will be, before any of it is made.
    private var outcome: String {
        let black = scenes.filter { choice($0) == "filter" }.reduce(0.0) { $0 + ($1.seconds ?? 0) }
        let muted = words.filter { choice($0) == "mute" }.reduce(0) { $0 + ($1.count ?? 0) }
        let words = "\(muted) word\(muted == 1 ? " is" : "s are") muted"
        if black > 0 && muted > 0 { return "The screen is black for up to \(Fmt.duration(black)), and \(words)." }
        if black > 0 { return "The screen is black for up to \(Fmt.duration(black)). No word is muted." }
        if muted > 0 { return "\(words.prefix(1).uppercased() + words.dropFirst()). The picture is untouched." }
        return "Nothing is filtered: the edition would be the film as it is."
    }

    var body: some View {
        Card(title: "What to filter", systemImage: "checklist",
             hint: view?.matched == true ? "from VidAngel's list, tier \(view?.tier ?? film.tier ?? "PG")" : nil,
             accessory: onClose.map { close in
                AnyView(Button(action: close) {
                    Image(systemName: "xmark").font(.system(size: 11, weight: .semibold))
                        .foregroundStyle(DS.steel).contentShape(Rectangle())
                }
                .buttonStyle(.plain).keyboardShortcut(.cancelAction).help("Close"))
             }) {
            if loading {
                HStack(spacing: 8) {
                    ProgressView().controlSize(.small).tint(DS.steelDim)
                    Text("Looking this title up on VidAngel.")
                        .font(.system(size: 11)).foregroundStyle(DS.steelDim)
                }
            } else if view == nil {
                Text("The engine could not be asked for this film's list.")
                    .font(.system(size: 11)).foregroundStyle(DS.fault)
            } else if groups.isEmpty {
                Text(view?.reason ?? "VidAngel has no list for this title. It is scanned, then stops for review.")
                    .font(.system(size: 11)).foregroundStyle(DS.steelDim)
                    .fixedSize(horizontal: false, vertical: true)
            } else {
                VStack(alignment: .leading, spacing: 14) {
                    Text(film.awaitsChoices
                         ? "Choose once, before anything is downloaded. The film is then scanned and rendered straight through, with no review stop."
                         : "These are the choices this film is made with. Changing them scans it again; every finished step is reused.")
                        .font(.system(size: 11)).foregroundStyle(DS.steel)
                        .fixedSize(horizontal: false, vertical: true)
                    HStack(alignment: .top, spacing: 28) {
                        section("Scenes", scenes,
                                note: "A filtered scene is a black screen for its length. Its sound is kept while someone is speaking and muted otherwise.")
                        section("Words", words,
                                note: "A muted word is silenced where it is said. The picture is untouched.")
                    }
                    HStack(spacing: 12) {
                        Text(outcome).font(.system(size: 11)).foregroundStyle(DS.steelDim)
                            .fixedSize(horizontal: false, vertical: true)
                        Spacer(minLength: 8)
                        Button { save() } label: {
                            HStack(spacing: 6) {
                                Image(systemName: "checkmark").font(.system(size: 11, weight: .semibold))
                                Text(saving ? "Saving" : (film.awaitsChoices ? "Use these choices" : "Save changes"))
                                    .font(.system(size: 12, weight: .semibold))
                            }
                        }
                        .buttonStyle(SteelButtonStyle(lit: true))
                        .disabled(saving)
                        .help(store.isArmed
                              ? "Save the choices. The pipeline takes the film from here."
                              : "Save the choices. The film starts when the pipeline is activated.")
                    }
                }
            }
        }
        // The tier is part of the question: it decides which words are already kept, so a tier
        // change asks again rather than showing rows that no longer apply.
        .task(id: "\(film.key)|\(film.tier ?? "")") { await load() }
    }

    private func section(_ title: String, _ rows: [PlanGroupDTO], note: String) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(title.uppercased()).font(.system(size: 9, weight: .semibold)).tracking(0.8)
                .foregroundStyle(DS.steelDim)
            if rows.isEmpty {
                Text("None on the list.").font(.system(size: 11)).foregroundStyle(DS.steelDim)
            }
            ForEach(rows) { g in row(g) }
            Text(note).font(.system(size: 10)).foregroundStyle(DS.steelDim)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 2)
        }
        .frame(maxWidth: .infinity, alignment: .topLeading)
    }

    private func row(_ g: PlanGroupDTO) -> some View {
        let scene = g.kind == "scene"
        let picked = choice(g)
        return HStack(spacing: 8) {
            VStack(alignment: .leading, spacing: 1) {
                Text(g.title ?? g.key ?? "")
                    .font(.system(size: 12, weight: .medium))
                    .foregroundStyle(picked == "keep" ? DS.steel : DS.steelBright)
                    .lineLimit(1)
                Text(amount(g, scene: scene))
                    .font(.system(size: 10)).monospacedDigit().foregroundStyle(DS.steelDim)
            }
            Spacer(minLength: 6)
            if g.locked == true {
                // Plain text, not a dimmed switch: the tier keeps these words, so there is no
                // choice here and a control that cannot be used is hidden by house rule.
                Text("kept at \(view?.tier ?? film.tier ?? "PG")")
                    .font(.system(size: 10)).foregroundStyle(DS.steelDim)
            } else {
                ForEach(g.actions ?? [], id: \.self) { a in
                    Button { picks[g.key ?? ""] = a } label: {
                        Text(label(a)).font(.system(size: 11, weight: .medium))
                            .frame(minWidth: 38)
                    }
                    .buttonStyle(SteelButtonStyle(lit: picked == a))
                }
            }
        }
        .padding(.vertical, 2)
    }

    private func label(_ action: String) -> String {
        switch action {
        case "filter": return "Filter"
        case "mute":   return "Mute"
        default:       return "Keep"
        }
    }

    private func amount(_ g: PlanGroupDTO, scene: Bool) -> String {
        let n = g.count ?? 0
        if scene {
            return "\(n) stretch\(n == 1 ? "" : "es"), \(Fmt.duration(g.seconds ?? 0)) in all"
        }
        return "\(n) time\(n == 1 ? "" : "s")"
    }

    private func load() async {
        guard let path = film.remote_path else {
            loading = false
            return
        }
        loading = true
        let got = await store.loadChoices(path: path)
        view = got
        picks = [:]
        loading = false
    }

    private func save() {
        guard let path = film.remote_path, !saving else { return }
        // EVERY open row is sent, not only the ones touched: the saved record is then what was on
        // screen when the button was pressed, and a later change to a default cannot quietly
        // change a film that was already decided.
        var out: [String: String] = [:]
        for g in groups where g.locked != true {
            if let k = g.key { out[k] = choice(g) }
        }
        saving = true
        Task {
            let ok = await store.saveChoices(path: path, groups: out)
            saving = false
            if ok { onClose?() }
        }
    }
}
