"""Contact sheets and the label store. These are the only non-weak labels in the pipeline, so the
identity that carries them has to survive a re-scan."""

import json
import os
import shutil
import tempfile
import unittest

import verify


def det(frame, label="FEMALE_BREAST_EXPOSED", score=0.5, box=(0.1, 0.2, 0.3, 0.4)):
    return {"frame": frame, "label": label, "score": score, "box": list(box)}


class IdentityTests(unittest.TestCase):
    def test_the_id_is_not_a_list_position(self):
        """An index is only meaningful against the exact detections.json that produced the sheet."""
        a, b = det(10), det(20)
        self.assertNotEqual(verify.detection_id("s", a), verify.detection_id("s", b))

    def test_the_id_survives_floating_point_noise_from_a_rescan(self):
        """A re-scan at the same settings reproduces coordinates to noise, not bit-exactly. An
        identity that changes under a re-scan silently re-points every verdict at a different box."""
        a = det(10, box=(0.100000, 0.200000, 0.300000, 0.400000))
        b = det(10, box=(0.1000004, 0.1999996, 0.3000002, 0.3999998))
        self.assertEqual(verify.detection_id("s", a), verify.detection_id("s", b))

    def test_a_real_box_move_changes_the_id(self):
        self.assertNotEqual(verify.detection_id("s", det(10, box=(0.10, 0.2, 0.3, 0.4))),
                            verify.detection_id("s", det(10, box=(0.15, 0.2, 0.3, 0.4))))

    def test_the_same_box_in_two_films_is_two_detections(self):
        self.assertNotEqual(verify.detection_id("pos_a", det(10)), verify.detection_id("pos_b", det(10)))

    def test_the_label_is_part_of_the_identity(self):
        self.assertNotEqual(verify.detection_id("s", det(10, label="BUTTOCKS_EXPOSED")),
                            verify.detection_id("s", det(10, label="ANUS_EXPOSED")))


class CandidateSpreadTests(unittest.TestCase):
    def test_consecutive_frames_of_one_shot_are_not_twelve_judgements(self):
        """The top scores in a title are routinely consecutive sampled frames of one shot: one
        judgement repeated, which teaches a veto nothing and wastes the whole sheet."""
        dets = [det(f, score=0.9 - f * 0.001) for f in range(0, 120, 12)]      # one 10-frame shot
        dets += [det(5000, score=0.4), det(9000, score=0.35)]
        got = verify.candidates(dets, "FEMALE_BREAST_EXPOSED", per_label=4, min_frame_gap=48)
        frames = sorted(d["frame"] for d in got)
        self.assertTrue(all(b - a >= 48 for a, b in zip(frames, frames[1:])), frames)

    def test_it_still_prefers_the_higher_score_within_the_spread(self):
        dets = [det(0, score=0.3), det(1000, score=0.9), det(1001, score=0.95)]
        got = verify.candidates(dets, "FEMALE_BREAST_EXPOSED", per_label=2, min_frame_gap=48)
        self.assertEqual(sorted(d["frame"] for d in got), [0, 1001])

    def test_a_sheet_is_filled_rather_than_left_half_empty(self):
        """When the gap cannot be satisfied, a padded sheet beats a sparse one."""
        dets = [det(f, score=0.9) for f in (0, 1, 2, 3, 4, 5)]
        self.assertEqual(len(verify.candidates(dets, "FEMALE_BREAST_EXPOSED", 5, min_frame_gap=48)), 5)

    def test_other_labels_are_not_on_this_sheet(self):
        dets = [det(0), det(100, label="FACE_FEMALE"), det(200, label="MALE_GENITALIA_EXPOSED")]
        got = verify.candidates(dets, "FEMALE_BREAST_EXPOSED", 10)
        self.assertEqual([d["label"] for d in got], ["FEMALE_BREAST_EXPOSED"])

    def test_the_min_score_filter_applies(self):
        dets = [det(0, score=0.2), det(100, score=0.8)]
        self.assertEqual(len(verify.candidates(dets, "FEMALE_BREAST_EXPOSED", 10, min_score=0.5)), 1)

    def test_no_detections_is_an_empty_list_not_an_exception(self):
        self.assertEqual(verify.candidates([], "X", 5), [])
        self.assertEqual(verify.candidates(None, "X", 5), [])


