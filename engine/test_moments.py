"""Tests for moments.py — the grouping that decides how big Adam's review queue is."""
import unittest

import moments

SHOTS = [(0, 120), (120, 400), (400, 900)]
STRIDE = 12


def det(frame, label, conf, box):
    return (frame, label, conf, box)


class TestGeometry(unittest.TestCase):
    def test_iou_basics(self):
        a = (0.0, 0.0, 0.2, 0.2)
        self.assertEqual(moments.iou(a, a), 1.0)
        self.assertEqual(moments.iou(a, (0.5, 0.5, 0.2, 0.2)), 0.0)

    def test_iou_of_degenerate_boxes_does_not_divide_by_zero(self):
        self.assertEqual(moments.iou((0, 0, 0, 0), (0, 0, 0, 0)), 0.0)

    def test_padding_grows_the_box(self):
        x, y, w, h = moments.pad_box((0.4, 0.4, 0.1, 0.1), 0.35)
        self.assertLess(x, 0.4)
        self.assertGreater(w, 0.1)

    def test_padding_clamps_at_the_frame_edge(self):
        """A subject at the edge would otherwise get a negative origin, which drawbox silently
        treats as 0 — shifting the mask off the thing it covers."""
        x, y, w, h = moments.pad_box((0.0, 0.0, 0.1, 0.1), 0.5)
        self.assertGreaterEqual(x, 0.0)
        self.assertGreaterEqual(y, 0.0)
        self.assertLessEqual(x + w, 1.0)
        self.assertLessEqual(y + h, 1.0)

    def test_padding_is_generous_by_default(self):
        """user-dictated 30-40%: 640m on a letterboxed 2160p frame is a ~6x downscale and its boxes
        are coarse, so over-coverage is the correct bias."""
        self.assertGreaterEqual(moments.PAD_FRACTION, 0.30)
        self.assertLessEqual(moments.PAD_FRACTION, 0.40)

    def test_union_box_contains_its_inputs(self):
        u = moments.union_box([(0.1, 0.1, 0.1, 0.1), (0.5, 0.5, 0.1, 0.1)])
        self.assertEqual(u, (0.1, 0.1, 0.5, 0.5))

    def test_union_of_nothing_is_none(self):
        self.assertIsNone(moments.union_box([]))

    def test_tiny_boxes_are_rejected_as_noise(self):
        self.assertFalse(moments.big_enough((0.5, 0.5, 0.001, 0.001)))
        self.assertTrue(moments.big_enough((0.5, 0.5, 0.2, 0.2)))


class TestBucketing(unittest.TestCase):
    def test_only_high_severity_and_high_score_auto_accepts(self):
        self.assertEqual(moments.bucket_for(0.9, 5), "high_confidence")
        self.assertEqual(moments.bucket_for(0.9, 2), "review")
        self.assertEqual(moments.bucket_for(0.3, 5), "review")

    def test_a_weak_detection_lands_in_low_confidence(self):
        self.assertEqual(moments.bucket_for(0.18, 4), "low_confidence")

    def test_below_the_floor_is_not_offered_at_all(self):
        self.assertIsNone(moments.bucket_for(0.05, 5))


