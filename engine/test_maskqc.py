"""Tests for maskqc.py — the gate that reads the shipped pixels back.

The black values asserted here are the ones measured on this machine (drawbox black into
yuv420p10le is exactly Y=64, Cb=Cr=512, and survives libx265 -crf 16 unchanged in the interior),
not values reasoned about from a range formula.
"""

import os
import shutil
import struct
import subprocess
import tempfile
import unittest
from unittest import mock

import masks
import maskqc
import timing
import versions

RATE = "24/1"


def keyframe(frame, box):
    return {"frame": frame, "x": box[0], "y": box[1], "w": box[2], "h": box[3],
            "interpolated": False, "manual": False}


def moment(mid="m1", a=100, b=200, decision="blackout", box=(0.3, 0.3, 0.2, 0.2),
           keys=None, escalate=False, with_track=True):
    m = {"id": mid, "category": "nudity", "label": "FEMALE_BREAST_EXPOSED",
         "start_frame": a, "end_frame": b, "shot_id": 0, "severity": 4,
         "bucket": "review", "decision": decision, "tracks": None}
    if with_track:
        m["tracks"] = {"id": mid, "label": m["label"], "start_frame": a, "end_frame": b,
                       "keyframes": keys if keys is not None else [keyframe(a, box)],
                       "escalated_to_blackout": escalate, "escalation_reason": None}
    return m


def readings_for(probes, masked_value=(64, 512, 512), open_value=(500, 480, 530)):
    """A perfect render: every expected-masked probe black, everything else not."""
    out = {}
    for p in probes:
        if p.get("point") is None:
            continue
        out[maskqc.probe_key(p)] = masked_value if p["expect_masked"] else open_value
    return out


def painted_at(track, frame):
    """What masks.py actually paints for `track` on `frame`, written out here INDEPENDENTLY of
    maskqc so the module is measured against the renderer's behaviour rather than against its own
    idea of it.

    masks.build_filter_chain initialises every drawbox hidden; masks.commands_for emits the show
    command at the track's first keyframe, holds each box until the next one, and emits a hide at
    end_frame. So: nothing before the first keyframe, nothing from end_frame on, and the full
    picture for the whole extent when escalated_to_blackout is set (w=0:h=0 is full size in
    drawbox)."""
    a, b = int(track["start_frame"]), int(track["end_frame"])
    if not (a <= int(frame) < b):
        return None
    if track.get("escalated_to_blackout"):
        return (0.0, 0.0, 1.0, 1.0)
    held = None
    for k in sorted(track.get("keyframes") or [], key=lambda k: int(k["frame"])):
        if int(k["frame"]) > int(frame):
            break
        held = k
    if held is None:
        return None
    return (held["x"], held["y"], held["w"], held["h"])


def rendered_readings(probes, tracks, black=(64, 512, 512), lit=(500, 480, 530)):
    """A PERFECT render: a point reads black exactly when some approved track paints it there.

    Derived from the tracks, never from the plan's own `expect_masked`, so a plan that expects the
    wrong thing shows up as a failure instead of being confirmed by readings built to agree with
    it. `readings_for` above does the latter deliberately, for tests about judging rather than
    planning."""
    out = {}
    for probe in probes:
        if probe.get("point") is None:
            continue
        x, y = probe["point"]
        painted = False
        for t in tracks:
            bx = painted_at(t, probe["frame"])
            if bx and bx[0] <= x <= bx[0] + bx[2] and bx[1] <= y <= bx[1] + bx[3]:
                painted = True
                break
        out[maskqc.probe_key(probe)] = black if painted else lit
    return out


def rasterised_readings(probes, tracks, width, height, active=None, black=(64, 512, 512),
                        lit=(448, 512, 512)):
    """A PERFECT render, RASTERISED: a point reads black exactly when the pixel it SAMPLES falls
    inside the half-open pixel span drawbox fills.

    The arithmetic is spelled out here rather than borrowed from masks.to_pixels or maskqc, so the
    plan is measured against the renderer's behaviour and not against either module's opinion of it:
    a box lands at int(round(ax + x*aw)) and drawbox fills that column through x + max(1,
    round(w*aw)) - 1. PaintedSpanTests confirms every one of those numbers against a lossless ffv1
    encode at 320x240 and 3840x2160.

    `rendered_readings` above is the same fixture in NORMALISED coordinates, which is the right
    fixture for tests about judging and the wrong one for tests about the grid — believing it was
    how a correct 3840x2160 render came to be deleted. `lit` is 448/512/512, which is what a real
    encode of the 0x707070 fixture reads outside a box."""
    aw, ah, ax, ay = active or (width, height, 0, 0)
    out = {}
    for probe in probes:
        if probe.get("point") is None:
            continue
        ppx = max(0, min(int(width) - 1, int(round(ax + probe["point"][0] * aw))))
        ppy = max(0, min(int(height) - 1, int(round(ay + probe["point"][1] * ah))))
        hit = False
        for t in tracks:
            box = painted_at(t, probe["frame"])
            if not box:
                continue
            x0, y0 = int(round(ax + box[0] * aw)), int(round(ay + box[1] * ah))
            w, h = max(1, int(round(box[2] * aw))), max(1, int(round(box[3] * ah)))
            if x0 <= ppx < x0 + w and y0 <= ppy < y0 + h:
                hit = True
                break
        out[maskqc.probe_key(probe)] = black if hit else lit
    return out


class BlackValueTests(unittest.TestCase):
    def test_ten_bit_limited_range_black_is_the_measured_triple(self):
        """64/512/512 is what drawbox writes into yuv420p10le, verified on this machine. A module
        that expected 0 would reject every correctly masked frame."""
        self.assertTrue(maskqc.is_black(64, 512, 512))
        self.assertEqual(maskqc.BLACK[10], (64, 512, 512))

    def test_eight_bit_black_is_sixteen_over_one_twenty_eight(self):
        """Reading the review proxy rather than the master. 16/128/128 measured the same way."""
        self.assertTrue(maskqc.is_black(16, 128, 128, depth=8))
        self.assertFalse(maskqc.is_black(64, 512, 512, depth=8))

    def test_the_tolerance_means_the_same_thing_at_both_depths(self):
        """The tolerance is stated in 10-bit codes. Applying it unscaled to 8-bit samples would
        accept a patch four times further from black on the proxy than on the master."""
        self.assertTrue(maskqc.is_black(64 + 8, 512, 512, tolerance=8))
        self.assertFalse(maskqc.is_black(16 + 8, 128, 128, tolerance=8, depth=8))
        self.assertTrue(maskqc.is_black(16 + 2, 128, 128, tolerance=8, depth=8))

    def test_black_luma_with_coloured_chroma_is_not_black(self):
        """A Y of 64 with chroma off black is a saturated dark colour — which is what a mask painted
        in the wrong colour space looks like, the Profile 5 hazard CLAUDE.md refuses sources over."""
        self.assertFalse(maskqc.is_black(64, 900, 512))
        self.assertFalse(maskqc.is_black(64, 512, 120))

    def test_a_dark_but_lit_patch_is_not_black(self):
        """The tolerance must not be wide enough to accept shadow detail, or the gate passes a mask
        that was never painted over a night scene."""
        self.assertFalse(maskqc.is_black(96, 512, 512))

    def test_a_missing_component_or_unknown_depth_is_never_black(self):
        """An absent reading must not fall through to a pass."""
        self.assertFalse(maskqc.is_black(None, 512, 512))
        self.assertFalse(maskqc.is_black(64, 512, 512, depth=12))


class HeldBoxTests(unittest.TestCase):
    """box_at_frame must match what masks.py paints, not what tracks.py's docstring suggests."""

    KEYS = [keyframe(10, (0.1, 0.1, 0.2, 0.2)), keyframe(20, (0.5, 0.5, 0.2, 0.2))]

    def test_the_box_is_held_from_the_last_keyframe_and_never_interpolated(self):
        """drawbox rejects `n` in expressions, so masks.commands_for steps at each keyframe. A probe
        point computed from an interpolated box would sit outside the painted rectangle wherever the
        subject moves fastest, and the gate would report its own arithmetic as a bleed."""
        self.assertEqual(maskqc.box_at_frame(self.KEYS, 15), (0.1, 0.1, 0.2, 0.2))
        self.assertEqual(maskqc.box_at_frame(self.KEYS, 19), (0.1, 0.1, 0.2, 0.2))
        self.assertEqual(maskqc.box_at_frame(self.KEYS, 20), (0.5, 0.5, 0.2, 0.2))

    def test_before_the_first_keyframe_there_is_no_box(self):
        """Returning the first box early would claim a mask exists on a frame the renderer has not
        painted yet — the exact error this gate exists to catch, committed by the gate."""
        self.assertIsNone(maskqc.box_at_frame(self.KEYS, 9))

    def test_keyframes_out_of_order_are_still_read_in_frame_order(self):
        self.assertEqual(maskqc.box_at_frame(list(reversed(self.KEYS)), 25),
                         (0.5, 0.5, 0.2, 0.2))


class ProbePointTests(unittest.TestCase):
    BOX = (0.2, 0.4, 0.4, 0.2)

    def test_every_interior_point_is_inside_the_box(self):
        x, y, w, h = self.BOX
        for role, (px, py) in maskqc.interior_points(self.BOX):
            self.assertTrue(x < px < x + w, "%s escaped in x" % role)
            self.assertTrue(y < py < y + h, "%s escaped in y" % role)

    def test_an_inset_catches_a_mask_that_covers_only_the_centre(self):
        """A box scaled against the frame instead of the active area is half the right size and
        covers the centre perfectly. One centre probe cannot tell that from a correct mask — and an
        inset at 0.25 of the box sits exactly on the half-sized mask's edge, which is how this test
        moved the constant to 0.3."""
        x, y, w, h = self.BOX
        half = (x + w * 0.25, y + h * 0.25, w * 0.5, h * 0.5)
        outside = [role for role, (px, py) in maskqc.interior_points(self.BOX)
                   if not (half[0] <= px <= half[0] + half[2]
                           and half[1] <= py <= half[1] + half[3])]
        self.assertEqual(len(outside), len(maskqc.INSETS),
                         "every inset should fall outside a half-sized mask")

    def test_an_inset_stays_well_inside_the_approved_box(self):
        """The counter-pressure: the painted box steps between keyframes by up to
        tracks.KEYFRAME_TOLERANCE, so a probe near the edge would report the step as a miss."""
        x, y, w, h = self.BOX
        for role, (px, py) in maskqc.interior_points(self.BOX):
            self.assertGreaterEqual(min(px - x, x + w - px), 0.15 * w, role)
            self.assertGreaterEqual(min(py - y, y + h - py), 0.15 * h, role)

    def test_control_points_are_outside_the_box(self):
        x, y, w, h = self.BOX
        pts = maskqc.control_points(self.BOX)
        self.assertTrue(pts)
        for role, (px, py) in pts:
            inside = x <= px <= x + w and y <= py <= y + h
            self.assertFalse(inside, "%s is inside the mask and can never fail" % role)

    def test_a_control_point_that_would_leave_the_picture_is_dropped_not_clamped(self):
        """Clamping would slide it back inside the mask, producing a control that always passes —
        which is how a whole-frame blackout would sneak through the anti-blackout check."""
        pts = dict(maskqc.control_points((0.0, 0.0, 0.5, 0.5)))
        self.assertNotIn("control_left", pts)
        self.assertNotIn("control_top", pts)
        self.assertIn("control_right", pts)

    def test_a_box_filling_the_picture_has_no_controls_at_all(self):
        self.assertEqual(maskqc.control_points((0.0, 0.0, 1.0, 1.0)), [])


