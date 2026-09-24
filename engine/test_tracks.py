"""Tests for tracks.py — the difference between a deliberate mask and a broken-looking one."""
import unittest

import tracks


class TestGeometry(unittest.TestCase):
    def test_padding_grows_and_clamps(self):
        x, y, w, h = tracks.pad((0.0, 0.0, 0.1, 0.1), 0.5)
        self.assertGreaterEqual(x, 0.0)
        self.assertLessEqual(x + w, 1.0)

    def test_minimum_size_grows_about_the_centre(self):
        """A detector box can be a few pixels on a distant subject; masking that literally draws a
        speck that reads as a compression artifact, not a mask."""
        x, y, w, h = tracks.enforce_min((0.5, 0.5, 0.001, 0.001), 0.02)
        self.assertAlmostEqual(w, 0.02, places=6)
        self.assertAlmostEqual(x + w / 2, 0.5005, places=3)

    def test_clamp_never_inverts_a_box(self):
        for box in ((1.5, 1.5, 0.5, 0.5), (-0.5, -0.5, 0.2, 0.2)):
            _x, _y, w, h = tracks.clamp_box(box)
            self.assertGreaterEqual(w, 0.0)
            self.assertGreaterEqual(h, 0.0)


class TestMerging(unittest.TestCase):
    def test_overlapping_boxes_become_one_rectangle(self):
        """Two boxes on one subject look like a mistake; one rectangle looks intended."""
        got = tracks.merge_overlapping([(0.2, 0.2, 0.2, 0.2), (0.25, 0.25, 0.2, 0.2)])
        self.assertEqual(len(got), 1)

    def test_separated_boxes_stay_separate(self):
        got = tracks.merge_overlapping([(0.0, 0.0, 0.1, 0.1), (0.8, 0.8, 0.1, 0.1)])
        self.assertEqual(len(got), 2)

    def test_merging_is_transitive(self):
        """Merging a and b can bring c into contact with the result, so one pass is not enough."""
        got = tracks.merge_overlapping([(0.00, 0.00, 0.30, 0.30), (0.05, 0.05, 0.30, 0.30),
                                        (0.10, 0.10, 0.30, 0.30)])
        self.assertEqual(len(got), 1)

    def test_slightly_overlapping_boxes_are_left_alone(self):
        """Merging is for boxes that VISUALLY CLUTTER, not for any contact at all. Two diagonally
        touching boxes have a union far larger than either, so merging them would mask a great
        deal of picture that neither detection covered."""
        got = tracks.merge_overlapping([(0.0, 0.0, 0.3, 0.3), (0.2, 0.2, 0.3, 0.3)])
        self.assertEqual(len(got), 2)


class TestDensify(unittest.TestCase):
    def test_interpolates_between_observations(self):
        dense = dict(tracks.densify([(0, (0.0, 0.0, 0.1, 0.1)), (10, (0.2, 0.0, 0.1, 0.1))], 0, 11))
        self.assertAlmostEqual(dense[5][0], 0.1, places=3)

    def test_covers_every_frame_of_the_span_after_the_last_observation(self):
        """The tail of a shot-extended moment used to render with NO mask.

        The forward hold released the box 0.5 s after the last detection and emitted nothing for the
        rest of the approved span, so the end of every shot-extended moment was uncovered — and the
        track's own end_frame came from its last keyframe, so it looked consistent to every gate."""
        dense = dict(tracks.densify([(0, (0.1, 0.1, 0.1, 0.1))], 0, 300))
        self.assertEqual(len(dense), 300)
        self.assertEqual(dense[299], dense[0])

    def test_the_two_directions_are_symmetric(self):
        """Holding backwards a long way and forwards only briefly was the asymmetry that hid it."""
        mid = dict(tracks.densify([(150, (0.2, 0.2, 0.1, 0.1))], 0, 300))
        self.assertEqual(len(mid), 300)
        self.assertEqual(mid[0], mid[150])
        self.assertEqual(mid[299], mid[150])

    def test_extends_backwards_to_the_moments_start(self):
        """A shot-extended moment begins before anything was detected in it."""
        dense = dict(tracks.densify([(50, (0.1, 0.1, 0.1, 0.1))], 0, 60))
        self.assertIn(0, dense)
        self.assertEqual(dense[0], dense[50])

    def test_interpolation_is_unchanged_by_the_moving_index(self):
        """Many observations, checked against the straightforward rescan the loop replaced."""
        obs = [(f, (f / 100.0, 0.0, 0.1, 0.1)) for f in range(0, 100, 7)]
        dense = dict(tracks.densify(obs, 0, 99))
        for frame in range(1, 99):
            lo = max(o for o in obs if o[0] <= frame)
            hi = min((o for o in obs if o[0] > frame), default=None)
            if hi is None:
                continue
            t = (frame - lo[0]) / float(hi[0] - lo[0])
            self.assertAlmostEqual(dense[frame][0], lo[1][0] + t * (hi[1][0] - lo[1][0]), places=9)

    def test_no_observations_is_empty(self):
        self.assertEqual(tracks.densify([], 0, 100), [])