class TestGrouping(unittest.TestCase):
    def test_bridges_a_gap_where_the_detector_lost_confidence(self):
        """THE out-of-focus case. At 2 fps a body present all shot is only detectable in some
        frames; a track that broke on every gap would produce a card per fragment."""
        dets = [det(12, "FEMALE_BREAST_EXPOSED", 0.7, (0.2, 0.3, 0.12, 0.16)),
                det(48, "FEMALE_BREAST_EXPOSED", 0.6, (0.23, 0.31, 0.12, 0.16))]
        got = moments.group_detections(dets, SHOTS, STRIDE)
        self.assertEqual(len(got), 1, "the gap should not have split the track")

    def test_the_tolerance_boundary_is_exactly_where_the_constant_says(self):
        """MAX_MISSED_SAMPLES once read as "2 missed samples" while the arithmetic tolerated only 1.
        This pins the boundary so the name and the behaviour cannot drift apart again."""
        def n_moments(gap):
            dets = [det(12, "FEMALE_BREAST_EXPOSED", 0.7, (0.2, 0.3, 0.12, 0.16)),
                    det(12 + gap, "FEMALE_BREAST_EXPOSED", 0.6, (0.2, 0.3, 0.12, 0.16))]
            return len(moments.group_detections(dets, [(0, 400)], STRIDE, propagate_to_shot=False))
        tolerated = (moments.MAX_MISSED_SAMPLES + 1) * STRIDE
        self.assertEqual(n_moments(tolerated), 1, "at the tolerance the track must bridge")
        self.assertEqual(n_moments(tolerated + STRIDE), 2, "one sample past it, the track splits")

    def test_two_subjects_in_one_shot_are_two_moments(self):
        """A shot with two people must not collapse into one card, or one decision would silently
        cover a subject Adam never looked at."""
        dets = [det(12, "FEMALE_BREAST_EXPOSED", 0.7, (0.1, 0.3, 0.1, 0.15)),
                det(12, "FEMALE_BREAST_EXPOSED", 0.6, (0.7, 0.3, 0.1, 0.15))]
        got = moments.group_detections(dets, SHOTS, STRIDE)
        self.assertEqual(len(got), 2)

    def test_a_track_never_crosses_a_shot_boundary(self):
        """The invariant the whole segment design rests on."""
        dets = [det(108, "FEMALE_BREAST_EXPOSED", 0.7, (0.2, 0.3, 0.1, 0.15)),
                det(120, "FEMALE_BREAST_EXPOSED", 0.7, (0.2, 0.3, 0.1, 0.15))]
        got = moments.group_detections(dets, SHOTS, STRIDE, propagate_to_shot=False)
        self.assertEqual(len(got), 2)
        self.assertNotEqual(got[0]["shot_id"], got[1]["shot_id"])

    def test_anatomical_detections_never_become_moments(self):
        dets = [det(12, "FACE_FEMALE", 0.99, (0.2, 0.1, 0.1, 0.1)),
                det(12, "BELLY_COVERED", 0.95, (0.2, 0.4, 0.2, 0.2))]
        self.assertEqual(moments.group_detections(dets, SHOTS, STRIDE), [])

    def test_a_detection_below_its_class_floor_is_dropped(self):
        dets = [det(12, "FEMALE_BREAST_COVERED", 0.20, (0.2, 0.3, 0.1, 0.15))]
        self.assertEqual(moments.group_detections(dets, SHOTS, STRIDE), [])

    def test_shot_propagation_extends_the_moment_to_the_whole_shot(self):
        """user-dictated: the region is present all shot, only the confidence flickered."""
        dets = [det(24, "FEMALE_BREAST_EXPOSED", 0.7, (0.2, 0.3, 0.1, 0.15))]
        got = moments.group_detections(dets, SHOTS, STRIDE, propagate_to_shot=True)[0]
        self.assertEqual((got["start_frame"], got["end_frame"]), SHOTS[0])
        self.assertTrue(got["shot_extended"])

    def test_propagation_can_be_turned_off_and_then_bounds_follow_the_detections(self):
        dets = [det(24, "FEMALE_BREAST_EXPOSED", 0.7, (0.2, 0.3, 0.1, 0.15))]
        got = moments.group_detections(dets, SHOTS, STRIDE, propagate_to_shot=False)[0]
        self.assertEqual(got["start_frame"], 24)
        self.assertFalse(got["shot_extended"])

    def test_boxes_are_padded_and_unioned_across_the_track(self):
        dets = [det(12, "FEMALE_BREAST_EXPOSED", 0.7, (0.20, 0.30, 0.10, 0.10)),
                det(24, "FEMALE_BREAST_EXPOSED", 0.7, (0.26, 0.30, 0.10, 0.10))]
        box = moments.group_detections(dets, SHOTS, STRIDE)[0]["coarse_boxes"][0]
        self.assertLess(box[0], 0.20, "should be padded outward")
        self.assertGreater(box[2], 0.16, "should span both detections")

    def test_a_detection_outside_every_shot_is_dropped(self):
        dets = [det(5000, "FEMALE_BREAST_EXPOSED", 0.7, (0.2, 0.3, 0.1, 0.15))]
        self.assertEqual(moments.group_detections(dets, SHOTS, STRIDE), [])

    def test_empty_input(self):
        self.assertEqual(moments.group_detections([], SHOTS, STRIDE), [])
        self.assertEqual(moments.group_detections(None, SHOTS, STRIDE), [])


