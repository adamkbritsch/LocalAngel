import AppKit
import SwiftUI
import ServiceManagement

// Forked from Visionary's main.swift. The window geometry, the appliance lifecycle and the
// hand-built menu are deliberately identical — those are solved problems and re-deriving them
// would only reintroduce bugs Visionary already paid for.

final class AppDelegate: NSObject, NSApplicationDelegate, NSMenuDelegate, NSWindowDelegate {
    /// FIXED at 1280x800 (2026-10-06, the live-pipeline redesign; Adam: "just make sure it's a
    /// fixed size"). Visionary's 1080x620 held one column of cards; this window holds a 260 pt
    /// sidebar of films beside the selected film's timeline and review, and the review frame keeps
    /// its full pane width (ReviewScreen.bodyHeight). 800 tall leaves the folded timeline and the
    /// whole review above the fold, and still clears the 16" panel's usable height comfortably.
    static let windowWidth: CGFloat = 1280
    static let windowHeight: CGFloat = 800

    var window: NSWindow!
    var engine: Process?
    var quitItem: NSMenuItem?

    func applicationDidFinishLaunching(_ note: Notification) {
        startEngine()
        buildMenu()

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

        // Single-key decisions. A local monitor rather than SwiftUI .keyboardShortcut so a plain
        // letter works without a modifier — and it is gated on the responder NOT being a text
        // field, or typing in a search box would fire decisions.
        NSEvent.addLocalMonitorForEvents(matching: .keyDown) { event in
            if NSApp.keyWindow?.firstResponder is NSTextView { return event }
            guard let chars = event.charactersIgnoringModifiers, !chars.isEmpty,
                  !event.modifierFlags.contains(.command) else { return event }
            // Bare keys are decisions on the review list, so only the MAIN window's keys reach it:
            // a key pressed in a sheet or any other window must never write a black box behind it.
            guard event.window === NSApp.mainWindow || event.window === self.window else { return event }
            NotificationCenter.default.post(name: .expurgateKey, object: chars.lowercased())
            return nil
        }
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

    // MARK: - engine

    private func startEngine() {
        let res = Bundle.main.resourcePath ?? ""
        let server = res + "/engine/dashboard/server.py"
        guard FileManager.default.fileExists(atPath: server) else { return }
        // Kill a stale server first; bracket-regex so pkill cannot match this very process
        // (a plain -f pattern self-matches and takes the app down with it).
        //
        // THE PATTERN MUST STAY NARROW. Visionary spawns its engine from the same relative path and
        // clears stale ones with the same tool, so a pattern of just "dashboard/server[.]py" matches
        // BOTH apps. Running exactly that by hand on 2026-09-23 took Visionary's server down while
        // its app kept running, which reads as a crash and is not one. The "discretion" segment is
        // what keeps this app's cleanup inside this app, and -i is there because the bundle path is
        // "Expurgate.app" — without it, an app installed to /Applications (no lowercase
        // "discretion" anywhere in the path) would silently stop cleaning up after itself.
        let pkill = Process()
        pkill.executableURL = URL(fileURLWithPath: "/usr/bin/pkill")
        pkill.arguments = ["-f", "-i", "expurgate.*dashboard/server[.]py"]
        try? pkill.run()
        pkill.waitUntilExit()

        // ISOLATED (2026-10-06). Visionary now grants its yield lease only to the engine this signed
        // app launched, so nothing from outside the bundle may run inside it: `-I` drops
        // PYTHONPATH, PYTHONSTARTUP and the user site-packages, and the environment is rebuilt from
        // nothing rather than inherited. Every tool the engine runs is an absolute path
        // (versions.py), so PATH only has to carry the system directories and Homebrew's; HOME is
        // what finds ~/.expurgate and the worker's model caches.
        let inherited = ProcessInfo.processInfo.environment
        var env: [String: String] = [
            "PATH": "/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin",
            "HOME": NSHomeDirectory(),
            "LANG": "en_US.UTF-8",
        ]
        for key in ["USER", "LOGNAME", "TMPDIR"] {
            if let v = inherited[key] { env[key] = v }
        }
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        p.arguments = ["-I", server]
        p.environment = env
        p.currentDirectoryURL = URL(fileURLWithPath: res + "/engine/dashboard")
        try? p.run()
        engine = p                        // a CHILD of the app, so it inherits any TCC grants
    }

    func applicationWillTerminate(_ note: Notification) {
        engine?.terminate()
    }

    // MARK: - lifecycle

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        sender.miniaturize(nil)          // appliance behaviour: close means hide
        return false
    }

    /// Clicking the Dock icon of a minimised appliance brings the window back — CENTRED again,
    /// as Visionary does it. Without this handler the app had no reopen path of its own at all and
    /// the window came back wherever it had been left. It matters more here than in Visionary:
    /// close and Cmd-Q both minimise, so the Dock icon is the ordinary way back in, and that is
    /// precisely the "opening the app" moment the frame cover exists for.
    func applicationShouldHandleReopen(_ app: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if !flag {
            if let w = window { Self.centreOnScreen(w) }
            window?.makeKeyAndOrderFront(nil)
            window?.deminiaturize(nil)
        }
        return true
    }

    func applicationShouldTerminate(_ app: NSApplication) -> NSApplication.TerminateReply {
        // A real logout/restart/shutdown carries kAEQuitReason ('why?'). Without this check the
        // app blocks every shutdown, because ⌘Q is wired to minimise.
        let why: AEKeyword = 0x7768793F
        if let ev = NSAppleEventManager.shared().currentAppleEvent,
           ev.attributeDescriptor(forKeyword: why) != nil {
            return .terminateNow
        }
        // QUITS FOR REAL when the pipeline is off (user-dictated 2026-10-07: "the app should be able
        // to fully close if the pipeline is deactivated"). While it is working, Quit still hides to
        // the Dock, so a stray Cmd-Q cannot kill a scan; Deactivate first and Quit closes everything.
        if !PipelineStatus.working {
            stopEngine()
            return .terminateNow
        }
        window?.miniaturize(nil)
        return .terminateCancel
    }

    /// The engine is a child of the app but does not die with it on its own — a quit app used to
    /// leave its server running. Terminate, give it a moment, then make sure.
    private func stopEngine() {
        if let p = engine, p.isRunning {
            p.terminate()
            let deadline = Date().addingTimeInterval(3)
            while p.isRunning && Date() < deadline { usleep(50_000) }
            if p.isRunning { kill(p.processIdentifier, SIGKILL) }
        }
        let pkill = Process()
        pkill.executableURL = URL(fileURLWithPath: "/usr/bin/pkill")
        pkill.arguments = ["-f", "-i", "expurgate.*dashboard/server[.]py"]
        try? pkill.run()
        pkill.waitUntilExit()
    }

    /// The Quit item says what it will do: quit when the pipeline is off, hide while it works.
    func menuNeedsUpdate(_ menu: NSMenu) {
        if let item = quitItem {
            item.title = PipelineStatus.working ? "Close to Dock" : "Quit Expurgate"
        }
    }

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
        quitItem = appMenu.addItem(withTitle: "Quit Expurgate", action: #selector(NSApplication.terminate(_:)),
                        keyEquivalent: "q")
        appMenu.delegate = self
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
