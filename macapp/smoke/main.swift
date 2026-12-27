import AppKit
import AVFoundation
import SwiftUI

// THE PLAYER, ACTUALLY DRAWN (2026-12-27). A typecheck and a build both passed on a player that
// aborted the whole app the first time it was put on screen: the binary linked SwiftUI's video
// overlay without AVKit under it, and nothing short of drawing the view could show that. This
// draws the real MoviePlayer in a window that is never shown, waits for AVFoundation to say the
// clip is ready, and exits 0. Any abort on the way is the test failing.
//
// No Dock icon, no focus, nothing on screen: it runs inside every build.
//
// THIS FILE MUST NOT NAME ANYTHING FROM AVKit. The first draft looked for the player with
// `as? AVPlayerView`, which made the HARNESS link AVKit, and the broken player passed inside
// it. It links what the app's own sources link and nothing more, and finds the player view by
// the name of its class.

func say(_ line: String) { FileHandle.standardError.write((line + "\n").data(using: .utf8)!) }

@MainActor func playerView(in view: NSView) -> NSView? {
    var cls: AnyClass? = type(of: view)
    while let c = cls {
        if NSStringFromClass(c) == "AVPlayerView" { return view }
        cls = class_getSuperclass(c)
    }
    for s in view.subviews {
        if let v = playerView(in: s) { return v }
    }
    return nil
}

@MainActor func run() {
    guard CommandLine.arguments.count > 1 else {
        say("usage: smoke <movie file>")
        exit(2)
    }
    // A file for the build's own check; an http address to try the engine's real video route
    // (bash macapp/smoke.sh is the first, and the second is run by hand against a live engine).
    let arg = CommandLine.arguments[1]
    let clip = (arg.hasPrefix("http://") || arg.hasPrefix("https://")) ? URL(string: arg)! : URL(fileURLWithPath: arg)

    let app = NSApplication.shared
    app.setActivationPolicy(.prohibited)

    let store = AppStore()
    let host = NSHostingView(rootView: MoviePlayer(store: store, moment: nil, url: clip)
        .frame(width: 640, height: 400))
    let window = NSWindow(contentRect: NSRect(x: -20000, y: -20000, width: 640, height: 400),
                          styleMask: [.borderless], backing: .buffered, defer: false)
    window.isReleasedWhenClosed = false
    window.contentView = host
    window.orderBack(nil)

    let started = Date()
    Timer.scheduledTimer(withTimeInterval: 0.2, repeats: true) { _ in
        MainActor.assumeIsolated {
            host.layoutSubtreeIfNeeded()
            if let v = playerView(in: host),
               let item = (v.value(forKey: "player") as? AVPlayer)?.currentItem {
                if item.status == .readyToPlay {
                    print("player smoke: drawn, and the clip is ready to play")
                    exit(0)
                }
                if item.status == .failed {
                    say("player smoke FAILED: the clip did not open: \(item.error?.localizedDescription ?? "?")")
                    exit(1)
                }
            }
            if Date().timeIntervalSince(started) > 15 {
                say("player smoke FAILED: no player view with a ready clip after 15 s")
                exit(1)
            }
        }
    }
    app.run()
}

MainActor.assumeIsolated { run() }
