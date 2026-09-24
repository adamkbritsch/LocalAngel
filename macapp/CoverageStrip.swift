import SwiftUI

// The whole-film coverage strip, and the gap list beside it.
//
// WHY THIS SURFACE EXISTS AT ALL. Every other control in the review screen acts on a moment that
// already has a card. A box that is too loose is visible on its own card and can be dragged; a
// decision that is wrong is one keystroke from being right. But a region the detector never saw
// produces NO card, so no amount of working through the grid can find it. Scrubbing this strip and
// adding a moment by hand is the only instrument that surfaces a false negative, and per-category
// recall is the headline metric of the accuracy harness. That is why the strip is not a decoration
// at the bottom of the screen and why the EMPTY bins are drawn to be the loudest thing on it.
//
// LOUD WITHOUT HUE. The house rule is that state is brightness on the steel ramp and never colour,
// which is easy for a progression (queued, running, done) and awkward for "this bin is empty" —
// the natural move would be to paint it red. So emptiness is carried by FILL instead: a covered bin
// is a solid bar whose brightness rises with severity, an empty one is a hollow rule at the
// baseline. The eye reads the gaps as holes in a solid line rather than as a colour it has to
// decode, and the rule survives intact.

struct CoverageBinDTO: Decodable {
    var index: Int?
    var start_frame: Int?
    var end_frame: Int?
    var empty: Bool?
    var categories: [String]?
    var max_severity: Int?
    var total: Int?
    var decided: Int?
    var pending: Int?
}

struct GapDTO: Decodable, Identifiable {
    var start_frame: Int?
    var end_frame: Int?
    var seconds: Double?
    var id: Int { start_frame ?? 0 }
}

struct CoverageDTO: Decodable {
    var bins: [CoverageBinDTO]?
    var gaps: [GapDTO]?
    var total_frames: Int?
    var rate_num: Int?
    var rate_den: Int?
    var covered_fraction: Double?
    var moments_per_hour: Double?
    var undecided: Int?
}

/// Frames to a timecode, using the RATIONAL rate the engine sends rather than a rounded float.
///
/// 24000/1001 is not 23.976, and the difference reaches a whole second about forty minutes in —
/// which is exactly where a reviewer scrubbing for a missed region would be looking. The engine
/// already refuses to work in float seconds anywhere; the label the user reads should not be the
/// one place that does.
enum Timecode {
    static func label(_ frame: Int, num: Int?, den: Int?) -> String {
        let n = max(1, num ?? 24000)
        let d = max(1, den ?? 1001)
        let totalMs = Int((Int64(frame) * Int64(d) * 1000) / Int64(n))
        let s = totalMs / 1000
        return String(format: "%d:%02d:%02d", s / 3600, (s % 3600) / 60, s % 60)
    }

    static func duration(_ seconds: Double) -> String {
        let s = Int(seconds.rounded())
        if s >= 3600 { return String(format: "%dh %02dm", s / 3600, (s % 3600) / 60) }
        if s >= 60 { return String(format: "%dm %02ds", s / 60, s % 60) }
        return "\(s)s"
    }
}

struct CoverageStripView: View {
    let coverage: CoverageDTO?
    /// The bin the pointer is over, if any, so the header can name it without a tooltip.
    @State private var hovered: Int?
    var onSeek: (Int) -> Void
    var onAdd: (Int, Int) -> Void

