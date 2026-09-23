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