class CropRectTests(unittest.TestCase):
    def test_context_is_added_on_every_edge(self):
        """Swim shorts and their absence differ mostly OUTSIDE the box, so a tight crop is ambiguous
        exactly where the judgement matters."""
        l, t, r, b = verify.crop_rect([0.4, 0.4, 0.1, 0.1], 1000, 1000, margin=0.5)
        self.assertLess(l, 400)
        self.assertGreater(r, 500)

    def test_a_tall_thin_box_gains_real_width(self):
        """Padding by the LARGER side, so a sliver does not stay a sliver."""
        l, t, r, b = verify.crop_rect([0.5, 0.2, 0.01, 0.4], 1000, 1000, margin=0.5)
        self.assertGreaterEqual(r - l, 200)

    def test_it_is_clamped_to_the_frame(self):
        l, t, r, b = verify.crop_rect([0.0, 0.0, 0.1, 0.1], 500, 400, margin=2.0)
        self.assertEqual((l, t), (0, 0))
        self.assertLessEqual(r, 500)
        self.assertLessEqual(b, 400)

    def test_a_degenerate_box_still_crops_something(self):
        """A box of a few pixels crops to nothing and the cell arrives blank with no indication why."""
        l, t, r, b = verify.crop_rect([0.5, 0.5, 0.0, 0.0], 100, 100, margin=0.0)
        self.assertGreaterEqual(r - l, 8)
        self.assertGreaterEqual(b - t, 8)

    def test_a_box_at_the_far_edge_does_not_invert(self):
        l, t, r, b = verify.crop_rect([1.0, 1.0, 0.0, 0.0], 100, 100, margin=0.0)
        self.assertLess(l, r)
        self.assertLess(t, b)


class GridTests(unittest.TestCase):
    def test_shapes(self):
        self.assertEqual(verify.grid_shape(16, 4), (4, 4))
        self.assertEqual(verify.grid_shape(6, 4), (4, 2))
        self.assertEqual(verify.grid_shape(3, 4), (3, 1))
        self.assertEqual(verify.grid_shape(0, 4), (1, 0))


class SheetTests(unittest.TestCase):
    def setUp(self):
        from PIL import Image
        self.dir = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.dir, "frames"))
        for f in (0, 100, 200):
            Image.new("RGB", (960, 540), (40, 60, 80)).save(
                os.path.join(self.dir, "frames", "%d.jpg" % f))
        with open(os.path.join(self.dir, "detections.json"), "w") as fh:
            json.dump({"detections": [det(0, score=0.7), det(100, score=0.6), det(200, score=0.5)]},
                      fh)

    def test_it_writes_a_sheet_and_reports_one_cell_per_candidate(self):
        out = os.path.join(self.dir, "sheet.jpg")
        r = verify.build_sheet(self.dir, "pos_x", "FEMALE_BREAST_EXPOSED", out, per_label=9,
                               min_frame_gap=1)
        self.assertTrue(os.path.exists(out))
        self.assertEqual(len(r["cells"]), 3)
        self.assertEqual([c["index"] for c in r["cells"]], [1, 2, 3])

    def test_cells_are_ordered_by_frame_so_the_sheet_reads_as_the_film_runs(self):
        r = verify.build_sheet(self.dir, "pos_x", "FEMALE_BREAST_EXPOSED",
                               os.path.join(self.dir, "s.jpg"), per_label=9, min_frame_gap=1)
        self.assertEqual([c["frame"] for c in r["cells"]], [0, 100, 200])

    def test_a_missing_frame_is_marked_not_skipped(self):
        """Skipping would renumber every later cell against the verdicts already written down."""
        with open(os.path.join(self.dir, "detections.json"), "w") as fh:
            json.dump({"detections": [det(0), det(999)]}, fh)
        r = verify.build_sheet(self.dir, "pos_x", "FEMALE_BREAST_EXPOSED",
                               os.path.join(self.dir, "s.jpg"), per_label=9, min_frame_gap=1)
        self.assertEqual(len(r["cells"]), 2)
        self.assertIn("missing", r["why"])

    def test_no_such_label_writes_nothing_and_says_why(self):
        r = verify.build_sheet(self.dir, "pos_x", "ANUS_EXPOSED",
                               os.path.join(self.dir, "s.jpg"))
        self.assertIsNone(r["path"])
        self.assertIn("no ANUS_EXPOSED", r["why"])

    def test_a_set_with_no_detections_file_is_reported_not_crashed(self):
        r = verify.build_sheet(tempfile.mkdtemp(), "pos_y", "FEMALE_BREAST_EXPOSED",
                               os.path.join(self.dir, "s.jpg"))
        self.assertIsNone(r["path"])
        self.assertIn("no detections.json", r["why"])


