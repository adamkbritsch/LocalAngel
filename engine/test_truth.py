"""The ground-truth model. Its whole job is to make a number honest, so the tests are about the
ways a number here can quietly stop being one."""

import json
import os
import shutil
import tempfile
import unittest

import truth


class SpanTests(unittest.TestCase):
    def test_spans_merge_and_sort(self):
        self.assertEqual(truth.merge_spans([[100, 200], [0, 50], [150, 300]]),
                         [(0, 50), (100, 300)])

    def test_touching_spans_merge(self):
        self.assertEqual(truth.merge_spans([[0, 100], [100, 200]]), [(0, 200)])

    def test_empty_and_inverted_spans_are_dropped(self):
        self.assertEqual(truth.merge_spans([[10, 10], [50, 20]]), [])

    def test_examined_frames_counts_the_union_not_the_sum(self):
        t = truth.new_truth("f", "a.mkv", "24/1", 1000)
        truth.add_examined(t, 0, 100)
        truth.add_examined(t, 50, 150)
        self.assertEqual(truth.examined_frames(t), 150)


class ExaminedGateTests(unittest.TestCase):
    """The central honesty property: a frame nobody looked at scores nothing, in either direction."""

    def setUp(self):
        self.t = truth.new_truth("f", "a.mkv", "24/1", 10000)
        truth.add_examined(self.t, 1000, 2000)

    def test_a_span_entirely_outside_is_not_scored(self):
        self.assertFalse(truth.overlaps_examined(self.t, 5000, 6000))
        self.assertEqual(truth.inside_examined(self.t, 5000, 6000), [])

    def test_a_span_partly_inside_is_clipped_to_what_can_be_judged(self):
        self.assertEqual(truth.inside_examined(self.t, 1900, 2500), [(1900, 2000)])

    def test_a_film_with_nothing_examined_scores_nothing(self):
        empty = truth.new_truth("f", "a.mkv", "24/1", 10000)
        self.assertEqual(truth.examined_frames(empty), 0)
        self.assertFalse(truth.overlaps_examined(empty, 0, 10000))


class BoxInterpolationTests(unittest.TestCase):
    BOXES = [[100, 0.1, 0.1, 0.2, 0.2], [200, 0.5, 0.1, 0.2, 0.2]]

    def test_between_boxes_it_interpolates(self):
        b = truth.box_at(self.BOXES, 150)
        self.assertAlmostEqual(b[0], 0.3, places=6)

    def test_before_the_first_box_the_first_is_held(self):
        """A hand-tagger marks the box where it is clearest, not on every frame; extending the
        nearest one is the reading that matches what they meant."""
        self.assertEqual(truth.box_at(self.BOXES, 0)[0], 0.1)

    def test_after_the_last_box_the_last_is_held(self):
        self.assertEqual(truth.box_at(self.BOXES, 9999)[0], 0.5)

    def test_no_boxes_means_no_box_not_a_zero_box(self):
        """Present-but-unlocalised is a legitimate kind of truth — it is what blackout is for — and
        a (0,0,0,0) box would score the correct answer as a total miss."""
        self.assertIsNone(truth.box_at([], 100))

    def test_out_of_order_boxes_are_sorted(self):
        b = truth.box_at(list(reversed(self.BOXES)), 150)
        self.assertAlmostEqual(b[0], 0.3, places=6)


class GeometryTests(unittest.TestCase):
    def test_intersection_area(self):
        self.assertAlmostEqual(truth.intersect_area((0, 0, 0.5, 0.5), (0.25, 0.25, 0.5, 0.5)),
                               0.0625, places=6)

    def test_disjoint_boxes_have_no_intersection(self):
        self.assertEqual(truth.intersect_area((0, 0, 0.1, 0.1), (0.9, 0.9, 0.1, 0.1)), 0.0)

    def test_a_missing_box_intersects_nothing(self):
        self.assertEqual(truth.intersect_area(None, (0, 0, 1, 1)), 0.0)

    def test_frame_overlap_is_half_open(self):
        self.assertEqual(truth.frame_overlap(0, 100, 100, 200), 0)
        self.assertEqual(truth.frame_overlap(0, 100, 99, 200), 1)


