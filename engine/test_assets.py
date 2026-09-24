"""Tests for assets.py — the review assets, all cut from what Pass 1 already produced."""
import os
import shutil
import subprocess
import tempfile
import unittest

import assets
import versions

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

    @staticmethod
    def _terms(vf):
        """The four iw/ih fractions out of one drawbox term."""
        import re
        got = {}
        for key, expr in re.findall(r"([xywh])=((?:max\(1\\,)?i[wh]\*[0-9.]+\)?)", vf):
            got[key] = float(re.search(r"i[wh]\*([0-9.]+)", expr).group(1))
        return got

    def test_maps_through_the_active_area(self):
        """Boxes are normalised to the active picture area, so a letterboxed film maps correctly."""
        vf = assets.build_drawbox_filter([(0.0, 0.0, 1.0, 1.0)], 3840, 2160,
                                         active=(3840, 1600, 0, 280))
        t = self._terms(vf)
        # The whole active area, expressed as a fraction of the FULL frame: the letterbox bar is
        # 280/2160 of the height and the picture is 1600/2160 of it.
        self.assertAlmostEqual(t["y"], 280 / 2160.0, places=5)
        self.assertAlmostEqual(t["h"], 1600 / 2160.0, places=5)

    def test_the_geometry_is_relative_so_it_lands_on_any_canvas(self):
        """It used to emit SOURCE pixels onto the 640x360 JPEG it is the only ever applied to.

        x=1920 on a 640-wide canvas put every review box off the picture, on every film, which an
        argv assertion cannot see. Relative geometry resolves against whatever is actually drawn on,
        so the same filter is correct at both sizes — which is the property that was missing."""
        vf = assets.build_drawbox_filter([(0.5, 0.25, 0.1, 0.2)], 3840, 2160,
                                         active=(3840, 1600, 0, 280))
        t = self._terms(vf)
        for cw, ch in ((640, 360), (1920, 1080), (3840, 2160)):
            self.assertAlmostEqual(t["x"] * cw, 0.5 * cw, places=3)
            # y: the box sits 0.25 down the 1600-tall active area, which starts 280 down the frame.
            self.assertAlmostEqual(t["y"] * ch, (280 + 0.25 * 1600) / 2160.0 * ch, places=3)
            self.assertLess(t["x"] * cw + t["w"] * cw, cw + 1, "box must not run off the canvas")
            self.assertLess(t["y"] * ch + t["h"] * ch, ch + 1, "box must not run off the canvas")

    def test_no_boxes_means_no_filter(self):
        """Language moments carry no boxes; passing an empty -vf would still cost a re-encode."""
        self.assertIsNone(assets.build_drawbox_filter([], 640, 360))

    def test_degenerate_box_still_draws_something_visible(self):
        """A zero-size box must still be at least one pixel, whatever canvas it resolves against."""
        vf = assets.build_drawbox_filter([(0.5, 0.5, 0.0, 0.0)], 640, 360)
        self.assertIn(r"w=max(1\,", vf)
        self.assertIn(r"h=max(1\,", vf)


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


