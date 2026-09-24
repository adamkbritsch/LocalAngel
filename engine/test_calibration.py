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

    def test_a_review_label_opens_dismissed_under_the_BUDGET_posture(self):
        """BUTTOCKS_EXPOSED judged 43 true / 57 false with EVERY false positive at or above the lowest
        true one, so no floor separates them and a box it placed on its own would be wrong about one
        time in two.

        REWRITTEN 2026-09-24, twice over. The count was "43 true / 13 false" — the judged store now
        holds 57 false on that label, so the old figure understated the problem by a factor of four and
        the sentence it supported ("wrong about one time in five") was wrong. And the guarantee is now
        named as the BUDGET posture's, because it is: under recall-first the same evidence gets the
        opposite default, for the reason given in calibration.opens_covered — a card that opens saying
        "doesn't count" on a label that is real 43% of the time is a pre-filled no, and a skim drops it
        with no trace. Both postures ship, so both are tested; see RecallFirstPostureTests."""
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
        """Under the budget posture, which is the one this CAL was derived under."""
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


RECALL_CAL = {"schema": 1, "source": "test", "judged_total": 363, "mode": "recall", "labels": {
    "FEMALE_BREAST_EXPOSED": {"verdict": "review", "floor": 0.40, "why": "keeps all 47"},
    "BUTTOCKS_EXPOSED": {"verdict": "review", "floor": 0.25, "why": "keeps all 43"},
    "MALE_GENITALIA_EXPOSED": {"verdict": "review", "floor": None, "why": "0 true of 32, stale"},
    "ANUS_EXPOSED": {"verdict": "unmeasured", "floor": None, "why": "never judged"},
}}