    private var bins: [CoverageBinDTO] { coverage?.bins ?? [] }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            header
            strip
            if !(coverage?.gaps ?? []).isEmpty { gapRow }
        }
    }

    private var header: some View {
        HStack(spacing: 8) {
            Text("COVERAGE")
                .font(.system(size: 9, weight: .semibold))
                .foregroundStyle(DS.steelDim)
            if let c = coverage {
                Text(String(format: "%.0f%% of the runtime carries a moment",
                            100 * (c.covered_fraction ?? 0)))
                    .font(.system(size: 10))
                    .foregroundStyle(DS.steelDim)
                if let u = c.undecided, u > 0 {
                    Pill(systemImage: "questionmark.circle", text: "\(u) undecided")
                }
            }
            Spacer()
            if let i = hovered, i < bins.count, let b = bins.first(where: { $0.index == i }) {
                Text(hoverLabel(b))
                    .font(.system(size: 10, weight: .medium))
                    .foregroundStyle(DS.steelBright)
            }
        }
    }

    private func hoverLabel(_ b: CoverageBinDTO) -> String {
        let at = Timecode.label(b.start_frame ?? 0, num: coverage?.rate_num, den: coverage?.rate_den)
        if b.empty == true { return "\(at)   nothing found here" }
        let cats = (b.categories ?? []).joined(separator: ", ")
        let pending = b.pending ?? 0
        return "\(at)   \(cats)" + (pending > 0 ? "   \(pending) undecided" : "")
    }

    /// One cell per bin. A covered bin is a solid bar that brightens with severity; an empty bin is
    /// a hollow rule. Clicking seeks; option-clicking an EMPTY bin starts a manual moment there,
    /// which is the one gesture that can add what the detector missed.
    private var strip: some View {
        GeometryReader { geo in
            let n = max(1, bins.count)
            let w = geo.size.width / CGFloat(n)
            HStack(spacing: 0) {
                ForEach(bins, id: \.index) { b in
                    BinCell(bin: b, width: w, height: geo.size.height,
                            hovered: hovered == b.index)
                        .onHover { inside in hovered = inside ? b.index : (hovered == b.index ? nil : hovered) }
                        .onTapGesture {
                            if NSEvent.modifierFlags.contains(.option) {
                                onAdd(b.start_frame ?? 0, b.end_frame ?? 0)
                            } else {
                                onSeek(b.start_frame ?? 0)
                            }
                        }
                }
            }
        }
        .frame(height: 34)
        .background(
            RoundedRectangle(cornerRadius: DS.radiusControl, style: .continuous)
                .fill(Color.white.opacity(0.03))
        )
    }

    /// The longest unflagged stretches, named. The strip shows WHERE the holes are; this says which
    /// ones are worth spending review time on, longest first, because a 12-minute unflagged stretch
    /// is a far better place to hunt for a miss than a 4-second one.
    private var gapRow: some View {
        HStack(spacing: 6) {
            Text("LONGEST UNFLAGGED")
                .font(.system(size: 9, weight: .semibold))
                .foregroundStyle(DS.steelDim)
            ForEach((coverage?.gaps ?? []).prefix(5)) { g in
                Button {
                    onSeek(g.start_frame ?? 0)
                } label: {
                    HStack(spacing: 4) {
                        Text(Timecode.label(g.start_frame ?? 0,
                                            num: coverage?.rate_num, den: coverage?.rate_den))
                            .font(.system(size: 10, weight: .medium))
                        Text(Timecode.duration(g.seconds ?? 0))
                            .font(.system(size: 9))
                            .foregroundStyle(DS.steelDim)
                    }
                }
                .buttonStyle(SteelButtonStyle(lit: false))
            }
            Spacer()
        }
    }
}

private struct BinCell: View {
    let bin: CoverageBinDTO
    let width: CGFloat
    let height: CGFloat
    let hovered: Bool

    /// Brightness climbs with severity, on the monochrome ramp. Never hue: the review screen already
    /// carries category on a pill and decision on a glyph, and adding colour here would make three
    /// dimensions compete for the same channel.
    private var tone: Color {
        let sev = max(1, min(5, bin.max_severity ?? 1))
        return DS.steelDim.opacity(0.35 + 0.13 * Double(sev))
    }

    var body: some View {
        ZStack(alignment: .bottom) {
            if bin.empty == true {
                // A hollow rule at the baseline. The gap has to read as a HOLE in a solid line,
                // because a missed region is the thing this whole surface exists to surface.
                Rectangle()
                    .fill(DS.steelDim.opacity(hovered ? 0.35 : 0.16))
                    .frame(height: 1.5)
                    .padding(.bottom, 2)
            } else {
                Rectangle()
                    .fill(hovered ? DS.steelBright.opacity(0.85) : tone)
                    .frame(height: max(4, height * barFraction))
                if (bin.pending ?? 0) > 0 {
                    // Undecided work is a notch at the top of the bar, not a second colour.
                    Rectangle()
                        .fill(DS.steelBright)
                        .frame(height: 2)
                        .offset(y: -(max(4, height * barFraction)) + 2)
                }
            }
        }
        .frame(width: max(1, width), height: height)
        .contentShape(Rectangle())
    }

    private var barFraction: CGFloat {
        let sev = CGFloat(max(1, min(5, bin.max_severity ?? 1)))
        return 0.25 + 0.15 * sev
    }
}