class TestKeyframes(unittest.TestCase):
    def test_a_still_box_costs_two_keyframes(self):
        dense = [(f, (0.1, 0.1, 0.2, 0.2)) for f in range(200)]
        self.assertEqual(len(tracks.keyframes(dense)), 2)

    def test_first_and_last_are_always_kept(self):
        """The first because the mask must be right on the frame it appears; the last because
        releasing early would leave the subject uncovered."""
        dense = [(f, (0.1 + f * 0.001, 0.1, 0.2, 0.2)) for f in range(100)]
        keys = tracks.keyframes(dense)
        self.assertEqual(keys[0][0], 0)
        self.assertEqual(keys[-1][0], 99)

    def test_compresses_a_moving_box(self):
        dense = [(f, (0.1 + f * 0.0005, 0.1, 0.2, 0.2)) for f in range(600)]
        self.assertLess(len(tracks.keyframes(dense)), 120)


# Real box sequences from engine/judged_labels.json, kept verbatim. Reconstructed as runs of
# consecutive judged detections one 12-frame stride apart whose boxes overlap — which is what
# moments.group_detections would have associated into one track.
#
# A still subject the detector held rock steady for 21 samples. Instability 0.010.
# REAL TRACKS, reconstructed from engine/judged_labels.json the way moments.group_detections would
# have associated them: same set and label, one box per frame (merge_overlapping + union_box), a gap of
# at most (MAX_MISSED_SAMPLES + 1) strides, and IoU > 0 against the track's last box. 363 detections
# give 157 tracks, 34 of them with three or more observations. These six are the ones the threshold is
# derived from, and the "judged" count is what a person said about each detection by eye.

# Near-stationary. pos_sopranos_b, BUTTOCKS_EXPOSED, eight samples. Instability 0.008.
REAL_STEADY = [(17916, (0.5281, 0.1889, 0.0969, 0.2361)), (17928, (0.5297, 0.1917, 0.0906, 0.2361)),
               (17940, (0.5297, 0.1944, 0.0906, 0.2333)), (17952, (0.5297, 0.1889, 0.0922, 0.2417)),
               (17964, (0.5297, 0.1917, 0.0922, 0.2389)), (17976, (0.5297, 0.1889, 0.0922, 0.2389)),
               (17988, (0.5297, 0.1861, 0.0938, 0.2417)), (18000, (0.5312, 0.1889, 0.0922, 0.2389))]
# A subject moving steadily down the frame over six samples (cln_dora, BUTTOCKS_EXPOSED). Coherent
# motion throughout, so instability is EXACTLY 0.000 — the bare acceleration measure read 0.119 here.
REAL_MOVING = [(13776, (0.2672, 0.7083, 0.1016, 0.1139)), (13788, (0.2672, 0.725, 0.0984, 0.1139)),
               (13800, (0.2609, 0.7528, 0.1031, 0.1194)), (13812, (0.25, 0.7694, 0.1047, 0.1194)),
               (13824, (0.2453, 0.8, 0.1078, 0.1167)), (13836, (0.2313, 0.8528, 0.1156, 0.1306))]
