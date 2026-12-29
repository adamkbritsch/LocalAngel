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
        old = [mom("m1", a=100, b=200, decision="blackout")]
        new = [mom("m1", a=90, b=240)]
        out, carried, dropped = segmap.carry_decisions(old, new)
        self.assertEqual(out[0]["decision"], "blackout")
        self.assertEqual((carried, dropped), (1, 0))

    def test_identity_ignores_frame_bounds_but_respects_label_and_shot(self):
        """A different label in the same shot is a DIFFERENT finding and must not inherit."""
        old = [mom("m1", label="FEMALE_BREAST_EXPOSED", decision="blackout")]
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
        old = [mom("m1", a=100, b=200, decision="blackout+mute")]
        new = [mom("m2", a=195, b=400)]
        out, carried, _ = segmap.carry_decisions(old, new, min_overlap=0.5)
        self.assertEqual(out[0]["decision"], "pending")
        self.assertEqual(carried, 0)

    def test_reports_how_many_decisions_were_lost(self):
        """The number Adam cares about: how much of his review a config change just cost. A silent
        zero would let a tweak quietly discard an evening of work."""
        old = [mom("a", a=100, b=200, decision="blackout"),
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
        old = [mom("a", a=100, b=300, decision="blackout")]
        new = [mom("x", a=100, b=200), mom("y", a=200, b=300)]
        out, carried, _ = segmap.carry_decisions(old, new)
        self.assertEqual(carried, 1)
        self.assertEqual(sum(1 for m in out if m["decision"] == "blackout"), 1)

    def test_does_not_mutate_the_inputs(self):
        old = [mom("a", decision="blackout")]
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
        m["moments"] = [mom("a", bucket="review", decision="blackout"),
                        mom("b", bucket="high_confidence", decision="doesnt_count")]
        self.assertTrue(segmap.ready_for_pass2(m)[0])

    def test_a_film_whose_transcript_was_never_read_is_not_ready(self):
        """User-dictated 2026-10-06: the reviewer "goes through the entire transcript and checks for
        innuendos". Every moment can be decided while nobody has read the dialogue at all."""
        m = segmap.new_map("f", "s.mkv", 1.0, "24/1", 1920, 1080)
        m["moments"] = [mom("a", bucket="review", decision="blackout")]
        m["needs_transcript_review"] = True
        ok, why = segmap.ready_for_pass2(m)
        self.assertFalse(ok)
        self.assertIn("transcript", why)
        m["transcript_review"] = {"by": "me", "at": 1.0}
        self.assertTrue(segmap.ready_for_pass2(m)[0])

    def test_undecided_moments_are_reported_before_the_transcript(self):
        m = segmap.new_map("f", "s.mkv", 1.0, "24/1", 1920, 1080)
        m["moments"] = [mom("a", bucket="review")]
        m["needs_transcript_review"] = True
        self.assertIn("undecided", segmap.ready_for_pass2(m)[1])

    def test_a_map_from_before_the_rule_is_not_held_by_it(self):
        m = segmap.new_map("f", "s.mkv", 1.0, "24/1", 1920, 1080)
        m["moments"] = [mom("a", bucket="review", decision="blackout")]
        self.assertTrue(segmap.ready_for_pass2(m)[0])

    def test_counts_by_bucket(self):
        m = segmap.new_map("f", "s.mkv", 1.0, "24/1", 1920, 1080)
        m["moments"] = [mom("a", bucket="review", decision="blackout"),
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
    def test_language_takes_mutes_not_a_black_screen(self):
        self.assertTrue(segmap.decision_fits("language", "mute"))
        self.assertTrue(segmap.decision_fits("language", "bleep"))
        self.assertFalse(segmap.decision_fits("language", "blackout"))

    def test_a_picture_moment_is_blacked_out_with_or_without_its_sound_and_nothing_else(self):
        """User-dictated 2026-12-27: "it should just be muted fully and blacked out, or just
        blacked out". No tracked box, nothing cut out, and no `skip` (which rendered nothing)."""
        for cat in ("nudity", "violence", "sexual"):
            self.assertEqual(segmap.DECISIONS_FOR_CATEGORY[cat],
                             ("blackout", "blackout+mute", "doesnt_count"))
            for gone in ("black_box", "cut+mask", "cut", "skip", "mute", "bleep"):
                self.assertFalse(segmap.decision_fits(cat, gone), gone)

    def test_nothing_under_a_word_heading_is_a_picture_moment(self):
        """User-dictated 2026-12-28: "the picture should never black out when the only trigger
        is a swear word". The category a word heading's tag blacked the screen under for one
        day has no treatment of its own any more."""
        self.assertNotIn(segmap.ONSCREEN, segmap.DECISIONS_FOR_CATEGORY)
        for cat, allowed in segmap.DECISIONS_FOR_CATEGORY.items():
            if any(d.startswith("blackout") for d in allowed):
                self.assertIn(cat, ("nudity", "violence", "sexual", "seen"))

    def test_a_word_that_is_written_in_the_picture_is_black_and_keeps_its_sound(self):
        """Decided 2026-12-29, and the one exception to the rule above: nobody says such a word, so a mute
        took it away from nobody. It is seen, and a written word makes no sound."""
        self.assertIn("seen", segmap.CATEGORIES)
        self.assertEqual(segmap.DECISIONS_FOR_CATEGORY["seen"], ("blackout", "box", "doesnt_count"))

    def test_only_a_word_that_is_seen_may_have_a_box_and_only_with_a_place_on_every_frame(self):
        """Decided 2026-12-29: a black box that goes with the word, where that can be done. It has a decision of its own, so
        whatever looks for black screens leaves it alone. One frame without a place would show the word."""
        for cat in ("nudity", "violence", "sexual", "language"):
            self.assertFalse(segmap.decision_fits(cat, "box"), cat)
        box = [[10, 20, 30, 40]]
        for boxes, right in (([box] * 5, True), ([box] * 4, False), ([box] * 6, False), ([box] * 4 + [[]], False), (None, False),
                             ([box] * 4 + [[[10, 20, 30]]], False), ([box] * 4 + [[[30, 20, 10, 40]]], False),
                             ([box * 2] * 5, True), ("boxes", False)):
            m = {"id": "a", "category": "seen", "bucket": "review", "decision": "box", "start_frame": 7, "end_frame": 12, "boxes": boxes}
            ok, why = segmap.ready_for_pass2({"tier": "G", "moments": [m]})
            self.assertEqual(ok, right, (boxes, why))
            self.assertEqual(segmap.boxes_of(m), [[tuple(b) for b in some] for some in boxes] if right else None)
        self.assertIsNone(segmap.boxes_of(dict(m, decision="blackout", boxes=[box] * 5)), "its screen is black: nothing to paint")

    def test_a_box_that_lies_off_the_picture_is_refused_before_anything_is_made(self):
        """Nothing would be painted for it. A map that does not say how big its picture is is held to nothing here."""
        def ready(*box, **media):
            m = {"id": "a", "category": "seen", "bucket": "review", "decision": "box", "start_frame": 7, "end_frame": 8,
                 "boxes": [[[10, 20, 30, 40], list(box)]]}
            return segmap.ready_for_pass2({"tier": "G", "moments": [m], "media": media})[0]
        film = {"width": 1920, "height": 1080}
        self.assertTrue(ready(1900, 1000, 2000, 1100, **film), "over the edge is on it")
        self.assertFalse(ready(1920, 100, 2000, 200, **film))
        self.assertFalse(ready(-50, 100, 0, 200, **film))
        self.assertTrue(ready(1920, 100, 2000, 200))

    def test_the_boxes_come_through_the_making_of_a_card(self):
        raw = {"category": "seen", "label": "x", "start_frame": 7, "end_frame": 9, "boxes": [[[0, 0, 2, 2]]] * 2,
               "suggested_decision": "box"}
        got = segmap.shape_moment("m0001", raw)
        self.assertEqual((got["boxes"], got["suggested_decision"], got["decision"]), (raw["boxes"], "box", "pending"))

    def test_a_map_made_that_day_loses_the_black_screen_and_keeps_the_silence(self):
        """Drive's map of 2026-12-27 holds one: the garage line, black with the sound off for
        14 s. Read today the picture stays and the sound is still off for that stretch, on
        every speaker (what that map decided for the sound, and the cautious side: the map
        cannot say whether the word was ever pinned on its own)."""
        sm = {"moments": [
            {"id": "m0015", "category": "onscreen", "label": "Profanity", "decision": "blackout+mute",
             "suggested_decision": "blackout+mute", "start_frame": 45248, "end_frame": 45585,
             "vidangel": {"tags": [2506288], "confirmed": True, "slot": True}},
            {"id": "m0090", "category": "onscreen", "label": "Profanity", "decision": "doesnt_count",
             "suggested_decision": "blackout+mute", "start_frame": 100, "end_frame": 200},
            {"id": "m0091", "category": "onscreen", "label": "Blasphemy", "decision": "pending",
             "start_frame": 300, "end_frame": 400},
            {"id": "m0034", "category": "violence", "decision": "blackout", "start_frame": 77616,
             "end_frame": 77809}]}
        self.assertGreaterEqual(segmap.modernise(sm), 3)
        was, kept, undecided, scene = sm["moments"]
        self.assertEqual((was["category"], was["decision"], was["suggested_decision"]),
                         ("language", "mute", "mute"))
        self.assertTrue(was["vidangel"]["sound_only"])
        self.assertEqual(was["vidangel"]["tags"], [2506288])
        self.assertEqual((kept["category"], kept["decision"]), ("language", "doesnt_count"))
        self.assertEqual((undecided["category"], undecided["decision"]), ("language", "pending"))
        self.assertTrue(undecided["vidangel"]["sound_only"])
        self.assertEqual((scene["category"], scene["decision"]), ("violence", "blackout"))
        for m in sm["moments"]:
            self.assertTrue(m["decision"] == "pending"
                            or segmap.decision_fits(m["category"], m["decision"]), m["id"])
        self.assertEqual(segmap.modernise(sm), 0)

    def test_a_word_is_muted_never_cut_out(self):
        for gone in ("cut", "skip", "blackout", "blackout+mute"):
            self.assertFalse(segmap.decision_fits("language", gone), gone)

    def test_doesnt_count_fits_everything(self):
        for cat in ("language", "nudity", "violence", "sexual"):
            self.assertTrue(segmap.decision_fits(cat, "doesnt_count"))

    def test_a_map_decided_before_the_rule_keeps_its_intent(self):
        """A box becomes the whole screen; whatever REMOVED a moment becomes the black screen with
        the sound off; a word that was cut out is muted. The thing is still hidden, and the gate
        does not refuse last week's review for carrying a word that no longer exists."""
        sm = {"moments": [{"category": "nudity", "decision": "black_box",
                           "suggested_decision": "black_box"},
                          {"category": "violence", "decision": "cut+mask"},
                          {"category": "nudity", "decision": "skip"},
                          {"category": "nudity", "decision": "cut"},
                          {"category": "language", "decision": "cut"},
                          {"category": "language", "decision": "mute"},
                          {"category": "nudity", "decision": "pending"}, "junk"]}
        self.assertEqual(segmap.modernise(sm), 6)
        self.assertEqual([m["decision"] for m in sm["moments"][:7]],
                         ["blackout", "blackout+mute", "blackout+mute", "blackout+mute", "mute",
                          "mute", "pending"])
        self.assertEqual(sm["moments"][0]["suggested_decision"], "blackout")
        self.assertEqual(segmap.modernise(sm), 0)
        self.assertEqual(segmap.modernise(None), 0)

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

    def _m(self, mid, label, a, b, shot, decision=None):
        m = segmap.new_moment(mid, "nudity", label, a, b, shot, severity=4)
        if decision:
            m["decision"], m["decision_source"] = decision, "me"
        return m

    def test_a_decision_survives_a_shot_renumbering(self):
        old = [self._m("m0", "FEMALE_BREAST_EXPOSED", 12163, 12363, 0, "blackout")]
        new = [self._m("x0", "FEMALE_BREAST_EXPOSED", 12163, 12363, 144)]
        out, carried, dropped = segmap.carry_decisions(old, new)
        self.assertEqual((carried, dropped), (1, 0))
        self.assertEqual(out[0]["decision"], "blackout")

    def test_a_moment_that_moved_elsewhere_entirely_is_NOT_matched(self):
        """Overlap now does the work the shot index was pretending to do."""
        old = [self._m("m0", "FEMALE_BREAST_EXPOSED", 0, 100, 0, "blackout")]
        new = [self._m("x0", "FEMALE_BREAST_EXPOSED", 50000, 50100, 900)]
        _out, carried, dropped = segmap.carry_decisions(old, new)
        self.assertEqual((carried, dropped), (0, 1))

    def test_a_different_label_is_never_matched(self):
        old = [self._m("m0", "FEMALE_BREAST_EXPOSED", 0, 100, 0, "blackout")]
        new = [self._m("x0", "BUTTOCKS_EXPOSED", 0, 100, 0)]
        _out, carried, _d = segmap.carry_decisions(old, new)
        self.assertEqual(carried, 0)

    def test_the_same_shot_is_preferred_when_two_candidates_overlap(self):
        """Two subjects carrying one label in one region: either answer describes the same finding,
        and a stable order beats whichever happened to be first in the list."""
        old = [self._m("far", "FEMALE_BREAST_EXPOSED", 0, 200, 7, "blackout"),
               self._m("near", "FEMALE_BREAST_EXPOSED", 0, 200, 3, "blackout")]
        new = [self._m("x", "FEMALE_BREAST_EXPOSED", 0, 200, 3)]
        out, _c, _d = segmap.carry_decisions(old, new)
        self.assertEqual(out[0]["decision"], "blackout")
