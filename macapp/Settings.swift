import SwiftUI

// THE HEADER GEAR'S POPOVER (user-dictated 2026-10-06: "add a settings section like visionary has
// and include a plex throttle toggle like what visionary has"). Visionary's SettingsPopover is the
// model, kept close on purpose so the two apps read alike: Setup on top, then "Settings" and its
// rows (title, a blurb that says what the CURRENT choice does, the switch on the right), then the
// Advanced block, then one footer line — at Visionary's 430 x 560.
//
// Everything here is UNIVERSAL. What one film is filtered to (its tier) lives on the film. These
// decide how the app shares the NAS and the machine, with ONE row that changes what an edition
// looks like: "AI summaries" (user-dictated 2026-12-27), the sentence under a black screen's
// reason. It is here and not on the film because it is not a filter: it hides and mutes nothing.

struct SettingsPopover: View {
    @ObservedObject var store: AppStore
    /// For the off-screen draw in every build (macapp/smoke): laid out flat with Advanced open,
    /// and without the Setup check, which would ask a live engine from inside a build.
    var forDrawing = false
    @State private var advanced = false

    /// The runner's own failures from its event ring — what Visionary shows as "Recent issues".
    private var issues: [EventDTO] {
        (store.state.events ?? []).filter { e in
            let k = e.kind ?? ""
            return k.hasSuffix("_failed") || k == "error" || k == "map_unusable"
        }
    }

    var body: some View {
        if forDrawing {
            rows.frame(width: 430).background(DS.bgBase)
        } else {
            ScrollView { rows }
                .frame(width: 430)
                .frame(maxHeight: 560)
                .background(DS.bgBase)
        }
    }

    private var rows: some View {
            VStack(alignment: .leading, spacing: 14) {
                SetupSection(store: store, checks: !forDrawing)
                Divider()
                Text("Settings").font(.system(size: 15, weight: .semibold)).foregroundStyle(DS.text)
                PlexThrottleRow(store: store)
                NasNetworkRow(store: store)
                EngineRow(store: store)
                // ONLY WHERE THERE IS A VISIONARY (2026-10-07): Expurgate runs completely without it,
                // and a switch for a sibling that is not on this Mac would be inert.
                if store.visionaryHere {
                    VisionaryRow(store: store)
                }
                AISummariesRow(store: store)
                SoundFillRow(store: store)
                Divider()
                // ADVANCED, as Visionary lays it out (user-dictated 2026-12-27: "any other settings
                // you find for visionary that are useful to expurgate"). ONE of its rows means
                // the same thing here: how often a failed download is tried. The rest have
                // nothing behind them: one film is worked on at a time, so there is no "Shows at
                // once", "Remux lanes" or "Download ahead"; the run switches itself off when
                // nothing is left, so there is no "Re-check interval"; the screen is never held
                // on, so there is nothing to dim. "Required adapter" and "Keep free" were here
                // for a day and went (user, 2026-12-27: "the backend of expurgate isn't even
                // this mac"): 140 W and a GB floor are one MacBook's numbers, and on the Ally a
                // charger's watts cannot be read at all. Room is worked out per film by the
                // engine instead (engine/diskroom.py), on whatever disk it is working on.
                DisclosureGroup(isExpanded: Binding(get: { advanced || forDrawing },
                                                    set: { advanced = $0 })) {
                    VStack(alignment: .leading, spacing: 14) {
                        SettingsGroupLabel(text: "When things go wrong").padding(.top, 6)
                        TriesRow(store: store)
                        // Recent failures live HERE and nowhere else, as in Visionary, and only
                        // when there are any: a clean run never shows a red line.
                        if !issues.isEmpty {
                            SettingsGroupLabel(text: "Recent issues").padding(.top, 4)
                            ForEach(Array(issues.suffix(6).reversed().enumerated()), id: \.offset) { _, e in
                                HStack(alignment: .top, spacing: 8) {
                                    Text(Fmt.clock(e.at)).monospacedDigit().foregroundStyle(DS.steelDim)
                                    Text(e.text ?? e.kind ?? "").foregroundStyle(DS.fault)
                                        .textSelection(.enabled)
                                        .fixedSize(horizontal: false, vertical: true)
                                }
                                .font(.system(size: 10, design: .monospaced))
                            }
                        }
                    }
                } label: {
                    Text("Advanced settings").font(.system(size: 13, weight: .medium)).foregroundStyle(DS.text)
                }
                Divider()
                Text("These apply to every film. What a film is filtered to lives on the film.")
                    .font(.system(size: 11)).foregroundStyle(DS.steelDim)
            }
            .padding(16)
    }
}