class StoreTests(unittest.TestCase):
    CELLS = [{"index": 1, "id": "aaa", "frame": 0, "score": 0.7, "box": [0, 0, 1, 1]},
             {"index": 2, "id": "bbb", "frame": 100, "score": 0.6, "box": [0, 0, 1, 1]},
             {"index": 3, "id": "ccc", "frame": 200, "score": 0.5, "box": [0, 0, 1, 1]}]

    def test_an_unjudged_index_is_absent_not_false(self):
        """'Not judged' and 'judged not nudity' are different facts. Merging them would train the
        veto to reject everything nobody got round to looking at."""
        store, n, unknown = verify.record({}, "pos_x", "FEMALE_BREAST_EXPOSED", self.CELLS,
                                          {1: True, 3: False})
        self.assertEqual(n, 2)
        self.assertEqual(set(store), {"aaa", "ccc"})
        self.assertNotIn("bbb", store)

    def test_an_index_off_the_sheet_is_reported_rather_than_invented(self):
        store, n, unknown = verify.record({}, "pos_x", "L", self.CELLS, {1: True, 99: True})
        self.assertEqual(unknown, [99])
        self.assertEqual(n, 1)

    def test_a_later_pass_overrides_an_earlier_verdict_on_the_same_box(self):
        store, _, _ = verify.record({}, "pos_x", "L", self.CELLS, {1: True})
        store, _, _ = verify.record(store, "pos_x", "L", self.CELLS, {1: False})
        self.assertFalse(store["aaa"]["true"])

    def test_it_round_trips_through_disk(self):
        d = tempfile.mkdtemp()
        p = os.path.join(d, "labels.json")
        store, _, _ = verify.record({}, "pos_x", "L", self.CELLS, {1: True, 2: False})
        verify.save_labels(p, store)
        self.assertEqual(verify.load_labels(p), store)

    def test_a_missing_or_corrupt_store_loads_empty_rather_than_raising(self):
        """A pass that dies because its own output file is half-written would lose every judgement
        made before it."""
        d = tempfile.mkdtemp()
        self.assertEqual(verify.load_labels(os.path.join(d, "nope.json")), {})
        bad = os.path.join(d, "bad.json")
        open(bad, "w").write("{not json")
        self.assertEqual(verify.load_labels(bad), {})

    def test_the_save_is_atomic(self):
        d = tempfile.mkdtemp()
        p = os.path.join(d, "labels.json")
        verify.save_labels(p, {"aaa": {"true": True}})
        self.assertFalse(os.path.exists(p + ".part"))

    def test_label_rows_are_the_only_non_weak_labels_in_the_pipeline(self):
        store = {"a": {"true": True, "label": "L1"}, "b": {"true": False, "label": "L1"},
                 "c": {"true": True, "label": "L2"}}
        self.assertEqual(verify.label_rows(store, "L1"), [("a", 1), ("b", 0)])
        self.assertEqual(len(verify.label_rows(store)), 3)


class CoverageTests(unittest.TestCase):
    def test_it_reports_set_count_because_400_judgements_over_4_films_do_not_generalise(self):
        store = {}
        for i in range(6):
            store["id%d" % i] = {"true": i % 2 == 0, "label": "FEMALE_BREAST_EXPOSED",
                                 "set": "pos_a" if i < 5 else "pos_b"}
        cov = verify.coverage(store, ["pos_a", "pos_b", "pos_c"])
        self.assertEqual(cov["FEMALE_BREAST_EXPOSED"]["sets"], 2)
        self.assertEqual(cov["FEMALE_BREAST_EXPOSED"]["true"], 3)
        self.assertEqual(cov["FEMALE_BREAST_EXPOSED"]["false"], 3)
        self.assertEqual(cov["_sets_available"], 3)

    def test_an_unjudged_label_reports_zero_rather_than_being_absent(self):
        """A label missing from the report is indistinguishable from one measured and found empty, and
        only one of those is a reason to go and judge some frames.

        REWRITTEN 2026-09-24: it asserted the row's exact dict, so adding the per-tier split broke it
        even though the guarantee held. The guarantee is that the row is PRESENT and reads zero — not
        that it has exactly three keys."""
        cov = verify.coverage({}, [])
        for lab in verify.JUDGED_LABELS:
            self.assertIn(lab, cov)
            self.assertEqual((cov[lab]["sets"], cov[lab]["true"], cov[lab]["false"]), (0, 0, 0))
            self.assertEqual(cov[lab]["by_tier"], {})


if __name__ == "__main__":
    unittest.main()