class RecallFirstPostureTests(unittest.TestCase):
    """The posture whose only guarantee is that nothing is dropped where nobody can see it.

    A false positive costs one adjudication. A false negative ships nudity into a family's living room
    and NOBODY EVER LEARNS IT HAPPENED, because the moment that was never created leaves no card, no
    segment-map entry and no coverage hole. Every test here guards that asymmetry from one side."""

    SHOTS = [(0, 500)]

    def _dets(self, label, conf=0.9):
        return [(f, label, conf, (0.3, 0.3, 0.3, 0.3)) for f in range(0, 120, 12)]

    def test_no_label_is_ever_dropped_under_a_recall_first_calibration(self):
        """The same detections that a budget calibration deletes still become a card here."""
        d = self._dets("MALE_GENITALIA_EXPOSED")
        self.assertEqual(moments.group_detections(d, self.SHOTS, 12, "PG", cal=CAL), [])
        self.assertEqual(len(moments.group_detections(d, self.SHOTS, 12, "PG", cal=RECALL_CAL)), 1)

    def test_a_hand_edited_off_verdict_cannot_drop_anything_either(self):
        """When the mode and a verdict disagree the MODE wins: it is a guarantee about the whole
        document, a verdict is one datum inside it. Getting that precedence the other way round would
        let one edited line reintroduce the failure the posture exists to prevent, and the symptom
        would be a film that came back clean."""
        edited = dict(RECALL_CAL)
        edited["labels"] = dict(RECALL_CAL["labels"],
                                MALE_GENITALIA_EXPOSED={"verdict": "off", "floor": None, "why": "x"})
        self.assertFalse(calibration.is_off(edited, "MALE_GENITALIA_EXPOSED"))
        self.assertTrue(nudity_labels.is_content("MALE_GENITALIA_EXPOSED", edited))
        self.assertEqual(len(moments.group_detections(self._dets("MALE_GENITALIA_EXPOSED"),
                                                      self.SHOTS, 12, "PG", cal=edited)), 1)

    def test_derive_refuses_to_write_an_off_verdict_under_recall_first(self):
        """A solver that produced both is inconsistent with itself, and the only way to find that out
        at the far end would be a film that came back clean. So it raises here, where there is a stack
        trace naming the label."""
        sol = {"X": {"verdict": "off", "floor": None, "why": "0 true of 32"}}
        with self.assertRaises(ValueError):
            calibration.derive(sol, mode=calibration.MODE_RECALL)
        self.assertEqual(calibration.derive(sol)["labels"]["X"]["verdict"], "off")

    def test_a_review_card_opens_COVERED_rather_than_dismissed(self):
        """The same evidence, the opposite default. A card that opens saying "doesn't count" hands the
        adjudicator a pre-filled no on a moment that is real 43% of the time (BUTTOCKS_EXPOSED, 43 true
        of 100 judged), and a bulk accept or a skim then drops it with no trace."""
        self.assertEqual(nudity_labels.suggested_decision("BUTTOCKS_EXPOSED", "PG", RECALL_CAL),
                         "black_box")
        self.assertEqual(nudity_labels.suggested_decision("BUTTOCKS_EXPOSED", "PG", CAL),
                         "doesnt_count")

    def test_a_tier_that_does_not_count_a_label_still_wins(self):
        """The TIER is Adam's policy and the calibration is evidence; the posture changes what the
        evidence may suggest, not what he decided his tiers mean. Covered nudity is not a finding at
        PG, so it opens answered whatever the mode."""
        self.assertEqual(nudity_labels.suggested_decision("FEMALE_BREAST_COVERED", "PG", RECALL_CAL),
                         "doesnt_count")
        self.assertEqual(nudity_labels.suggested_decision("FEMALE_BREAST_COVERED", "G", RECALL_CAL),
                         "black_box")

    def test_the_moment_still_gates_pass_2(self):
        """Opening covered is a suggestion, not a decision: `decision` stays pending so Submit is
        still blocked until somebody answers. The two were conflated once and review load fell 95%,
        which looked like a win and was a hole."""
        got = moments.group_detections(self._dets("BUTTOCKS_EXPOSED"), self.SHOTS, 12, "PG",
                                       cal=RECALL_CAL)
        self.assertEqual(got[0]["decision"], "pending")
        self.assertIsNone(got[0]["decision_source"])

    def test_an_unfloored_label_keeps_its_built_in_floor_rather_than_a_permissive_one(self):
        """"floor: null" means "this module has no number for you", and floor_for answers with the
        built-in table. Reading it as 0.0 would turn the label into a card per frame."""
        self.assertEqual(nudity_labels.score_floor("MALE_GENITALIA_EXPOSED", RECALL_CAL),
                         nudity_labels.SCORE_FLOOR["MALE_GENITALIA_EXPOSED"])

    def test_a_calibration_written_before_the_mode_key_existed_is_a_budget_one(self):
        """Adam's live calibration has no mode key. It must keep behaving exactly as it did, or a
        deploy silently changes every verdict on his machine."""
        self.assertEqual(calibration.mode_of(CAL), calibration.MODE_BUDGET)
        self.assertEqual(calibration.mode_of(None), calibration.MODE_BUDGET)
        self.assertTrue(calibration.is_off(CAL, "MALE_GENITALIA_EXPOSED"))

    def test_the_schema_is_not_bumped_so_an_existing_calibration_still_loads(self):
        """`load` refuses any document whose schema is not SCHEMA_VERSION and falls back to the
        built-in table. Bumping it for the mode key would silently revert Adam's machine to floors
        nobody has measured since, on the first run after a deploy."""
        self.assertEqual(calibration.derive({}, mode=calibration.MODE_RECALL)["schema"], 1)
        self.assertEqual(calibration.derive({})["schema"], 1)

    def test_the_summary_names_the_posture(self):
        """"review" means two different things under the two postures, so a line that reports verdicts
        without the mode cannot be acted on."""
        self.assertIn("recall-first", calibration.summary(RECALL_CAL))
        self.assertIn("budget-first", calibration.summary(CAL))
