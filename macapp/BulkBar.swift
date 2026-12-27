import SwiftUI

// Bulk selection and decision, with the preview that stands between a keystroke and the film.
//
// WHY IT IS NEEDED: one scanned episode produced 318 FEMALE_BREAST_EXPOSED detections. Deciding
// those one card at a time is what makes review not worth doing, and a review step nobody completes
// is a filter that never ships.
//
// WHY IT IS DANGEROUS, and what this UI does about it: a bulk action is also the fastest way to
// destroy an hour of careful work. Three things guard it, and all three are visible rather than
// implied. An empty predicate selects NOTHING rather than everything, so a mis-click cannot address
// the whole film. The PREVIEW is a separate step that names what would change, what is already at
// that decision, and what the engine refuses — a "mute" on a nudity moment does nothing, and the
// honest thing is to say so before the user presses the key rather than to apply it silently and
// let them believe it worked. And undo is a first-class control that stays on screen afterwards
// with the count it would restore, not a menu item somebody has to remember exists.
//
// The palette follows the house rule: hidden when inert rather than disabled, so the bar is empty
// until a selection exists and the Apply control only appears once a preview has been taken.

struct BulkPreviewDTO: Decodable {
    var would_change: Int?
    var already: Int?
    var refused: Int?
    var refused_reason: String?
}

struct BulkResultDTO: Decodable {
    var changed: Int?
    var undo_token: String?
    var undone: Int?
    var message: String?
    /// The engine restored what it safely could and held back moments that were decided again
    /// AFTER the bulk. Pushing past overwrites those — decisions Adam made himself — so the app
    /// asks first and shows his own words back to him. It is never offered for a BLOCK: a newer
    /// bulk that has not been stepped back has no escape but stepping it back.
    var needs_force: Bool?
}

struct BulkBar: View {
    @ObservedObject var store: AppStore

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 6) {
                Text("SELECT")
                    .font(.system(size: 9, weight: .semibold))
                    .foregroundStyle(DS.steelDim)

                Menu {
                    Button("any label") { store.bulkLabel = nil; Task { await store.bulkCount() } }
                    ForEach(store.labelsPresent, id: \.self) { l in
                        Button(l) { store.bulkLabel = l; Task { await store.bulkCount() } }
                    }
                } label: {
                    Text(store.bulkLabel ?? "any label").font(.system(size: 10))
                }
                .menuStyle(.borderlessButton)
                .fixedSize()

                Menu {
                    Button("any bucket") { store.bulkBucket = nil; Task { await store.bulkCount() } }
                    ForEach(["high_confidence", "review", "low_confidence"], id: \.self) { b in
                        Button(b) { store.bulkBucket = b; Task { await store.bulkCount() } }
                    }
                } label: {
                    Text(store.bulkBucket ?? "any bucket").font(.system(size: 10))
                }
                .menuStyle(.borderlessButton)
                .fixedSize()

                Menu {
                    Button("any decision") { store.bulkDecision = nil; Task { await store.bulkCount() } }
                    Button("pending") { store.bulkDecision = "pending"; Task { await store.bulkCount() } }
                } label: {
                    Text(store.bulkDecision ?? "any decision").font(.system(size: 10))
                }
                .menuStyle(.borderlessButton)
                .fixedSize()

                Spacer()

                // Hidden, not greyed: an undo control with nothing to undo is noise.
                if let ask = store.undoNeedsForce {
                    HStack(spacing: 5) {
                        Image(systemName: "exclamationmark.triangle").font(.system(size: 9))
                        Text(ask).font(.system(size: 10)).lineLimit(2)
                    }
                    .foregroundStyle(DS.fault)
                    Button {
                        Task { await store.bulkUndo(force: true) }
                    } label: { Text("undo anyway").font(.system(size: 10, weight: .semibold)) }
                        .buttonStyle(SteelButtonStyle(lit: true))
                    Button { store.undoNeedsForce = nil } label: {
                        Text("keep them").font(.system(size: 10))
                    }
                    .buttonStyle(SteelButtonStyle(lit: false))
                } else if store.undoAvailable > 0 {
                    Button {
                        Task { await store.bulkUndo() }
                    } label: {
                        HStack(spacing: 4) {
                            Image(systemName: "arrow.uturn.backward").font(.system(size: 10))
                            Text("undo \(store.undoAvailable)").font(.system(size: 10, weight: .medium))
                        }
                    }
                    .buttonStyle(SteelButtonStyle(lit: false))
                }
            }

            if store.bulkSelected > 0 {
                HStack(spacing: 6) {
                    Text("\(store.bulkSelected) selected")
                        .font(.system(size: 10, weight: .medium))
                        .foregroundStyle(DS.steelBright)

                    // THE DECISION ITSELF, not its shortcut letter (review 2026-12-27: this sent
                    // "b" where the engine expects "blackout", so every bulk preview came back
                    // "unknown decision" and nothing could ever be applied from here). Labelled
                    // in words for the same reason: a lone letter says nothing about what a
                    // press will do to thirty moments.
                    ForEach(DecisionKind.allCases.filter { $0 != .pending }, id: \.rawValue) { d in
                        Button {
                            Task { await store.bulkPreview(d.rawValue) }
                        } label: {
                            HStack(spacing: 4) {
                                Image(systemName: d.glyph).font(.system(size: 10))
                                Text(d.label).font(.system(size: 10))
                            }
                        }
                        .buttonStyle(SteelButtonStyle(lit: store.bulkPending == d.rawValue))
                        .help(d.explains)
                    }
                    Spacer()
                }

                if let p = store.bulkPreviewResult, let want = store.bulkPending {
                    previewRow(p, want)
                }
            }
        }
        .padding(8)
        .background(
            RoundedRectangle(cornerRadius: DS.radiusControl, style: .continuous)
                .fill(DS.bg3)
        )
    }

    /// The step between the keystroke and the film. It names the refusals out loud: a decision the
    /// category does not support is REFUSED, not quietly dropped, because a user who believes 30
    /// moments were muted and finds they were not has lost trust in every other number on screen.
    private func previewRow(_ p: BulkPreviewDTO, _ want: String) -> some View {
        HStack(spacing: 8) {
            Text("\(p.would_change ?? 0) would change")
                .font(.system(size: 10, weight: .medium))
                .foregroundStyle(DS.steelBright)
            if (p.already ?? 0) > 0 {
                Text("\(p.already ?? 0) already \(DecisionKind.of(want).label.lowercased())")
                    .font(.system(size: 10)).foregroundStyle(DS.steelDim)
            }
            if (p.refused ?? 0) > 0 {
                HStack(spacing: 3) {
                    Image(systemName: "exclamationmark.triangle").font(.system(size: 9))
                    Text("\(p.refused ?? 0) refused: \(p.refused_reason ?? "does not fit")")
                        .font(.system(size: 10))
                }
                .foregroundStyle(DS.fault)
            }
            Spacer()
            if (p.would_change ?? 0) > 0 {
                Button {
                    Task { await store.bulkApply(want) }
                } label: {
                    Text("Apply to \(p.would_change ?? 0)").font(.system(size: 10, weight: .semibold))
                }
                .buttonStyle(SteelButtonStyle(lit: true))
            }
            Button { store.clearBulkPreview() } label: {
                Text("cancel").font(.system(size: 10))
            }
            .buttonStyle(SteelButtonStyle(lit: false))
        }
    }
}
