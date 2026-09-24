import SwiftUI
import AppKit

extension Color {
    static let neutral = Color(nsColor: .secondaryLabelColor)
    static let labelC  = Color(nsColor: .labelColor)
    // App accent — THE INK. There is no accent hue at all: the app is a black box with white
    // text on it, which is the thing it actually makes. `brand` is what a lit surface ramps
    // toward, one step off white so a white plate has a direction to it rather than reading flat.
    static let brand     = Color(.displayP3, red: 0.72, green: 0.72, blue: 0.72)
    static let brandDeep = Color(.displayP3, red: 0.45, green: 0.45, blue: 0.45)
}

// MARK: - Design system — forked from Visionary and recoloured
//
// Lifted verbatim from Visionary's Views.swift so the two apps share one design language, then
// recoloured — twice. It was violet, to sit as far from Visionary's steel-blue as possible so the
// two were never confused in the Dock. It is now BLACK AND WHITE, taken directly from the thing
// this app makes: a black box with white text on it.
//
// That is a better answer than the violet was, because it is not an arbitrary choice of hue. The
// app's whole output is a black rectangle laid over a picture; the window looks like its own
// product. It also settles the one place the old palette strained: the system's load-bearing rule
// is that state is BRIGHTNESS, never hue (user-dictated, universal), and a monochrome ramp that
// had to be nudged off its blue cast to read neutral against a violet stage was always fighting
// its own stage. Now there is no hue anywhere to fight — `fault` is the single documented
// exception, and it stays red because a genuine failure is the one thing that may shout.
//
// The inversion is deliberate and worth keeping: the resting surface is black with white on it,
// and a LIT surface (SteelButtonStyle(lit:), the title) is white with near-black on it. The
// primary action is the photographic negative of the mask the app draws.

enum DS {
    // THE BOX. Near-black, and neutral to the last digit — r == g == b everywhere below, which is
    // the whole point and is worth checking by eye when editing: a single stray channel puts a
    // cast on a window whose entire identity is that it has none. It is not FLAT black, because a
    // black card on a black stage is an invisible card; the gradient lifts a little at the top and
    // the floor so the panels have something to sit against.
    static let bgTop    = Color(.displayP3, red: 0.062, green: 0.062, blue: 0.062)
    static let bgBase   = Color(.displayP3, red: 0.018, green: 0.018, blue: 0.018) // OLED near-black
    static let bgBottom = Color(.displayP3, red: 0.078, green: 0.078, blue: 0.078)

    // Bevel edges. There is no separate "light source" pair any more: the fork inherited an ember
    // glow from Visionary's theatre stage, this app never built that stage, and both tokens sat
    // unreferenced through two recolourings. A black box is not lit by anything except the white
    // on it, so the only light here is this.
    static let paperWhite = Color(.displayP3, red: 1.00, green: 1.00, blue: 1.00)

    // The white plate. Reserved for the title and for "lit" surfaces — the primary action, the
    // active stage. White with near-black text on it: the mask this app draws, inverted.
    static let silverBright = Color(.displayP3, red: 0.965, green: 0.965, blue: 0.965)
    static let badge = LinearGradient(colors: [silverBright, .brand],
                                      startPoint: .top, endPoint: .bottom)

    // Monochrome state ramp — state is BRIGHTNESS (+ pulse), never hue. It no longer has to be
    // nudged off a blue cast to read neutral against the stage, so these are exactly neutral and
    // the steps are spread a little wider: with no hue left to separate anything, brightness is
    // carrying the whole load.
    static let steelBright = Color(.displayP3, red: 0.945, green: 0.945, blue: 0.945) // active / attention
    static let steel       = Color(.displayP3, red: 0.690, green: 0.690, blue: 0.690) // armed / positive-static
    static let steelDim    = Color(.displayP3, red: 0.460, green: 0.460, blue: 0.460) // idle / secondary
    /// How far a status DOT sits back from the text it accompanies. The text already carries the
    /// state colour, so the dot is a secondary mark — one value, shared by the header puck and the
    /// pipeline timeline, so the two can't drift apart.
    static let dotQuiet    = 0.55

