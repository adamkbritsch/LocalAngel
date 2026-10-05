"""The person-crop tier: Vision finds people at full resolution, NudeNet runs on each person.

WHY THIS EXISTS. NudeNet letterboxes its input to a 640 square, so a 3840x2160 frame arrives as
640x360 of content inside it — a 6x downscale — and a background figure becomes a few dozen pixels.
That failure is RESOLUTION, not capability: the same model on a tight crop of the same person, where
the subject fills the input, sees it. Vision's VNDetectHumanRectanglesRequest finds people at full
resolution on the Neural Engine for free, so a crop costs only NudeNet's own inference.

WHAT IT IS NOT. This is not a second opinion on the whole frame, and it is not a threshold change.
Crop detections are MERGED with the whole-frame pass by label and overlap, keeping the higher score,
and every detection carries the `tier` that found it — so the harness reports what the tier actually
contributed instead of assuming it contributed anything.

THE PRECONDITION THE CALLER MUST MEET. A crop only recovers resolution the frame on disk still has.
Cropping a person out of a 640x360 inference frame recovers NOTHING: the person is already a few
dozen pixels and the crop merely upscales them. This tier must be fed the DETAIL stream
(`frames.DETAIL_HEIGHT`), never the inference stream, which is why `detect_persons` takes the image
it is given rather than reading the inference directory itself.
"""

# Vision's rectangle is tight on the body; NudeNet's own letterbox pads to square anyway, so a crop
# that clips a shoulder costs recall for nothing. 8% per side was chosen to clear the tightest real
# rectangles without pulling in a neighbouring body.
CROP_PAD = 0.08

# Below this many source pixels on the shorter side a "person" is noise — a smear in a crowd or a
# reflection. Deliberately LOW: a small distant figure is exactly what this tier exists to catch, so
# the floor only excludes things too small to contain a body part at all.
MIN_CROP_SIDE = 24

# Crops per frame, largest first. A crowd scene can return dozens of rectangles and each one is a
# full NudeNet inference, so this is the tier's cost ceiling. Largest-first is the right order
# because area correlates with how much of the body is visible.
MAX_PERSONS = 8

# A crop detection this close to a whole-frame detection of the SAME label is the same finding seen
# twice, not two findings. Lower than NudeNet's own 0.45 NMS IoU on purpose: the two views disagree
# slightly about the box because one saw the region at 6x the other's resolution.
MERGE_IOU = 0.55


def iou(a, b):
    """PURE. Intersection over union of two (x, y, w, h) boxes in the same coordinate space."""
    ax, ay, aw, ah = a[:4]
    bx, by, bw, bh = b[:4]
    ix = max(0.0, min(ax + aw, bx + bw) - max(ax, bx))
    iy = max(0.0, min(ay + ah, by + bh) - max(ay, by))
    inter = ix * iy
    union = aw * ah + bw * bh - inter
    return inter / union if union > 0 else 0.0


def rank_people(people, width, height, limit=MAX_PERSONS, min_side=MIN_CROP_SIDE):
    """PURE. Normalised people -> the ones worth cropping, largest pixel area first.

    Returns the same tuples, filtered and ordered. `people` is what vision_person.detect_people
    gives: (x, y, w, h, confidence) normalised top-left."""
    sized = []
    for p in people:
        pw, ph = p[2] * width, p[3] * height
        if min(pw, ph) < min_side:
            continue
        sized.append((pw * ph, p))
    sized.sort(key=lambda t: -t[0])
    return [p for _area, p in sized[:max(0, limit)]]


def offset_to_frame(box, rect):
    """PURE. A box in CROP pixels -> the same box in FRAME pixels.

    `detect()` returns boxes in the pixels of the image it was handed, so a crop's boxes are in crop
    pixels and need the crop's origin added. Getting this wrong does not fail — it silently places
    every mask at the top-left of the frame."""
    x, y, w, h = box[:4]
    return [x + rect[0], y + rect[1], w, h]


def merge_tiers(frame_dets, crop_dets, iou_floor=MERGE_IOU, tier="person"):
    """PURE. Whole-frame detections + a second tier's detections -> one list, each tagged.

    Same label and overlapping at or above `iou_floor` = one finding: the higher score wins and the
    tier recorded is the one that produced that score, because that is the view that actually saw it.
    A second-tier detection matching nothing is a detection the whole frame MISSED, which is the
    entire point of having tiers.

    Inputs are dicts as `detect()` returns them, with boxes in the SAME (frame pixel) space —
    normalise after merging, never before, because IoU on separately-normalised x and y is not the
    IoU of the pixels.

    CHAINABLE, because there are three tiers now and not two. The base list keeps any tier it
    already carries rather than being re-stamped "frame", so a tile pass can be merged onto the
    result of a person pass without relabelling every person detection as a whole-frame one — which
    would have made `by_tier` claim the crop tier found nothing."""
    out = [dict(d, tier=d.get("tier") or "frame") for d in frame_dets]
    for c in crop_dets:
        best, best_iou = None, 0.0
        for existing in out:
            if existing["class"] != c["class"]:
                continue
            v = iou(existing["box"], c["box"])
            if v >= iou_floor and v > best_iou:
                best, best_iou = existing, v
        if best is None:
            out.append(dict(c, tier=tier))
        elif c["score"] > best["score"]:
            best["box"] = c["box"]
            best["score"] = c["score"]
            best["tier"] = tier
    return out


def crop_of(bgr, rect):
    """The pixels of `rect` = (x0, y0, x1, y1). Returns None for a crop with no area."""
    x0, y0, x1, y1 = rect
    if x1 <= x0 or y1 <= y0:
        return None
    sub = bgr[y0:y1, x0:x1]
    return sub if getattr(sub, "size", 0) else None


def detect_persons(sess, bgr, people, detect, crop_pixels, labels, score_floor, size,
                   pad=CROP_PAD, limit=MAX_PERSONS, min_side=MIN_CROP_SIDE,
                   exclusive_group=None):
    """NudeNet on each person crop. Returns (detections in FRAME pixels, crops actually run).

    `detect` and `crop_pixels` are passed in rather than imported so this composes without dragging
    onnxruntime and PyObjC into a unit test."""
    h, w = bgr.shape[:2]
    found, ran = [], 0
    for p in rank_people(people, w, h, limit=limit, min_side=min_side):
        rect = crop_pixels(p, w, h, pad=pad)
        sub = crop_of(bgr, rect)
        if sub is None:
            continue
        ran += 1
        for d in detect(sess, sub, labels, score_floor, size, exclusive_group=exclusive_group):
            found.append(dict(d, box=offset_to_frame(d["box"], rect)))
    return found, ran


def tier_counts(detections):
    """PURE. {'frame': n, 'person': n} — what each tier contributed, for the report."""
    out = {}
    for d in detections:
        t = d.get("tier") or "frame"
        out[t] = out.get(t, 0) + 1
    return out
