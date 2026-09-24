"""Tests for assets.py — the review assets, all cut from what Pass 1 already produced."""
import os
import shutil
import subprocess
import tempfile
import unittest

import assets
import versions

SAMPLED = [(f, "/frames/%d.jpg" % f) for f in range(0, 480, 12)]


def moment(a, b, boxes=None, peak=None, frames=None, shot_extended=False, observations=None):
    m = {"id": "m1", "start_frame": a, "end_frame": b, "coarse_boxes": boxes or []}
    if peak is not None:
        m["peak_frame"] = peak
    # `frames` is the RAW grouper field and `observations` is the one that survives into a map — see
    # filmstrip_frames. Both are offered here so a test can say which shape it means.
    if frames is not None:
        m["frames"] = list(frames)
    if observations is not None:
        m["observations"] = [[int(f), 0.3, 0.3, 0.1, 0.15] for f in observations]
    if shot_extended:
        m["shot_extended"] = True
    return m


# A 40-second shot at 23.976 fps sampled every 12th frame (~2 fps) is 80 sampled frames, and the
# detector fires for two of those seconds somewhere in the middle. These are the numbers in the
# defect: nothing about them is a corner case, it is what propagate_to_shot produces on ordinary
# footage.
SHOT_A, SHOT_B, STRIDE = 0, 960, 12
LONG_SAMPLED = [(f, "/frames/%d.jpg" % f) for f in range(0, 2000, STRIDE)]
FIRED = [480, 492, 504, 516]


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

    def test_frames_are_inside_the_moments_span(self):
        """Renamed and rewritten 2026-09-24. It used to be called
        `test_uses_the_moments_own_span_not_the_shots` and asserted only that the frames fall inside
        the span — which is the same span, so the test could not fail and could not have caught the
        defect its name described. What it actually checks is the bound, so that is what it says."""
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