class TestMergeSameShot(unittest.TestCase):
    def test_collapses_several_labels_on_one_subject(self):
        """NudeNet fires BREAST and BELLY and ARMPITS on one person; three cards for one subject is
        how a review queue becomes unusable."""
        ms = [{"label": "FEMALE_BREAST_EXPOSED", "shot_id": 0, "severity": 4, "confidence": 0.8,
               "start_frame": 0, "end_frame": 120, "coarse_boxes": [(0.2, 0.2, 0.2, 0.3)], "frames": [12]},
              {"label": "BELLY_EXPOSED", "shot_id": 0, "severity": 1, "confidence": 0.7,
               "start_frame": 0, "end_frame": 120, "coarse_boxes": [(0.21, 0.22, 0.2, 0.3)], "frames": [12]}]
        got = moments.merge_same_shot_labels(ms)
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["label"], "FEMALE_BREAST_EXPOSED", "the severe label must host")
        self.assertIn("BELLY_EXPOSED", got[0]["also"])

    def test_keeps_distinct_subjects_apart(self):
        ms = [{"label": "FEMALE_BREAST_EXPOSED", "shot_id": 0, "severity": 4, "confidence": 0.8,
               "start_frame": 0, "end_frame": 120, "coarse_boxes": [(0.05, 0.2, 0.15, 0.3)], "frames": []},
              {"label": "FEMALE_BREAST_EXPOSED", "shot_id": 0, "severity": 4, "confidence": 0.7,
               "start_frame": 0, "end_frame": 120, "coarse_boxes": [(0.75, 0.2, 0.15, 0.3)], "frames": []}]
        self.assertEqual(len(moments.merge_same_shot_labels(ms)), 2)

    def test_does_not_merge_across_shots(self):
        ms = [{"label": "A", "shot_id": 0, "severity": 4, "confidence": 0.8, "start_frame": 0,
               "end_frame": 120, "coarse_boxes": [(0.2, 0.2, 0.2, 0.3)], "frames": []},
              {"label": "A", "shot_id": 1, "severity": 4, "confidence": 0.8, "start_frame": 120,
               "end_frame": 400, "coarse_boxes": [(0.2, 0.2, 0.2, 0.3)], "frames": []}]
        self.assertEqual(len(moments.merge_same_shot_labels(ms)), 2)



