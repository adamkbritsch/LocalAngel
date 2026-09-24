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
REAL_STEADY = [(17916, (0.5281, 0.1889, 0.0969, 0.2361)), (17928, (0.5297, 0.1917, 0.0906, 0.2361)),
               (17940, (0.5297, 0.1944, 0.0906, 0.2333)), (17952, (0.5297, 0.1889, 0.0922, 0.2417)),
               (17964, (0.5297, 0.1917, 0.0922, 0.2389)), (17976, (0.5297, 0.1889, 0.0922, 0.2389)),
               (17988, (0.5297, 0.1861, 0.0938, 0.2417)), (18000, (0.5312, 0.1889, 0.0922, 0.2389))]
# The WORST real run that was still trackable: a subject moving steadily down the frame over six
# samples (cln_dora, BUTTOCKS_EXPOSED). Instability 0.119 — the maximum over all 23 trackable runs.
REAL_MOVING = [(13776, (0.2672, 0.7083, 0.1016, 0.1139)), (13788, (0.2672, 0.725, 0.0984, 0.1139)),
               (13800, (0.2609, 0.7528, 0.1031, 0.1194)), (13812, (0.25, 0.7694, 0.1047, 0.1194)),
               (13824, (0.2453, 0.8, 0.1078, 0.1167)), (13836, (0.2313, 0.8528, 0.1156, 0.1306))]
# The one real run in the store that IS the failure: cln_castaway, MALE_GENITALIA_EXPOSED, the box
# lurching from a large region at the top right to a narrow one centre-left and staying there. All
# three detections were judged false. Instability 0.946.
REAL_MISTRACKED = [(33000, (0.5312, 0.0, 0.4406, 0.3417)), (33012, (0.4922, 0.2722, 0.1125, 0.3611)),
                   (33024, (0.4906, 0.2556, 0.1203, 0.3722))]

BOX = (0.12, 0.20)
DIAGONAL = (BOX[0] ** 2 + BOX[1] ** 2) ** 0.5


def samples(fn, n=8, stride=12):
    """[(frame, box)] for a synthetic track, one entry per sampled frame."""
    return [(i * stride, fn(i)) for i in range(n)]


class TestInstability(unittest.TestCase):
    """The measure that decides whether a box can be followed at all.

    It replaced one that could not fire. MEASURED 2026-09-24: jitter() was handed the SMOOTHED,
    DENSIFIED track, so the exponential smoother had already removed the frame-to-frame instability it
    existed to detect, and linear interpolation divided whatever survived by the 12-frame stride. On
    the 136 real adjacent-sample box pairs in the judged store its median was 0.00064 and its maximum
    0.029, against a limit of 0.09."""

    def test_the_defect_it_replaced_could_not_have_fired(self):
        """The whole reason the measurement moved, pinned so it cannot come back. The real mistracked
        run is fed through build_track's own pipeline — smooth() then densify() — and the old
        per-frame centre movement over that dense track comes out an order of magnitude below the old
        0.09 limit, while the same observations measured raw are over the new one."""
        smoothed, prev = [], None
        for frame, box in REAL_MISTRACKED:
            prev = tracks.smooth(prev, box)
            smoothed.append((frame, prev))
        dense = tracks.densify(smoothed, 33000, 33036)
        moves = [((tracks.centre(b)[0] - tracks.centre(a)[0]) ** 2
                  + (tracks.centre(b)[1] - tracks.centre(a)[1]) ** 2) ** 0.5
                 for (_f0, a), (_f1, b) in zip(dense, dense[1:])]
        old_measure = sum(moves) / len(moves)
        self.assertLess(old_measure, 0.01)
        self.assertGreaterEqual(tracks.instability(REAL_MISTRACKED), tracks.ESCALATE_ACCEL)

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
        """The threshold is only defensible if these hold: everything real that was trackable well
        below it, the one real failure well above. 23 trackable runs had median 0.019 and maximum
        0.119 (REAL_MOVING is that maximum); the failure is 0.946."""
        self.assertAlmostEqual(tracks.instability(REAL_STEADY), 0.0106, places=4)
        self.assertAlmostEqual(tracks.instability(REAL_MOVING), 0.119, places=3)
        self.assertAlmostEqual(tracks.instability(REAL_MISTRACKED), 0.946, places=3)
        self.assertLess(tracks.instability(REAL_MOVING), tracks.ESCALATE_ACCEL / 3.0)
        self.assertGreater(tracks.instability(REAL_MISTRACKED), tracks.ESCALATE_ACCEL * 1.8)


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
        fixture is the real mistracked run out of the judged store."""
        dense = [(f, (0.45, 0.20, 0.15, 0.30)) for f in range(33000, 33036)]
        esc, why = tracks.should_escalate(dense, REAL_MISTRACKED)
        self.assertTrue(esc)
        self.assertIn("unstable", why)
        self.assertIn("box-diagonals per sample", why)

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