class FromSegmapTests(unittest.TestCase):
    def _sm(self, decisions):
        return {"fingerprint": "f", "source_name": "a.mkv",
                "media": {"rate": "24/1", "total_frames": 5000, "active_area": [3840, 2160, 0, 0]},
                "moments": [
                    {"id": "m0", "category": "nudity", "label": "X", "start_frame": 100,
                     "end_frame": 200, "decision": decisions[0],
                     "observations": [[112, 0.1, 0.1, 0.2, 0.2]], "coarse_boxes": []},
                    {"id": "m1", "category": "nudity", "label": "Y", "start_frame": 300,
                     "end_frame": 400, "decision": decisions[1],
                     "observations": [], "coarse_boxes": [[0.4, 0.4, 0.1, 0.1]],
                     "peak_frame": 312},
                    {"id": "m2", "category": "language", "label": "profanity",
                     "start_frame": 900, "end_frame": 910, "decision": decisions[2],
                     "observations": [], "coarse_boxes": []}]}

    def test_counted_decisions_become_regions(self):
        t, stats = truth.from_segmap(self._sm(["black_box", "blackout", "mute"]))
        self.assertEqual(stats["counted"], 3)
        self.assertEqual(len(t["regions"]), 3)
        self.assertTrue(all(r["provenance"] == "review" for r in t["regions"]))

    def test_doesnt_count_becomes_an_examined_span_with_no_region(self):
        """Just as informative: a human looked here and there was nothing to mask, which is what
        makes a false positive measurable at all."""
        t, stats = truth.from_segmap(self._sm(["doesnt_count", "doesnt_count", "doesnt_count"]))
        self.assertEqual(stats["counted"], 0)
        self.assertEqual(stats["ignored"], 3)
        self.assertEqual(t["regions"], [])
        self.assertTrue(truth.overlaps_examined(t, 100, 200))

    def test_pending_moments_are_not_examined(self):
        t, _s = truth.from_segmap(self._sm(["pending", "pending", "pending"]))
        self.assertEqual(truth.examined_frames(t), 0)

    def test_observations_become_the_boxes(self):
        t, _s = truth.from_segmap(self._sm(["black_box", "doesnt_count", "doesnt_count"]))
        self.assertEqual(t["regions"][0]["boxes"], [[112, 0.1, 0.1, 0.2, 0.2]])

    def test_a_moment_with_only_a_coarse_box_uses_it_at_the_peak_frame(self):
        t, _s = truth.from_segmap(self._sm(["doesnt_count", "black_box", "doesnt_count"]))
        self.assertEqual(t["regions"][0]["boxes"], [[312, 0.4, 0.4, 0.1, 0.1]])


class PersistenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_round_trip(self):
        t = truth.new_truth("abc", "a.mkv", "24000/1001", 1000)
        truth.add_examined(t, 0, 500)
        t["regions"].append(truth.new_region("h0001", "nudity", 10, 20))
        p = truth.truth_path(self.tmp, "abc")
        truth.save(t, p, now="2026-09-23T00:00:00Z")
        back, why = truth.load(p)
        self.assertEqual(why, "loaded")
        self.assertEqual(back["regions"][0]["id"], "h0001")
        self.assertEqual(back["examined"], [[0, 500]])

    def test_a_truncated_file_is_none_not_a_partial_truth(self):
        p = os.path.join(self.tmp, "x.json")
        with open(p, "w") as f:
            f.write("{truncated")
        doc, why = truth.load(p)
        self.assertIsNone(doc)
        self.assertIn("unreadable", why)

    def test_a_foreign_json_is_rejected(self):
        p = os.path.join(self.tmp, "x.json")
        with open(p, "w") as f:
            json.dump({"hello": 1}, f)
        self.assertIsNone(truth.load(p)[0])

    def test_saving_is_atomic(self):
        import inspect
        self.assertIn("os.replace", inspect.getsource(truth.save))


