"""Reading the shipped pixels back, because every count can be right and the mask still wrong.

(2026-12-27: the renderer no longer paints with `drawbox` driven by `sendcmd`. A covered frame is
swapped whole, by frame number — engine/framepipe.py. What follows describes the incidents this
gate was built on, in the terms of the renderer that had them, and every one of them is still a
way a file can be wrong; the gate reads the file, not the renderer.)

THE FRAME THIS GATE EXISTS FOR IS 737. Measured 2026-09-23 and written up in `timing.sendcmd_seconds`:
in one render a box mask at frame 555 was exactly right while a blackout at frame 738 began at 737 —
same code, same helper, same film. The frame-count gate passed, the RPU-count gate passed, the DV
record was intact, the audio matched the picture. Every number the pipeline knew how to check was
correct, and the file still masked a frame nobody approved. The only way to see it was to read the
pixels, so that is what this module does.

WHAT IT PROVES, EXACTLY: that at the frames it looked at, the sample values inside the approved box
are limited-range black, and the sample values just outside it are not. Nothing more. It is a spot
check by construction — a 115-minute film is 165,000 frames and a gate that decoded all of them would
cost more than the encode it is checking — so `bleed_check` carries the part that CAN be checked
exhaustively for free, because the plan is already in memory: no black screen may cover a frame
outside the scene it was approved for. The pixel probe then confirms that the plan is what actually reached
the file. Plan-correct-but-rendered-wrong is the class of bug frame 737 was in, and it is invisible
to every other gate in the repo.

THE ENDS OF EVERY MOMENT ARE ALWAYS PROBED, never left to the random sample. The target in PLAN.md is
"5 random masked frames confirm the mask covers the approved region; no mask bleeds across a shot
boundary by even one frame" — and a one-frame boundary error is, arithmetically, the defect a purely
random interior sample misses every single time. On a 300-frame moment, five random frames have about
a 3% chance of including either end. So the plan is: both end frames, the frame before the first and
the frame after the last, and the random interior frames on top.

AND CONTROL PROBES OUTSIDE THE BOX, because "everything is black" must not pass a mask check. A
render that lost its geometry and blacked out the whole picture satisfies every interior probe
perfectly; a gate that only asks "is the approved region black" would pass it and ship a film that is
one long black frame. The naive version of this module has that hole. `control_points` closes it.

MEASURED ON THIS MACHINE, and the reason `is_black` can be strict rather than statistical:

    drawbox color=black:t=fill -> yuv420p10le    Y=64, Cb=512, Cr=512, EXACTLY, every sample
    the same box through libx265 -crf 16          Y=64, Cb=512, Cr=512, still exact in the interior
    drawbox color=black:t=fill -> yuv420p          Y=16, Cb=128, Cr=128

So the tolerance is headroom for a lower-quality encode and for a probe that lands near a moving
edge, not a fudge factor the values actually need today.

WHERE IT RUNS: in `pass2.finish`, on the edition as it was put together and before it is sent. Nobody
looks at a frame any more, so the one harmless reason for black outside a scene, a film that is black
there itself, is settled by reading the same frame of the source (SOURCE_MATCH, PICTURE_MATCH).

BOTH DIRECTIONS OF ERROR ARE SEVERE, and that is not symmetry for its own sake. `pass2.py` calls
`check` between the audio gate and the point where the intermediates are reclaimed, and on a failure
it unlinks the output and returns "shipped nothing" — so a false PASS lets a broken render go out,
and a false FAIL destroys a correct film and every hour of encode behind it. Two defects of exactly
those shapes were found and fixed on 2026-09-23, written up where they were fixed rather than here:
`sample_plan` silently dropped the frames the renderer leaves uncovered (false pass, 100 approved
frames shipping in the clear), and every "expected NOT black" probe was judged against its own
moment's box alone while `moments.py` routinely puts two approved masks over the same frames (false
fail, on the commonest production shape there is). A gate this destructive is worth more scepticism
than a gate that only reports.

AND THE SECOND OF THOSE FIXES CARRIED ITS OWN FALSE FAIL, found 2026-09-24: it asked the question in
normalised coordinates with inclusive edges while the render RASTERISES, so a probe within about one
pixel of a neighbouring approved mask's far edge was judged against a rectangle that was never
painted. On a real 3840x2160 encode with four concurrent masks the gate demanded black one pixel
outside a mask and pass2 unlinked a correct film (`point_in_box`, `paints_pixel`). The repair is the
rule the rest of this module already follows: where the question is "what is in the file", ask the
code that wrote the file — `masks.to_pixels` for where a box lands, `point_to_pixels` for which
sample a probe reads — and where one pixel of a drawbox edge makes the answer unpredictable, say so
instead of asserting one (`EDGE_SLACK_PX`). Three rounds of this in three days is the argument for
that rule, not for more arithmetic.
"""

import hashlib
import os
import random
import subprocess

import bodymask
import cancel
import cutlist
import edgeqc
import masks
import probe
import procs
import shots as shots_mod
import timing
import versions

FFMPEG = versions.FFMPEG

# Limited-range black, per depth. Verified above; not derived from a formula, because the formula
# would also happily produce a plausible wrong answer for full-range or for IPTPQc2.
BLACK = {8: (16, 128, 128), 10: (64, 512, 512)}

# In 10-bit code values, scaled down for 8-bit input. 8 of a 64..940 luma range is under 1% of the
# coded range: far below anything a viewer would call detail, far above the 0 the encoder actually
# measured. A tolerance large enough to accept a dark-but-lit patch would defeat the gate, so this
# is deliberately the smaller mistake.
TOLERANCE = 8

# Masked frames probed per moment, including both ends. PLAN.md says five.
DEFAULT_PER_MOMENT = 5

# Moments given the pixel treatment when a film has more than this. Every moment is still
# bleed-checked; this caps DECODES, which are the whole cost.
DEFAULT_MAX_MOMENTS = 8

# Interior probe offsets from the box centre, as a fraction of the box. +-0.3 puts each point at 20%
# and 80% of the box's own width and height, which is chosen against two failure modes pulling in
# opposite directions:
#
#   - OUT, because a mask half the approved size — what a box normalised against the frame instead of
#     the active area produces — spans the box's middle 25% to 75% and covers anything closer to the
#     centre than that. +-0.25 sits exactly on its edge and never fires. (Caught by this module's own
#     test, which is why the number is 0.3 and not the 0.25 it started as.)
#   - IN, because the painted box steps between keyframes rather than interpolating, with the step
#     bounded by tracks.KEYFRAME_TOLERANCE (0.004 normalised). 20% of a box keeps the probe clear of
#     that for any box wider than 0.02 — and tracks.MIN_BOX is 0.02, so at the very smallest possible
#     box the margin EQUALS the tolerance. On a minimum-size fast-moving mask an inset can therefore
#     false-alarm; the centre probe cannot, and a false alarm here routes a film to a human rather
#     than shipping one.
INSETS = ((-0.3, -0.3), (0.3, -0.3), (-0.3, 0.3), (0.3, 0.3))

# How far outside the box a control probe sits, in active-area units.
CONTROL_GAP = 0.06

# How far INSIDE a painted edge a probe pixel has to sit before "the renderer paints this" is a
# statement about the file rather than about arithmetic. In pixels, because that is the unit the
# question has: `masks.to_pixels` decides where the box lands and drawbox fills x .. x+w-1.
#
# MEASURED 2026-09-24 on real encodes of a flat colour with one drawbox, read back through
# `sample_points` (320x240, 1920x1080 and 3840x2160, boxes at both odd and even pixel offsets,
# backgrounds 0x30a0d0 / 0xd04010 / 0xf0f0f0):
#
#   libx265 -crf 16 (what pass2 renders with)   every painted pixel including the outermost read
#                                               EXACTLY 64/512/512 — the edge is clean
#   libx264 -crf 12                             the outermost painted pixel read up to 18 luma
#                                               codes off black, and on the saturated red frame
#                                               chroma was 9-10 codes off as deep as three pixels
#   one pixel OUTSIDE the span, every run       400-520 luma, unambiguously lit
#
# So the outward direction needs no slack at all and gets none: a pixel outside the half-open span
# is judged as uncovered. Inward, two pixels is the band where this module declines to predict the
# reading; `TOLERANCE` remains the headroom beyond it.
EDGE_SLACK_PX = 2

