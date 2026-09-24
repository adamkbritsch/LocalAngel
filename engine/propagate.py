"""Box editing that carries: one drag on one frame, applied through the rest of the shot.

WHAT A CORRECTION COSTS WITHOUT THIS. A track is not a box, it is KEYFRAMES —
`tracks.build_track` emits one wherever the box moves more than 0.004 normalised and the renderer
interpolates between them — so a mask sitting four percent too high sits four percent too high at
every keyframe in the shot, and the frames in between have no handle to grab at all. Correcting it
one keyframe at a time means a drag per keyframe across a shot that, on the film shots.py was tuned
against, averages 2.5 seconds (23 cuts, 24 shots). The reviewer gives up somewhere around the
fourth, and a half-corrected mask looks WORSE on screen than the original error, because now it
moves: it slides from the wrong place to the right one and back, several times a second, which is
exactly the flicker the whole of tracks.py exists to remove.

SO THE CORRECTION IS THE INPUT, NOT THE BOX. What a reviewer says by dragging is "this is the wrong
place", and that statement is about the subject, not about the one frame he happened to be parked
on. This module takes the drag, turns it into a correction — a centre delta, or a whole box — and
writes it onto every keyframe it is allowed to touch.

TWO INVARIANTS DECIDE WHAT IT IS ALLOWED TO TOUCH. Both are about work that cannot be recovered.

A MANUAL KEYFRAME IS AN ANCHOR. Propagation stops at one, and never writes through it. That is the
segment map's rule everywhere else — `pass2.build_tracks` will not even rebuild a track that has one
— and there is no undo anywhere in this pipeline. A propagation that reached back over an earlier
correction would erase it with no message, and the reviewer would find out by watching the finished
file. The one keyframe a reviewer can overwrite is the one he is editing right now, which is what
re-dragging the same frame means.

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

# densify() releases a box `hold_frames` after the last observation. box_at() wants the opposite —
# clamp, never release — so it passes a hold longer than any film.
_NEVER_RELEASE = 1 << 30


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
    """PURE. Is this keyframe one propagation must stop at rather than overwrite?

    A keyframe this module writes carries an explicit `anchor` flag: True for the frame the reviewer
    actually dragged, False for the ones propagation derived from it. Anything else that merely says
    `manual` — a hand-drawn box promoted to an observation, a keyframe from an older build — is
    treated as an anchor, because the conservative reading is the only safe one when the provenance
    is unknown.

    Derived keyframes are deliberately NOT anchors. If they were, the first propagation would
    fossilise the whole shot and the reviewer's second correction would have nowhere to go — he
    would be back to one drag per keyframe, which is the problem this module exists to remove. The
    thing that must survive is the frame he chose, and that is what `anchor` records."""
    if not isinstance(keyframe, dict):
        return False
    if "anchor" in keyframe:
        return bool(keyframe["anchor"])
    return bool(keyframe.get("manual"))


def box_at(keyframes, frame):
    """PURE. The box a track shows at `frame`: exact at a keyframe, interpolated between two.

    Delegates to `tracks.densify` rather than doing the arithmetic again. That is the point: the
    renderer's geometry comes from densify, so an editor that interpolated even slightly differently
    would compute its correction against a box that is not the one on screen, and every edit would
    carry a small error the reviewer cannot see the source of.

    Outside the keyframe range it CLAMPS to the nearest end rather than returning None, which is what
    the track itself does — densify extends the first box backwards and holds the last one. A caller
    that needs to know whether a frame is inside the mask at all asks the track's span, not this.

    None only when there are no keyframes, which is a real state: an escalated blackout has none."""
    pairs = as_pairs(keyframes)
    if not pairs:
        return None
    frame = int(frame)
    # densify ignores its `stride` argument; 0 is passed rather than inventing a sampling rate here.
    dense = tracks.densify(pairs, frame, frame + 1, 0, _NEVER_RELEASE)
    return dense[0][1] if dense else None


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

    1.0 everywhere when `decay_frames` is falsy, which is the default carry: the correction is a
    statement about the subject, not about one frame.

    The ramp is linear, and that is a choice against an eased curve. A reviewer has to be able to
    predict where his correction stops mattering from the single number he set; an ease hides the
    point where it has faded to nearly nothing but not quite."""
    if not decay_frames:
        return 1.0
    d, n = abs(int(distance)), int(decay_frames)
    if d >= n:
        return 0.0
    return 1.0 - d / float(n)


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

def as_keyframe(frame, box, anchor=False):
    """PURE. One keyframe dict in the shape tracks.build_track emits, always marked manual.

    `manual` is not optional here. It is what stops a later automatic re-derivation from quietly
    undoing the edit; see the module docstring. `anchor` separates the frame the reviewer dragged
    from the frames propagation derived — the field `is_anchor` reads."""
    x, y, w, h = box
    return {"frame": int(frame),
            "x": round(x, PLACES), "y": round(y, PLACES),
            "w": round(w, PLACES), "h": round(h, PLACES),
            "interpolated": False, "manual": True, "anchor": bool(anchor)}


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