# THE WORST REAL TRACK THE DETECTOR WAS RIGHT ABOUT, and therefore the number the threshold has to
# clear. pos_americanpie, FEMALE_BREAST_EXPOSED, five samples across three missed ones, all five
# judged TRUE. Instability 0.209 — the maximum over all eight all-true tracks in the store.
REAL_APPROVED = [(7476, (0.3688, 0.4194, 0.0781, 0.1444)), (7512, (0.3578, 0.4139, 0.0781, 0.1472)),
                 (7536, (0.3469, 0.4528, 0.0750, 0.1417)), (7560, (0.3422, 0.4444, 0.0750, 0.1472)),
                 (7584, (0.3422, 0.4500, 0.0766, 0.1444))]
# THE ONE REAL TRACK THIS TRIGGER CATCHES THAT ESCALATE_AREA DOES NOT. cln_castaway,
# MALE_GENITALIA_EXPOSED, four samples: the box balloons from 0.12x0.36 to 0.48x0.625 for a single
# sample and collapses back. Instability 0.607; peak padded area 0.3232, UNDER the 0.40 area limit.
# All four detections were judged false, so this is evidence that the trigger is reachable on real
# geometry, not evidence that it has ever rescued a real region.
REAL_BALLOON = [(32988, (0.4922, 0.2750, 0.1203, 0.3611)),
                (33000, (0.4906, 0.0000, 0.4812, 0.6250)),
                (33012, (0.4922, 0.2722, 0.1125, 0.3611)),
                (33024, (0.4906, 0.2556, 0.1203, 0.3722))]
# The worst track in the whole store: cln_50firstdates, FEMALE_BREAST_EXPOSED, the box collapsing from
# 0.69x0.39 to 0.13x0.19 and back, twice, then jumping to the far right of the frame. Instability
# 0.888, 0 of 5 judged true. Its peak padded area is 0.6295, so ESCALATE_AREA catches it too.
REAL_THRASH = [(612, (0.1750, 0.5111, 0.6937, 0.3945)), (624, (0.1953, 0.5028, 0.6547, 0.3917)),
               (648, (0.1922, 0.6472, 0.1328, 0.1889)), (660, (0.2062, 0.5250, 0.5641, 0.3305)),
               (672, (0.7156, 0.5056, 0.0688, 0.1250))]

BOX = (0.12, 0.20)
DIAGONAL = (BOX[0] ** 2 + BOX[1] ** 2) ** 0.5


def samples(fn, n=8, stride=12):
    """[(frame, box)] for a synthetic track, one entry per sampled frame."""
    return [(i * stride, fn(i)) for i in range(n)]


def orbit(radius, deg_per_sample, box=BOX, stride=12):
    """A box whose centre travels a circle — the shape bare acceleration could not tell from thrash.

    Parametrised in degrees PER SAMPLE rather than per second because that is what the measure sees;
    at this pipeline's 2 fps sampling, 45 degrees per sample is a full revolution in four seconds."""
    import math
    step = math.radians(deg_per_sample)
    n = max(6, int(round(2 * math.pi / step)) + 1)
    return [(i * stride, (0.5 + radius * math.cos(i * step) - box[0] / 2.0,
                          0.5 + radius * math.sin(i * step) - box[1] / 2.0) + box)
            for i in range(n)]


