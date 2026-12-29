#!/usr/bin/python3
"""engine/cutlist.py — V3: the math between a decision map and a CUT render plan.

NOTHING IS CUT OUT OF A FILM SINCE 2026-12-27: a scene that was to be cut becomes a black screen with its
sound off as its map is loaded (segmap.RETIRED_VISUAL). The render and the mask gate still ask what a map
removes, and the answer is nothing: every frame is kept, and no frame's number shifts.

The model (docs/VIDANGEL.md "V3 — the cut render"): a moment decided "cut" or "cut+mask"
does not get blacked out, it gets REMOVED. Everything after it slides backwards by exactly
its length, so the only thing that survives a cut decision is the arithmetic: which
original frames are removed, which are kept, and where a kept frame lands on the new
timeline.

THE ONE RULE this module exists to enforce: encode_segment slices the SOURCE at
ORIGINAL frame positions. Frame coordinates stay in the original domain everywhere in
the cut pipeline — the segment plan, the RPU slices, the resume gates, the mask
sendcmd scripts. Only the OUTPUT timeline shifts, and only twice:

  1. when a MUTE span (or anything else anchored in frames that ends up measured
     against the shipped file) must be remapped original -> cut, frame by frame,
     BEFORE it is converted to seconds (pass2's mute_spans does that conversion, so
     the remap has to interpose — see remap_spans);
  2. when the gates compare the shipped file against expectations, the expectation is
     the KEPT-FRAME SUM, not the source length (concat gate, verify_output, audio).

Everything here is PURE. This module imports shots (segment boundaries) and timing
(rate arithmetic) and NEVER pass2 — pass2 imports cutlist, so the reverse edge would
be a cycle.
"""
import shots
import timing

# The decisions that remove frames. "cut+mask" also carries a mask, but the mask rides
# the same encode pass as the cut (the kept-span encoding already happens), so both are
# cut-mode from the planner's point of view. segmap.py knows these two names; nothing
# else does, which is why they live here and not in segmap's DECISIONS tuple.
CUT_DECISIONS = ("cut", "cut+mask")


# ---- PURE --------------------------------------------------------------------------------------------

def cut_moments(moments):
    """PURE. The subset of moments whose decision removes frames. `moments`: iterable
    of dicts with a "decision" key (pass2's track/mute moments, pairing's pseudo-
    moments, the map's own list all shape like this)."""
    return [m for m in (moments or [])
            if m.get("decision") in CUT_DECISIONS]


def removed_spans(moments, total_frames):
    """PURE. Merged [(start_frame, end_frame)] in ORIGINAL domain: the frames the cut
    removes. Clamped to [0, total_frames); inverted or degenerate spans dropped; empty
    result when nothing is decided to cut — which the caller must read as "not cut
    mode", never as "cut everything"."""
    if total_frames <= 0:
        return []
    spans = []
    for m in moments or []:
        if m.get("decision") not in CUT_DECISIONS:
            continue
        try:
            a, b = int(m["start_frame"]), int(m["end_frame"])
        except (KeyError, TypeError, ValueError):
            continue
        a = max(0, min(a, total_frames))
        b = max(0, min(b, total_frames))
        if b > a:
            spans.append((a, b))
    spans.sort()
    out = []
    for a, b in spans:
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def kept_ranges(removed, total_frames):
    """PURE. The complement: [(start, end)] original frames that SURVIVE the cut,
    ascending, covering every frame that is not removed. Empty `removed` returns the
    single whole-film range (a film with nothing cut is still a valid cut render)."""
    if total_frames <= 0:
        return []
    out, prev = [], 0
    for a, b in removed or []:
        if a > prev:
            out.append((prev, a))
        prev = max(prev, b)
    if prev < total_frames:
        out.append((prev, total_frames))
    return out


def kept_frame_total(kept):
    """PURE. The expected frame count of a cut render: the sum of the kept ranges.
    Every output-side gate compares against THIS, not the source length."""
    return sum(b - a for a, b in kept or [])


