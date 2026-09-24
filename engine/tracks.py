"""Turning a moment's sparse boxes into a stable, frame-exact mask track.

This is what makes the difference between a mask that looks deliberate and one that looks broken.
Detections arrive on sampled frames only, they jitter frame to frame, and they drop out whenever
the detector loses confidence — so a track that simply drew the raw boxes would flicker on and off
several times a second and visibly swim around the subject.

Every rule here errs toward OVER-coverage, in the same direction and for the same reason:
a box slightly too large is unremarkable, and a box that misses is the whole failure.

Output is KEYFRAMES, not per-frame boxes. A keyframe is emitted only where the box moves beyond a
tolerance, and the renderer interpolates between them — so a two-minute moment costs a handful of
sendcmd lines rather than three thousand.
"""

import timing

PAD_FRACTION = 0.35          # per side, matching moments.PAD_FRACTION (user-dictated 30-40%)
MIN_BOX = 0.02               # of the active area's shorter side
# HOLD_SECONDS is deliberately absent. It capped how long a box survived past its last detection,
# which on a shot-extended moment released the mask before the end of the approved span — see densify.
SMOOTH_ALPHA = 0.35          # exponential smoothing weight on the NEW observation
KEYFRAME_TOLERANCE = 0.004   # emit a keyframe when the box moves more than this (normalised)
MERGE_IOU = 0.25             # boxes this close in one frame become one rectangle
ESCALATE_AREA = 0.40         # masked area above this fraction of the picture -> full blackout
ESCALATE_JITTER = 0.09       # mean per-frame centre movement above this -> unstable -> blackout


def to_active(box, frame_w, frame_h, active):
    """PURE. A box normalised to the FRAME -> normalised to the ACTIVE PICTURE AREA.

    Everything downstream is expressed against the active area, so a letterboxed film's boxes map
    correctly onto the full-resolution source and onto any output resolution. The extracted frame is
    a uniform scale of the whole source frame, bars included, so normalised frame coordinates are
    already normalised source coordinates — only the crop offset has to be taken out.

    Clamped to the active area: a detection that straddles the letterbox bar would otherwise produce
    a mask rectangle partly in the black, which is harmless to look at and wrong to store."""
    aw, ah, ax, ay = active
    if not aw or not ah:
        return box
    x, y, w, h = box
    x0 = (x * frame_w - ax) / float(aw)
    y0 = (y * frame_h - ay) / float(ah)
    x1 = ((x + w) * frame_w - ax) / float(aw)
    y1 = ((y + h) * frame_h - ay) / float(ah)
    x0 = max(0.0, min(1.0, x0))
    y0 = max(0.0, min(1.0, y0))
    x1 = max(0.0, min(1.0, x1))
    y1 = max(0.0, min(1.0, y1))
    return (x0, y0, max(0.0, x1 - x0), max(0.0, y1 - y0))


def clamp_box(box):
    """PURE. Keep a normalised box inside the unit square without inverting it."""
    x, y, w, h = box
    x0 = min(max(0.0, x), 1.0)
    y0 = min(max(0.0, y), 1.0)
    x1 = min(max(0.0, x + w), 1.0)
    y1 = min(max(0.0, y + h), 1.0)
    return (x0, y0, max(0.0, x1 - x0), max(0.0, y1 - y0))


def pad(box, fraction=PAD_FRACTION):
    """PURE. Grow a box by `fraction` of its own size per side, clamped."""
    x, y, w, h = box
    return clamp_box((x - w * fraction, y - h * fraction,
                      w * (1 + 2 * fraction), h * (1 + 2 * fraction)))


def enforce_min(box, min_size=MIN_BOX):
    """PURE. Grow a box up to `min_size` about its own centre.

    A detector box can be a few pixels across on a distant subject; masking that literally would
    draw a speck that reads as a compression artifact rather than as a deliberate mask."""
    x, y, w, h = box
    cx, cy = x + w / 2.0, y + h / 2.0
    w2, h2 = max(w, min_size), max(h, min_size)
    return clamp_box((cx - w2 / 2.0, cy - h2 / 2.0, w2, h2))


