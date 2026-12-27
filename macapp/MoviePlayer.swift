import SwiftUI
import AVKit

// PLAYING THE ACTUAL FILM IN THE REVIEW PANE (2026-12-27). The picture section only ever showed
// the still representative frame, and judging a cut from one frame is guessing; Adam asked for the
// editor to play the movie itself, with a toggle to simulate the decisions during playback.
//
// The bytes come from the engine: /api/movie (engine/dashboard/server.py) Range-streams the file
// off the NAS through the FTP link, so the app needs no mount and no second copy. The token rides
// in the query string (Store.movieURL) because AVPlayer issues its own requests, which never pass
// the Store's auth() — the header would work for the first request and nothing else, and the
// engine accepts either.
//
// SIMULATION is a time observer plus a volume, not a second timeline: skip/cut/cut+mask spans are
// merged from the moment list and playback seeks past them, mute spans zero the player's volume,
// and blackout/black_box spans paint the same black the renderer would (mask_boxes are whole-frame
// fractions, which is what the overlay needs — `box` is active-area-relative and would not line
// up). Seeking to a span's end instead of hiding it keeps the scrubber honest about WHERE the
// viewer is in the source film.

struct MoviePlayer: View {
    @ObservedObject var store: AppStore
    let moment: MomentDTO?
    let url: URL

    @State private var player: AVPlayer?
    @State private var timeToken: Any?
    @State private var simulate = true
    @State private var blackFull = false
    @State private var blackBoxes: [[Double]] = []

    private var removeRaw: Set<String> { ["skip", "cut", "cut+mask"] }

    private var num: Int { max(1, store.state.coverage?.rate_num ?? 24000) }
    private var den: Int { max(1, store.state.coverage?.rate_den ?? 1001) }
    private func sec(_ frame: Int?) -> Double {
        guard let f = frame else { return 0 }
        return Double(f) * Double(num) / Double(den)
    }

    /// Merged, sorted (start, end) second-spans. Merging matters: overlapping or back-to-back
    /// cuts would otherwise seek INTO the next span the moment the previous one ended, shuffling
    /// playback across its own seams.
    private func merge(_ raw: [(Double, Double)]) -> [(Double, Double)] {
        var out: [(Double, Double)] = []
        for s in raw.sorted(by: { $0.0 < $1.0 }) {
            if let last = out.popLast(), s.0 <= last.1 + 0.001 {
                out.append((last.0, max(last.1, s.1)))
            } else {
                if let last = out.popLast() { out.append(last) }
                out.append(s)
            }
        }
        return out
    }

    private var removeSpans: [(Double, Double)] {
        merge(store.moments.filter { removeRaw.contains($0.decision ?? "") }.reduce(into: [(Double, Double)]()) {
            if let s = $1.start_frame, let e = $1.end_frame, e > s { $0.append((sec(s), sec(e))) }
        })
    }
    private var muteSpans: [(Double, Double)] {
        merge(store.moments.filter { ($0.decision ?? "") == "mute" }.reduce(into: [(Double, Double)]()) {
            if let s = $1.start_frame, let e = $1.end_frame, e > s { $0.append((sec(s), sec(e))) }
        })
    }
    private var blackSpans: [(Double, Double, Bool, [[Double]])] {
        store.moments.compactMap { m in
            let d = m.decision ?? ""
            guard (d == "blackout" || d == "black_box"),
                  let s = m.start_frame, let e = m.end_frame, e > s else { return nil }
            return (sec(s), sec(e), d == "blackout", m.mask_boxes ?? [])
        }
    }

    private func inSpan(_ t: Double, _ s: [(Double, Double)]) -> Bool {
        s.contains { t >= $0.0 && t < $0.1 }
    }