class PlanFrameTests(unittest.TestCase):
    def frames(self, probes, when=None):
        return sorted({p["frame"] for p in probes if when is None or p["when"] == when})

    def test_both_ends_of_the_moment_are_always_probed(self):
        """A one-frame boundary error is the defect this gate exists to catch, and five random
        frames out of a 300-frame moment include an end about 3% of the time."""
        p = maskqc.sample_plan([moment(a=100, b=200)], 5, RATE)
        self.assertIn(100, self.frames(p, "first"))
        self.assertIn(199, self.frames(p, "last"))

    def test_the_frames_just_outside_the_moment_are_probed_and_expect_no_mask(self):
        """Frame 737: a blackout that began one frame early passed every count-based gate in the
        repo. Only a pixel read at frame start-1 sees it."""
        p = maskqc.sample_plan([moment(a=100, b=200)], 5, RATE)
        before = [r for r in p if r["when"] == "before_start"]
        after = [r for r in p if r["when"] == "after_end"]
        self.assertEqual([r["frame"] for r in before], [99])
        self.assertEqual([r["frame"] for r in after], [200])
        self.assertFalse(any(r["expect_masked"] for r in before + after))

    def test_five_masked_frames_are_probed_by_default(self):
        p = maskqc.sample_plan([moment(a=100, b=200)], 5, RATE)
        masked = sorted({r["frame"] for r in p if r["when"] in ("first", "last", "interior")})
        self.assertEqual(len(masked), 5)

    def test_a_moment_too_short_for_five_frames_probes_what_it_has(self):
        """A two-frame moment must not produce duplicate or out-of-range probes."""
        p = maskqc.sample_plan([moment(a=10, b=12)], 5, RATE)
        masked = sorted({r["frame"] for r in p if r["when"] in ("first", "last", "interior")})
        self.assertEqual(masked, [10, 11])

    def test_the_interior_sample_is_random_but_reproducible(self):
        """When the gate fails the next question is 'show me that frame'. An unseeded random makes
        that unanswerable the moment the process exits."""
        a = self.frames(maskqc.sample_plan([moment()], 5, RATE), "interior")
        b = self.frames(maskqc.sample_plan([moment()], 5, RATE), "interior")
        self.assertEqual(a, b)
        self.assertTrue(a)

    def test_two_different_moments_do_not_get_the_same_interior_frames(self):
        """A seed taken from the span alone would probe the same offsets in every moment, so a
        systematic per-frame-position error would be invisible."""
        a = self.frames(maskqc.sample_plan([moment(mid="m1")], 5, RATE), "interior")
        b = self.frames(maskqc.sample_plan([moment(mid="m2")], 5, RATE), "interior")
        self.assertNotEqual(a, b)

    def test_the_after_end_probe_is_omitted_at_the_end_of_the_film(self):
        """There is no frame after the last one, and a probe with no reading fails the gate — which
        would reject every film whose last shot is masked."""
        p = maskqc.sample_plan([moment(a=100, b=200)], 5, RATE, total_frames=200)
        self.assertEqual([r for r in p if r["when"] == "after_end"], [])

    def test_the_before_start_probe_is_omitted_at_frame_zero(self):
        p = maskqc.sample_plan([moment(a=0, b=50)], 5, RATE)
        self.assertEqual([r for r in p if r["when"] == "before_start"], [])

    def test_a_moment_with_no_mask_decision_is_not_probed(self):
        """A mute is the audio gate's business; skip and doesnt_count paint nothing."""
        for decision in ("pending", "skip", "mute", "doesnt_count"):
            self.assertEqual(maskqc.sample_plan([moment(decision=decision)], 5, RATE), [],
                             "%s should not be probed" % decision)

    def test_an_approved_mask_with_no_track_produces_a_probe_that_cannot_pass(self):
        """Skipping it would let an approved region with no geometry ship unverified. The row has no
        point, so it fails through the ordinary no-reading rule."""
        p = maskqc.sample_plan([moment(with_track=False)], 5, RATE)
        self.assertEqual(len(p), 1)
        self.assertIsNone(p[0]["point"])
        verdict = maskqc.judge(p, {})
        self.assertFalse(verdict["ok"])
        self.assertIn("no track geometry", verdict["failures"][0])

    def test_a_moment_whose_keyframes_miss_its_own_span_cannot_drop_out_of_the_plan(self):
        """Every frame resolves to no box, so the moment would contribute zero probes and disappear
        — a masked region silently unverified, which is the shape of hole this module exists to
        close. It now reports one row per unpainted frame: the old assertion of exactly ONE row was
        satisfied by a whole-moment fallback that fired only when EVERY frame resolved to nothing,
        and that is precisely how the partial case (frames 24-29 of a track whose first keyframe is
        at 30) slipped through as a pass."""
        m = moment(mid="m9", a=100, b=200, keys=[keyframe(900, (0.3, 0.3, 0.2, 0.2))])
        p = maskqc.sample_plan([m], 5, RATE)
        unprobeable = [r for r in p if r["point"] is None]
        self.assertEqual(len(unprobeable), 5)
        self.assertIn(100, [r["frame"] for r in unprobeable])
        self.assertFalse(maskqc.judge(p, {})["ok"])

    def test_a_blackout_probes_the_whole_picture_and_expects_its_controls_black_too(self):
        """masks.commands_for paints w=0:h=0 for an escalated track, which means FULL width and
        height in drawbox. Probing the track rectangle instead would test the wrong region."""
        p = maskqc.sample_plan([moment(escalate=True)], 5, RATE)
        self.assertTrue(p)
        self.assertTrue(all(r["box"] == (0.0, 0.0, 1.0, 1.0) for r in p if r["box"]))
        masked = [r for r in p if r["when"] in ("first", "last", "interior")]
        self.assertTrue(all(r["expect_masked"] for r in masked))

    def test_every_row_carries_the_seek_timestamp_for_its_own_frame(self):
        """The row has to be reproducible by hand, and the timestamp is the repo's one decode-seek
        rounding rule rather than frame/fps."""
        p = maskqc.sample_plan([moment(a=100, b=200)], 5, RATE)
        for r in p:
            self.assertEqual(r["seconds"], timing.seek_seconds(r["frame"], RATE))

    def test_a_row_has_no_timestamp_when_the_rate_is_unusable(self):
        """A film whose rate cannot be parsed must not be read at frame 0 instead — that answers a
        question nobody asked. No timestamp means no reading, which fails the gate."""
        p = maskqc.sample_plan([moment(a=100, b=200)], 5, None)
        self.assertTrue(all(r["seconds"] is None for r in p))
        self.assertFalse(maskqc.judge(p, {})["ok"])

    def test_probe_keys_are_unique(self):
        p = maskqc.sample_plan([moment(mid="m1"), moment(mid="m2", a=300, b=400)], 5, RATE)
        keys = [maskqc.probe_key(r) for r in p]
        self.assertEqual(len(keys), len(set(keys)))


class ChooseMomentsTests(unittest.TestCase):
    def test_it_spreads_across_the_film_rather_than_taking_the_first_few(self):
        """The sendcmd rebasing that produced frame 737 is a per-segment error, and the first
        segment starts at frame 0 where the rebasing is trivially correct. Probing the head of the
        list is the one strategy guaranteed to miss it."""
        ms = [moment(mid="m%d" % i, a=i * 1000, b=i * 1000 + 100) for i in range(20)]
        got = [m["id"] for m in maskqc.choose_moments(ms, 4)]
        self.assertEqual(got[0], "m0")
        self.assertEqual(got[-1], "m19")
        self.assertEqual(len(got), 4)

    def test_unmasked_moments_are_never_chosen(self):
        ms = [moment(mid="a", decision="skip"), moment(mid="b", a=500, b=600)]
        self.assertEqual([m["id"] for m in maskqc.choose_moments(ms, 8)], ["b"])

    def test_under_the_limit_everything_is_kept(self):
        ms = [moment(mid="m%d" % i, a=i * 100, b=i * 100 + 50) for i in range(3)]
        self.assertEqual(len(maskqc.choose_moments(ms, 8)), 3)


class JudgeTests(unittest.TestCase):
    def setUp(self):
        self.probes = maskqc.sample_plan([moment(mid="m7", a=100, b=200)], 5, RATE)

    def test_a_correct_render_passes(self):
        r = maskqc.judge(self.probes, readings_for(self.probes))
        self.assertTrue(r["ok"], r["verdict"])
        self.assertEqual(r["read"], r["probes"])

    def test_a_probe_with_no_reading_fails_rather_than_being_skipped(self):
        """An unreadable frame is a fact about the shipped file. 'We could not check' shipping as
        'checked' is the whole class of bug this module closes."""
        readings = readings_for(self.probes)
        dropped = maskqc.probe_key(self.probes[0])
        del readings[dropped]
        r = maskqc.judge(self.probes, readings)
        self.assertFalse(r["ok"])
        self.assertIn("no reading", r["failures"][0])

    def test_an_uncovered_region_names_the_moment_the_frame_and_the_measurement(self):
        """The failure text has to be actionable on its own, in the style of the RPU gate: which
        moment, which frame, what was measured."""
        readings = readings_for(self.probes)
        target = [p for p in self.probes if p["expect_masked"] and p["when"] == "last"][0]
        readings[maskqc.probe_key(target)] = (700, 500, 520)
        r = maskqc.judge(self.probes, readings)
        self.assertFalse(r["ok"])
        msg = r["moments"]["m7"]["failures"][0]
        self.assertIn("moment m7", msg)
        self.assertIn("frame 199", msg)
        self.assertIn("Y=700", msg)
        self.assertIn("shipped nothing", msg)

    def test_a_mask_one_frame_early_fails_on_the_before_start_probe(self):
        """Frame 737 exactly: the mask is painted on the frame before the moment begins and every
        count-based gate agrees the file is correct."""
        readings = readings_for(self.probes)
        before = [p for p in self.probes if p["when"] == "before_start"][0]
        readings[maskqc.probe_key(before)] = (64, 512, 512)
        r = maskqc.judge(self.probes, readings)
        self.assertFalse(r["ok"])
        self.assertIn("frame 99", r["failures"][0])
        self.assertIn("black where nothing was approved", r["failures"][0])

    def test_a_whole_frame_blackout_is_diagnosed_rather_than_passing(self):
        """The naive version of this gate asks only 'is the approved region black', which a film
        that is one long black frame satisfies perfectly."""
        readings = {maskqc.probe_key(p): (64, 512, 512) for p in self.probes
                    if p["point"] is not None}
        r = maskqc.judge(self.probes, readings)
        self.assertFalse(r["ok"])
        self.assertTrue(r["whole_frame_blackout"])
        self.assertIn("covered the whole picture", r["failures"][0])

    def test_an_empty_plan_is_a_failure_not_a_pass(self):
        """Zero probes is the shape a planner bug takes, and an empty loop passes every assertion
        inside it."""
        r = maskqc.judge([], {})
        self.assertFalse(r["ok"])
        self.assertIn("nothing was verified", r["verdict"])

    def test_one_failed_moment_does_not_condemn_the_others(self):
        """The per-moment verdict is what routes a film to review, so it has to be specific."""
        probes = maskqc.sample_plan([moment(mid="good", a=100, b=200),
                                     moment(mid="bad", a=300, b=400)], 5, RATE)
        readings = readings_for(probes)
        target = [p for p in probes if p["moment"] == "bad" and p["expect_masked"]][0]
        readings[maskqc.probe_key(target)] = (800, 500, 500)
        r = maskqc.judge(probes, readings)
        self.assertFalse(r["ok"])
        self.assertTrue(r["moments"]["good"]["ok"])
        self.assertFalse(r["moments"]["bad"]["ok"])

    def test_the_verdict_counts_probes_and_moments_when_it_passes(self):
        r = maskqc.judge(self.probes, readings_for(self.probes))
        self.assertIn("%d probe(s)" % r["probes"], r["verdict"])
        self.assertIn("nothing outside it", r["verdict"])


