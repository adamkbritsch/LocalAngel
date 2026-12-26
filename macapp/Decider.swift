import SwiftUI

// VidAngel's decider, in this pane (2026-12-26).
//
// VidAngel's review surface is not a list: it is the FILM, one horizontal band, every tagged
// segment sitting where it happens, the focused segment enlarged with handles on its start and
// end. Two pieces of that, adapted to what this app already is:
//
//   FilmTimeline   — VidAngel's FilterTimelineBar, ported flat: the whole film as one band,
//                    segments at real positions, click one to focus it, click empty picture to
//                    focus whatever is nearest. Their blue/white/near-black become brightness
//                    tiers by what the decision does to the footage — state is brightness,
//                    never hue.
//   SegmentEditor  — the focused moment enlarged, with a draggable handle on each bound.
//                    Dragging previews locally; releasing commits through /api/trim, and a
//                    refused trim snaps the handle back rather than drawing a lie.
//
// A moment too short to see at film scale (a 100-frame moment on a feature is well under a
// point wide) is why the moment LIST survives beside this: the band answers "where", the list
// still answers "which one is next".

/// The whole film as one flat band — VidAngel's FilterTimelineBar, ported (2026-12-26).
///
/// Their bar, read from the live site's bundle: one flat SVG stretched to the modal's full
/// width, base = the whole runtime ALWAYS drawn, a rectangle per enabled tag — bright for
/// audio tags (footage remains, only the sound changes), near-black for visual tags (footage
/// removed) — and no block ever thinner than the smallest per-mille minimum (3, then 2, then
/// 1) that still leaves 20%+ of the bar uncovered. No rounded corners, no labels, no chrome.
///
/// Two adaptations here: their hue becomes brightness tiers by what the decision does to the
/// footage (gone sits forward, altered-but-present mid, undecided faintest), and the band stays
/// clickable — a block focuses that moment, bare picture focuses the nearest one. A moment too
/// short to see at film scale is why the list survives beside this.
struct FilmTimeline: View {
    @ObservedObject var store: AppStore
    let shown: [MomentDTO]

    /// The film's frame count: the coverage strip's total when the film has been measured, else
    /// the last moment's end (a scanned queue always ends inside the film), else one frame — so a
    /// film with no data draws an empty band instead of dividing by zero.
    private var totalFrames: Int {
        if let t = store.state.coverage?.total_frames, t > 0 { return t }
        let end = shown.map { ($0.end_frame ?? 0) }.max() ?? 0
        return max(1, end)
    }

    var body: some View {
        GeometryReader { geo in
            ZStack(alignment: .topLeading) {
                // The film itself, always full width and full height — VidAngel's base band is
                // the runtime even with nothing enabled, and a bare band still answers "where".
                // The hairline edge is the one piece of chrome this dark-on-dark card needs;
                // their bar sits on white and needs none.
                Rectangle().fill(DS.bg4)
                Canvas { ctx, size in
                    let minW = minBlockWidth(totalFrames: totalFrames)
                    for (idx, m) in shown.enumerated() {
                        let a = m.start_frame ?? 0
                        let b = max(a + 1, m.end_frame ?? a + 1)
                        let x = Double(a) / Double(totalFrames) * size.width
                        let w = max(minW / 1000.0 * size.width,
                                    Double(b - a) / Double(totalFrames) * size.width)
                        ctx.fill(Path(CGRect(x: x, y: 0, width: w, height: size.height)),
                                 with: .color(tier(m)))
                        if idx == store.cursor {
                            ctx.stroke(Path(CGRect(x: x - 1, y: 0.5, width: w + 2, height: size.height - 1)),
                                       with: .color(DS.steelBright), lineWidth: 1.2)
                        }
                    }
                }
            }
            .overlay(Rectangle().strokeBorder(DS.line, lineWidth: 1))
            .contentShape(Rectangle())
            .onTapGesture { loc in
                // On a block: focus that moment. On bare picture: focus whatever is NEAREST —
                // the same reasoning as the coverage strip's click, since most of a film's
                // length contains no moment at all.
                let f = Int((loc.x / max(1, geo.size.width)) * Double(totalFrames))
                if let idx = shown.firstIndex(where: {
                    let a = $0.start_frame ?? 0
                    let b = max(a + 1, $0.end_frame ?? a + 1)
                    return a <= f && f < b
                }) {
                    store.cursor = idx
                } else {
                    store.focusNear(frame: f)
                }
            }
        }
        .help("The whole film, one band. Click a segment to focus it, or empty picture to focus the nearest moment.")
    }

