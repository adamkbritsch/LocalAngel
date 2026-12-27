"""Tests for detect_nudity.py. Run with the WORKER venv."""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.expanduser("~/discretion/engine"))
import nudity_labels as nl  # noqa: E402

import detect_nudity as dn  # noqa: E402


class TestBoxIou(unittest.TestCase):
    def test_identical_and_disjoint(self):
        self.assertEqual(dn._box_iou([0, 0, 10, 10], [0, 0, 10, 10]), 1.0)
        self.assertEqual(dn._box_iou([0, 0, 10, 10], [50, 50, 10, 10]), 0.0)

    def test_degenerate_does_not_divide_by_zero(self):
        self.assertEqual(dn._box_iou([0, 0, 0, 0], [0, 0, 0, 0]), 0.0)


class TestExclusiveSuppression(unittest.TestCase):
    def test_drops_the_weaker_of_two_labels_on_one_face(self):
        """live-caught 2026-09-23: per-class NMS returned FACE_FEMALE and FACE_MALE on the IDENTICAL
        box (128,86,70,70). Downstream that is two moments for one subject, and one decision would
        silently not cover the other."""
        res = [{"class": "FACE_FEMALE", "score": 0.55, "box": [128, 86, 70, 70]},
               {"class": "FACE_MALE", "score": 0.64, "box": [128, 86, 70, 70]}]
        got = dn.suppress_exclusive(res, nl.exclusive_group)
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["class"], "FACE_MALE", "keeps the higher-scoring label")

    def test_keeps_two_faces_that_are_different_people(self):
        res = [{"class": "FACE_FEMALE", "score": 0.55, "box": [10, 10, 70, 70]},
               {"class": "FACE_MALE", "score": 0.64, "box": [400, 10, 70, 70]}]
        self.assertEqual(len(dn.suppress_exclusive(res, nl.exclusive_group)), 2)

    def test_exposed_and_covered_are_mutually_exclusive(self):
        """One breast cannot be both exposed and covered; emitting both would create two moments
        with opposite suggested decisions."""
        res = [{"class": "FEMALE_BREAST_COVERED", "score": 0.40, "box": [10, 10, 50, 50]},
               {"class": "FEMALE_BREAST_EXPOSED", "score": 0.70, "box": [11, 11, 50, 50]}]
        got = dn.suppress_exclusive(res, nl.exclusive_group)
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["class"], "FEMALE_BREAST_EXPOSED")

    def test_does_not_suppress_unrelated_labels_that_overlap(self):
        """A face overlapping a body label is the exact case per-class NMS exists to preserve."""
        res = [{"class": "FACE_FEMALE", "score": 0.80, "box": [10, 10, 60, 60]},
               {"class": "FEMALE_BREAST_EXPOSED", "score": 0.40, "box": [10, 12, 60, 60]}]
        self.assertEqual(len(dn.suppress_exclusive(res, nl.exclusive_group)), 2)

    def test_empty_is_empty(self):
        self.assertEqual(dn.suppress_exclusive([], nl.exclusive_group), [])


class TestLetterbox(unittest.TestCase):
    def test_pads_to_square_and_reports_the_scale(self):
        img = np.zeros((360, 640, 3), dtype=np.uint8)
        blob, scale = dn.letterbox(img, 640)
        self.assertEqual(blob.shape, (1, 3, 640, 640))
        self.assertAlmostEqual(scale, 640 / 640.0)

    def test_scale_reflects_the_square_side_not_the_width(self):
        """The square side is max(h, w); getting this wrong scales every box by the wrong factor."""
        img = np.zeros((1080, 1920, 3), dtype=np.uint8)
        _blob, scale = dn.letterbox(img, 640)
        self.assertAlmostEqual(scale, 1920 / 640.0)

    def test_already_square_input_is_not_padded(self):
        img = np.zeros((640, 640, 3), dtype=np.uint8)
        _blob, scale = dn.letterbox(img, 640)
        self.assertAlmostEqual(scale, 1.0)


