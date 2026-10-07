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

# ESCALATE_JITTER IS GONE, AND SO IS jitter(). MEASURED 2026-09-24, and the constant was never the
# problem: the trigger it fed could not fire on anything real, for two compounding reasons.
#
#   1. build_track runs smooth() (exponential, alpha 0.35) over the per-sample boxes BEFORE densify,
#      so the frame-to-frame instability jitter() existed to detect had already been damped out. It
#      was measuring its own output.
#   2. densify() interpolates LINEARLY between samples one stride apart, so a jump of J between two
#      samples arrives as 12 steps of J/12. On the 136 real adjacent-sample box pairs reconstructable
#      from engine/judged_labels.json the measure's median was 0.00064 and its MAXIMUM 0.029 against
#      a limit of 0.09 — the whole population three times below the threshold. Reaching 0.09 per
#      frame would mean crossing the entire picture in 11 frames.
#
# A documented trigger that cannot fire is worse than an absent one, so the measure is replaced
# rather than the number retuned.

# INSTABILITY IS ACCELERATION, NOT SPEED, and it is measured ONLY WHERE THE BOX CONTRADICTS ITS OWN
# MOTION. Both halves are load-bearing and the second was missing from the first version of this fix.
#
# A fast pan is perfectly trackable: the box moves a long way per sample and interpolation follows it
# exactly, so linear motion must score zero at every speed, and does — 0.000 at 0.02, 0.05, 0.10 and
# 0.20 of frame width per sample. But CURVED motion is trackable too, and acceleration alone cannot
# tell curvature from thrash. MEASURED 2026-09-24 on a 0.10x0.20 box, before the reversal gate existed:
#
#     subject's box orbiting the frame centre at radius 0.25, one full revolution in
#         9.0 s  0.135      6.0 s  0.300      4.0 s  0.655      3.0 s  1.118      2.0 s  2.236
#
# A four-second circling shot is ordinary coverage, and at a limit of 0.50 the bare acceleration
# measure blacked out the whole shot for it — and it IS the whole shot, because propagate_to_shot
# extends a moment to its shot bounds. That is the expensive direction: a false escalation destroys
# footage that could have been a box, permanently, and Adam never sees it coming (see should_escalate).
#
# THE GATE IS KINEMATIC, not another constant. Consecutive displacement vectors of anything being
# followed — a subject, a camera, a pan, an arc — point the same way: their dot product is positive,
# because real motion has bounded curvature and half a second is not long enough to turn round. A box
# whose displacement REVERSES between samples is not describing motion at all; it is somewhere else
# and then back. So a triple with a non-negative dot product contributes zero and only reversing
# triples are scored. Every number in the table above becomes 0.000, at every rate, and so does a
# single genuine direction change (a subject walking left then right) because MIN_REVERSALS requires a
# PATTERN: one reversal is an event, two is a box that is not following one subject.
#
# WHY THE REVERSAL BAND IS THE ONLY PLACE LEFT TO LOOK, and this is what kills the whole displacement
# family rather than just retuning it. moments.group_detections only extends a track when the new box
# has IoU > 0 against the last one, so a one-step jump of a full box extent cannot exist inside a
# track by construction. MEASURED on the 144 in-stride adjacent pairs inside the 157 tracks
# reconstructable from engine/judged_labels.json: displacement per box extent median 0.029, MAX 0.683,
# and ZERO pairs at or above 1.0. Association already enforces every bound a displacement threshold
# could. What it cannot enforce is that the box stays on the same subject while overlapping it, and
# oscillation inside the overlap band is exactly that failure.
#
# 0.50 COMES FROM REAL DATA ON BOTH SIDES, re-derived under the gate. Of those 157 tracks, 34 have
# three or more observations:
#
#     8 tracks whose every detection was judged TRUE          median 0.000   MAX 0.209
#     the worst track in the corpus: cln_50firstdates          0.888   (5 obs, 0 of 5 judged true)
#       FEMALE_BREAST_EXPOSED @612, the box collapsing from
#       0.69x0.39 to 0.13x0.19 and back twice
#     cln_castaway MALE_GENITALIA_EXPOSED @32988               0.607   (4 obs, 0 of 4 judged true)
#
# So 0.50 sits 2.4x above every real track the detector was right about and 1.2x below the real
# geometry the trigger exists to catch. As a closed form, a sustained ping-pong of amplitude a on a
# box of diagonal D reads exactly 2a/D, so 0.50 means "alternating by a quarter of its own diagonal,
# sample after sample".
#
# THE TRIGGER'S VALUE IS INSURANCE, NOT A DEMONSTRATED CATCH, and saying so is the point of writing it
# down. It has never been observed to fire on a real track whose detections were judged true. Exactly
# ONE real track reaches it that ESCALATE_AREA does not already catch: the castaway run above, whose
# box balloons to 0.48x0.625 for a single sample and back, scoring 0.607 while its peak padded area is
# 0.3232 — under the 0.40 area limit. That is a real, checked-in example of geometry the existing gate
# misses, which is what makes this trigger reachable rather than another ESCALATE_JITTER. It is not a
# save: all four of those detections were judged false, so the corpus contains no instance of this
# trigger rescuing a real region. The claim is only that it can fire on real footage and does not fire
# on footage that is fine.
#
# WHAT THIS EVIDENCE CANNOT SAY. 34 runs is thin; they are the detector's highest-scoring boxes, since
# the judged store is sampled score-first; and no run carries ground truth about whether it was really
# mistracked — "judged false" means the box was not nudity, not that the tracker lost it. The person-
# crop tier's detections are not in the store at all.
ESCALATE_ACCEL = 0.50        # mean REVERSING acceleration per box diagonal, on RAW samples
MIN_REVERSALS = 2            # one reversal is an event; two is a box not following one subject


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


