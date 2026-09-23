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
        dense = dict(tracks.densify([(0, (0.0, 0.0, 0.1, 0.1)), (10, (0.2, 0.0, 0.1, 0.1))],
                                    0, 11, 10, 0))
        self.assertAlmostEqual(dense[5][0], 0.1, places=3)

    def test_holds_after_the_last_observation(self):
        """A detector dropping out for a third of a second would otherwise flash the mask off."""
        dense = dict(tracks.densify([(0, (0.1, 0.1, 0.1, 0.1))], 0, 30, 12, hold_frames=12))
        self.assertIn(12, dense)
        self.assertNotIn(13, dense)

    def test_extends_backwards_to_the_moments_start(self):
        """A shot-extended moment begins before anything was detected in it."""
        dense = dict(tracks.densify([(50, (0.1, 0.1, 0.1, 0.1))], 0, 60, 12, 12))
        self.assertIn(0, dense)
        self.assertEqual(dense[0], dense[50])

    def test_no_observations_is_empty(self):
        self.assertEqual(tracks.densify([], 0, 100, 12, 12), [])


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
