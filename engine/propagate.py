"""Box editing that carries: one drag on one frame, applied through the rest of the shot.

WHAT A CORRECTION COSTS WITHOUT THIS. A track is not a box, it is KEYFRAMES —
`tracks.build_track` emits one wherever the box moves more than 0.004 normalised, and the render
holds each one until the next — so a mask sitting four percent too high sits four percent too high at
every keyframe in the shot, and the frames in between have no handle to grab at all. Correcting it
one keyframe at a time means a drag per keyframe across a shot that, on the film shots.py was tuned
against, averages 2.5 seconds (23 cuts, 24 shots). The reviewer gives up somewhere around the
fourth, and a half-corrected mask looks WORSE on screen than the original error, because now it
moves: it jumps from the wrong place to the right one and back, several times a second, which is
exactly the flicker the whole of tracks.py exists to remove.

SO THE CORRECTION IS THE INPUT, NOT THE BOX. What a reviewer says by dragging is "this is the wrong
place", and that statement is about the subject, not about the one frame he happened to be parked
on. This module takes the drag, turns it into a correction — a centre delta, or a whole box — and
writes it onto every keyframe it is allowed to touch.

THE RENDER HOLDS, IT DOES NOT INTERPOLATE, and this module used to believe otherwise. That is the
single fact everything below depends on, because the reviewer drags the box he SEES:
`masks.commands_for` emits one ABSOLUTE geometry command per keyframe and `drawbox` rejects `n` in
its expressions (measured 2026-09-22, recorded in masks.py), so nothing in the filter graph tweens.
`maskqc.box_at_frame` is written against the same fact. Measured 2026-09-23, on a track holding
x=666 px from frame 40 to frame 99: a 200 px drag at frame 70 was measured against an INTERPOLATED
1005 px, carried -139 px, and moved the mask 106 px AWAY from the subject across the first 1.7 s of
the shot — `report["ok"]` True, nothing in the report saying so, no undo anywhere in this pipeline.
The repo does not agree with itself about this: tracks.py's docstring and sidecars.py both still say
the render interpolates or glides. masks.py and maskqc.py describe the file that is actually written,
and this module follows those two.

TWO INVARIANTS DECIDE WHAT IT IS ALLOWED TO TOUCH. Both are about work that cannot be recovered.

A MANUAL KEYFRAME IS AN ANCHOR. Propagation stops at one, and never writes through it. That is the
segment map's rule everywhere else — `pass2.build_tracks` will not even rebuild a track that has one
— and there is no undo anywhere in this pipeline. A propagation that reached back over an earlier
correction would erase it with no message, and the reviewer would find out by watching the finished
file.

EVERY KEYFRAME THIS MODULE WRITES IS ONE. It used to write the derived ones as `manual: True,
anchor: False`, and that state was not coherent: it declared the box unrecoverable human work to
`pass2.build_tracks` (which keeps the whole track because of it) and to `pass2.decisions_digest`
(which hashes it as Adam's edit), while declaring it fair game to the next propagation. What that
cost, measured 2026-09-23: a first correction moved keyframes 11, 50 and 99 of a 100-frame shot down
by 0.30; a second correction at frame 5 then measured its delta against the UNcorrected box frame 5
was still being painted and added it to keyframes that already held the first delta, taking them to
+0.16364 — 262 px on a box 272 px tall. The subject was uncovered for 88 of the shot's 100 frames and
the box snapped back at frame 99, which is precisely the slide-away-and-back this module exists to
prevent, and `report["reason"]` said only "carried the frame 5 correction to 2 keyframe(s)".

WITH ONE EXEMPTION: THE DRAG BEING REDRAWN. Every keyframe carries an `origin`, the frame whose drag
produced it, and a correction made at that same frame may rewrite them. Dragging, watching, and
dragging the same frame again is the normal loop; without the exemption the first propagation would
fossilise the shot and the reviewer would be back to one drag per keyframe — 18 of them on the track
measured above. The delta is honest in that case and only in that case: the box he is dragging and
the keyframes it carries to hold the same demonstrated correction, so adding the new delta to both
is arithmetic on one baseline. Across two different frames' corrections it is not, and there is no
way to reconcile them after the fact, because the detector's own box has been overwritten. So the
window stops, and `stopped` says which keyframe stopped it.

AND THE SAME EXEMPTION ON A TRACK OLDER THAN `origin`. Every segment map on this machine was written
before that field existed, so on all of them the exemption has to be read off what the old build did
record: it marked the frame the reviewer dragged `manual: True, anchor: True` and every keyframe its
carry reached `manual: True, anchor: False`, neither with an origin. Reading all of them as hand
edits froze the whole previously-propagated region — measured 2026-09-23, on a 10-keyframe track
carrying one old propagation from frame 70, re-dragging frame 70 itself carried 0 keyframes and gave
a window of (61, 79), the 18 frames between the two nearest old keyframes — so the derived ones are
now read as derived, and a drag on an old drag frame carries through them. The old drag frame itself,
and any keyframe that says only `manual`, keep blocking: a hand edit is never overwritten, and where
this module cannot tell a hand edit from its own propagation's output it calls it a hand edit.
`blocks_correction` holds the whole account, including what the inference costs when it is wrong.

PROPAGATION NEVER CROSSES A SHOT BOUNDARY. The entire mask design rests on a moment living inside
one shot: that is what makes each encode segment's sendcmd script self-contained, and it is why
shots.py finds its threshold per film instead of inheriting Visionary's fixed 0.40, which found zero
cuts on a 4K sitcom excerpt and collapsed the film to three shots. A box that bleeds one frame past
a cut is painted over whatever the next shot happens to be. So the bounds are an ARGUMENT. Passing
none falls back to the track's own span, which moments.py guarantees lies inside a single shot — a
narrower window, never a wider one, so the invariant holds either way — but it is not a substitute
for the real bounds: propagation then cannot reach the frames of the shot the detector never covered,
and a shot-extended moment is precisely the case a reviewer is most likely to be fixing.

DECAY IS OFF BY DEFAULT: the correction carries at full strength to the end of its window. Fading it
out returns the mask to the position the reviewer has just demonstrated is wrong, and it does that at
the far end of the shot where nobody is looking, while the blended middle sits at a position that
covers neither the detector's box nor his. That is the direction every other rule in tracks.py
refuses to err in — a box slightly too large is unremarkable, a box that misses is the whole failure.
Decay exists for the narrower real case, a track that is right except through one occlusion, and
`DECAY_FRAMES` is deliberately shorter than a typical shot so that turning it on means "this beat",
not "this shot".

EVERY KEYFRAME WRITTEN HERE IS MARKED `manual`. Re-deriving a track from cached detections is
supposed to be free — changing a threshold or the padding must not re-run inference — and the one
thing that survives a re-derivation is a human edit. A keyframe this module wrote that did not say
so would be silently improved away by the next threshold tweak.
"""