class CropWindowTests(unittest.TestCase):
    """Cutting the detection out of a review frame, for whoever has to judge it.

    The window and the red outline the card draws MUST come out of the same arithmetic. If they
    disagreed the crop would cut part of the outlined region away and the picture would look like a
    detection of something else — with nothing to say so."""

    ACTIVE = (3840, 1606, 0, 277)        # a 2.39:1 film letterboxed into 3840x2160

    def test_the_box_is_converted_against_the_ACTIVE_AREA_not_the_frame(self):
        """Boxes in the map are normalised to the active picture area while every extracted JPEG is the
        whole letterboxed frame. Treating one as the other put every review box off the canvas once."""
        fx, fy, fw, fh = assets.box_in_frame((0.0, 0.0, 1.0, 1.0), 3840, 2160, self.ACTIVE)
        self.assertEqual((round(fx, 4), round(fw, 4)), (0.0, 1.0))
        self.assertEqual(round(fy, 4), round(277 / 2160.0, 4))
        self.assertEqual(round(fh, 4), round(1606 / 2160.0, 4))

    def test_the_drawn_outline_and_the_crop_agree(self):
        """Asserted directly, because this is the failure that has no symptom: two pieces of code
        computing the same rectangle from the same box."""
        box = (0.4, 0.3, 0.1, 0.2)
        fx, fy, fw, fh = assets.box_in_frame(box, 3840, 2160, self.ACTIVE)
        vf = assets.build_drawbox_filter([box], 3840, 2160, self.ACTIVE)
        self.assertIn("x=iw*%.6f" % fx, vf)
        self.assertIn("y=ih*%.6f" % fy, vf)
        win = assets.crop_window([box], 3840, 2160, self.ACTIVE, margin=0.0)
        self.assertEqual([round(v, 6) for v in win], [round(v, 6) for v in (fx, fy, fw, fh)])

    def test_it_keeps_context_around_the_box(self):
        """Measured reason, same as verify.MARGIN: swim shorts and their absence differ mostly OUTSIDE
        the box, so a tight crop is ambiguous in exactly the cases that matter."""
        tight = assets.crop_window([(0.4, 0.4, 0.1, 0.1)], 1000, 1000, None, margin=0.0)
        loose = assets.crop_window([(0.4, 0.4, 0.1, 0.1)], 1000, 1000, None)
        self.assertGreater(loose[2], tight[2])
        self.assertGreater(loose[3], tight[3])

    def test_the_context_is_taken_from_the_LARGER_side(self):
        """A wide thin box grown by a fraction of its own height keeps a sliver of vertical context,
        and the thing being judged is a person — who is taller than the box around any one part."""
        win = assets.crop_window([(0.3, 0.5, 0.4, 0.02)], 1000, 1000, None)
        self.assertGreater(win[3], 0.4)

    def test_the_window_never_leaves_the_frame(self):
        """ffmpeg's crop silently clamps, so an out-of-frame window would produce a picture whose
        geometry does not match the numbers reported beside it."""
        win = assets.crop_window([(0.0, 0.0, 1.0, 1.0)], 1000, 1000, None)
        self.assertEqual([round(v, 6) for v in win], [0.0, 0.0, 1.0, 1.0])

    def test_no_box_means_no_window_rather_than_a_default_region(self):
        """A language moment has no box. Cropping "nothing" to a default would show a confident
        picture of the wrong part of the frame."""
        self.assertIsNone(assets.crop_window([], 1000, 1000, None))

    def test_the_crop_command_is_argv_with_no_unescaped_comma(self):
        """A comma inside an ffmpeg filter argument has to be escaped, and an unescaped one silently
        becomes a second filter. The fractions are clamped in Python so the expression needs neither
        min() nor max() and carries no comma at all."""
        cmd = assets.build_crop_command("/ff", "/in.jpg", "/out.jpg", (0.1, 0.2, 0.3, 0.4))
        vf = cmd[cmd.index("-vf") + 1]
        self.assertEqual(vf, "crop=iw*0.300000:ih*0.400000:iw*0.100000:ih*0.200000")
        self.assertNotIn(",", vf)
        self.assertEqual(cmd[0], "/ff")
        self.assertEqual(cmd[-1], "/out.jpg")