class ObservationTests(unittest.TestCase):
    """Per-track observations are what Pass 2 renders from, so their association is load-bearing."""

    SHOTS = [(0, 100), (100, 200)]

    def test_two_subjects_in_one_shot_keep_separate_observations(self):
        dets = []
        for f in (0, 12, 24):
            dets.append((f, "FEMALE_BREAST_COVERED", 0.8, (0.02, 0.5, 0.2, 0.25)))
            dets.append((f, "FEMALE_BREAST_COVERED", 0.7, (0.70, 0.5, 0.2, 0.25)))
        out = moments.group_detections(dets, self.SHOTS, 12, "G")
        self.assertEqual(len(out), 2, "two separated subjects must be two moments")
        for m in out:
            xs = [o[1] for o in m["observations"]]
            self.assertEqual(len(m["observations"]), 3)
            self.assertLess(max(xs) - min(xs), 0.1, "one track's boxes must not span both subjects")
        lefts = sorted(min(o[1] for o in m["observations"]) for m in out)
        self.assertLess(lefts[0], 0.1)
        self.assertGreater(lefts[1], 0.5)

    def test_observations_carry_the_frame_and_the_box(self):
        dets = [(0, "FEMALE_BREAST_COVERED", 0.8, (0.1, 0.2, 0.3, 0.4))]
        out = moments.group_detections(dets, self.SHOTS, 12, "G")
        self.assertEqual(out[0]["observations"], [[0, 0.1, 0.2, 0.3, 0.4]])

    def test_observations_are_the_raw_boxes_not_the_padded_union(self):
        # coarse_boxes is padded for display; observations must stay raw so tracks.build_track can
        # merge, smooth and pad in its own order. Padding twice is how a mask grows without reason.
        dets = [(0, "FEMALE_BREAST_COVERED", 0.8, (0.4, 0.4, 0.1, 0.1))]
        out = moments.group_detections(dets, self.SHOTS, 12, "G")
        self.assertEqual(out[0]["observations"][0][3], 0.1)
        self.assertGreater(out[0]["coarse_boxes"][0][2], 0.1)

    def test_merging_two_labels_concatenates_their_observations_in_frame_order(self):
        a = {"category": "nudity", "label": "FEMALE_BREAST_EXPOSED", "start_frame": 0,
             "end_frame": 100, "shot_id": 0, "severity": 4, "confidence": 0.9, "bucket": "review",
             "sources": ["nudenet"], "coarse_boxes": [(0.3, 0.3, 0.2, 0.2)], "frames": [24],
             "observations": [[24, 0.3, 0.3, 0.2, 0.2]], "suggested_decision": "black_box"}
        b = dict(a, label="BELLY_EXPOSED", severity=1, confidence=0.5, frames=[0],
                 observations=[[0, 0.31, 0.31, 0.2, 0.2]])
        out = moments.merge_same_shot_labels([a, b])
        self.assertEqual(len(out), 1)
        self.assertEqual([o[0] for o in out[0]["observations"]], [0, 24])
        self.assertEqual(out[0]["also"], ["BELLY_EXPOSED"])

    def test_a_merge_never_records_the_hosts_own_label_as_also(self):
        # "also FEMALE_BREAST_COVERED" on a FEMALE_BREAST_COVERED card told Adam nothing and read
        # as a bug in review (seen on a real map 2026-09-23).
        a = {"category": "nudity", "label": "FEMALE_BREAST_COVERED", "start_frame": 0,
             "end_frame": 100, "shot_id": 0, "severity": 2, "confidence": 0.9, "bucket": "review",
             "sources": ["nudenet"], "coarse_boxes": [(0.3, 0.3, 0.3, 0.3)], "frames": [24],
             "observations": [[24, 0.3, 0.3, 0.3, 0.3]], "suggested_decision": "black_box"}
        b = dict(a, confidence=0.6, frames=[36], observations=[[36, 0.31, 0.31, 0.3, 0.3]])
        out = moments.merge_same_shot_labels([a, b])
        self.assertEqual(out[0]["also"], [])



class BucketingTests(unittest.TestCase):
    """The hole that most directly defeated the tool: a severity-5 detection that never had to be
    decided, in a film that then shipped with it fully visible and every gate green."""

    def test_a_masked_label_below_025_goes_to_review_not_low_confidence(self):
        self.assertEqual(moments.bucket_for(0.20, 5, "FEMALE_GENITALIA_EXPOSED", "PG"), "review")
        self.assertEqual(moments.bucket_for(0.20, 4, "BUTTOCKS_EXPOSED", "PG"), "review")

    def test_a_label_the_tier_ignores_may_still_be_low_confidence(self):
        # FEET_EXPOSED is severity 1 and masked at no tier; a cheap card for it is pure noise.
        self.assertEqual(moments.bucket_for(0.20, 1, "FEET_EXPOSED", "PG"), "low_confidence")

    def test_the_tier_decides_what_counts_as_masked(self):
        # FEMALE_BREAST_COVERED is severity 2: masked at G, ignored at PG.
        self.assertEqual(moments.bucket_for(0.20, 2, "FEMALE_BREAST_COVERED", "G"), "review")
        self.assertEqual(moments.bucket_for(0.20, 2, "FEMALE_BREAST_COVERED", "PG"),
                         "low_confidence")

    def test_below_the_offer_floor_is_still_nothing(self):
        self.assertIsNone(moments.bucket_for(0.05, 5, "FEMALE_GENITALIA_EXPOSED", "PG"))

    def test_high_confidence_is_unchanged(self):
        self.assertEqual(moments.bucket_for(0.80, 4, "BUTTOCKS_EXPOSED", "PG"), "high_confidence")
        self.assertEqual(moments.bucket_for(0.80, 2, "FEMALE_BREAST_COVERED", "G"), "review")

    def test_grouping_passes_the_label_and_tier_through(self):
        dets = [(0, "FEMALE_GENITALIA_EXPOSED", 0.20, (0.4, 0.4, 0.1, 0.1))]
        out = moments.group_detections(dets, [(0, 100)], 12, "PG")
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["bucket"], "review")

    def test_a_merge_rebuckets_from_the_best_evidence(self):
        """The same hole from the other side: the host is chosen by severity, so a sev-4 host at
        0.245 swallowed a 0.85 review moment and the merged finding stayed filed as low_confidence."""
        host = {"category": "nudity", "label": "BUTTOCKS_EXPOSED", "start_frame": 0,
                "end_frame": 100, "shot_id": 0, "severity": 4, "confidence": 0.245,
                "bucket": "low_confidence", "sources": ["nudenet"],
                "coarse_boxes": [(0.3, 0.3, 0.3, 0.3)], "frames": [0],
                "observations": [[0, 0.3, 0.3, 0.3, 0.3]], "suggested_decision": "black_box"}
        other = dict(host, label="BELLY_EXPOSED", severity=1, confidence=0.85, frames=[12],
                     observations=[[12, 0.31, 0.31, 0.3, 0.3]])
        out = moments.merge_same_shot_labels([host, other], tier="PG")
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["confidence"], 0.85)
        self.assertEqual(out[0]["bucket"], "high_confidence")



