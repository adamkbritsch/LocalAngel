import SwiftUI

// Safe by default. Discretion's review cards are built from frames of the very content it exists to
// cover, so opening the app used to put a grid of them on screen before Adam had asked for anything —
// which is the one moment he has no control over. Everything film-derived is now COVERED until it is
// revealed deliberately, and the reveal never survives a launch.
//
// NOT A BLUR. A heavily blurred nude is still recognisably a nude, and a blur is a rendering of the
// pixels — one layout bug, one animation frame, one screenshot mid-transition and it is the picture.
// Covered means the file is NEVER READ: NSImage(contentsOfFile:) is not called, so there is nothing
// on screen to leak. That is the only version of this feature that actually keeps its promise, and it
// is why the cover lives inside the image view rather than on top of it.

/// A frame from the film, drawn only when it may be seen.
///
/// `revealed` is the whole gate. When it is false this view has no access to the pixels at all — it
/// does not load, decode, cache or draw them — so no combination of clipping, opacity or transition
/// can uncover them by accident.
struct FilmImage: View {
    let path: String?
    let revealed: Bool
    var height: CGFloat? = 124
    var contentMode: ContentMode = .fill
    /// Shown ON the cover. A grid of covered cards is otherwise a grid of identical boxes, and the
    /// card's own label sits below the fold in a 620pt window — so without this, covering the frames
    /// would mean nothing on screen says WHICH moment each card is, and the cover would have to be
    /// switched off just to navigate.
    var caption: String?
    /// WHERE THE MASK WILL LAND, as fractions of the whole frame. Drawn as the render draws it —
    /// filled black — so the card shows the actual output rather than a rectangle you have to
    /// imagine filled. Empty for a language moment, or for one with nothing localised yet.
    var masks: [[Double]] = []
    /// Nil makes the cover inert — used where a tap already means something else and the reveal
    /// belongs to an enclosing control.
    var onReveal: (() -> Void)?
    /// The app's store (2026-12-26, the Ally move). The engine may live on another machine, and a
    /// path into its scratch or state directory is not a local file — the store knows the engine's
    /// base and token and serves the fallback fetch through /api/asset.
    var store: AppStore?

    var body: some View {
        Group {
            if !revealed {
                cover
            } else if let p = path {
                FilmFrame(path: p, store: store, contentMode: contentMode, masks: masks)
            } else {
                missing
            }
        }
        .frame(height: height)
        .clipShape(RoundedRectangle(cornerRadius: DS.radiusControl, style: .continuous))
    }

    /// Deliberately distinct from `missing`. "There is a picture and you have not asked for it" and
    /// "there is no picture" are different facts, and reading one as the other would send Adam
    /// hunting for a broken asset that is merely covered.
    private var cover: some View {
        ZStack {
            Rectangle().fill(DS.bg3)
            VStack(spacing: 5) {
                Image(systemName: "eye.slash")
                    .font(.system(size: 15))
                    .foregroundStyle(DS.steel)
                if let c = caption, !c.isEmpty {
                    Text(c)
                        .font(.system(size: 10, weight: .medium))
                        .foregroundStyle(DS.steel)
                        .lineLimit(1)
                        .padding(.horizontal, 8)
                }
                if onReveal != nil {
                    Text("click to reveal")
                        .font(.system(size: 9))
                        .foregroundStyle(DS.steelDim)
                }
            }
        }
        .overlay(
            RoundedRectangle(cornerRadius: DS.radiusControl, style: .continuous)
                .strokeBorder(DS.steelDim.opacity(0.35), style: StrokeStyle(lineWidth: 0.8, dash: [3, 3]))
        )
        .contentShape(Rectangle())
        .onTapGesture { onReveal?() }
        .help(onReveal == nil ? "Covered" : "Covered — click to reveal just this one")
    }

    private var missing: some View {
        Rectangle().fill(DS.bg3)
            .overlay(Image(systemName: "photo")
                .font(.system(size: 16)).foregroundStyle(DS.steelDim.opacity(0.5)))
    }
}