class TestInstability(unittest.TestCase):
    """The measure that decides whether a box can be followed at all.

    It replaced one that could not fire. MEASURED 2026-09-24: jitter() was handed the SMOOTHED,
    DENSIFIED track, so the exponential smoother had already removed the frame-to-frame instability it
    existed to detect, and linear interpolation divided whatever survived by the 12-frame stride. On
    the 136 real adjacent-sample box pairs in the judged store its median was 0.00064 and its maximum
    0.029, against a limit of 0.09.

    AND THEN THE REPLACEMENT WAS WRONG IN THE OTHER DIRECTION, which is what the reversal gate is for.
    Bare acceleration cannot tell an arc from a thrash, so an ordinary four-second circling shot scored
    0.655 against the 0.50 limit and would have blacked out the whole shot — the whole shot, because
    propagate_to_shot extends a moment to its shot bounds. The tests below hold both ends: every smooth
    trajectory reads zero at every speed and curvature, and the two real incoherent tracks still
    fire."""

    def test_the_defect_it_replaced_could_not_have_fired(self):
        """The whole reason the measurement moved, pinned so it cannot come back. REAL_BALLOON is fed
        through build_track's own pipeline — smooth() then densify() — and the old per-frame centre
        movement over that dense track comes out two orders of magnitude below the old 0.09 limit,
        while the same observations measured raw are over the new one."""
        smoothed, prev = [], None
        for frame, box in REAL_BALLOON:
            prev = tracks.smooth(prev, box)
            smoothed.append((frame, prev))
        dense = tracks.densify(smoothed, REAL_BALLOON[0][0], REAL_BALLOON[-1][0] + 12)
        moves = [((tracks.centre(b)[0] - tracks.centre(a)[0]) ** 2
                  + (tracks.centre(b)[1] - tracks.centre(a)[1]) ** 2) ** 0.5
                 for (_f0, a), (_f1, b) in zip(dense, dense[1:])]
        old_measure = sum(moves) / len(moves)
        self.assertLess(old_measure, 0.01)
        self.assertGreaterEqual(tracks.instability(REAL_BALLOON), tracks.ESCALATE_ACCEL)

    def test_constant_velocity_scores_zero_at_every_speed(self):
        """A fast pan is perfectly trackable — the box moves a long way per sample and interpolation
        follows it exactly. A measure that fired on speed would black out every chase scene."""
        for per_sample in (0.02, 0.05, 0.10, 0.20):
            got = tracks.instability(samples(lambda i: (0.05 + per_sample * i, 0.4) + BOX, n=5))
            self.assertAlmostEqual(got, 0.0, places=9, msg="%.2f/sample" % per_sample)

    def test_a_box_alternating_between_two_subjects_scores_by_their_separation(self):
        """The failure the trigger is for. The interpolated path runs through picture the subject was
        never in, so the box is wrong on most frames of the span."""
        for diagonals, expect in ((0.5, 1.0), (1.0, 2.0), (2.0, 4.0)):
            got = tracks.instability(samples(
                lambda i: (0.3 + (diagonals * DIAGONAL if i % 2 else 0.0), 0.4) + BOX))
            self.assertAlmostEqual(got, expect, places=3)

    def test_a_missed_sample_does_not_read_as_a_jump(self):
        """group_detections tolerates up to MAX_MISSED_SAMPLES inside a shot, so observations can be
        two or three strides apart. A plain second difference would score 0.086 on this constant
        velocity purely because of the gap; the velocity form scores zero."""
        even = [(0, (0.10, 0.4) + BOX), (12, (0.12, 0.4) + BOX), (24, (0.14, 0.4) + BOX)]
        gapped = [(0, (0.10, 0.4) + BOX), (12, (0.12, 0.4) + BOX), (36, (0.16, 0.4) + BOX)]
        self.assertAlmostEqual(tracks.instability(even), 0.0, places=9)
        self.assertAlmostEqual(tracks.instability(gapped), 0.0, places=9)

    def test_it_is_scaled_by_the_box_and_not_by_the_frame(self):
        """A jump of 0.05 is nothing for a box half the picture wide and a different subject entirely
        for a box 0.05 across, so the same absolute movement must not score the same."""
        small = samples(lambda i: (0.4 + (0.05 if i % 2 else 0.0), 0.4, 0.04, 0.05))
        large = samples(lambda i: (0.2 + (0.05 if i % 2 else 0.0), 0.2, 0.50, 0.60))
        self.assertGreater(tracks.instability(small), 10 * tracks.instability(large))

    def test_fewer_than_three_observations_is_no_evidence_rather_than_zero_risk(self):
        """Two points describe a velocity and no acceleration. Escalating for want of evidence would
        black out a picture on no evidence at all, so it returns 0.0 and the trigger stays quiet."""
        self.assertEqual(tracks.instability([]), 0.0)
        self.assertEqual(tracks.instability([(0, (0.3, 0.4) + BOX)]), 0.0)
        self.assertEqual(tracks.instability([(0, (0.3, 0.4) + BOX), (12, (0.9, 0.4) + BOX)]), 0.0)

    def test_the_real_numbers_it_was_calibrated_against(self):
        """MEASURED on engine/judged_labels.json, and the threshold is only defensible if these hold:
        every real track the detector was RIGHT about is well below it, and the real incoherent ones
        are above. Of the 34 tracks with three or more observations, the 8 whose every detection was
        judged true have median 0.000 and maximum 0.209 (REAL_APPROVED is that maximum). REAL_BALLOON
        reads 0.607 and REAL_THRASH 0.888, both 0 of n judged true. So 0.50 sits 2.4x above the worst
        real track that was right and 1.2x below the worst real one that was not."""
        self.assertAlmostEqual(tracks.instability(REAL_STEADY), 0.0082, places=4)
        self.assertAlmostEqual(tracks.instability(REAL_APPROVED), 0.2092, places=4)
        self.assertAlmostEqual(tracks.instability(REAL_BALLOON), 0.6072, places=4)
        self.assertAlmostEqual(tracks.instability(REAL_THRASH), 0.8883, places=4)
        self.assertLess(tracks.instability(REAL_APPROVED), tracks.ESCALATE_ACCEL / 2.0)
        self.assertGreater(tracks.instability(REAL_BALLOON), tracks.ESCALATE_ACCEL)

    def test_a_real_subject_moving_steadily_scores_exactly_zero(self):
        """REAL_MOVING is the run the bare acceleration measure scored highest among trackable ones,
        0.119: a subject walking down the frame over six samples, accelerating the whole way and
        followable the whole way. Under the gate it is 0.000, which is the honest answer — there is
        nothing unstable about it at all, and the old 0.119 was measuring the walk."""
        self.assertEqual(tracks.instability(REAL_MOVING), 0.0)

    def test_no_smooth_trajectory_fires_up_to_a_quarter_turn_per_sample(self):
        """THE DEFECT THE GATE FIXES, measured across the space rather than at one point. Before it, a
        subject's box orbiting the frame centre at radius 0.25 scored 0.135 at a nine-second
        revolution, 0.300 at six, 0.655 at four and 2.236 at two — so ordinary circling coverage
        blacked out its own shot. Consecutive displacements of anything being followed point the same
        way, so every one of these is now exactly zero."""
        for radius in (0.15, 0.25, 0.35):
            for deg in (5, 10, 20, 30, 45, 60, 75, 89, 90):
                self.assertEqual(tracks.instability(orbit(radius, deg)), 0.0,
                                 "r=%.2f %d deg/sample" % (radius, deg))

    def test_and_a_QUARTER_TURN_PER_SAMPLE_IS_THE_LIMIT_stated_rather_than_hidden(self):
        """MEASURED: the gate holds up to and including 90 degrees of turn per sample and breaks at 91,
        which is not a tuning artefact — chord directions on a circle differ by exactly the angular
        step, so the dot product changes sign at a quarter turn.

        90 degrees per sample is four samples per revolution, and at the 2 fps this pipeline samples at
        that is a FULL REVOLUTION IN TWO SECONDS. Past it the samples of an orbit are genuinely
        indistinguishable from a box hopping between three places — it is below Nyquist for the motion,
        so no measure reading only these samples can separate them. That is a limit of the sampling
        rate, not of this function, and it is asserted here so nobody later reads the test above as a
        claim of total immunity."""
        self.assertEqual(tracks.instability(orbit(0.15, 90)), 0.0)
        self.assertGreaterEqual(tracks.instability(orbit(0.15, 91)), tracks.ESCALATE_ACCEL)

    def test_one_direction_change_is_an_event_and_not_a_pattern(self):
        """A subject who walks left and then right reverses once, and that is motion. MIN_REVERSALS
        makes the claim a claim about a PATTERN: one reversal is left to smooth() and to the area
        trigger, two is a box that is not following one subject. Without this, a whip-pan onset in a
        four-observation track fired."""
        for speed in (0.05, 0.10, 0.20):
            path, x, d = [], 0.35, 1
            for i in range(8):
                path.append((i * 12, (x, 0.4) + BOX))
                if i == 4:
                    d = -1
                x += d * speed
            self.assertEqual(tracks.instability(path), 0.0, "%.2f/sample" % speed)

    def test_the_pattern_requirement_is_a_floor_and_not_a_ceiling(self):
        """Two reversals is enough — it must not need the whole track to thrash, or a box that loses
        its subject halfway through a long shot would read as fine."""
        alternating = samples(lambda i: (0.3 + (0.6 * DIAGONAL if i % 2 else 0.0), 0.4) + BOX, n=5)
        self.assertGreaterEqual(tracks.instability(alternating), tracks.ESCALATE_ACCEL)
        self.assertEqual(tracks.instability(alternating, min_reversals=99), 0.0)

    def test_a_wobble_smaller_than_the_motion_is_not_a_reversal(self):
        """The gate is about direction, not amplitude, and that falls out correctly: a detector wobble
        riding on a drift larger than itself never reverses the displacement, so it scores zero. At
        +-0.01 and +-0.02 on a 0.03/sample drift the bare measure read 0.126 and 0.253."""
        for amp in (0.01, 0.02):
            drift = samples(lambda i: (0.2 + 0.03 * i + (amp if i % 2 else 0.0),
                                       0.4 + (amp if i % 2 else 0.0)) + BOX, n=9)
            self.assertEqual(tracks.instability(drift), 0.0, "+-%.2f" % amp)