class SheetSourceTests(unittest.TestCase):
    """A sheet can be built from candidates the DETECTOR did not propose.

    Violence has no detector to propose from, so propose.py writes a proposals.json in the same shape
    and the same sheet builder lays it out. One code path, two kinds of candidate — and the judged
    verdicts land in the same store, keyed by the same identity."""

    def test_a_missing_candidate_file_names_the_file_it_looked_for(self):
        """"no detections.json" when the caller asked for proposals.json sends whoever is debugging it
        to look at the wrong thing."""
        r = verify.build_sheet(tempfile.mkdtemp(), "pos_y", "gore",
                               os.path.join(tempfile.mkdtemp(), "s.jpg"),
                               source="proposals.json")
        self.assertIsNone(r["path"])
        self.assertIn("no proposals.json", r["why"])

    def test_the_default_source_is_unchanged(self):
        r = verify.build_sheet(tempfile.mkdtemp(), "pos_y", "FEMALE_BREAST_EXPOSED",
                               os.path.join(tempfile.mkdtemp(), "s.jpg"))
        self.assertIn("no detections.json", r["why"])

    def test_a_missing_file_is_reported_without_needing_PIL(self):
        """The check runs BEFORE the PIL import. A machine that has not scanned a title should get
        "no such file", not an ImportError from a dependency the answer never needed — and this test
        is the only one in the class that can run on a machine without PIL at all."""
        import verify as v
        self.assertTrue(callable(v.build_sheet))
        r = v.build_sheet("/nonexistent-set-dir", "s", "gore", "/tmp/x.jpg", source="p.json")
        self.assertEqual(r["cells"], [])


class IndexParsingTests(unittest.TestCase):
    """Verdicts come back as numbers read off a sheet, so the numbers have to be handled exactly."""

    CELLS = [{"index": i, "id": "id%02d" % i, "frame": i * 12, "score": 0.5} for i in range(1, 13)]

    def test_ranges_parse_because_a_sheet_is_read_in_runs(self):
        got, unknown = verify.parse_indices("1,4,9-12", self.CELLS)
        self.assertEqual(got, [1, 4, 9, 10, 11, 12])
        self.assertEqual(unknown, [])

    def test_a_number_not_on_the_sheet_is_reported_rather_than_ignored(self):
        """A typo'd index on a 48-cell sheet is otherwise a verdict recorded against nothing, and the
        count printed afterwards would still look right."""
        got, unknown = verify.parse_indices("2,99", self.CELLS)
        self.assertEqual(got, [2])
        self.assertEqual(unknown, ["99"])

    def test_nonsense_is_unknown_not_zero(self):
        got, unknown = verify.parse_indices("three,4", self.CELLS)
        self.assertEqual((got, unknown), ([4], ["three"]))

    def test_a_repeated_index_is_recorded_once(self):
        self.assertEqual(verify.parse_indices("3,3,3", self.CELLS)[0], [3])

    def test_a_flipped_verdict_is_named_not_swallowed(self):
        """A re-judge is legitimate — that is what a second sheet on the same title is for — but
        flipping forty verdicts silently changes the evidence every floor in this project derives
        from."""
        store = {"id01": {"true": True, "label": "X"}, "id02": {"true": False, "label": "X"}}
        flips = verify.changed_verdicts(store, self.CELLS, {1: False, 2: False, 3: True})
        self.assertEqual(flips, [(1, True, False)])

    def test_a_first_verdict_is_not_a_change(self):
        self.assertEqual(verify.changed_verdicts({}, self.CELLS, {1: True}), [])


