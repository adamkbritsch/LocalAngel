"""Tests for masks.py — the filter graph, verified against measured ffmpeg behaviour."""
import os
import tempfile
import unittest

import masks


def track(tid, a, b, box=(0.2, 0.3, 0.1, 0.15), escalate=False):
    return {"id": tid, "start_frame": a, "end_frame": b,
            "keyframes": [{"frame": a, "x": box[0], "y": box[1], "w": box[2], "h": box[3]}],
            "escalated_to_blackout": escalate}


class TestSlots(unittest.TestCase):
    def test_concurrency_is_the_peak_not_the_count(self):
        """Every instance costs a filter whether or not it is drawing, so a graph with one per
        moment would be enormous on a film with hundreds."""
        t = [track("a", 0, 48), track("b", 12, 60), track("c", 100, 140)]
        self.assertEqual(masks.concurrency(t), 2)

    def test_slots_are_reused_once_a_track_ends(self):
        t = [track("a", 0, 48), track("b", 100, 140), track("c", 200, 240)]
        slots = masks.assign_slots(t)
        self.assertEqual(max(s for s, _ in slots), 0, "sequential tracks should share one slot")

    def test_simultaneous_tracks_get_separate_slots(self):
        slots = masks.assign_slots([track("a", 0, 100), track("b", 10, 100)])
        self.assertEqual(sorted(s for s, _ in slots), [0, 1])

    def test_no_tracks_is_zero(self):
        self.assertEqual(masks.concurrency([]), 0)


class TestPixels(unittest.TestCase):
    def test_maps_through_the_active_area(self):
        """Boxes are normalised to the active picture, so a letterboxed film masks the picture and
        not the bars."""
        x, y, w, h = masks.to_pixels((0.0, 0.0, 1.0, 1.0), (3840, 1600, 0, 280))
        self.assertEqual((x, y, w, h), (0, 280, 3840, 1600))

    def test_never_emits_a_zero_dimension(self):
        """w=0 means FULL WIDTH in drawbox, so a rounded-down box would silently mask everything."""
        _x, _y, w, h = masks.to_pixels((0.5, 0.5, 0.0001, 0.0001), (3840, 2160, 0, 0))
        self.assertGreaterEqual(w, 1)
        self.assertGreaterEqual(h, 1)


class TestCarryOver(unittest.TestCase):
    def test_a_track_spanning_the_boundary_is_carried_in(self):
        """Only happens when a shot ran past the segment ceiling and was split mid-shot. Without
        this the mask simply would not be drawn in the second segment."""
        t = [track("a", 0, 500)]
        got = masks.carry_over(t, 200)
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["start_frame"], 200)
        self.assertEqual(got[0]["keyframes"][0]["frame"], 200)

    def test_a_track_wholly_inside_a_segment_is_not_carried(self):
        self.assertEqual(masks.carry_over([track("a", 210, 300)], 200), [])

    def test_a_finished_track_is_not_carried(self):
        self.assertEqual(masks.carry_over([track("a", 0, 150)], 200), [])



if __name__ == "__main__":
    unittest.main()
