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
    // FLAT LAYERS, ported from Plexify's PX theme. Depth is a VALUE STEP, not a gradient: three
    // fills, two line weights, three text weights, and nothing else. Plexify states the rule this
    // came from and it holds here unchanged — gradients on chrome, glass, blur, rounded cards,
    // pill shapes and glow shadows are all banned, and hierarchy comes from type scale and density
    // rather than elevation.
    //
    // Discretion diverges in one way. Plexify keeps brand gold and green for status; this app has
    // NO hue at all, because it is a black box with white text on it — the thing it draws — so
    // WHITE is the accent. `fault` is the single exception and exists only for a real failure.
    // FOUR steps, not three, and the whole ladder is lifted off true black. At #000/#0E/#18 the
    // three layers were within 24 points of each other and of the page, so a card, a well and the
    // background all read as one black field — the flat language had removed the gradients that
    // used to be doing the separating and nothing took over the job. Depth is a value step only if
    // the step is visible.
    //
    // Every ratio below is computed, not judged by eye (see `contrast.py` in the commit message):
    // the dimmest text, `muted`, holds 4.8:1 against the LIGHTEST surface it can land on, which
    // clears WCAG AA for body text at 4.5:1. That is the constraint that sets how far this can go —
    // lightening the surfaces costs text contrast, so `muted` and `text2` came up with them.
    static let bg     = Color(hex: 0x0A0A0A)   // the page — still the darkest thing, no longer a void
    static let bg2    = Color(hex: 0x1A1A1A)   // cards
    static let bg3    = Color(hex: 0x262626)   // wells, nested surfaces, controls at rest
    static let bg4    = Color(hex: 0x333333)   // hover, pressed, and a row inside an already-nested well
    static let line   = Color(hex: 0x3A3A3A)
    static let lineStrong = Color(hex: 0x555555)

    static let text   = Color(hex: 0xF5F5F5)
    static let text2  = Color(hex: 0xC0C0C0)   // neutral where Plexify's is blue-grey: no hue here
    static let muted  = Color(hex: 0xA0A0A0)

    // The old names kept as aliases onto the same ramp, so every call site keeps working and the
    // brightness rule still reads: steelBright/steel/steelDim ARE text/text2/muted.
    static let steelBright = text
    static let steel       = text2
    static let steelDim    = muted
    static let silverBright = Color(hex: 0xFFFFFF)   // the lit plate: the mask inverted
    static let paperWhite   = Color(hex: 0xFFFFFF)
    static let bgTop = bg, bgBase = bg, bgBottom = bg   // one black; nothing ramps any more

    /// Text ON the white plate. True black — the app's two values, swapped.
    static let graphiteText = Color(hex: 0x000000)
    static let dotQuiet = 0.55

    // The one hue, and it had to come up with the surfaces. #FF3B30 read 4.27:1 on a well and
    // 3.56:1 on a hovered row once those lightened — under the 4.5:1 AA floor on the exact
    // surfaces a failure message lands on. #FF7A70 holds 4.98:1 against the lightest of them and
    // is no less obviously red on a field that has no other colour in it at all.
    static let fault = Color(hex: 0xFF7A70)
    static let quietRedLight = Color(hex: 0xFF7A70)
    static let quietRedDark  = Color(hex: 0x7A1C17)

    // Structure is SQUARE; controls get 6; chips 4. No shadows, ever.
    static let radiusCard: CGFloat = 0
    static let radiusControl: CGFloat = 6
    static let radiusChip: CGFloat = 4
}

extension Color {
    init(hex: UInt32, alpha: Double = 1.0) {
        self.init(.sRGB,
                  red:   Double((hex >> 16) & 0xFF) / 255.0,
                  green: Double((hex >> 8) & 0xFF) / 255.0,
                  blue:  Double(hex & 0xFF) / 255.0,
                  opacity: alpha)
    }
}

extension View {
    /// A flat surface: solid fill, 1px hairline, no shadow, no gradient. `inset: true` is the
    /// nested well — one value step DOWN rather than a recessed bevel, because depth here is a
    /// value step and nothing is pretending to be lit from anywhere.
    func panel(_ radius: CGFloat = DS.radiusControl, tint: Color? = nil, inset: Bool = false) -> some View {
        modifier(FlatPanel(radius: radius, tint: tint, inset: inset))
    }
}

private struct FlatPanel: ViewModifier {
    let radius: CGFloat; let tint: Color?; let inset: Bool
    func body(content: Content) -> some View {
        let shape = RoundedRectangle(cornerRadius: radius, style: .continuous)
        content
            .background(shape.fill(inset ? DS.bg3 : DS.bg2))
            // allowsHitTesting(false): the border is decoration. A Shape overlay is hit-testable by
            // default, so a purely cosmetic rim sitting over a card can quietly swallow clicks meant
            // for controls near its edge.
            .overlay(shape.strokeBorder(tint ?? DS.line, lineWidth: 1).allowsHitTesting(false))
    }
}