class JudgingCliTests(unittest.TestCase):
    """The judging loop as a command line, against a real rendered sheet.

    It did not exist, and two separate pieces of work were blocked on the same absence: the nudity
    calibration is stale because its 363 judgements predate the person-crop tier and re-judging needs a
    sheet, and the violence probe has never been trained because judging proposed frames needs the same
    one. Built and failing the way the other real-pixel tests here are."""

    @classmethod
    def setUpClass(cls):
        cls.made, cls.why = True, ""
        try:
            from PIL import Image
            cls.tmp = tempfile.mkdtemp()
            cls.set_dir = os.path.join(cls.tmp, "pos_film")
            os.makedirs(os.path.join(cls.set_dir, "frames"))
            dets = []
            for i, f in enumerate(range(0, 720, 60)):
                Image.new("RGB", (640, 360), (60, 40, 40)).save(
                    os.path.join(cls.set_dir, "frames", "%d.jpg" % f))
                dets.append({"frame": f, "label": "BUTTOCKS_EXPOSED", "score": 0.4 + 0.02 * i,
                             "box": [0.3, 0.3, 0.2, 0.2]})
                # An anatomical label, which exists to locate a person and can never be a finding.
                dets.append({"frame": f, "label": "FACE_FEMALE", "score": 0.9,
                             "box": [0.1, 0.1, 0.1, 0.1]})
            cls.dets = dets
            with open(os.path.join(cls.set_dir, "detections.json"), "w") as fh:
                json.dump({"detections": dets}, fh)
        except Exception as e:
            cls.made, cls.why = False, "%s: %s" % (type(e).__name__, e)

    @classmethod
    def tearDownClass(cls):
        if getattr(cls, "tmp", None):
            shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        if not self.made:
            self.fail("could not build the scan fixture: %s" % self.why)
        # A store PER TEST. Sharing one path let an earlier test's writes satisfy a later test's
        # assertion, which is how a test that checks "nothing was written" passes while something was.
        self.store = os.path.join(self.tmp, "store_%s.json" % self.id().rsplit(".", 1)[-1])
        self.sheet = os.path.join(self.set_dir, "sheet_pos_film_BUTTOCKS_EXPOSED.jpg")

    def _sheet(self, *extra):
        rc = verify.main(["sheet", self.set_dir, "--per-label", "6"] + list(extra))
        self.assertEqual(rc, 0)
        return self.sheet

    def test_the_default_store_is_the_evidence_checked_into_this_repo(self):
        """engine/judged_labels.json IS the project's only frame-level ground truth. A judging pass
        landing in ~/.expurgate instead would leave the repo's copy diverging from what was actually
        looked at, with every number derived from it quietly out of date."""
        self.assertTrue(verify.DEFAULT_STORE.endswith(os.path.join("engine", "judged_labels.json")))

    def test_no_sheet_is_spent_on_a_label_that_can_never_be_a_finding(self):
        """FACE_FEMALE locates a person; putting it in front of somebody spends attention to learn
        nothing. It is on the detections and must not get a sheet unless it is asked for by name."""
        self._sheet()
        made = sorted(n for n in os.listdir(self.set_dir)
                      if n.startswith("sheet_") and n.endswith(".jpg"))
        self.assertEqual(made, ["sheet_pos_film_BUTTOCKS_EXPOSED.jpg"])
        verify.main(["sheet", self.set_dir, "--label", "FACE_FEMALE", "--per-label", "2"])
        self.assertTrue(os.path.exists(os.path.join(self.set_dir, "sheet_pos_film_FACE_FEMALE.jpg")))

    def test_the_cell_index_resolves_a_number_to_a_detection_identity(self):
        """Not to a position in a list. Re-running a scan at a different floor renumbers everything,
        which is the entire reason detection_id exists — and an index would then silently re-point
        every verdict at a different box."""
        self._sheet()
        doc, why = verify.load_cells(self.sheet)
        self.assertEqual(why, "ok")
        first = doc["cells"][0]
        match = [d for d in self.dets if d["frame"] == first["frame"]
                 and d["label"] == "BUTTOCKS_EXPOSED"][0]
        self.assertEqual(first["id"], verify.detection_id("pos_film", match))

    def test_an_index_nobody_named_stays_UNJUDGED(self):
        """The load-bearing rule of the whole store: "nobody looked at this" and "somebody looked and
        it was not nudity" are different facts, and merging them would train a veto to reject whatever
        nobody got round to."""
        self._sheet()
        rc = verify.main(["record", self.sheet, "--true", "1", "--false", "2",
                          "--store", self.store])
        self.assertEqual(rc, 0)
        store = verify.load_labels(self.store)
        self.assertEqual(len(store), 2)

    def test_rest_false_is_opt_in_and_covers_the_sheet(self):
        self._sheet()
        verify.main(["record", self.sheet, "--true", "1,3", "--rest-false", "--store", self.store])
        store = verify.load_labels(self.store)
        self.assertEqual(len(store), 6)
        self.assertEqual(sum(1 for v in store.values() if v["true"]), 2)

    def test_an_index_off_the_sheet_refuses_and_writes_nothing(self):
        """The safe assumption when one number is wrong is that the person was reading a different
        sheet, so the rest of the line is suspect too."""
        self._sheet()
        rc = verify.main(["record", self.sheet, "--true", "99", "--store", self.store])
        self.assertEqual(rc, 1)
        self.assertFalse(os.path.exists(self.store))

    def test_naming_an_index_both_ways_refuses(self):
        self._sheet()
        rc = verify.main(["record", self.sheet, "--true", "2", "--false", "2",
                          "--store", self.store])
        self.assertEqual(rc, 1)
        self.assertFalse(os.path.exists(self.store))

    def test_a_dry_run_writes_nothing(self):
        self._sheet()
        rc = verify.main(["record", self.sheet, "--true", "1", "--rest-false",
                          "--store", self.store, "--dry-run"])
        self.assertEqual(rc, 0)
        self.assertFalse(os.path.exists(self.store))

    def test_a_sheet_with_no_cell_index_cannot_be_judged(self):
        """A sheet built by something that did not write an index has numbers that resolve to nothing.
        Guessing would attach verdicts to whatever detections happen to be there now."""
        self._sheet()
        os.unlink(verify.cells_path(self.sheet))
        rc = verify.main(["record", self.sheet, "--true", "1", "--store", self.store])
        self.assertEqual(rc, 1)

    def test_a_second_pass_re_judges_the_same_detection_rather_than_adding_one(self):
        """The identity is the detection, so judging the same sheet twice corrects the record instead
        of doubling it — which is what makes a re-judge on a new detector possible at all."""
        self._sheet()
        verify.main(["record", self.sheet, "--true", "1", "--rest-false", "--store", self.store])
        before = len(verify.load_labels(self.store))
        verify.main(["record", self.sheet, "--false", "1", "--store", self.store])
        after = verify.load_labels(self.store)
        self.assertEqual(len(after), before)
        self.assertEqual(sum(1 for v in after.values() if v["true"]), 0)

    def test_coverage_reports_titles_as_well_as_counts(self):
        """400 judgements over 4 films is a different claim from 400 over 300, and only the second
        generalises."""
        self._sheet()
        verify.main(["record", self.sheet, "--true", "1", "--rest-false", "--store", self.store])
        self.assertEqual(verify.main(["coverage", "--store", self.store]), 0)
        cov = verify.coverage(verify.load_labels(self.store), ["pos_film"])
        self.assertEqual(cov["BUTTOCKS_EXPOSED"]["sets"], 1)
        self.assertEqual(cov["BUTTOCKS_EXPOSED"]["true"], 1)

    def test_a_concept_is_not_filtered_out_by_a_list_of_nudity_labels(self):
        """JUDGED_LABELS says which of NudeNet's eighteen are worth a person's time. It has nothing to
        say about `gore`, which is a concept, and filtering on it alone dropped a proposals file's only
        label — or worse, kept the nudity labels in a mixed file and lost the gore silently."""
        import json as _json
        mixed = os.path.join(self.set_dir, "proposals.json")
        with open(mixed, "w") as fh:
            _json.dump({"detections": [
                {"frame": 0, "label": "gore", "score": 0.7, "box": [0, 0, 1, 1]},
                {"frame": 60, "label": "gore", "score": 0.6, "box": [0, 0, 1, 1]},
                {"frame": 120, "label": "BUTTOCKS_EXPOSED", "score": 0.5, "box": [0, 0, 1, 1]},
                {"frame": 180, "label": "FACE_FEMALE", "score": 0.9, "box": [0, 0, 1, 1]}]}, fh)
        out = os.path.join(self.tmp, "mixed")
        rc = verify.main(["sheet", self.set_dir, "--source", "proposals.json", "--out", out,
                          "--per-label", "2"])
        self.assertEqual(rc, 0)
        made = sorted(n for n in os.listdir(out) if n.endswith(".jpg"))
        self.assertIn("sheet_pos_film_gore.jpg", made)
        self.assertIn("sheet_pos_film_BUTTOCKS_EXPOSED.jpg", made)
        self.assertNotIn("sheet_pos_film_FACE_FEMALE.jpg", made)


