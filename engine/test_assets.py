"""Tests for assets.py — the review assets, all cut from what Pass 1 already produced."""
import unittest

import assets

SAMPLED = [(f, "/frames/%d.jpg" % f) for f in range(0, 480, 12)]


def moment(a, b, boxes=None, peak=None):
    m = {"id": "m1", "start_frame": a, "end_frame": b, "coarse_boxes": boxes or []}
    if peak is not None:
        m["peak_frame"] = peak
    return m


class TestNearestSampled(unittest.TestCase):
    def test_snaps_to_the_closest_extracted_frame(self):
        """Moment bounds are SOURCE frames but only every Nth was extracted, so every lookup snaps."""
        self.assertEqual(assets.nearest_sampled(61, SAMPLED)[0], 60)
        self.assertEqual(assets.nearest_sampled(66, SAMPLED)[0], 60)
        self.assertEqual(assets.nearest_sampled(67, SAMPLED)[0], 72)

    def test_empty_is_none_not_an_exception(self):
        self.assertIsNone(assets.nearest_sampled(10, []))


class TestFilmstrip(unittest.TestCase):
    def test_spreads_across_the_moment(self):
        got = [f for f, _ in assets.filmstrip_frames(moment(0, 96), SAMPLED, 8)]
        self.assertEqual(got, [0, 12, 24, 36, 48, 60, 72, 84])

    def test_uses_the_moments_own_span_not_the_shots(self):
        """A shot-extended moment would otherwise show mostly frames the detector never fired on."""
        got = [f for f, _ in assets.filmstrip_frames(moment(240, 300), SAMPLED, 4)]
        self.assertTrue(all(240 <= f < 300 for f in got), got)

    def test_short_moment_returns_what_exists(self):
        got = assets.filmstrip_frames(moment(0, 24), SAMPLED, 8)
        self.assertEqual(len(got), 2)

    def test_a_moment_with_no_sampled_frames_still_gets_one(self):
        """A language moment can be shorter than the sampling interval; it still needs a card."""
        got = assets.filmstrip_frames(moment(5, 7), SAMPLED, 8)
        self.assertEqual(len(got), 1)

    def test_never_duplicates(self):
        got = [f for f, _ in assets.filmstrip_frames(moment(0, 36), SAMPLED, 8)]
        self.assertEqual(len(got), len(set(got)))


class TestDrawbox(unittest.TestCase):
    def test_boxes_are_outlined_not_filled(self):
        """The card has to show what is UNDER the proposed mask; a solid black rectangle at review
        time would tell Adam nothing about whether the box is in the right place."""
        vf = assets.build_drawbox_filter([(0.2, 0.3, 0.1, 0.1)], 640, 360)
        self.assertIn("t=", vf)
        self.assertNotIn("t=fill", vf)

    def test_maps_through_the_active_area(self):
        """Boxes are normalised to the active picture area, so a letterboxed film maps correctly."""
        vf = assets.build_drawbox_filter([(0.0, 0.0, 1.0, 1.0)], 3840, 2160,
                                         active=(3840, 1600, 0, 280))
        self.assertIn("y=280", vf)
        self.assertIn("h=1600", vf)

    def test_no_boxes_means_no_filter(self):
        """Language moments carry no boxes; passing an empty -vf would still cost a re-encode."""
        self.assertIsNone(assets.build_drawbox_filter([], 640, 360))

    def test_degenerate_box_still_draws_something_visible(self):
        vf = assets.build_drawbox_filter([(0.5, 0.5, 0.0, 0.0)], 640, 360)
        self.assertIn("w=1", vf)
        self.assertIn("h=1", vf)


class TestPreview(unittest.TestCase):
    def test_span_includes_pre_and_post_roll(self):
        start, dur = assets.preview_span(moment(240, 480), "24/1", pre=2.0, post=2.0)
        self.assertAlmostEqual(start, 8.0)
        self.assertAlmostEqual(dur, 14.0)

    def test_never_starts_before_zero(self):
        start, _d = assets.preview_span(moment(0, 24), "24/1")
        self.assertEqual(start, 0.0)

    def test_cuts_from_the_proxy_and_re_encodes(self):
        """A stream copy can only cut on a keyframe, which at proxy GOP sizes would drift the start
        by up to a second and show the wrong moment."""
        cmd = assets.build_preview_command("ffmpeg", "/p.mp4", "/o.mp4", 10.0, 5.0)
        self.assertIn("/p.mp4", cmd)
        self.assertIn("libx264", cmd)
        self.assertNotIn("copy", cmd)

    def test_seek_is_before_the_input(self):
        """Output seeking decodes from frame 0 — measured 42x more expensive."""
        cmd = assets.build_preview_command("ffmpeg", "/p.mp4", "/o.mp4", 10.0, 5.0)
        self.assertLess(cmd.index("-ss"), cmd.index("-i"))


class TestAssetPlan(unittest.TestCase):
    def test_plans_a_representative_a_strip_and_a_preview(self):
        a, cmds = assets.build_moment_assets(
            moment(0, 96, [(0.2, 0.3, 0.1, 0.1)], peak=36), SAMPLED, "/out", "24/1",
            proxy=None, frame_size=(640, 360), run=False)
        self.assertTrue(a["representative"])
        self.assertEqual(len(a["filmstrip"]), 8)
        self.assertEqual(len(cmds), 9)

    def test_no_proxy_means_no_preview_rather_than_a_broken_path(self):
        a, _c = assets.build_moment_assets(moment(0, 96), SAMPLED, "/out", "24/1",
                                           proxy="/nope.mp4", frame_size=(640, 360), run=False)
        self.assertIsNone(a["preview"])


if __name__ == "__main__":
    unittest.main()