    /// VidAngel's minimum-block-width rule, verbatim from their bundle: the smallest per-mille
    /// minimum (3, then 2, then 1) such that enabled blocks still leave 20%+ of the bar
    /// uncovered — otherwise a heavily-tagged film smears into one solid band that hides the
    /// picture between segments.
    private func minBlockWidth(totalFrames: Int) -> Double {
        for minPM in [3.0, 2.0, 1.0] {
            var units = 0.0
            for m in shown {
                let a = m.start_frame ?? 0
                let b = max(a + 1, m.end_frame ?? a + 1)
                units += max(Double(b - a) / Double(totalFrames) * 1000.0, minPM)
            }
            if 1 - min(units / 1000.0, 1) > 0.8 { return minPM }
        }
        return 1.0
    }

    /// What the decision does to the footage, as a brightness tier: gone or covered (cut family,
    /// blackout, box) sits forward, altered-but-present (mute) mid, decided-and-unchanged faint,
    /// undecided faintest. Their white-vs-near-black split, on a ramp that carries state.
    private func tier(_ m: MomentDTO) -> Color {
        switch DecisionKind.of(m.decision) {
        case .cut, .cutMask, .skip, .blackout, .blackBox: return DS.steelBright
        case .mute:      return DS.steel.opacity(0.80)
        case .doesntCount: return DS.steel.opacity(0.45)
        case .pending:   return DS.steelDim.opacity(0.35)
        }
    }
}

/// The focused moment, enlarged, with a handle on each bound. VidAngel's trim: drag the start or
/// end, the band previews it live, release commits to the engine.
struct SegmentEditor: View {
    @ObservedObject var store: AppStore
    let moment: MomentDTO?

    @State private var draftStart = 0
    @State private var draftEnd = 1
    // A drag measures from the bound it grabbed, so the frame delta is relative to where the
    // handle started; the anchor is that bound, taken when the gesture begins.
    @State private var dragAnchor = 0
    @State private var draggingStart = false
    @State private var draggingEnd = false

    private var savedStart: Int { moment?.start_frame ?? 0 }
    private var savedEnd: Int { moment?.end_frame ?? 1 }
    private var dirty: Bool { moment != nil && (draftStart != savedStart || draftEnd != savedEnd) }