import tracks

TRANSLATE = "translate"
REPLACE = "replace"
MODES = (TRANSLATE, REPLACE)

FORWARD = "forward"
BACKWARD = "backward"
BOTH = "both"
SCOPES = (FORWARD, BACKWARD, BOTH)

# How far a decaying correction reaches, in frames. 48 is two seconds at 24 fps, against a measured
# 2.5-second mean shot — long enough to cover an occlusion, short enough that switching decay on
# cannot quietly turn a correction meant for one beat into a correction for the whole shot.
DECAY_FRAMES = 48

# Keyframe coordinates are stored at this precision, as tracks.build_track stores them. It is not
# cosmetic: pass2.decisions_digest hashes the manual ones as strings, and an unrounded float would
# make the digest depend on the order the arithmetic happened to be done in.
PLACES = 5


# ---- reading a track ---------------------------------------------------------------------------

def as_pairs(keyframes):
    """PURE. A track's keyframe dicts -> [(frame, (x, y, w, h))], ascending.

    Also accepts the (frame, box) pairs that `tracks.densify` and `tracks.keyframes` speak, so one
    reader works on a stored track and on a freshly derived one without a conversion at every call
    site."""
    out = []
    for k in keyframes or []:
        if isinstance(k, dict):
            out.append((int(k["frame"]), (float(k["x"]), float(k["y"]),
                                          float(k["w"]), float(k["h"]))))
        else:
            frame, box = k
            out.append((int(frame), tuple(float(v) for v in tuple(box)[:4])))
    return sorted(out)


def is_anchor(keyframe):
    """PURE. Does this keyframe hold human work that an automatic pass must not quietly improve away?

    True for every keyframe this module writes as part of a correction — the frame the reviewer
    dragged AND the ones propagation derived from it. See the module docstring for the measured
    incident behind that: a derived keyframe is `manual`, which makes it unrecoverable human work to
    the rest of the pipeline, so "manual but overwritable" was never a coherent state.

    True for anything that merely says `manual` — a hand-drawn box promoted to an observation, a
    keyframe from a path this module has never seen — because the conservative reading is the only
    safe one when the provenance is unknown.

    True for both shapes a build older than `origin` left behind, its hand drag and its propagated
    output alike. THIS PREDICATE IS NOT WHERE THEY DIFFER: an old derived keyframe is still manual
    work that must survive a re-derivation, so it is still an anchor here, and whether a particular
    correction may write THROUGH it is `blocks_correction`'s question, not this one. Reading the two
    as one thing in both places is what froze every pre-existing track; see `predates_origin`.

    False for the one keyframe this module writes that is not a correction: a holder over a box the
    detector itself put there. A holder claims no provenance of its own — it re-states the box that
    frame was already being painted — so it copies the provenance of whatever it copied, and a holder
    over an earlier correction is an anchor for the same reason that correction is.

    The `manual` test on the origin-less branch is load-bearing rather than belt-and-braces: only a
    keyframe that claims human work can be an anchor, and `anchor: False` with an `origin` is exactly
    the detector-box holder above."""
    if not isinstance(keyframe, dict):
        return False
    if "anchor" in keyframe:
        if keyframe["anchor"]:
            return True
        return keyframe.get("origin") is None and bool(keyframe.get("manual"))
    return bool(keyframe.get("manual"))