class VetoTests(unittest.TestCase):
    """The veto's contract is deliberately weak, and these tests are mostly about what it must NOT
    be allowed to do."""

    def _m(self, mid, frames, label="FEMALE_BREAST_EXPOSED"):
        return {"id": mid, "category": "nudity", "label": label, "start_frame": 100,
                "end_frame": 200, "severity": 4, "confidence": 0.8, "bucket": "review",
                "frames": frames, "suggested_decision": "black_box"}

    def test_a_veto_never_removes_a_moment(self):
        """A veto trained on weak labels will be wrong sometimes. One that deletes detections turns
        its own errors into MISSES; one that changes a default turns them into a keystroke."""
        ms = [self._m("a", [100, 112, 124])]
        out = moments.apply_veto(ms, {100: 0.01, 112: 0.02, 124: 0.01})
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["bucket"], "review", "it must still gate")

    def test_a_vetoed_moment_opens_dismissed_and_says_why(self):
        ms = [self._m("a", [100, 112, 124])]
        moments.apply_veto(ms, {100: 0.05, 112: 0.10, 124: 0.02})
        self.assertEqual(ms[0]["suggested_decision"], "doesnt_count")
        self.assertIn("still yours to override", ms[0]["veto"]["verdict"])

    def test_a_confident_moment_keeps_its_suggestion(self):
        ms = [self._m("a", [100, 112])]
        moments.apply_veto(ms, {100: 0.9, 112: 0.8})
        self.assertEqual(ms[0]["suggested_decision"], "black_box")
        self.assertEqual(ms[0]["veto"]["verdict"], "looks real")

    def test_it_uses_the_MEDIAN_so_one_frame_cannot_decide(self):
        """One confident frame should not rescue a moment and one uncertain frame should not condemn
        it."""
        ms = [self._m("a", [1, 2, 3, 4, 5])]
        moments.apply_veto(ms, {1: 0.01, 2: 0.02, 3: 0.03, 4: 0.04, 5: 0.99})
        self.assertEqual(ms[0]["suggested_decision"], "doesnt_count")
        ms = [self._m("b", [1, 2, 3, 4, 5])]
        moments.apply_veto(ms, {1: 0.99, 2: 0.9, 3: 0.8, 4: 0.7, 5: 0.01})
        self.assertEqual(ms[0]["suggested_decision"], "black_box")

    def test_a_moment_with_no_scored_frames_is_untouched(self):
        ms = [self._m("a", [100, 112])]
        moments.apply_veto(ms, {9999: 0.01})
        self.assertNotIn("veto", ms[0])
        self.assertEqual(ms[0]["suggested_decision"], "black_box")

    def test_the_score_is_recorded_even_when_it_does_not_veto(self):
        """The card should be able to say what the probe thought, whichever way it went."""
        ms = [self._m("a", [100])]
        moments.apply_veto(ms, {100: 0.72})
        self.assertAlmostEqual(ms[0]["veto"]["score"], 0.72, places=4)
        self.assertEqual(ms[0]["veto"]["frames"], 1)


