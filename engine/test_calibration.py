"""The seam between what was measured and what the detector does.

Every test here guards the same property from a different side: an uncalibrated machine must behave
exactly as it did before, and a calibrated one must actually change."""

import json
import os
import shutil
import tempfile
import unittest

import calibration
import moments
import nudity_labels


CAL = {"schema": 1, "source": "test", "judged_total": 363, "labels": {
    "FEMALE_BREAST_EXPOSED": {"verdict": "mask", "floor": 0.60, "why": "clean at 0.60"},
    "BUTTOCKS_EXPOSED": {"verdict": "review", "floor": 0.35, "why": "precision 0.78"},
    "MALE_GENITALIA_EXPOSED": {"verdict": "off", "floor": None, "why": "0 true of 32"},
    "ANUS_EXPOSED": {"verdict": "unmeasured", "floor": None, "why": "never fired"},
}}


class SilenceMeansDefaultTests(unittest.TestCase):
    """The built-in table is the honest default. A machine that has never been calibrated must
    behave as it did, not fall back to something more permissive."""

    def test_no_calibration_reproduces_the_built_in_floor(self):
        for lab in ("FEMALE_BREAST_EXPOSED", "BUTTOCKS_EXPOSED", "FEET_EXPOSED", "NOT_A_LABEL"):
            self.assertEqual(nudity_labels.score_floor(lab, None), nudity_labels.score_floor(lab))

    def test_a_label_the_calibration_never_mentions_keeps_its_built_in_floor(self):
        """The calibration speaks only about labels it measured, and the detector has eighteen."""
        self.assertEqual(nudity_labels.score_floor("FEET_EXPOSED", CAL),
                         nudity_labels.score_floor("FEET_EXPOSED"))
        self.assertTrue(nudity_labels.is_content("FEMALE_BREAST_COVERED", CAL))

    def test_an_absent_label_is_not_off(self):
        self.assertFalse(calibration.is_off(CAL, "FEMALE_BREAST_COVERED"))
        self.assertFalse(calibration.is_off(None, "MALE_GENITALIA_EXPOSED"))

    def test_may_mask_defaults_to_true_when_the_calibration_is_silent(self):
        self.assertTrue(calibration.may_mask(None, "BUTTOCKS_EXPOSED"))
        self.assertTrue(calibration.may_mask(CAL, "FEMALE_BREAST_COVERED"))


class VerdictTests(unittest.TestCase):
    def test_an_off_label_produces_no_moment_at_all(self):
        """Expressing off as a very high floor would leave it firing occasionally with nobody able
        to say why — the failure MALE_GENITALIA_EXPOSED demonstrated at 0 true out of 32."""
        self.assertFalse(nudity_labels.is_content("MALE_GENITALIA_EXPOSED", CAL))
        self.assertTrue(nudity_labels.is_content("MALE_GENITALIA_EXPOSED", None))

    def test_unmeasured_is_NOT_off(self):
        """It is an admission that the data cannot support a claim. Disabling on that basis would
        silently drop whatever the label was going to find."""
        self.assertTrue(nudity_labels.is_content("ANUS_EXPOSED", CAL))
        self.assertFalse(calibration.is_off(CAL, "ANUS_EXPOSED"))

    def test_a_review_label_raises_a_card_but_does_not_open_as_a_box(self):
        """BUTTOCKS_EXPOSED judged 43 true / 13 false with EVERY false positive at or above the
        lowest true one, so a box it placed on its own would be wrong about one time in five."""
        self.assertTrue(nudity_labels.is_content("BUTTOCKS_EXPOSED", CAL))
        self.assertFalse(nudity_labels.masked_at("BUTTOCKS_EXPOSED", "PG", CAL))
        self.assertEqual(nudity_labels.suggested_decision("BUTTOCKS_EXPOSED", "PG", CAL),
                         "doesnt_count")
        self.assertTrue(nudity_labels.masked_at("BUTTOCKS_EXPOSED", "PG", None))

    def test_a_mask_label_still_masks(self):
        self.assertTrue(nudity_labels.masked_at("FEMALE_BREAST_EXPOSED", "PG", CAL))
        self.assertEqual(nudity_labels.suggested_decision("FEMALE_BREAST_EXPOSED", "PG", CAL),
                         "black_box")

    def test_the_calibrated_floor_replaces_the_built_in_one(self):
        self.assertEqual(nudity_labels.score_floor("FEMALE_BREAST_EXPOSED", CAL), 0.60)
        self.assertNotEqual(nudity_labels.score_floor("FEMALE_BREAST_EXPOSED"), 0.60)


