"""Calibration reporting from the cache — the promise that a threshold change costs arithmetic."""

import json
import os
import shutil
import tempfile
import unittest

import calibrate
import nudity_labels


class FiringsTests(unittest.TestCase):
    DETS = [{"label": "FEMALE_BREAST_EXPOSED", "score": 0.30},
            {"label": "FEMALE_BREAST_EXPOSED", "score": 0.20},
            {"label": "FEMALE_BREAST_COVERED", "score": 0.60},
            {"label": "FEET_EXPOSED", "score": 0.90},
            {"label": "FACE_FEMALE", "score": 0.99}]

    def test_anatomical_labels_never_count(self):
        # FACE_FEMALE is severity 0: it locates a subject, it is never a finding.
        out = calibrate.firings(self.DETS, {})
        self.assertNotIn("FACE_FEMALE", out)

    def test_floors_are_applied_per_label(self):
        out = calibrate.firings(self.DETS, {"FEMALE_BREAST_EXPOSED": 0.25})
        self.assertEqual(out["FEMALE_BREAST_EXPOSED"], 1)

    def test_a_tier_counts_only_what_it_masks(self):
        """This is the number that describes the review load, as opposed to detector chatter.

        Floors are given explicitly: an empty dict means DEFAULT_SCORE_FLOOR for every label, which
        would filter the fixture's scores and make the tier filter look like it did the work."""
        low = {lb: 0.10 for lb in nudity_labels.ORDER}
        pg = calibrate.firings(self.DETS, low, tier="PG")
        self.assertNotIn("FEET_EXPOSED", pg)              # severity 1, masked at no tier
        self.assertNotIn("FEMALE_BREAST_COVERED", pg)     # severity 2, masked at G only
        self.assertIn("FEMALE_BREAST_EXPOSED", pg)
        g = calibrate.firings(self.DETS, low, tier="G")
        self.assertIn("FEMALE_BREAST_COVERED", g)

    def test_an_unlisted_label_uses_the_default_floor(self):
        out = calibrate.firings([{"label": "BUTTOCKS_EXPOSED", "score": 0.30}], {},
                                default_floor=0.50)
        self.assertEqual(out, {})


class CachedSetsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _scan(self, name, dets, frames):
        d = os.path.join(self.tmp, name)
        os.makedirs(os.path.join(d, "frames"), exist_ok=True)
        for i in range(frames):
            with open(os.path.join(d, "frames", "%d.jpg" % i), "w") as f:
                f.write("x")
        with open(os.path.join(d, "detections.json"), "w") as f:
            json.dump({"detections": dets}, f)

    def test_the_directory_name_is_the_label(self):
        """It is the one thing a scan cannot derive for itself, and re-stating it on every report is
        how a clean set gets counted as a positive once and never noticed."""
        self._scan("pnf", [], 3)
        self._scan("pos_got_e01", [], 5)
        self._scan("positive_other", [], 2)
        got = {n: k for k, n, _d, _f in calibrate.cached_sets(self.tmp)}
        self.assertEqual(got, {"pnf": "clean", "pos_got_e01": "positive",
                               "positive_other": "positive"})

    def test_frames_are_counted_from_disk(self):
        self._scan("pnf", [], 7)
        self.assertEqual(calibrate.cached_sets(self.tmp)[0][3], 7)

    def test_a_directory_without_detections_is_skipped(self):
        os.makedirs(os.path.join(self.tmp, "half_done", "frames"))
        self.assertEqual(calibrate.cached_sets(self.tmp), [])

    def test_corrupt_detections_are_skipped_not_fatal(self):
        d = os.path.join(self.tmp, "broken")
        os.makedirs(d)
        with open(os.path.join(d, "detections.json"), "w") as f:
            f.write("{truncated")
        self.assertEqual(calibrate.cached_sets(self.tmp), [])

    def test_a_missing_root_is_empty_not_an_error(self):
        self.assertEqual(calibrate.cached_sets("/nonexistent/path"), [])


class CompareFloorsTests(unittest.TestCase):
    def _sets(self):
        clean = [{"label": "FEMALE_BREAST_EXPOSED", "score": 0.20}] * 10
        pos = [{"label": "FEMALE_BREAST_EXPOSED", "score": 0.80}] * 40
        return [("clean", "tv", clean, 1000), ("positive", "pos_film", pos, 1000)]

    def test_raising_a_floor_removes_clean_firings_and_keeps_positives(self):
        rep = calibrate.compare_floors(self._sets(),
                                       {"FEMALE_BREAST_EXPOSED": 0.15},
                                       {"FEMALE_BREAST_EXPOSED": 0.50})
        e = rep["labels"]["FEMALE_BREAST_EXPOSED"]
        self.assertEqual(e["clean_before"], 10)
        self.assertEqual(e["clean_after"], 0)
        self.assertEqual(e["positive_before"], 40)
        self.assertEqual(e["positive_after"], 40)

    def test_separation_is_none_rather_than_infinite_when_clean_is_zero(self):
        rep = calibrate.compare_floors(self._sets(), {"FEMALE_BREAST_EXPOSED": 0.90},
                                       {"FEMALE_BREAST_EXPOSED": 0.90})
        self.assertIsNone(rep["tiers"]["PG"]["after"]["separation"])

    def test_frames_are_summed_across_titles(self):
        sets = self._sets() + [("clean", "tv2", [], 500)]
        rep = calibrate.compare_floors(sets, {}, {})
        self.assertEqual(rep["clean_frames"], 1500)
        self.assertEqual(rep["positive_frames"], 1000)

    def test_every_tier_is_reported(self):
        rep = calibrate.compare_floors(self._sets(), {}, {})
        self.assertEqual(set(rep["tiers"]), set(nudity_labels.TIER_THRESHOLD))

    def test_the_text_form_names_the_titles_it_used(self):
        text = calibrate.format_comparison(calibrate.compare_floors(self._sets(), {}, {}))
        self.assertIn("pos_film", text)
        self.assertIn("tv", text)


if __name__ == "__main__":
    unittest.main()