class SourceWitnessTests(unittest.TestCase):
    """A point outside a scene that reads black: the source says whether the film is dark there
    (2026-12-27, Drive: frames 90407 and 94003 are black at the centre in the film itself, and a
    correct edition was refused for them)."""

    def setUp(self):
        self.probes = maskqc.sample_plan([moment(mid="m7", a=100, b=200, box=(0.0, 0.0, 1.0, 1.0),
                                                 escalate=True)], 5, RATE, total_frames=300)
        self.outside = [p for p in self.probes if not p.get("expect_masked")]
        self.assertTrue(self.outside, "the plan reads the frame before and the frame after")
        self.before = [p for p in self.outside if p.get("when") == "before_start"][0]

    def readings(self, dark=()):
        r = readings_for(self.probes)
        for p, value in dark:
            r[maskqc.probe_key(p)] = value
        return r

    # -- same_as_source ------------------------------------------------------------------------

    def test_drives_own_frame_is_the_films_picture(self):
        self.assertTrue(maskqc.same_as_source((72, 511, 512), (72, 511, 511)))

    def test_a_painted_frame_over_a_dark_one_is_still_told_apart(self):
        """The black screen is exactly 64/512/512. Over a source that reads Y=72 it is 8 away."""
        self.assertFalse(maskqc.same_as_source((64, 512, 512), (72, 511, 511)))

    def test_a_source_one_code_past_black_is_still_the_films_own_picture(self):
        """Live-caught 2026-12-27 on the Ally, Drive frame 90418 (the frame before a scene):
        the film reads Y=73 there, one code past what counts as black (64 + 8), and the
        re-encoded edition reads Y=72, one code inside it. So the edition was "black", the
        source "not black", and an edition showing the film to within one code was refused
        at the end of its render as a black screen that had spilled a frame."""
        self.assertTrue(maskqc.same_as_source((72, 512, 512), (73, 512, 512)))
        self.assertTrue(maskqc.same_as_source((70, 512, 512), (74, 511, 513)))

    def test_a_painted_frame_is_excused_only_where_the_film_is_as_black_as_it_is(self):
        """The black screen is exactly 64/512/512. Whatever the source reads, a painted frame
        passes for the film's own only within SOURCE_MATCH of it, where no eye can tell."""
        for y in range(40, 200):
            self.assertEqual(maskqc.same_as_source((64, 512, 512), (y, 512, 512)),
                             abs(y - 64) <= maskqc.SOURCE_MATCH, y)

    def test_a_lit_frame_that_matches_itself_is_not_called_the_films_darkness(self):
        """Total: asked about a reading that is not dark at all, the answer is no."""
        self.assertFalse(maskqc.same_as_source((300, 512, 512), (300, 512, 512)))
        self.assertFalse(maskqc.same_as_source((77, 512, 512), (77, 512, 512)))

    def test_a_source_that_is_not_black_excuses_nothing(self):
        self.assertFalse(maskqc.same_as_source((64, 512, 512), (500, 480, 530)))
        self.assertFalse(maskqc.same_as_source((66, 512, 512), (66, 512, 600)), "dark but coloured")

    def test_no_reading_on_either_side_excuses_nothing(self):
        self.assertFalse(maskqc.same_as_source(None, (64, 512, 512)))
        self.assertFalse(maskqc.same_as_source((64, 512, 512), None))
        self.assertFalse(maskqc.same_as_source((64, 512, 512), ("x", 512, 512)))

    # -- which rows are asked ------------------------------------------------------------------

    def test_only_a_black_point_outside_a_scene_is_asked_about(self):
        self.assertEqual(maskqc.wants_source(self.probes, self.readings()), [])
        dark = self.readings([(self.before, (72, 511, 512))])
        self.assertEqual(maskqc.wants_source(self.probes, dark), [self.before])

    def test_a_point_inside_a_scene_is_never_excused_by_the_source(self):
        """Inside, black is what is expected; a source black there settles nothing."""
        r = self.readings()
        marked = maskqc.with_source(self.probes, r, {maskqc.probe_key(p): (64, 512, 512)
                                                    for p in self.probes})
        self.assertFalse([p for p in marked if p.get("dark_in_source")])

    # -- judge ---------------------------------------------------------------------------------

    def test_without_the_source_a_black_point_outside_still_fails(self):
        r = maskqc.judge(self.probes, self.readings([(self.before, (72, 511, 512))]))
        self.assertFalse(r["ok"])
        self.assertIn("look at the frame", r["failures"][0])

    def test_the_films_own_darkness_is_counted_and_not_failed(self):
        r = self.readings([(self.before, (72, 511, 512))])
        marked = maskqc.with_source(self.probes, r, {maskqc.probe_key(self.before): (72, 511, 511)})
        v = maskqc.judge(marked, r)
        self.assertTrue(v["ok"], v["verdict"])
        self.assertEqual(v["dark_in_source"], 1)
        self.assertIn("the film itself is black there", v["verdict"])

    def test_a_dark_frame_on_the_line_passes_the_gate(self):
        """The same Drive frame through the whole judgement: edition 72, source 73."""
        r = self.readings([(self.before, (72, 512, 512))])
        marked = maskqc.with_source(self.probes, r, {maskqc.probe_key(self.before): (73, 512, 512)})
        v = maskqc.judge(marked, r)
        self.assertTrue(v["ok"], v["verdict"])
        self.assertEqual(v["dark_in_source"], 1)

    def test_a_painted_frame_over_that_dark_frame_still_fails(self):
        r = self.readings([(self.before, (64, 512, 512))])
        marked = maskqc.with_source(self.probes, r, {maskqc.probe_key(self.before): (73, 512, 512)})
        v = maskqc.judge(marked, r)
        self.assertFalse(v["ok"])
        self.assertIn("outside its scene", v["failures"][0])

    # -- the whole frame settles what one pixel cannot -----------------------------------------

    LIT = bytes(bytearray([36, 40, 20, 90, 12, 60, 33, 8] * 32))          # a dark shot, lit
    BLACK = bytes(bytearray([0] * 256))

    def grain(self, frame, by=1):
        """The same picture after a re-encode: every sample a code off."""
        return bytes(bytearray(min(255, v + by) for v in bytearray(frame)))

    def drive_94590(self):
        """Live-caught 2026-12-28 on the Ally, Drive at G: the frame before a scene reads
        Y=70 at the centre in the edition and Y=79 in the source. One pixel of a dark,
        grainy frame, nine codes apart after the re-encode; the frame is the film's own
        (0.19 from the source's, 2.0 from either neighbour, measured)."""
        r = self.readings([(self.before, (70, 511, 512))])
        marked = maskqc.with_source(self.probes, r,
                                    {maskqc.probe_key(self.before): (79, 513, 510)})
        return r, marked

    def test_one_pixel_nine_codes_from_its_source_is_not_settled_by_the_pixel(self):
        r, marked = self.drive_94590()
        self.assertFalse(maskqc.judge(marked, r)["ok"])
        self.assertEqual(maskqc.wants_picture(marked),
                         [p for p in marked if maskqc.probe_key(p) == maskqc.probe_key(self.before)])

    def test_the_films_own_frame_is_counted_and_not_failed(self):
        r, marked = self.drive_94590()
        frame = int(self.before["frame"])
        shown = maskqc.with_picture(marked, {frame: (self.grain(self.LIT), self.LIT)})
        v = maskqc.judge(shown, r)
        self.assertTrue(v["ok"], v["verdict"])
        self.assertEqual(v["film_frames"], 1)
        self.assertEqual(v["dark_in_source"], 0)
        self.assertIn("the film's own frame", v["verdict"])

    def test_a_black_frame_over_a_lit_one_still_fails(self):
        r, marked = self.drive_94590()
        frame = int(self.before["frame"])
        v = maskqc.judge(maskqc.with_picture(marked, {frame: (self.BLACK, self.LIT)}), r)
        self.assertFalse(v["ok"])
        self.assertIn("outside its scene", v["failures"][0])

    def test_another_picture_or_no_picture_settles_nothing(self):
        r, marked = self.drive_94590()
        frame = int(self.before["frame"])
        other = bytes(bytearray(reversed(bytearray(self.LIT))))
        for pictures in ({frame: (other, self.LIT)}, {frame: (None, self.LIT)},
                         {frame: (self.LIT, None)}, {frame: (self.LIT[:100], self.LIT)}, {}, None):
            self.assertFalse(maskqc.judge(maskqc.with_picture(marked, pictures), r)["ok"])

    def test_same_picture_is_the_edge_gates_own_measure(self):
        self.assertTrue(maskqc.same_picture(self.LIT, self.LIT))
        self.assertTrue(maskqc.same_picture(self.grain(self.LIT), self.LIT))
        self.assertFalse(maskqc.same_picture(self.grain(self.LIT, 3), self.LIT))
        self.assertFalse(maskqc.same_picture(self.BLACK, self.LIT))
        # a frame that is black in the film cannot be told from a painted one, by this or by eye
        self.assertTrue(maskqc.same_picture(self.BLACK, self.BLACK))

    def test_only_a_row_the_source_was_read_for_and_did_not_settle_is_asked_about(self):
        r = self.readings([(self.before, (72, 511, 512))])
        settled = maskqc.with_source(self.probes, r, {maskqc.probe_key(self.before): (72, 511, 511)})
        self.assertEqual(maskqc.wants_picture(settled), [])
        unread = maskqc.with_source(self.probes, r, {})
        self.assertEqual(maskqc.wants_picture(unread), [],
                         "a source that could not be read settles nothing, as before")
        self.assertEqual(maskqc.wants_picture(self.probes), [])

    def test_the_pictures_are_read_once_a_frame_from_both_files(self):
        r, marked = self.drive_94590()
        frame = int(self.before["frame"])
        asked = []

        def read(path, n, count, rate, ffmpeg, timeout):
            asked.append((path, n, count))
            return [self.LIT] if path == "source.mkv" else [self.grain(self.LIT)]

        rows = maskqc.wants_picture(marked)
        got = maskqc.read_pictures("edition.mkv", "source.mkv", rows + rows, RATE, read=read)
        self.assertEqual(sorted(asked), [("edition.mkv", frame, 1), ("source.mkv", frame, 1)])
        self.assertEqual(got, {frame: (self.grain(self.LIT), self.LIT)})
        # a decode that gave nothing gives no picture, and nothing is settled by it
        got = maskqc.read_pictures("edition.mkv", "source.mkv", rows, RATE,
                                   read=lambda *a: [])
        self.assertEqual(got, {frame: (None, None)})

    def test_a_black_screen_one_frame_long_over_a_lit_frame_fails_and_says_what_the_source_reads(self):
        r = self.readings([(self.before, (64, 512, 512))])
        marked = maskqc.with_source(self.probes, r, {maskqc.probe_key(self.before): (500, 480, 530)})
        v = maskqc.judge(marked, r)
        self.assertFalse(v["ok"])
        self.assertIn("the source reads Y=500 Cb=480 Cr=530 there", v["failures"][0])
        self.assertIn("outside its scene", v["failures"][0])

    def test_a_source_that_could_not_be_read_settles_nothing(self):
        r = self.readings([(self.before, (72, 511, 512))])
        v = maskqc.judge(maskqc.with_source(self.probes, r, {}), r)
        self.assertFalse(v["ok"])
        self.assertIn("the source could not be read", v["failures"][0])

    # -- check() -------------------------------------------------------------------------------

    def _check(self, edition_dark, source_value, **kw):
        m = moment(mid="m7", a=100, b=200, box=(0.0, 0.0, 1.0, 1.0), escalate=True)
        sm = {"fingerprint": "fp", "source_name": "x.mkv", "shots": [], "moments": [m],
              "media": {"width": 320, "height": 240, "rate": RATE, "active_area": None,
                        "total_frames": 300}}
        asked = []

        def fake(path, probes, *a, **k):
            asked.append((path, len(probes)))
            if path == "/src.mkv":
                return {maskqc.probe_key(p): source_value for p in probes}
            out = readings_for(probes)
            for p in probes:
                if p.get("when") == "before_start":
                    out[maskqc.probe_key(p)] = edition_dark
            return out
        real, maskqc.read_probes = maskqc.read_probes, fake
        try:
            ok, report = maskqc.check("/edition.mkv", sm, **kw)
        finally:
            maskqc.read_probes = real
        return ok, report, asked

    def test_the_gate_asks_the_source_only_about_the_points_in_doubt(self):
        ok, report, asked = self._check((72, 511, 512), (72, 511, 511), source="/src.mkv")
        self.assertTrue(ok, report["verdict"])
        self.assertEqual(asked[1], ("/src.mkv", report["source_asked"]))
        self.assertLess(asked[1][1], asked[0][1], "a handful of points, not the whole plan")

    def test_a_render_with_nothing_in_doubt_never_opens_the_source(self):
        ok, report, asked = self._check((500, 480, 530), (0, 0, 0), source="/src.mkv")
        self.assertTrue(ok, report["verdict"])
        self.assertEqual([a[0] for a in asked], ["/edition.mkv"])

    def test_handed_no_source_the_gate_is_what_it_was(self):
        ok, report, asked = self._check((72, 511, 512), (72, 511, 511))
        self.assertFalse(ok)
        self.assertEqual([a[0] for a in asked], ["/edition.mkv"])