class TestEscalation(unittest.TestCase):
    def test_a_huge_mask_becomes_a_blackout(self):
        """A rectangle covering most of the picture is a blackout drawn badly."""
        dense = [(f, (0.02, 0.02, 0.95, 0.95)) for f in range(10)]
        esc, why = tracks.should_escalate(dense, [])
        self.assertTrue(esc)
        self.assertIn("blackout drawn badly", why)

    def test_an_unstable_track_becomes_a_blackout(self):
        """Following a track the tracker does not really have puts the box in the wrong place most
        frames, which is worse than blacking out and saying so.

        REWRITTEN 2026-09-24. It used to hand should_escalate an alternating DENSE track, which is a
        shape build_track cannot produce — densify interpolates, so a dense track never alternates
        frame to frame — and the assertion passed only because the fixture was impossible. The
        instability is now measured where it exists, on the raw per-sample observations, and the
        fixture is a real run out of the judged store.

        THE DENSE TRACK HERE IS DELIBERATELY SMALL, at 4.5% of the picture, so the area trigger cannot
        be what fires. REAL_BALLOON's own padded track peaks at 0.3232 — under ESCALATE_AREA — which is
        the whole reason this trigger exists: it is the one real track in the store that the area limit
        does not already catch."""
        dense = [(f, (0.45, 0.20, 0.15, 0.30)) for f in range(33000, 33036)]
        peak = max(b[2] * b[3] for _f, b in dense)
        self.assertLess(peak, tracks.ESCALATE_AREA)
        esc, why = tracks.should_escalate(dense, REAL_BALLOON)
        self.assertTrue(esc)
        self.assertIn("not following one subject", why)
        self.assertIn("reverses its own motion", why)

    def test_the_one_real_track_this_trigger_adds_over_the_area_limit(self):
        """The trigger's entire justification, asserted on real data rather than argued. REAL_BALLOON
        put through build_track's own pipeline — smooth, densify, pad, enforce_min — peaks at 32.3% of
        the picture, under the 40% area limit, so without this trigger nothing catches it. It is not a
        rescue: all four of those detections were judged false. It is proof the trigger is REACHABLE on
        real geometry, which is exactly what ESCALATE_JITTER never was."""
        merged, prev = [], None
        for frame, box in REAL_BALLOON:
            prev = tracks.smooth(prev, box)
            merged.append((frame, prev))
        dense = tracks.densify(merged, REAL_BALLOON[0][0], REAL_BALLOON[-1][0] + 12)
        dense = [(f, tracks.enforce_min(tracks.pad(b, tracks.PAD_FRACTION))) for f, b in dense]
        peak = max(b[2] * b[3] for _f, b in dense)
        self.assertAlmostEqual(peak, 0.3232, places=4)
        self.assertLess(peak, tracks.ESCALATE_AREA)
        self.assertTrue(tracks.should_escalate(dense, REAL_BALLOON)[0])

    def test_and_the_worst_real_track_of_all_would_have_been_caught_anyway(self):
        """Said out loud so the evidence is not oversold. REAL_THRASH scores 0.888, the highest in the
        store — and its padded track reaches 63% of the picture, so ESCALATE_AREA catches it with or
        without this measure. One real track, not two, is what this trigger adds."""
        merged, prev = [], None
        for frame, box in REAL_THRASH:
            prev = tracks.smooth(prev, box)
            merged.append((frame, prev))
        dense = tracks.densify(merged, REAL_THRASH[0][0], REAL_THRASH[-1][0] + 12)
        dense = [(f, tracks.enforce_min(tracks.pad(b, tracks.PAD_FRACTION))) for f, b in dense]
        self.assertGreater(max(b[2] * b[3] for _f, b in dense), tracks.ESCALATE_AREA)

    def test_a_real_approved_track_is_left_alone(self):
        """pos_americanpie, five samples, all five judged TRUE, and the worst all-true track in the
        store at 0.209. Escalating it would blacken footage Adam approved as a box, and he cannot veto
        that: the track does not exist until Pass 2 builds it during the render."""
        dense = [(f, (0.34, 0.42, 0.10, 0.18)) for f in range(7476, 7596)]
        self.assertFalse(tracks.should_escalate(dense, REAL_APPROVED)[0])

    def test_a_normal_track_does_not_escalate(self):
        dense = [(f, (0.2 + f * 0.0005, 0.3, 0.12, 0.16)) for f in range(100)]
        self.assertFalse(tracks.should_escalate(dense, REAL_STEADY)[0])

    def test_the_worst_real_trackable_run_is_left_alone(self):
        """A subject moving steadily down the frame is exactly what the mask is for. Escalating it
        would blacken footage Adam approved as a box, and he cannot veto that: the track does not
        exist until Pass 2 builds it during the render."""
        dense = [(f, (0.25, 0.70, 0.11, 0.13)) for f in range(13776, 13848)]
        self.assertFalse(tracks.should_escalate(dense, REAL_MOVING)[0])

    def test_the_raw_observations_are_not_optional(self):
        """The entire history of this function is a caller that did not pass them and so got a
        trigger that silently never fired. A TypeError is the loud version of that."""
        dense = [(f, (0.2, 0.3, 0.12, 0.16)) for f in range(10)]
        with self.assertRaises(TypeError):
            tracks.should_escalate(dense)

    def test_every_escalation_carries_a_reason(self):
        """It has to surface in review rather than surprising Adam in the finished file."""
        t = tracks.build_track({"id": "m", "start_frame": 0, "end_frame": 24},
                               [(0, [(0.02, 0.02, 0.95, 0.95)])], "24/1", 12)
        self.assertTrue(t["escalated_to_blackout"])
        self.assertTrue(t["escalation_reason"])