def window_for(track, frame, scope, shot=None):
    """PURE. (first_frame, last_frame, stopped) — the inclusive window propagation may write in.

    This is where both invariants are enforced, once, in one place: the window is clipped to the shot
    bounds and to the nearest ANCHOR keyframe on each side, excluding `frame` itself so that
    re-dragging a frame you already corrected is allowed. `stopped` names what ended the window on
    each side, so the UI can say "carried to the cut" or "stopped at your earlier edit" rather than
    leaving the reviewer to guess why half the shot moved."""
    frame = int(frame)
    lo_b, hi_b, source = bounds_of(track, shot)
    lo, hi = lo_b, hi_b
    stopped = {"forward": None, "backward": None}

    anchors = [int(k["frame"]) for k in (track.get("keyframes") or [])
               if is_anchor(k) and int(k["frame"]) != frame]
    ahead = [f for f in anchors if f > frame]
    behind = [f for f in anchors if f < frame]

    if ahead and min(ahead) - 1 <= hi:
        hi = min(ahead) - 1
        stopped["forward"] = "your earlier edit at frame %d" % min(ahead)
    else:
        stopped["forward"] = "the %s ends at frame %d" % (source, hi_b)
    if behind and max(behind) + 1 >= lo:
        lo = max(behind) + 1
        stopped["backward"] = "your earlier edit at frame %d" % max(behind)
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
        keys[at[0]] = as_keyframe(frame, box, anchor=True)
    else:
        keys.append(as_keyframe(frame, box, anchor=True))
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

    The correction is derived from the box the track ACTUALLY SHOWED at `frame` before the edit — a
    centre delta in `translate`, the whole box in `replace` — and then written onto the existing
    keyframes inside the window `window_for` allows. Only existing keyframes: the track's keyframes
    are its shape, they cost a sendcmd line each, and densifying to one per frame would turn a
    two-minute moment from a handful of lines into three thousand.

    `scope` is `forward`, `backward` or `both`. A one-sided scope also plants a keyframe on the frame
    immediately outside it, holding the box the track already showed there, so the correction SNAPS IN
    at the edited frame instead of gliding into place over the preceding seconds. That planted box
    lies exactly on the line the renderer was already interpolating, so it changes nothing before
    itself — it only stops the ramp.

    `report["carried"]` is the number of keyframes the correction reached and
    `report["stopped"]` says what ended the window on each side. Both are meant to be shown. A
    reviewer who cannot see that his correction stopped at his own earlier edit will assume it
    covered the shot, and the one thing worse than a mask in the wrong place is believing you have
    already fixed it.

    Where the window ends at an anchor, the renderer glides from the last corrected keyframe into
    that anchor. Nothing is inserted to stop that, because it is right: the anchor is a frame a human
    said the box belongs at, and arriving at it smoothly is the correct behaviour.

    A wrong `scope` is refused BEFORE the edit is written. Degrading to a bare edit would put the box
    on the reviewer's frame — the visible part — while carrying nothing, and he would have no reason
    to look at the rest of the shot again."""
    frame = int(frame)
    if scope not in SCOPES:
        report = _report(frame, mode, scope)
        report["reason"] = "unknown scope %r (expected one of %s)" % (scope, ", ".join(SCOPES))
        return _copy_track(track), report

    before = as_pairs((track or {}).get("keyframes"))
    was = box_at(before, frame)

    out, report = edit(track, frame, new_box, mode=mode, shot=shot)
    report["scope"] = scope
    report["decay_frames"] = int(decay_frames) if decay else None
    if not report["ok"]:
        return out, report

    if was is None:
        report["reason"] = ("wrote a manual keyframe at frame %d; the track had no keyframes, so "
                           "there was nothing to carry the correction to" % frame)
        return out, report

    placed = box_at(out.get("keyframes"), frame)
    delta = tuple(b - a for a, b in zip(centre(was), centre(placed)))
    lo, hi, stopped = window_for(out, frame, scope, shot)
    report["window"] = (lo, hi)
    report["stopped"] = stopped
    limit = int(decay_frames) if decay else None

    # The one-sided holder, planted before anything else is rewritten so the box it holds is still
    # the one the reviewer saw. Only when a keyframe exists on that side at all: with nothing before
    # `frame` there is no ramp to stop, and planting one would widen the mask's span for nothing.
    hold_at = None
    if scope == FORWARD and any(f < frame for f, _b in before) and lo - 1 >= bounds_of(out, shot)[0]:
        hold_at = lo - 1
    elif scope == BACKWARD and any(f > frame for f, _b in before) and hi + 1 <= bounds_of(out, shot)[1]:
        hold_at = hi + 1
    if hold_at is not None:
        existing = [k for k in out["keyframes"] if int(k["frame"]) == hold_at]
        if not existing:
            out["keyframes"].append(as_keyframe(hold_at, box_at(before, hold_at), anchor=False))
            out["keyframes"].sort(key=lambda k: int(k["frame"]))
            report["wrote"] += 1

    carried = 0
    for i, k in enumerate(out["keyframes"]):
        f = int(k["frame"])
        if f == frame or not (lo <= f <= hi):
            continue
        if is_anchor(k):
            continue          # window_for already excluded these; belt and braces on the invariant
        weight = blend_weight(f - frame, limit)
        if weight <= 0.0:
            # Left untouched, and deliberately NOT re-marked: a keyframe this module did not change
            # must not claim to be a human edit, or a later re-derivation is blocked for nothing.
            continue
        box = (float(k["x"]), float(k["y"]), float(k["w"]), float(k["h"]))
        moved = translate_to(box, delta, weight) if mode == TRANSLATE \
            else blend_to(box, placed, weight)
        out["keyframes"][i] = as_keyframe(f, moved, anchor=False)
        carried += 1

    report["carried"] = carried
    report["wrote"] += carried
    if _extend_span(out, *bounds_of(out, shot)[:2]):
        report["extended"] = True
    report["reason"] = ("carried the frame %d correction to %d keyframe(s) in [%d, %d]; "
                        "forward stops at %s, backward stops at %s"
                        % (frame, carried, lo, hi, stopped["forward"], stopped["backward"]))
    return out, report