def origin_of(keyframe):
    """PURE. The frame whose drag produced this box; its own frame when nothing records one.

    This is what lets propagation tell "somebody's earlier correction, stop here" from "the keyframes
    my own last drag on this very frame produced, which are mine to redraw". Without it, making every
    derived keyframe an anchor — which invariant (a) requires — would freeze the shot after the first
    propagation and send the reviewer back to one drag per keyframe.

    Falling back to the keyframe's own frame is the most restrictive answer available, and it is the
    right one for a hand edit: only a drag on that very frame is exempt. It is NOT a recovered origin
    and this function does not pretend otherwise — a keyframe written before the field existed records
    no drag, and guessing one here would put a fabricated number into the one predicate the whole
    module's safety rests on. Where the fallback used to freeze an entire previously-propagated track,
    the exemption is granted from the drag side instead; see `blocks_correction`."""
    if not isinstance(keyframe, dict):
        return None
    if keyframe.get("origin") is not None:
        return int(keyframe["origin"])
    return int(keyframe["frame"])


def predates_origin(keyframe):
    """PURE. Was this correction written before `origin` existed — by the build with the double-apply
    defect, or by any older path?

    Every correction this build makes records an origin, so the absence of one dates the keyframe.
    That matters because without an origin there is no way to ask "did MY last drag produce this",
    and that question is the whole re-drag loop: drag, watch it, drag again.

    A legacy keyframe is still `manual`, so `pass2.build_tracks` keeps the track because of it and
    `pass2.decisions_digest` hashes it as Adam's edit. What it is not is automatically a hand-drawn
    box — the defective build wrote this shape on every keyframe its propagation DERIVED as well —
    and that is the distinction the two predicates below draw."""
    return (isinstance(keyframe, dict) and bool(keyframe.get("manual"))
            and keyframe.get("origin") is None)


def is_legacy_derived(keyframe):
    """PURE. A keyframe the build with the double-apply defect PROPAGATED, not one it was dragged on.

    `manual: True, anchor: False`, no `origin`. `anchor: False` is that build's own record that the
    box was derived rather than drawn: it wrote `anchor: True` on the frame the reviewer dragged and
    `anchor: False` on every keyframe the carry reached. Reading this shape as a hand edit reads it
    against what it says about itself, and there are ten of them per propagation on a typical track.

    What it cannot say is WHICH drag produced it. `blocks_correction` holds the one inference that
    recovers that, and what it costs when the inference is wrong."""
    return predates_origin(keyframe) and "anchor" in keyframe and not keyframe["anchor"]


def is_legacy_drag(keyframe):
    """PURE. The frame a reviewer actually dragged under the build with the double-apply defect.

    `manual: True, anchor: True`, no `origin`. This is a hand edit and is treated as one everywhere:
    exempt at its own frame and nowhere else, exactly as this build's own drag frames are. A keyframe
    that says only `manual`, with no `anchor` field at all, is neither this nor `is_legacy_derived` —
    its provenance is genuinely unknown, and unknown is read as this one."""
    return predates_origin(keyframe) and bool(keyframe.get("anchor"))


def blocks_correction(keyframe, frame, redrawn=None):
    """PURE. Must a correction made at `frame` stop at this keyframe instead of writing through it?

    Invariant (a) and its exemptions in a single predicate, deliberately: `window_for` clips the
    window with it and the carry loop checks it again, and two copies of the rule that could disagree
    would be worse than one.

    `redrawn` is the keyframe that stood at `frame` BEFORE this edit overwrote it, or None. It is read
    for one purpose, to date the drag, and leaving it out is the conservative answer.

    TWO EXEMPTIONS, which are one exemption read off two different records.

    (1) `origin` says this keyframe came from a drag on `frame`. The reviewer is redrawing his own last
    drag, so the box he is dragging and the keyframes it carried to hold the same demonstrated
    correction, and adding the new delta to both is arithmetic on one baseline.

    (2) There is no `origin` because an older build wrote it, `anchor: False` says that build DERIVED
    it, and `redrawn` says the frame being corrected is a frame that same older build propagated FROM
    — `manual: True, anchor: True`, no origin. That is statement (1) with the old build's two-field
    record standing in for the one-field one, and it is the only inference this module makes about
    legacy data: the old build marked its drag frame and marked its carry, so derived keyframes around
    an old drag frame came from that drag.

    REGRESSION (2) REPAIRS, found 2026-09-23 by re-running the original repro against a track in the
    old shape. Reading every origin-less keyframe as an immovable anchor left exemption (1) reachable
    only on tracks this build had already written — which is no track on this machine, since the only
    segment map on disk holds zero keyframes — so on a 10-keyframe track carrying one old propagation
    from frame 70, re-dragging frame 70 itself gave carried=0 and a window of (61, 79) between the two
    nearest old keyframes, and dragging anywhere else gave carried=0 inside the same kind of 18-frame
    gap. Every old derived keyframe blocked every correction, including the one made at the frame that
    produced it. The reviewer was back to one drag per keyframe — 18 of them on the track defect 1 was
    measured on — in a pipeline with no undo, which is the outcome the exemption exists to prevent.
    The release note called it "one unnecessary barrier at an old holder keyframe"; it was the whole
    previously-propagated region, permanently, on every map that exists.

    WHAT IT STILL WILL NOT DO. An old build's own drag frame and a keyframe that says only `manual`
    never stop blocking, because the first is a hand edit and the second may be one, and "a hand edit
    is never overwritten" is the guarantee the rest of the module is built around — weakening it is
    the one failure that is invisible until the finished film. Where a second old correction sits
    inside the window, its drag frame still ends the window and `stopped` still names it.

    AND WHAT THE INFERENCE COSTS WHEN IT IS WRONG. Two old propagations leave two old drag frames;
    re-dragging one of them writes through derived keyframes that may have come from the other, whose
    delta is unknown and unrecoverable. The result is a mask short by the difference between two old
    corrections — LIMIT 3 in `propagate`, visible on the next look at that region and fixed by a drag
    there — and never the runaway double-apply, which needs a delta measured against an UNCORRECTED
    baseline and added to corrected keyframes. Exemption (2) cannot reach that case: it requires a
    keyframe of the old build's own at `frame`, and `box_at` measures the delta against that very
    keyframe, so the baseline is always a corrected box and the new delta is applied exactly once."""
    if not is_anchor(keyframe):
        return False
    frame = int(frame)
    if origin_of(keyframe) == frame:
        return False
    if is_legacy_derived(keyframe) and is_legacy_drag(redrawn) \
            and int(redrawn["frame"]) == frame:
        return False
    return True


