import SwiftUI
import AppKit

// The window: a bar across the top that says what the pipeline is doing and holds its switch,
// every film down the left, and the selected film's page on the right (FilmPage: VidAngel's
// title page, with Start in place of Play).
//
// Until 2026-12-27 this file also held a per-moment review (a list of every flagged moment, a
// covered still, decision keys, a player). It went when the app became VidAngel's experience:
// the filters are chosen up front and the film runs straight through to its edition.

/// The window's fixed size (main.swift has why), here so the off-screen drawing has it too.
enum AppWindow {
    static let width: CGFloat = 1280
    static let height: CGFloat = 800
}

struct HeaderBar: View {
    @ObservedObject var store: AppStore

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
                // A press the engine refused says so here for a few seconds. When the engine
                // is not answering this NAMES WHERE THE APP LOOKED (2026-12-26): a blank
                // "engine offline" sends people to check a Mac that was never the target.
                let line = store.linkLine ?? store.notice ?? store.state.status_line ?? ""
                Text(line)
                    .font(.system(size: 11))
                    .foregroundStyle((store.linkLine == nil && store.notice == nil)
                                     || store.link == .looking ? DS.steel : DS.fault)
                    .lineLimit(1).truncationMode(.tail)
                    .help(line)
            }
            Spacer(minLength: 16)
            readout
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
                    .closable { store.showSettings = false }
            }
            // THE PIPELINE'S OWN SWITCH, as Activate is in Visionary. A film's Start switches it
            // on by itself (FilmPage); this is where it is switched OFF, which stops the work now
            // and hands the machine back to Visionary, and where it is switched back on to carry
            // on from where it stopped.
            // Gone while no engine answers: it would be lit "Activated" from the last answer, over
            // an engine nobody can switch (2026-12-28).
            if store.reachable {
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
            return "Switched itself off: every started film is finished. Pressing Start on a film switches it on again."
        }
        return "Work through every film that has been started, one after another. It switches itself off when they are all finished."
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

struct RootView: View {
    @StateObject private var store: AppStore
    @StateObject private var catalog: Catalog

    init() {
        let s = AppStore()
        _store = StateObject(wrappedValue: s)
        _catalog = StateObject(wrappedValue: Catalog(store: s))
    }

    var body: some View {
        VStack(spacing: 0) {
            HeaderBar(store: store)
            HStack(spacing: 0) {
                FilmsSidebar(store: store, catalog: catalog)
                MainPane(store: store, catalog: catalog)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
        .background(
            DS.bg.ignoresSafeArea()
        )
        .tint(Color.brand)
        .onAppear { store.start() }
        // A film just added is the page to be on, wherever it was added from.
        .onChange(of: store.focusKey) { catalog.open(.films) }
        .onReceive(NotificationCenter.default.publisher(for: .expurgateOpenSettings)) { _ in
            store.showSettings = true
        }
        // PRESENTED FROM RootView. SwiftUI honours ONE sheet modifier per view, and the sidebar
        // already presents the add-a-film browser.
        .sheet(item: $store.confirmingRemoval) { film in
            RemoveFilmSheet(film: film,
                            onCancel: { store.confirmingRemoval = nil },
                            onConfirm: {
                                store.confirmingRemoval = nil
                                Task { await store.removeFilm(film) }
                            })
        }
    }
}

extension Notification.Name {
    /// Settings… in the app menu. A notification because AppDelegate holds no AppStore — it is a
    /// @StateObject inside RootView.
    static let expurgateOpenSettings = Notification.Name("expurgate.openSettings")
}