class LanguageSourcesTests(unittest.TestCase):
    """Heard, read, or both rides onto the moment (2026-10-07)."""

    def _w(self, text, s, e, **extra):
        w = {"text": text, "start_cs": float(s), "end_cs": float(e), "prob": 0.9}
        w.update(extra)
        return w

    def test_sources_and_the_cue_ride_onto_the_moment(self):
        m = moments.language_moments([(None, self._w("hell", 1000, 1040, sources=["subtitle"],
                                                     subtitle={"text": "Oh hell"}), "profanity", 1)],
                                     "24/1", [(0, 100000)])
        self.assertEqual(m[0]["sources"], ["subtitle"])
        self.assertEqual(m[0]["subtitle"]["text"], "Oh hell")

    def test_a_plain_heard_word_is_asr_only(self):
        m = moments.language_moments([(0, self._w("hell", 1000, 1040), "profanity", 1)], "24/1", [(0, 100000)])
        self.assertEqual(m[0]["sources"], ["asr"])

    def test_a_words_seconds_survive_the_round_trip_to_the_render(self):
        """Language frames stay on the AUDIO clock: pass2 turns them back into seconds as frame/rate,
        so a word's mute must come back where the word was (review 2026-10-07)."""
        import pass2
        m = moments.language_moments([(0, self._w("hell", 1000, 1040), "profanity", 1)], "24/1", [(0, 100000)])[0]
        lo, hi = pass2.mute_spans([dict(m, decision="mute")], "24/1")[0]
        self.assertTrue(lo <= 10.0 and hi >= 10.4, (lo, hi))

    def test_merging_keeps_every_source(self):
        rows = [(0, self._w("jesus", 1000, 1040), "deity", 2),
                (None, self._w("christ", 1030, 1070, sources=["subtitle"]), "deity", 2)]
        m = moments.language_moments(rows, "24/1", [(0, 100000)])
        self.assertEqual(len(m), 1)
        self.assertEqual(m[0]["sources"], ["asr", "subtitle"])

    def test_a_merged_card_that_is_partly_read_only_still_says_so(self):
        """Review 2026-10-07: the union of sources made a half-guessed card read "heard + subtitles"."""
        rows = [(0, self._w("jesus", 1000, 1040), "deity", 2),
                (None, self._w("christ", 1030, 1070, sources=["subtitle"], unheard=True,
                               subtitle={"text": "cue", "agreed": False}), "deity", 2)]
        m = moments.language_moments(rows, "24/1", [(0, 100000)])[0]
        self.assertEqual(m["unheard"], 1)
        self.assertFalse(m["subtitle"]["agreed"])

if __name__ == "__main__":
    unittest.main()


class ReadAnotherWayTests(unittest.TestCase):
    """A word of the subtitles' table (subtitles.flagged_with_sources, "unsaid") has a card of its own."""

    def _row(self, text, s, e, cat, sev, **more):
        return (None, dict({"text": text, "start_cs": float(s), "end_cs": float(e), "prob": 0.9}, **more), cat, sev)

    def test_it_is_never_one_card_with_a_word_beside_it(self):
        """The other word may be kept, and what is on the list decides a card."""
        rows = [self._row("damn", 1000, 1040, "profanity", 1), self._row("naked", 1020, 1070, "sexual", 2, unsaid=True),
                self._row("hell", 1035, 1080, "profanity", 1)]
        got = moments.language_moments(rows, "24/1", [(0, 100000)])
        self.assertEqual([(m["text"], m["severity"], bool(m.get("unsaid"))) for m in got], [("damn hell", 1, False), ("naked", 2, True)])
        self.assertEqual([m["start_frame"] for m in got], sorted(m["start_frame"] for m in got))

    def test_the_map_keeps_what_it_is(self):
        """An entry joined later (remark.py) and the subtitles both ask."""
        import segmap
        (m,) = moments.language_moments([self._row("naked", 1020, 1070, "sexual", 2, unsaid=True)], "24/1", [(0, 100000)])
        self.assertIs(segmap.shape_moment("m1", m).get("unsaid"), True)

    def test_the_level_decides_it_by_how_strong_it_is(self):
        import lexicon
        import plan
        for tier, want in (("G", "mute"), ("PG", "mute"), ("PG-13", "doesnt_count")):
            got = moments.language_moments([self._row("naked", 1020, 1070, "sexual", 2, unsaid=True)], "24/1", [(0, 100000)])
            plan.decide(got, [], {"groups": {}, "tags": {}}, lexicon.load(None)[0], tier)
            self.assertEqual(got[0]["decision"], want, tier)


