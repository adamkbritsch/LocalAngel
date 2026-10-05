"""Tests for nudity_labels.py. The index order is read from the model's own metadata."""
import unittest

import nudity_labels as nl


class TestLabelSet(unittest.TestCase):
    def test_eighteen_labels_in_the_models_own_order(self):
        """Read from 640m.onnx's `names` metadata, 2026-09-22. class_id indexes ORDER directly, so a
        reordering here silently mislabels every detection."""
        self.assertEqual(len(nl.ORDER), 18)
        self.assertEqual(nl.ORDER[0], "FEMALE_GENITALIA_COVERED")
        self.assertEqual(nl.ORDER[4], "FEMALE_GENITALIA_EXPOSED")
        self.assertEqual(nl.ORDER[14], "MALE_GENITALIA_EXPOSED")
        self.assertEqual(nl.ORDER[17], "BUTTOCKS_COVERED")

    def test_the_covered_exposed_pairing_is_incomplete_and_nothing_assumes_otherwise(self):
        """There is no MALE_BREAST_COVERED and no MALE_GENITALIA_COVERED. Any code that derives one
        label from another by string substitution would invent labels the model never emits."""
        self.assertIn("MALE_BREAST_EXPOSED", nl.ORDER)
        self.assertNotIn("MALE_BREAST_COVERED", nl.ORDER)
        self.assertNotIn("MALE_GENITALIA_COVERED", nl.ORDER)

    def test_every_label_has_a_severity_and_nothing_extra_does(self):
        self.assertEqual(set(nl.SEVERITY), set(nl.ORDER))


class TestSeverity(unittest.TestCase):
    def test_anatomical_labels_are_severity_zero(self):
        """Faces and covered bellies locate a person; they are not content and must never surface
        as a card."""
        for lb in ("FACE_FEMALE", "FACE_MALE", "BELLY_COVERED", "FEET_COVERED", "ARMPITS_COVERED"):
            self.assertEqual(nl.severity(lb), 0, lb)
            self.assertFalse(nl.is_content(lb), lb)

    def test_exposed_genitalia_is_the_top_severity(self):
        for lb in ("FEMALE_GENITALIA_EXPOSED", "MALE_GENITALIA_EXPOSED", "ANUS_EXPOSED"):
            self.assertEqual(nl.severity(lb), 5, lb)

    def test_unknown_label_is_zero_not_an_exception(self):
        """A model swap that adds a label must degrade to 'ignore', never to a crash mid-film."""
        self.assertEqual(nl.severity("SOMETHING_NEW"), 0)


class TestTierBehaviour(unittest.TestCase):
    def test_exposed_is_masked_at_every_tier(self):
        for lb in ("FEMALE_GENITALIA_EXPOSED", "FEMALE_BREAST_EXPOSED", "BUTTOCKS_EXPOSED",
                   "MALE_GENITALIA_EXPOSED", "ANUS_EXPOSED"):
            for tier in ("G", "PG", "PG-13"):
                self.assertTrue(nl.masked_at(lb, tier), "%s at %s" % (lb, tier))

    def test_covered_is_masked_at_G_only(self):
        for lb in ("FEMALE_BREAST_COVERED", "BUTTOCKS_COVERED", "FEMALE_GENITALIA_COVERED"):
            self.assertTrue(nl.masked_at(lb, "G"), lb)
            self.assertFalse(nl.masked_at(lb, "PG"), lb)
            self.assertFalse(nl.masked_at(lb, "PG-13"), lb)

    def test_male_chest_is_never_masked(self):
        """user-dictated: male chest does not count at any tier."""
        for tier in ("G", "PG", "PG-13"):
            self.assertFalse(nl.masked_at("MALE_BREAST_EXPOSED", tier), tier)

    def test_anatomical_labels_are_never_masked(self):
        for tier in ("G", "PG", "PG-13"):
            self.assertFalse(nl.masked_at("FACE_FEMALE", tier))

    def test_suggested_decision_follows_the_tier(self):
        self.assertEqual(nl.suggested_decision("FEMALE_BREAST_EXPOSED", "PG"), "black_box")
        self.assertEqual(nl.suggested_decision("FEMALE_BREAST_COVERED", "PG"), "doesnt_count")
        self.assertEqual(nl.suggested_decision("FEMALE_BREAST_COVERED", "G"), "black_box")

    def test_unknown_tier_falls_back_rather_than_masking_nothing(self):
        self.assertTrue(nl.masked_at("FEMALE_BREAST_EXPOSED", "nonsense"))