def iou(a, b):
    """PURE."""
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    ix = max(0.0, min(ax + aw, bx + bw) - max(ax, bx))
    iy = max(0.0, min(ay + ah, by + bh) - max(ay, by))
    inter = ix * iy
    union = aw * ah + bw * bh - inter
    return (inter / union) if union > 0 else 0.0


def union_box(boxes):
    """PURE."""
    if not boxes:
        return None
    x0 = min(b[0] for b in boxes)
    y0 = min(b[1] for b in boxes)
    x1 = max(b[0] + b[2] for b in boxes)
    y1 = max(b[1] + b[3] for b in boxes)
    return (x0, y0, x1 - x0, y1 - y0)


def merge_overlapping(boxes, min_iou=MERGE_IOU):
    """PURE. Collapse boxes that overlap into single rectangles.

    Two boxes on one subject drawn separately look like a mistake; drawn as one rectangle they look
    intended. Repeats until stable, because merging two boxes can bring a third into contact."""
    out = [tuple(b) for b in boxes or []]
    changed = True
    while changed and len(out) > 1:
        changed = False
        merged = []
        used = set()
        for i, a in enumerate(out):
            if i in used:
                continue
            group = [a]
            for j in range(i + 1, len(out)):
                if j in used:
                    continue
                if iou(a, out[j]) >= min_iou:
                    group.append(out[j])
                    used.add(j)
                    changed = True
            merged.append(union_box(group))
            used.add(i)
        out = merged
    return out


def smooth(previous, observation, alpha=SMOOTH_ALPHA):
    """PURE. Exponential smoothing toward a new observation.

    The detector's box wobbles a few pixels every frame even on a still subject; drawn raw, the
    mask visibly vibrates. Deliberately asymmetric in effect: because the smoothed box is padded
    afterwards, lag costs coverage only in the padding, while jitter would be visible every frame."""
    if previous is None:
        return tuple(observation)
    return tuple(p + alpha * (o - p) for p, o in zip(previous, observation))


def densify(samples, start_frame, end_frame):
    """PURE. Sampled (frame, box) observations -> a box for EVERY frame in [start, end).

    THE SPAN IS THE AUTHORITY, in both directions. Outside the observations the nearest box is held:
    backwards to `start_frame`, forwards to `end_frame`. Between two observations the box is
    interpolated linearly, so the mask glides rather than stepping.

    THIS USED TO BE ASYMMETRIC AND IT LEFT NUDITY ON SCREEN. The backward extension ran unbounded to
    start_frame while the forward hold stopped 0.5 s after the last detection and then emitted
    NOTHING for the rest of the span. On a shot-extended moment — where the span is deliberately the
    whole shot because a detection anywhere in a shot means the subject is present throughout, and the
    detector's confidence is the only thing that came and went — that silently left the entire tail of
    the shot unmasked. Nothing downstream could catch it either: build_track derives the track's own
    end_frame from the LAST KEYFRAME, so the short track was internally consistent and mask QC probed
    only the span the track claimed. The moment's approved span is what Adam approved, so covering all
    of it is the whole job, and over-coverage is this pipeline's stated posture anyway.

    `hold_frames` is gone rather than widened: with the span authoritative there is no frame left for
    it to govern. `stride` is gone too — it was in the signature and never read.

    Returns [(frame, box)] with one entry per frame — the renderer reduces it to keyframes."""
    obs = sorted((int(f), tuple(b)) for f, b in (samples or []))
    if not obs:
        return []
    out = []
    i = 0                       # moving index: a shot-extended moment at stride 1 can carry
    n = len(obs)                # thousands of observations, and a rescan per frame was quadratic
    for frame in range(int(start_frame), int(end_frame)):
        if frame <= obs[0][0]:
            out.append((frame, obs[0][1]))
            continue
        if frame >= obs[-1][0]:
            out.append((frame, obs[-1][1]))
            continue
        while i + 1 < n and obs[i + 1][0] <= frame:
            i += 1
        lo, hi = obs[i], obs[i + 1]
        span = hi[0] - lo[0]
        t = 0.0 if span <= 0 else (frame - lo[0]) / float(span)
        out.append((frame, tuple(a + t * (b - a) for a, b in zip(lo[1], hi[1]))))
    return out


