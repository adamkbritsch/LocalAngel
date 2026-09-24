import AppKit
import SwiftUI
import ServiceManagement

// Forked from Visionary's main.swift. The window geometry, the appliance lifecycle and the
// hand-built menu are deliberately identical — those are solved problems and re-deriving them
// would only reintroduce bugs Visionary already paid for.

final class AppDelegate: NSObject, NSApplicationDelegate, NSMenuDelegate, NSWindowDelegate {
    /// 1080 wide, as Visionary is. Everything below is derived FROM that width rather than chosen.
    static let windowWidth: CGFloat = 1080

    /// Tall enough that the focused frame fills the WIDTH of its own pane instead of being pinched
    /// by the pane's height. Derived, not eyeballed:
    ///
    ///   1080 window − 32 (RootView horizontal padding) − 32 (Card padding)   = 1016 card interior
    ///   1016 − 300 (moment list) − 12 (HStack spacing)                       =  704 pane width
    ///   704 / (16/9)                                                         =  396 pt of picture
    ///
    /// At 620 the pane gave the picture 138 pt, so a 16:9 frame came out 245 pt wide in a 704 pt
    /// pane — height-bound, a third of the room it had. +258 pt hands the whole deficit to the
    /// picture, because the review card is the only thing in the column that takes maxHeight
    /// .infinity. 878 rounds to 880. A 2.40:1 scope frame becomes width-bound with ~100 pt to
    /// spare, which is the correct way round: every frame now fills the pane's width.
    ///
    /// The ceiling is the screen, not taste — 880 + the titlebar is 908 against 1020 pt of visible
    /// height on the 16" panel, so this is close to as large as a fixed window may be. Sizing for
    /// 4:3 instead would need 528 pt of picture and a 1038 pt window, which does not fit.
    static let windowHeight: CGFloat = 880

    var window: NSWindow!
    var engine: Process?

    func applicationDidFinishLaunching(_ note: Notification) {
        startEngine()
        buildMenu()

        let w = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: Self.windowWidth, height: Self.windowHeight),
            styleMask: [.titled, .closable, .miniaturizable],
            backing: .buffered, defer: false)
        w.title = "Discretion"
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
            NotificationCenter.default.post(name: .discretionKey, object: chars.lowercased())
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
        // "Discretion.app" — without it, an app installed to /Applications (no lowercase
        // "discretion" anywhere in the path) would silently stop cleaning up after itself.
        let pkill = Process()
        pkill.executableURL = URL(fileURLWithPath: "/usr/bin/pkill")
        pkill.arguments = ["-f", "-i", "discretion.*dashboard/server[.]py"]
        try? pkill.run()
        pkill.waitUntilExit()

        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        p.arguments = [server]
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
        window?.miniaturize(nil)
        return .terminateCancel
    }

    // MARK: - menu

    private func buildMenu() {
        let main = NSMenu()

        let appItem = NSMenuItem()
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "About Discretion", action: nil, keyEquivalent: "")
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "Close to Dock", action: #selector(NSApplication.terminate(_:)),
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
    objc_setAssociatedObject(app, "discretion.delegate", delegate, .OBJC_ASSOCIATION_RETAIN)
    app.delegate = delegate
    app.run()
}