class TestReviewFloorVsMaskFloor(unittest.TestCase):
    """The floor that decides whether a moment EXISTS is not the floor that justifies a box.

    Live-caught 2026-09-24: `group_detections` gated existence on the calibrated floor, which the
    solver had chosen for precision, and 65 of 70 exposed-breast detections in one episode were
    discarded before anything could show them.
    """

    def _cal(self, mode, **labels):
        return {"schema": 1, "mode": mode, "labels": labels}

    def test_budget_first_is_unchanged(self):
        """Every machine today has a calibration with no `mode` at all, so this is the live path:
        lowering a floor under a posture nobody selected would mirror the bug it fixes."""
        cal = self._cal("budget", FEMALE_BREAST_EXPOSED={"verdict": "mask", "floor": 0.60,
                                                         "rate_floor": 0.45})
        self.assertEqual(nl.review_floor("FEMALE_BREAST_EXPOSED", cal),
                         nl.score_floor("FEMALE_BREAST_EXPOSED", cal))
        self.assertEqual(nl.review_floor("FEMALE_BREAST_EXPOSED", cal), 0.60)

    def test_a_calibration_with_no_mode_key_reads_as_budget(self):
        cal = {"schema": 1, "labels": {"FEMALE_BREAST_EXPOSED": {"verdict": "mask", "floor": 0.60,
                                                                 "rate_floor": 0.45}}}
        self.assertEqual(nl.review_floor("FEMALE_BREAST_EXPOSED", cal), 0.60)

    def test_recall_first_reviews_far_below_the_mask_floor(self):
        """The measured case. 0.24 is the built-in floor, itself recorded as "was 0.18; 3 FPs,
        median 0.221" — so review reaches every one of the 70 detections while the box still needs
        0.60."""
        cal = self._cal("recall", FEMALE_BREAST_EXPOSED={"verdict": "mask", "floor": 0.60,
                                                         "rate_floor": 0.45})
        self.assertEqual(nl.review_floor("FEMALE_BREAST_EXPOSED", cal), 0.24)
        self.assertEqual(nl.score_floor("FEMALE_BREAST_EXPOSED", cal), 0.60)
        self.assertLess(nl.review_floor("FEMALE_BREAST_EXPOSED", cal),
                        nl.score_floor("FEMALE_BREAST_EXPOSED", cal))

    def test_a_lower_rate_floor_wins_under_recall(self):
        """The same question asked with more evidence. BUTTOCKS_EXPOSED measured a rate floor of
        0.10 against a built-in 0.30."""
        cal = self._cal("recall", BUTTOCKS_EXPOSED={"verdict": "review", "floor": 0.35,
                                                    "rate_floor": 0.10})
        self.assertEqual(nl.review_floor("BUTTOCKS_EXPOSED", cal), 0.10)

    def test_a_higher_rate_floor_never_raises_the_review_floor(self):
        """A rate floor ABOVE the built-in must not cost recall — recall-first may lower a floor and
        never raise one."""
        cal = self._cal("recall", MALE_GENITALIA_EXPOSED={"verdict": "review", "floor": 0.5,
                                                          "rate_floor": 0.60})
        self.assertEqual(nl.review_floor("MALE_GENITALIA_EXPOSED", cal), 0.36)

    def test_an_unmeasured_label_keeps_its_built_in_floor(self):
        cal = self._cal("recall", ANUS_EXPOSED={"verdict": "unmeasured", "floor": None,
                                                "rate_floor": None})
        self.assertEqual(nl.review_floor("ANUS_EXPOSED", cal), 0.15)

    def test_no_calibration_at_all_is_the_built_in_table(self):
        for label in ("FEMALE_BREAST_EXPOSED", "BUTTOCKS_EXPOSED", "SOMETHING_UNKNOWN"):
            self.assertEqual(nl.review_floor(label, None), nl.score_floor(label, None))

    def test_the_review_floor_is_never_above_the_mask_floor_under_recall(self):
        """The invariant the posture rests on. A review floor above the mask floor would mean a
        detection good enough to place a box on was not good enough to show."""
        cal = self._cal(
            "recall",
            FEMALE_BREAST_EXPOSED={"verdict": "mask", "floor": 0.60, "rate_floor": 0.45},
            BUTTOCKS_EXPOSED={"verdict": "review", "floor": 0.35, "rate_floor": 0.10},
            MALE_GENITALIA_EXPOSED={"verdict": "review", "floor": 0.36, "rate_floor": 0.60},
            ANUS_EXPOSED={"verdict": "unmeasured", "floor": None, "rate_floor": None})
        for label in cal["labels"]:
            self.assertLessEqual(nl.review_floor(label, cal), nl.score_floor(label, cal), label)


class TestScoreFloors(unittest.TestCase):
    def test_the_labels_that_matter_have_the_lowest_floors(self):
        """nudenet pools all 18 classes into one 0.25 NMS threshold. A content filter wants the
        opposite: high recall on the few labels that matter, nothing on the rest."""
        self.assertLess(nl.score_floor("FEMALE_GENITALIA_EXPOSED"), nl.score_floor("FEET_EXPOSED"))
        self.assertLess(nl.score_floor("FEMALE_BREAST_EXPOSED"), nl.DEFAULT_SCORE_FLOOR)

    def test_every_floor_is_a_probability(self):
        for lb in nl.ORDER:
            self.assertTrue(0.0 < nl.score_floor(lb) <= 1.0, lb)


if __name__ == "__main__":
    unittest.main()