class TestBuildTrack(unittest.TestCase):
    def test_produces_keyframes_not_per_frame_boxes(self):
        samples = [(f, [(0.3 + f * 0.0004, 0.3, 0.1, 0.15)]) for f in range(0, 240, 12)]
        t = tracks.build_track({"id": "m", "start_frame": 0, "end_frame": 240}, samples,
                               "24000/1001", 12)
        self.assertLess(len(t["keyframes"]), 60)
        self.assertGreater(len(t["keyframes"]), 1)

    def test_boxes_are_padded_relative_to_the_detection(self):
        t = tracks.build_track({"id": "m", "start_frame": 0, "end_frame": 24},
                               [(0, [(0.4, 0.4, 0.1, 0.1)])], "24/1", 12)
        k = t["keyframes"][0]
        self.assertLess(k["x"], 0.4)
        self.assertGreater(k["w"], 0.1)

    def test_manual_flag_defaults_false_so_nothing_claims_to_be_a_human_edit(self):
        t = tracks.build_track({"id": "m", "start_frame": 0, "end_frame": 24},
                               [(0, [(0.4, 0.4, 0.1, 0.1)])], "24/1", 12)
        self.assertFalse(t["keyframes"][0]["manual"])

    def test_no_samples_yields_an_empty_track_not_a_crash(self):
        t = tracks.build_track({"id": "m", "start_frame": 0, "end_frame": 24}, [], "24/1", 12)
        self.assertEqual(t["keyframes"], [])


if __name__ == "__main__":
    unittest.main()