# The same band for a caller that cannot say what pixel grid the render used, in active-area units:
# one pixel of a 480-line picture, the coarsest thing this pipeline is pointed at. `check` always
# knows the grid and never uses this; `sample_plan` called by hand does.
FALLBACK_EDGE_SLACK = 1.0 / 480.0

# The two ways a planned probe cannot be read, as the sentence `judge` puts in the failure. Kept
# apart because they send the reader to different places: one is a moment with no geometry at all,
# the other a frame the renderer demonstrably leaves uncovered.
NO_GEOMETRY = "has an approved mask decision and no track geometry to probe"
UNPAINTED = ("is inside an approved black screen that the renderer does not cover, so that "
             "frame ships as picture")

# The decisions that paint pixels. A `mute` is the audio gate's business and has nothing to check
# here; `skip` and `doesnt_count` paint nothing by design. A `box` goes with a written word and is no
# black screen: boxqc reads every frame that carries one. What a map of the cut render decided
# (`cut`, `cut+mask`) is a black screen by the time it gets here (segmap.RETIRED_VISUAL).
MASK_DECISIONS = ("blackout", "blackout+mute")   # the whole screen


# ---- pure: what black is ---------------------------------------------------------------------

def is_black(y, cb, cr, tolerance=TOLERANCE, depth=10):
    """PURE. Is this YUV triple limited-range black at `depth` bits?

    ASSUMES LIMITED RANGE ("tv"), which is what the render path produces: the mask is painted by
    drawbox into yuv420p10le and measured above at exactly Y=64, Cb=Cr=512. `depth=8` exists for
    reading the review proxy, where the same black is 16/128/128 — the tolerance is expressed in
    10-bit codes and divided by four for 8-bit, so one number means one thing at both depths rather
    than being four times stricter on the proxy by accident.

    All three components are checked, not just luma. A Y of 64 with chroma off black is not black,
    it is a saturated dark colour, and it is exactly what a mask painted in the wrong colour space
    would look like — the Profile 5 hazard CLAUDE.md refuses sources over."""
    ref = BLACK.get(int(depth))
    if ref is None or y is None or cb is None or cr is None:
        return False
    tol = max(1, int(round(float(tolerance) / (4.0 if int(depth) == 8 else 1.0))))
    return all(abs(int(v) - r) <= tol for v, r in zip((y, cb, cr), ref))


# ---- pure: what the renderer actually paints -------------------------------------------------

def box_at_frame(keyframes, frame):
    """PURE. The box the RENDER holds at `frame`, or None before the first keyframe.

    IT HOLDS, IT DOES NOT INTERPOLATE, and that is not a simplification — it is what the file
    contains. `tracks.keyframes` reads as though the renderer tweens between entries, but `drawbox`
    rejects `n` in its expressions ("Undefined constant ... 'n'", recorded in masks.py), so
    `masks.commands_for` emits one absolute sendcmd per keyframe and the box simply steps. A probe
    point computed from an interpolated box would sit outside the painted rectangle wherever the
    subject moves fastest, and the gate would report a bleed that is really its own arithmetic.

    The step error is bounded by `tracks.KEYFRAME_TOLERANCE` (0.004 normalised), which is why the
    interior probes sit a quarter of the box in rather than near an edge."""
    held = None
    for k in sorted(keyframes or [], key=lambda k: int(k["frame"])):
        if int(k["frame"]) > int(frame):
            break
        held = k
    if held is None:
        return None
    return (float(held["x"]), float(held["y"]), float(held["w"]), float(held["h"]))


def painted_box_at(track, frame):
    """PURE. The box `track` actually paints on `frame`, or None when it paints nothing there.

    THIS IS NOT `evaluate.track_box_at`, which answers the same question for the coverage report,
    and the difference is load-bearing. That one resolves keyframes through `truth.box_at`, which
    INTERPOLATES and holds the first box BACKWARDS over every earlier frame — the right reading for
    a hand-tagged truth region, and the wrong one for a render. Used here it would claim a mask
    exists on the frames between a track's start and its first keyframe, and those are exactly the
    frames the renderer leaves uncovered (`masks.build_filter_chain` initialises every drawbox
    hidden; `masks.commands_for` switches it on at the first keyframe). INCIDENT, found 2026-09-23:
    answering that question wrongly in either direction is a shipped defect — believing the box is
    there is how 100 approved frames passed this gate uncovered, and believing it is absent is how a
    correct render was deleted.

    The extent bound is the renderer's too: `masks.commands_for` emits a hide command at
    `end_frame`, so nothing is painted from there on."""
    if not track:
        return None
    a = int(track.get("start_frame") or 0)
    b = int(track.get("end_frame") or (a + 1))
    if not (a <= int(frame) < b):
        return None
    if track.get("escalated_to_blackout"):
        return (0.0, 0.0, 1.0, 1.0)
    return box_at_frame(track.get("keyframes"), frame)


def point_in_box(point, box):
    """PURE. Is `point` inside `box` in NORMALISED coordinates? The edges count as inside.

    NOT THE RENDERER'S ANSWER, and only used where the pixel grid is unknown — see
    `paints_pixel`, which is. INCIDENT (regression, found 2026-09-24): this function was what
    decided whether a neighbouring approved mask covered a control probe, and its inclusive
    normalised edge is up to a pixel away from the rectangle drawbox fills. On a real 3840x2160
    encode with four concurrent masks, m1's control_right at (0.56435, 0.53646) sat 0.0001 inside
    m3's bottom edge of 0.53656 and was marked expect_masked; the probe reads pixel row 1159 while
    m3 paints rows 766..1158, so the point was one row outside the mask, read (446, 512, 512), and
    a render that was exactly what the reviewer approved failed the gate — which `pass2` answers by
    unlinking the finished film."""
    if not box:
        return False
    x, y, w, h = [float(v) for v in box]
    return x <= float(point[0]) <= x + w and y <= float(point[1]) <= y + h


def painted_pixels(box, active):
    """PURE. The HALF-OPEN pixel span drawbox fills for `box`: (x0, x1, y0, y1).

    `masks.to_pixels` IS THE AUTHORITY for where a box lands — it is the function the render calls,
    so asking it here cannot disagree with the file the way re-deriving the arithmetic did. The span
    is half-open because drawbox fills x .. x+w-1: verified 2026-09-24 on encodes at 320x240 and
    3840x2160, where box (101, 51, 37, 23) painted columns 101..137 with 100 and 138 lit, and
    (1131, 767, 1269, 393) painted 1131..2399 with 1130 and 2400 lit."""
    px, py, pw, ph = masks.to_pixels(box, active)
    return (int(px), int(px) + int(pw), int(py), int(py) + int(ph))


def paints_pixel(point, box, geom, slack=EDGE_SLACK_PX):
    """PURE. "paints" / "edge" / "clear": what the render does to the pixel this probe READS.

    Both halves are asked in pixel space, of the two functions that own it — `masks.to_pixels` for
    where the box lands and `point_to_pixels` for which sample the probe reads — so the plan and the
    file cannot drift apart by a rounding step. `geom` is (active, width, height), or None when the
    caller does not know the grid, in which case this falls back to normalised arithmetic with
    `FALLBACK_EDGE_SLACK` standing in for a pixel.

    "edge" is the middle answer and it exists because the reading there is not predictable: see
    `EDGE_SLACK_PX` for the measurement. A row that comes back "edge" is read and reported but not
    judged, because both verdicts would be guesses — requiring black fails a correct render whose
    outermost painted pixel carries encoder ringing, and requiring lit fails one where drawbox
    painted exactly what it was told to."""
    if not box:
        return "clear"
    if geom is None:
        if not point_in_box(point, box):
            return "clear"
        x, y, w, h = [float(v) for v in box]
        px, py = float(point[0]), float(point[1])
        near = min(px - x, x + w - px, py - y, y + h - py)
        return "edge" if near <= FALLBACK_EDGE_SLACK else "paints"
    active, width, height = geom
    x0, x1, y0, y1 = painted_pixels(box, active)
    px, py = point_to_pixels(point, active, width, height)
    if not (x0 <= px < x1 and y0 <= py < y1):
        return "clear"
    s = max(0, int(slack))
    if x0 + s <= px < x1 - s and y0 + s <= py < y1 - s:
        return "paints"
    return "edge"


