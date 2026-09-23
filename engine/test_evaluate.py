"""The metrics. Each test names the wrong number the code would produce without it."""

import unittest

import evaluate
import truth as truth_mod


def _region(rid, a, b, label="FEMALE_BREAST_EXPOSED", boxes=None, prov="hand", cat="nudity"):
    return truth_mod.new_region(rid, cat, a, b, label, boxes, prov)


def _moment(mid, a, b, label="FEMALE_BREAST_EXPOSED", obs=None, cat="nudity",
            bucket="review"):
    return {"id": mid, "category": cat, "label": label, "start_frame": a, "end_frame": b,
            "bucket": bucket, "observations": obs or [], "severity": 4}


def _truth(regions, examined):
    t = truth_mod.new_truth("f", "a.mkv", "24000/1001", 100000)
    for lo, hi in examined:
        truth_mod.add_examined(t, lo, hi)
    t["regions"] = regions
    return t


class OverlapTests(unittest.TestCase):
    def test_overlap_is_a_fraction_of_the_SHORTER_span(self):
        """Shot propagation stretches a moment to its whole shot. Dividing by the union would call a
        2,000-frame moment containing a 40-frame truth region a 2% match — a miss on correct
        behaviour."""
        self.assertAlmostEqual(evaluate.spans_overlap_fraction(0, 2000, 500, 540), 1.0, places=6)

    def test_no_overlap_is_zero(self):
        self.assertEqual(evaluate.spans_overlap_fraction(0, 100, 100, 200), 0.0)

    def test_a_zero_length_span_does_not_divide_by_zero(self):
        self.assertEqual(evaluate.spans_overlap_fraction(0, 100, 50, 50), 0.0)


class BoxAgreementTests(unittest.TestCase):
    def test_two_subjects_in_one_shot_do_not_match_each_other(self):
        """The distinction that cost a full-width mask before it was enforced anywhere."""
        left = _region("r", 500, 600, boxes=[[520, 0.02, 0.5, 0.2, 0.2]])
        right = _moment("m", 500, 600, obs=[[520, 0.75, 0.5, 0.2, 0.2]])
        self.assertFalse(evaluate.boxes_touch(left, right))

    def test_the_same_subject_matches(self):
        r = _region("r", 500, 600, boxes=[[520, 0.30, 0.5, 0.2, 0.2]])
        m = _moment("m", 500, 600, obs=[[520, 0.32, 0.5, 0.2, 0.2]])
        self.assertTrue(evaluate.boxes_touch(r, m))

    def test_an_unlocalised_region_cannot_disagree_about_position(self):
        r = _region("r", 500, 600, boxes=[])
        m = _moment("m", 500, 600, obs=[[520, 0.75, 0.5, 0.2, 0.2]])
        self.assertTrue(evaluate.boxes_touch(r, m))

    def test_boxes_on_frames_they_do_not_share_are_ignored(self):
        r = _region("r", 500, 600, boxes=[[520, 0.3, 0.5, 0.2, 0.2]])
        m = _moment("m", 700, 800, obs=[[720, 0.3, 0.5, 0.2, 0.2]])
        self.assertFalse(evaluate.boxes_touch(r, m))


class MatchTests(unittest.TestCase):
    def test_one_region_matches_at_most_one_moment(self):
        r = [_region("r", 500, 600)]
        m = [_moment("m1", 500, 600), _moment("m2", 505, 595)]
        matched, missed, spurious = evaluate.match(r, m)
        self.assertEqual(len(matched), 1)
        self.assertEqual(len(spurious), 1)
        self.assertEqual(missed, [])

    def test_categories_must_agree(self):
        r = [_region("r", 500, 600, cat="nudity")]
        m = [_moment("m", 500, 600, cat="violence")]
        matched, missed, _s = evaluate.match(r, m)
        self.assertEqual(matched, [])
        self.assertEqual(len(missed), 1)

    def test_the_best_overlap_wins(self):
        r = [_region("r", 500, 600)]
        m = [_moment("weak", 590, 700), _moment("strong", 500, 600)]
        matched, _mi, _s = evaluate.match(r, m)
        self.assertEqual(matched[0][1]["id"], "strong")


