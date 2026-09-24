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


class TestEscalation(unittest.TestCase):
    def test_a_huge_mask_becomes_a_blackout(self):
        """A rectangle covering most of the picture is a blackout drawn badly."""
        dense = [(f, (0.02, 0.02, 0.95, 0.95)) for f in range(10)]
        esc, why = tracks.should_escalate(dense)
        self.assertTrue(esc)
        self.assertIn("blackout drawn badly", why)

    def test_an_unstable_track_becomes_a_blackout(self):
        """Following a track the tracker does not really have puts the box in the wrong place most
        frames, which is worse than blacking out and saying so."""
        dense = [(f, (0.1 + (f % 2) * 0.4, 0.1, 0.1, 0.1)) for f in range(20)]
        esc, why = tracks.should_escalate(dense)
        self.assertTrue(esc)
        self.assertIn("unstable", why)

    def test_a_normal_track_does_not_escalate(self):
        dense = [(f, (0.2 + f * 0.0005, 0.3, 0.12, 0.16)) for f in range(100)]
        self.assertFalse(tracks.should_escalate(dense)[0])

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
