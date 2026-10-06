"""The tile tier: NudeNet on overlapping full-resolution tiles, for frames with no person box.

WHY THIS EXISTS (user-dictated 2026-10-05: "it doesn't understand nudity that doesn't happen with
faces"). Every detection the pipeline makes at useful resolution comes from a person CROP, and the
crops come from Apple Vision's human-rectangle request. MEASURED on 728 full-resolution frames of
real dense content: Vision finds a person on 73.1% of frames that contain a face and on only 27.1%
of frames that do not — and returns nothing at all on 36.7% of frames overall. On those frames the
crop tier does not run, so the only detector left is the whole-frame pass, which letterboxes a
3840-wide frame to 640 and was measured at 3 explicit detections where the crop tier found 64.

THE BLIND SPOT COULD NOT BE MEASURED FROM INSIDE: asking the whole-frame pass what the missing crop
tier would have found is asking the weakest instrument to audit the strongest one's absence. That
much still holds. What follows is the correction.

THE EVIDENCE THIS TIER WAS BUILT ON WAS FACES (judged 2026-10-05, same day). A tile pass on 137
no-person frames reported explicit detections on 10 where the whole frame reported 1, and that was
read as "nine frames of content the pipeline had no way to see". Every one of the 13 detections
behind that claim, rendered at full resolution and looked at, was a FACE — boxes on eyes, eyebrows,
mouths, an ear. The frames had "no person" BECAUSE each was an extreme facial close-up: Vision needs
a body to draw a human rectangle, and a 3x3 grid cuts a frame-filling face into body-part-sized
pieces that NudeNet reads as genitalia. Across every tile-tier detection judged that day — 42
FEMALE_GENITALIA_EXPOSED, 11 FEMALE_BREAST_EXPOSED (faces, a ceiling dome lamp at 0.64-0.71,
blurred background figures, male chests), 1 MALE_GENITALIA_EXPOSED, and those 13 — the count of
true positives was ZERO of 67. Detections were counted as findings before anyone looked at one.

SO THE TIER IS OFF BY DEFAULT (`run_detect.py --tiles` to opt in). It stays because it is the
instrument for the question it failed to answer: whether real nudity hides in no-person frames is
UNKNOWN, not disproved, and ground truth (`engine/evaluate.py` TIERS section) is what can settle it.
Turning it back on needs a verified true positive first, and very likely a face suppression on its
detections — that is the failure mode it demonstrated.

COST, measured: 33-73 ms per tile under load, so nine tiles is ~0.3-0.65 s per tiled frame, about
+10 to +23 minutes on a 48-minute episode's Pass 1.

RESOLUTION CORRECTION (2026-10-05, later the same night). Every hand-written experiment above called
the detector at 640, but production runs it at detect_nudity.INFERENCE_RESOLUTION = 960. So the
downscale figures were the weaker setting's: on a 3840x1600 frame the production whole-frame pass is
a 4.0x downscale (not 6.0x) and a 3x3 tile is ~1.3x (not 2.3x). The verdict does not move — a face
read as genitalia is false at any size — but a measurement of "what the pipeline misses" must run
the pipeline's own worker (run_detect.py), never a hand call to detect() with a literal size.
"""

# A 3x3 grid on a 4K frame gives each tile ~1280x533, a 2.3x downscale to the detector's 640 input
# against the whole frame's 6.0x. Finer grids were not measured and cost linearly.
TILE_COLS = 3
TILE_ROWS = 3
# Tiles overlap because a subject on a seam is clipped in both neighbours, and a clipped breast is a
# different object to the detector than a whole one. 15% of a tile edge is ~190 px at 4K, wider than
# any single part the model names.
TILE_OVERLAP = 0.15


def tile_rects(w, h, cols=TILE_COLS, rows=TILE_ROWS, overlap=TILE_OVERLAP):
    """PURE. [(x, y, w, h)] covering the whole frame, overlapping, clamped to the frame.

    Deterministic and total: every pixel of the frame is inside at least one tile, so there is no
    region the tier silently declines to look at."""
    if w <= 0 or h <= 0 or cols <= 0 or rows <= 0:
        return []
    tw, th = w / float(cols), h / float(rows)
    ow, oh = tw * overlap, th * overlap
    out = []
    for r in range(rows):
        for c in range(cols):
            x0 = max(0, int(c * tw - ow))
            y0 = max(0, int(r * th - oh))
            x1 = min(w, int((c + 1) * tw + ow))
            y1 = min(h, int((r + 1) * th + oh))
            if x1 > x0 and y1 > y0:
                out.append((x0, y0, x1 - x0, y1 - y0))
    return out


def offset_to_frame(box, rect):
    """PURE. A box in tile pixels -> the same box in frame pixels."""
    bx, by, bw, bh = box
    tx, ty = rect[0], rect[1]
    return [bx + tx, by + ty, bw, bh]


def detect_tiles(sess, bgr, detect, labels, score_floor, size,
                 cols=TILE_COLS, rows=TILE_ROWS, overlap=TILE_OVERLAP, exclusive_group=None):
    """NudeNet on each tile. Returns (detections in FRAME pixels, tiles actually run).

    `detect` is passed in rather than imported so this composes without dragging onnxruntime into a
    unit test — the same seam `persons.detect_persons` uses."""
    if bgr is None or getattr(bgr, "size", 0) == 0:
        return [], 0
    h, w = bgr.shape[:2]
    found, ran = [], 0
    for rect in tile_rects(w, h, cols, rows, overlap):
        x, y, tw, th = rect
        sub = bgr[y:y + th, x:x + tw]
        if sub is None or sub.size == 0:
            continue
        ran += 1
        for d in detect(sess, sub, labels, score_floor, size, exclusive_group=exclusive_group):
            found.append(dict(d, box=offset_to_frame(d["box"], rect)))
    return found, ran


def should_tile(people, always=False):
    """PURE. Run the tile tier on this frame?

    The measured trigger is "Vision found nobody", because that is the condition under which the
    crop tier contributes nothing and the blind spot was demonstrated. `always` is the escape hatch
    for measuring whether tiles also pay where a person WAS found — an open question, deliberately
    not the default, because turning it on costs every frame ~0.29 s to answer a question no
    measurement has asked yet."""
    return True if always else not people