class TierProvenanceTests(unittest.TestCase):
    """Which view of the frame saw a detection, carried all the way into the judged store.

    THE WHOLE REASON TO RE-JUDGE ANYTHING is that the detector changed: every judgement in the store
    today was made on a whole frame letterboxed to 640 px, and a person-crop tier now runs NudeNet at
    native resolution on each person. Without this field a re-judging pass could be done in full and
    still not answer the question it was done for, because the new evidence would be pooled invisibly
    with the old."""

    CELLS = [{"index": 1, "id": "a", "frame": 0, "score": 0.9, "box": [], "tier": "person"},
             {"index": 2, "id": "b", "frame": 12, "score": 0.8, "box": []}]

    def test_the_tier_reaches_the_store(self):
        store, _r, _u = verify.record({}, "pos_x", "BUTTOCKS_EXPOSED", self.CELLS,
                                      {1: True, 2: False})
        self.assertEqual(store["a"]["tier"], "person")

    def test_an_untagged_detection_reads_as_the_whole_frame(self):
        """Absent means "frame", which is what every judgement made before the tier existed was — so
        the 363 already in the store keep meaning exactly what they meant."""
        store, _r, _u = verify.record({}, "pos_x", "BUTTOCKS_EXPOSED", self.CELLS,
                                      {1: True, 2: False})
        self.assertEqual(store["b"]["tier"], "frame")
        self.assertEqual(verify.coverage({"z": {"label": "BUTTOCKS_EXPOSED", "true": True}},
                                         [])["BUTTOCKS_EXPOSED"]["by_tier"], {"frame": {"true": 1,
                                                                                       "false": 0}})

    def test_coverage_keeps_the_tiers_apart(self):
        """A pooled count is how the new evidence would disappear into the old. 12 true out of 15 on
        person crops and 47 out of 201 on whole frames are different claims about the same detector."""
        store, _r, _u = verify.record({}, "pos_x", "BUTTOCKS_EXPOSED", self.CELLS,
                                      {1: True, 2: False})
        cov = verify.coverage(store, ["pos_x"])["BUTTOCKS_EXPOSED"]
        self.assertEqual(cov["by_tier"], {"person": {"true": 1, "false": 0},
                                          "frame": {"true": 0, "false": 1}})
        self.assertEqual((cov["true"], cov["false"]), (1, 1))

    def test_a_sheet_carries_the_tier_from_the_detection_it_showed(self):
        """The cell index is what the verdict is applied against, so the tier has to be in it — the
        detections file is not re-read at record time and could have been re-scanned since."""
        from PIL import Image
        d = tempfile.mkdtemp()
        os.makedirs(os.path.join(d, "frames"))
        Image.new("RGB", (320, 180), (30, 30, 30)).save(os.path.join(d, "frames", "0.jpg"))
        with open(os.path.join(d, "detections.json"), "w") as fh:
            json.dump({"detections": [{"frame": 0, "label": "BUTTOCKS_EXPOSED", "score": 0.7,
                                       "box": [0.2, 0.2, 0.3, 0.3], "tier": "person"}]}, fh)
        rep = verify.build_sheet(d, "pos_x", "BUTTOCKS_EXPOSED", os.path.join(d, "s.jpg"))
        self.assertEqual(rep["cells"][0]["tier"], "person")
        shutil.rmtree(d, ignore_errors=True)

    def test_the_tier_line_reads_as_a_sentence(self):
        self.assertEqual(verify._tier_text({"frame": {"true": 47, "false": 154},
                                            "person": {"true": 12, "false": 3}}),
                         "frame 47/154, person 12/3")
        self.assertEqual(verify._tier_text({}), "-")