def box_at(keyframes, frame):
    """PURE. The box the RENDER PAINTS at `frame`: the last keyframe at or before it. IT HOLDS.

    IT DOES NOT INTERPOLATE. This function used to, and that was the most expensive mistake in this
    module: every correction is measured against what it returns, and the reviewer drags the box he
    sees. `masks.commands_for` emits one absolute geometry command per keyframe, `drawbox` rejects
    `n` in expressions, so the box steps at each keyframe and stands still in between —
    `maskqc.box_at_frame` says the same about the same file. Measured 2026-09-23 on a two-keyframe
    track (frames 0 and 100): the script contains exactly two geometry commands, so drawbox holds
    x=384 px across frames 0-99, while this function claimed 576 px at frame 50. On a freshly derived
    track the disagreement is smaller, bounded by tracks.KEYFRAME_TOLERANCE at about 7.6 px of a
    1920-wide picture, but it was in every edit — and after one edit the bound is gone, because an
    edit can put a 2.5-second gap between two keyframes.

    Before the first keyframe the render paints NOTHING (the drawbox instance is hidden until its
    first command). This clamps to the first keyframe rather than returning None, because a frame
    with no mask on it is exactly the frame a reviewer scrubs to and draws on; the correction then
    means "the first box is this far from where the subject actually is", which is the only reading
    that carries anywhere. A caller that needs to know whether the mask exists on a frame at all asks
    the track's span, not this. Past the last keyframe it holds, which is what the render does until
    `masks.commands_for` hides the box at `end_frame`.

    None only when there are no keyframes, which is a real state: an escalated blackout has none."""
    pairs = as_pairs(keyframes)
    if not pairs:
        return None
    frame = int(frame)
    held = pairs[0][1]
    for f, box in pairs:
        if f > frame:
            break
        held = box
    return held


def held_keyframe(keyframes, frame):
    """PURE. The keyframe DICT whose geometry the render is holding at `frame`, or None before the
    first one.

    `box_at` answers with the box and clamps; this answers with the keyframe and does not, because
    the holder a backward-only edit plants copies the provenance of the box it re-states as well as
    its geometry, and because "nothing is painted here yet" is a case that holder must not guess
    at."""
    held = None
    for k in sorted((k for k in keyframes or [] if isinstance(k, dict)),
                    key=lambda k: int(k["frame"])):
        if int(k["frame"]) > int(frame):
            break
        held = k
    return held


def bounds_of(track, shot=None):
    """PURE. (first_frame, last_frame, source) — the inclusive frame range writing is confined to.

    `shot` is [start, end) as shots.py produces them. With no shot the track's own span is used and
    the source says `track`, so a caller can tell a narrow window from a real one; see the module
    docstring for why that fallback is safe but not sufficient."""
    if shot is not None:
        return int(shot[0]), int(shot[1]) - 1, "shot"
    return int(track.get("start_frame") or 0), int(track.get("end_frame") or 0) - 1, "track"


# ---- geometry ----------------------------------------------------------------------------------

def centre(box):
    """PURE."""
    x, y, w, h = box
    return (x + w / 2.0, y + h / 2.0)


def settle_box(box, min_size=tracks.MIN_BOX):
    """PURE. The one exit filter every box written here passes through: inside the picture, and big
    enough to read as a mask.

    `tracks.enforce_min` grows a box about its own centre and then clamps, so a box whose centre is
    already at the edge of the picture comes back UNDER the minimum — the clamp undoes the growth.
    This insets the centre first, by half the minimum, so the growth has somewhere to go.

    A box dragged entirely off the picture survives as a minimum-size box in the nearest corner
    rather than as nothing. Nothing is the one outcome worth ruling out: it removes the mask the
    reviewer was in the middle of placing, and it does it without a message."""
    x, y, w, h = tracks.clamp_box(tuple(float(v) for v in tuple(box)[:4]))
    cx, cy = x + w / 2.0, y + h / 2.0
    half_w, half_h = max(w, min_size) / 2.0, max(h, min_size) / 2.0
    cx = min(max(cx, half_w), 1.0 - half_w)
    cy = min(max(cy, half_h), 1.0 - half_h)
    return tracks.enforce_min((cx - w / 2.0, cy - h / 2.0, w, h), min_size)