def approved_painter_at(painters, frame, point, geom=None, slack=EDGE_SLACK_PX):
    """PURE. (mask_id, undecidable) for `point` on `frame`: which approved mask paints the pixel.

    `mask_id` is set only when an approved mask paints that pixel outright. `undecidable` is set when
    the pixel lands within `EDGE_SLACK_PX` of an approved painted edge, where no reading can be
    predicted — such a row is still planned and still read, and `judge` records it without judging
    it, rather than asserting a verdict this module cannot support.

    INCIDENT (found 2026-09-23): every "expected NOT black" probe used to be judged against its own
    moment's box alone. `moments.py` produces two moments over one shot whenever two subjects are
    present — `merge_same_shot_labels` merges only same-label moments at IoU >= 0.6, while
    `tracks.PAD_FRACTION` grows each box 35% per side — and moments are extended to their shot's
    bounds by default, so a control point routinely lands inside ANOTHER approved mask and one
    moment's `after_end` probe IS the next moment's first masked frame. Both are correct renders, and
    both failed: `pass2` unlinks the output on a failure here, so the cost was a finished filtered
    edition that could never be produced. The answer was already in the map.

    This does NOT weaken the anti-blackout check. The question asked is "did anything APPROVED paint
    this point", not "is it black": a render that dropped its geometry and covered the picture still
    has control points nobody approved, so `control_points` closes the same hole it always did.
    An undecidable point is not counted as a witness either (it arrives with `expect_masked` set, so
    `judge`'s control tally skips it), so blessing a near-edge pixel cannot retire that check: for a
    blackout to pass, every control on every probed moment would have to land within two pixels of
    some approved edge, which `CONTROL_GAP` — 230 px on a 3840 frame — puts out of reach.

    INCIDENT (regression, found 2026-09-24): this asked `point_in_box`, normalised and inclusive,
    while the renderer rasterises. See `point_in_box` for the 3840x2160 encode that failed."""
    edge = None
    for t in painters or []:
        if t.get("holes") or t.get("parts") or t.get("cores"):
            # A WHOLE-BODY COVER WITH ITS FACES CUT OUT (bodymask): it paints the strips around the
            # faces and the detected parts on top, not its body rectangle — a point in a face hole is
            # NOT painted by it, and saying otherwise would pass a render that covered the face.
            for rect in bodymask.cover_at(t, frame):
                state = paints_pixel(point, rect, geom, slack)
                if state == "paints":
                    return (t.get("id"), False)
                if state == "edge" and edge is None:
                    edge = t.get("id")
            continue
        box = painted_box_at(t, frame)
        if box is None:
            continue
        # A blackout is w=0:h=0 in drawbox — the whole picture, with no edge to be near.
        if t.get("escalated_to_blackout"):
            return (t.get("id"), False)
        state = paints_pixel(point, box, geom, slack)
        if state == "paints":
            return (t.get("id"), False)
        if state == "edge" and edge is None:
            edge = t.get("id")
    return (edge, edge is not None)


def interior_points(box, insets=INSETS):
    """PURE. [(role, (x, y))] inside `box`: the centre plus `insets` corners of its inner half.

    Several points rather than one because a mask that is present but the wrong SIZE — a box half as
    wide as approved, which is what a normalisation-space mistake produces — covers the centre
    perfectly. One probe cannot tell that from a correct mask. See INSETS for why the offset is 0.3:
    at 0.25 the inset lands exactly on a half-sized mask's edge and the check is decorative."""
    x, y, w, h = [float(v) for v in box]
    cx, cy = x + w / 2.0, y + h / 2.0
    out = [("centre", (cx, cy))]
    for i, (dx, dy) in enumerate(insets or ()):
        out.append(("inset%d" % i, (cx + dx * w, cy + dy * h)))
    return out


def control_points(box, gap=CONTROL_GAP):
    """PURE. [(role, (x, y))] just OUTSIDE `box`, which must not be black.

    THIS IS THE ANTI-BLACKOUT CHECK. A render that dropped its geometry and painted the whole frame
    satisfies every interior probe there is, so a gate built only from interior probes passes a film
    that is one long black frame — which is the failure mode of the naive version of this module, and
    the most visible possible defect in the finished file.

    A point that would fall outside the picture is omitted rather than clamped: clamping would slide
    it back inside the mask and turn the control into a second interior probe, which is a control
    that can never fail. A box hard against the frame edge therefore contributes fewer controls, and
    `judge` reports how many it actually had."""
    x, y, w, h = [float(v) for v in box]
    cx, cy = x + w / 2.0, y + h / 2.0
    cand = [("control_left", (x - gap, cy)), ("control_right", (x + w + gap, cy)),
            ("control_top", (cx, y - gap)), ("control_bottom", (cx, y + h + gap))]
    return [(role, p) for role, p in cand
            if 0.01 <= p[0] <= 0.99 and 0.01 <= p[1] <= 0.99]


# ---- pure: which frames, which moments -------------------------------------------------------

def interior_frames(mid, a, b, count):
    """PURE. `count` frames strictly inside [a, b), chosen randomly but REPRODUCIBLY.

    Seeded from the moment's own identity and span, not from process state. A gate whose sample
    cannot be reproduced cannot be argued with: when it fails, the next question is always "show me
    that frame", and an unseeded `random` makes the answer unrecoverable the moment the process
    exits."""
    lo, hi = int(a) + 1, int(b) - 1
    room = list(range(lo, hi))
    if count <= 0 or not room:
        return []
    if count >= len(room):
        return room
    seed = int(hashlib.sha256(("%s|%d|%d" % (mid, int(a), int(b))).encode("utf-8")).hexdigest()[:8], 16)
    return sorted(random.Random(seed).sample(room, count))


def choose_moments(moments, limit=DEFAULT_MAX_MOMENTS):
    """PURE. Up to `limit` masked moments, SPREAD across the film rather than the first `limit`.

    A prefix would probe the first reel and nothing else, and the sendcmd rebasing that produced
    frame 737 is a per-segment error — the first segment starts at frame 0, where the rebasing is
    trivially correct and the bug cannot show. Taking the head of the list is therefore the one
    sampling strategy guaranteed to miss it."""
    masked = [m for m in (moments or []) if m.get("decision") in MASK_DECISIONS]
    masked.sort(key=lambda m: int(m.get("start_frame") or 0))
    if limit is None or limit <= 0 or len(masked) <= limit:
        return masked
    step = (len(masked) - 1) / float(limit - 1) if limit > 1 else 0
    idx = sorted({int(round(i * step)) for i in range(limit)})
    return [masked[i] for i in idx]


def attach_tracks(moments, tracks):
    """PURE. Copies of `moments` with each one's built track joined on by id.

    Pass 2 holds the track list beside the map for the length of a render and only writes it back
    afterwards, so the moments handed to this gate may not carry their own tracks yet. Joining by id
    rather than by position: ids are what `masks` and `tracks` agree on, and a positional join would
    silently pair a moment with another moment's geometry."""
    by_id = {}
    for t in tracks or []:
        by_id[t.get("id")] = t
    out = []
    for m in moments or []:
        m = dict(m)
        if m.get("id") in by_id:
            m["tracks"] = by_id[m["id"]]
        out.append(m)
    return out


def painting_tracks(moments):
    """PURE. Every approved mask that paints pixels, whether or not it was chosen for probing.

    `check` probes at most `DEFAULT_MAX_MOMENTS` moments because decodes are the whole cost, but the
    renderer paints ALL of them — `pass2` hands `masks.build_mask_filter` the complete track list.
    Anything that asks "is this point approved black" therefore has to be given the complete list
    too. INCIDENT (found 2026-09-23): built from the probed moments alone, the same question got the
    wrong answer on every film with more than eight masked moments, which is every film this gate
    exists for."""
    return [m["tracks"] for m in moments or []
            if m.get("decision") in MASK_DECISIONS and m.get("tracks")]


