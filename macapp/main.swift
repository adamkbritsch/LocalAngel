import AppKit
import SwiftUI

// Forked from Visionary's main.swift. The window geometry and the hand-built menu are
// deliberately identical — those are solved problems and re-deriving them would only
// reintroduce bugs Visionary already paid for.
//
// A THIN FRONT, AND NOTHING ELSE (user-dictated 2026-12-27: "the entire backend should be on
// the ally, only a thin front should be on the mac"). This app starts no engine, carries none
// in its bundle and stops none: it shows the engine at the address in Settings and sends it
// what is pressed (Store.swift). Until that day it launched its own copy of the engine from
// its Resources on every start, so a Mac whose app pointed at the Ally still ran a second
// engine beside it, with a queue of its own that nothing showed.

final class AppDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate {
    /// FIXED at 1280x800 (2026-10-06, the live-pipeline redesign; Adam: "just make sure it's a
    /// fixed size"). Visionary's 1080x620 held one column of cards; this window holds a 260 pt
    /// sidebar of films beside the selected film's timeline and review, and the review frame keeps
    /// its full pane width (ReviewScreen.bodyHeight). 800 tall leaves the folded timeline and the
    /// whole review above the fold, and still clears the 16" panel's usable height comfortably.
    static let windowWidth = AppWindow.width
    static let windowHeight = AppWindow.height

    var window: NSWindow!

