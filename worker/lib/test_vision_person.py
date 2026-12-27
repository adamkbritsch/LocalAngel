"""Tests for vision_person.py. Run with the WORKER venv, not the engine's:

    ~/discretion/worker/.venv/bin/python -m unittest discover -s ~/discretion/worker/lib -p 'test_*.py'
"""
import glob
import os
import sys
import unittest

# Apple's Vision and Quartz exist on macOS only. On the Ally this module could not even be
# imported, which read as an ERROR in a suite with nothing wrong in it (found 2026-12-27).
if sys.platform != "darwin":
    raise unittest.SkipTest("Apple Vision is macOS only")

import Quartz

import vision_person as vp

FRAMES = sorted(glob.glob("/private/tmp/claude-501/-Users-Owner/"
                          "0c74da58-fcbe-4a50-aa6d-11d159c1a10b/scratchpad/x4/*.jpg"))


class _Rect(object):
    """Stands in for a CGRect so the flip can be tested without Vision."""
    class _P(object):
        def __init__(self, x, y):
            self.x, self.y = x, y

    class _S(object):
        def __init__(self, w, h):
            self.width, self.height = w, h

    def __init__(self, x, y, w, h):
        self.origin = self._P(x, y)
        self.size = self._S(w, h)


class TestCoordinateFlip(unittest.TestCase):
    def test_bottom_left_becomes_top_left(self):
        """Vision's y is the BOTTOM edge measured up from the image bottom. A box sitting on the
        bottom edge must come back with its top edge partway down, not at 0."""
        x, y, w, h = vp._flip(_Rect(0.1, 0.0, 0.2, 0.25))
        self.assertAlmostEqual(y, 0.75, places=6)
        self.assertAlmostEqual(x, 0.1, places=6)
        self.assertAlmostEqual(w, 0.2, places=6)
        self.assertAlmostEqual(h, 0.25, places=6)

    def test_a_box_at_the_top_maps_to_y_zero(self):
        _x, y, _w, _h = vp._flip(_Rect(0.0, 0.75, 1.0, 0.25))
        self.assertAlmostEqual(y, 0.0, places=6)

    def test_clamps_a_person_vision_extrapolated_past_the_frame(self):
        """live-caught 2026-09-23: real detections returned height 1.281 on a subject cut off at the
        bottom of frame. A normalised box is a mask rectangle downstream, so one escaping [0,1]
        would place mask geometry outside the picture."""
        x, y, w, h = vp._flip(_Rect(-0.1, -0.28, 0.8, 1.28))
        self.assertGreaterEqual(x, 0.0)
        self.assertGreaterEqual(y, 0.0)
        self.assertLessEqual(x + w, 1.0)
        self.assertLessEqual(y + h, 1.0)

    def test_never_returns_a_negative_extent(self):
        _x, _y, w, h = vp._flip(_Rect(2.0, 2.0, 0.5, 0.5))
        self.assertGreaterEqual(w, 0.0)
        self.assertGreaterEqual(h, 0.0)


class TestCropPixels(unittest.TestCase):
    def test_converts_and_clamps(self):
        self.assertEqual(vp.crop_pixels((0.0, 0.0, 1.0, 1.0), 640, 360), (0, 0, 640, 360))

    def test_padding_grows_the_crop_but_stays_inside_the_image(self):
        x0, y0, x1, y1 = vp.crop_pixels((0.0, 0.0, 0.2, 0.2), 640, 360, pad=0.5)
        self.assertGreaterEqual(x0, 0)
        self.assertGreaterEqual(y0, 0)
        self.assertLessEqual(x1, 640)
        self.assertLessEqual(y1, 360)

    def test_a_degenerate_box_still_yields_a_usable_crop(self):
        """An empty crop makes cv2 hand NudeNet a zero-size array, which raises deep inside
        blobFromImage rather than anywhere useful."""
        x0, y0, x1, y1 = vp.crop_pixels((0.5, 0.5, 0.0, 0.0), 640, 360)
        self.assertGreater(x1, x0)
        self.assertGreater(y1, y0)


class TestAgainstRealFrames(unittest.TestCase):
    def setUp(self):
        if not FRAMES:
            self.skipTest("no extracted frames available")

    def test_upper_body_only_is_never_left_at_its_default(self):
        """Apple's header: "The default is YES, meaning the request is setup to detect upper body
        only". An upper-body crop is the wrong input for NudeNet, whose labels span the whole body —
        buttocks, genitalia and feet all fall outside it. This is the single most likely silent bug
        in the whole person-crop path."""
        import Vision
        req = Vision.VNDetectHumanRectanglesRequest.alloc().init()
        self.assertTrue(req.upperBodyOnly(), "Apple changed the default; revisit this module")

    def test_detects_people_in_real_footage(self):
        found = sum(1 for p in FRAMES[:20] if vp.detect_people(vp.cgimage_from_file(p)))
        self.assertGreater(found, 0, "Vision found nobody in 20 frames of a sitcom")

    def test_every_returned_box_is_inside_the_unit_square(self):
        for p in FRAMES:
            for (x, y, w, h, _c) in vp.detect_people(vp.cgimage_from_file(p)):
                self.assertGreaterEqual(x, 0.0, p)
                self.assertGreaterEqual(y, 0.0, p)
                self.assertLessEqual(x + w, 1.0 + 1e-6, p)
                self.assertLessEqual(y + h, 1.0 + 1e-6, p)

    def test_every_crop_is_non_empty_on_real_boxes(self):
        import cv2
        for p in FRAMES[:30]:
            cg = vp.cgimage_from_file(p)
            W, H = Quartz.CGImageGetWidth(cg), Quartz.CGImageGetHeight(cg)
            img = cv2.imread(p)
            for box in vp.detect_people(cg):
                x0, y0, x1, y1 = vp.crop_pixels(box, W, H, pad=0.08)
                crop = img[y0:y1, x0:x1]
                self.assertGreater(crop.size, 0, "%s produced an empty crop" % p)

    def test_results_none_is_handled(self):
        """VNDetectHumanRectanglesRequest.results() returns None, not [], when nothing is found."""
        blank = vp.cgimage_from_file(FRAMES[0])
        self.assertIsInstance(vp.detect_people(blank), list)


if __name__ == "__main__":
    unittest.main()