class JudgeProvenanceTests(unittest.TestCase):
    """Who looked. Every judgement before 2026-10-05 was Adam's eyes; from then some are Claude's,
    and a store that cannot tell them apart lets a model's reading pass as ground truth."""

    CELLS = [{"index": 1, "id": "a", "frame": 10, "score": 0.5, "tier": "tile"},
             {"index": 2, "id": "b", "frame": 20, "score": 0.6, "tier": "person"}]

    def test_the_default_judge_is_human(self):
        store, _n, _u = verify.record({}, "s", "L", self.CELLS, {1: True})
        self.assertEqual(store["a"]["judge"], "human")

    def test_a_claude_judgement_says_so(self):
        store, _n, _u = verify.record({}, "s", "L", self.CELLS, {1: True, 2: False}, judge="claude")
        self.assertEqual({store["a"]["judge"], store["b"]["judge"]}, {"claude"})

    def test_a_record_from_before_the_field_existed_reads_as_human(self):
        store = {"old": {"true": True, "set": "s", "label": "L", "tier": "frame"}}
        cov = verify.coverage(store, ["s"], labels=["L"])["L"]
        self.assertEqual(cov["by_judge"], {"human": {"true": 1, "false": 0}})

    def test_coverage_keeps_the_two_judges_apart(self):
        store, _n, _u = verify.record({}, "s", "L", self.CELLS[:1], {1: True})
        store, _n, _u = verify.record(store, "s", "L", self.CELLS[1:], {2: False}, judge="claude")
        cov = verify.coverage(store, ["s"], labels=["L"])["L"]
        self.assertEqual(cov["by_judge"], {"human": {"true": 1, "false": 0},
                                           "claude": {"true": 0, "false": 1}})


