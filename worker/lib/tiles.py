"""The tile tier: NudeNet on overlapping full-resolution tiles, on every frame. ON BY DEFAULT.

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

SO THE TIER WAS TURNED OFF (`run_detect.py --tiles` to opt in), kept as the instrument for a
question it had not answered: whether real nudity hides where the production tiers cannot see it.

ANSWERED, AND THE TIER IS ON (2026-10-05, against ground truth). Herogasm 30:00-35:00 — 599 frames
at stride 1, 25 nudity regions reviewed exhaustively by two readers plus a tie-break — scored with
evaluate.py's TIERS section. The production tiers (whole frame + person crops) reached 20 of 25; the
5 they missed were red-laser-lit buttocks (3), a dark blurred breast, and a breast in the background.
The 3x3 tile pass on EVERY frame reached all 5, and every tile box over them, rendered and looked at,
was real nudity. Through the engine under the recall calibration: nudity recall 76.9% -> 96.2%
(25/26 in the examined spans; the one left is a tiny distant figure no tier saw), offered moments
92 -> 157, precision 21.7% -> 15.9%. That is the trade the product asks for: a missed region is a
failure, an extra card is a keystroke.

  variant (same frames)          recall  offered  s/frame   blind spots reached
  production, no tiles           76.9%      92     0.19*    0 of 5
  2x2 tiles at 960               92.3%     123     0.63     4 (not the darkest red-lit one)
  3x3 tiles at 640               92.3%     122     0.73     4 (not the dark blurred breast)
  3x3 tiles at 960 (DEFAULT)     96.2%     157     1.04     5
  * whole-film average; the span is denser, so its own production cost is higher.

WHY EVERY FRAME AND NOT A TRIGGER. The first trigger, "Vision found nobody", is exactly where the
tier found faces and nothing else. Gates computed from what the production tiers already found were
measured against the 5 recoveries: "any detection on the frame" tiles 75% of a film and keeps 4;
"any person-tier row" tiles 35% and keeps 4; "any non-face label" tiles 12% and keeps 1. The region
every gate lost was one where the production tiers returned nothing at all, which is what a blind
spot is. Batching the nine tiles into one session.run was 21% faster but not bit-identical (11 of 12
frames), so it was not taken.

WHAT TILES STILL GET WRONG. FEMALE_GENITALIA_EXPOSED from tiles is mostly faces (12 of 92 inside
truth at 3x3/960); BUTTOCKS (20/21) and FEMALE_BREAST_EXPOSED (44/101) carried the recoveries. The
calibration's judged evidence, not a hard-coded label filter here, is what should price that.

COST, measured at 960 on an M3 Max: ~0.12 s per tile, so ~0.85 s per frame on top of the
production tiers — detection goes from ~0.19 to ~1.04 s/frame, about +1.7 h on a 60-minute episode at
stride 12. `run_detect.py --no-tiles` takes it off for a run that must be fast and may be blind.

RESOLUTION CORRECTION (2026-10-05, later the same night). Every hand-written experiment above called
the detector at 640, but production runs it at detect_nudity.INFERENCE_RESOLUTION = 960. So the
downscale figures were the weaker setting's: on a 3840x1600 frame the production whole-frame pass is
a 4.0x downscale (not 6.0x) and a 3x3 tile is ~1.3x (not 2.3x). The verdict does not move — a face
read as genitalia is false at any size — but a measurement of "what the pipeline misses" must run
the pipeline's own worker (run_detect.py), never a hand call to detect() with a literal size.
"""

# A 3x3 grid on a 4K frame gives each tile ~1280x533 (+overlap), a ~1.6x downscale to the detector's
# 960 input against the whole frame's 4.0x. 2x2 measured 4 of 5 blind spots; finer grids were not
# measured and cost linearly.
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


# FACE SUPPRESSION, measured 2026-10-06 against two titles with whole-film ground truth. A grid cuts a
# face into eye-, mouth- and ear-sized pieces and NudeNet names them; on Mad Men S01E01 (one borderline
# region in 70,009 examined frames) the tile tier produced 1,225 explicit detections on clean frames,
# 435 of 554 FEMALE_GENITALIA_EXPOSED and 145 of 479 FEMALE_BREAST_EXPOSED lying mostly inside a FACE
# box. Of the 45 tile detections inside a same-label truth region on Herogasm, NONE did. Dropping a
# tile detection with more than 30% of its area inside any face box removed 614 of the 1,225 and kept
# every one of the five regions only tiles reach; the one region tiles stopped reaching is still
# reached by the person tier. Temporal persistence rules were measured too and each lost blind spots.
FACE_LABELS = ("FACE_FEMALE", "FACE_MALE")
EXPLICIT_LABELS = ("FEMALE_BREAST_EXPOSED", "BUTTOCKS_EXPOSED", "FEMALE_GENITALIA_EXPOSED",
                   "MALE_GENITALIA_EXPOSED", "ANUS_EXPOSED")
FACE_SUPPRESS_FRACTION = 0.3


def fraction_inside(box, other):
    """PURE. Fraction of `box`'s area that lies inside `other`; boxes are [x, y, w, h] in one space."""
    ax, ay, aw, ah = box
    bx, by, bw, bh = other
    ix = max(0, min(ax + aw, bx + bw) - max(ax, bx))
    iy = max(0, min(ay + ah, by + bh) - max(ay, by))
    area = aw * ah
    return (ix * iy) / float(area) if area > 0 else 0.0


def suppress_on_faces(tile_dets, face_boxes, max_fraction=FACE_SUPPRESS_FRACTION,
                      labels=EXPLICIT_LABELS, key="class"):
    """PURE. (kept, dropped): tile detections of an explicit label lying mostly inside a face are
    dropped. Faces themselves, and every other label, pass through untouched. `key` names the label
    field — "class" for raw detector output, "label" for rows already in a detections file."""
    kept, dropped = [], 0
    for d in tile_dets:
        if d.get(key) in labels and any(fraction_inside(d["box"], f) > max_fraction
                                        for f in face_boxes):
            dropped += 1
            continue
        kept.append(d)
    return kept, dropped