    var body: some View {
        Group {
            if let m = moment {
                VStack(alignment: .leading, spacing: 5) {
                    HStack(spacing: 6) {
                        Image(systemName: DecisionKind.of(m.decision).glyph)
                            .font(.system(size: 9, weight: .semibold))
                            .foregroundStyle(DecisionKind.of(m.decision).tone)
                        Text(m.text ?? m.label ?? "—")
                            .font(.system(size: 10, weight: .semibold))
                            .foregroundStyle(DS.steelBright)
                            .lineLimit(1)
                        Spacer(minLength: 4)
                        Text("\(Timecode.label(draftStart, num: store.state.coverage?.rate_num, den: store.state.coverage?.rate_den)) – \(Timecode.label(draftEnd, num: store.state.coverage?.rate_num, den: store.state.coverage?.rate_den))")
                            .font(.system(size: 9)).monospacedDigit()
                            .foregroundStyle(dirty ? DS.steelBright : DS.steelDim)
                        if dirty {
                            Text("trim").font(.system(size: 8, weight: .semibold))
                                .foregroundStyle(DS.steelBright)
                        }
                    }
                    band(m)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            } else {
                HStack {
                    Text("—").font(.system(size: 10)).foregroundStyle(DS.steelDim)
                    Spacer()
                }
            }
        }
        .padding(.horizontal, 8).padding(.vertical, 6)
        .panel(DS.radiusControl, inset: true)
        .onChange(of: moment?.identity) { _, _ in syncDraft() }
        .onAppear { syncDraft() }
    }

    private func syncDraft() {
        draftStart = savedStart
        draftEnd = max(draftStart + 1, savedEnd)
    }

    /// The zoomed segment: the moment's own span plus a margin of the picture around it, so a
    /// handle can be dragged outward at all. Handles sit on the moment's true bounds. The view
    /// window is derived from the SAVED bounds only — a live window would re-scale under the
    /// pointer mid-drag and the handle would run away from the grab.
    private func band(_ m: MomentDTO) -> some View {
        GeometryReader { geo in
            let margin = max(30, max(1, savedEnd - savedStart) / 4)
            let lo = max(0, savedStart - margin)
            let range = max(1, savedEnd + margin - lo)
            let px = geo.size.width / Double(range)
            let xStart = Double(draftStart - lo) * px
            let xEnd = Double(draftEnd - lo) * px
            ZStack(alignment: .topLeading) {
                // The picture around the moment, dim; the moment itself, brighter.
                RoundedRectangle(cornerRadius: DS.radiusChip)
                    .fill(DS.bg3)
                    .frame(width: geo.size.width, height: 18)
                    .offset(y: 2)
                RoundedRectangle(cornerRadius: DS.radiusChip)
                    .fill(DS.steel.opacity(0.35))
                    .frame(width: max(2, xEnd - xStart), height: 18)
                    .offset(x: xStart, y: 2)
                handle(x: xStart - 3, px: px, lo: lo, range: range, isStart: true)
                handle(x: xEnd - 3, px: px, lo: lo, range: range, isStart: false)
            }
        }
        .frame(height: 22)
        .clipShape(Rectangle())
    }

    private func handle(x: CGFloat, px: Double, lo: Int, range: Int, isStart: Bool) -> some View {
        RoundedRectangle(cornerRadius: 2)
            .fill(DS.steelBright)
            .frame(width: 6, height: 22)
            .offset(x: x, y: 0)
            // 14pt of grab, not 6: the visible handle is a sliver and a reviewer aiming at it
            // with a trackpad deserves a forgiving target.
            .frame(width: 14, height: 22, alignment: .center)
            .contentShape(Rectangle())
            .gesture(
                DragGesture(minimumDistance: 0)
                    .onChanged { g in
                        if isStart {
                            if !draggingStart {
                                draggingStart = true
                                dragAnchor = savedStart
                            }
                            let df = Int((g.translation.width / px).rounded())
                            let a = min(max(dragAnchor + df, 0), draftEnd - 1)
                            if a != draftStart { draftStart = a }
                        } else {
                            if !draggingEnd {
                                draggingEnd = true
                                dragAnchor = savedEnd
                            }
                            let df = Int((g.translation.width / px).rounded())
                            let b = max(min(dragAnchor + df, totalBound()), draftStart + 1)
                            if b != draftEnd { draftEnd = b }
                        }
                    }
                    .onEnded { _ in
                        draggingStart = false; draggingEnd = false
                        if let m = moment { commit(m) }
                    }
            )
    }

    /// How far a handle may be dragged outward: the coverage total when the film is measured,
    /// else the moment's own end (no evidence to stretch past it). The engine also refuses
    /// frames outside the film, and a refusal snaps back via `commit`'s failure path.
    private func totalBound() -> Int {
        if let t = store.state.coverage?.total_frames, t > 0 { return t - 1 }
        return moment?.end_frame ?? moment?.start_frame ?? 0
    }

    private func commit(_ m: MomentDTO) {
        guard dirty else { return }
        let a = draftStart, b = draftEnd
        Task {
            let ok = await store.trim(m, startFrame: a, endFrame: b)
            if !ok {
                // The engine refused (out of film, inverted): the handles must not stay where
                // the engine refuses to put them, so they snap back to the saved bounds.
                withAnimation(.easeOut(duration: 0.15)) { syncDraft() }
            }
        }
    }
}