// headerSurfaceGradient / .headerSurface() are GONE. They masked the title and the lit button with
// a silver-to-accent vertical ramp — a gradient on chrome, the first thing this language bans. The
// title is plain white now and a lit button is a flat white plate.

/// Monochrome steel button. `lit: true` = a filled steel plate with dark text — clearly
/// the active/primary control without shouting (the Activated button, primary confirms).
/// `lit: false` = a quiet glass capsule outline.
struct SteelButtonStyle: ButtonStyle {
    var lit: Bool
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .padding(.horizontal, 14).padding(.vertical, 7)
            .foregroundStyle(lit ? DS.graphiteText : DS.steelBright)
            .background(RoundedRectangle(cornerRadius: DS.radiusControl, style: .continuous)
                .fill(lit ? DS.silverBright : (configuration.isPressed ? DS.bg4 : DS.bg3)))
            .overlay(RoundedRectangle(cornerRadius: DS.radiusControl, style: .continuous)
                .strokeBorder(lit ? DS.silverBright : DS.lineStrong, lineWidth: 1))
            .opacity(configuration.isPressed ? 0.85 : 1)
    }
}

/// An on/off switch in the steel language — Visionary's settings use a system Toggle, which on macOS
/// draws in the system accent (blue), and this app has no hue but `fault`. ON is the lit plate (white
/// track, black knob, the same inversion as SteelButtonStyle(lit:)); OFF is a resting well.
/// Not optimistic: it shows `isOn` as the caller has it, and the caller re-reads after a write.
struct SteelSwitch: View {
    let isOn: Bool
    let label: String
    let onChange: (Bool) -> Void

    var body: some View {
        Button { onChange(!isOn) } label: {
            ZStack(alignment: isOn ? .trailing : .leading) {
                Capsule().fill(isOn ? DS.silverBright : DS.bg4)
                    .overlay(Capsule().strokeBorder(isOn ? DS.silverBright : DS.lineStrong, lineWidth: 1))
                Circle().fill(isOn ? DS.graphiteText : DS.steel)
                    .frame(width: 14, height: 14)
                    .padding(3)
            }
            .frame(width: 34, height: 20)
            .animation(.easeOut(duration: 0.15), value: isOn)
            .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(label)
        .accessibilityValue(isOn ? "on" : "off")
        .help(isOn ? "\(label): on" : "\(label): off")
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
                Capsule().fill(DS.bg3)                                    // track
                Capsule().fill(DS.steel.opacity(0.28))                    // shadow: live progress
                    .frame(width: max(6, geo.size.width * ahead))
                ForEach(Array(notches.filter { $0 > bright + 0.001 && $0 < 0.999 }.prefix(1).enumerated()),
                        id: \.offset) { _, n in                           // ONLY the next boundary
                    Rectangle().fill(Color.black.opacity(0.55))
                        .frame(width: 1.5)
                        .offset(x: geo.size.width * n)
                }
                Capsule().fill(DS.silverBright)                           // bright: completed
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

/// A VISIBLE WAY OUT of every panel that can be dismissed (universal rule, user-dictated): an X at
/// the top right that does what Esc does. A popover that closes only on Esc or a click outside
/// reads as having no way to get rid of it. The content is moved down by the X's own height so
/// the button never sits on top of a control in the panel's first row.
struct Closable: ViewModifier {
    let close: () -> Void
    func body(content: Content) -> some View {
        content
            .padding(.top, 12)
            .overlay(alignment: .topTrailing) {
                Button(action: close) {
                    Image(systemName: "xmark").font(.system(size: 10, weight: .semibold))
                        .foregroundStyle(DS.steel)
                        .frame(width: 22, height: 22).contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .keyboardShortcut(.cancelAction)
                .help("Close")
                .padding(4)
            }
    }
}

extension View {
    func closable(_ close: @escaping () -> Void) -> some View { modifier(Closable(close: close)) }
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
        .background(RoundedRectangle(cornerRadius: DS.radiusChip, style: .continuous).fill(DS.bg3))
        .overlay(RoundedRectangle(cornerRadius: DS.radiusChip, style: .continuous)
            .strokeBorder(DS.line, lineWidth: 1))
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
                .frame(height: 24)   // the icon's neutral shadow
                .accessibilityLabel("Dolby Vision")
        } else {
            Image(systemName: "sparkles.tv").font(.system(size: 24, weight: .medium)).foregroundStyle(.tint)
        }
    }
}

// MARK: - header