def centre(box):
    """PURE. The centre of a normalised box."""
    x, y, w, h = box
    return (x + w / 2.0, y + h / 2.0)


def instability(samples, min_reversals=MIN_REVERSALS):
    """PURE. Mean centre acceleration per box diagonal, counted ONLY where the box reverses.

    THE INPUT IS THE RAW PER-SAMPLE OBSERVATIONS — what the detector actually reported, before
    merge/smooth/densify/pad. Handing this the dense track is the defect ESCALATE_ACCEL replaced: the
    smoother removes the very signal, and interpolation divides whatever survives by the stride.

    THE REVERSAL GATE IS WHAT MAKES IT SAFE, and without it this measure was wrong in the expensive
    direction. Acceleration per se is not a fault: an arc is accelerating everywhere and is perfectly
    trackable. Measured before the gate, a subject's box orbiting the frame centre at radius 0.25 with
    a four-second period — ordinary circling coverage — scored 0.655 against a 0.50 limit and blacked
    out the shot. So a triple whose two displacement vectors point the same way (dot product >= 0)
    contributes ZERO: consecutive displacements of anything being followed agree in direction, because
    real motion has bounded curvature and half a second is not long enough to turn round. Only a box
    that goes somewhere and comes back is scored, and that is not motion, it is two places.

    AND A PATTERN IS REQUIRED, not an instance. `min_reversals` reversing triples must exist before any
    value is returned, because one reversal is an EVENT — a subject who walks left and then right, a
    single blown-up box — and smooth() plus the area trigger are what those are for. Two is a box that
    is not following one subject. The mean is over ALL triples, not over the reversing ones, so one bad
    sample in a long track cannot read as high as a track that thrashes throughout.

    Per DIAGONAL rather than absolute, because a jump of 0.05 is nothing for a box half the picture
    wide and a different subject entirely for a box 0.05 across. As a closed form, sustained
    alternation of amplitude a on a box of diagonal D reads exactly 2a/D.

    Written as a change in VELOCITY rather than as a plain second difference so that a MISSED SAMPLE
    does not read as a jump: moments.group_detections tolerates up to MAX_MISSED_SAMPLES inside one
    shot, so consecutive observations can be one, two or three strides apart. At equal spacing the two
    forms are identical.

    Fewer than four observations returns 0.0 — three give one triple, and one triple cannot show a
    pattern whatever it says. Escalating for want of evidence would black out a picture on no evidence
    at all."""
    rows = sorted((int(f), tuple(b)) for f, b in (samples or []))
    if len(rows) < 4:
        return 0.0
    vals, reversals = [], 0
    for (f0, b0), (f1, b1), (f2, b2) in zip(rows, rows[1:], rows[2:]):
        h1, h2 = float(f1 - f0), float(f2 - f1)
        if h1 <= 0 or h2 <= 0:
            continue
        diagonal = (b1[2] ** 2 + b1[3] ** 2) ** 0.5
        if diagonal <= 0:
            continue
        c0, c1, c2 = centre(b0), centre(b1), centre(b2)
        v1 = ((c1[0] - c0[0]) / h1, (c1[1] - c0[1]) / h1)
        v2 = ((c2[0] - c1[0]) / h2, (c2[1] - c1[1]) / h2)
        if v1[0] * v2[0] + v1[1] * v2[1] >= 0.0:
            vals.append(0.0)
            continue
        reversals += 1
        dvx, dvy = v2[0] - v1[0], v2[1] - v1[1]
        vals.append(((dvx ** 2 + dvy ** 2) ** 0.5) * ((h1 + h2) / 2.0) / diagonal)
    if reversals < min_reversals or not vals:
        return 0.0
    return sum(vals) / len(vals)


