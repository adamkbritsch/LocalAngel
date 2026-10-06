"""The metrics. Each test names the wrong number the code would produce without it."""

import json
import os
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


RATE = "24000/1001"


class TimecodeTests(unittest.TestCase):
    """Truth is marked while watching, and a player shows 41:17, not frame 59,402."""

    def test_the_forms_a_player_shows(self):
        self.assertEqual(evaluate.timecode_seconds("41:17"), 2477)
        self.assertEqual(evaluate.timecode_seconds("1:02:03.5"), 3723.5)
        self.assertEqual(evaluate.timecode_seconds("754.5s"), 754.5)

    def test_minutes_past_59_are_allowed_only_without_an_hour_field(self):
        """A runtime is commonly read as 75:30. With an hour field present, 1:75:00 is a typo."""
        self.assertEqual(evaluate.timecode_seconds("75:30"), 4530)
        self.assertIsNone(evaluate.timecode_seconds("1:75:00"))

    def test_seconds_past_59_are_refused(self):
        self.assertIsNone(evaluate.timecode_seconds("1:02:60"))
        self.assertIsNone(evaluate.timecode_seconds("4:75"))

    def test_junk_is_refused_rather_than_guessed(self):
        for bad in ("", None, "abc", "1:2:3:4", "12:", ":30", "-5", "12.5"):
            self.assertIsNone(evaluate.timecode_seconds(bad), repr(bad))

    def test_a_bare_integer_is_still_a_FRAME(self):
        """Every command already written against this CLI used frames. Reading "1200" as twenty
        minutes would silently move every one of those marks by about 28,000 frames."""
        self.assertEqual(evaluate.parse_point("1200", RATE), (1200, None))

    def test_a_timecode_lands_on_the_exact_frame(self):
        # 50 s at 24000/1001 = 1198.8 frames, nearest 1199.
        self.assertEqual(evaluate.parse_point("0:50", RATE), (1199, None))
        # 2 h = 172,627.37 frames — exact Fraction arithmetic, not a float rate.
        self.assertEqual(evaluate.parse_point("2:00:00", RATE), (172627, None))

    def test_an_unusable_rate_is_refused_not_turned_into_frame_zero(self):
        frame, why = evaluate.parse_point("0:50", "0/0")
        self.assertIsNone(frame)
        self.assertIn("rate", why)

    def test_an_unreadable_point_says_what_it_accepts(self):
        frame, why = evaluate.parse_point("ten minutes", RATE)
        self.assertIsNone(frame)
        self.assertIn("timecode", why)

    def test_the_legacy_frames_span_keeps_its_meaning(self):
        self.assertEqual(evaluate.parse_span("1200:3400", RATE), ((1200, 3400), None))

    def test_timecode_spans_use_dots_or_a_hyphen(self):
        self.assertEqual(evaluate.parse_span("0:00..20:00", RATE), ((0, 28771), None))
        self.assertEqual(evaluate.parse_span("0:00-20:00", RATE), ((0, 28771), None))
        self.assertEqual(evaluate.parse_span("1:00:00..1:00:10s", RATE)[0], None,
                         "mixed forms are fine per endpoint, but 1:00:10s is not a form")

    def test_a_lone_timecode_typed_as_a_span_is_refused(self):
        """"12:00" matches the legacy frames form as 12..0 — reversed, so it is refused instead of
        silently recording an examined span that does not exist."""
        span, why = evaluate.parse_span("12:00", RATE)
        self.assertIsNone(span)
        self.assertIn("reversed", why)

    def test_empty_and_reversed_spans_are_refused(self):
        self.assertIsNone(evaluate.parse_span("20:00..10:00", RATE)[0])
        self.assertIsNone(evaluate.parse_span("10:00..10:00", RATE)[0])
        self.assertIsNone(evaluate.parse_span("whenever", RATE)[0])

    def test_frames_format_back_to_a_clock(self):
        self.assertEqual(evaluate.timecode(0, RATE), "0:00:00.0")
        # 172,627 frames = 7199.98 s, nearest tenth 7200.0.
        self.assertEqual(evaluate.timecode(172627, RATE), "2:00:00.0")
        self.assertEqual(evaluate.timecode(10, "0/0"), "?")

    def test_the_seconds_field_never_reads_60(self):
        """Rounding the seconds AFTER taking off the minutes printed 1:59:60.0. Sweep a feature's
        worth of minute boundaries at a rate that never lands on them exactly."""
        for minute in range(1, 181):
            for delta in (-2, -1, 0, 1):
                frame = evaluate.parse_point("%d:00" % minute, RATE)[0] + delta
                tc = evaluate.timecode(frame, RATE)
                self.assertLess(float(tc.rsplit(":", 1)[1]), 60.0, tc)
                self.assertLess(int(tc.split(":")[1]), 60, tc)