def blend_weight(distance, decay_frames=None):
    """PURE. How much of a correction survives `distance` frames from the frame it was made on.

    1.0 at every distance when `decay_frames` is None, which is the default carry: the correction is
    a statement about the subject, not about one frame. None is now the ONLY way to say that, and it
    used to share the meaning with 0, because the test was `if not decay_frames`. Caught 2026-09-23:
    `propagate(decay=True, decay_frames=0)` therefore carried the correction at FULL strength to the
    far end of the shot and marked every keyframe it touched manual, while the report said
    `decay_frames: 0` — which a UI reads as "faded to nothing immediately". `decay_frames=1` carried
    nothing at all, so the parameter inverted at its own boundary, and the module's two ways of
    saying "no decay" disagreed about which of the two behaviours that was.

    So a reach of 0 now reaches nothing, and the number is used as given rather than truncated
    through `int()`: 0.5 used to behave as 0, which used to mean forever.

    The ramp is linear, and that is a choice against an eased curve. A reviewer has to be able to
    predict where his correction stops mattering from the single number he set; an ease hides the
    point where it has faded to nearly nothing but not quite."""
    if decay_frames is None:
        return 1.0
    d, n = abs(int(distance)), float(decay_frames)
    if n <= 0.0 or d >= n:
        return 0.0
    return 1.0 - d / n


def translate_to(box, delta, weight=1.0):
    """PURE. Move a box's centre by `weight` of `delta`, keeping its own size.

    Keeping the size is the whole difference between the two modes. The detector's boxes within a
    shot differ in size because the subject's apparent size differs; a reposition should not flatten
    that into one rectangle."""
    x, y, w, h = box
    dx, dy = delta
    return settle_box((x + dx * weight, y + dy * weight, w, h))


def blend_to(box, target, weight=1.0):
    """PURE. Move a box `weight` of the way to `target`, in x, y, w and h.

    At weight 1.0 the result IS `target`, which is what `replace` means: the detector's motion inside
    the window is discarded. Correct when that motion was the fault — a swimming or jittering track —
    and wrong when the subject genuinely moves, which is why `translate` is the default mode."""
    return settle_box(tuple(a + (b - a) * weight for a, b in zip(box, tuple(target)[:4])))


# ---- writing ------------------------------------------------------------------------------------

def as_keyframe(frame, box, anchor=False, origin=None):
    """PURE. One keyframe dict in the shape tracks.build_track emits, always marked manual.

    `manual` is not optional here. It is what stops a later automatic re-derivation from quietly
    undoing the edit; see the module docstring. `anchor` says the box is a human correction rather
    than a copy of one the detector had already put there, and `origin` says WHICH drag produced it.
    Those two fields are the pair `blocks_correction` reads, and the reason a second correction can
    no longer add its delta on top of a first one's.

    `origin` is written on every correction, including the holder over a detector box that claims no
    correction of its own (it records its own frame). Its presence is what dates a keyframe as this
    build's rather than the build with the double-apply defect's; see `predates_origin`. The one
    keyframe that may go without it is a holder over a box an OLDER build corrected, and `as_holder`
    builds that one, because a holder copies its source's provenance and there is none to copy."""
    x, y, w, h = box
    return {"frame": int(frame),
            "x": round(x, PLACES), "y": round(y, PLACES),
            "w": round(w, PLACES), "h": round(h, PLACES),
            "interpolated": False, "manual": True, "anchor": bool(anchor),
            "origin": int(frame if origin is None else origin)}


def as_holder(frame, box, source):
    """PURE. The keyframe a backward-only edit plants just past its window, re-stating the box that
    frame was already being painted. `source` is the keyframe whose geometry it copies.

    A holder makes no statement about where the box belongs, so it inherits its source's provenance
    EXACTLY — including the absence of an `origin` where the source predates the field. Inventing one
    is not harmless bookkeeping: an origin of the holder's own frame turns a box an older build merely
    DERIVED into a barrier that only a drag on that exact frame can pass, which is precisely the
    regression `blocks_correction` documents, re-created by this module on a keyframe it wrote itself
    and one frame away from where the reviewer was working. So a holder over legacy geometry is
    written in the legacy shape, which is the truth about it: it carries a correction whose drag was
    never recorded."""
    if not is_anchor(source):
        return as_keyframe(frame, box, anchor=False, origin=frame)
    if not predates_origin(source):
        return as_keyframe(frame, box, anchor=True, origin=origin_of(source))
    held = as_keyframe(frame, box, anchor=True)
    del held["origin"]
    if "anchor" in source:
        held["anchor"] = bool(source["anchor"])
    else:
        del held["anchor"]
    return held


def _copy_track(track):
    out = dict(track or {})
    out["keyframes"] = [dict(k) for k in (out.get("keyframes") or [])]
    return out


def _report(frame, mode, scope=None):
    return {"ok": False, "reason": "", "frame": int(frame), "mode": mode, "scope": scope,
            "wrote": 0, "carried": 0, "window": None,
            "stopped": {"forward": None, "backward": None},
            "bounds_from": None, "decay_frames": None,
            "settled": False, "resized": False, "extended": False,
            "cleared_escalation": False, "replaced_anchor": False}