class BleedCheckTests(unittest.TestCase):
    """A black screen is held to the scene it was approved for, not to a camera shot
    (2026-12-27: a black screen is a whole VidAngel scene, and a scene runs across cuts)."""

    def scene(self, a, b, mid="t1", decision="blackout"):
        return {"id": mid, "start_frame": a, "end_frame": b, "decision": decision}

    def track(self, a, b, keys=None, mid="t1"):
        return {"id": mid, "start_frame": a, "end_frame": b, "keyframes": keys or [],
                "escalated_to_blackout": True}

    def test_a_black_screen_over_its_whole_scene_passes(self):
        ok, problems = maskqc.bleed_check([self.track(100, 200)], [self.scene(100, 200)])
        self.assertTrue(ok, problems)

    def test_a_scene_that_runs_across_cuts_passes(self):
        """INCIDENT 2026-12-27, Drive (2011): m0005 is 168 frames over three shots, [30501,
        30586) being the first. Held to that shot, the finished edition was refused, and so
        would every film have been: all 23 of its scenes cross a cut."""
        ok, problems = maskqc.bleed_check([self.track(30563, 30731, mid="m0005")],
                                          [self.scene(30563, 30731, mid="m0005")])
        self.assertTrue(ok, problems)

    def test_one_frame_past_either_end_of_the_scene_is_enough_to_fail(self):
        ok, problems = maskqc.bleed_check([self.track(100, 201)], [self.scene(100, 200)])
        self.assertFalse(ok)
        self.assertIn("last masked frame at frame 200", problems[0])
        self.assertIn("[100, 200)", problems[0])
        ok, problems = maskqc.bleed_check([self.track(99, 200)], [self.scene(100, 200)])
        self.assertFalse(ok)
        self.assertIn("start at frame 99", problems[0])

    def test_a_keyframe_outside_the_scene_is_reported(self):
        keys = [keyframe(150, (0.1, 0.1, 0.2, 0.2)), keyframe(205, (0.1, 0.1, 0.2, 0.2))]
        ok, problems = maskqc.bleed_check([self.track(150, 200, keys)], [self.scene(100, 200)])
        self.assertFalse(ok)
        self.assertIn("keyframe at frame 205", problems[0])

    def test_a_track_for_no_approved_scene_is_reported_not_skipped(self):
        """Returning ok for a track it could not place would make a wrong id the safest way to
        pass the gate."""
        for scenes in ([], [self.scene(100, 200, mid="other")],
                       [self.scene(100, 200, decision="mute")],
                       [self.scene(100, 200, decision="doesnt_count")],
                       [self.scene(None, 200)]):
            ok, problems = maskqc.bleed_check([self.track(100, 200)], scenes)
            self.assertFalse(ok, scenes)
            self.assertIn("no scene that was approved", problems[0])

    def test_each_track_is_held_to_its_own_scene(self):
        scenes = [self.scene(100, 200, mid="a"), self.scene(500, 900, mid="b")]
        ok, problems = maskqc.bleed_check([self.track(100, 200, mid="a"),
                                           self.track(500, 900, mid="b")], scenes)
        self.assertTrue(ok, problems)
        ok, problems = maskqc.bleed_check([self.track(500, 900, mid="a")], scenes)
        self.assertFalse(ok)

    def test_no_tracks_passes(self):
        self.assertEqual(maskqc.bleed_check([], [self.scene(100, 200)]), (True, []))


class BufferTests(unittest.TestCase):
    """sample_points indexes planar YUV by hand, so the plane arithmetic is asserted directly."""

    def ten_bit(self, width, height, ys, us, vs):
        return (struct.pack("<%dH" % len(ys), *ys) + struct.pack("<%dH" % len(us), *us)
                + struct.pack("<%dH" % len(vs), *vs))

    def test_it_reads_the_luma_sample_at_the_point(self):
        raw = self.ten_bit(4, 2, list(range(8)), [100, 200], [300, 400])
        got = maskqc.sample_points(raw, 4, 2, [(0, 0), (3, 1)])
        self.assertEqual(got[0][0], 0)
        self.assertEqual(got[1][0], 7)

    def test_chroma_is_subsampled_by_two_in_both_directions(self):
        """Indexing chroma with the luma offset reads the wrong sample everywhere except (0,0), and
        the error is a plausible colour rather than an exception."""
        raw = self.ten_bit(4, 2, list(range(8)), [100, 200], [300, 400])
        got = maskqc.sample_points(raw, 4, 2, [(1, 1), (2, 0)])
        self.assertEqual(got[0][1:], (100, 300))
        self.assertEqual(got[1][1:], (200, 400))

    def test_eight_bit_buffers_read_one_byte_per_sample(self):
        raw = bytes(list(range(8))) + bytes([100, 200]) + bytes([30, 40])
        got = maskqc.sample_points(raw, 4, 2, [(3, 1)], depth=8)
        self.assertEqual(got[0], (7, 200, 40))

    def test_a_short_buffer_is_no_reading_rather_than_a_black_one(self):
        """A truncated rawvideo pipe is the normal symptom of a half-failed decode, and reading out
        of the tail of a short buffer would report a pass."""
        raw = self.ten_bit(4, 2, list(range(8)), [100, 200], [300, 400])[:-4]
        self.assertIsNone(maskqc.sample_points(raw, 4, 2, [(0, 0)]))
        self.assertIsNone(maskqc.sample_points(None, 4, 2, [(0, 0)]))

    def test_odd_dimensions_still_account_for_every_plane(self):
        """A 3x3 frame has 2x2 chroma planes; sizing them by w//2 would make the buffer length check
        reject a complete frame."""
        raw = self.ten_bit(3, 3, list(range(9)), [1, 2, 3, 4], [5, 6, 7, 8])
        self.assertIsNotNone(maskqc.sample_points(raw, 3, 3, [(2, 2)]))


class PixelGeometryTests(unittest.TestCase):
    def test_a_point_maps_through_the_active_area(self):
        """A point normalised to the picture lands in the letterbox bar if the offset is dropped,
        and a probe in the bar reads black whatever the mask did.

        INCIDENT (defect, 2026-09-23): this test used to assert only (0.5, 0.5), where the correct
        280 + 0.5*1600 and the offset-dropped 0.5*2160 are both 1080 — so the whole body could be
        replaced by `point[1] * height` and the suite stayed green, on exactly the bug the docstring
        calls load-bearing. These two points distinguish the two formulas."""
        self.assertEqual(maskqc.point_to_pixels((0.5, 0.5), (3840, 1600, 0, 280), 3840, 2160),
                         (1920, 1080))
        self.assertEqual(maskqc.point_to_pixels((0.5, 0.2), (3840, 1600, 0, 280), 3840, 2160),
                         (1920, 600))
        self.assertEqual(maskqc.point_to_pixels((0.5, 0.0), (3840, 1600, 0, 280), 3840, 2160),
                         (1920, 280))

    def test_a_point_is_clamped_inside_the_frame(self):
        self.assertEqual(maskqc.point_to_pixels((1.0, 1.0), (3840, 2160, 0, 0), 3840, 2160),
                         (3839, 2159))


class CommandTests(unittest.TestCase):
    def test_frame_zero_gets_no_seek_at_all(self):
        """timing.seek_seconds returns None for frame 0, and Visionary's double-count bug lives in
        adding an -ss anyway."""
        cmd = maskqc.build_frame_read_command("/ff", "/a.mkv", None)
        self.assertNotIn("-ss", cmd)

    def test_the_seek_precedes_the_input(self):
        """An output-side -ss decodes from the start of the file, which on a 115-minute film is the
        difference between one frame and all of them."""
        cmd = maskqc.build_frame_read_command("/ff", "/a.mkv", 12.5)
        self.assertLess(cmd.index("-ss"), cmd.index("-i"))
        self.assertEqual(cmd[cmd.index("-ss") + 1], "12.500000")

    def test_it_asks_for_exactly_one_frame_of_planar_raw_video(self):
        cmd = maskqc.build_frame_read_command("/ff", "/a.mkv", 1.0)
        self.assertEqual(cmd[cmd.index("-frames:v") + 1], "1")
        self.assertEqual(cmd[cmd.index("-f") + 1], "rawvideo")
        self.assertEqual(cmd[cmd.index("-pix_fmt") + 1], "yuv420p10le")
        self.assertEqual(cmd[-1], "-")

    def test_eight_bit_reads_ask_for_eight_bit_pixels(self):
        cmd = maskqc.build_frame_read_command("/ff", "/a.mkv", 1.0, depth=8)
        self.assertEqual(cmd[cmd.index("-pix_fmt") + 1], "yuv420p")

    def test_no_hardware_decode_path(self):
        """The point is to read the sample values the file contains; a hardware path returning a
        converted surface would be reading something else."""
        cmd = maskqc.build_frame_read_command("/ff", "/a.mkv", 1.0)
        self.assertNotIn("-hwaccel", cmd)

    def test_the_default_binary_is_the_pinned_absolute_path(self):
        """launchd gives the server a minimal PATH, so a bare `ffmpeg` finds nothing at runtime."""
        self.assertEqual(maskqc.FFMPEG, versions.FFMPEG)
        self.assertTrue(maskqc.FFMPEG.startswith("/"))


class CheckTests(unittest.TestCase):
    """The impure entry point, exercised without a real render where it does not need one."""

    def segmap(self, moments, shots=((0, 100), (100, 200), (200, 300))):
        return {"fingerprint": "fp", "source_name": "x.mkv", "shots": [list(s) for s in shots],
                "moments": moments,
                "media": {"width": 320, "height": 240, "rate": RATE, "active_area": None,
                          "total_frames": 300}}

    def test_a_film_with_nothing_masked_passes_without_probing(self):
        ok, report = maskqc.check("/nonexistent.mkv", self.segmap([moment(decision="skip")]))
        self.assertTrue(ok)
        self.assertIsNone(report["judge"])
        self.assertIn("no mask to verify", report["verdict"])

    def test_a_missing_output_file_fails_rather_than_passing_vacuously(self):
        """No file means no readings, and no reading is not a pass. A gate that returned ok here
        would bless a render that never wrote anything."""
        ok, report = maskqc.check("/nonexistent.mkv", self.segmap([moment(a=100, b=200)]))
        self.assertFalse(ok)
        self.assertIn("no reading", report["error"])

    def test_a_keyframe_bleed_fails_the_gate_even_when_the_pixels_are_never_read(self):
        """bleed_check is exhaustive and free; it must not be gated behind a successful decode."""
        m = moment(a=190, b=220, keys=[keyframe(190, (0.3, 0.3, 0.2, 0.2)),
                                       keyframe(225, (0.3, 0.3, 0.2, 0.2))])
        ok, report = maskqc.check("/nonexistent.mkv", self.segmap([m]))
        self.assertFalse(ok)
        self.assertTrue(report["bleed"])
        self.assertIn("outside the scene it was approved for [190, 220)", report["bleed"][0])

    def test_a_scene_across_three_shots_is_not_a_bleed(self):
        """2026-12-27: the map still lists the camera shots, and the gate no longer reads them."""
        ok, report = maskqc.check("/nonexistent.mkv", self.segmap([moment(a=90, b=260)]))
        self.assertEqual(report["bleed"], [])
        self.assertIn("no reading", report["error"], "it fails for the missing file alone")

    def test_tracks_passed_separately_are_joined_onto_their_moments_by_id(self):
        """Pass 2 holds the track list beside the map for the length of a render. A positional join
        would pair a moment with another moment's geometry."""
        m = moment(mid="m1", a=100, b=200, with_track=False)
        track = {"id": "m1", "start_frame": 100, "end_frame": 200,
                 "keyframes": [keyframe(100, (0.3, 0.3, 0.2, 0.2))],
                 "escalated_to_blackout": False}
        joined = maskqc.attach_tracks([m], [track])
        self.assertEqual(joined[0]["tracks"], track)
        self.assertIsNone(m["tracks"], "attach_tracks must not mutate its input")