struct SettingsGroupLabel: View {
    let text: String
    var body: some View {
        Text(text.uppercased())
            .font(.system(size: 10, weight: .semibold)).tracking(0.6)
            .foregroundStyle(DS.steelDim)
    }
}

/// The shape every row shares: title, a blurb for the CURRENT choice, an optional "Now:" line with
/// what is actually happening, and the switch on the right.
private struct SwitchRow: View {
    let title: String
    let blurb: String
    let now: String?
    let isOn: Bool
    let onChange: (Bool) -> Void

    var body: some View {
        HStack(alignment: .top) {
            VStack(alignment: .leading, spacing: 3) {
                Text(title).font(.system(size: 13, weight: .medium)).foregroundStyle(DS.text)
                Text(blurb).font(.system(size: 11)).foregroundStyle(DS.steel)
                    .fixedSize(horizontal: false, vertical: true)
                if let now {
                    Text(now).font(.system(size: 11)).foregroundStyle(DS.steelDim)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            Spacer(minLength: 10)
            SteelSwitch(isOn: isOn, label: title, onChange: onChange)
        }
    }
}

/// Visionary's SettingRow in this app's steel: a number with a minus and a plus. `stops` is every
/// value the buttons can land on. A button with nowhere left to go is not drawn (house rule: hide
/// what is inert), and its space is kept so the number does not jump.
///
/// A PRESS SHOWS AT ONCE. saveSettings is not optimistic (a switch only ever shows what the engine
/// saved), which is right for one press and wrong for five in a row: each read the value the
/// engine had not answered with yet, so four of them did nothing. The number asked for is shown
/// and stepped from until the engine's answer to the LAST press is in.
private struct NumberRow: View {
    @ObservedObject var store: AppStore
    let title: String
    let blurb: String
    let key: String
    let value: Int
    let stops: [Int]

    @State private var asked: Int?

    private var shown: Int { asked ?? value }
    private var below: Int? { stops.last(where: { $0 < shown }) }
    private var above: Int? { stops.first(where: { $0 > shown }) }
    private var text: String { "\(shown)" }

    private func set(_ n: Int) {
        asked = n
        Task {
            await store.saveSettings([key: n])
            if asked == n { asked = nil }
        }
    }

    private func step(_ symbol: String, to target: Int?, says: String) -> some View {
        Button { if let target { set(target) } } label: {
            Image(systemName: symbol).font(.system(size: 10, weight: .semibold))
                .foregroundStyle(DS.steelBright)
                .frame(width: 22, height: 20)
                .background(RoundedRectangle(cornerRadius: DS.radiusControl, style: .continuous).fill(DS.bg4))
                .overlay(RoundedRectangle(cornerRadius: DS.radiusControl, style: .continuous)
                    .strokeBorder(DS.lineStrong, lineWidth: 1))
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .opacity(target == nil ? 0 : 1)
        .allowsHitTesting(target != nil)
        .accessibilityHidden(target == nil)
        .accessibilityLabel("\(title): \(says)")
        .help(says)
    }

    var body: some View {
        HStack(alignment: .top) {
            VStack(alignment: .leading, spacing: 3) {
                Text(title).font(.system(size: 13, weight: .medium)).foregroundStyle(DS.text)
                Text(blurb).font(.system(size: 11)).foregroundStyle(DS.steel)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: 10)
            Text(text).font(.system(size: 13, weight: .medium)).monospacedDigit()
                .foregroundStyle(DS.text)
                .accessibilityLabel("\(title): \(text)")
            HStack(spacing: 4) {
                step("minus", to: below, says: "less")
                step("plus", to: above, says: "more")
            }
        }
    }
}

/// Visionary's "Retries before skipping", for the one thing here that is retried: a download.
private struct TriesRow: View {
    @ObservedObject var store: AppStore
    private var value: Int { store.settings.download_attempts ?? 3 }

    var body: some View {
        NumberRow(store: store, title: "Download tries",
                  blurb: value == 1
                    ? "A film whose download fails is set aside at once and the run moves on to the next. Start again on its page tries it again."
                    : "A film whose download fails \(value) times in a row is set aside and the run moves on to the next. Start again on its page tries it again.",
                  key: "download_attempts", value: value, stops: Array(1...20))
    }
}

/// Visionary's PlexThrottleRow, for Expurgate's NAS traffic. The stream itself is read from the NAS's
/// stream-guard (engine/streamgate.py), the same flag the training harvest honours.
private struct PlexThrottleRow: View {
    @ObservedObject var store: AppStore
    private var on: Bool { store.settings.plex_throttle ?? true }

    /// What the gate last saw, with how long ago — the poll never asks the NAS, so this is honest
    /// about being a reading rather than a live probe.
    private var now: String? {
        guard let p = store.state.plex, let at = p.at else { return nil }
        let ago = Fmt.duration(Fmt.since(at))
        return "Last check \(ago) ago: \(p.why ?? (p.busy == true ? "streaming" : "no stream"))."
    }

    var body: some View {
        SwitchRow(
            title: "Plex throttle",
            blurb: on
                ? "While anyone is watching Plex, no film starts downloading or uploading, and a transfer already running slows to 25 MB/s, so the stream never stutters."
                : "Off: downloads and uploads run at full speed even while someone is watching Plex.",
            now: now,
            isOn: on) { v in Task { await store.saveSettings(["plex_throttle": v]) } }
    }
}

/// The sentence under a black screen's reason that says what is going on behind it, from the model
/// in worker/describer (user-dictated 2026-12-27: "make the ai summaries optional behind a swatch
/// in settings"). The engine reads the switch as each render starts, so it is the NEXT film that
/// follows it; an edition already made is not remade by flipping this.
private struct AISummariesRow: View {
    @ObservedObject var store: AppStore
    private var on: Bool { store.settings.ai_summaries ?? true }

    var body: some View {
        SwitchRow(
            title: "AI summaries",
            blurb: on
                ? "Under the reason, each black screen says in one sentence what is happening behind it, so the plot can still be followed. Applies to films rendered from now on."
                : "Off: a black screen shows only the reason it is black. Applies to films rendered from now on.",
            now: nil,
            isOn: on) { v in Task { await store.saveSettings(["ai_summaries": v]) } }
    }
}

/// What a muted word leaves behind (engine/soundfill.py; user, 2026-12-27: "you can use audio
/// outside of that block to fill it in with ai, but don't use any audio that happens at the same
/// time as the swear word"). On, the background from just before and just after the word carries
/// through the gap; off, the gap is silence, as in every edition before 2026-12-28. Read by the
/// engine as each render starts, like the summaries' switch above.
private struct SoundFillRow: View {
    @ObservedObject var store: AppStore
    private var on: Bool { store.settings.sound_fill ?? true }

    var body: some View {
        SwitchRow(
            title: "Fill muted words",
            blurb: on
                ? "Where a word is muted, the room, traffic or music behind it carries through instead of dropping to silence. The word is as gone as before: nothing from the moment it is said is used. Applies to films rendered from now on."
                : "Off: a muted word is plain silence. Applies to films rendered from now on.",
            now: nil,
            isOn: on) { v in Task { await store.saveSettings(["sound_fill": v]) } }
    }
}

/// Which link a transfer to the NAS is bound to (user-dictated 2026-10-07: "the ethernet
/// prioritization, everything visionary does") — Visionary's "NAS network" row. Three choices, so not
/// a switch: a steel segmented control, the chosen segment lit, the same inversion as SteelSwitch.
private struct NasNetworkRow: View {
    @ObservedObject var store: AppStore
    private var choice: String { store.settings.nas_network ?? "ethernet" }
    private static let options: [(key: String, label: String)] = [
        ("ethernet", "Ethernet first"), ("wifi", "Wi-Fi first"), ("ethernet_only", "Ethernet only")]

    private var blurb: String {
        switch choice {
        case "wifi":
            return "Films move over Wi-Fi when it reaches the NAS, and over the cable only when it does not."
        case "ethernet_only":
            return "Films move over the cable or not at all: with it unplugged, a download or upload waits rather than crawl over the air."
        default:
            return "Films move over the cable whenever it reaches the NAS, falling back to Wi-Fi, then to the configured route."
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("NAS network").font(.system(size: 13, weight: .medium)).foregroundStyle(DS.text)
            Text(blurb).font(.system(size: 11)).foregroundStyle(DS.steel)
                .fixedSize(horizontal: false, vertical: true)
            HStack(spacing: 4) {
                ForEach(Self.options, id: \.key) { o in
                    let lit = o.key == choice
                    Button { Task { await store.saveSettings(["nas_network": o.key]) } } label: {
                        Text(o.label)
                            .font(.system(size: 11, weight: lit ? .semibold : .regular))
                            .foregroundStyle(lit ? DS.graphiteText : DS.steel)
                            .frame(maxWidth: .infinity)
                            .padding(.vertical, 5)
                            .background(RoundedRectangle(cornerRadius: DS.radiusControl, style: .continuous)
                                .fill(lit ? DS.silverBright : DS.bg4))
                            .overlay(RoundedRectangle(cornerRadius: DS.radiusControl, style: .continuous)
                                .strokeBorder(lit ? DS.silverBright : DS.lineStrong, lineWidth: 1))
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("NAS network: \(o.label)")
                    .accessibilityValue(lit ? "selected" : "")
                }
            }
        }
    }
}

/// Where the engine is and what token it asks this app for (2026-12-26; the only way in since
/// 2026-12-27, when the app stopped starting an engine of its own: "the entire backend should be
/// on the ally, only a thin front should be on the mac"). An empty address still means loopback,
/// for an engine somebody runs on this machine by hand, and there an empty token means the one
/// the engine publishes in /api/state.
private struct EngineRow: View {
    @ObservedObject var store: AppStore
    @State private var base = ""
    @State private var token = ""
    @State private var didLoad = false
    @State private var saved = false

    private var fieldStyle: some View {
        RoundedRectangle(cornerRadius: DS.radiusControl, style: .continuous)
            .strokeBorder(DS.lineStrong, lineWidth: 1)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("Engine connection").font(.system(size: 13, weight: .medium)).foregroundStyle(DS.text)
            Text("The engine runs on another machine; this app is only its front. Its address and "
                 + "the token it asks for are saved here.")
                .font(.system(size: 11)).foregroundStyle(DS.steel)
                .fixedSize(horizontal: false, vertical: true)
            // .plain: the border is fieldStyle's. Left to the default the system drew its own
            // bezel inside it, a box in a box (seen in the smoke PNG, 2026-12-28).
            TextField("Engine address, for example http://100.64.0.10:8766", text: $base)
                .textFieldStyle(.plain)
                .font(.system(size: 11, design: .monospaced))
                .foregroundStyle(DS.text)
                .padding(.horizontal, 8).padding(.vertical, 5)
                .background(fieldStyle)
            // Never drawn in clear: whoever holds the token drives the engine, and a screenshot
            // of Settings is exactly what gets pasted into a chat (2026-12-28).
            SecureField("Token (the engine's remote_token)", text: $token)
                .textFieldStyle(.plain)
                .font(.system(size: 11, design: .monospaced))
                .foregroundStyle(DS.text)
                .padding(.horizontal, 8).padding(.vertical, 5)
                .background(fieldStyle)
            if let reachable = store.state.remote?.urls, !reachable.isEmpty {
                Text("Reachable at: " + reachable.joined(separator: ", "))
                    .font(.system(size: 10, design: .monospaced))
                    .foregroundStyle(DS.steelDim)
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
            }
            HStack(spacing: 8) {
                Button {
                    store.saveEngineAddress(base: base, token: token)
                    saved = true
                    Task {
                        try? await Task.sleep(nanoseconds: 1_500_000_000)
                        saved = false
                    }
                } label: {
                    Text(saved ? "Saved" : "Save").font(.system(size: 11, weight: .medium))
                }
                .buttonStyle(SteelButtonStyle(lit: false))
                // With nothing saved the app is not "pointed" anywhere: it only looks on this Mac,
                // where since 2026-12-27 no engine runs unless one was started by hand.
                Text(store.savedEngineBase.isEmpty
                     ? "No address saved: looking for an engine on this Mac."
                     : "This app points at \(store.engineBaseInUse)")
                    .font(.system(size: 11)).foregroundStyle(DS.steelDim)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        // Filled from what is SAVED, never from the defaults, so the empty state stays visible and
        // saving a blank does not write the default back into UserDefaults (2026-12-26).
        .onAppear {
            guard !didLoad else { return }
            base = store.savedEngineBase
            token = store.savedEngineToken
            didLoad = true
        }
    }
}

/// The yield lease, as a choice. Read by the engine at every take and renewal, and acted on at once
/// for a pass in flight (server.apply_settings).
private struct VisionaryRow: View {
    @ObservedObject var store: AppStore
    private var on: Bool { store.settings.yield_to_visionary ?? true }

    private var now: String? {
        guard store.isRunning, store.automation.current != nil else { return nil }
        return store.visionaryPaused ? "Now: Visionary is paused for this pass."
                                     : "Now: Visionary is not paused."
    }

    var body: some View {
        SwitchRow(
            title: "Pause Visionary while working",
            blurb: on
                ? "While a film is scanned or rendered, Visionary stands its upscaling down so the two never fight over the machine. It picks up again when the pass ends or you deactivate."
                : "Off: Visionary keeps upscaling while Expurgate works. Both share the CPU and GPU, and each runs slower.",
            now: now,
            isOn: on) { v in Task { await store.saveSettings(["yield_to_visionary": v]) } }
    }
}

/// Visionary's Setup group: the preflight checks, folded away once everything passes and open on its
/// own while something blocks work. Only the checks that need attention are listed — forty green
/// lines bury the one that matters.
private struct SetupSection: View {
    @ObservedObject var store: AppStore
    var checks = true
    @State private var expanded: Bool?
    @State private var checking = false

    var body: some View {
        let pf = store.preflight
        let needs = (pf?.checks ?? []).filter { $0.ok == false }
        let broken = pf?.hard_ok == false
        DisclosureGroup(isExpanded: Binding(get: { expanded ?? broken },
                                            set: { expanded = $0 })) {
            VStack(alignment: .leading, spacing: 10) {
                if pf == nil {
                    Text("Checking the tools, the detection worker, the models and the scratch disk.")
                        .font(.system(size: 11)).foregroundStyle(DS.steelDim)
                } else if needs.isEmpty {
                    Text("All \(pf?.checks?.count ?? 0) checks pass: tools, ffmpeg filters, the detection worker, models, lexicon, calibration and scratch space.")
                        .font(.system(size: 11)).foregroundStyle(DS.steel)
                        .fixedSize(horizontal: false, vertical: true)
                } else {
                    ForEach(needs) { c in CheckRow(check: c) }
                }
                Button {
                    checking = true
                    Task { await store.fetchPreflight(); checking = false }
                } label: {
                    Text(checking ? "Checking" : "Recheck everything").font(.system(size: 11, weight: .medium))
                }
                .buttonStyle(SteelButtonStyle(lit: false))
            }
            .padding(.top, 8)
        } label: {
            HStack(spacing: 8) {
                Image(systemName: broken ? "wrench.and.screwdriver" : "checkmark.seal")
                    .font(.system(size: 12))
                    .foregroundStyle(broken ? DS.fault : DS.steel)
                Text("Setup").font(.system(size: 13, weight: .semibold)).foregroundStyle(DS.text)
                Text(pf == nil ? "checking"
                     : (broken ? "needs attention"
                        : (needs.isEmpty ? "complete" : "\(needs.count) warning\(needs.count == 1 ? "" : "s")")))
                    .font(.system(size: 11)).foregroundStyle(broken ? DS.fault : DS.steelDim)
            }
        }
        // EVERY OPEN RE-CHECKS, as Visionary's Setup does: a check that broke since launch (a tool
        // uninstalled, the scratch disk filling) shows the next time anyone looks.
        .task { if checks { await store.fetchPreflight() } }
    }
}

private struct CheckRow: View {
    let check: CheckDTO

    var body: some View {
        let blocks = (check.severity ?? "fail") == "fail"
        HStack(alignment: .top, spacing: 8) {
            Image(systemName: blocks ? "xmark.octagon" : "exclamationmark.triangle")
                .font(.system(size: 11))
                .foregroundStyle(blocks ? DS.fault : DS.steel)
                .frame(width: 14)
            VStack(alignment: .leading, spacing: 2) {
                Text(check.id).font(.system(size: 11, weight: .semibold, design: .monospaced))
                    .foregroundStyle(DS.text)
                if let d = check.detail, !d.isEmpty {
                    Text(d).font(.system(size: 11)).foregroundStyle(DS.steel)
                        .fixedSize(horizontal: false, vertical: true)
                }
                if let f = check.fix, !f.isEmpty {
                    Text(f).font(.system(size: 10, design: .monospaced)).foregroundStyle(DS.steelDim)
                        .textSelection(.enabled)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
    }
}