    private func start() {
        guard player == nil else { return }
        let item = AVPlayerItem(url: url)
        let p = AVPlayer(playerItem: item)
        p.volume = 1
        player = p
        let token = p.addPeriodicTimeObserver(forInterval: CMTime(seconds: 0.25, preferredTimescale: 600),
                                              queue: .main) { [weak p] t in
            guard let p else { return }
            let at = t.seconds
            if simulate {
                if let cut = removeSpans.first(where: { at >= $0.0 && at < $0.1 }) {
                    // Past the cut: clamp to the film's end, where a seek to a span end beyond it
                    // would fail and stall the observer.
                    let end = min(cut.1, p.currentItem?.duration.seconds ?? cut.1)
                    if end > at { p.seek(to: CMTime(seconds: end, preferredTimescale: 600)) }
                }
                p.volume = inSpan(at, muteSpans) ? 0 : 1
                if let b = blackSpans.first(where: { at >= $0.0 && at < $0.1 }) {
                    blackFull = b.2
                    blackBoxes = b.3
                } else {
                    blackFull = false
                    blackBoxes = []
                }
            } else if p.volume == 0 {
                p.volume = 1
                blackFull = false
                blackBoxes = []
            }
        }
        timeToken = token
    }

    private func stop() {
        if let t = timeToken, let p = player { p.removeTimeObserver(t) }
        timeToken = nil
        player = nil
    }

    var body: some View {
        VStack(spacing: 6) {
            ZStack(alignment: .bottomTrailing) {
                if let p = player {
                    VideoPlayer(player: p)
                        .background(Color.black)
                } else {
                    Color.black
                }
                // THE RENDERER'S OWN BLACK, drawn while simulation is on: a skip is invisible in
                // the picture (the scrubber jumps), but blackening is what the viewer will see in
                // the output, and the box positions are exactly what mask_boxes carry.
                if simulate && (blackFull || !blackBoxes.isEmpty) {
                    GeometryReader { geo in
                        ZStack {
                            if blackFull { Color.black }
                            ForEach(Array(blackBoxes.enumerated()), id: \.offset) { _, b in
                                // x, y are the TOP-LEFT corner — the same reading BoxEditor.swift
                                // uses for `box`, and mask_boxes are whole-frame fractions. The
                                // offset is from the CENTER the .frame leaves the box at, so the
                                // half-sizes and the frame's own center come back into it.
                                // (A malformed entry draws nothing: `if` rather than `guard`, so
                                // the ViewBuilder's type inference has a single path.)
                                if b.count == 4 {
                                    let bw = geo.size.width * b[2], bh = geo.size.height * b[3]
                                    Color.black.frame(width: bw, height: bh)
                                        .offset(x: geo.size.width * (b[0] + b[2] / 2 - 0.5),
                                                y: geo.size.height * (b[1] + b[3] / 2 - 0.5))
                                }
                            }
                        }
                    }
                    .allowsHitTesting(false)
                }
            }
            HStack(spacing: 6) {
                Button { simulate.toggle() } label: {
                    HStack(spacing: 5) {
                        Image(systemName: "scissors")
                            .font(.system(size: 10))
                        Text("Simulate cut").font(.system(size: 11, weight: .medium))
                    }
                }
                .buttonStyle(SteelButtonStyle(lit: simulate))
                .help("Skip, cut, mute and black out as the decisions say, during playback")
                Text(store.moments.filter { removeRaw.contains($0.decision ?? "") }.isEmpty
                     ? "No cuts decided yet — playback is the plain film."
                     : "Playback jumps cut spans; mutes go silent.")
                    .font(.system(size: 9)).foregroundStyle(DS.steelDim)
                Spacer(minLength: 0)
            }
        }
        .onAppear { start() }
        .onDisappear { stop() }
        // FOLLOW THE CURSOR: the picture follows the moment under it, so the reviewer can hear and
        // see the exact span a decision sits on instead of scrubbing by hand.
        .onChange(of: moment?.identity) {
            guard let p = player, let s = moment?.start_frame else { return }
            p.seek(to: CMTime(seconds: sec(s), preferredTimescale: 600))
        }
    }
}