def sample_plan(moments, per_moment=DEFAULT_PER_MOMENT, rate=None, insets=INSETS,
                control_gap=CONTROL_GAP, total_frames=None, painters=None, active=None,
                width=None, height=None):
    """PURE. The probe list: every row carries enough to reproduce the read by hand.

    A row is {moment, frame, when, role, point, expect_masked, masked_by, box, seconds}. `point` is
    normalised to the ACTIVE PICTURE AREA — the same space `tracks` and `moments` use, so a
    letterboxed film needs no conversion here and cannot drift against its own keyframes. `seconds`
    is `timing.seek_seconds`, the repo's one decode-seek rounding rule, so the reader can re-run the
    exact ffmpeg command the gate ran.

    Frames per moment: the first, the last, `per_moment - 2` random interior ones, plus the frame
    BEFORE the first and the frame AFTER the last, which are expected NOT to be masked unless some
    other approved mask paints them. Those two are the whole point — see the module docstring on
    frame 737.

    `painters` is every approved mask on the film, not just the moments being probed, and it is what
    decides whether an "expected NOT black" point is in fact approved black by a DIFFERENT moment —
    see `approved_painter_at` for the incident. It defaults to the tracks of the moments handed in,
    which is the least a caller can be expected to know; `check` passes the whole film's worth.

    NO SKIP PATH. A masked moment with no usable track emits a row with `point: None`, and so does
    every probed frame the renderer paints nothing on. Such a row can never be satisfied, so it fails
    the gate through the ordinary "no reading is not a pass" rule rather than needing a second
    mechanism. INCIDENT (found 2026-09-23): a frame whose keyframes resolved to no box used to be
    dropped from the plan with `continue`, and the whole-moment fallback below only fired when EVERY
    frame resolved to nothing. A track spanning [500, 800) with its one manual keyframe at 600 — what
    `propagate.edit` produces when a reviewer draws a box on an escalated track, preserved verbatim
    by `pass2.build_tracks` — was therefore probed only from 600 on, and the gate returned ok=True
    while frames 500-599 of the approved region shipped completely unmasked.

    `total_frames` suppresses the after-the-end probe for a mask that runs to the last frame of the
    film, where there is no next frame to read and the gate would otherwise fail the one legitimate
    case.

    `active`, `width` and `height` are the PIXEL GRID the render used, and they are what makes
    "does an approved mask paint this point" the renderer's answer instead of a second opinion —
    `check` passes the ones out of the map that the encode itself was driven from. Without them the
    question is answered in normalised coordinates with `FALLBACK_EDGE_SLACK` standing in for a
    pixel, which is the best a caller who cannot name the resolution can be given. INCIDENT
    (regression, found 2026-09-24): there was no grid here at all and the normalised answer was
    taken as final; see `point_in_box`."""
    if painters is None:
        painters = painting_tracks(moments)
    geom = _geometry(active, width, height)
    probes = []
    for m in moments or []:
        if m.get("decision") not in MASK_DECISIONS:
            continue
        mid = m.get("id")
        track = m.get("tracks") or {}
        keys = track.get("keyframes") or []
        # The TRACK FLAG alone, never the moment's decision string. INCIDENT (found 2026-09-23):
        # `masks.commands_for` keys off `escalated_to_blackout` and nothing else, and
        # `propagate.edit` deliberately clears it when a reviewer draws a box on a blacked-out
        # moment while the decision stays "blackout". Reading the decision here demanded a full-frame
        # blackout of a file that correctly carried the hand-drawn rectangle, so the one thing in
        # this pipeline that cannot be re-derived — a manual edit — did not survive the gate.
        blackout = bool(track.get("escalated_to_blackout"))
        if not keys and not blackout:
            probes.append(_unprobeable(mid, int(m.get("start_frame") or 0), "first", NO_GEOMETRY))
            continue

        a = int(track.get("start_frame", m.get("start_frame") or 0))
        b = int(track.get("end_frame", m.get("end_frame") or (a + 1)))
        if b <= a:
            b = a + 1
        before = len(probes)
        ends = [a] if b - 1 <= a else [a, b - 1]
        inner = interior_frames(mid, a, b, max(0, int(per_moment) - len(ends)))
        masked_frames = [(f, "first" if f == a else ("last" if f == b - 1 else "interior"))
                         for f in sorted(set(ends + inner))]

        holed = bool(track.get("holes") or track.get("parts") or track.get("cores"))
        for frame, when in masked_frames:
            if holed:
                # WHOLE BODY, FACES CUT OUT, PARTS ON TOP (bodymask). Probe inside every painted
                # strip, and probe the middle of every face hole expecting the FACE — unless a
                # detected part is painted over it, which the user ranks above the face.
                rects = bodymask.cover_at(track, frame)
                if not rects:
                    probes.append(_unprobeable(mid, frame, when, UNPAINTED))
                    continue
                for rect in rects:
                    for role, p in interior_points(rect, insets):
                        probes.append(_row(mid, frame, when, role, p, True, rect, rate))
                for hole in bodymask.holes_at(track, frame):
                    p = (hole[0] + hole[2] / 2.0, hole[1] + hole[3] / 2.0)
                    painter, undecided = approved_painter_at(painters, frame, p, geom)
                    probes.append(_row(mid, frame, when, "face_hole", p,
                                       painter is not None or undecided, hole, rate, painter,
                                       undecided))
                body = (0.0, 0.0, 1.0, 1.0) if blackout else box_at_frame(keys, frame)
                for role, p in (control_points(body, control_gap) if body and not blackout else []):
                    painter, undecided = approved_painter_at(painters, frame, p, geom)
                    probes.append(_row(mid, frame, when, role, p, painter is not None or undecided,
                                       body, rate, painter, undecided))
                continue
            # A blackout is the full picture, which is what masks.commands_for paints for it
            # (w=0:h=0 means full width/height in drawbox) — not the track's rectangle.
            box = (0.0, 0.0, 1.0, 1.0) if blackout else box_at_frame(keys, frame)
            if box is None:
                probes.append(_unprobeable(mid, frame, when, UNPAINTED))
                continue
            points = interior_points(box, insets)
            for role, p in points:
                probes.append(_row(mid, frame, when, role, p, True, box, rate))
            for role, p in control_points(box, control_gap):
                # On a blackout the whole frame IS approved black, so a control outside the
                # rectangle is expected black too and proves nothing about geometry. It is still
                # read, because it is free on a frame already being decoded, and it still fails if
                # the blackout is missing.
                painter, undecided = ((None, False) if blackout else
                                      approved_painter_at(painters, frame, p, geom))
                probes.append(_row(mid, frame, when, role, p,
                                   blackout or painter is not None or undecided,
                                   box, rate, painter, undecided))

        # The boundary anchors. `_anchor_box` falls back to the track's first keyframe where the
        # renderer paints nothing at that end, because a boundary probe that silently disappears is
        # the hole described above — and it disappeared on exactly the tracks most likely to be
        # wrong. The frame itself is already reported as unprobeable in that case; this only keeps
        # the frame-737 read.
        edge = (0.0, 0.0, 1.0, 1.0) if blackout else _anchor_box(keys, a)
        if edge is not None and a - 1 >= 0:
            probes.append(_boundary_row(mid, a - 1, "before_start", edge, painters, rate, geom))
        last_box = (0.0, 0.0, 1.0, 1.0) if blackout else _anchor_box(keys, b - 1)
        if last_box is not None and (total_frames is None or b < int(total_frames)):
            probes.append(_boundary_row(mid, b, "after_end", last_box, painters, rate, geom))

        if len(probes) == before:
            # Nothing at all was planned for a moment carrying an approved mask decision. Without
            # this the moment would disappear from the plan — a masked region silently unverified,
            # which is the shape of hole this whole module exists to close.
            probes.append(_unprobeable(mid, a, "first", NO_GEOMETRY))
    return probes


def _geometry(active, width, height):
    """PURE. (active, width, height) when all three are usable, else None.

    A map with no media dimensions must not be answered with arithmetic on zeroes: `to_pixels` of a
    zero-sized active area is a 1x1 box at the origin, which would call every probe painted and mark
    every control expected-black — the anti-blackout check, silently switched off by bad metadata.
    None means "grid unknown", which the normalised fallback handles honestly."""
    try:
        aw, ah = float(active[0]), float(active[1])
        w, h = int(width), int(height)
    except (TypeError, ValueError, IndexError):
        return None
    if aw < 1.0 or ah < 1.0 or w < 1 or h < 1:
        return None
    return (tuple(float(v) for v in active), w, h)


