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


class TestCommands(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def _build(self, t, start=0, end=200, rate="24/1"):
        return masks.build_mask_filter(t, (640, 360, 0, 0), rate, start, end,
                                       os.path.join(self.tmp, "c.txt"))

    def test_every_track_is_told_to_disappear(self):
        """A box never told to hide stays painted for the rest of the segment — the most visible
        possible failure."""
        _f, cmds = self._build([track("a", 12, 48)])
        self.assertTrue(any("black@0" in c for _t, c in cmds))

    def test_times_use_the_midpoint_rule(self):
        """sendcmd applies at the first frame whose pts >= T, so targeting frame k means a time in
        (pts(k-1), pts(k)]. Measured: frame 12 at 24 fps is 0.479167."""
        _f, cmds = self._build([track("a", 12, 48)])
        self.assertAlmostEqual(cmds[0][0], (12 - 0.5) / 24.0, places=6)

    def test_a_blackout_uses_zero_geometry_for_full_frame(self):
        """w=0:h=0 means full width/height in drawbox, which is exactly what a blackout is."""
        _f, cmds = self._build([track("a", 0, 48, escalate=True)])
        self.assertTrue(any(" w 0," in c and " h 0," in c for _t, c in cmds))

    def test_a_clean_segment_costs_no_filter_at_all(self):
        f, cmds = self._build([track("a", 500, 600)], start=0, end=200)
        self.assertEqual(f, "")
        self.assertEqual(cmds, [])

    def test_commands_are_time_ordered(self):
        _f, cmds = self._build([track("a", 12, 48), track("b", 6, 90), track("c", 100, 140)])
        times = [t for t, _c in cmds]
        self.assertEqual(times, sorted(times))

    def test_hidden_instances_are_not_zero_sized(self):
        """An instance must exist from the start so sendcmd can address it, but w=0 would mean
        FULL WIDTH — so the hidden state is a transparent 1x1, not a zero."""
        chain = masks.build_filter_chain(2)
        self.assertIn("w=1:h=1", chain)
        self.assertIn("black@0", chain)
        self.assertEqual(chain.count("drawbox@"), 2)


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