    // Text drawn ON a silver plate (the lit Stop button, the active stage's icon well).
    // Text ON the white plate. True black, because the plate is the mask inverted and the mask
    // is black — the same two values the whole app is built from, swapped.
    static let graphiteText = Color(.displayP3, red: 0.04, green: 0.04, blue: 0.04)

    // The one hue exception — genuine fault surfaces + the "not controlling the screen" indicator.
    static let fault = Color(.displayP3, red: 0.92, green: 0.30, blue: 0.27)
    // Screen-Control "off" rim — a MUTED red (desaturated toward the steel theme, still clearly reddish).
    static let quietRedLight = Color(.displayP3, red: 0.78, green: 0.44, blue: 0.42)
    static let quietRedDark  = Color(.displayP3, red: 0.44, green: 0.19, blue: 0.18)

    static let radiusCard: CGFloat = 16
    static let radiusControl: CGFloat = 10
    // Buttons, chips and badges: a SLIGHTLY curved rectangle, still elongated — not the
    // capsule they used to be (user-dictated 2026-08-23). One token so the whole theme
    // moves together.
    static let radiusChip: CGFloat = 6
}

extension View {
    /// Liquid-glass surface: translucent fill over the graphite gradient, silver bevel
    /// (bright top edge fading down), soft neutral drop shadow — the icon's badge plate
    /// as a panel. `tint` is a STEEL-BRIGHTNESS accent (never a hue). `inset: true`
    /// renders a recessed glass WELL instead (inputs, inner lists, segmented containers):
    /// darker fill, hairline, no shadow.
    func panel(_ radius: CGFloat = DS.radiusControl, tint: Color? = nil, inset: Bool = false) -> some View {
        modifier(GlassPanel(radius: radius, tint: tint, inset: inset))
    }
}

// A single silver "surface" the header's LIGHT elements (the title + the lit Activate button) are
// cut out of. The vertical ramp is anchored to a shared BAND rather than each element's own height,
// so a short element and a tall one line up on the same gradient — as if one gradient sheet sits
// behind the whole header and each light element is a window onto it, instead of each painting its
// own independent ramp. Dark elements (the status/power/window pills) don't use this.
func headerSurfaceGradient(height h: CGFloat, band: CGFloat = 40) -> LinearGradient {
    let e = max(0, (band - h) / (2 * max(h, 1)))     // stretch the ramp past this element to span the band
    return LinearGradient(colors: [DS.silverBright, .brand],
                          startPoint: UnitPoint(x: 0.5, y: -e), endPoint: UnitPoint(x: 0.5, y: 1 + e))
}
extension View {
    /// Paint self's shape (text glyphs, an icon) with the shared header surface — for light TEXT.
    func headerSurface(band: CGFloat = 40) -> some View {
        overlay { GeometryReader { g in
            headerSurfaceGradient(height: g.size.height, band: band).mask(self)
        } }
    }
}

private struct GlassPanel: ViewModifier {
    let radius: CGFloat; let tint: Color?; let inset: Bool
    func body(content: Content) -> some View {
        let shape = RoundedRectangle(cornerRadius: radius, style: .continuous)
        content
            .background {
                if inset {
                    shape.fill(Color.black.opacity(0.28))             // recessed well (deeper on OLED black)
                } else {
                    ZStack {                                          // raised glass plate (quiet)
                        shape.fill(Color.black.opacity(0.20))         // grounding — stable text contrast
                        // LIT FROM BELOW: the fill brightens slightly toward the bottom edge,
                        // as if catching the stage's warm floor light.
                        shape.fill(LinearGradient(
                            colors: tint.map { [$0.opacity(0.05), $0.opacity(0.11)] }
                                 ?? [Color.white.opacity(0.020), Color.white.opacity(0.055)],
                            startPoint: .top, endPoint: .bottom))
                    }
                    .shadow(color: .black.opacity(0.30), radius: 6, y: 2)   // on the plate, not the text
                }
            }
            .overlay(shape.strokeBorder(LinearGradient(               // bevel: BOTTOM edge catches the
                colors: tint.map { [$0.opacity(0.10), $0.opacity(0.40)] } // warm light, top stays cool-dim
                     ?? [Color.white.opacity(inset ? 0.02 : 0.03),
                         DS.paperWhite.opacity(inset ? 0.07 : 0.13)],
                startPoint: .top, endPoint: .bottom), lineWidth: inset ? 0.7 : 1))
    }
}