class RealPixelTests(unittest.TestCase):
    """Against a real encode, because the whole premise is that only the pixels can settle it.

    Three fixtures: a correct mask over frames 24-71, the same clip with no mask at all, and a clip
    blacked out end to end. A gate that passes the second or the third is the gate that shipped
    frame 737.
    """

    W, H, A, B = 320, 240, 24, 72
    BOX = (0.25, 0.25, 0.5, 0.5)

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.made, cls.why = True, ""
        x = int(cls.BOX[0] * cls.W)
        y = int(cls.BOX[1] * cls.H)
        w = int(cls.BOX[2] * cls.W)
        h = int(cls.BOX[3] * cls.H)

        def make(name, vf):
            path = os.path.join(cls.tmp, name)
            cmd = [versions.FFMPEG, "-nostdin", "-hide_banner", "-v", "error", "-y",
                   "-f", "lavfi", "-i", "color=c=0x707070:s=%dx%d:r=24:d=4" % (cls.W, cls.H)]
            if vf:
                cmd += ["-vf", vf]
            cmd += ["-frames:v", "96", "-c:v", "libx264", "-crf", "12",
                    "-pix_fmt", "yuv420p10le", path]
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
            if r.returncode != 0:
                raise RuntimeError((r.stderr or "").strip()[:200])
            return path

        try:
            cls.masked = make("masked.mkv",
                              "drawbox=x=%d:y=%d:w=%d:h=%d:color=black:t=fill:"
                              "enable='between(n,%d,%d)'" % (x, y, w, h, cls.A, cls.B - 1))
            cls.unmasked = make("unmasked.mkv", None)
            cls.allblack = make("allblack.mkv",
                                "drawbox=x=0:y=0:w=0:h=0:color=black:t=fill")
            cls.early = make("early.mkv",
                             "drawbox=x=%d:y=%d:w=%d:h=%d:color=black:t=fill:"
                             "enable='between(n,%d,%d)'" % (x, y, w, h, cls.A - 1, cls.B - 2))
        except Exception as e:
            cls.made, cls.why = False, "%s: %s" % (type(e).__name__, e)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        if not self.made:
            self.fail("could not build the render fixtures: %s" % self.why)
        self.probes = maskqc.sample_plan(
            [moment(mid="m1", a=self.A, b=self.B, box=self.BOX)], 5, RATE, total_frames=96)

    def judge(self, path):
        readings = maskqc.read_probes(path, self.probes, (self.W, self.H, 0, 0), self.W, self.H)
        return readings, maskqc.judge(self.probes, readings)

    def test_a_correctly_masked_render_passes(self):
        readings, verdict = self.judge(self.masked)
        self.assertEqual(len(readings), len([p for p in self.probes if p["point"]]),
                         "every planned probe should have been read")
        self.assertTrue(verdict["ok"], verdict["verdict"])

    def test_the_mask_reads_as_exactly_the_measured_black_triple(self):
        """Y=64, Cb=Cr=512 through a real encode, not a value scaled from a formula."""
        readings, _v = self.judge(self.masked)
        centres = [readings[maskqc.probe_key(p)] for p in self.probes
                   if p["role"] == "centre" and p["expect_masked"]]
        self.assertTrue(centres)
        for triple in centres:
            self.assertEqual(triple, (64, 512, 512))

    def test_an_unmasked_render_fails_with_the_frame_that_proved_it(self):
        """The encode exits 0 and every frame count matches; the region is simply not covered."""
        _r, verdict = self.judge(self.unmasked)
        self.assertFalse(verdict["ok"])
        self.assertIn("not covered on that frame", verdict["failures"][0])

    def test_a_render_blacked_out_end_to_end_does_not_pass_the_mask_check(self):
        """'Everything is black' satisfies every interior probe. This is the failure mode the
        control probes exist for, and the diagnosis has to name it."""
        _r, verdict = self.judge(self.allblack)
        self.assertFalse(verdict["ok"])
        self.assertTrue(verdict["whole_frame_blackout"])
        self.assertIn("whole picture", verdict["failures"][0])

    def test_a_mask_one_frame_early_is_caught_at_the_boundary(self):
        """Frame 737, reproduced: the mask covers the approved region perfectly and also covers the
        frame before it. Frame counts, RPU counts and the DV record are all correct."""
        _r, verdict = self.judge(self.early)
        self.assertFalse(verdict["ok"])
        self.assertTrue(any("before_start" in f or "frame %d" % (self.A - 1) in f
                            for f in verdict["failures"]), verdict["failures"])


class UnpaintedApprovedFrameTests(unittest.TestCase):
    """INCIDENT (defect, 2026-09-23): sample_plan dropped every frame whose keyframes resolved to no
    box (`if box is None: continue`), and the before_start row with it. A track whose first keyframe
    is later than its own start_frame therefore had its opening frames neither probed nor reported,
    and those are exactly the frames the renderer leaves uncovered — masks.build_filter_chain
    initialises drawbox hidden and only switches it on at the first sendcmd. The gate returned
    ok=True on a render with 100 approved frames shipping in the clear. pass2 ships on this verdict.
    """

    LATE = [keyframe(30, (0.3, 0.3, 0.2, 0.2))]

    def test_the_first_masked_frame_is_planned_even_when_the_renderer_paints_nothing_there(self):
        """propagate.edit on an escalated track leaves start_frame at the shot's start and one
        manual keyframe in the middle, and pass2.build_tracks preserves it verbatim."""
        p = maskqc.sample_plan([moment(mid="m1", a=24, b=72, keys=self.LATE)], 5, RATE)
        rows = [r for r in p if r["frame"] == 24]
        self.assertTrue(rows, "frame 24 vanished from the plan entirely")
        self.assertTrue(all(r["point"] is None for r in rows))

    def test_a_render_that_leaves_approved_frames_uncovered_fails_the_gate(self):
        """The false PASS itself: a faithful simulation of what masks.commands_for paints must not
        be blessed, and the message has to name the frame so it can be looked at."""
        m = moment(mid="m1", a=24, b=72, keys=self.LATE)
        p = maskqc.sample_plan([m], 5, RATE, total_frames=96)
        v = maskqc.judge(p, rendered_readings(p, [m["tracks"]]))
        self.assertFalse(v["ok"], v["verdict"])
        self.assertTrue(any("frame 24" in f for f in v["failures"]), v["failures"])

    def test_the_same_moment_with_its_keyframe_at_the_start_passes(self):
        """The control for the test above. A fix that simply failed more plans would not pass this,
        and the only difference between the two is where the first keyframe sits."""
        m = moment(mid="m1", a=24, b=72, keys=[keyframe(24, (0.3, 0.3, 0.2, 0.2))])
        p = maskqc.sample_plan([m], 5, RATE, total_frames=96)
        v = maskqc.judge(p, rendered_readings(p, [m["tracks"]]))
        self.assertTrue(v["ok"], v["verdict"])

    def test_the_boundary_probe_survives_an_unpainted_opening(self):
        """Dropping the before_start row along with its anchor frame removed the frame-737 check
        from exactly the tracks most likely to be wrong."""
        p = maskqc.sample_plan([moment(mid="m1", a=24, b=72, keys=self.LATE)], 5, RATE)
        self.assertEqual([r["frame"] for r in p if r["when"] == "before_start"], [23])


class ConcurrentApprovedMaskTests(unittest.TestCase):
    """INCIDENT (defect, 2026-09-23): every expected-NOT-black probe was judged against its own
    moment's box alone. moments.py yields two moments over one shot whenever two subjects are
    present (merge_same_shot_labels needs IoU >= 0.6 while tracks.PAD_FRACTION grows both boxes 35%
    per side), and moments are extended to their shot bounds, so a control point routinely lands
    inside ANOTHER approved mask and one moment's after_end probe IS the next moment's first masked
    frame. A correct render failed the gate and pass2 unlinked the output: a finished filtered
    edition that can never be produced. The information needed was already in the map."""

    def side_by_side(self):
        """Two subjects, one shot. m1 ends at x=0.38 and m2 starts at x=0.42: a 0.04 gap, under
        CONTROL_GAP of 0.06, so each one's inner control lands inside the other's approved box."""
        return [moment(mid="m1", a=100, b=148, box=(0.12, 0.30, 0.26, 0.40)),
                moment(mid="m2", a=100, b=148, box=(0.42, 0.30, 0.26, 0.40))]

    def test_a_control_point_inside_a_neighbouring_approved_mask_expects_black(self):
        p = maskqc.sample_plan(self.side_by_side(), 5, RATE)
        right = [r for r in p if r["moment"] == "m1" and r["role"] == "control_right"]
        self.assertTrue(right)
        for r in right:
            self.assertTrue(r["expect_masked"], r)
            self.assertEqual(r["masked_by"], "m2")

    def test_two_subjects_in_one_shot_are_a_pass_not_a_deleted_output(self):
        ms = self.side_by_side()
        p = maskqc.sample_plan(ms, 5, RATE)
        v = maskqc.judge(p, rendered_readings(p, [m["tracks"] for m in ms]))
        self.assertTrue(v["ok"], v["verdict"])

    def test_the_far_side_controls_still_expect_no_mask(self):
        """The fix must bless only the points an approved mask actually paints. Blessing every
        control would retire the anti-blackout check by the back door."""
        p = maskqc.sample_plan(self.side_by_side(), 5, RATE)
        left = [r for r in p if r["moment"] == "m1" and r["role"] == "control_left"]
        self.assertTrue(left)
        self.assertFalse(any(r["expect_masked"] for r in left))
        self.assertFalse(any(r["masked_by"] for r in left))

    def test_an_adjacent_moment_does_not_fail_the_boundary_probe(self):
        """Shot-extended moments in consecutive shots are exactly adjacent, so m1's after_end frame
        IS m2's first masked frame. This is the flagship frame-737 check firing on a render that is
        exactly what was approved."""
        ms = [moment(mid="m1", a=100, b=148, box=(0.35, 0.30, 0.25, 0.30)),
              moment(mid="m2", a=148, b=196, box=(0.33, 0.28, 0.27, 0.32))]
        p = maskqc.sample_plan(ms, 5, RATE)
        after = [r for r in p if r["moment"] == "m1" and r["when"] == "after_end"]
        before = [r for r in p if r["moment"] == "m2" and r["when"] == "before_start"]
        self.assertEqual([r["frame"] for r in after], [148])
        self.assertEqual([r["frame"] for r in before], [147])
        self.assertTrue(all(r["expect_masked"] for r in after + before))
        v = maskqc.judge(p, rendered_readings(p, [m["tracks"] for m in ms]))
        self.assertTrue(v["ok"], v["verdict"])

    def test_a_mask_one_frame_early_still_fails_when_no_other_mask_is_there(self):
        """Frame 737 has to survive the fix: a neighbour that does not reach the boundary frame
        cannot excuse a mask that does."""
        ms = [moment(mid="m1", a=100, b=148, box=(0.35, 0.30, 0.25, 0.30)),
              moment(mid="m2", a=160, b=196, box=(0.33, 0.28, 0.27, 0.32))]
        p = maskqc.sample_plan(ms, 5, RATE)
        readings = rendered_readings(p, [m["tracks"] for m in ms])
        early = [r for r in p if r["moment"] == "m1" and r["when"] == "before_start"][0]
        self.assertFalse(early["expect_masked"])
        readings[maskqc.probe_key(early)] = (64, 512, 512)
        v = maskqc.judge(p, readings)
        self.assertFalse(v["ok"])
        self.assertTrue(any("frame 99" in f for f in v["failures"]), v["failures"])

    def test_a_whole_frame_blackout_still_cannot_pass_with_two_masks_approved(self):
        """The anti-blackout property is the whole reason control probes exist. Asking "does any
        APPROVED mask paint this point" rather than "is it black" keeps it: a render that covered
        the picture still has controls nobody approved."""
        ms = self.side_by_side()
        p = maskqc.sample_plan(ms, 5, RATE)
        readings = {maskqc.probe_key(r): (64, 512, 512) for r in p if r["point"] is not None}
        v = maskqc.judge(p, readings)
        self.assertFalse(v["ok"])
        self.assertTrue(v["whole_frame_blackout"])

    def test_an_approved_blackout_covers_every_other_moments_controls(self):
        """A blackout approved over the same frames paints the whole picture, so a neighbour's
        controls are approved black too — the false failure in its most extreme form."""
        ms = [moment(mid="m1", a=100, b=148, box=(0.3, 0.3, 0.2, 0.2)),
              moment(mid="m2", a=100, b=148, decision="blackout", escalate=True)]
        p = maskqc.sample_plan(ms, 5, RATE)
        v = maskqc.judge(p, rendered_readings(p, [m["tracks"] for m in ms]))
        self.assertTrue(v["ok"], v["verdict"])

    def test_an_uncovered_control_point_names_the_mask_that_should_have_painted_it(self):
        """When the neighbour's mask is the reason a point is expected black, the failure has to say
        so — "the approved region is not covered" naming m1 sends the reader to the wrong track."""
        ms = self.side_by_side()
        p = maskqc.sample_plan(ms, 5, RATE)
        readings = rendered_readings(p, [m["tracks"] for m in ms])
        target = [r for r in p if r["moment"] == "m1" and r["role"] == "control_right"][0]
        readings[maskqc.probe_key(target)] = (500, 480, 530)
        v = maskqc.judge(p, readings)
        self.assertFalse(v["ok"])
        self.assertTrue(any("m2" in f for f in v["moments"]["m1"]["failures"]),
                        v["moments"]["m1"]["failures"])