def _anchor_box(keys, frame):
    """PURE. The box a boundary probe is measured against: what is held at `frame`, else the first.

    The fallback is deliberate and is a stated approximation: when the track paints nothing at its
    own end frame the point probed is the box it paints FIRST, which is where an early or late mask
    would appear. It can therefore read a point the mask never reaches — a false failure that sends
    the film to a human, on a moment that is already failing for having unpainted frames."""
    held = box_at_frame(keys, frame)
    if held is not None:
        return held
    first = sorted(keys or [], key=lambda k: int(k["frame"]))
    if not first:
        return None
    k = first[0]
    return (float(k["x"]), float(k["y"]), float(k["w"]), float(k["h"]))


def _boundary_row(mid, frame, when, box, painters, rate, geom=None):
    """PURE. The centre probe one frame outside the mask, expecting black only if something paints."""
    cx, cy = box[0] + box[2] / 2.0, box[1] + box[3] / 2.0
    painter, undecided = approved_painter_at(painters, frame, (cx, cy), geom)
    return _row(mid, frame, when, "centre", (cx, cy), painter is not None or undecided, box, rate,
                painter, undecided)


def _unprobeable(mid, frame, when, why):
    """PURE. A row that no reading can satisfy, carrying the sentence that says why."""
    return {"moment": mid, "frame": int(frame), "when": when, "role": "none", "point": None,
            "expect_masked": True, "masked_by": None, "box": None, "seconds": None, "why": why,
            "undecided": False}


def _row(mid, frame, when, role, point, expect_masked, box, rate, masked_by=None,
         undecided=False):
    """PURE. One probe row, with its seek timestamp resolved once.

    `masked_by` names the OTHER approved mask that paints this point, when one does. It is recorded
    rather than folded into `expect_masked` because the failure message has to send the reader to the
    track that should have painted it, not to the moment whose plan the row belongs to.

    `undecided` marks a point within `EDGE_SLACK_PX` of an approved painted edge. The row is kept —
    it is read, counted and reported — and `judge` does not turn its reading into a verdict, because
    at that distance from a drawbox edge both verdicts are guesses. It carries `expect_masked` set so
    it cannot be mistaken for a control that witnessed open picture."""
    return {"moment": mid, "frame": int(frame), "when": when, "role": role,
            "point": (round(float(point[0]), 5), round(float(point[1]), 5)),
            "expect_masked": bool(expect_masked), "masked_by": masked_by,
            "undecided": bool(undecided),
            "box": tuple(round(float(v), 5) for v in box) if box else None,
            "seconds": timing.seek_seconds(int(frame), rate) if rate else None, "why": None}


def probe_key(probe):
    """PURE. The key a reading is filed under. Unique per (moment, frame, role) by construction."""
    return "%s|%d|%s" % (probe.get("moment"), int(probe.get("frame", -1)), probe.get("role"))


# ---- pure: geometry and buffer arithmetic ----------------------------------------------------

def point_to_pixels(point, active, width, height):
    """PURE. An active-area normalised point -> integer pixel coordinates in the FULL frame.

    Takes the active area rather than the frame for the same reason `masks.to_pixels` does: on a
    letterboxed film a point normalised to the picture lands in the bars if the offset is dropped,
    and a probe in the letterbox bar reads black no matter what the mask did — which would turn
    every control probe on a scope film into a false failure."""
    aw, ah, ax, ay = [float(v) for v in active]
    px = int(round(ax + float(point[0]) * aw))
    py = int(round(ay + float(point[1]) * ah))
    return (max(0, min(int(width) - 1, px)), max(0, min(int(height) - 1, py)))