class MergeTests(unittest.TestCase):
    def _t(self, rid, span):
        t = truth.new_truth("f", "a.mkv", "24/1", 1000)
        truth.add_examined(t, *span)
        t["regions"].append(truth.new_region(rid, "nudity", span[0], span[1]))
        return t

    def test_regions_concatenate_and_spans_union(self):
        m = truth.merge(self._t("a", (0, 100)), self._t("b", (200, 300)))
        self.assertEqual([r["id"] for r in m["regions"]], ["a", "b"])
        self.assertEqual(m["examined"], [[0, 100], [200, 300]])

    def test_a_duplicate_id_is_not_added_twice(self):
        m = truth.merge(self._t("a", (0, 100)), self._t("a", (0, 100)))
        self.assertEqual(len(m["regions"]), 1)

    def test_two_different_films_do_not_merge(self):
        other = truth.new_truth("OTHER", "b.mkv", "24/1", 1000)
        self.assertIsNone(truth.merge(self._t("a", (0, 100)), other))


if __name__ == "__main__":
    unittest.main()


class JudgedFramesTests(unittest.TestCase):
    """The hop that was missing: frames judged by eye for a concept, turned into trainable truth.

    The nudity path judges DETECTIONS and trains nothing from them directly. A concept probe trains
    from `truth`, and nothing converted one into the other — so frames judged for gore could be
    recorded and then never reach train_probe at all."""

    STORE = {
        "a": {"set": "pos_film", "label": "gore", "frame": 120, "true": True, "score": 0.8},
        "b": {"set": "pos_film", "label": "gore", "frame": 132, "true": False, "score": 0.7},
        "c": {"set": "pos_film", "concept": "gore", "frame": 600, "true": True, "score": 0.6},
        "d": {"set": "other_film", "label": "gore", "frame": 12, "true": True, "score": 0.9},
        "e": {"set": "pos_film", "label": "fighting", "frame": 900, "true": True, "score": 0.5},
    }

    def test_every_judged_frame_is_examined_whether_or_not_it_was_real(self):
        """This is the half that makes the negatives legitimate. concepts.training_rows only treats a
        row as negative inside an examined span, precisely so a frame nobody looked at is never
        trained on as "fine" — which would teach the probe that whatever is in the unlooked-at frames
        is acceptable."""
        regions, examined = truth.from_judged_frames(self.STORE, "gore", "pos_film", 12)
        self.assertEqual(examined, [(120, 144), (600, 612)])

    def test_only_the_true_frames_become_regions(self):
        regions, _ex = truth.from_judged_frames(self.STORE, "gore", "pos_film", 12)
        self.assertEqual([(r["start_frame"], r["end_frame"]) for r in regions],
                         [(120, 132), (600, 612)])

    def test_a_region_spans_the_frames_its_sample_speaks_for(self):
        """A sample stands for the stride of frames it was drawn from — the same rule
        concepts.spans_above uses for its end bound, for the same reason."""
        regions, _ex = truth.from_judged_frames({"a": self.STORE["a"]}, "gore", "pos_film", 24)
        self.assertEqual(regions[0]["end_frame"] - regions[0]["start_frame"], 24)

    def test_regions_carry_no_boxes_because_gore_does_not_localise(self):
        """truth's own rule: an empty box list means "present but not localised". A guessed rectangle
        over a wound is worse than an honest blackout, and the best open-vocabulary detector scores
        cgF1 24.6 against a human 72.8."""
        regions, _ex = truth.from_judged_frames(self.STORE, "gore", "pos_film", 12)
        self.assertEqual(regions[0]["boxes"], [])
        self.assertEqual(regions[0]["provenance"], "hand")

    def test_another_film_s_frames_never_reach_this_film_s_truth(self):
        """A truth file belongs to one film and the store spans every title anybody judged. Folding
        one into the other puts regions at frame numbers that mean nothing here, and the metrics
        score them."""
        regions, examined = truth.from_judged_frames(self.STORE, "gore", "other_film", 12)
        self.assertEqual([(r["start_frame"], r["end_frame"]) for r in regions], [(12, 24)])
        self.assertEqual(examined, [(12, 24)])

    def test_a_different_concept_in_the_same_film_is_not_borrowed(self):
        regions, _ex = truth.from_judged_frames(self.STORE, "fighting", "pos_film", 12)
        self.assertEqual([r["start_frame"] for r in regions], [900])

    def test_the_region_lands_in_the_concept_s_own_category(self):
        """sexual_act is a concept whose category is `sexual`. Filing it under violence would make
        concepts.training_rows treat every violence region as a negative for it."""
        self.assertEqual(truth.category_for("gore"), "violence")
        self.assertEqual(truth.category_for("sexual_act"), "sexual")
        self.assertEqual(truth.category_for("not_a_concept"), "violence")

    def test_an_empty_store_yields_nothing_rather_than_an_empty_examined_span(self):
        """An examined span with no judgements behind it would make every row inside it a negative."""
        self.assertEqual(truth.from_judged_frames({}, "gore", "pos_film", 12), ([], []))