class TierConsistencyTests(unittest.TestCase):
    """The first run of this harness filtered the DETECTIONS by tier and not the TRUTH, so a PG score
    compared zero in-scope moments against four out-of-scope regions and reported 0% recall on a film
    where nothing had been missed."""

    def test_a_tier_filters_both_sides_or_neither(self):
        # FEMALE_BREAST_COVERED is severity 2: masked at G, ignored at PG.
        region = _region("r", 500, 600, label="FEMALE_BREAST_COVERED")
        moment = _moment("m", 500, 600, label="FEMALE_BREAST_COVERED")
        self.assertTrue(evaluate.in_tier(region, "G"))
        self.assertTrue(evaluate.in_tier(moment, "G"))
        self.assertFalse(evaluate.in_tier(region, "PG"))
        self.assertFalse(evaluate.in_tier(moment, "PG"))

    def test_a_pg_score_of_an_out_of_scope_film_is_empty_not_zero_recall(self):
        t = _truth([_region("r", 500, 600, label="FEMALE_BREAST_COVERED", prov="hand")],
                   [(0, 100000)])
        sm = {"moments": [_moment("m", 500, 600, label="FEMALE_BREAST_COVERED")]}
        pg = evaluate.score_pass1(t, sm, tier="PG")
        self.assertEqual(pg["regions_scored"], 0)
        self.assertEqual(pg["moments_scored"], 0)
        g = evaluate.score_pass1(t, sm, tier="G")
        self.assertEqual(g["per_category"]["nudity"]["recall"], 100.0)

    def test_language_is_never_tier_filtered_by_a_visual_label(self):
        m = _moment("m", 10, 20, label="profanity", cat="language")
        self.assertTrue(evaluate.in_tier(m, "PG-13"))


class ExaminedScopeTests(unittest.TestCase):
    def test_nothing_outside_the_examined_span_is_scored(self):
        """Without this, every untagged frame of a 165,000-frame film invents a miss or a false
        positive, and the report reads like a measurement."""
        t = _truth([_region("inside", 500, 600), _region("outside", 50000, 50100)],
                   [(0, 1000)])
        sm = {"moments": [_moment("m", 500, 600)]}
        s = evaluate.score_pass1(t, sm)
        self.assertEqual(s["regions_scored"], 1)
        self.assertEqual(s["per_category"]["nudity"]["recall"], 100.0)

    def test_a_detection_outside_the_examined_span_is_not_a_false_positive(self):
        t = _truth([_region("r", 500, 600)], [(0, 1000)])
        sm = {"moments": [_moment("hit", 500, 600), _moment("unjudgeable", 50000, 50100)]}
        s = evaluate.score_pass1(t, sm)
        self.assertEqual(s["per_category"]["nudity"]["spurious"], 0)
        self.assertEqual(s["per_category"]["nudity"]["precision"], 100.0)


class GatingTests(unittest.TestCase):
    def test_low_confidence_moments_do_not_count_as_found(self):
        """They are collapsed in review, so a detection filed there was never really offered.
        Counting it would score the tool on what it computed rather than on what it showed."""
        t = _truth([_region("r", 500, 600)], [(0, 1000)])
        sm = {"moments": [_moment("m", 500, 600, bucket="low_confidence")]}
        s = evaluate.score_pass1(t, sm)
        self.assertEqual(s["per_category"]["nudity"]["found"], 0)
        self.assertEqual(s["per_category"]["nudity"]["recall"], 0.0)


class ProvenanceTests(unittest.TestCase):
    def test_hand_recall_is_reported_separately(self):
        """Recall against review-derived truth is an upper bound: it can only contain what the
        detector already surfaced. Averaging the two hides exactly the number worth knowing."""
        t = _truth([_region("imported", 500, 600, prov="review"),
                    _region("handmade", 900, 1000, prov="hand")], [(0, 2000)])
        sm = {"moments": [_moment("m", 500, 600)]}
        s = evaluate.score_pass1(t, sm)
        b = s["per_category"]["nudity"]
        self.assertEqual(b["recall"], 50.0)
        self.assertEqual(b["hand_recall"], 0.0)
        self.assertEqual(s["provenance"], {"review": 1, "hand": 1})