class ZoomTests(unittest.TestCase):
    """Judging-grade renders. A contact sheet cell is for finding; this is for deciding."""

    def test_a_whole_frame_candidate_renders_the_whole_frame(self):
        self.assertEqual(verify.zoom_rect([0, 0, 1, 1], 3840, 1600), (0, 0, 3840, 1600))

    def test_a_small_box_gets_three_times_its_size_in_context(self):
        x0, y0, x1, y1 = verify.zoom_rect([0.5, 0.5, 0.1, 0.1], 1000, 1000)
        self.assertEqual((x1 - x0, y1 - y0), (300, 300))
        self.assertEqual(((x0 + x1) // 2, (y0 + y1) // 2), (550, 550))

    def test_a_tiny_box_still_gets_a_quarter_of_the_frame(self):
        """A crop that is all skin cannot be told from any other crop that is all skin."""
        x0, y0, x1, y1 = verify.zoom_rect([0.5, 0.5, 0.005, 0.005], 3840, 1600)
        self.assertEqual(y1 - y0, 400)

    def test_a_box_at_the_edge_is_clamped_not_shifted(self):
        x0, y0, x1, y1 = verify.zoom_rect([0.0, 0.0, 0.1, 0.1], 1000, 1000)
        self.assertEqual((x0, y0), (0, 0))
        self.assertLessEqual(x1, 1000)

    def test_it_renders_from_the_detail_stream_when_there_is_one(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("PIL unavailable")
        d = tempfile.mkdtemp()
        try:
            for sub, size, colour in (("frames", (64, 36), (255, 0, 0)), ("detail", (384, 160), (0, 0, 255))):
                os.makedirs(os.path.join(d, sub))
                Image.new("RGB", size, colour).save(os.path.join(d, sub, "12.jpg"))
            out = os.path.join(d, "z.jpg")
            path, missing = verify.build_zoom(d, [{"index": 1, "frame": 12, "score": 0.5,
                                                  "box": [0, 0, 1, 1]}], out, width=200)
            self.assertEqual((path, missing), (out, 0))
            with Image.open(out) as im:
                r, g, b = im.convert("RGB").getpixel((100, 40))
            self.assertGreater(b, r, "the detail frame (blue), not the inference frame (red)")
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_a_missing_frame_is_counted_not_fatal(self):
        try:
            import PIL  # noqa: F401
        except ImportError:
            self.skipTest("PIL unavailable")
        d = tempfile.mkdtemp()
        try:
            path, missing = verify.build_zoom(d, [{"index": 1, "frame": 99, "score": 0.1,
                                                  "box": [0.1, 0.1, 0.2, 0.2]}],
                                              os.path.join(d, "z.jpg"))
            self.assertEqual(missing, 1)
            self.assertTrue(os.path.exists(path))
        finally:
            shutil.rmtree(d, ignore_errors=True)


class TitleIdentityTests(unittest.TestCase):
    """Which FILM, as distinct from which scan of it. Two scans of one episode must count once."""

    CELLS = [{"index": 1, "id": "a", "frame": 1, "score": 0.5}]

    def test_title_defaults_to_the_set(self):
        store, _n, _u = verify.record({}, "pos_x", "L", self.CELLS, {1: True})
        self.assertEqual(store["a"]["title"], "pos_x")

    def test_an_explicit_title_is_kept(self):
        store, _n, _u = verify.record({}, "slice", "L", self.CELLS, {1: True}, title="fp123")
        self.assertEqual(store["a"]["title"], "fp123")

    def test_a_scan_dir_with_a_map_is_titled_by_its_fingerprint(self):
        d = tempfile.mkdtemp()
        try:
            os.makedirs(os.path.join(d, "maps"))
            open(os.path.join(d, "maps", "123-abc.json"), "w").write("{}")
            self.assertEqual(verify.title_of(d), "123-abc")
            self.assertEqual(verify.title_of(d, override="x"), "x")
            self.assertIsNone(verify.title_of(tempfile.gettempdir() + "/no-such-scan"))
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_two_scans_of_one_film_count_as_one_title(self):
        import floors
        store = {"a": {"label": "L", "score": 0.5, "true": True, "set": "slice", "title": "fp"},
                 "b": {"label": "L", "score": 0.6, "true": True, "set": "full", "title": "fp"},
                 "c": {"label": "L", "score": 0.7, "true": True, "set": "other"}}
        _by, titles, _n = floors.judged_store_rows(store)
        self.assertEqual(len(set(titles["L"])), 2)