/// Monochrome steel button. `lit: true` = a filled steel plate with dark text — clearly
/// the active/primary control without shouting (the Activated button, primary confirms).
/// `lit: false` = a quiet glass capsule outline.
struct SteelButtonStyle: ButtonStyle {
    var lit: Bool
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .padding(.horizontal, 14).padding(.vertical, 7)
            .foregroundStyle(lit ? DS.graphiteText : DS.steelBright)
            .background {
                if lit {                                  // lit plate = a cutout of the shared header surface
                    GeometryReader { g in RoundedRectangle(cornerRadius: DS.radiusChip, style: .continuous).fill(headerSurfaceGradient(height: g.size.height)) }
                } else {
                    RoundedRectangle(cornerRadius: DS.radiusChip, style: .continuous).fill(Color.white.opacity(configuration.isPressed ? 0.12 : 0.07))
                }
            }
            .overlay(RoundedRectangle(cornerRadius: DS.radiusChip, style: .continuous).strokeBorder(LinearGradient(
                colors: [.white.opacity(lit ? 0.45 : 0.20), .white.opacity(lit ? 0.15 : 0.05)],
                startPoint: .top, endPoint: .bottom), lineWidth: 1))
            .shadow(color: .black.opacity(0.25), radius: 4, y: 1)
            .opacity(configuration.isPressed ? 0.85 : 1)
    }
}

/// Steel progress bar: recessed capsule track + steel fill. `notches` (0..1 fractions,
/// e.g. Topaz's scene-cut segment boundaries) render as small ticks across the track, and
/// `flashKey` (the completed-segment count) triggers a tiny brightness pulse on the fill
/// each time a segment lands.
/// Two-layer steel progress bar (the Topaz segment design):
///   • BRIGHT front fill = COMPLETED segments only — it snaps to the last finished
///     boundary, and its leading edge IS the boundary indicator.
///   • DARK shadow fill = LIVE progress, creeping through the current segment at the
///     real encode rate, out ahead of the bright edge.
///   • When a segment lands, the bright fill SWEEPS quickly across the finished span
///     (+ a brief flash), swallowing it and its notch; only the NEXT upcoming notch shows.
/// Callers without notches (queue bars) pass completed == live → a plain single bar.
struct SteelBar: View {
    let completed: Double        // 0...1 — bright fill (last finished segment boundary)
    let live: Double             // 0...1 — shadow fill (real-time progress)
    var notches: [Double] = []   // interior boundaries (a trailing 1.0 is dropped)
    var flashKey: Int = 0        // increments → brief flash on the bright fill
    // PEAK REPAIR: the span of the segment being re-encoded is CUT OUT of the bright fill
    // (its bytes are being replaced — it is no longer done) and refills left-to-right with
    // the repair encode's real frame progress. nil span = no repair running.
    var repairLo: Double? = nil
    var repairHi: Double? = nil
    var repairFrac: Double = 0
    @State private var flash = false
    var body: some View {
        let bright = min(max(completed, 0), 1)
        let ahead = min(max(live, 0), 1)
        GeometryReader { geo in
            ZStack(alignment: .leading) {
                Capsule().fill(Color.white.opacity(0.08))                 // track
                Capsule().fill(DS.steel.opacity(0.28))                    // shadow: live progress
                    .frame(width: max(6, geo.size.width * ahead))
                ForEach(Array(notches.filter { $0 > bright + 0.001 && $0 < 0.999 }.prefix(1).enumerated()),
                        id: \.offset) { _, n in                           // ONLY the next boundary
                    Rectangle().fill(Color.black.opacity(0.55))
                        .frame(width: 1.5)
                        .offset(x: geo.size.width * n)
                }
                Capsule().fill(LinearGradient(colors: [DS.steelBright, .brand],   // bright: completed
                                              startPoint: .top, endPoint: .bottom))
                    .frame(width: max(6, geo.size.width * bright))
                    .overlay(Capsule().fill(Color.white).opacity(flash ? 0.4 : 0))
                    .animation(.easeOut(duration: 0.55), value: bright)   // the completion sweep
                if let lo = repairLo, let hi = repairHi, hi > lo {
                    let span = geo.size.width * (hi - lo)
                    Rectangle().fill(Color.black.opacity(0.6))            // the cut-out: back to track
                        .frame(width: span)
                        .offset(x: geo.size.width * lo)
                    Rectangle().fill(DS.steel.opacity(0.55))              // ...refilling with REAL frames
                        .frame(width: max(2, span * min(max(repairFrac, 0), 1)))
                        .offset(x: geo.size.width * lo)
                        .animation(.linear(duration: 0.4), value: repairFrac)
                }
            }
            .clipShape(Capsule())
        }
        .frame(height: 6)
        .onChange(of: flashKey) { old, new in
            guard new > old else { return }      // only forward progress flashes (not a resume reset)
            flash = true
            withAnimation(.easeOut(duration: 0.7)) { flash = false }
        }
    }
}

