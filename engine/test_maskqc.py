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

import maskqc
import timing
import versions

RATE = "24/1"


def keyframe(frame, box):
    return {"frame": frame, "x": box[0], "y": box[1], "w": box[2], "h": box[3],
            "interpolated": False, "manual": False}


def moment(mid="m1", a=100, b=200, decision="black_box", box=(0.3, 0.3, 0.2, 0.2),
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


class BleedCheckTests(unittest.TestCase):
    SHOTS = [(0, 100), (100, 200), (200, 300)]

    def track(self, a, b, keys=None, escalate=False):
        return {"id": "t1", "start_frame": a, "end_frame": b,
                "keyframes": keys if keys is not None else [keyframe(a, (0.1, 0.1, 0.2, 0.2))],
                "escalated_to_blackout": escalate}

    def test_a_track_inside_one_shot_passes(self):
        ok, problems = maskqc.bleed_check([self.track(100, 200)], self.SHOTS)
        self.assertTrue(ok, problems)

    def test_a_keyframe_past_a_cut_is_reported(self):
        """A mask that crosses a cut covers a shot nobody reviewed — a different room, a different
        person. shots.py tunes cut detection for recall for exactly this reason."""
        keys = [keyframe(150, (0.1, 0.1, 0.2, 0.2)), keyframe(205, (0.1, 0.1, 0.2, 0.2))]
        ok, problems = maskqc.bleed_check([self.track(150, 210, keys)], self.SHOTS)
        self.assertFalse(ok)
        self.assertIn("frame 205", problems[0])
        self.assertIn("[100, 200)", problems[0])

    def test_one_frame_past_the_cut_is_enough_to_fail(self):
        """'No mask bleeds across a shot boundary by even one frame' is the stated target, so the
        check is exclusive-end arithmetic and not a tolerance."""
        ok, _p = maskqc.bleed_check([self.track(100, 201)], self.SHOTS)
        self.assertFalse(ok)
        ok, _p = maskqc.bleed_check([self.track(100, 200)], self.SHOTS)
        self.assertTrue(ok)

    def test_a_blackout_track_is_checked_too(self):
        """A blackout one frame past a cut blacks out a frame of the next shot, which is more
        visible than a box doing the same thing, not less."""
        ok, problems = maskqc.bleed_check([self.track(190, 220, escalate=True)], self.SHOTS)
        self.assertFalse(ok)
        self.assertTrue(problems)

    def test_a_track_starting_in_no_shot_is_reported_not_skipped(self):
        """Returning ok for a track it could not place would make an out-of-range track the safest
        way to pass the gate."""
        ok, problems = maskqc.bleed_check([self.track(900, 950)], self.SHOTS)
        self.assertFalse(ok)
        self.assertIn("no shot at all", problems[0])

    def test_no_tracks_passes(self):
        self.assertEqual(maskqc.bleed_check([], self.SHOTS), (True, []))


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
        and a probe in the bar reads black whatever the mask did."""
        self.assertEqual(maskqc.point_to_pixels((0.5, 0.5), (3840, 1600, 0, 280), 3840, 2160),
                         (1920, 1080))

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
        m = moment(a=190, b=220)
        ok, report = maskqc.check("/nonexistent.mkv", self.segmap([m]))
        self.assertFalse(ok)
        self.assertTrue(report["bleed"])
        self.assertIn("crosses a cut", report["bleed"][0])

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


if __name__ == "__main__":
    unittest.main()