class Pass2Tests(unittest.TestCase):
    def _track(self, a, b, box=(0.3, 0.3, 0.2, 0.2), blackout=False):
        return {"id": "t", "start_frame": a, "end_frame": b,
                "keyframes": [{"frame": a, "x": box[0], "y": box[1], "w": box[2], "h": box[3]}],
                "escalated_to_blackout": blackout}

    def test_a_box_that_exactly_covers_the_region_is_100_percent(self):
        r = _region("r", 100, 200, boxes=[[100, 0.3, 0.3, 0.2, 0.2]])
        c = evaluate.coverage(r, [self._track(100, 200)])
        self.assertAlmostEqual(100.0 * c["covered"] / c["total"], 100.0, places=4)

    def test_a_blackout_fully_covers_a_localised_region(self):
        r = _region("r", 100, 200, boxes=[[100, 0.3, 0.3, 0.2, 0.2]])
        c = evaluate.coverage(r, [self._track(100, 200, blackout=True)])
        self.assertAlmostEqual(100.0 * c["covered"] / c["total"], 100.0, places=4)

    def test_an_unlocalised_region_is_measured_in_frames_not_area(self):
        """Present-but-unlocalised is the case blackout exists for; measuring it by area would score
        the correct answer as zero."""
        r = _region("r", 100, 200, boxes=[])
        c = evaluate.coverage(r, [self._track(100, 200, blackout=True)])
        self.assertFalse(c["localised"])
        self.assertEqual(c["total"], 0.0)
        self.assertEqual(c["frames_covered"], c["frames_total"])

    def test_no_mask_at_all_is_zero_coverage(self):
        r = _region("r", 100, 200, boxes=[[100, 0.3, 0.3, 0.2, 0.2]])
        c = evaluate.coverage(r, [])
        self.assertEqual(c["covered"], 0.0)
        self.assertEqual(c["frames_covered"], 0)

    def test_boundary_error_sign_distinguishes_late_from_early(self):
        r = _region("r", 100, 200)
        # mask starts 5 frames LATE and ends 5 frames EARLY: both leave real frames uncovered
        s, e = evaluate.boundary_error(r, [self._track(105, 195)])
        self.assertEqual((s, e), (-5, -5))
        # mask starts 5 frames early and ends 5 late: safe over-coverage
        s, e = evaluate.boundary_error(r, [self._track(95, 205)])
        self.assertEqual((s, e), (5, 5))

    def test_no_overlapping_track_has_no_boundary_error(self):
        self.assertEqual(evaluate.boundary_error(_region("r", 100, 200), []), (None, None))

    def test_flicker_counts_a_gap_that_closes_again(self):
        r = _region("r", 0, 300)
        tracks = [self._track(0, 100), self._track(200, 300)]
        self.assertEqual(evaluate.flicker(r, tracks), 1)

    def test_a_mask_that_simply_ends_is_not_flicker(self):
        r = _region("r", 0, 300)
        self.assertEqual(evaluate.flicker(r, [self._track(0, 100)]), 0)

    def test_over_mask_excludes_blacked_out_regions(self):
        """A blackout over a small region over-masks twenty-fold. Reporting that as box drift would
        drown the number this metric exists to watch — whether the 35% padding is creeping."""
        small = [[100, 0.4, 0.4, 0.05, 0.05]]
        t = _truth([_region("boxed", 100, 200, boxes=small),
                    _region("blacked", 300, 400, boxes=small)], [(0, 1000)])
        tracks = [self._track(100, 200, box=(0.38, 0.38, 0.09, 0.09)),
                  {"id": "b", "start_frame": 300, "end_frame": 400, "keyframes": [],
                   "escalated_to_blackout": True}]
        s = evaluate.score_pass2(t, tracks)
        self.assertEqual(s["regions_blacked_out"], 1)
        self.assertLess(s["over_mask_ratio"], 5.0)

    def test_language_regions_are_not_scored_for_mask_coverage(self):
        t = _truth([_region("r", 10, 20, label="profanity", cat="language")], [(0, 1000)])
        s = evaluate.score_pass2(t, [])
        self.assertEqual(s["regions"], [])


class ReportTests(unittest.TestCase):
    def test_a_mostly_imported_truth_is_flagged_as_an_upper_bound(self):
        t = _truth([_region("a", 1, 2, prov="review"), _region("b", 3, 4, prov="review"),
                    _region("c", 5, 6, prov="hand")], [(0, 100)])
        text = evaluate.format_report("x", evaluate.score_pass1(t, {"moments": []}))
        self.assertIn("UPPER BOUND", text)

    def test_a_hand_tagged_truth_is_not_flagged(self):
        t = _truth([_region("a", 1, 2, prov="hand"), _region("b", 3, 4, prov="hand")], [(0, 100)])
        text = evaluate.format_report("x", evaluate.score_pass1(t, {"moments": []}))
        self.assertNotIn("UPPER BOUND", text)

    def test_missing_values_print_as_n_a_not_as_a_percentage(self):
        t = _truth([], [(0, 100)])
        text = evaluate.format_report("x", evaluate.score_pass1(t, {"moments": []}))
        self.assertNotIn("n/a%", text)


if __name__ == "__main__":
    unittest.main()