def _row(frame, tier, label="FEMALE_BREAST_EXPOSED", box=None, score=0.5):
    return (frame, label, tier, box, score)


class SampledTests(unittest.TestCase):
    def test_a_region_with_a_sampled_frame_inside(self):
        self.assertTrue(evaluate.sampled_inside(0, 1, 12))
        self.assertTrue(evaluate.sampled_inside(1, 13, 12))
        self.assertTrue(evaluate.sampled_inside(12, 13, 12))

    def test_a_region_between_samples_was_never_asked(self):
        self.assertFalse(evaluate.sampled_inside(1, 12, 12))
        self.assertFalse(evaluate.sampled_inside(13, 24, 12))

    def test_stride_one_samples_everything(self):
        self.assertTrue(evaluate.sampled_inside(5, 6, 1))


class TierReachTests(unittest.TestCase):
    """Which tier saw each region — scored before floors, so a miss can be split into its causes."""

    def test_a_region_only_the_tile_tier_reached(self):
        t = _truth([_region("h1", 100, 200)], [(0, 1000)])
        sc = evaluate.score_tiers(t, [_row(120, "tile")], 12)
        self.assertEqual(sc["summary"]["by_tier"]["tile"], {"reached": 1, "only": 1})
        self.assertEqual(sc["summary"]["by_tier"]["frame"], {"reached": 0, "only": 0})
        self.assertEqual(sc["regions"]["h1"]["tiers"], ["tile"])

    def test_two_tiers_on_one_region_are_both_reached_and_neither_only(self):
        t = _truth([_region("h1", 100, 200)], [(0, 1000)])
        sc = evaluate.score_tiers(t, [_row(120, "person"), _row(132, "tile")], 12)
        self.assertEqual(sc["summary"]["by_tier"]["person"], {"reached": 1, "only": 0})
        self.assertEqual(sc["summary"]["by_tier"]["tile"], {"reached": 1, "only": 0})

    def test_a_sampled_region_nobody_reached_is_a_blind_spot(self):
        t = _truth([_region("h1", 100, 200)], [(0, 1000)])
        sc = evaluate.score_tiers(t, [_row(500, "person")], 12)
        self.assertEqual(sc["summary"]["unreached"], 1)
        self.assertEqual(sc["summary"]["unsampled"], 0)

    def test_a_region_between_samples_is_unsampled_not_a_blind_spot(self):
        """Calling it a blind spot would send someone to fix the detector for a sampling decision."""
        t = _truth([_region("h1", 1, 11)], [(0, 1000)])
        sc = evaluate.score_tiers(t, [], 12)
        self.assertEqual((sc["summary"]["unsampled"], sc["summary"]["unreached"]), (1, 0))

    def test_the_region_end_is_exclusive(self):
        t = _truth([_region("h1", 100, 200)], [(0, 1000)])
        sc = evaluate.score_tiers(t, [_row(200, "tile")], 1)
        self.assertEqual(sc["regions"]["h1"]["tiers"], [])

    def test_a_detection_on_a_different_subject_does_not_reach(self):
        """Same frame, other side of the picture: a different event, by the same test `match` uses."""
        r = _region("h1", 100, 200, boxes=[[100, 0.0, 0.0, 0.1, 0.1]])
        t = _truth([r], [(0, 1000)])
        far = _row(120, "person", box=(0.8, 0.8, 0.1, 0.1))
        near = _row(132, "tile", box=(0.02, 0.02, 0.1, 0.1))
        sc = evaluate.score_tiers(t, [far, near], 12)
        self.assertEqual(sc["regions"]["h1"]["tiers"], ["tile"])

    def test_an_unboxed_region_is_reached_by_any_detection_inside_it(self):
        t = _truth([_region("h1", 100, 200)], [(0, 1000)])
        sc = evaluate.score_tiers(t, [_row(120, "frame", box=(0.9, 0.9, 0.05, 0.05))], 12)
        self.assertEqual(sc["regions"]["h1"]["tiers"], ["frame"])

    def test_regions_outside_examined_frames_are_not_scored(self):
        t = _truth([_region("h1", 5000, 5100)], [(0, 1000)])
        sc = evaluate.score_tiers(t, [_row(5050, "tile")], 12)
        self.assertEqual(sc["summary"]["regions"], 0)

    def test_only_nudity_regions_are_scored_because_only_nudity_has_tiers(self):
        t = _truth([_region("h1", 100, 200, label=None, cat="violence")], [(0, 1000)])
        self.assertEqual(evaluate.score_tiers(t, [], 12)["summary"]["regions"], 0)

    def test_the_tier_scopes_regions_the_same_way_it_scopes_moments(self):
        """The rule `in_tier` exists for: filter both sides or neither."""
        t = _truth([_region("h1", 100, 200, label="FEMALE_BREAST_COVERED")], [(0, 1000)])
        self.assertEqual(evaluate.score_tiers(t, [], 12, tier="PG")["summary"]["regions"], 0)
        self.assertEqual(evaluate.score_tiers(t, [], 12, tier="G")["summary"]["regions"], 1)

    def test_the_best_score_per_tier_is_kept(self):
        t = _truth([_region("h1", 100, 200)], [(0, 1000)])
        sc = evaluate.score_tiers(t, [_row(120, "tile", score=0.3), _row(132, "tile", score=0.7)], 12)
        self.assertEqual(sc["regions"]["h1"]["best_score"], {"tile": 0.7})