// MARK: - shared building blocks

struct Card<Content: View>: View {
    var title: String? = nil
    var systemImage: String? = nil
    var hint: String? = nil
    var accessory: AnyView? = nil          // optional trailing control in the header (e.g. a button)
    @ViewBuilder var content: () -> Content
    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            if let title {
                HStack(spacing: 8) {
                    if let systemImage {
                        Image(systemName: systemImage).font(.system(size: 12)).foregroundStyle(.secondary)
                    }
                    Text(title.uppercased()).font(.system(size: 11, weight: .semibold)).tracking(0.8)
                        .foregroundStyle(DS.steelDim)
                    Spacer()
                    if let hint {
                        Text(hint).font(.system(size: 11)).foregroundStyle(.tertiary)
                    }
                    if let accessory { accessory }
                }
            }
            content()
        }
        .padding(16)
        .frame(maxWidth: .infinity, alignment: .leading)
        .panel(DS.radiusCard)
    }
}

struct Pill: View {
    let systemImage: String
    let text: String
    var tint: Color = .neutral
    var iconOnly: Bool = false      // show JUST the icon; `text` becomes the hover tooltip
    var body: some View {
        HStack(spacing: 6) {
            Image(systemName: systemImage).font(.system(size: 11))
            if !iconOnly { Text(text).font(.system(size: 12, weight: .medium)) }
        }
        .foregroundStyle(tint)
        .padding(.horizontal, iconOnly ? 7 : 11).padding(.vertical, 6)
        .background(RoundedRectangle(cornerRadius: DS.radiusChip, style: .continuous).fill(Color.white.opacity(0.05)))
        .overlay(RoundedRectangle(cornerRadius: DS.radiusChip, style: .continuous).strokeBorder(LinearGradient(              // glass capsule bevel
            colors: [.white.opacity(0.18), .white.opacity(0.05)],
            startPoint: .top, endPoint: .bottom), lineWidth: 0.7))
        .help(iconOnly ? text : "")
    }
}