class OverlappingLanguageTests(unittest.TestCase):
    """Two cards for one spoken phrase, each separately approvable, with the film disagreeing with
    whichever way the reviewer split them. Measured on the test film: `jesus` ran to frame 74 while
    `christ` began at frame 68."""

    def _m(self, label, a, b, sev=2, conf=1.0, text=""):
        return {"category": "language", "label": label, "start_frame": a, "end_frame": b,
                "severity": sev, "confidence": conf, "text": text, "bucket": "review"}

    def test_overlapping_spans_become_one_moment(self):
        got = moments.merge_overlapping_language(
            [self._m("deity", 55, 74, 2, 1.0, "jesus"),
             self._m("deity", 68, 92, 2, 0.9, "christ")])
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["text"], "jesus christ")
        self.assertEqual((got[0]["start_frame"], got[0]["end_frame"]), (55, 92))

    def test_a_gap_holding_unflagged_speech_is_NOT_merged(self):
        """Widening a mute across a gap silences dialogue nobody asked to lose — the same failure
        that cost 16.7 seconds when a mute was written onto a nudity moment. Overlap is the case
        where the samples were already going."""
        got = moments.merge_overlapping_language(
            [self._m("profanity", 100, 120, 4, 1.0, "fuck"),
             self._m("profanity", 140, 160, 2, 1.0, "bastard")])
        self.assertEqual(len(got), 2)

    def test_touching_but_not_overlapping_spans_stay_separate(self):
        """end_frame is exclusive, so a span starting exactly where another ends shares no frame."""
        got = moments.merge_overlapping_language(
            [self._m("crude", 10, 20), self._m("crude", 20, 30)])
        self.assertEqual(len(got), 2)

    def test_the_merged_moment_takes_the_WORST_severity_and_its_category(self):
        """A tier that mutes the worst word in a phrase must not be talked out of it by a milder
        neighbour."""
        got = moments.merge_overlapping_language(
            [self._m("crude", 100, 130, 2, 1.0, "ass"),
             self._m("profanity", 120, 150, 4, 1.0, "fucking")])
        self.assertEqual(got[0]["severity"], 4)
        self.assertEqual(got[0]["label"], "profanity")

    def test_the_merged_moment_takes_the_LOWEST_confidence(self):
        """A phrase is only as well transcribed as its shakiest word."""
        got = moments.merge_overlapping_language(
            [self._m("deity", 55, 74, 2, 0.99, "jesus"),
             self._m("deity", 68, 92, 2, 0.41, "christ")])
        self.assertAlmostEqual(got[0]["confidence"], 0.41)

    def test_a_run_of_three_overlapping_words_becomes_one(self):
        got = moments.merge_overlapping_language(
            [self._m("profanity", 0, 30, 4, 1.0, "you"),
             self._m("profanity", 25, 55, 2, 1.0, "fucking"),
             self._m("profanity", 50, 80, 3, 1.0, "bastard")])
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["text"], "you fucking bastard")
        self.assertEqual(got[0]["merged"], 3)

    def test_no_overlaps_survive(self):
        import random
        rnd = random.Random(7)
        ms = []
        for _ in range(60):
            a = rnd.randrange(0, 900)
            ms.append(self._m("crude", a, a + rnd.randrange(1, 40)))
        got = moments.merge_overlapping_language(ms)
        for x, y in zip(got, got[1:]):
            self.assertGreaterEqual(y["start_frame"], x["end_frame"])

    def test_input_order_does_not_matter(self):
        rows = [self._m("deity", 68, 92, 2, 1.0, "christ"),
                self._m("deity", 55, 74, 2, 1.0, "jesus")]
        self.assertEqual(moments.merge_overlapping_language(rows)[0]["text"], "jesus christ")

    def test_an_empty_input_is_an_empty_list(self):
        self.assertEqual(moments.merge_overlapping_language([]), [])
        self.assertEqual(moments.merge_overlapping_language(None), [])

    def test_the_caller_s_moments_are_not_mutated(self):
        """language_moments builds these fresh, but a caller re-deriving from a stored map would
        otherwise find its input quietly rewritten."""
        rows = [self._m("deity", 55, 74, 2, 1.0, "jesus"), self._m("deity", 68, 92, 2, 1.0, "christ")]
        moments.merge_overlapping_language(rows)
        self.assertEqual(rows[0]["end_frame"], 74)
        self.assertEqual(rows[0]["text"], "jesus")