class DetectionRowsTests(unittest.TestCase):
    SM = {"media": {"width": 1000, "height": 500, "active_area": [1000, 400, 0, 50]}}

    def test_anatomical_labels_are_not_content(self):
        doc = {"detections": [{"frame": 0, "label": "FACE_FEMALE", "box": [0, 0, 1, 1]}]}
        self.assertEqual(evaluate.detection_rows(doc, self.SM), [])

    def test_a_label_the_tier_would_not_mask_is_out_of_scope(self):
        doc = {"detections": [{"frame": 0, "label": "FEMALE_BREAST_COVERED", "box": [0, 0, .1, .1]}]}
        self.assertEqual(evaluate.detection_rows(doc, self.SM, tier="PG"), [])
        self.assertEqual(len(evaluate.detection_rows(doc, self.SM, tier="G")), 1)

    def test_a_detection_from_before_tiers_existed_reads_as_frame(self):
        doc = {"detections": [{"frame": 7, "label": "FEMALE_BREAST_EXPOSED", "box": [0, .1, .1, .1]}]}
        self.assertEqual(evaluate.detection_rows(doc, self.SM)[0][2], "frame")

    def test_boxes_move_into_the_active_area_like_truth_boxes(self):
        """detections.json is normalised to the FRAME, truth to the ACTIVE area. Comparing them
        unconverted shifts every box on a letterboxed film by the bar height."""
        doc = {"detections": [{"frame": 0, "label": "FEMALE_BREAST_EXPOSED", "tier": "tile",
                               "box": [0.0, 0.1, 0.5, 0.2]}]}
        box = evaluate.detection_rows(doc, self.SM)[0][3]
        # y: (0.1*500 - 50)/400 = 0.0 ; h: 0.2*500/400 = 0.25
        self.assertAlmostEqual(box[1], 0.0, 6)
        self.assertAlmostEqual(box[3], 0.25, 6)


class TierReportTests(unittest.TestCase):
    def _report(self, rows, region=(100, 200), stride=12):
        t = _truth([_region("h1", region[0], region[1])], [(0, 1000)])
        p1 = evaluate.score_pass1(t, {"moments": []})
        tiers = evaluate.score_tiers(t, rows, stride)
        return evaluate.format_report("x", p1, tiers=tiers, rate=RATE)

    def test_a_miss_the_detector_saw_is_blamed_on_the_engine(self):
        text = self._report([_row(120, "tile", score=0.41)])
        self.assertIn("SEEN by tile 0.41, lost in the engine", text)

    def test_a_miss_nothing_saw_is_a_blind_spot(self):
        self.assertIn("detector blind spot", self._report([]))

    def test_an_unsampled_miss_says_so(self):
        self.assertIn("no sampled frame inside it", self._report([], region=(1, 11)))

    def test_misses_carry_a_timecode_when_the_rate_is_known(self):
        self.assertIn("0:00:04.2-0:00:08.3", self._report([]))

    def test_the_tier_section_is_absent_and_explained_without_detections(self):
        t = _truth([_region("h1", 100, 200)], [(0, 1000)])
        text = evaluate.format_report("x", evaluate.score_pass1(t, {"moments": []}),
                                      tier_note="no detections.json found")
        self.assertIn("TIERS   not scored: no detections.json found", text)


class FindDetectionsTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _touch(self, *parts):
        import os
        p = os.path.join(self.tmp, *parts)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "w").close()
        return p

    def test_the_pass1_run_layout_is_found_beside_the_map(self):
        mp = self._touch("out", "maps", "fp.json")
        det = self._touch("out", "detections.json")
        self.assertEqual(evaluate.find_detections(mp, {"source_name": "x.mkv"}, scratch=self.tmp), det)

    def test_the_supervisor_layout_is_found_by_source_stem(self):
        mp = self._touch("state", "maps", "fp.json")
        det = self._touch("pass1", "Film (2020)", "detections.json")
        self.assertEqual(evaluate.find_detections(mp, {"source_name": "Film (2020).mkv"},
                                                  scratch=self.tmp), det)

    def test_nothing_found_is_none_not_a_guess(self):
        mp = self._touch("state", "maps", "fp.json")
        self.assertIsNone(evaluate.find_detections(mp, {"source_name": "y.mkv"}, scratch=self.tmp))


if __name__ == "__main__":
    unittest.main()


class LabelPreferenceTests(unittest.TestCase):
    """Unlocalised truth in a scene with several nude subjects: label agreement decides who is who."""

    def test_a_moment_goes_to_the_region_with_its_own_label(self):
        """Live-caught on Herogasm: a BUTTOCKS moment exactly on a BUTTOCKS region was given to an
        overlapping BREAST region instead, so the found region read as missed."""
        butt = _region("c9", 49512, 49560, label="BUTTOCKS_EXPOSED")
        breast = _region("c16", 49476, 49560, label="FEMALE_BREAST_EXPOSED")
        m = _moment("m895", 49509, 49559, label="BUTTOCKS_EXPOSED")
        matched, missed, _sp = evaluate.match([butt, breast], [m])
        self.assertEqual([(r["id"], mm["id"]) for r, mm in matched], [("c9", "m895")])
        self.assertEqual([r["id"] for r in missed], ["c16"])

    def test_overlap_still_decides_among_same_label_candidates(self):
        r = _region("r", 100, 200)
        near = _moment("near", 100, 200)
        far = _moment("far", 150, 400)
        matched, _mi, spurious = evaluate.match([r], [far, near])
        self.assertEqual(matched[0][1]["id"], "near")
        self.assertEqual([m["id"] for m in spurious], ["far"])

    def test_a_different_label_still_matches_when_nothing_better_exists(self):
        """Category-level matching stays: a breast region found only by a covered-breast moment is
        still found, which is what Pass 1 recall means — the reviewer was shown it."""
        r = _region("r", 100, 200, label="FEMALE_BREAST_EXPOSED")
        m = _moment("m", 100, 200, label="FEMALE_BREAST_COVERED")
        matched, missed, _sp = evaluate.match([r], [m])
        self.assertEqual((len(matched), len(missed)), (1, 0))


