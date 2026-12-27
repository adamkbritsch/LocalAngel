import SwiftUI
import AVKit

// PLAYING THE FILM IN THE REVIEW PANE (2026-12-27). One still is not enough to judge a moment, so
// the picture section plays the film, with a toggle that previews the decisions during playback.
//
// WHAT IT PLAYS is the scan's own review proxy (AppStore.proxyURL): 480p H.264 with stereo sound,
// written by the same decode that samples the frames, timestamps passed through — so a second in
// the proxy is the same second in the film. The first version asked the engine to relay the
// SOURCE off the NAS, and AVFoundation cannot open an MKV at all: the pane was a black box for
// every film in the library, and it replaced the still that used to be there.
//
// THE PREVIEW is a time observer, not a second timeline, and it is exactly what the renderer does
// (user-dictated 2026-12-27: nothing is ever cut out): where a picture moment is decided, the
// whole screen goes black; where it is decided black AND muted, or a word is muted, the sound
// goes too. Playback never jumps, because the edition never does.
//
// The caller shows this only for a moment whose frame may be seen (AppStore.mayShow): it is a
// picture of the film like any other, and the cover applies to it.

/// AppKit's own player view, hosted directly. NOT SwiftUI's `VideoPlayer`, which took the whole
/// app down the first time it was drawn (live 2026-12-27, three crash reports in two minutes:
/// "failed to demangle superclass of VideoPlayerView from mangled name 'So12AVPlayerViewC'").
/// `VideoPlayer` lives in the _AVKit_SwiftUI overlay and its view subclasses AVPlayerView; a bare
/// `swiftc` build links the overlay but, with nothing in the sources naming an AVKit symbol,
/// not AVKit itself, so the superclass does not exist in the process and the Swift runtime
/// aborts. Naming AVPlayerView here is what links AVKit; macapp/smoke.sh draws this view on
/// every build so the next such failure is a failed build and not a crash in the review.
struct PlayerSurface: NSViewRepresentable {
    let player: AVPlayer

    func makeNSView(context: Context) -> AVPlayerView {
        let v = AVPlayerView()
        v.controlsStyle = .inline
        v.videoGravity = .resizeAspect
        v.player = player
        return v
    }

    func updateNSView(_ v: AVPlayerView, context: Context) {
        if v.player !== player { v.player = player }
    }

    static func dismantleNSView(_ v: AVPlayerView, coordinator: ()) {
        v.player = nil
    }
}

struct MoviePlayer: View {
    @ObservedObject var store: AppStore
    let moment: MomentDTO?
    let url: URL

    @State private var player: AVPlayer?
    @State private var timeToken: Any?
    @State private var preview = true
    @State private var black = false

    private var num: Int { max(1, store.state.coverage?.rate_num ?? 24000) }
    private var den: Int { max(1, store.state.coverage?.rate_den ?? 1001) }

    /// Frames to seconds: a rate of num/den FRAMES PER SECOND means one frame lasts den/num. (The
    /// first version multiplied by the rate instead, which put every span 575 times too late.)
    private func seconds(_ frame: Int) -> Double { Double(frame) * Double(den) / Double(num) }

    private func spans(_ kinds: Set<DecisionKind>) -> [(Double, Double)] {
        store.moments.compactMap { m in
            guard kinds.contains(DecisionKind.of(m.decision)),
                  let s = m.start_frame, let e = m.end_frame, e > s else { return nil }
            return (seconds(s), seconds(e))
        }
    }
    private func within(_ t: Double, _ list: [(Double, Double)]) -> Bool {
        list.contains { t >= $0.0 && t < $0.1 }
    }

    private var filtered: Int {
        store.moments.filter { DecisionKind.of($0.decision).filters }.count
    }

    private func seekToMoment() {
        guard let p = player, let s = moment?.start_frame else { return }
        // A second of lead-in: a moment that opens on its first frame gives the eye nothing to
        // compare it with, and a mute cannot be judged without the words before it.
        let at = max(0, seconds(s) - 1.0)
        p.seek(to: CMTime(seconds: at, preferredTimescale: 600), toleranceBefore: .zero, toleranceAfter: .zero)
    }

    private func start() {
        guard player == nil else { return }
        let p = AVPlayer(playerItem: AVPlayerItem(url: url))
        player = p
        let token = p.addPeriodicTimeObserver(forInterval: CMTime(seconds: 0.1, preferredTimescale: 600),
                                              queue: .main) { [weak p] t in
            guard let p else { return }
            let at = t.seconds
            // Muted through isMuted, never the volume: the volume is the reviewer's own setting
            // and a preview that left it at zero would look like a broken film.
            if preview {
                black = within(at, spans([.blackout, .blackoutMute]))
                p.isMuted = within(at, spans([.blackoutMute, .mute]))
            } else {
                black = false
                p.isMuted = false
            }
        }
        timeToken = token
        seekToMoment()
    }

    private func stop() {
        if let t = timeToken, let p = player { p.removeTimeObserver(t) }
        player?.pause()
        timeToken = nil
        player = nil
        black = false
    }

    var body: some View {
        VStack(spacing: 6) {
            ZStack {
                if let p = player {
                    PlayerSurface(player: p).background(Color.black)
                } else {
                    Color.black
                }
                // THE RENDERER'S OWN BLACK: the whole picture, because that is the only black the
                // edition has. Hit-testing off, so the transport controls under it still work.
                if black {
                    Color.black.allowsHitTesting(false)
                }
            }
            HStack(spacing: 8) {
                Button { preview.toggle() } label: {
                    HStack(spacing: 5) {
                        Image(systemName: preview ? "rectangle.fill" : "play.rectangle")
                            .font(.system(size: 10))
                        Text(preview ? "Previewing the filters" : "Plain film")
                            .font(.system(size: 11, weight: .medium))
                    }
                }
                .buttonStyle(SteelButtonStyle(lit: preview))
                .help(preview
                      ? "Playback goes black and silent where the decisions say, as the edition will. Click for the plain film."
                      : "This is the film as it is. Click to preview the decisions during playback.")
                Text(filtered == 0
                     ? "Nothing is decided yet, so playback is the plain film."
                     : "\(filtered) decision\(filtered == 1 ? "" : "s") in effect. Nothing is cut: the film keeps its length.")
                    .font(.system(size: 10)).foregroundStyle(DS.steelDim)
                    .lineLimit(1)
                Spacer(minLength: 0)
            }
        }
        .onAppear { start() }
        .onDisappear { stop() }
        // FOLLOW THE CURSOR: the picture goes to the moment under it, so the reviewer sees and
        // hears the span a decision sits on instead of scrubbing for it.
        .onChange(of: moment?.identity) { seekToMoment() }
        // Another film's proxy is another file: a player left on the old one would keep playing
        // the film the reviewer just left.
        .onChange(of: url) {
            stop()
            start()
        }
    }
}