def _extend_span(track, lo_b, hi_b):
    """Mutates. Keep [start_frame, end_frame) covering every keyframe, without ever shrinking it.

    Growing is required: masks.commands_for hides the box at end_frame, so a keyframe written past
    the old end would be told to disappear before it was ever drawn. Shrinking is refused even when
    the bounds are narrower than the span, because a span that gets smaller stops masking frames
    that were masked, and that is a miss."""
    pairs = as_pairs(track.get("keyframes"))
    if not pairs:
        return False
    first, last = pairs[0][0], pairs[-1][0]
    old_start = int(track.get("start_frame") if track.get("start_frame") is not None else first)
    old_end = int(track.get("end_frame") if track.get("end_frame") is not None else last + 1)
    start = min(old_start, max(first, lo_b))
    end = max(old_end, min(last + 1, hi_b + 1))
    track["start_frame"], track["end_frame"] = start, end
    return (start, end) != (old_start, old_end)


def barrier_named(keyframe):
    """PURE. How `stopped` names the keyframe that ended a window.

    A keyframe an older build DERIVED is named for what it is. It is marked manual and it is being
    held, so "your earlier edit at frame 60" is not a lie about the file — but it is a lie to the
    reviewer, who is told he made a correction he did not make, at a frame he may never have opened.
    On legacy data every barrier said that, which is how the frozen-track regression read as normal
    behaviour: two sentences naming edits he could not remember, on a shot he had dragged once."""
    f = int(keyframe["frame"])
    if is_legacy_derived(keyframe):
        return ("a keyframe an older build derived at frame %d, with no record of the drag it came "
                "from" % f)
    return "your earlier edit at frame %d" % f


def window_for(track, frame, scope, shot=None, redrawn=None):
    """PURE. (first_frame, last_frame, stopped) — the inclusive window propagation may write in.

    This is where both invariants are enforced, once, in one place: the window is clipped to the shot
    bounds and to the nearest keyframe on each side that `blocks_correction` protects — every
    correction but the one being redrawn at this very frame, so re-dragging a frame you already
    corrected is allowed and refining it still carries. `stopped` names what ended the window on
    each side, so the UI can say "carried to the cut" or "stopped at your earlier edit" rather than
    leaving the reviewer to guess why half the shot moved, or why none of it did — and it now says
    which KIND of keyframe stopped it, through `barrier_named`.

    `redrawn` is the keyframe that stood at `frame` before the edit was written, which is what dates
    the drag for `blocks_correction`'s legacy exemption. `propagate` passes it explicitly, because by
    the time it asks, the keyframe at `frame` is already the new one. Left out, it is read from the
    track, which is the right answer for a caller asking what a drag WOULD carry before making it."""
    frame = int(frame)
    lo_b, hi_b, source = bounds_of(track, shot)
    lo, hi = lo_b, hi_b
    stopped = {"forward": None, "backward": None}

    keys = [k for k in (track.get("keyframes") or []) if isinstance(k, dict)]
    if redrawn is None:
        redrawn = next((k for k in keys if int(k["frame"]) == frame), None)
    blockers = {int(k["frame"]): k for k in keys if blocks_correction(k, frame, redrawn)}
    ahead = [f for f in blockers if f > frame]
    behind = [f for f in blockers if f < frame]

    if ahead and min(ahead) - 1 <= hi:
        hi = min(ahead) - 1
        stopped["forward"] = barrier_named(blockers[min(ahead)])
    else:
        stopped["forward"] = "the %s ends at frame %d" % (source, hi_b)
    if behind and max(behind) + 1 >= lo:
        lo = max(behind) + 1
        stopped["backward"] = barrier_named(blockers[max(behind)])
    else:
        stopped["backward"] = "the %s begins at frame %d" % (source, lo_b)

    if scope == FORWARD:
        lo = max(lo, frame)
        stopped["backward"] = "scope is forward only"
    elif scope == BACKWARD:
        hi = min(hi, frame)
        stopped["forward"] = "scope is backward only"
    return lo, hi, stopped


