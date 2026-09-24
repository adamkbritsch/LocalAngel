import AppKit
import SwiftUI
import ServiceManagement

// Forked from Visionary's main.swift. The window geometry, the appliance lifecycle and the
// hand-built menu are deliberately identical — those are solved problems and re-deriving them
// would only reintroduce bugs Visionary already paid for.

final class AppDelegate: NSObject, NSApplicationDelegate, NSMenuDelegate, NSWindowDelegate {
    var window: NSWindow!
    var engine: Process?

    func applicationDidFinishLaunching(_ note: Notification) {
        startEngine()
        buildMenu()

        let w = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 1080, height: 620),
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
        centreOnScreen(w)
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
    private func centreOnScreen(_ w: NSWindow) {
        guard let screen = NSScreen.main else { return }
        let v = screen.visibleFrame
        let x = v.minX + (v.width - w.frame.width) / 2
        let y = v.minY + (v.height - w.frame.height) * 0.58
        w.setFrameOrigin(NSPoint(x: x, y: y))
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
