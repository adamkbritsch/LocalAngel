"""Tests for segmap.py. carry_decisions is the delicate one: it protects Adam's review from being
silently discarded when a threshold changes."""
import os
import shutil
import tempfile
import unittest

import segmap


def mom(mid, cat="nudity", label="FEMALE_BREAST_EXPOSED", a=100, b=200, shot=3,
        decision="pending", bucket="review"):
    m = segmap.new_moment(mid, cat, label, a, b, shot, bucket=bucket)
    m["decision"] = decision
    if decision != "pending":
        m["decision_source"] = "me"
    return m


class TestStateMachine(unittest.TestCase):
    def test_happy_path(self):
        m = segmap.new_map("f", "s.mkv", 100.0, "24/1", 1920, 1080)
        for s in ("pass1_queued", "pass1_running", "awaiting_review", "ready_for_pass_2",
                  "pass2_queued", "pass2_running", "done"):
            ok, why = segmap.set_state(m, s)
            self.assertTrue(ok, why)

    def test_cannot_skip_review(self):
        """The whole point of the app is the human step; the machine must not be able to route
        around it."""
        m = segmap.new_map("f", "s.mkv", 100.0, "24/1", 1920, 1080)
        segmap.set_state(m, "pass1_queued")
        segmap.set_state(m, "pass1_running")
        self.assertFalse(segmap.set_state(m, "pass2_running")[0])
        self.assertFalse(segmap.set_state(m, "ready_for_pass_2")[0])

    def test_failed_is_reachable_from_every_active_state(self):
        for s in ("unscanned", "pass1_queued", "pass1_running", "awaiting_review",
                  "ready_for_pass_2", "pass2_queued", "pass2_running", "awaiting_mask_qc"):
            self.assertTrue(segmap.can_transition(s, "failed"), s)

    def test_failed_can_be_retried_without_rescanning(self):
        """A failed Pass 2 must not force Pass 1 again — that would throw away a 27-minute scan."""
        self.assertTrue(segmap.can_transition("failed", "ready_for_pass_2"))

    def test_same_state_is_allowed_so_runners_are_idempotent(self):
        self.assertTrue(segmap.can_transition("pass1_running", "pass1_running"))

    def test_unknown_state_is_refused(self):
        m = segmap.new_map("f", "s.mkv", 100.0, "24/1", 1920, 1080)
        self.assertFalse(segmap.set_state(m, "nonsense")[0])