class RegionsFromFramesTests(unittest.TestCase):
    """Per-frame exhaustive findings -> regions over the film."""

    @staticmethod
    def cat(label):
        return "violence" if label == "gore" else "nudity"

    def test_consecutive_samples_become_one_region_ending_a_stride_past_the_last(self):
        regs = truth.regions_from_frames([(0, "A", ""), (12, "A", ""), (24, "A", "")], 12, self.cat)
        self.assertEqual([(r["start_frame"], r["end_frame"]) for r in regs], [(0, 36)])
        self.assertEqual(regs[0]["provenance"], "claude")

    def test_one_missed_sample_is_bridged(self):
        regs = truth.regions_from_frames([(0, "A", ""), (24, "A", "")], 12, self.cat)
        self.assertEqual(len(regs), 1)

    def test_a_longer_gap_splits_the_run(self):
        regs = truth.regions_from_frames([(0, "A", ""), (48, "A", "")], 12, self.cat)
        self.assertEqual([(r["start_frame"], r["end_frame"]) for r in regs], [(0, 12), (48, 60)])

    def test_each_label_gets_its_own_regions(self):
        regs = truth.regions_from_frames([(0, "A", ""), (0, "gore", "")], 12, self.cat)
        self.assertEqual(sorted((r["label"], r["category"]) for r in regs),
                         [("A", "nudity"), ("gore", "violence")])

    def test_notes_are_kept_and_regions_are_unlocalised(self):
        regs = truth.regions_from_frames([(0, "A", "thong"), (12, "A", "background")], 12, self.cat)
        self.assertEqual(regs[0]["note"], "background; thong")
        self.assertEqual(regs[0]["boxes"], [])

    def test_the_claude_provenance_survives(self):
        """new_region used to coerce any provenance it did not know to "hand"."""
        r = truth.new_region("x", "nudity", 0, 10, provenance="claude")
        self.assertEqual(r["provenance"], "claude")

    def test_nothing_in_nothing_out(self):
        self.assertEqual(truth.regions_from_frames([], 12, self.cat), [])


class JudgedFrameProvenanceTests(unittest.TestCase):
    def test_a_claude_judged_frame_is_not_filed_as_hand(self):
        store = {"a": {"label": "gore", "set": "s", "frame": 120, "true": True, "judge": "claude"},
                 "b": {"label": "gore", "set": "s", "frame": 240, "true": True}}
        regions, _ex = truth.from_judged_frames(store, "gore", "s", 12)
        by = {r["start_frame"]: r["provenance"] for r in regions}
        self.assertEqual(by, {120: "claude", 240: "hand"})