class TestDecode(unittest.TestCase):
    def _output(self, rows):
        """rows: [(cx, cy, w, h, class_id, score)] -> a (1, 4+18, n) YOLO tensor."""
        n = len(rows)
        arr = np.zeros((1, 4 + len(nl.ORDER), n), dtype=np.float32)
        for i, (cx, cy, w, h, cid, sc) in enumerate(rows):
            arr[0, 0, i], arr[0, 1, i], arr[0, 2, i], arr[0, 3, i] = cx, cy, w, h
            arr[0, 4 + cid, i] = sc
        return [arr]

    def test_centre_to_top_left_conversion(self):
        out = self._output([(100.0, 100.0, 40.0, 40.0, nl.ORDER.index("FEMALE_BREAST_EXPOSED"), 0.9)])
        got = dn.decode(out, 1.0, 640, 360, nl.ORDER, lambda lb: 0.2)
        self.assertEqual(got[0]["box"][:2], [80, 80])

    def test_per_class_floor_drops_a_weak_anatomical_label(self):
        """A FACE at 0.3 is below the default 0.40 floor; a genitalia label at 0.3 is well above its
        0.15 floor. One flat threshold cannot express that."""
        face = self._output([(100.0, 100.0, 40.0, 40.0, nl.ORDER.index("FACE_MALE"), 0.30)])
        gen = self._output([(100.0, 100.0, 40.0, 40.0, nl.ORDER.index("FEMALE_GENITALIA_EXPOSED"), 0.30)])
        self.assertEqual(dn.decode(face, 1.0, 640, 360, nl.ORDER, nl.score_floor), [])
        self.assertEqual(len(dn.decode(gen, 1.0, 640, 360, nl.ORDER, nl.score_floor)), 1)

    def test_scale_is_applied_to_the_box(self):
        out = self._output([(100.0, 100.0, 40.0, 40.0, nl.ORDER.index("FEMALE_BREAST_EXPOSED"), 0.9)])
        got = dn.decode(out, 3.0, 1920, 1080, nl.ORDER, lambda lb: 0.2)
        self.assertEqual(got[0]["box"][:2], [240, 240])

    def test_boxes_are_clipped_to_the_image(self):
        out = self._output([(630.0, 350.0, 200.0, 200.0, nl.ORDER.index("FEMALE_BREAST_EXPOSED"), 0.9)])
        x, y, w, h = dn.decode(out, 1.0, 640, 360, nl.ORDER, lambda lb: 0.2)[0]["box"]
        self.assertLessEqual(x + w, 640)
        self.assertLessEqual(y + h, 360)

    def test_nothing_above_the_floor_yields_no_detections(self):
        out = self._output([(100.0, 100.0, 40.0, 40.0, 0, 0.01)])
        self.assertEqual(dn.decode(out, 1.0, 640, 360, nl.ORDER, nl.score_floor), [])

    def test_exclusion_is_applied_when_a_grouper_is_supplied(self):
        cid_f, cid_m = nl.ORDER.index("FACE_FEMALE"), nl.ORDER.index("FACE_MALE")
        out = self._output([(100.0, 100.0, 40.0, 40.0, cid_f, 0.55),
                            (100.0, 100.0, 40.0, 40.0, cid_m, 0.64)])
        without = dn.decode(out, 1.0, 640, 360, nl.ORDER, lambda lb: 0.2)
        with_ex = dn.decode(out, 1.0, 640, 360, nl.ORDER, lambda lb: 0.2,
                            exclusive_group=nl.exclusive_group)
        self.assertEqual(len(without), 2)
        self.assertEqual(len(with_ex), 1)


class TestSessionConfig(unittest.TestCase):
    def test_coreml_options_are_the_measured_ones(self):
        """Omitting ModelFormat/MLComputeUnits is 2.2x slower at 640 and a HARD FAILURE at 960 and
        1280. One agent built an entire anti-resolution argument on that failure without realising
        it had simply left the options off."""
        self.assertEqual(dn.COREML_OPTIONS["ModelFormat"], "MLProgram")
        self.assertEqual(dn.COREML_OPTIONS["MLComputeUnits"], "ALL")

    def test_default_inference_resolution_is_above_the_export_size(self):
        """640 on a 4K frame is a 6x downscale; recall is a monotone function of subject height in
        MODEL pixels, so raising this is the cheapest lever — and it is free because Pass 1 is
        extraction-bound, not inference-bound."""
        self.assertGreater(dn.INFERENCE_RESOLUTION, 640)

    def test_session_refuses_to_run_on_cpu_when_coreml_was_asked_for(self):
        """A silent fall back to CPU costs ~5x and nobody would notice until a batch ran overnight.
        On Linux (the Ally, 2026-12-26) the CoreML EP does not exist, so make_session drops the
        request instead of raising — CPU is the only door there."""
        model = os.path.expanduser("~/discretion/worker/models/640m.onnx")
        if not os.path.exists(model):
            self.skipTest("model not present")
        sess = dn.make_session(coreml=True)
        if sys.platform == "darwin":
            self.assertEqual(sess.get_providers()[0], "CoreMLExecutionProvider")
        else:
            self.assertEqual(sess.get_providers()[0], "CPUExecutionProvider")


if __name__ == "__main__":
    unittest.main()