class GroupingTests(unittest.TestCase):
    SHOTS = [(0, 500)]

    def _dets(self, label, conf):
        return [(f, label, conf, (0.3, 0.3, 0.3, 0.3)) for f in range(0, 120, 12)]

    def test_an_off_label_yields_no_moments_from_the_same_detections(self):
        d = self._dets("MALE_GENITALIA_EXPOSED", 0.9)
        self.assertTrue(moments.group_detections(d, self.SHOTS, 12, "PG"))
        self.assertEqual(moments.group_detections(d, self.SHOTS, 12, "PG", cal=CAL), [])

    def test_the_calibrated_floor_actually_filters(self):
        """0.50 clears the built-in 0.24 and fails the calibrated 0.60."""
        d = self._dets("FEMALE_BREAST_EXPOSED", 0.50)
        self.assertTrue(moments.group_detections(d, self.SHOTS, 12, "PG"))
        self.assertEqual(moments.group_detections(d, self.SHOTS, 12, "PG", cal=CAL), [])

    def test_a_review_label_still_produces_a_card_just_not_a_box(self):
        d = self._dets("BUTTOCKS_EXPOSED", 0.9)
        got = moments.group_detections(d, self.SHOTS, 12, "PG", cal=CAL)
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["suggested_decision"], "doesnt_count")


class PersistenceTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_a_missing_calibration_is_a_reason_and_the_built_in_table_stands(self):
        """NOT an empty calibration: an empty one reads as "every label unmeasured" and could
        disable the detector on a machine that simply had not been calibrated yet."""
        cal, why = calibration.load(calibration.calibration_path(self.d))
        self.assertIsNone(cal)
        self.assertIn("built-in floors", why)

    def test_a_corrupt_or_future_calibration_falls_back_rather_than_half_applying(self):
        p = calibration.calibration_path(self.d)
        open(p, "w").write("{not json")
        self.assertIsNone(calibration.load(p)[0])
        with open(p, "w") as fh:
            json.dump({"schema": 99, "labels": {}}, fh)
        cal, why = calibration.load(p)
        self.assertIsNone(cal)
        self.assertIn("schema", why)

    def test_it_round_trips_and_the_save_is_atomic(self):
        p = calibration.calibration_path(self.d)
        calibration.save(CAL, p)
        self.assertFalse(os.path.exists(p + ".part"))
        back, why = calibration.load(p)
        self.assertEqual(why, "ok")
        self.assertEqual(back["labels"], CAL["labels"])

    def test_derive_keeps_the_reasoning_verbatim(self):
        """A floor whose reasoning is lost cannot be revisited, and these floors have already been
        revised twice on evidence that arrived later."""
        sol = {"X": {"verdict": "mask", "floor": 0.6, "why": "because measured",
                     "rate_floor": 0.35, "judged": {"why": "47 true / 23 false"}}}
        cal = calibration.derive(sol, source="unit", judged_total=70)
        e = cal["labels"]["X"]
        self.assertEqual(e["why"], "because measured")
        self.assertEqual(e["judged"], "47 true / 23 false")
        self.assertEqual(e["rate_floor"], 0.35)

    def test_derive_skips_a_verdict_it_does_not_understand(self):
        cal = calibration.derive({"X": {"verdict": "perhaps", "floor": 0.5}})
        self.assertEqual(cal["labels"], {})

    def test_the_summary_names_every_label_it_turned_off(self):
        text = calibration.summary(CAL)
        self.assertIn("off: MALE_GENITALIA_EXPOSED", text)
        self.assertIn("363 judged", text)
        self.assertIn("built-in floors", calibration.summary(None))


if __name__ == "__main__":
    unittest.main()