class ReverentLanguageMomentTests(unittest.TestCase):
    """A reverent deity term becomes a card that opens saying it does not count, instead of one
    proposing to silence a prayer."""

    def _words(self, s):
        return [{"text": w, "start_cs": i * 100, "end_cs": i * 100 + 40}
                for i, w in enumerate(s.split())]

    def _moments(self, s, tier="PG"):
        import lexicon
        from fractions import Fraction
        lx, _ = lexicon.load()
        return moments.language_moments(lx.flagged(self._words(s), tier),
                                        Fraction(24000, 1001), [(0, 100000)])

    def test_a_reverent_term_opens_as_doesnt_count(self):
        ms = self._moments("god bless you and keep you")
        self.assertEqual(ms[0]["suggested_decision"], "doesnt_count")
        self.assertTrue(ms[0]["reverent"])

    def test_an_exclamatory_term_still_opens_as_mute(self):
        ms = self._moments("oh my god that hurt")
        self.assertEqual(ms[0]["suggested_decision"], "mute")
        self.assertIsNone(ms[0]["reverent"])

    def test_a_prayer_does_not_take_the_swear_word_beside_it_along(self):
        """Two cards that touch are one, and the first one's verdict was kept: the prayer's, which
        is heard in the film, swear word and all."""
        for line in ("bless god fucking everyone", "fucking god bless"):
            ws = [{"text": w, "start_cs": i * 30, "end_cs": i * 30 + 30}
                  for i, w in enumerate(line.split())]
            import lexicon
            from fractions import Fraction
            lx, _ = lexicon.load()
            ms = moments.language_moments(lx.flagged(ws, "PG"), Fraction(24000, 1001), [(0, 100000)])
            touching = [m for m in ms if "fucking" in m["text"]]
            self.assertEqual([m["suggested_decision"] for m in touching], ["mute"], line)
            self.assertIsNone(touching[0]["reverent"], line)

    def test_two_prayers_that_touch_are_still_one(self):
        ws = [{"text": w, "start_cs": i * 10, "end_cs": i * 10 + 30}
              for i, w in enumerate("bless god bless jesus".split())]
        import lexicon
        from fractions import Fraction
        lx, _ = lexicon.load()
        ms = moments.language_moments(lx.flagged(ws, "PG"), Fraction(24000, 1001), [(0, 100000)])
        self.assertEqual([(m["reverent"], m["suggested_decision"]) for m in ms],
                         [(True, "doesnt_count")])

    def test_it_is_left_PENDING_rather_than_pre_decided(self):
        """The tier table is Adam's policy; reading a phrase as reverent is an inference about his
        intent. Those are not the same authority, so this one waits for him."""
        ms = self._moments("god bless you")
        self.assertEqual(ms[0].get("decision", "pending"), "pending")

    def test_a_four_tuple_from_an_older_lexicon_still_works(self):
        """Unpacked tolerantly so a lexicon that predates the context rule does not crash pass1."""
        from fractions import Fraction
        w = self._words("damn")[0]
        got = moments.language_moments([(0, w, "profanity", 1)], Fraction(24000, 1001), [(0, 1000)])
        self.assertEqual(got[0]["suggested_decision"], "mute")