class BlackoutFlagTests(unittest.TestCase):
    """INCIDENT (defect, 2026-09-23): the plan decided "full-frame blackout" from the moment's
    decision string OR the track flag, while masks.commands_for keys off the flag ALONE (as does
    evaluate.track_box_at). propagate.edit deliberately clears that flag when a reviewer draws a box
    on a blacked-out moment, and nothing rewrites the decision — so the gate demanded the whole
    picture be black while the file correctly carried the hand-drawn rectangle, and the manual edit,
    the one thing in this pipeline that cannot be re-derived, did not survive the gate."""

    def test_a_hand_drawn_box_on_a_blacked_out_moment_is_probed_as_a_box(self):
        m = moment(mid="m1", a=500, b=800, decision="blackout",
                   keys=[keyframe(500, (0.40, 0.40, 0.20, 0.20))], escalate=False)
        p = maskqc.sample_plan([m], 5, RATE, total_frames=1000)
        self.assertTrue(p)
        self.assertNotIn((0.0, 0.0, 1.0, 1.0), {r["box"] for r in p if r["box"]})
        v = maskqc.judge(p, rendered_readings(p, [m["tracks"]]))
        self.assertTrue(v["ok"], v["verdict"])

    def test_the_track_flag_alone_still_means_the_whole_picture(self):
        """The other direction: masks.commands_for paints w=0:h=0 for an escalated track whatever
        the decision string says."""
        p = maskqc.sample_plan([moment(mid="m1", a=100, b=148, decision="blackout",
                                       escalate=True)], 5, RATE)
        self.assertTrue(all(r["box"] == (0.0, 0.0, 1.0, 1.0) for r in p if r["box"]))

    def test_a_blackout_decision_with_no_track_at_all_is_still_unverifiable(self):
        """Dropping the decision string from the blackout test must not turn a moment with no
        geometry into a probe of the frame centre that happens to pass."""
        p = maskqc.sample_plan([moment(mid="m1", a=100, b=148, decision="blackout",
                                       with_track=False)], 5, RATE)
        self.assertEqual(len(p), 1)
        self.assertIsNone(p[0]["point"])
        self.assertFalse(maskqc.judge(p, {})["ok"])


class ControlProbeFailureTests(unittest.TestCase):
    """INCIDENT (defect, 2026-09-23): nothing pinned the per-probe control failure. Demoting every
    individual control failure to diagnostics-only left the suite green, because the two
    control-related tests were both satisfied by the separate whole-frame-blackout diagnosis. A
    partial over-mask — the mask wider than approved on some frames, so only SOME controls go black
    — was asserted nowhere, although the module presents control_points as closing exactly that."""

    def test_a_mask_that_bleeds_past_one_side_of_its_box_fails_on_that_control_alone(self):
        probes = maskqc.sample_plan([moment(mid="m7", a=100, b=200)], 5, RATE)
        target = [p for p in probes if p["role"] == "control_right"][0]
        self.assertFalse(target["expect_masked"])
        readings = readings_for(probes)
        readings[maskqc.probe_key(target)] = (64, 512, 512)
        r = maskqc.judge(probes, readings)
        self.assertFalse(r["ok"])
        self.assertFalse(r["whole_frame_blackout"],
                         "one black control is a partial over-mask, not a whole-frame blackout")
        self.assertTrue(any("control_right" in f for f in r["failures"]), r["failures"])

    def test_the_headline_count_counts_disagreeing_probes_not_diagnoses(self):
        """The whole-frame-blackout line is inserted into failures and was then counted as a
        disagreeing probe, so the number was one too high whenever it fired — and with inverted
        geometry (every interior probe lit, every control black) it can exceed the probe count."""
        probes = maskqc.sample_plan([moment(mid="m7", a=100, b=200)], 5, RATE)
        readings = {maskqc.probe_key(p): (64, 512, 512) for p in probes if p["point"] is not None}
        r = maskqc.judge(probes, readings)
        self.assertTrue(r["whole_frame_blackout"])
        self.assertIn("%d of %d probe(s)" % (len(r["failures"]) - 1, r["probes"]), r["verdict"])


class UnreadableProbeTests(unittest.TestCase):
    """INCIDENT (defect, 2026-09-23): "a probe with no reading fails, an unreadable frame is not a
    skip" was pinned only for the FIRST probe in the plan and never for a failed decode, so two
    dishonest fallbacks both survived the suite — blessing an unreadable probe once anything had
    been read, and filling in the plan's own expected values when ffmpeg exited nonzero."""

    def setUp(self):
        self.probes = maskqc.sample_plan([moment(mid="m7", a=100, b=200)], 5, RATE)

    def test_an_unreadable_probe_fails_even_after_other_probes_have_been_read(self):
        readings = readings_for(self.probes)
        del readings[maskqc.probe_key(self.probes[-1])]
        r = maskqc.judge(self.probes, readings)
        self.assertFalse(r["ok"])
        self.assertGreater(r["read"], 0, "the point is that reading succeeded elsewhere")
        self.assertTrue(any("no reading" in f for f in r["failures"]), r["failures"])

    def test_the_reads_say_how_far_they_are_whether_or_not_a_frame_could_be_read(self):
        # Live-caught 2026-12-28: the checking step read "0/None" for minutes on a film with
        # 46 black screens. One decode a frame; each is counted, read or not.
        fd, path = tempfile.mkstemp(suffix=".mkv")
        os.write(fd, b"not a video")
        os.close(fd)
        seen = []
        try:
            maskqc.read_probes(path, self.probes, (320, 240, 0, 0), 320, 240,
                               ffmpeg="/usr/bin/false",
                               on_frame=lambda n, total: seen.append((n, total)))
        finally:
            os.unlink(path)
        frames = len(set(int(p["frame"]) for p in self.probes if p.get("point") is not None))
        self.assertGreater(frames, 1)
        self.assertEqual(seen, [(i + 1, frames) for i in range(frames)])

    def test_a_frame_that_could_not_be_read_the_first_time_is_read_again(self):
        """An unread frame refuses the edition, and a refused edition is deleted. The edge gate tries
        twice; this one took a decode that ran out of time on a busy machine for its answer (2026-12-29)."""
        fd, path = tempfile.mkstemp(suffix=".mkv")
        os.write(fd, b"a film")
        os.close(fd)
        black = b"\x40\x00" * (320 * 240) + b"\x00\x02" * (2 * 160 * 120)
        good, asked = maskqc.procs.Result(0, black, b"", aborted=False), []

        def busy(cmd, **kw):
            asked.append(cmd)
            if len(asked) % 2:
                raise subprocess.TimeoutExpired(cmd, kw.get("timeout"))
            return good
        try:
            with mock.patch.object(maskqc.procs, "run_capture", side_effect=busy):
                got = maskqc.read_probes(path, self.probes, (320, 240, 0, 0), 320, 240)
        finally:
            os.unlink(path)
        planned = [p for p in self.probes if p.get("point") is not None]
        self.assertEqual(sorted(got), sorted(set(maskqc.probe_key(p) for p in planned)))
        self.assertEqual(set(got.values()), {(64, 512, 512)})
        self.assertEqual(len(asked), 2 * len(set(p["frame"] for p in planned)))

    def test_a_decode_that_exits_nonzero_contributes_no_readings(self):
        """A gate whose whole premise is "we could not check does not ship as checked" had no test
        on the path where the decode actually fails."""
        fd, path = tempfile.mkstemp(suffix=".mkv")
        os.write(fd, b"not a video")
        os.close(fd)
        try:
            got = maskqc.read_probes(path, self.probes, (320, 240, 0, 0), 320, 240,
                                     ffmpeg="/usr/bin/false")
            self.assertEqual(got, {})
            self.assertFalse(maskqc.judge(self.probes, got)["ok"])
            missing = maskqc.read_probes(path, self.probes, (320, 240, 0, 0), 320, 240,
                                        ffmpeg="/nonexistent/ffmpeg")
            self.assertEqual(missing, {})
        finally:
            os.unlink(path)


class CheckPainterTests(unittest.TestCase):
    """check() hands sample_plan at most `limit` moments while the renderer paints ALL of them, so
    the painted-by-anything test has to be built from every approved mask. Built from the chosen
    moments alone it left the false failure in place for any film with more than `limit` masked
    moments — which is every film this gate exists for."""

    def segmap(self, moments, shots=((0, 100), (100, 200), (200, 300))):
        return {"fingerprint": "fp", "source_name": "x.mkv", "shots": [list(s) for s in shots],
                "moments": moments,
                "media": {"width": 320, "height": 240, "rate": RATE, "active_area": None,
                          "total_frames": 300}}

    def with_perfect_render(self, moments, **kwargs):
        """check() against a render that paints exactly what the tracks say and nothing else."""
        tracks = [m["tracks"] for m in moments if m.get("tracks")]
        real = maskqc.read_probes
        maskqc.read_probes = lambda path, probes, *a, **k: rendered_readings(probes, tracks)
        try:
            return maskqc.check("/dev/null", self.segmap(moments), **kwargs)
        finally:
            maskqc.read_probes = real

    def test_painting_tracks_keeps_every_approved_mask_not_just_the_probed_ones(self):
        ms = [moment(mid="m%d" % i, a=i * 10, b=i * 10 + 5) for i in range(20)]
        ms.append(moment(mid="skipped", decision="skip"))
        self.assertEqual(len(maskqc.painting_tracks(ms)), 20)
        self.assertEqual(len(maskqc.choose_moments(ms, 8)), 8)

    def test_a_correct_render_passes_when_the_neighbouring_mask_was_never_chosen(self):
        ms = [moment(mid="m1", a=100, b=148, box=(0.12, 0.30, 0.26, 0.40)),
              moment(mid="m2", a=100, b=148, box=(0.42, 0.30, 0.26, 0.40))]
        ok, report = self.with_perfect_render(ms, limit=1)
        self.assertEqual(report["moments_probed"], 1)
        self.assertTrue(ok, report["verdict"])

    def test_a_bleed_failure_does_not_carry_a_verdict_that_reads_as_a_pass(self):
        """INCIDENT (defect, 2026-09-23): check() overwrote the headline verdict with judge's, so a
        gate that failed on a keyframe past a cut returned ok=False carrying the sentence "confirm
        the mask covers the approved region and nothing outside it". pass2 prints this line.
        (Since 2026-12-27 the bleed is a keyframe past the END OF THE SCENE, not past a cut.)"""
        m = moment(mid="m1", a=190, b=220,
                   keys=[keyframe(190, (0.3, 0.3, 0.2, 0.2)), keyframe(230, (0.3, 0.3, 0.2, 0.2))])
        ok, report = self.with_perfect_render([m])
        self.assertFalse(ok)
        self.assertTrue(report["bleed"])
        self.assertNotIn("nothing outside it", report["verdict"])
        self.assertIn("outside the scene it was approved for", report["verdict"])