def edit(track, frame, new_box, mode=TRANSLATE, shot=None):
    """PURE. Apply one manual correction at one frame. Returns (track, report); the input is not
    touched.

    THE FRAME THE REVIEWER EDITED GETS EXACTLY WHAT HE DREW, settled into the picture and up to the
    minimum size and nothing else. Not a blend with the detector's box, not a smoothed version, not
    an average with its neighbours. A propagation scheme that adjusts the edited frame itself is one
    that fights the person using it: he drags, the box lands somewhere else, and the only way to find
    out where it will land is to try — which is how an editor stops being usable.

    `mode` changes nothing at this frame, deliberately, and that is the reason it is recorded rather
    than applied: it describes what `propagate` should carry OUTWARDS. In `translate` a resize stays
    local — only the centre delta travels, so the detector's own box sizes survive down the shot —
    and the report says `resized` so a UI can tell the reviewer that the new size stops here.

    An edit at a frame outside the track's own range is legitimate and is accepted: the reviewer
    scrubbed to a frame where the mask is missing and drew one, which is a miss being fixed. It needs
    the shot bounds, though, and without them it is refused rather than guessed at — one frame past a
    cut is a black box over the next shot. An edit outside the shot is refused outright.

    On an escalated track it CLEARS the escalation, recording what it overrode. masks.commands_for
    checks `escalated_to_blackout` before it looks at any keyframe, so a box drawn on a blacked-out
    track would otherwise be written, stored, digested and never rendered — a silent no-op, which is
    the worst of the available outcomes. Drawing a box on a blackout is a reviewer saying a box is
    enough."""
    out = _copy_track(track)
    frame = int(frame)
    report = _report(frame, mode)

    if mode not in MODES:
        report["reason"] = "unknown mode %r (expected one of %s)" % (mode, ", ".join(MODES))
        return out, report

    lo_b, hi_b, source = bounds_of(out, shot)
    report["bounds_from"] = source
    if hi_b < lo_b:
        report["reason"] = "the track has no frames to edit (span [%d, %d))" % (lo_b, hi_b + 1)
        return out, report
    if not (lo_b <= frame <= hi_b):
        if source == "shot":
            report["reason"] = ("frame %d is outside the shot [%d, %d) — a mask must not cross a cut"
                               % (frame, lo_b, hi_b + 1))
        else:
            report["reason"] = ("frame %d is outside the track's span [%d, %d) and no shot bounds "
                               "were given — pass the shot so the edit cannot cross a cut"
                               % (frame, lo_b, hi_b + 1))
        return out, report

    was = box_at(out.get("keyframes"), frame)
    asked = tuple(float(v) for v in tuple(new_box)[:4])
    box = settle_box(asked)
    report["settled"] = tuple(round(v, PLACES) for v in box) != tuple(round(v, PLACES) for v in asked)
    if was is not None and mode == TRANSLATE:
        report["resized"] = (round(was[2], PLACES), round(was[3], PLACES)) != \
                            (round(box[2], PLACES), round(box[3], PLACES))

    keys = out["keyframes"]
    at = [i for i, k in enumerate(keys) if int(k["frame"]) == frame]
    if at:
        report["replaced_anchor"] = is_anchor(keys[at[0]])
        keys[at[0]] = as_keyframe(frame, box, anchor=True, origin=frame)
    else:
        keys.append(as_keyframe(frame, box, anchor=True, origin=frame))
        keys.sort(key=lambda k: int(k["frame"]))
    report["wrote"] = 1

    if out.get("escalated_to_blackout"):
        out["escalated_to_blackout"] = False
        out["escalation_reason"] = ("box drawn by hand at frame %d overrides: %s"
                                   % (frame, track.get("escalation_reason") or "blackout"))
        report["cleared_escalation"] = True

    report["extended"] = _extend_span(out, lo_b, hi_b)
    report["ok"] = True
    report["reason"] = "wrote a manual keyframe at frame %d" % frame
    return out, report