    func applicationDidFinishLaunching(_ note: Notification) {
        buildMenu()
        // Room for VidAngel's posters (about 80 KB each, thousands of titles).
        URLCache.shared = URLCache(memoryCapacity: 32 << 20, diskCapacity: 256 << 20)

        let w = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: Self.windowWidth, height: Self.windowHeight),
            styleMask: [.titled, .closable, .miniaturizable],
            backing: .buffered, defer: false)
        w.title = "Expurgate"
        // The app's own header IS the title bar, as in Visionary — and as in Visionary the content
        // runs up UNDER the traffic lights, which is what lets the HeaderBar sit on their line
        // instead of below a band of dead space. The bar pads its leading edge to clear them.
        w.styleMask.insert(.fullSizeContentView)
        w.titlebarAppearsTransparent = true
        w.titleVisibility = .hidden
        w.appearance = NSAppearance(named: .darkAqua)
        w.collectionBehavior = [.fullScreenNone]
        w.standardWindowButton(.zoomButton)?.isHidden = true
        w.isReleasedWhenClosed = false
        w.contentView = NSHostingView(rootView: RootView())
        w.delegate = self
        // Deliberately NO setFrameAutosaveName: a fixed-size appliance window should open in the
        // same place every time rather than wherever it was last dragged.
        Self.centreOnScreen(w)
        w.makeKeyAndOrderFront(nil)
        window = w

        NSApp.setActivationPolicy(.regular)
        NSApp.activate(ignoringOtherApps: true)
    }

    /// Splits the difference between literal centre and where a window actually looks centred.
    ///
    /// VISIONARY'S EXACT RULE, and the fork had quietly drifted from it. Centring in the VISIBLE
    /// frame alone puts a window optically high, because the visible frame is the screen minus a
    /// short menu bar at the top and a tall Dock at the bottom — on this machine 33 pt against 64 —
    /// so its midpoint sits above the screen's own. Centring in the literal screen frame instead
    /// ignores both and sits low. The average of the two is what actually reads as centred, and it
    /// is why Visionary's window sits a little below where a naive centre would put it.
    ///
    /// The fork had substituted a single 0.58 factor against the visible frame, which is the same
    /// idea aimed the wrong way: at 1080x880 here it landed the window 19 pt HIGHER than Visionary's
    /// rule, not lower. `w.screen ?? NSScreen.main` rather than NSScreen.main alone, so a window
    /// already on the second display is centred on THAT one.
    static func centreOnScreen(_ w: NSWindow) {
        guard let sc = w.screen ?? NSScreen.main else { return }
        let f = w.frame
        let literal = NSPoint(x: sc.frame.midX - f.width / 2,
                              y: sc.frame.midY - f.height / 2)
        let usable = NSPoint(x: sc.visibleFrame.midX - f.width / 2,
                             y: sc.visibleFrame.midY - f.height / 2)
        w.setFrameOrigin(NSPoint(x: ((literal.x + usable.x) / 2).rounded(),
                                 y: ((literal.y + usable.y) / 2).rounded()))
    }

    // MARK: - lifecycle

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        sender.miniaturize(nil)          // appliance behaviour: close means hide
        return false
    }

    /// Clicking the Dock icon of a minimised appliance brings the window back — CENTRED again,
    /// as Visionary does it. Without this handler the app had no reopen path of its own at all and
    /// the window came back wherever it had been left. Closing the window minimises, so the
    /// Dock icon is the ordinary way back in.
    func applicationShouldHandleReopen(_ app: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if !flag {
            if let w = window { Self.centreOnScreen(w) }
            window?.makeKeyAndOrderFront(nil)
            window?.deminiaturize(nil)
        }
        return true
    }

    // QUIT ALWAYS QUITS. While this app ran the engine, Quit hid to the Dock during a scan so a
    // stray Cmd-Q could not kill it, and quit for real only with the pipeline off (user-dictated
    // 2026-10-07). The pipeline is on another machine now and closing its front stops nothing
    // there, so there is nothing left to protect: no applicationShouldTerminate, the default.

    /// The window first, as Visionary's openSettings does: the app lives minimised, and a popover
    /// anchored to a gear on a hidden window shows nothing. A window coming back from the Dock is
    /// given a moment to finish animating before the popover is asked for.
    @objc func openSettings() {
        let wasHidden = window?.isMiniaturized == true || window?.isVisible != true
        window?.deminiaturize(nil)
        window?.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        DispatchQueue.main.asyncAfter(deadline: .now() + (wasHidden ? 0.4 : 0)) {
            NotificationCenter.default.post(name: .expurgateOpenSettings, object: nil)
        }
    }

    // MARK: - menu

    private func buildMenu() {
        let main = NSMenu()

        let appItem = NSMenuItem()
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "About Expurgate", action: nil, keyEquivalent: "")
        appMenu.addItem(.separator())
        // Cmd-, as everywhere on the Mac, and as in Visionary. The bare-key monitor lets every
        // Command chord through, so this reaches the menu.
        appMenu.addItem(withTitle: "Settings\u{2026}", action: #selector(openSettings),
                        keyEquivalent: ",").target = self
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "Quit Expurgate", action: #selector(NSApplication.terminate(_:)),
                        keyEquivalent: "q")
        appItem.submenu = appMenu
        main.addItem(appItem)

        // THE LOAD-BEARING EDIT MENU. An app that installs its own NSApp.mainMenu must supply
        // these with target = nil so AppKit routes them down the responder chain. Without them
        // PASTE DOES NOT WORK IN ANY TEXT FIELD — Visionary learned this the hard way.
        let editItem = NSMenuItem()
        let edit = NSMenu(title: "Edit")
        for (title, sel, key) in [
            ("Undo", #selector(UndoManager.undo), "z"),
            ("Redo", #selector(UndoManager.redo), "Z"),
        ] { edit.addItem(withTitle: title, action: sel, keyEquivalent: key).target = nil }
        edit.addItem(.separator())
        for (title, sel, key) in [
            ("Cut", #selector(NSText.cut(_:)), "x"),
            ("Copy", #selector(NSText.copy(_:)), "c"),
            ("Paste", #selector(NSText.paste(_:)), "v"),
            ("Select All", #selector(NSText.selectAll(_:)), "a"),
        ] { edit.addItem(withTitle: title, action: sel, keyEquivalent: key).target = nil }
        editItem.submenu = edit
        main.addItem(editItem)

        NSApp.mainMenu = main
    }
}

let delegate = AppDelegate()
MainActor.assumeIsolated {
    let app = NSApplication.shared
    // NSApplication.delegate is WEAK — a local would be released immediately.
    objc_setAssociatedObject(app, "expurgate.delegate", delegate, .OBJC_ASSOCIATION_RETAIN)
    app.delegate = delegate
    app.run()
}