class TestCarryDecisions(unittest.TestCase):
    def test_a_widened_moment_keeps_its_decision(self):
        """Lowering a threshold widens a moment. That is exactly when a decision must survive."""
        old = [mom("m1", a=100, b=200, decision="black_box")]
        new = [mom("m1", a=90, b=240)]
        out, carried, dropped = segmap.carry_decisions(old, new)
        self.assertEqual(out[0]["decision"], "black_box")
        self.assertEqual((carried, dropped), (1, 0))

    def test_identity_ignores_frame_bounds_but_respects_label_and_shot(self):
        """A different label in the same shot is a DIFFERENT finding and must not inherit."""
        old = [mom("m1", label="FEMALE_BREAST_EXPOSED", decision="black_box")]
        new = [mom("m2", label="BUTTOCKS_EXPOSED")]
        out, carried, dropped = segmap.carry_decisions(old, new)
        self.assertEqual(out[0]["decision"], "pending")
        self.assertEqual((carried, dropped), (0, 1))

    def test_the_same_span_under_a_different_shot_NUMBER_does_inherit(self):
        """This test used to assert the opposite, and the opposite was wrong. If two moments cover
        the identical span and differ only in shot index, the shot LIST changed — that is the only
        way the number can move while the frames do not — and a re-derivation of the shot list is
        precisely when a decision must survive. Keying identity on the index meant that fixing the
        scene-cut threshold on the first real film renumbered shot 0 to shot 144 and would have
        discarded every decision Adam had made."""
        old = [mom("m1", shot=3, decision="blackout")]
        new = [mom("m2", shot=4)]
        self.assertEqual(segmap.carry_decisions(old, new)[0][0]["decision"], "blackout")

    def test_a_moment_that_moved_somewhere_else_still_does_not_inherit(self):
        """What actually distinguishes "the same finding" is the span, and that check is unchanged."""
        old = [mom("m1", a=100, b=200, shot=3, decision="blackout")]
        new = [mom("m2", a=50000, b=50100, shot=4)]
        self.assertEqual(segmap.carry_decisions(old, new)[0][0]["decision"], "pending")

    def test_barely_overlapping_moments_do_not_inherit(self):
        """If re-derivation moved a moment somewhere else in the shot, it is not the same finding."""
        old = [mom("m1", a=100, b=200, decision="skip")]
        new = [mom("m2", a=195, b=400)]
        out, carried, _ = segmap.carry_decisions(old, new, min_overlap=0.5)
        self.assertEqual(out[0]["decision"], "pending")
        self.assertEqual(carried, 0)

    def test_reports_how_many_decisions_were_lost(self):
        """The number Adam cares about: how much of his review a config change just cost. A silent
        zero would let a tweak quietly discard an evening of work."""
        old = [mom("a", a=100, b=200, decision="black_box"),
               mom("b", a=500, b=600, shot=9, decision="blackout"),
               mom("c", a=900, b=950, shot=12, decision="doesnt_count")]
        new = [mom("a2", a=100, b=210)]
        _out, carried, dropped = segmap.carry_decisions(old, new)
        self.assertEqual(carried, 1)
        self.assertEqual(dropped, 2)

    def test_pending_old_moments_are_not_counted_as_lost(self):
        """Only DECIDED moments represent work. Undecided ones cost nothing to re-derive."""
        old = [mom("a", decision="pending"), mom("b", shot=9, decision="pending")]
        _out, carried, dropped = segmap.carry_decisions(old, [mom("x", shot=99)])
        self.assertEqual((carried, dropped), (0, 0))

    def test_one_old_decision_is_not_reused_for_two_new_moments(self):
        """A shot that splits into two moments must not have one decision cloned onto both — that
        would fabricate consent Adam never gave for the second."""
        old = [mom("a", a=100, b=300, decision="black_box")]
        new = [mom("x", a=100, b=200), mom("y", a=200, b=300)]
        out, carried, _ = segmap.carry_decisions(old, new)
        self.assertEqual(carried, 1)
        self.assertEqual(sum(1 for m in out if m["decision"] == "black_box"), 1)

    def test_does_not_mutate_the_inputs(self):
        old = [mom("a", decision="black_box")]
        new = [mom("a")]
        segmap.carry_decisions(old, new)
        self.assertEqual(new[0]["decision"], "pending")

    def test_empty_inputs_are_safe(self):
        self.assertEqual(segmap.carry_decisions([], []), ([], 0, 0))
        self.assertEqual(segmap.carry_decisions(None, None), ([], 0, 0))


class TestOverlapFraction(unittest.TestCase):
    def test_measures_against_the_shorter_range(self):
        """Not IoU: a re-derivation that widens a moment a lot should still be recognised, and an
        IoU would fall below any sane threshold."""
        a = {"start_frame": 100, "end_frame": 200}
        b = {"start_frame": 100, "end_frame": 1000}
        self.assertEqual(segmap.overlap_fraction(a, b), 1.0)

    def test_disjoint_is_zero(self):
        self.assertEqual(segmap.overlap_fraction(
            {"start_frame": 0, "end_frame": 10}, {"start_frame": 50, "end_frame": 60}), 0.0)

    def test_zero_length_range_does_not_divide_by_zero(self):
        segmap.overlap_fraction({"start_frame": 5, "end_frame": 5},
                                {"start_frame": 0, "end_frame": 10})