/// A one-line label that CAROUSELS when it does not fit: two copies chase each other past
/// a gap, so the loop is seamless rather than snapping back at the end. Titles in the
/// pipeline are episode names and release filenames — routinely longer than the card — and
/// truncating them hid the part that identifies the item (user-dictated 2026-08-23).
///
/// Nothing moves when the text fits, which is the common case; the animation is only ever
/// attached to a label that actually overflows.
struct MarqueeText: View {
    let text: String
    var size: CGFloat = 11
    var weight: Font.Weight = .semibold
    var monospaced: Bool = false
    var pointsPerSecond: Double = 24
    var gap: CGFloat = 34

    @State private var textWidth: CGFloat = 0

    private var font: Font {
        monospaced ? .system(size: size, weight: weight, design: .monospaced)
                   : .system(size: size, weight: weight)
    }

    var body: some View {
        GeometryReader { geo in
            let span = textWidth + gap
            let overflows = textWidth > geo.size.width + 0.5 && span > 0
            Group {
                if overflows {
                    // The offset is a PURE FUNCTION OF TIME, not animated @State. Driving it
                    // with .animation(value:) desynchronised the two copies and drew them on
                    // top of each other (user-caught 2026-08-23): textWidth is measured AFTER
                    // the animation is already running, so the target moved with nothing to
                    // carry it, and the 1.5s state poll re-evaluated the whole thing on every
                    // tick. Derived from the clock instead, a re-render cannot disturb it and
                    // the wrap is exact — at t = span the chaser sits precisely where the
                    // first copy began.
                    TimelineView(.animation(minimumInterval: 1.0 / 30.0)) { tl in
                        let travelled = tl.date.timeIntervalSinceReferenceDate * pointsPerSecond
                        let x = -CGFloat(travelled.truncatingRemainder(dividingBy: Double(span)))
                        HStack(spacing: gap) {
                            label
                            label                      // the chaser, so the loop is seamless
                        }
                        .offset(x: x)
                    }
                } else {
                    label                              // fits: nothing moves, nothing repeats
                }
            }
            .frame(width: geo.size.width, alignment: .leading)
            .clipped()
        }
        // GeometryReader would otherwise claim the whole height it is offered.
        .frame(height: size * 1.35)
    }

    private var label: some View {
        Text(text).font(font).fixedSize().lineLimit(1)
            .background(GeometryReader { t in
                Color.clear.onAppear { textWidth = t.size.width }
                    .onChange(of: t.size.width) { textWidth = $0 }
            })
    }
}

struct PulseDot: View {
    var color: Color = DS.steelBright.opacity(DS.dotQuiet)   // matches the header puck's dot
    @State private var on = false
    var body: some View {
        Circle().fill(color).frame(width: 8, height: 8)
            .overlay(
                Circle().stroke(color.opacity(0.55), lineWidth: 2)
                    .scaleEffect(on ? 2.4 : 1).opacity(on ? 0 : 1)
            )
            .onAppear { withAnimation(.easeOut(duration: 1.5).repeatForever(autoreverses: false)) { on = true } }
    }
}

func minutes(_ secs: Double?) -> Int? { secs.map { Int(($0 / 60).rounded()) } }

// The recolored Dolby Vision logo (steel-blue gradient field, double-D knocked out so the
// header shows through). NSImage renders the bundled SVG natively, keeping it crisp + the
// holes transparent; falls back to an SF Symbol if the asset is missing.
struct DolbyMark: View {
    var body: some View {
        if let url = Bundle.main.url(forResource: "DolbyVision", withExtension: "svg"),
           let img = NSImage(contentsOf: url) {
            Image(nsImage: img)
                .resizable().aspectRatio(contentMode: .fit)
                .frame(height: 24)
                .shadow(color: .black.opacity(0.4), radius: 3, y: 1)   // the icon's neutral shadow
                .accessibilityLabel("Dolby Vision")
        } else {
            Image(systemName: "sparkles.tv").font(.system(size: 24, weight: .medium)).foregroundStyle(.tint)
        }
    }
}

// MARK: - header