def cut_offset(frame, kept):
    """PURE. ORIGINAL frame -> where it lands on the CUT timeline: the number of KEPT
    frames before it. For a kept frame that is exactly `frame - removed_before(frame)`,
    computed here as the kept-before count directly — one fewer subtraction to get wrong.
    A frame inside a removed span maps to the boundary the span collapses onto (it has no
    output frame of its own). 2026-09-23 design note (docs/VIDANGEL.md "The shift"):
    coordinates upstream of the cut do not move; everything AFTER the removed span does."""
    f = int(frame)
    kept_before = 0
    for a, b in kept or []:
        if b <= f:
            kept_before += b - a
        elif a < f < b:
            kept_before += f - a
    return kept_before


def remap_spans(spans, kept, total_frames):
    """PURE. [(start_frame, end_frame)] in ORIGINAL domain -> the same stretches as
    they appear on the CUT timeline, each still ONE span, just shorter: the shift is
    continuous (a removed span collapses to a single point, cut_offset(end) of one kept
    range == cut_offset(start) of the next), so a stretch can never fragment — it only
    shrinks by the removed frames inside it. A span that is ENTIRELY removed vanishes
    (endpoints map together): a fully-cut mute has no frames left to mute, which is
    correct. Spans are clamped to [0, total_frames) first; degenerate input dropped.

    Input and output stay in the FRAME domain on purpose. pass2's mute_spans() converts
    frames to seconds at the end, so remapping after that would need a rate; remapping
    before it keeps exact integer arithmetic and one fewer failure mode. `kept` is
    already-computed kept_ranges output; spans must be in the original domain."""
    if total_frames <= 0:
        return []
    out = []
    for s in spans or []:
        try:
            a, b = int(s[0]), int(s[1])
        except (TypeError, ValueError, IndexError):
            continue
        a = max(0, min(a, total_frames))
        b = max(0, min(b, total_frames))
        if b <= a:
            continue
        ca, cb = cut_offset(a, kept), cut_offset(b, kept)
        if cb > ca:
            out.append((ca, cb))
    out.sort()
    return out


def cut_plan(kept, cut_frames, rate, seg_seconds=shots.SEG_SECONDS):
    """PURE. The cut render plan: [("encode", start_frame, end_frame)] covering every
    KEPT range, coordinates in the ORIGINAL domain (encode_segment slices the source
    there — see the module docstring).

    ALL ENCODE, never copy: a copy region must begin at a source keyframe and end at
    one, and the cut boundaries are content boundaries, not keyframes. Widening kept
    ranges out to keyframes would mean re-inserting removed footage to keep a copy —
    cutting by copying only works for the frames around the cut, and measured
    2026-09-23 the encode side is where the cost is anyway (1,440 frames: 0.09 s copy
    vs 183 s encode). Resumability and the mask sendcmd scripts are unaffected: each
    kept range is split independently at its own interior shot cuts, at most
    `seg_seconds` of film per segment.

    The cut frames are RELATIVE-ized per range before calling shots.segment_boundaries:
    that function filters to 0 < cut < total, so absolute original positions past the
    range end would silently vanish."""
    plan = []
    for a, b in kept or []:
        if b <= a:
            continue
        inner = [c - a for c in (cut_frames or []) if a < c < b]
        ends = shots.segment_boundaries(inner, b - a, rate, seg_seconds)
        prev = a
        for e in ends:
            end = a + e  # boundary is RELATIVE to the range; the plan is ORIGINAL
            if end > prev:
                plan.append(("encode", prev, end))
                prev = end
        if prev < b:
            plan.append(("encode", prev, b))
    return plan


def plan_copied_frames(plan):
    """PURE. Frames a plan hands through untouched — the same headline number
    pass2.copy_frames_planned reports, so a cut-mode run reports 0 copied honestly
    instead of quietly omitting the number."""
    return sum(b - a for kind, a, b in plan or [] if kind == "copy")