class TestGating(unittest.TestCase):
    def test_undecided_gating_moment_blocks_pass2(self):
        m = segmap.new_map("f", "s.mkv", 1.0, "24/1", 1920, 1080)
        m["moments"] = [mom("a", bucket="review")]
        ok, why = segmap.ready_for_pass2(m)
        self.assertFalse(ok)
        self.assertIn("undecided", why)

    def test_low_confidence_does_not_gate(self):
        """The low-confidence bucket is collapsed by default; requiring decisions on it would make
        every film unfinishable."""
        m = segmap.new_map("f", "s.mkv", 1.0, "24/1", 1920, 1080)
        m["moments"] = [mom("a", bucket="low_confidence")]
        self.assertTrue(segmap.ready_for_pass2(m)[0])

    def test_all_decided_passes(self):
        m = segmap.new_map("f", "s.mkv", 1.0, "24/1", 1920, 1080)
        m["moments"] = [mom("a", bucket="review", decision="black_box"),
                        mom("b", bucket="high_confidence", decision="doesnt_count")]
        self.assertTrue(segmap.ready_for_pass2(m)[0])

    def test_counts_by_bucket(self):
        m = segmap.new_map("f", "s.mkv", 1.0, "24/1", 1920, 1080)
        m["moments"] = [mom("a", bucket="review", decision="black_box"),
                        mom("b", bucket="review"),
                        mom("c", bucket="low_confidence")]
        c = segmap.counts_by_bucket(m)
        self.assertEqual(c["review"], {"total": 2, "decided": 1})
        self.assertEqual(c["low_confidence"], {"total": 1, "decided": 0})