def sample_points(raw, width, height, points_px, depth=10):
    """PURE. Planar yuv420p[10le] bytes -> [(y, cb, cr)] at each pixel, or None on a short buffer.

    ONE SAMPLE PER POINT, never an average of a patch. Averaging is how a region that is masked in
    three quarters of its area reads as fully masked, and partial coverage is a real failure mode —
    a box scaled against the frame instead of the active area is exactly that shape.

    A buffer of the wrong length returns None rather than indexing into whatever arrived. A truncated
    rawvideo pipe is the normal symptom of a decode that failed halfway, and reading black out of the
    tail of a short buffer would report a pass."""
    bps = 2 if int(depth) > 8 else 1
    w, h = int(width), int(height)
    cw, ch = (w + 1) // 2, (h + 1) // 2
    need = (w * h + 2 * cw * ch) * bps
    if raw is None or len(raw) != need:
        return None
    y_end = w * h * bps
    u_end = y_end + cw * ch * bps

    def at(base, index):
        off = base + index * bps
        return int.from_bytes(raw[off:off + bps], "little")

    out = []
    for px, py in points_px:
        px = max(0, min(w - 1, int(px)))
        py = max(0, min(h - 1, int(py)))
        ci = (py // 2) * cw + (px // 2)
        out.append((at(0, py * w + px), at(y_end, ci), at(u_end, ci)))
    return out


# ---- pure: the verdicts ----------------------------------------------------------------------

# THE SOURCE IS A WITNESS (live-caught 2026-12-27, Drive (2011)). A point outside a scene that
# reads black was always a failure, "because only a human looking at the frame can tell" a black
# screen that ran long from a film that is dark there. Drive is a film of night streets: the
# frame before two of its scenes is black at the centre in the film itself (frame 90407 reads
# Y=72, frame 94003 Y=67, in the untouched source), and a correct edition was refused for those
# two points out of 216. Nobody reviews a frame any more, so that refusal had nowhere to go.
#
# The render has the source beside it. Where the edition is black outside a scene, the same
# frame and point are read from the source: when the source is black there too AND the edition
# shows the same values, the edition is showing the film, and the point is counted and not
# failed. When the source is not black, or cannot be read, the point fails as it always did.
#
# SOURCE_MATCH is how near "the same values" must be, per component, in 10-bit codes. A stretch
# that was re-encoded moves a flat dark pixel by a code or two (Drive: Cr 511 against 512). A
# painted frame is exactly 64/512/512, so over a source that reads Y=72 it is 8 away and is
# still caught; over a source that reads Y=67 the two cannot be told apart, and neither can a
# person's eye. The source is "black" for this up to SOURCE_MATCH past the edition's own line
# (same_as_source): the edition is the one that was re-encoded, and it drifts either way.
SOURCE_MATCH = 4


def same_as_source(reading, source_reading, tolerance=TOLERANCE, depth=10, match=SOURCE_MATCH):
    """PURE. Is this black reading the film's own picture: the source black at the same frame
    and point, and the edition within `match` codes of it on every component?"""
    if reading is None or source_reading is None:
        return False
    try:
        # THE SOURCE IS HELD TO THE EDITION, NOT TO THE LINE THE EDITION WAS HELD TO
        # (live-caught 2026-12-27 on the Ally, Drive frame 90418, the frame before a scene).
        # The film reads Y=73 there and the re-encoded edition Y=72. Both were asked "is it
        # within TOLERANCE of black?": 72 is, 73 is not, so an edition one code from its
        # source was refused after an hour's render as a black screen that had spilled a
        # frame. A re-encode moves a flat dark pixel by a code or two, so a frame that sits
        # ON the line lands on both sides of it. What settles the row is that the edition
        # shows what the source shows; the source may be that same distance past the line.
        if not is_black(reading[0], reading[1], reading[2], tolerance, depth):
            return False
        if not is_black(source_reading[0], source_reading[1], source_reading[2],
                        tolerance + match, depth):
            return False
        near = match if int(depth) == 10 else max(1, match // 4)
        return all(abs(int(a) - int(b)) <= near for a, b in zip(reading, source_reading))
    except (TypeError, ValueError, IndexError):
        return False


# THE WHOLE FRAME SETTLES WHAT ONE PIXEL CANNOT (live-caught 2026-12-28 on the Ally, Drive at
# G, frame 94590, the frame before a scene). The edition read Y=70 at the centre and the
# source Y=79: one pixel of a dark, grainy frame, nine codes apart after the re-encode, so the
# source was "not black", the two were "not the same", and a correct edition was refused after
# 35 minutes as a black screen that had spilled a frame. It had not: read whole, small and
# grey, the edition's frame was 0.19 from the source's own and 2.0 from either neighbour, and
# the black began on the next frame exactly. This is the third refusal of the kind (72
# against 73 on 2026-12-27, the two frames before that), and each was answered by moving a
# one-pixel line a few codes. A line cannot be right: film grain moves a dark pixel by more
# than a painted frame differs from a dim one.
#
# So a row the pixel does not settle is put to the picture: the same frame of both files, read
# the way the edge gate reads (edgeqc: 160x90, grey), and the row is the film's own frame when
# the two are one picture (PICTURE_MATCH). MEASURED on Drive: the film's own frames are 0.11
# to 0.30 apart after a re-encode, the frame next door 1.6 to 2.0, a black frame over that
# shot 36. A black screen that spilled is as far from the source as the source is bright, so
# it still fails unless the film's frame is itself black, which is the one case nobody could
# tell either. A frame that cannot be read settles nothing.
PICTURE_MATCH = 1.0
PICTURE_TIMEOUT = 120


def same_picture(edition_frame, source_frame, match=PICTURE_MATCH):
    """PURE. Are these two small grey frames one picture (edgeqc.difference)?"""
    d = edgeqc.difference(edition_frame, source_frame)
    return d is not None and d <= match


def wants_picture(probes):
    """PURE. The rows the source's PIXEL was read for and did not settle. A row whose source
    could not be read is not one: that still fails as it always did."""
    return [p for p in probes or []
            if "dark_in_source" in p and not p.get("dark_in_source")
            and p.get("source_reading") is not None]


def with_picture(probes, pictures, match=PICTURE_MATCH):
    """PURE. Copies of `probes`; a row `wants_picture` picks carries `film_frame` when the
    edition's frame and the source's are one picture. `pictures` is {frame: (edition's,
    source's)} as read_pictures gives it."""
    asked = set(id(p) for p in wants_picture(probes))
    out = []
    for p in probes or []:
        if id(p) in asked:
            pair = (pictures or {}).get(int(p["frame"])) or (None, None)
            p = dict(p)
            p["film_frame"] = len(pair) == 2 and same_picture(pair[0], pair[1], match)
        out.append(p)
    return out


def read_pictures(path, source, rows, rate, ffmpeg=FFMPEG, read=None, timeout=PICTURE_TIMEOUT):
    """{frame: (the edition's frame, the source's)} for the frames `rows` sit on, each read
    once from both files, small and grey. None where a decode gave nothing."""
    read = read or edgeqc._read
    out = {}
    for n in sorted(set(int(p["frame"]) for p in rows or [])):
        mine = read(path, n, 1, rate, ffmpeg, timeout)
        theirs = read(source, n, 1, rate, ffmpeg, timeout)
        out[n] = (mine[0] if mine else None, theirs[0] if theirs else None)
    return out


def wants_source(probes, readings, tolerance=TOLERANCE, depth=10):
    """PURE. The rows only the source can settle: a point where nothing was approved that the
    edition reads black. Everything else is judged from the edition alone."""
    out = []
    for p in probes or []:
        if p.get("expect_masked") or p.get("undecided") or p.get("point") is None:
            continue
        r = (readings or {}).get(probe_key(p))
        if r is not None and is_black(r[0], r[1], r[2], tolerance, depth):
            out.append(p)
    return out


def with_source(probes, readings, source_readings, tolerance=TOLERANCE, depth=10):
    """PURE. Copies of `probes`; each row `wants_source` picks carries `source_reading` (None
    when the source gave none) and `dark_in_source`, true only when the source settles it."""
    asked = set(probe_key(p) for p in wants_source(probes, readings, tolerance, depth))
    out = []
    for p in probes or []:
        key = probe_key(p)
        if key in asked:
            p = dict(p)
            p["source_reading"] = (source_readings or {}).get(key)
            p["dark_in_source"] = same_as_source((readings or {}).get(key), p["source_reading"],
                                                 tolerance, depth)
        out.append(p)
    return out


def judge(probes, readings, tolerance=TOLERANCE, depth=10):
    """PURE. Per-moment and overall pass/fail, with a message per failure.

    FOUR WAYS TO FAIL, and the third is the one that keeps the gate honest:
      - a probe with no reading fails. An unreadable frame is not a skip. A decode that could not
        produce the frame is a fact about the shipped file, and "we could not check" shipping as
        "checked" is the whole class of bug this module exists to close.
      - a probe expecting black that is not black: the approved region is uncovered.
      - a probe expecting NOT-black that is black: either a mask covers frames nobody approved, or
        the content there is genuinely black. Read from the edition alone the two cannot be told
        apart, and guessing in either direction would be worse: guessing "bleed" cries wolf on
        night scenes, and guessing "dark content" reinstates frame 737. So it is not guessed:
        `check` asks the SOURCE (see SOURCE_MATCH above), and a row it settles arrives here with
        `dark_in_source` set and is counted, not failed. A row the source did not settle (no
        source at hand, unreadable, or not black there) fails.

        There WAS a third explanation — another approved mask legitimately paints that point — and
        this enumeration used to claim to be complete while that case failed correct renders by the
        pair. It is not settled here by guessing: `sample_plan` resolves it from the map before the
        row is written, so a point some approved mask paints arrives with `expect_masked` set and
        `masked_by` naming the mask. By the time a row reaches this branch the two explanations above
        really are the only ones left.
      - an empty plan fails. Nothing verified is not a pass.

    AND A ROW THE SOURCE'S PIXEL DID NOT SETTLE IS PUT TO THE WHOLE FRAME (PICTURE_MATCH above):
    `check` reads that frame from both files and a row whose frame is the source's own arrives
    with `film_frame` set and is counted, not failed.

    A FIFTH OUTCOME IS NOT A FAILURE: a row `sample_plan` marked `undecided` — its pixel within
    `EDGE_SLACK_PX` of an approved painted edge — is read, counted in `report["undecided"]` and left
    unjudged. INCIDENT (regression, found 2026-09-24): those rows used to be asserted as
    expected-black on the strength of normalised arithmetic, and a correct 3840x2160 render with four
    concurrent masks was deleted for it. Both verdicts are guesses one pixel from a drawbox edge; the
    honest report says how many points it declined to judge, and `report["controls_witness"]` says how
    many controls still stood as witnesses that the picture was not blacked out.

    The whole-frame-blackout diagnosis is separate from the per-probe failures it implies: when every
    control reads black the individual messages are all true and all misleading, and the useful
    sentence is the one naming the real defect."""
    report = {"ok": True, "probes": len(probes or []), "read": 0, "controls": 0,
              "moments": {}, "failures": [], "whole_frame_blackout": False, "verdict": "",
              "undecided": 0, "controls_witness": 0, "dark_in_source": 0, "film_frames": 0}
    if not probes:
        report["ok"] = False
        report["verdict"] = ("mask QC: no probes were planned, so nothing was verified — an "
                             "unverified mask is not a verified one (shipped nothing)")
        report["failures"].append(report["verdict"])
        return report

    controls_black, controls_read = 0, 0
    for p in probes:
        mid = p.get("moment")
        slot = report["moments"].setdefault(mid, {"ok": True, "probes": 0, "read": 0,
                                                  "failures": []})
        slot["probes"] += 1
        key = probe_key(p)
        reading = (readings or {}).get(key)
        is_control = str(p.get("role") or "").startswith("control")
        if is_control:
            report["controls"] += 1

        if p.get("point") is None:
            _fail(report, slot, "mask QC: moment %s frame %d %s — an approved region with no "
                                "verified pixels is not a checked region (shipped nothing)"
                  % (mid, int(p.get("frame", -1)), p.get("why") or NO_GEOMETRY))
            continue
        if reading is None:
            _fail(report, slot, "mask QC: moment %s frame %d probe %s at (%.4f, %.4f) has no "
                                "reading — an unreadable frame fails the gate rather than being "
                                "skipped (shipped nothing)"
                  % (mid, int(p["frame"]), p.get("role"), p["point"][0], p["point"][1]))
            continue

        y, cb, cr = reading
        report["read"] += 1
        slot["read"] += 1
        black = is_black(y, cb, cr, tolerance, depth)
        if p.get("undecided"):
            # Within EDGE_SLACK_PX of an approved painted edge. Read, recorded, not judged — and
            # deliberately not counted as a control witness either, so a near-edge point cannot be
            # pressed into service as evidence that the picture was left open.
            report["undecided"] += 1
            continue
        if black and not p.get("expect_masked") and p.get("dark_in_source"):
            # The film itself is black at this frame and point and the edition shows the same
            # values (with_source). Counted, not failed, and not pressed into service as a
            # witness that the picture was left open either.
            report["dark_in_source"] += 1
            continue
        if black and not p.get("expect_masked") and p.get("film_frame"):
            # A dark point of a frame that is, read whole, the source's own frame
            # (with_picture). Counted, not failed, and no witness either.
            report["film_frames"] += 1
            continue
        if is_control and not p.get("expect_masked"):
            controls_read += 1
            controls_black += 1 if black else 0
        if p.get("expect_masked") and not black:
            # Whose region it is matters: a control point is expected black only because a DIFFERENT
            # approved mask paints it, and naming this moment would send the reader to the one track
            # that is behaving correctly.
            whose = ("approved mask %s, which covers that point, is painting nothing there"
                     % p["masked_by"]) if p.get("masked_by") and p["masked_by"] != mid else \
                    "the approved region is not covered on that frame"
            _fail(report, slot,
                  "mask QC: moment %s frame %d (%s) probe %s at (%.4f, %.4f) reads Y=%d Cb=%d "
                  "Cr=%d, not black within %d code(s) of %s — %s (shipped nothing)"
                  % (mid, int(p["frame"]), p.get("when"), p.get("role"), p["point"][0],
                     p["point"][1], y, cb, cr, tolerance, BLACK.get(int(depth)), whose))
        elif not p.get("expect_masked") and black:
            if "source_reading" not in p:
                why = ("the mask covers a frame or a region outside the moment, or the content "
                       "there is genuinely black; look at the frame")
            elif p["source_reading"] is None:
                why = ("and the source could not be read at that frame to say whether the film "
                       "itself is black there")
            else:
                why = ("and the source reads Y=%d Cb=%d Cr=%d there, so this black is not the "
                       "film's own: the black screen covers a frame outside its scene"
                       % tuple(int(v) for v in p["source_reading"][:3]))
            _fail(report, slot,
                  "mask QC: moment %s frame %d (%s) probe %s at (%.4f, %.4f) reads Y=%d Cb=%d "
                  "Cr=%d, which is black where nothing was approved — %s (shipped nothing)"
                  % (mid, int(p["frame"]), p.get("when"), p.get("role"), p["point"][0],
                     p["point"][1], y, cb, cr, why))

    # Counted BEFORE the blackout diagnosis is inserted. INCIDENT (found 2026-09-23): the diagnosis
    # went into report["failures"] and len(failures) was then reported as the number of disagreeing
    # PROBES, so the figure was one too high whenever it fired — and in the inverted-geometry case
    # (every interior probe lit, every control black) it exceeded report["probes"] outright. A gate's
    # own arithmetic being visibly wrong is how a reader stops trusting the rest of the sentence.
    probe_failures = len(report["failures"])
    report["controls_witness"] = controls_read
    if controls_read and controls_black == controls_read:
        report["whole_frame_blackout"] = True
        report["failures"].insert(0, "mask QC: all %d control probe(s) outside the approved boxes "
                                     "read black — the render covered the whole picture rather than "
                                     "the approved regions (shipped nothing)" % controls_read)
        report["ok"] = False

    failed = [mid for mid, s in report["moments"].items() if not s["ok"]]
    if report["ok"]:
        report["verdict"] = ("mask QC: %d probe(s) across %d moment(s) confirm the mask covers the "
                            "approved region and nothing outside it"
                            % (report["probes"], len(report["moments"])))
        if report["undecided"]:
            report["verdict"] += (" (%d of them landed within a pixel of an approved painted edge, "
                                  "where no reading can be predicted, and were read but not judged)"
                                  % report["undecided"])
        if report["dark_in_source"]:
            report["verdict"] += (" (%d point(s) outside a scene read black because the film "
                                  "itself is black there: the source reads the same)"
                                  % report["dark_in_source"])
        if report["film_frames"]:
            report["verdict"] += (" (%d point(s) outside a scene read black on a dark frame "
                                  "that is the film's own frame: read whole, it is the source's)"
                                  % report["film_frames"])
    else:
        report["verdict"] = ("mask QC failed: %d of %d probe(s) disagree with the approved mask "
                            "across %d of %d moment(s) — %s"
                            % (probe_failures, report["probes"], len(failed),
                               len(report["moments"]),
                               report["failures"][0] if report["failures"] else ""))
    return report


def _fail(report, slot, message):
    report["ok"] = False
    slot["ok"] = False
    slot["failures"].append(message)
    report["failures"].append(message)


def bleed_check(tracks, moments):
    """PURE. (ok, problems). No black screen may cover a frame outside the scene it was approved
    for.

    THE UNIT OF APPROVAL IS THE SCENE, NOT THE CAMERA SHOT (live-caught 2026-12-27). This held
    every track to the shot its first frame fell in, which was right while a mask was a box
    followed through one shot: past the cut is a different room, a different person. A black
    screen now covers a VidAngel scene for its whole length (user-dictated 2026-12-27,
    pass2.track_for), and a scene runs across cuts. On Drive (2011) all 23 of them did, so the
    first whole film to reach this gate was refused after its render had finished ("track m0005
    last masked frame at frame 30730 is outside its own shot [30501, 30586)": 168 frames over
    three shots, exactly as marked).

    What was approved is the moment's own span in the map, with a picture decision on it. So a
    track is held to the moment that carries its id: every frame it covers (its start, its last
    frame, any keyframe) must lie inside that moment's [start_frame, end_frame). One frame
    outside is enough to fail. A track that names no moment approved for a black screen is
    reported rather than skipped: skipping would make a wrong id the safest way through.

    This is the exhaustive half of the gate and it is free: it reads the map, over every track
    on the film, while the pixel probe can only afford a handful of decodes."""
    approved = {}
    for m in moments or []:
        if m.get("decision") not in MASK_DECISIONS:
            continue
        try:
            approved[m.get("id")] = (int(m["start_frame"]), int(m["end_frame"]))
        except (KeyError, TypeError, ValueError):
            continue
    problems = []
    for t in tracks or []:
        tid = t.get("id")
        a = int(t.get("start_frame") or 0)
        b = int(t.get("end_frame") or (a + 1))
        if tid not in approved:
            problems.append("mask bleed: track %s (frames %d to %d) belongs to no scene that was "
                            "approved for a black screen, so nothing says this footage may be "
                            "covered (shipped nothing)" % (tid, a, b - 1))
            continue
        lo, hi = approved[tid]
        for frame, what in ([(a, "start")] + [(int(k["frame"]), "keyframe")
                                              for k in (t.get("keyframes") or [])]
                            + [(b - 1, "last masked frame")]):
            if lo <= frame < hi:
                continue
            problems.append("mask bleed: track %s %s at frame %d is outside the scene it was "
                            "approved for [%d, %d): the black screen covers footage nobody "
                            "approved (shipped nothing)" % (tid, what, frame, lo, hi))
    return (not problems), problems


# ---- impure: the read ------------------------------------------------------------------------

def build_frame_read_command(ffmpeg, path, seconds, depth=10):
    """PURE. Decode exactly one frame to planar rawvideo on stdout.

    WHOLE FRAME, one decode per frame, every probe on that frame read out of the one buffer. The
    obvious alternative — crop a tiny patch per probe — multiplies the ffmpeg invocations by the
    number of points, and the seek is the expensive part: a 4K Dolby Vision frame is 25 MB of raw
    planes and a random-access seek into a 30 GB file is seconds. Forty-odd probes per moment become
    seven decodes this way.

    `-ss` is omitted entirely when `seconds` is None, which `timing.seek_seconds` returns for frame 0
    — the case where there is no earlier frame to be ambiguous with and Visionary's double-count bug
    lives. No `-hwaccel`: the point is to read the sample values the file contains, and a hardware
    path that returns a converted surface would be reading something else."""
    cmd = [ffmpeg, "-nostdin", "-hide_banner", "-v", "error"]
    if seconds is not None and float(seconds) > 0:
        cmd += ["-ss", "%.6f" % float(seconds)]
    cmd += ["-i", path, "-frames:v", "1", "-an", "-sn",
            "-pix_fmt", "yuv420p10le" if int(depth) > 8 else "yuv420p",
            "-f", "rawvideo", "-"]
    return cmd


def read_probes(path, probes, active, width, height, ffmpeg=FFMPEG, depth=10, timeout=120,
                on_frame=None, abort=None):
    """{probe_key: (y, cb, cr)} for every probe that could be read. Absent means unread.

    `on_frame(n, total)` is called after each frame's decode, read or not: one decode of a 4K
    file a frame, 230 of them on a film with 46 black screens.

    Never raises and never guesses: a frame that fails to decode simply contributes no readings, and
    `judge` fails those probes. That split is deliberate — this function decides nothing, so a
    change to what counts as a pass cannot hide in the I/O."""
    out = {}
    if not os.path.exists(path):
        return out
    by_frame = {}
    for p in probes or []:
        if p.get("point") is None:
            continue
        if int(p.get("frame", -1)) > 0 and p.get("seconds") is None:
            # No timestamp means the film's rate was unusable. Reading frame 0 instead would answer
            # a question nobody asked.
            continue
        by_frame.setdefault(int(p["frame"]), []).append(p)

    late = probe.late_of(path)
    for n, frame in enumerate(sorted(by_frame), 1):
        if cancel.stopped(abort):
            return out
        group = by_frame[frame]
        vals = _read_frame(ffmpeg, path, group, active, width, height, depth, timeout, late, abort)
        for p, v in zip(group, vals or []):
            out[probe_key(p)] = v
        if on_frame:
            on_frame(n, len(by_frame))
    return out


def _read_frame(ffmpeg, path, group, active, width, height, depth, timeout, late=0, abort=None):
    """One frame's readings, in the group's order, or None when it could not be read. `late` is
    how long after its file the picture starts: a row's seconds count from the first picture."""
    at = group[0].get("seconds")
    cmd = build_frame_read_command(ffmpeg, path, None if at is None else at + float(late), depth)
    px = [point_to_pixels(p["point"], active, width, height) for p in group]
    # TWICE, like the edge gate. A frame without a reading refuses the edition and the edition is deleted: one
    # decode that ran out of time on a busy machine is not enough for that (2026-12-29).
    for _try in (1, 2):
        try:
            r = procs.run_capture(cmd, timeout=timeout, abort=abort, text=False)
        except (OSError, subprocess.SubprocessError):
            continue
        got = sample_points(r.stdout, width, height, px, depth) if r.returncode == 0 else None
        if got is not None or cancel.stopped(abort):
            return got
    return None


def check(path, sm, tracks=None, per_moment=DEFAULT_PER_MOMENT, limit=DEFAULT_MAX_MOMENTS,
          ffmpeg=FFMPEG, depth=10, tolerance=TOLERANCE, source=None, on_progress=None,
          abort=None, read=None):
    """(ok, report) for a rendered file against the map it was rendered from. A stop (`abort`)
    is not a pass: (False, a report with "cancelled").

    Reads the geometry out of the map rather than taking it as arguments, because the active area is
    the one number that must match what the render used: `pass2.decisions_digest` records an incident
    where a re-derived active area moved every box while every id and frame number stayed
    byte-identical, and every gate passed.

    A film with no mask decisions passes without probing, and says so. A film WITH mask decisions and
    an empty plan fails — that combination means the planner dropped something, and it is the one
    case where "no probes" must not read as "nothing to check".

    `source` is the path of the film the edition was rendered from, when it is still at hand
    (pass 2 has it). It is read only at points outside a scene that the edition reads black, to
    tell the film's own darkness from a black screen that ran long (SOURCE_MATCH). `read` is how
    whole frames are read (read_pictures) where some of the film's carry a box (boxqc.reader)."""
    media = sm.get("media") or {}
    width = int(media.get("width") or 0)
    height = int(media.get("height") or 0)
    active = tuple(media.get("active_area") or (width, height, 0, 0))
    rate = media.get("rate")
    total = media.get("total_frames")
    moments = attach_tracks(sm.get("moments") or [], tracks) if tracks else (sm.get("moments") or [])

    report = {"ok": True, "error": None, "bleed": [], "judge": None,
              "moments_masked": 0, "moments_probed": 0}
    # With no track list handed in, what is painted is the stored track of each moment that
    # carries a picture decision (painting_tracks below); a track left on a moment that was not
    # approved paints nothing and is not this gate's business.
    bok, problems = bleed_check(tracks or [m.get("tracks") for m in moments if m.get("tracks")
                                           and m.get("decision") in MASK_DECISIONS], moments)
    report["bleed"] = problems
    masked = [m for m in moments if m.get("decision") in MASK_DECISIONS]
    report["moments_masked"] = len(masked)
    if not masked:
        report["ok"] = bok
        report["error"] = None if bok else problems[0]
        report["verdict"] = ("mask QC: no moment carries a mask decision — there is no mask to "
                             "verify" if bok else problems[0])
        return report["ok"], report

    chosen = choose_moments(moments, limit)
    report["moments_probed"] = len(chosen)
    # `chosen` is what gets DECODED; `painting_tracks(masked)` is what the renderer actually painted,
    # and the two are different on any film with more than `limit` masked moments. The plan needs
    # both — see approved_painter_at.
    # The GRID goes with it. `active`, `width` and `height` are the same numbers `read_probes` reads
    # with and `masks.to_pixels` painted with, so the plan's idea of what is covered is the render's.
    probes = sample_plan(chosen, per_moment, rate, total_frames=total,
                         painters=painting_tracks(masked), active=active, width=width,
                         height=height)
    # V3 cut mode (docs/VIDANGEL.md "V3 — the cut render"): the map's moments may carry
    # cut decisions and the file on disk is the CUT render. Everything about WHAT is painted
    # stays original-domain — the probe frames, the boxes, the bleed check — and only the
    # SECONDS the reader seeks with live on the cut timeline, so only they are remapped
    # here (cutlist's one rule: coordinates never change, only where a frame lands does).
    # The after_end suppression still compares the original `b` against the original
    # `total`: a mask running to the film's end has no next frame in either domain.
    removed = cutlist.removed_spans(cutlist.cut_moments(moments), int(total or 0))
    kept = cutlist.kept_ranges(removed, int(total or 0))
    if removed:
        out_frames = cutlist.kept_frame_total(kept)
        report["cut"] = {"out_frames": out_frames,
                         "removed_frames": int(total or 0) - out_frames}
        for p in probes:
            if p.get("seconds") is not None:
                p["seconds"] = timing.seek_seconds(
                    cutlist.cut_offset(int(p["frame"]), kept), rate)
    readings = read_probes(path, probes, active, width, height, ffmpeg, depth,
                           on_frame=on_progress, abort=abort)
    # `source` is the film this edition was made from, same frames, same size. Not in cut mode:
    # there the seconds above are on the cut timeline and the source is not.
    if source and not removed:
        ask = wants_source(probes, readings, tolerance, depth)
        if ask:
            probes = with_source(probes, readings,
                                 read_probes(source, ask, active, width, height, ffmpeg, depth,
                                             abort=abort),
                                 tolerance, depth)
            report["source_asked"] = len(ask)
            unsettled = wants_picture(probes)
            if unsettled:
                probes = with_picture(probes, read_pictures(path, source, unsettled, rate, ffmpeg, read))
                report["picture_asked"] = len(unsettled)
    if cancel.stopped(abort):
        report.update(ok=False, error=cancel.REASON, cancelled=True)
        return False, report
    verdict = judge(probes, readings, tolerance, depth)
    report["judge"] = verdict
    report["ok"] = bool(bok and verdict["ok"])
    # The HEADLINE is the sentence pass2 prints and stores. INCIDENT (found 2026-09-23): judge's
    # verdict was copied here unconditionally, so a film rejected for a keyframe past a cut came back
    # ok=False carrying "confirm the mask covers the approved region and nothing outside it". The
    # only correct text was in report["error"], which nothing designates as the headline.
    report["verdict"] = verdict["verdict"] if bok else problems[0]
    if not bok and not verdict["ok"]:
        report["verdict"] = report["verdict"] + " — the pixel probe also disagreed: " + \
                            verdict["verdict"]
    if not report["ok"]:
        report["error"] = problems[0] if problems else verdict["verdict"]
    return report["ok"], report