def keyframes(dense, tolerance=KEYFRAME_TOLERANCE):
    """PURE. Per-frame boxes -> the minimum keyframes that reproduce them within `tolerance`.

    The first and last frames are always kept: the first because the mask must be correct on the
    frame it appears, the last because releasing it early would leave the subject uncovered."""
    if not dense:
        return []
    out = [dense[0]]
    for frame, box in dense[1:-1]:
        last = out[-1][1]
        if max(abs(a - b) for a, b in zip(box, last)) > tolerance:
            out.append((frame, box))
    if len(dense) > 1:
        out.append(dense[-1])
    return out


def jitter(dense):
    """PURE. Mean per-frame movement of the box centre. The instability measure."""
    if len(dense) < 2:
        return 0.0
    total = 0.0
    for (_f0, a), (_f1, b) in zip(dense, dense[1:]):
        ax, ay = a[0] + a[2] / 2.0, a[1] + a[3] / 2.0
        bx, by = b[0] + b[2] / 2.0, b[1] + b[3] / 2.0
        total += ((ax - bx) ** 2 + (ay - by) ** 2) ** 0.5
    return total / (len(dense) - 1)


def should_escalate(dense, area_limit=ESCALATE_AREA, jitter_limit=ESCALATE_JITTER):
    """PURE. (escalate, reason). Does this track need to become a full-frame blackout?

    Two triggers, both about honesty rather than coverage. A mask covering most of the picture is
    a blackout already, and drawing it as a rectangle just looks like a bug. A track that thrashes
    is one the tracker does not actually have — following it would draw a box that is wrong most
    frames, which is worse than blacking out and saying so.

    Every escalation is recorded on the track so it shows up in review rather than surprising Adam
    in the finished file."""
    if not dense:
        return False, ""
    peak = max(b[2] * b[3] for _f, b in dense)
    if peak >= area_limit:
        return True, ("masked area reaches %.0f%% of the picture — a rectangle that large is a "
                      "blackout drawn badly" % (peak * 100))
    j = jitter(dense)
    if j >= jitter_limit:
        return True, ("track is unstable (mean centre movement %.3f/frame) — following it would "
                      "put the box in the wrong place most frames" % j)
    return False, ""


def build_track(moment, samples, rate, stride, pad_fraction=PAD_FRACTION):
    """Assemble one moment's mask track. Returns a dict for the segment map.

    Order matters and is not arbitrary: merge raw observations first (so two detections on one
    subject become one box before anything is smoothed toward a point between them), then smooth,
    then densify, then pad and enforce the minimum LAST — padding before smoothing would let the
    smoother pull a padded edge back inside the subject."""
    merged = []
    prev = None
    for frame, boxes in sorted((int(f), list(bs)) for f, bs in (samples or [])):
        one = merge_overlapping(boxes)
        if not one:
            continue
        box = union_box(one)
        prev = smooth(prev, box)
        merged.append((frame, prev))

    dense = densify(merged, moment["start_frame"], moment["end_frame"])
    dense = [(f, enforce_min(pad(b, pad_fraction))) for f, b in dense]

    escalate, why = should_escalate(dense)
    keys = keyframes(dense)
    return {
        "id": moment.get("id"),
        "label": moment.get("label"),
        "start_frame": keys[0][0] if keys else moment["start_frame"],
        "end_frame": (keys[-1][0] + 1) if keys else moment["end_frame"],
        "keyframes": [{"frame": f, "x": round(b[0], 5), "y": round(b[1], 5),
                       "w": round(b[2], 5), "h": round(b[3], 5),
                       "interpolated": False, "manual": False} for f, b in keys],
        "escalated_to_blackout": escalate,
        "escalation_reason": why or None,
    }