class ProfilePreDecisionTests(unittest.TestCase):
    """A preset is a suggestion Adam confirms — but a moment its tier does not count is work the
    profile has already answered, and presenting it as work to do is what made a 22-moment test clip
    open with 13 cards nobody needed to click."""

    SHOTS = [(0, 500)]

    def _dets(self, label, conf=0.9):
        return [(f, label, conf, (0.3, 0.3, 0.3, 0.3)) for f in range(0, 120, 12)]

    def test_a_label_the_tier_does_not_count_opens_already_decided(self):
        got = moments.group_detections(self._dets("FEMALE_BREAST_COVERED"), self.SHOTS, 12, "PG")
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["decision"], "doesnt_count")
        self.assertEqual(got[0]["decision_source"], "profile")

    def test_a_label_the_tier_DOES_count_is_left_pending_for_a_human(self):
        got = moments.group_detections(self._dets("FEMALE_BREAST_EXPOSED"), self.SHOTS, 12, "PG")
        self.assertEqual(got[0]["decision"], "pending")
        self.assertIsNone(got[0]["decision_source"])

    def test_the_same_label_IS_pending_at_a_stricter_tier(self):
        """Covered nudity counts at G and does not at PG. The pre-decision has to follow the tier,
        not the label."""
        g = moments.group_detections(self._dets("FEMALE_BREAST_COVERED"), self.SHOTS, 12, "G")
        self.assertEqual(g[0]["decision"], "pending")

    def test_a_calibrated_review_label_STILL_NEEDS_A_DECISION(self):
        """The tier not counting a label is policy and safe to pre-decide. A calibration verdict of
        "review" is the opposite: BUTTOCKS_EXPOSED judged 43 true out of 56, so it is usually real —
        it just cannot be trusted to place a box unasked. Pre-deciding it would ship a bare backside
        unmasked unless Adam noticed a card that was already answered."""
        got = moments.group_detections(self._dets("BUTTOCKS_EXPOSED"), self.SHOTS, 12, "PG", cal=CAL)
        self.assertEqual(got[0]["decision"], "pending")
        self.assertIsNone(got[0]["decision_source"])
        # but the card does not open pretending a box is coming
        self.assertEqual(got[0]["suggested_decision"], "doesnt_count")

    def test_the_card_still_exists_and_can_be_overridden(self):
        """Pre-deciding must not mean hiding: a missed region is the expensive error, and the card
        is how it stays visible."""
        got = moments.group_detections(self._dets("FEMALE_BREAST_COVERED"), self.SHOTS, 12, "PG")
        self.assertTrue(got)
        self.assertIn("suggested_decision", got[0])


class ProfileDecisionsAreNotCarriedTests(unittest.TestCase):
    def test_a_profile_decision_does_not_survive_a_re_derivation(self):
        """The profile is re-applied every time. Carrying one would keep a moment marked "doesn't
        count" after a tier change that made it count — and it would look exactly like a decision
        Adam had made."""
        import segmap
        old = [segmap.new_moment("m0", "nudity", "FEMALE_BREAST_COVERED", 0, 100, 0, severity=2)]
        old[0]["decision"] = "doesnt_count"
        old[0]["decision_source"] = "profile"
        new = [segmap.new_moment("m0", "nudity", "FEMALE_BREAST_COVERED", 0, 100, 0, severity=2)]
        out, carried, dropped = segmap.carry_decisions(old, new)
        self.assertEqual(carried, 0)
        self.assertEqual(out[0]["decision"], "pending")

    def test_a_human_decision_is_still_carried(self):
        import segmap
        old = [segmap.new_moment("m0", "nudity", "FEMALE_BREAST_EXPOSED", 0, 100, 0, severity=4)]
        old[0]["decision"] = "black_box"
        old[0]["decision_source"] = "me"
        new = [segmap.new_moment("m0", "nudity", "FEMALE_BREAST_EXPOSED", 0, 100, 0, severity=4)]
        out, carried, _ = segmap.carry_decisions(old, new)
        self.assertEqual(carried, 1)
        self.assertEqual(out[0]["decision_source"], "me")

    def test_a_bulk_rule_decision_is_carried_because_a_human_invoked_it(self):
        import segmap
        old = [segmap.new_moment("m0", "nudity", "FEMALE_BREAST_EXPOSED", 0, 100, 0, severity=4)]
        old[0]["decision"] = "doesnt_count"
        old[0]["decision_source"] = "bulk_rule"
        new = [segmap.new_moment("m0", "nudity", "FEMALE_BREAST_EXPOSED", 0, 100, 0, severity=4)]
        out, carried, _ = segmap.carry_decisions(old, new)
        self.assertEqual(carried, 1)

    def test_a_profile_decision_is_not_counted_as_review_Adam_would_lose(self):
        """`dropped` is how much of his review a threshold change just cost him. Counting a machine
        pre-decision in that number would make an honest tweak look expensive."""
        import segmap
        old = [segmap.new_moment("m%d" % i, "nudity", "FEMALE_BREAST_COVERED", i * 200,
                                 i * 200 + 100, i, severity=2) for i in range(5)]
        for m in old:
            m["decision"], m["decision_source"] = "doesnt_count", "profile"
        out, carried, dropped = segmap.carry_decisions(old, [])
        self.assertEqual((carried, dropped), (0, 0))