class ShotExtendedFilmstripTests(unittest.TestCase):
    """The strip for a moment whose span was replaced by its shot's.

    THE SAFEGUARD WAS A SENTENCE. filmstrip_frames documented itself as spreading "across the moment's
    own span rather than the shot's: a shot-extended moment would otherwise show mostly frames the
    detector never fired on" — while `moments.build_moments` sets `a, b = shots[t["shot"]]` when
    propagate_to_shot is on, so for exactly that moment the two spans are the same object. The
    distinction the comment relied on did not exist, the code did nothing about it, and the test named
    after it asserted only that the frames were inside the span."""

    def strip(self, m, count=8):
        return [f for f, _ in assets.filmstrip_frames(m, LONG_SAMPLED, count)]

    def old_rule(self, m, count=8):
        """The rule this replaced, verbatim, so the measurement is against the real thing and not
        against a paraphrase of it."""
        a, b = int(m["start_frame"]), int(m["end_frame"])
        inside = [(f, p) for f, p in LONG_SAMPLED if a <= f < b]
        if len(inside) <= count:
            return [f for f, _ in inside]
        step = (len(inside) - 1) / float(count - 1) if count > 1 else 1
        picked, seen = [], set()
        for i in range(count):
            f, _p = inside[int(round(i * step))]
            if f not in seen:
                seen.add(f)
                picked.append(f)
        return picked

    def extended(self):
        return moment(SHOT_A, SHOT_B, boxes=[(0.4, 0.3, 0.1, 0.2)], peak=FIRED[0],
                      frames=FIRED, shot_extended=True)

    def test_the_old_rule_showed_the_detection_in_none_of_its_eight_frames(self):
        """MEASURED. 80 sampled frames in the shot, four of them fired on, eight in the strip:
        [0, 132, 276, 408, 540, 672, 816, 948] — and the intersection with [480, 492, 504, 516] is
        empty. Not "mostly frames the detector never fired on". All of them."""
        got = self.old_rule(self.extended())
        self.assertEqual(got, [0, 132, 276, 408, 540, 672, 816, 948])
        self.assertEqual(sorted(set(got) & set(FIRED)), [])

    def test_every_fired_frame_is_now_in_the_strip(self):
        """THE GUARANTEE. The strip is most of what a visual card is decided from, and eight pictures
        of an empty room with a red outline over nothing read as a false positive. Adam rejects it, the
        region ships unmasked, and nothing failed — and a rejected true positive is the one error this
        project treats as unrecoverable."""
        got = self.strip(self.extended())
        self.assertEqual([f for f in got if f in FIRED], FIRED)

    def test_and_the_rest_of_the_shot_is_still_represented(self):
        """Filling, not replacing. Four detection frames plus four spread over the whole shot, so the
        card still shows what the moment covers rather than only its two loudest seconds."""
        got = self.strip(self.extended())
        self.assertEqual(got, [0, 312, 480, 492, 504, 516, 636, 948])
        self.assertEqual(len(got), 8)

    def test_the_context_frames_are_spread_over_the_whole_span_not_its_front(self):
        """First attempt took the remaining slots off the front of a full-width spread, which put all
        four context frames of a 40-second shot inside its first 17 seconds. They are spread at their
        own count instead."""
        got = self.strip(self.extended())
        context = [f for f in got if f not in FIRED]
        self.assertGreater(max(context), (SHOT_B - SHOT_A) * 2 // 3)

    def test_peak_frame_is_always_in_the_strip(self):
        """segmap.shape_moment's comment claimed peak_frame was "what the filmstrip centres" — it was
        not, and nothing centred on anything. This is the true version of that claim, and it holds in
        both branches: _spread always keeps the first entry, so it survives the thinning too."""
        m = self.extended()
        self.assertIn(m["peak_frame"], self.strip(m))
        dense = moment(SHOT_A, SHOT_B, frames=list(range(SHOT_A, SHOT_B, STRIDE)),
                       peak=SHOT_A, shot_extended=True)
        self.assertIn(dense["peak_frame"], self.strip(dense))

    def test_a_moment_whose_detections_cover_its_span_is_unchanged(self):
        """Every moment that was NOT shot-extended, which is most of them. The fix must not move the
        strip for those: a behaviour change on the common path to fix the uncommon one would be paid
        for by every card Adam has already learned to read."""
        dense = moment(SHOT_A, SHOT_B, frames=list(range(SHOT_A, SHOT_B, STRIDE)))
        self.assertEqual(self.strip(dense), self.old_rule(dense))

    def test_a_language_moment_with_no_frames_key_is_unchanged(self):
        """`frames` is a visual-moment field — segmap.MOMENT_EXTRA_KEYS keeps the shapes distinct — so
        the new branch must be inert for language, where there is nothing to prefer."""
        lang = moment(0, 96)
        self.assertEqual([f for f, _ in assets.filmstrip_frames(lang, SAMPLED, 8)],
                         [0, 12, 24, 36, 48, 60, 72, 84])

    def test_more_detections_than_slots_are_thinned_to_detections_only(self):
        """When the evidence alone overflows the strip there is no room left for context, and the
        evidence wins: the strip's first job is whether the finding is real."""
        many = list(range(240, 600, STRIDE))
        got = self.strip(moment(SHOT_A, SHOT_B, frames=many, shot_extended=True), count=6)
        self.assertEqual(len(got), 6)
        self.assertTrue(all(f in many for f in got), got)
        self.assertEqual((got[0], got[-1]), (many[0], many[-1]))

    def test_it_reads_observations_which_is_the_field_a_real_map_carries(self):
        """The primary path. `frames` is only on the raw grouper output — segmap.MOMENT_EXTRA_KEYS does
        not carry it — so a fix that read `frames` would be inert on every moment in every map."""
        m = moment(SHOT_A, SHOT_B, observations=FIRED, shot_extended=True)
        self.assertNotIn("frames", m)
        self.assertEqual([f for f in self.strip(m) if f in FIRED], FIRED)

    def test_a_raw_grouper_moment_still_works_through_the_frames_fallback(self):
        """The grouper's own output, before shape_moment touches it, carries `frames` and no
        `observations` only in the language case — but regroup and the tests both handle raw moments,
        and a strip that silently ignored them would be a second inert safeguard."""
        m = moment(SHOT_A, SHOT_B, frames=FIRED, shot_extended=True)
        self.assertNotIn("observations", m)
        self.assertEqual([f for f in self.strip(m) if f in FIRED], FIRED)

    def test_detections_outside_the_span_are_ignored_rather_than_trusted(self):
        """A moment whose `frames` disagree with its own span is a corrupt map, and the strip is not
        the place to discover that: intersecting with the span means a bad frame number cannot put a
        picture from elsewhere in the film on the card."""
        m = moment(240, 300, frames=[12, 264, 1800], shot_extended=True)
        got = self.strip(m)
        self.assertTrue(all(240 <= f < 300 for f in got), got)
        self.assertIn(264, got)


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


class FilmstripEndToEndTests(unittest.TestCase):
    """The same claim checked through the three modules that were each wrong about it.

    Three separate places described a safeguard none of them implemented: filmstrip_frames' own
    docstring, `segmap.shape_moment`'s comment that peak_frame was "what the filmstrip centres", and
    a test named after a distinction it could not test. A unit test on filmstrip_frames alone would
    not have caught any of them, because the mistake was about what a moment's span IS by the time it
    reaches here — so this builds one the way Pass 1 does, from detections and shot bounds, and asks
    the assembled card what it shows.

    No media: `run=False` plans the ffmpeg calls without executing one."""

    SHOTS = [(0, 120), (120, 1080)]
    STRIDE = 12

    def built(self):
        import moments
        import segmap
        # Two seconds of detections at ~2 fps, inside a 40-second shot. Everything else in that shot
        # is a frame the detector said nothing about.
        fired = [480, 492, 504, 516]
        dets = [(f, "FEMALE_BREAST_EXPOSED", 0.7, (0.30, 0.30, 0.10, 0.15)) for f in fired]
        raw = moments.group_detections(dets, self.SHOTS, self.STRIDE, propagate_to_shot=True)
        self.assertEqual(len(raw), 1)
        return fired, segmap.shape_moment("m0000", raw[0])

    def test_a_moment_the_pipeline_actually_produces_shows_its_detections(self):
        fired, m = self.built()
        self.assertTrue(m["shot_extended"])
        self.assertEqual((m["start_frame"], m["end_frame"]), self.SHOTS[1])
        strip = [f for f, _ in assets.filmstrip_frames(m, LONG_SAMPLED, 8)]
        self.assertEqual([f for f in strip if f in fired], fired)

    def test_the_shaped_moment_has_no_frames_key_at_all(self):
        """LIVE-CAUGHT 2026-09-24 by this class. The first version of the fix read `moment["frames"]`,
        which the brief named and which the raw grouper really does set — and segmap.MOMENT_EXTRA_KEYS
        does not carry it, so the fix was inert on every moment the pipeline produces. Exactly the
        failure it was written to repair, one layer down, and only an assembled moment shows it."""
        _fired, m = self.built()
        self.assertNotIn("frames", m)
        self.assertTrue(m["observations"])

    def test_and_the_card_it_writes_carries_that_many_pictures(self):
        """Through build_moment_assets, because the strip is only a safeguard if the asset stage keeps
        it: the planner turns each picked frame into one annotate command and one recorded path."""
        fired, m = self.built()
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        a, cmds = assets.build_moment_assets(m, LONG_SAMPLED, d, "24000/1001",
                                             frame_size=(1920, 1080), run=False)
        self.assertEqual(len(a["filmstrip"]), 8)
        sources = [c[c.index("-i") + 1] for c in cmds if "-i" in c]
        for f in fired:
            self.assertIn("/frames/%d.jpg" % f, sources)

    def test_the_representative_frame_snaps_to_a_frame_something_was_detected_in(self):
        """peak_frame is frames[0] and the representative JPEG snaps to it, so the picture the card
        opens on is one the detector actually fired on — the claim segmap's comment should have made
        instead of the one about centring."""
        fired, m = self.built()
        self.assertEqual(m["peak_frame"], fired[0])
        self.assertEqual(assets.nearest_sampled(m["peak_frame"], LONG_SAMPLED)[0], fired[0])