class RasterisedEdgeTests(unittest.TestCase):
    """INCIDENT (regression, found 2026-09-24): the plan asked `point_in_box` — normalised
    coordinates, edges inclusive — whether a NEIGHBOURING approved mask covered a control or
    boundary probe, while the render rasterises: `masks.to_pixels` places the box and drawbox fills
    x .. x+w-1. A probe within about one pixel of a neighbour's far edge was therefore judged
    against a different rectangle than the one painted, arrived `expect_masked=True`, read lit on a
    render that was exactly what the reviewer approved, and `pass2` answered the failure by
    unlinking the finished film.

    The film here is the reviewer's: four concurrent blackout moments at 3840x2160. m1's
    control_right lands at (0.56435, 0.53646), 0.0001 inside m3's normalised bottom edge of
    0.53656 — and on pixel row 1159, where m3 paints rows 766..1158. A real ffmpeg encode reads
    (446, 512, 512) there; PaintedSpanTests pins that against a lossless one."""

    W, H = 3840, 2160
    ACTIVE = (3840, 2160, 0, 0)
    GRID = {"active": ACTIVE, "width": 3840, "height": 2160}
    BOXES = ((0.45598, 0.45444, 0.26119, 0.0597),
             (0.1845, 0.42192, 0.31985, 0.22908),
             (0.24842, 0.76659, 0.26396, 0.18063),
             (0.29454, 0.35455, 0.33011, 0.18201))

    def film(self, boxes=None):
        return [moment(mid="m%d" % i, a=100, b=148, box=box)
                for i, box in enumerate(boxes if boxes is not None else self.BOXES)]

    def readings(self, probes, moments):
        return rasterised_readings(probes, [m["tracks"] for m in moments], self.W, self.H,
                                   self.ACTIVE)

    def control_right(self, probes, mid="m1"):
        rows = [r for r in probes if r["moment"] == mid and r["role"] == "control_right"]
        self.assertTrue(rows)
        return rows[0]

    def test_a_probe_one_pixel_past_a_neighbours_painted_edge_is_not_expected_black(self):
        """The regression itself. The point is inside m3 by 0.0001 of the picture height and outside
        every pixel m3 paints, so the only answer that agrees with the file is "nothing approved
        covers this"."""
        ms = self.film()
        p = maskqc.sample_plan(ms, 5, RATE, total_frames=400, **self.GRID)
        row = self.control_right(p)
        self.assertEqual(maskqc.point_to_pixels(row["point"], self.ACTIVE, self.W, self.H),
                         (2167, 1159))
        self.assertEqual(maskqc.painted_pixels(self.BOXES[3], self.ACTIVE), (1131, 2399, 766, 1159))
        self.assertFalse(row["expect_masked"], row)
        self.assertIsNone(row["masked_by"])
        self.assertFalse(row["undecided"])

    def test_the_four_mask_film_that_was_deleted_passes_the_gate(self):
        """End to end on the plan: a render that paints exactly the approved pixels must pass. This
        is the assertion that failed before the fix, and pass2 turns that failure into `os.unlink`
        of the finished output."""
        ms = self.film()
        p = maskqc.sample_plan(ms, 5, RATE, total_frames=400, **self.GRID)
        v = maskqc.judge(p, self.readings(p, ms))
        self.assertTrue(v["ok"], v["verdict"])

    def test_the_same_film_still_fails_when_one_approved_mask_is_missing(self):
        """The fix must not buy the pass by blessing points: drop m3 from the render and m3's own
        interior probes have to fail."""
        ms = self.film()
        p = maskqc.sample_plan(ms, 5, RATE, total_frames=400, **self.GRID)
        without_m3 = [m["tracks"] for m in ms if m["id"] != "m3"]
        v = maskqc.judge(p, rasterised_readings(p, without_m3, self.W, self.H, self.ACTIVE))
        self.assertFalse(v["ok"])
        self.assertFalse(v["moments"]["m3"]["ok"])
        self.assertTrue(any("not covered on that frame" in f
                            for f in v["moments"]["m3"]["failures"]),
                        v["moments"]["m3"]["failures"])

    def test_a_probe_inside_a_neighbours_painted_pixels_still_expects_black(self):
        """The defect the 2026-09-23 fix was for, re-run through the pixel arithmetic: two subjects
        in one shot, 0.04 apart, so m1's control_right lands 77 px inside m2. Trading this away for
        the edge case would be the same false failure in the other direction."""
        ms = [moment(mid="m1", a=100, b=148, box=(0.12, 0.30, 0.26, 0.40)),
              moment(mid="m2", a=100, b=148, box=(0.42, 0.30, 0.26, 0.40))]
        p = maskqc.sample_plan(ms, 5, RATE, **self.GRID)
        row = self.control_right(p)
        self.assertTrue(row["expect_masked"])
        self.assertEqual(row["masked_by"], "m2")
        self.assertFalse(row["undecided"])
        v = maskqc.judge(p, self.readings(p, ms))
        self.assertTrue(v["ok"], v["verdict"])

    def test_an_adjacent_moments_boundary_probe_still_expects_black(self):
        """The other half of that defect: m1's after_end frame IS m2's first masked frame, and the
        boundary probe sits at the centre of the box, far from any edge."""
        ms = [moment(mid="m1", a=100, b=148, box=(0.35, 0.30, 0.25, 0.30)),
              moment(mid="m2", a=148, b=196, box=(0.33, 0.28, 0.27, 0.32))]
        p = maskqc.sample_plan(ms, 5, RATE, **self.GRID)
        after = [r for r in p if r["moment"] == "m1" and r["when"] == "after_end"]
        self.assertEqual([r["frame"] for r in after], [148])
        self.assertTrue(all(r["expect_masked"] and not r["undecided"] for r in after))
        v = maskqc.judge(p, self.readings(p, ms))
        self.assertTrue(v["ok"], v["verdict"])

    def test_a_mask_one_frame_early_still_fails_with_the_grid_in_hand(self):
        """Frame 737 has to survive every repair to this module. A neighbour that is not there on
        the boundary frame cannot excuse a mask that is."""
        ms = [moment(mid="m1", a=100, b=148, box=(0.35, 0.30, 0.25, 0.30)),
              moment(mid="m2", a=160, b=196, box=(0.33, 0.28, 0.27, 0.32))]
        p = maskqc.sample_plan(ms, 5, RATE, **self.GRID)
        readings = self.readings(p, ms)
        early = [r for r in p if r["moment"] == "m1" and r["when"] == "before_start"][0]
        self.assertFalse(early["expect_masked"])
        self.assertFalse(early["undecided"])
        readings[maskqc.probe_key(early)] = (64, 512, 512)
        v = maskqc.judge(p, readings)
        self.assertFalse(v["ok"])
        self.assertTrue(any("frame 99" in f for f in v["failures"]), v["failures"])

    def test_a_probe_on_the_outermost_painted_pixel_is_read_but_not_judged(self):
        """Neither verdict is supportable one pixel from a drawbox edge. MEASURED 2026-09-24: with
        libx265 -crf 16 the outermost painted pixel reads exactly 64/512/512, while libx264 -crf 12
        read it up to 18 luma codes off black — so demanding black there fails correct renders and
        demanding lit fails the ones drawbox painted as told."""
        ms = [moment(mid="m1", a=100, b=148, box=(0.12, 0.30, 0.26, 0.40)),
              moment(mid="m2", a=100, b=148, box=(0.40, 0.30, 0.04036, 0.40))]
        p = maskqc.sample_plan(ms, 5, RATE, **self.GRID)
        row = self.control_right(p)
        self.assertEqual(maskqc.point_to_pixels(row["point"], self.ACTIVE, self.W, self.H)[0], 1690)
        self.assertEqual(maskqc.painted_pixels((0.40, 0.30, 0.04036, 0.40), self.ACTIVE)[1], 1691)
        self.assertTrue(row["undecided"], row)
        self.assertTrue(row["expect_masked"], "an undecided row must not read as an open-picture "
                                              "witness")
        for reading in ((64, 512, 512), (448, 512, 512)):
            readings = self.readings(p, ms)
            readings[maskqc.probe_key(row)] = reading
            v = maskqc.judge(p, readings)
            self.assertTrue(v["ok"], v["verdict"])
            self.assertTrue(v["undecided"] >= 1)
            self.assertIn("not judged", v["verdict"])

    def test_an_undecided_probe_is_not_a_witness_that_the_picture_was_left_open(self):
        """The anti-blackout check is the reason control probes exist, and a near-edge point must not
        be pressed into service as evidence either way: a render that covered the whole picture still
        has controls nobody approved."""
        ms = [moment(mid="m1", a=100, b=148, box=(0.12, 0.30, 0.26, 0.40)),
              moment(mid="m2", a=100, b=148, box=(0.40, 0.30, 0.04036, 0.40))]
        p = maskqc.sample_plan(ms, 5, RATE, **self.GRID)
        self.assertTrue(any(r["undecided"] for r in p))
        readings = {maskqc.probe_key(r): (64, 512, 512) for r in p if r["point"] is not None}
        v = maskqc.judge(p, readings)
        self.assertFalse(v["ok"])
        self.assertTrue(v["whole_frame_blackout"])
        self.assertTrue(v["controls_witness"] >= 1)

    def test_a_map_with_no_dimensions_falls_back_instead_of_calling_everything_painted(self):
        """A zero-sized active area through masks.to_pixels is a 1x1 box at the origin, which would
        mark every probe painted and every control expected-black — the anti-blackout check switched
        off by bad metadata rather than by a decision."""
        ms = [moment(mid="m1", a=100, b=148, box=(0.12, 0.30, 0.26, 0.40)),
              moment(mid="m2", a=100, b=148, box=(0.42, 0.30, 0.26, 0.40))]
        p = maskqc.sample_plan(ms, 5, RATE, active=(0, 0, 0, 0), width=0, height=0)
        left = [r for r in p if r["moment"] == "m1" and r["role"] == "control_left"]
        self.assertTrue(left)
        self.assertFalse(any(r["expect_masked"] or r["undecided"] for r in left))
        self.assertIsNone(maskqc._geometry((0, 0, 0, 0), 0, 0))

    def test_without_a_grid_a_point_within_a_pixel_of_an_edge_is_left_undecided(self):
        """A caller who cannot name the resolution cannot be given a pixel-exact answer, so the band
        is FALLBACK_EDGE_SLACK wide and those rows go unjudged rather than being asserted. The same
        four-mask film passes either way."""
        ms = self.film()
        p = maskqc.sample_plan(ms, 5, RATE, total_frames=400)
        # The judged outcome first: this is the assertion that fails on the pre-fix module with the
        # old signature and no new keys — the regression itself, expressed in what the reviewer ran.
        v = maskqc.judge(p, self.readings(p, ms))
        self.assertTrue(v["ok"], v["verdict"])
        self.assertTrue(v["undecided"] >= 1)
        self.assertTrue(self.control_right(p)["undecided"])

    def test_the_span_comes_from_the_renderers_own_helper_and_is_half_open(self):
        """painted_pixels must BE masks.to_pixels, not a second implementation of it: the earlier
        fix's whole defect was arithmetic that looked equivalent and rounded differently."""
        for box in self.BOXES + ((0.0, 0.0, 1.0, 1.0), (0.5, 0.5, 0.0001, 0.0001)):
            px, py, pw, ph = masks.to_pixels(box, self.ACTIVE)
            self.assertEqual(maskqc.painted_pixels(box, self.ACTIVE),
                             (px, px + pw, py, py + ph))

    def test_the_three_answers_are_clear_outside_edge_on_the_rim_and_paints_in_the_core(self):
        """The whole predicate in one place, in pixels: outside the span is uncovered, the rim is
        undecidable, the core is painted."""
        box = (0.25, 0.25, 0.5, 0.5)
        geom = (self.ACTIVE, self.W, self.H)
        x0, x1, y0, y1 = maskqc.painted_pixels(box, self.ACTIVE)
        self.assertEqual((x0, x1, y0, y1), (960, 2880, 540, 1620))
        def at(px, py):
            """The normalised point whose reading pixel is exactly (px, py) on this grid."""
            point = (px / float(self.W), py / float(self.H))
            self.assertEqual(maskqc.point_to_pixels(point, self.ACTIVE, self.W, self.H), (px, py))
            return maskqc.paints_pixel(point, box, geom)
        self.assertEqual(at(x0 - 1, 1080), "clear")
        self.assertEqual(at(x0, 1080), "edge")
        self.assertEqual(at(x0 + maskqc.EDGE_SLACK_PX - 1, 1080), "edge")
        self.assertEqual(at(x0 + maskqc.EDGE_SLACK_PX, 1080), "paints")
        self.assertEqual(at(1920, 1080), "paints")
        self.assertEqual(at(x1 - maskqc.EDGE_SLACK_PX - 1, 1080), "paints")
        self.assertEqual(at(x1 - maskqc.EDGE_SLACK_PX, 1080), "edge")
        self.assertEqual(at(x1 - 1, 1080), "edge")
        self.assertEqual(at(x1, 1080), "clear")
        self.assertEqual(at(1920, y1 - 1), "edge")
        self.assertEqual(at(1920, y1), "clear")
        self.assertEqual(at(1920, y0 - 1), "clear")
        self.assertEqual(maskqc.paints_pixel((0.5, 0.5), None, geom), "clear")

    def test_an_approved_blackout_covers_every_pixel_with_no_edge_to_be_near(self):
        """drawbox paints w=0:h=0 as the whole picture, so a blackout has no rim: a neighbour's
        control is painted outright, not undecided."""
        ms = [moment(mid="m1", a=100, b=148, box=(0.3, 0.3, 0.2, 0.2)),
              moment(mid="m2", a=100, b=148, decision="blackout", escalate=True)]
        p = maskqc.sample_plan(ms, 5, RATE, **self.GRID)
        controls = [r for r in p if r["moment"] == "m1" and r["role"].startswith("control")]
        self.assertTrue(controls)
        for r in controls:
            self.assertTrue(r["expect_masked"], r)
            self.assertFalse(r["undecided"], r)
            self.assertEqual(r["masked_by"], "m2")