/// The picture half of FilmImage, split out so the load can be ASYNC (2026-12-26, the Ally move).
/// The engine may run on the Ally, where the review-asset paths are not local files at all, so the
/// local read is tried first and a failure falls back to fetching the same bytes over /api/asset.
/// While a remote fetch is in flight the box says "loading", not "missing": those are different facts
/// and the cover's own comment already makes the case for not confusing them.
private struct FilmFrame: View {
    let path: String
    let store: AppStore?
    let contentMode: ContentMode
    let masks: [[Double]]
    @State private var img: NSImage?

    var body: some View {
        Group {
            if let img {
                Image(nsImage: img).resizable().aspectRatio(contentMode: contentMode)
                    // OVERLAID ON THE IMAGE, not on the pane. aspectRatio makes this view's frame
                    // the FITTED image, so the overlay's coordinate space is the picture itself —
                    // which is the whole trick. Measuring against the pane instead puts every box
                    // off by the letterbox whenever the pane's aspect differs from the frame's,
                    // and it differs constantly because the pane is whatever the window leaves.
                    .overlay {
                        GeometryReader { g in
                            ForEach(masks.indices, id: \.self) { i in
                                let b = masks[i]
                                if b.count >= 4 {
                                    Rectangle()
                                        .fill(Color.black)
                                        // A hairline rim, which the render does NOT draw. Without
                                        // it a black box on a dark shot is invisible and the card
                                        // cannot be judged at all; it reads as a UI edge rather
                                        // than as part of the picture.
                                        .overlay(Rectangle().strokeBorder(DS.lineStrong, lineWidth: 1))
                                        .frame(width: max(1, g.size.width * b[2]),
                                               height: max(1, g.size.height * b[3]))
                                        .position(x: g.size.width * (b[0] + b[2] / 2),
                                                  y: g.size.height * (b[1] + b[3] / 2))
                                }
                            }
                        }
                    }
            } else {
                Rectangle().fill(DS.bg3)
                    .overlay(ProgressView().controlSize(.small).tint(DS.steelDim))
            }
        }
        .task(id: path) {
            let local = NSImage(contentsOfFile: path)
            if let local {
                img = local
            } else if let store {
                img = await store.assetImage(path: path)
            }
        }
    }
}

/// Lifts the mask boxes off the preview so what they cover can be judged.
///
/// Shown only when there is something to lift — a revealed frame with at least one box. A language
/// moment has no boxes and a covered frame has no picture, and a control that is present but does
/// nothing in both of those states is worse than one that is absent in them (universal rule: hide
/// inert controls rather than disabling them).
///
/// States the CURRENT STATE, like the cover control, because the question at a glance is "am I
/// looking at the output or at the source" — the two readings of the same card that mean opposite
/// things.
struct MaskToggle: View {
    let showing: Bool
    /// How many boxes are on this frame, so the label says what is at stake before it is pressed.
    let count: Int
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: 5) {
                Image(systemName: showing ? "rectangle.fill" : "rectangle.dashed")
                    .font(.system(size: 10))
                Text(showing ? (count == 1 ? "1 box" : "\(count) boxes") : "boxes lifted")
                    .font(.system(size: 10, weight: showing ? .regular : .semibold))
            }
        }
        .buttonStyle(SteelButtonStyle(lit: !showing))
        .help(showing
              ? "The mask is drawn where the render will put it. Press P to lift it and see what it covers."
              : "The mask is lifted — this is the source frame, not the output. Press P to put it back.")
    }
}

/// The global cover control. Lives in the app's own title bar, so it is reachable from every screen
/// and is the first thing in reading order — a safety control that has to be hunted for is not one.
///
/// It states the CURRENT STATE rather than the action, because the question being answered at a glance
/// is "can this window show me nudity right now", not "what would this button do".
struct RevealToggle: View {
    let revealed: Bool
    /// How many cards are individually revealed while the global state is covered, so a window that
    /// is not as covered as it looks says so.
    let individually: Int
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: 5) {
                Image(systemName: revealed ? "eye" : "eye.slash").font(.system(size: 10))
                Text(label).font(.system(size: 10, weight: revealed ? .semibold : .regular))
            }
        }
        .buttonStyle(SteelButtonStyle(lit: revealed))
        .help(revealed
              ? "Frames are visible. Press E to cover them."
              : "Frames are covered, and they always are when the app opens. Press E to reveal.")
    }

    private var label: String {
        if revealed { return "frames visible" }
        if individually > 0 { return "covered (\(individually) shown)" }
        return "frames covered"
    }
}