class TestPersistence(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_roundtrip(self):
        m = segmap.new_map("fp1", "A Film (2020).mkv", 6900.0, "24000/1001", 3840, 2160)
        p = segmap.map_path(self.d, "fp1")
        segmap.save(m, p)
        got, why = segmap.load(p)
        self.assertEqual(why, "loaded")
        self.assertEqual(got["fingerprint"], "fp1")

    def test_rate_is_stored_as_an_exact_rational_string(self):
        """A float rate would silently break every frame number derived from it."""
        m = segmap.new_map("fp1", "s.mkv", 1.0, "24000/1001", 1920, 1080)
        p = segmap.map_path(self.d, "fp1")
        segmap.save(m, p)
        got, _ = segmap.load(p)
        self.assertEqual(got["media"]["rate"], "24000/1001")
        self.assertIsInstance(got["media"]["rate"], str)

    def test_save_leaves_no_part_file_behind(self):
        m = segmap.new_map("fp1", "s.mkv", 1.0, "24/1", 1920, 1080)
        p = segmap.map_path(self.d, "fp1")
        segmap.save(m, p)
        self.assertFalse(os.path.exists(p + ".part"))

    def test_unreadable_returns_none_not_a_partial_map(self):
        """A caller treating a half-map as authoritative would re-derive over Adam's decisions."""
        p = os.path.join(self.d, "bad.json")
        open(p, "w").write("{truncated")
        got, why = segmap.load(p)
        self.assertIsNone(got)
        self.assertIn("unreadable", why)

    def test_a_non_map_json_is_rejected(self):
        p = os.path.join(self.d, "other.json")
        open(p, "w").write('{"hello": 1}')
        self.assertIsNone(segmap.load(p)[0])

    def test_schema_mismatch_is_flagged_but_readable(self):
        """Returning the doc lets a migration read it; the reason stops a blind overwrite."""
        m = segmap.new_map("fp1", "s.mkv", 1.0, "24/1", 1920, 1080)
        p = segmap.map_path(self.d, "fp1")
        segmap.save(m, p)
        doc, _ = segmap.load(p)
        doc["schema"] = 99
        with open(p, "w") as f:
            import json
            json.dump(doc, f)
        got, why = segmap.load(p)
        self.assertIsNotNone(got)
        self.assertIn("migrate", why)

    def test_path_is_fingerprint_named_so_a_rename_cannot_orphan_it(self):
        self.assertEqual(os.path.basename(segmap.map_path("/c", "abc123")), "abc123.json")




class TestStateTransitionsAreCheckedByCallers(unittest.TestCase):
    """Regression: pass1 called set_state(sm, "pass1_running") straight from "unscanned", which the
    machine refuses, and ignored the (ok, reason) it got back. The film finished a full scan with a
    populated map still marked `unscanned` — so nothing downstream would have offered it for
    review."""

    def test_unscanned_cannot_jump_to_running(self):
        self.assertFalse(segmap.can_transition("unscanned", "pass1_running"))

    def test_the_legal_route_is_through_queued(self):
        m = segmap.new_map("f", "s.mkv", 1.0, "24/1", 1920, 1080)
        self.assertTrue(segmap.set_state(m, "pass1_queued")[0])
        self.assertTrue(segmap.set_state(m, "pass1_running")[0])
        self.assertEqual(m["state"], "pass1_running")

    def test_set_state_reports_refusal_rather_than_raising(self):
        """It returns (False, reason) so a caller CAN ignore it — which is exactly what happened,
        so every caller must check."""
        m = segmap.new_map("f", "s.mkv", 1.0, "24/1", 1920, 1080)
        ok, why = segmap.set_state(m, "pass1_running")
        self.assertFalse(ok)
        self.assertIn("illegal transition", why)
        self.assertEqual(m["state"], "unscanned", "a refused transition must not mutate the state")


class GateSeverityTests(unittest.TestCase):
    """ready_for_pass2 is deliberately redundant with moments.bucket_for, so a future bucketing
    change cannot re-open the hole on its own."""

    def _m(self, **kw):
        m = {"id": "a", "category": "nudity", "label": "X", "start_frame": 10, "end_frame": 20,
             "severity": 5, "bucket": "low_confidence", "decision": "pending"}
        m.update(kw)
        return {"tier": kw.pop("tier", "PG"), "moments": [m]}

    def test_a_severe_undecided_moment_gates_whatever_its_bucket(self):
        ok, why = segmap.ready_for_pass2(self._m())
        self.assertFalse(ok)
        self.assertIn("undecided", why)

    def test_a_trivial_low_confidence_moment_still_does_not_gate(self):
        ok, _why = segmap.ready_for_pass2(self._m(severity=1))
        self.assertTrue(ok)

    def test_the_tier_sets_what_counts_as_severe(self):
        # severity 2 gates at G (threshold 2) and not at PG (threshold 4)
        g = {"tier": "G", "moments": [dict(self._m(severity=2)["moments"][0])]}
        pg = {"tier": "PG", "moments": [dict(self._m(severity=2)["moments"][0])]}
        self.assertFalse(segmap.ready_for_pass2(g)[0])
        self.assertTrue(segmap.ready_for_pass2(pg)[0])

    def test_language_is_not_judged_by_visual_severity(self):
        sm = {"tier": "PG", "moments": [{"id": "a", "category": "language", "severity": 5,
                                         "bucket": "low_confidence", "decision": "pending"}]}
        self.assertTrue(segmap.ready_for_pass2(sm)[0])


class DecisionFitTests(unittest.TestCase):
    def test_language_takes_mutes_not_boxes(self):
        self.assertTrue(segmap.decision_fits("language", "mute"))
        self.assertTrue(segmap.decision_fits("language", "bleep"))
        self.assertFalse(segmap.decision_fits("language", "black_box"))
        self.assertFalse(segmap.decision_fits("language", "blackout"))

    def test_visual_categories_take_boxes_not_mutes(self):
        for cat in ("nudity", "violence", "sexual"):
            self.assertTrue(segmap.decision_fits(cat, "black_box"))
            self.assertTrue(segmap.decision_fits(cat, "blackout"))
            self.assertFalse(segmap.decision_fits(cat, "mute"))
            self.assertFalse(segmap.decision_fits(cat, "bleep"))

    def test_doesnt_count_fits_everything(self):
        for cat in ("language", "nudity", "violence", "sexual"):
            self.assertTrue(segmap.decision_fits(cat, "doesnt_count"))

    def test_skip_fits_nothing_because_nothing_renders_it(self):
        """Found 2026-10-06. Pass 2 has never implemented `skip` — pass2.approved_visual says so, and a
        cut would change the frame count the RPU must match — so a skipped nudity moment shipped with
        its picture and sound untouched while the gate counted it as decided. The adjudicator's brief
        called it "the most destructive option". It now fits no category, so every writer refuses it."""
        import pass2
        for cat in ("language", "nudity", "violence", "sexual"):
            self.assertFalse(segmap.decision_fits(cat, "skip"), cat)
        self.assertNotIn("skip", pass2.MASK_DECISIONS + pass2.MUTE_DECISIONS)

    def test_a_film_already_carrying_skip_is_blocked_at_the_gate(self):
        """Maps written before the fix can hold one. The gate's existing inert-decision clause is what
        catches it: decided-but-renders-nothing reads as reviewed and is the more dangerous state."""
        sm = segmap.new_map("fp", "Film.mkv", 100.0, "24000/1001", 3840, 2160)
        m = segmap.new_moment("m0", "nudity", "FEMALE_BREAST_EXPOSED", 0, 100, 0, severity=4,
                              bucket="review")
        m["decision"], m["decision_source"] = "skip", "me"
        sm["moments"] = [m]
        ok, why = segmap.ready_for_pass2(sm)
        self.assertFalse(ok)
        self.assertIn("does nothing for their category", why)

    def test_pending_fits_nothing_because_it_is_the_absence_of_a_decision(self):
        for cat in ("language", "nudity"):
            self.assertFalse(segmap.decision_fits(cat, "pending"))

    def test_an_unknown_category_falls_back_to_the_schema(self):
        self.assertTrue(segmap.decision_fits("something_new", "mute"))
        self.assertFalse(segmap.decision_fits("something_new", "nonsense"))


if __name__ == "__main__":
    unittest.main()


class IdentityAcrossAShotRederivationTests(unittest.TestCase):
    """moment_identity used to include the shot INDEX. A shot is the natural unit for a moment —
    that part was right — but its index is a position in a list derived from cached scores, so
    re-deriving the shot list renumbers every moment in the film. Measured on the first real film:
    fixing the scene-cut threshold moved one moment from shot 0 to shot 144 and another from shot 0
    to shot 1102, which made every old moment unrecognisable."""

    def _m(self, mid, label, a, b, shot, decision=None, rep=None):
        m = segmap.new_moment(mid, "nudity", label, a, b, shot, severity=4)
        if decision:
            m["decision"], m["decision_source"] = decision, "me"
        if rep:
            m["review_assets"] = {"representative": rep}
        return m

    def test_a_decision_survives_a_shot_renumbering(self):
        old = [self._m("m0", "FEMALE_BREAST_EXPOSED", 12163, 12363, 0, "black_box")]
        new = [self._m("x0", "FEMALE_BREAST_EXPOSED", 12163, 12363, 144)]
        out, carried, dropped = segmap.carry_decisions(old, new)
        self.assertEqual((carried, dropped), (1, 0))
        self.assertEqual(out[0]["decision"], "black_box")

    def test_a_moment_that_moved_elsewhere_entirely_is_NOT_matched(self):
        """Overlap now does the work the shot index was pretending to do."""
        old = [self._m("m0", "FEMALE_BREAST_EXPOSED", 0, 100, 0, "black_box")]
        new = [self._m("x0", "FEMALE_BREAST_EXPOSED", 50000, 50100, 900)]
        _out, carried, dropped = segmap.carry_decisions(old, new)
        self.assertEqual((carried, dropped), (0, 1))

    def test_a_different_label_is_never_matched(self):
        old = [self._m("m0", "FEMALE_BREAST_EXPOSED", 0, 100, 0, "black_box")]
        new = [self._m("x0", "BUTTOCKS_EXPOSED", 0, 100, 0)]
        _out, carried, _d = segmap.carry_decisions(old, new)
        self.assertEqual(carried, 0)

    def test_the_same_shot_is_preferred_when_two_candidates_overlap(self):
        """Two subjects carrying one label in one region: either answer describes the same finding,
        and a stable order beats whichever happened to be first in the list."""
        old = [self._m("far", "FEMALE_BREAST_EXPOSED", 0, 200, 7, "blackout"),
               self._m("near", "FEMALE_BREAST_EXPOSED", 0, 200, 3, "black_box")]
        new = [self._m("x", "FEMALE_BREAST_EXPOSED", 0, 200, 3)]
        out, _c, _d = segmap.carry_decisions(old, new)
        self.assertEqual(out[0]["decision"], "black_box")


class CarryAssetsTests(unittest.TestCase):
    """Eight moments, eight representative frames written by Pass 1, and NOUGHT after a
    re-derivation — the pictures still on disk, only the mapping gone. A moment with no frame is a
    grey placeholder with a label on it, and cannot be reviewed at all."""

    def _m(self, mid, a, b, shot, rep=None):
        m = segmap.new_moment(mid, "nudity", "FEMALE_BREAST_COVERED", a, b, shot, severity=2)
        if rep:
            m["review_assets"] = {"representative": rep, "filmstrip": [rep]}
        return m

    def test_a_representative_frame_is_carried_onto_the_re_derived_moment(self):
        old = [self._m("m0", 0, 43794, 0, "/w/assets/m0000_rep.jpg")]
        new = [self._m("x0", 12163, 12363, 144)]
        out, carried, without = segmap.carry_assets(old, new)
        self.assertEqual((carried, without), (1, 0))
        self.assertEqual(out[0]["review_assets"]["representative"], "/w/assets/m0000_rep.jpg")

    def test_assets_are_carried_from_UNDECIDED_moments_too(self):
        """carry_decisions only looks at decided moments, because an undecided one has no decision
        worth keeping. Every moment has a frame."""
        old = [self._m("m0", 0, 400, 0, "/w/rep.jpg")]
        self.assertEqual(old[0].get("decision", "pending"), "pending")
        _out, carried, _w = segmap.carry_assets(old, [self._m("x0", 10, 390, 5)])
        self.assertEqual(carried, 1)

    def test_a_moment_that_already_has_a_frame_is_left_alone(self):
        old = [self._m("m0", 0, 400, 0, "/w/old.jpg")]
        new = [self._m("x0", 0, 400, 0, "/w/new.jpg")]
        out, carried, _w = segmap.carry_assets(old, new)
        self.assertEqual(carried, 0)
        self.assertEqual(out[0]["review_assets"]["representative"], "/w/new.jpg")

    def test_moments_that_came_through_blind_are_COUNTED(self):
        """So a caller can say how many cannot be reviewed, rather than the user discovering it."""
        out, carried, without = segmap.carry_assets([], [self._m("x0", 0, 100, 0)])
        self.assertEqual((carried, without), (0, 1))
        self.assertEqual(len(out), 1)

    def test_one_old_frame_is_not_handed_to_two_new_moments(self):
        old = [self._m("m0", 0, 400, 0, "/w/rep.jpg")]
        new = [self._m("a", 0, 200, 1), self._m("b", 200, 400, 2)]
        _out, carried, without = segmap.carry_assets(old, new)
        self.assertEqual((carried, without), (1, 1))


class CarryAdjudicationTests(unittest.TestCase):
    def test_the_audit_record_travels_with_the_decision_it_describes(self):
        """Found 2026-10-06: a re-derivation kept `decision_source: ai` and dropped the reason and
        confidence, so every regroup after a threshold change erased the only account of why."""
        old = segmap.new_moment("m0", "nudity", "FEMALE_BREAST_EXPOSED", 0, 100, 0, severity=4,
                                bucket="review")
        old.update(decision="black_box", decision_source="ai",
                   adjudication={"verdict": "black_box", "by": "ai", "reason": "bare, centre frame",
                                 "confidence": 0.9})
        new = segmap.new_moment("n0", "nudity", "FEMALE_BREAST_EXPOSED", 0, 100, 0, severity=4,
                                bucket="review")
        out, carried, dropped = segmap.carry_decisions([old], [new])
        self.assertEqual((carried, dropped), (1, 0))
        self.assertEqual(out[0]["decision_source"], "ai")
        self.assertEqual(out[0]["adjudication"]["reason"], "bare, centre frame")