class FindingsPolicyTests(unittest.TestCase):
    """Exhaustive AI review -> truth. Every policy rule is a decision about what the film contains."""

    CHUNKS = [{"ok": True, "minor": [],
               "agreed": [{"frame": 0, "label": "BUTTOCKS_EXPOSED", "note": "thong"},
                          {"frame": 12, "label": "FEMALE_BREAST_EXPOSED", "note": "painting, artwork"},
                          {"frame": 24, "label": "gore", "note": ""}],
               "confirmed": [{"frame": 36, "label": "FEMALE_BREAST_EXPOSED", "note": "screen"}],
               "rejected": [{"frame": 48, "label": "gore"}], "unsure": [{"frame": 60, "label": "gore"}]},
              {"ok": False, "minor": [72],
               "agreed": [{"frame": 72, "label": "FEMALE_BREAST_EXPOSED", "note": ""}],
               "confirmed": [], "rejected": [], "unsure": []}]

    def test_the_policy_is_applied_and_reported(self):
        acc, rep = evaluate.accept_findings(self.CHUNKS)
        self.assertEqual(sorted(f for f, _l, _n in acc), [0, 24, 36])
        self.assertEqual((rep["excluded_artwork"], rep["excluded_minor"], rep["minor_frames"]), (1, 1, 1))
        self.assertEqual((rep["rejected"], rep["unsure"], rep["failed_chunks"]), (1, 1, 1))

    def test_pasties_are_not_an_exposed_breast_and_are_counted(self):
        chunks = [{"agreed": [{"frame": 0, "label": "FEMALE_BREAST_EXPOSED",
                               "note": "stage performer; topless, pasties cover nipples"},
                              {"frame": 12, "label": "BUTTOCKS_EXPOSED", "note": "pasties visible"}]}]
        acc, rep = evaluate.accept_findings(chunks)
        self.assertEqual([(f, lb) for f, lb, _n in acc], [(12, "BUTTOCKS_EXPOSED")],
                         "the rule is about the breast label only")
        self.assertEqual(rep["excluded_pasties"], 1)

    def test_findings_become_claude_truth_and_leave_hand_regions_alone(self):
        sm = {"fingerprint": "fp", "source_name": "x.mkv", "extraction": {"stride": 12},
              "media": {"rate": "24/1", "total_frames": 1000, "active_area": [100, 50, 0, 0]}}
        existing = truth_mod.new_truth("fp", "x.mkv", "24/1", 1000)
        existing["regions"] = [_region("h1", 500, 600, prov="hand"),
                               _region("cold", 0, 12, prov="claude")]
        t, rep = evaluate.truth_from_findings(sm, self.CHUNKS, [{"lo": 0, "hi": 120}], existing)
        provs = sorted((r["id"], r["provenance"]) for r in t["regions"])
        self.assertIn(("h1", "hand"), provs)
        self.assertNotIn(("cold", "claude"), provs, "old claude regions are replaced, not stacked")
        self.assertEqual({r["category"] for r in t["regions"] if r["label"] == "gore"}, {"violence"})
        self.assertEqual(truth_mod.examined_frames(t), 120)
        self.assertEqual((rep["thong_regions"], rep["screen_regions"]), (1, 1))


class LoadFindingsTests(unittest.TestCase):
    """A title reviewed in two passes is imported from both, or the first pass's regions vanish."""

    def test_chunks_from_every_file_in_order_and_both_shapes(self):
        import tempfile
        d = tempfile.mkdtemp()
        a, b = os.path.join(d, "a.json"), os.path.join(d, "b.json")
        json.dump({"result": [{"agreed": [{"frame": 0, "label": "gore", "note": ""}]}]}, open(a, "w"))
        json.dump([{"agreed": [{"frame": 12, "label": "gore", "note": ""}]}, {"agreed": []}], open(b, "w"))
        chunks = evaluate.load_findings([a, b])
        self.assertEqual(len(chunks), 3)
        acc, _rep = evaluate.accept_findings(chunks)
        self.assertEqual(sorted(f for f, _l, _n in acc), [0, 12])

    def test_a_null_result_contributes_nothing_rather_than_raising(self):
        import tempfile
        p = os.path.join(tempfile.mkdtemp(), "x.json")
        json.dump({"result": None}, open(p, "w"))
        self.assertEqual(evaluate.load_findings([p]), [])


class ExaminedCategoryTests(unittest.TestCase):
    """A visual review cannot grade language. Caught on Mad Men: language precision 0.0% off five
    language moments nobody had listened to."""

    def test_a_language_moment_is_not_graded_against_a_visual_review(self):
        t = _truth([], [(0, 1000)])
        t["examined_categories"] = ["nudity", "violence"]
        sm = {"moments": [_moment("m1", 100, 200, label=None, cat="language")]}
        p1 = evaluate.score_pass1(t, sm)
        self.assertEqual(p1["moments_scored"], 0)
        self.assertNotIn("language", p1["per_category"])

    def test_truth_without_the_field_examined_everything(self):
        t = _truth([], [(0, 1000)])
        sm = {"moments": [_moment("m1", 100, 200, label=None, cat="language")]}
        self.assertEqual(evaluate.score_pass1(t, sm)["moments_scored"], 1)

    def test_imported_findings_record_what_they_examined(self):
        sm = {"fingerprint": "fp", "source_name": "x", "extraction": {"stride": 12},
              "media": {"rate": "24/1", "total_frames": 100}}
        t, _rep = evaluate.truth_from_findings(sm, [], [{"lo": 0, "hi": 50}])
        self.assertEqual(t["examined_categories"], ["nudity", "violence"])
