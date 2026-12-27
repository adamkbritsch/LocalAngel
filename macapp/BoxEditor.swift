import SwiftUI

// Dragging a box to the right place on one frame, and carrying that correction through the shot.
//
// THE CORRECTION HAS TO SURVIVE. The detector re-derives boxes whenever a threshold, padding or
// smoothing value changes — that is a design requirement, so that tuning never costs a re-scan. The
// consequence is that a hand-placed box sits in the path of a process whose whole job is to
// overwrite boxes, so every keyframe this editor writes is marked manual and the propagation rules
// treat an existing manual keyframe as an ANCHOR it will not cross. A propagate that silently erased
// an earlier correction would destroy work with no undo and no message, which is the worst failure
// available to an editing tool.
//
// AND IT MUST NOT CROSS A CUT. The mask design rests on a moment being confined to one shot, so that
// a mask can never bleed across a genuine cut by even one frame. Propagation therefore stops at the
// shot bounds, and this sheet SAYS where it will stop before the user commits — a control whose
// reach is invisible is one the user has to learn by being surprised.
//
// The picture under the rectangle is the representative frame at the sampled resolution, not the
// 4K source. That is honest about what is being edited: boxes are normalised against the active
// picture area, so the same numbers apply at any resolution, and showing a proxy avoids implying a
// precision the sampling never had.

struct BoxEditor: View {
    let moment: MomentDTO
    @ObservedObject var store: AppStore
    var onClose: () -> Void

    @State private var box: [Double]          // x, y, w, h normalised against the active area
    @State private var mode = "translate"
    @State private var scope = "forward"
    @State private var dragStart: [Double]?

    init(moment: MomentDTO, store: AppStore, onClose: @escaping () -> Void) {
        self.moment = moment
        self.store = store
        self.onClose = onClose
        _box = State(initialValue: moment.box ?? [0.35, 0.35, 0.3, 0.3])
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text(moment.text ?? moment.label ?? "box")
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(DS.steelBright)
                Spacer()
                Button { onClose() } label: { Image(systemName: "xmark").font(.system(size: 11)) }
                    .buttonStyle(SteelButtonStyle(lit: false))
            }

            canvas

            HStack(spacing: 6) {
                Text("MODE").font(.system(size: 9, weight: .semibold)).foregroundStyle(DS.steelDim)
                ForEach([("translate", "move the box, keep its size"),
                         ("replace", "use exactly this rectangle")], id: \.0) { key, help in
                    Button { mode = key } label: { Text(key).font(.system(size: 10)) }
                        .buttonStyle(SteelButtonStyle(lit: mode == key))
                        .help(help)
                }
                Spacer()
                Text("CARRY").font(.system(size: 9, weight: .semibold)).foregroundStyle(DS.steelDim)
                ForEach(["backward", "forward", "both"], id: \.self) { key in
                    Button { scope = key } label: { Text(key).font(.system(size: 10)) }
                        .buttonStyle(SteelButtonStyle(lit: scope == key))
                }
            }

            reachNote

            HStack(spacing: 6) {
                Spacer()
                Button {
                    Task { await store.editBox(moment, box: box, mode: mode, scope: "none"); onClose() }
                } label: { Text("this frame only").font(.system(size: 10)) }
                    .buttonStyle(SteelButtonStyle(lit: false))
                Button {
                    Task { await store.editBox(moment, box: box, mode: mode, scope: scope); onClose() }
                } label: { Text("carry \(scope)").font(.system(size: 10, weight: .semibold)) }
                    .buttonStyle(SteelButtonStyle(lit: true))
            }
        }
        .padding(14)
        .frame(width: 560)
        .background(DS.bgBase)
    }

    /// Where the correction will actually stop. Naming the anchor and the cut is the difference
    /// between a tool the user trusts and one they poke at to find its edges.
    private var reachNote: some View {
        HStack(spacing: 5) {
            Image(systemName: "info.circle").font(.system(size: 9))
            Text(reachText).font(.system(size: 10))
        }
        .foregroundStyle(DS.steelDim)
    }

    private var reachText: String {
        let shot = moment.shot_id.map { "shot \($0)" } ?? "this shot"
        if scope == "none" { return "changes frame \(moment.start_frame ?? 0) and nothing else" }
        return "carries \(scope) inside \(shot), stopping at the cut or at an earlier hand-placed box"
    }

    private var canvas: some View {
        GeometryReader { geo in
            ZStack(alignment: .topLeading) {
                // Covered like everywhere else. Positioning a box obviously needs the frame, but
                // OPENING this sheet is not the same as asking to see it — the sheet can be reached
                // from a keystroke, and the whole point of the cover is that nothing film-derived
                // appears without being asked for. Tap the cover, or press E.
                FilmImage(path: moment.review_assets?.representative,
                          revealed: store.mayShow(moment),
                          height: nil,
                          contentMode: .fit,
                          onReveal: { store.reveal(moment) },
                          store: store)
                let r = rect(in: geo.size)
                Rectangle()
                    .strokeBorder(DS.steelBright, lineWidth: 1.5)
                    .background(Rectangle().fill(Color.black.opacity(0.55)))
                    .frame(width: r.width, height: r.height)
                    .offset(x: r.minX, y: r.minY)
                    .gesture(
                        DragGesture()
                            .onChanged { g in
                                if dragStart == nil { dragStart = box }
                                guard let s = dragStart else { return }
                                let dx = Double(g.translation.width / geo.size.width)
                                let dy = Double(g.translation.height / geo.size.height)
                                box = clamp([s[0] + dx, s[1] + dy, s[2], s[3]])
                            }
                            .onEnded { _ in dragStart = nil }
                    )
                // Bottom-right handle resizes. Kept small and at one corner only: a rectangle with
                // eight handles invites precision the 2 fps sampling cannot support.
                Rectangle()
                    .fill(DS.steelBright)
                    .frame(width: 9, height: 9)
                    .offset(x: r.maxX - 5, y: r.maxY - 5)
                    .gesture(
                        DragGesture()
                            .onChanged { g in
                                if dragStart == nil { dragStart = box }
                                guard let s = dragStart else { return }
                                let dw = Double(g.translation.width / geo.size.width)
                                let dh = Double(g.translation.height / geo.size.height)
                                box = clamp([s[0], s[1], max(0.02, s[2] + dw), max(0.02, s[3] + dh)])
                            }
                            .onEnded { _ in dragStart = nil }
                    )
            }
        }
        .frame(height: 300)
        .clipShape(RoundedRectangle(cornerRadius: DS.radiusControl, style: .continuous))
    }

    private func rect(in size: CGSize) -> CGRect {
        CGRect(x: CGFloat(box[0]) * size.width, y: CGFloat(box[1]) * size.height,
               width: CGFloat(box[2]) * size.width, height: CGFloat(box[3]) * size.height)
    }

    /// Clamped here as well as in the engine. The engine's clamp is the one that counts, but a
    /// rectangle that visually escapes the frame while being silently corrected on submit would
    /// teach the user the wrong thing about where the box is.
    private func clamp(_ b: [Double]) -> [Double] {
        var w = min(max(0.02, b[2]), 1.0)
        var h = min(max(0.02, b[3]), 1.0)
        let x = min(max(0.0, b[0]), 1.0 - w)
        let y = min(max(0.0, b[1]), 1.0 - h)
        w = min(w, 1.0 - x)
        h = min(h, 1.0 - y)
        return [x, y, w, h]
    }
}