def should_escalate(dense, raw, area_limit=ESCALATE_AREA, accel_limit=ESCALATE_ACCEL):
    """PURE. (escalate, reason). Does this track need to become a full-frame blackout?

    Two triggers, both about honesty rather than coverage. A mask covering most of the picture is
    a blackout already, and drawing it as a rectangle just looks like a bug. A track that thrashes
    is one the tracker does not actually have — following it would draw a box that is wrong most
    frames, which is worse than blacking out and saying so.

    `raw` IS REQUIRED AND POSITIONAL, deliberately. It is the per-sample observations the instability
    trigger has to be measured on, and the whole history of this function is a caller that did not
    pass them and so got a trigger that silently never fired. A TypeError at the call site is the loud
    version of that mistake.

    WHERE THE ESCALATION SHOWS UP, corrected 2026-09-24: not in review. The comment here used to say
    it did, and that was never true — segmap.new_moment leaves `tracks` None with "Pass 2 fills this",
    and pass2.build_tracks builds them during the render. So an escalation is decided after Adam has
    already chosen a box for the moment, and it reaches him through the segment map, the render report
    and mask QC rather than on a card. He cannot veto it, which is why ESCALATE_ACCEL is derived from
    evidence rather than chosen to be generous."""
    if not dense:
        return False, ""
    peak = max(b[2] * b[3] for _f, b in dense)
    if peak >= area_limit:
        return True, ("masked area reaches %.0f%% of the picture — a rectangle that large is a "
                      "blackout drawn badly" % (peak * 100))
    accel = instability(raw)
    if accel >= accel_limit:
        return True, ("track is unstable (the box reverses its own motion by %.2f box-diagonals per "
                      "sample, repeatedly) — it is not following one subject, so drawing a rectangle "
                      "would put it in the wrong place most frames" % accel)
    return False, ""


def build_track(moment, samples, rate, stride, pad_fraction=PAD_FRACTION, area_limit=ESCALATE_AREA):
    """Assemble one moment's mask track. Returns a dict for the segment map.

    Order matters and is not arbitrary: merge raw observations first (so two detections on one
    subject become one box before anything is smoothed toward a point between them), then smooth,
    then densify, then pad and enforce the minimum LAST — padding before smoothing would let the
    smoother pull a padded edge back inside the subject."""
    merged = []
    raw = []
    prev = None
    for frame, boxes in sorted((int(f), list(bs)) for f, bs in (samples or [])):
        one = merge_overlapping(boxes)
        if not one:
            continue
        box = union_box(one)
        # KEPT BEFORE SMOOTHING, because this is the only place the unsmoothed per-sample box exists
        # and it is what instability() has to be measured on. See ESCALATE_ACCEL.
        raw.append((frame, box))
        prev = smooth(prev, box)
        merged.append((frame, prev))

    dense = densify(merged, moment["start_frame"], moment["end_frame"])
    dense = [(f, enforce_min(pad(b, pad_fraction))) for f, b in dense]

    escalate, why = should_escalate(dense, raw, area_limit=area_limit)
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