class CropRealPixelTests(unittest.TestCase):
    """Against a real ffmpeg, because arithmetic agreeing with itself proves nothing about pixels.

    THE FAILURE THIS CATCHES IS THE ONE NOTHING ELSE CAN. `active_area` is (w, h, x, y) in SOURCE
    pixels; reading it as (x, y, w, h), or dropping the letterbox offset, produces a crop that is
    plausible, wrong, and indistinguishable from a correct one unless you know what was in the frame.
    So the fixture PAINTS a marker at a known active-area box and the assertion is that the marker
    comes back whole. A unit test on the numbers cannot do that, and the adjudication MCP sends these
    crops to something that will answer confidently about whatever it is shown.

    Built the way maskqc.RealPixelTests is, and failing the same way when the tools are missing: a
    check that cannot run is not a check, so this reports why rather than passing quietly."""

    W, H = 960, 540                   # a review frame's real size
    SRC_W, SRC_H = 3840, 2160         # what it is a scaled copy of
    ACTIVE = (3840, 1606, 0, 277)     # (w, h, x, y) in SOURCE pixels: 2.39:1, letterboxed
    BOX = (0.4, 0.3, 0.1, 0.2)        # normalised to the ACTIVE AREA, as the map stores it
    MARK = (255, 0, 255)

    @classmethod
    def setUpClass(cls):
        cls.made, cls.why = True, ""
        try:
            from PIL import Image
            cls.tmp = tempfile.mkdtemp()
            cls.frame = os.path.join(cls.tmp, "m0_rep.jpg")
            fx, fy, fw, fh = assets.box_in_frame(cls.BOX, cls.SRC_W, cls.SRC_H, cls.ACTIVE)
            cls.mark_px = (int(fx * cls.W), int(fy * cls.H),
                           int((fx + fw) * cls.W), int((fy + fh) * cls.H))
            im = Image.new("RGB", (cls.W, cls.H), (48, 48, 48))
            bar = int(round(cls.ACTIVE[3] / float(cls.SRC_H) * cls.H))
            for y in list(range(0, bar)) + list(range(cls.H - bar, cls.H)):
                for x in range(cls.W):
                    im.putpixel((x, y), (0, 0, 0))            # the letterbox bars
            for y in range(cls.mark_px[1], cls.mark_px[3]):
                for x in range(cls.mark_px[0], cls.mark_px[2]):
                    im.putpixel((x, y), cls.MARK)             # the "detection"
            im.save(cls.frame, quality=95)
        except Exception as e:
            cls.made, cls.why = False, "%s: %s" % (type(e).__name__, e)

    @classmethod
    def tearDownClass(cls):
        if getattr(cls, "tmp", None):
            shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        if not self.made:
            self.fail("could not build the crop fixture: %s" % self.why)

    def _crop(self, margin=assets.CROP_MARGIN):
        win = assets.crop_window([self.BOX], self.SRC_W, self.SRC_H, self.ACTIVE, margin=margin)
        out = os.path.join(self.tmp, "crop_%s.jpg" % margin)
        cmd = assets.build_crop_command(versions.FFMPEG, self.frame, out, win)
        r = subprocess.run(cmd, capture_output=True, timeout=60)
        if r.returncode != 0 or not os.path.exists(out) or not os.path.getsize(out):
            self.fail("the crop did not run: %s" % (r.stderr or b"")[-200:])
        return out

    def _marked(self, path):
        """(count, bbox, size) of the marker's surviving pixels. JPEG is lossy, so this is a
        tolerance band rather than an equality — a magenta block stays unmistakably magenta."""
        from PIL import Image
        im = Image.open(path).convert("RGB")
        hits = [(x, y) for y in range(im.size[1]) for x in range(im.size[0])
                for p in [im.getpixel((x, y))] if p[0] > 150 and p[2] > 150 and p[1] < 120]
        if not hits:
            return 0, None, im.size
        xs = [p[0] for p in hits]
        ys = [p[1] for p in hits]
        return len(hits), (min(xs), min(ys), max(xs), max(ys)), im.size

    def test_the_whole_detection_survives_the_crop(self):
        """Not "most of it". A crop that clips the region being judged is the failure with no
        symptom: the adjudicator answers about the part it was shown."""
        whole, _bbox, _size = self._marked(self.frame)
        kept, _b, _s = self._marked(self._crop())
        self.assertGreater(whole, 1000)
        self.assertGreaterEqual(kept, whole * 0.99)

    def test_the_detection_is_not_touching_the_crop_edge(self):
        """Context on every side is the point (swim shorts and their absence differ mostly OUTSIDE
        the box). A marker flush against an edge means the margin was eaten by a geometry error."""
        kept, bbox, size = self._marked(self._crop())
        self.assertTrue(kept)
        left, top, right, bottom = bbox[0], bbox[1], size[0] - 1 - bbox[2], size[1] - 1 - bbox[3]
        for side, px in (("left", left), ("top", top), ("right", right), ("bottom", bottom)):
            self.assertGreater(px, 10, "%s margin is %d px" % (side, px))

    def test_the_detection_lands_in_the_middle_of_the_crop(self):
        """The window is built around the box, so an off-centre marker means the letterbox offset was
        applied wrongly — which is exactly the mistake that reads as plausible."""
        _kept, bbox, size = self._marked(self._crop())
        cx, cy = (bbox[0] + bbox[2]) / 2.0, (bbox[1] + bbox[3]) / 2.0
        self.assertLess(abs(cx - size[0] / 2.0), size[0] * 0.05)
        self.assertLess(abs(cy - size[1] / 2.0), size[1] * 0.05)

    def test_the_crop_shows_a_fraction_of_the_frame(self):
        """The other half of why the MCP sends a crop: it exposes less. Measured on this fixture the
        crop is about a sixth of the frame's area."""
        _kept, _bbox, size = self._marked(self._crop())
        self.assertLess(size[0] * size[1], self.W * self.H * 0.25)
        self.assertGreater(size[0] * size[1], 40 * 40)

    def test_a_zero_margin_crop_is_the_box_and_nothing_else(self):
        """The margin is the only thing between the box and the crop, so with it at zero the crop's
        own size has to match the box's size in frame pixels — which is the geometry assertion
        stated in pixels instead of in fractions."""
        _kept, _bbox, size = self._marked(self._crop(margin=0.0))
        want_w = self.mark_px[2] - self.mark_px[0]
        want_h = self.mark_px[3] - self.mark_px[1]
        self.assertLessEqual(abs(size[0] - want_w), 2)
        self.assertLessEqual(abs(size[1] - want_h), 2)

    def test_the_red_outline_the_card_draws_survives_into_the_crop(self):
        """What the MCP actually sends is the ANNOTATED frame cropped, so the two filters have to
        agree on one rectangle. If they disagreed the outline would be cut off and the picture would
        look like a detection of something else."""
        from PIL import Image
        vf = assets.build_drawbox_filter([self.BOX], self.SRC_W, self.SRC_H, self.ACTIVE)
        annotated = os.path.join(self.tmp, "annotated.jpg")
        cmd = assets.build_annotate_command(versions.FFMPEG, self.frame, annotated, vf)
        subprocess.run(cmd, capture_output=True, timeout=60)
        win = assets.crop_window([self.BOX], self.SRC_W, self.SRC_H, self.ACTIVE)
        out = os.path.join(self.tmp, "annotated_crop.jpg")
        subprocess.run(assets.build_crop_command(versions.FFMPEG, annotated, out, win),
                       capture_output=True, timeout=60)
        im = Image.open(out).convert("RGB")
        red = sum(1 for y in range(im.size[1]) for x in range(im.size[0])
                  for p in [im.getpixel((x, y))] if p[0] > 130 and p[1] < 90 and p[2] < 90)
        self.assertGreater(red, 100, "no red outline survived into the crop")