class PaintedSpanTests(unittest.TestCase):
    """What drawbox fills, measured LOSSLESSLY, because the regression was a disagreement about one
    pixel and a lossy encode cannot settle one pixel.

    ffv1 writes back exactly what the filter wrote, so every number here is drawbox's own. The
    3840x2160 case is the box from the incident (m3 of the reviewer's film 184): it paints rows
    766..1158, and row 1159 — the row the gate demanded be black — reads lit."""

    CASES = ((320, 240, (0.1234, 0.2345, 0.3456, 0.4567)),
             (3840, 2160, (0.29454, 0.35455, 0.33011, 0.18201)))

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.raw, cls.why = {}, ""
        try:
            for w, h, box in cls.CASES:
                active = (w, h, 0, 0)
                bx, by, bw, bh = masks.to_pixels(box, active)
                path = os.path.join(cls.tmp, "span_%dx%d.mkv" % (w, h))
                enc = subprocess.run(
                    [versions.FFMPEG, "-nostdin", "-hide_banner", "-v", "error", "-y",
                     "-f", "lavfi", "-i", "color=c=0x30a0d0:s=%dx%d:r=24:d=1" % (w, h),
                     "-vf", "drawbox=x=%d:y=%d:w=%d:h=%d:color=black:t=fill" % (bx, by, bw, bh),
                     "-frames:v", "1", "-c:v", "ffv1", "-pix_fmt", "yuv420p10le", path],
                    capture_output=True, text=True, timeout=300)
                if enc.returncode != 0:
                    raise RuntimeError((enc.stderr or "").strip()[:200])
                dec = subprocess.run(
                    [versions.FFMPEG, "-nostdin", "-hide_banner", "-v", "error", "-i", path,
                     "-frames:v", "1", "-an", "-sn", "-pix_fmt", "yuv420p10le", "-f", "rawvideo",
                     "-"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=300)
                if dec.returncode != 0:
                    raise RuntimeError((dec.stderr or "").strip()[:200])
                cls.raw[(w, h)] = dec.stdout
        except Exception as e:
            cls.why = "%s: %s" % (type(e).__name__, e)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        if self.why:
            self.fail("could not build the lossless fixtures: %s" % self.why)

    def read(self, w, h, points):
        vals = maskqc.sample_points(self.raw[(w, h)], w, h, points, 10)
        self.assertIsNotNone(vals, "short raw buffer for %dx%d" % (w, h))
        return vals

    def test_drawbox_fills_exactly_the_half_open_span_painted_pixels_reports(self):
        """The authority claim in painted_pixels: x .. x+w-1 of masks.to_pixels, and nothing else."""
        for w, h, box in self.CASES:
            active = (w, h, 0, 0)
            x0, x1, y0, y1 = maskqc.painted_pixels(box, active)
            cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
            rim = [("first painted column", (x0, cy), True),
                   ("last painted column", (x1 - 1, cy), True),
                   ("one column before", (x0 - 1, cy), False),
                   ("one column after", (x1, cy), False),
                   ("first painted row", (cx, y0), True),
                   ("last painted row", (cx, y1 - 1), True),
                   ("one row above", (cx, y0 - 1), False),
                   ("one row below", (cx, y1), False)]
            for (what, point, want), val in zip(rim, self.read(w, h, [p for _n, p, _b in rim])):
                self.assertEqual(maskqc.is_black(*val), want,
                                 "%dx%d %s at %s read %s" % (w, h, what, point, val))

    def test_the_row_the_gate_demanded_black_reads_lit_on_a_real_encode(self):
        """The incident's own numbers. m1's control_right at (0.56435, 0.53646) reads pixel row 1159
        of a 3840x2160 frame; m3 paints rows 766..1158. The lossy repro read (446, 512, 512) there,
        and losslessly it is the flat background."""
        point, active, w, h = (0.56435, 0.53646), (3840, 2160, 0, 0), 3840, 2160
        px = maskqc.point_to_pixels(point, active, w, h)
        self.assertEqual(px, (2167, 1159))
        outside, inside = self.read(w, h, [px, (px[0], px[1] - 1)])
        self.assertFalse(maskqc.is_black(*outside),
                         "row 1159 is one row past the mask and must read lit, got %s" % (outside,))
        self.assertTrue(maskqc.is_black(*inside), "row 1158 is painted, got %s" % (inside,))
        self.assertEqual(maskqc.paints_pixel(point, self.CASES[1][2], (active, w, h)), "clear")



class BodyCoverQCTests(unittest.TestCase):
    """Whole-body covers (bodymask): the gate must expect the FACE in a face hole, and black where a
    detected part is painted over the hole."""

    def _moment(self, cores=None):
        track = {"id": "m1", "start_frame": 0, "end_frame": 48, "escalated_to_blackout": False,
                 "keyframes": [{"frame": 0, "x": 0.2, "y": 0.05, "w": 0.4, "h": 0.9}],
                 "holes": [{"start_frame": 0, "end_frame": 48,
                            "keyframes": [{"frame": 0, "x": 0.35, "y": 0.1, "w": 0.1, "h": 0.12}]}],
                 "cores": cores or []}
        return {"id": "m1", "decision": "blackout", "start_frame": 0, "end_frame": 48,
                "tracks": track}

    def test_a_face_hole_is_probed_expecting_the_face(self):
        rows = maskqc.sample_plan([self._moment()], per_moment=3, rate="24/1")
        holes = [r for r in rows if r["role"] == "face_hole"]
        self.assertTrue(holes)
        self.assertTrue(all(not r["expect_masked"] for r in holes))
        inside = [r for r in rows if r["role"] not in ("face_hole",) and r["expect_masked"]
                  and r["point"] is not None]
        import bodymask
        for r in inside:
            hole = (0.35, 0.1, 0.1, 0.12)
            self.assertFalse(hole[0] < r["point"][0] < hole[0] + hole[2]
                             and hole[1] < r["point"][1] < hole[1] + hole[3])

    def test_a_detected_part_painted_over_the_face_hole_is_expected_black(self):
        core = [{"start_frame": 0, "end_frame": 48,
                 "keyframes": [{"frame": 0, "x": 0.36, "y": 0.11, "w": 0.08, "h": 0.1}]}]
        rows = maskqc.sample_plan([self._moment(core)], per_moment=3, rate="24/1")
        holes = [r for r in rows if r["role"] == "face_hole"]
        self.assertTrue(holes and all(r["expect_masked"] for r in holes))


if __name__ == "__main__":
    unittest.main()


class GridWiringTests(unittest.TestCase):
    """The two guards that stand between bad input and a silently weakened ship gate. Both were
    unpinned: removing either left the suite green while turning a caught defect into a shipped
    pass. Found by a reviewer mutating the module rather than reading it."""

    def test_check_hands_the_grid_to_the_plan(self):
        """`active`, `width` and `height` are the same numbers read_probes reads with and
        masks.to_pixels painted with. Without them the plan's idea of what is covered stops being
        the render's, and a probe near a box edge is judged against a different rectangle."""
        import inspect
        src = inspect.getsource(maskqc.check)
        self.assertIn("active=active", src)
        self.assertIn("width=width", src)
        self.assertIn("height=height", src)
        self.assertLess(src.index("sample_plan("), src.index("read_probes("))

    def test_a_zero_sized_active_area_yields_no_grid(self):
        """to_pixels of a zero-sized active area is a 1x1 box at the origin, which would call every
        probe painted and mark every control expected-black — the anti-blackout check switched off
        by bad metadata."""
        self.assertIsNone(maskqc._geometry((0, 0, 0, 0), 1920, 1080))

    def test_a_SUB_PIXEL_active_area_yields_no_grid(self):
        """The clause the mutation testing found unasserted. A fractional active area passes an
        `is it zero` check and still rasterises to nothing."""
        self.assertIsNone(maskqc._geometry((0.4, 0.9, 0, 0), 1920, 1080))
        self.assertIsNone(maskqc._geometry((1920.0, 0.5, 0, 0), 1920, 1080))
        self.assertIsNone(maskqc._geometry((0.5, 1080.0, 0, 0), 1920, 1080))

    def test_zero_or_negative_frame_dimensions_yield_no_grid(self):
        self.assertIsNone(maskqc._geometry((1920, 1080, 0, 0), 0, 1080))
        self.assertIsNone(maskqc._geometry((1920, 1080, 0, 0), 1920, 0))

    def test_unusable_metadata_yields_no_grid_rather_than_an_exception(self):
        for bad in (None, (), ("a", "b"), (1920,)):
            self.assertIsNone(maskqc._geometry(bad, 1920, 1080), repr(bad))
        self.assertIsNone(maskqc._geometry((1920, 1080, 0, 0), None, 1080))

    def test_a_sound_grid_is_returned_intact(self):
        got = maskqc._geometry((3840, 2160, 0, 0), 3840, 2160)
        self.assertEqual(got, ((3840.0, 2160.0, 0.0, 0.0), 3840, 2160))