def propagate(track, frame, new_box, mode=TRANSLATE, scope=BOTH, shot=None,
              decay=False, decay_frames=DECAY_FRAMES):
    """PURE. Apply a correction at `frame` and carry it across the shot. Returns (track, report).

    The correction is derived from the box the render was ACTUALLY PAINTING at `frame` before the
    edit — a centre delta in `translate`, the whole box in `replace` — and then written onto the
    existing keyframes inside the window `window_for` allows. Only existing keyframes: the track's
    keyframes are its shape, they cost a sendcmd line each, and densifying to one per frame would
    turn a two-minute moment from a handful of lines into three thousand.

    `scope` is `forward`, `backward` or `both`. A BACKWARD-only correction also plants one keyframe
    on the frame immediately after it, re-stating the box that frame was already being painted.
    That one is load-bearing under the hold: without it the drawn box stands from the edited frame
    until the next keyframe, which on the 2.5-second gap an earlier edit can leave is a large forward
    correction the reviewer did not ask for. A FORWARD-only correction needs nothing, because the
    frames before the edited one are painted by earlier keyframes and forward scope does not touch
    them — the correction already snaps in. The keyframe that used to be planted there to "stop the
    ramp" was stopping a ramp drawbox never draws, and it held an INTERPOLATED box, so it MOVED the
    one frame it landed on: measured 2026-09-23, frame 69's box jumped 666 px -> 994 px on a call
    whose report said `carried: 0` and "backward stops at scope is forward only".

    `report["carried"]` is the number of keyframes the correction reached and
    `report["stopped"]` says what ended the window on each side. Both are meant to be shown. A
    reviewer who cannot see that his correction stopped at his own earlier edit will assume it
    covered the shot, and the one thing worse than a mask in the wrong place is believing you have
    already fixed it.

    Where the window ends at an anchor, the last corrected keyframe is held up to that anchor and the
    box then steps to it. Nothing is inserted to stop that, because it is right: the anchor is a
    frame a human said the box belongs at.

    A wrong `scope`, or `decay` switched on without a reach, is refused BEFORE the edit is written.
    Degrading to a bare edit would put the box on the reviewer's frame — the visible part — while
    carrying nothing, and he would have no reason to look at the rest of the shot again.

    THREE LIMITS, stated rather than hidden. A keyframe list cannot say "no box here", so a
    correction drawn before a track's first keyframe is painted from that frame up to it; there is no
    holder that can stop that, only a shorter span. Where a track's own keyframes run past the shot
    bounds — which moments.py does not produce and the mask design forbids — the last corrected
    keyframe inside the shot is held past the cut, exactly as the uncorrected one already was;
    propagation will not write a keyframe outside the shot to cut that short, because a keyframe past
    the cut is the one thing invariant (b) exists to prevent.

    And in `translate` the delta is measured against the box on screen, which under the hold is one
    keyframe's box. Where THAT keyframe is an earlier correction while the window's keyframes are
    still the detector's, they get the new delta and not the earlier one, so they stay short by it.
    Nothing can reconcile the two after the fact — the detector's own box in the corrected region has
    been overwritten — so the result is a mask that is closer than it was and can still miss. It is
    visible on the next look at that region and a drag there fixes it, measured against what is on
    screen by then; `replace` carries the whole box and is the tool for a window whose geometry is
    wrong throughout."""
    frame = int(frame)
    if scope not in SCOPES:
        report = _report(frame, mode, scope)
        report["reason"] = "unknown scope %r (expected one of %s)" % (scope, ", ".join(SCOPES))
        return _copy_track(track), report

    limit = None
    if decay:
        try:
            limit = float(decay_frames)
        except (TypeError, ValueError):
            limit = None
        # NaN passes every comparison below it, and a NaN weight writes NaN coordinates into the
        # keyframes — which serialise into the segment map and are only caught by the render.
        if limit is None or limit != limit or limit < 0.0:
            report = _report(frame, mode, scope)
            report["reason"] = ("decay is on but decay_frames is %r — pass a reach in frames (0 "
                                "carries nothing) or leave decay off for a full carry"
                                % (decay_frames,))
            return _copy_track(track), report

    before_keys = (track or {}).get("keyframes") or []
    before = as_pairs(before_keys)
    was = box_at(before, frame)
    # The keyframe the reviewer is drawing OVER, read before `edit` replaces it. It is what dates his
    # drag, and on a track written before `origin` existed it is the only record of whether this frame
    # is one that build propagated FROM — the difference between carrying the shot and carrying
    # nothing. See blocks_correction.
    redrawn = next((k for k in before_keys
                    if isinstance(k, dict) and int(k["frame"]) == frame), None)

    out, report = edit(track, frame, new_box, mode=mode, shot=shot)
    report["scope"] = scope
    # The EFFECTIVE reach, not the flag it came from: the report used to say `decay_frames: 0` on a
    # call that carried the correction at full strength to the end of the shot. Whole numbers are
    # reported as whole numbers so a UI can print "48 frames" rather than "48.0".
    report["decay_frames"] = int(limit) if limit is not None and limit.is_integer() else limit
    if not report["ok"]:
        return out, report

    if was is None:
        report["reason"] = ("wrote a manual keyframe at frame %d; the track had no keyframes, so "
                           "there was nothing to carry the correction to" % frame)
        return out, report

    placed = box_at(out.get("keyframes"), frame)
    delta = tuple(b - a for a, b in zip(centre(was), centre(placed)))
    lo, hi, stopped = window_for(out, frame, scope, shot, redrawn)
    report["window"] = (lo, hi)
    report["stopped"] = stopped

    # The backward-only holder, read from the keyframes as they were BEFORE the edit so the box it
    # re-states is the one the reviewer saw. Only where a keyframe already commands geometry at that
    # frame: with nothing painted there yet, holding the first keyframe's box would put a mask on
    # frames that had none. And only where a keyframe exists after `frame` at all — otherwise the
    # frames past the edit are inside the hold of the very box he has just corrected, and restoring
    # the old one there would put the mask back where he has demonstrated it does not belong.
    hold_at = None
    if scope == BACKWARD and any(f > frame for f, _b in before) \
            and hi + 1 <= bounds_of(out, shot)[1]:
        hold_at = hi + 1
    if hold_at is not None and not any(int(k["frame"]) == hold_at for k in out["keyframes"]):
        source = held_keyframe(before_keys, hold_at)
        if source is not None:
            # A holder makes no statement about where the box belongs, so it inherits the provenance
            # of the box it copies: a copy of an earlier correction is still that correction, and a
            # copy of the detector's own box is still the detector's, free for a later drag to move.
            out["keyframes"].append(
                as_holder(hold_at, (source["x"], source["y"], source["w"], source["h"]), source))
            out["keyframes"].sort(key=lambda k: int(k["frame"]))
            report["wrote"] += 1

    carried = 0
    for i, k in enumerate(out["keyframes"]):
        f = int(k["frame"])
        if f == frame or not (lo <= f <= hi):
            continue
        if blocks_correction(k, frame, redrawn):
            # Unreachable while window_for is right, and kept anyway: it is the SAME predicate, so
            # the two cannot drift apart, and this is the invariant whose violation nobody notices
            # until an earlier correction is missing from the finished film.
            continue
        weight = blend_weight(f - frame, limit)
        if weight <= 0.0:
            # Left untouched, and deliberately NOT re-marked: a keyframe this module did not change
            # must not claim to be a human edit, or a later re-derivation is blocked for nothing.
            continue
        box = (float(k["x"]), float(k["y"]), float(k["w"]), float(k["h"]))
        moved = translate_to(box, delta, weight) if mode == TRANSLATE \
            else blend_to(box, placed, weight)
        out["keyframes"][i] = as_keyframe(f, moved, anchor=True, origin=frame)
        carried += 1

    report["carried"] = carried
    report["wrote"] += carried
    if _extend_span(out, *bounds_of(out, shot)[:2]):
        report["extended"] = True
    report["reason"] = ("carried the frame %d correction to %d keyframe(s) in [%d, %d]; "
                        "forward stops at %s, backward stops at %s"
                        % (frame, carried, lo, hi, stopped["forward"], stopped["backward"]))
    return out, report
