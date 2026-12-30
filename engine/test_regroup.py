"""Re-deriving from cache. The property under test throughout is that a threshold change must be
cheap in compute and expensive in nothing else — least of all in decisions already made."""

import json
import os
import shutil
import tempfile
import unittest

import regroup
import segmap


CAL = {"schema": 1, "labels": {
    "FEMALE_BREAST_EXPOSED": {"verdict": "mask", "floor": 0.60},
    "MALE_GENITALIA_EXPOSED": {"verdict": "off", "floor": None},
}}


def a_map(tier="PG", moments=None):
    sm = segmap.new_map("fp1", "A Film.mkv", 600.0, "24000/1001", 3840, 2160)
    sm["media"]["total_frames"] = 14400
    sm["media"]["active_area"] = (3840, 2160, 0, 0)
    sm["shots"] = [[0, 14400]]
    sm["tier"] = tier
    sm["moments"] = moments or []
    return sm


def a_doc(rows):
    return {"stride": 12, "detections": [
        {"frame": f, "label": lb, "score": sc, "box": [0.3, 0.3, 0.3, 0.3]} for f, lb, sc in rows]}


class RederiveTests(unittest.TestCase):
    DETS = [(f, "FEMALE_BREAST_EXPOSED", 0.50) for f in range(0, 120, 12)]

    def test_a_calibrated_floor_removes_moments_without_touching_the_detector(self):
        """0.50 clears the built-in 0.24 and fails the calibrated 0.60."""
        sm = a_map()
        plain, _ = regroup.rederive(sm, a_doc(self.DETS))
        self.assertTrue(plain)
        calibrated, _ = regroup.rederive(sm, a_doc(self.DETS), cal=CAL)
        self.assertEqual(calibrated, [])

    def test_an_off_label_disappears_entirely(self):
        sm = a_map()
        d = a_doc([(f, "MALE_GENITALIA_EXPOSED", 0.9) for f in range(0, 120, 12)])
        self.assertTrue(regroup.rederive(sm, d)[0])
        self.assertEqual(regroup.rederive(sm, d, cal=CAL)[0], [])

    def test_re_deriving_at_a_stricter_tier_changes_what_gates(self):
        """Covered nudity does not count at PG and does at G."""
        d = a_doc([(f, "FEMALE_BREAST_COVERED", 0.8) for f in range(0, 120, 12)])
        _pg, s_pg = regroup.rederive(a_map("PG"), d)
        _g, s_g = regroup.rederive(a_map("G"), d, tier="G")
        self.assertEqual(s_pg["gating_after"], 0)
        self.assertGreater(s_g["gating_after"], 0)

    def test_language_moments_are_carried_through_not_dropped(self):
        """They come from the transcript and the lexicon, neither of which this tool loads. A
        version that rebuilt every moment would drop them silently."""
        lang = segmap.new_moment("L1", "language", "profanity", 900, 940, 0, severity=3)
        lang["decision"] = "mute"
        sm = a_map(moments=[lang])
        out, stats = regroup.rederive(sm, a_doc(self.DETS))
        kept = [m for m in out if m["category"] == "language"]
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0]["decision"], "mute")
        self.assertEqual(stats["language_kept"], 1)

    def test_a_human_decision_survives_the_re_derivation(self):
        sm = a_map()
        first, _ = regroup.rederive(sm, a_doc(self.DETS))
        first[0]["decision"] = "black_box"
        first[0]["decision_source"] = "me"
        sm["moments"] = first
        out, stats = regroup.rederive(sm, a_doc(self.DETS))
        self.assertEqual(stats["decisions_carried"], 1)
        self.assertEqual(out[0]["decision"], "black_box")

    def test_a_decision_that_finds_no_home_is_COUNTED_not_silently_lost(self):
        """`dropped` is how much of Adam's review a threshold change just cost him, and a silent
        zero would let a config tweak quietly discard an evening of work."""
        sm = a_map()
        first, _ = regroup.rederive(sm, a_doc(self.DETS))
        first[0]["decision"] = "black_box"
        first[0]["decision_source"] = "me"
        sm["moments"] = first
        _out, stats = regroup.rederive(sm, a_doc(self.DETS), cal=CAL)   # 0.50 < 0.60, moment gone
        self.assertEqual(stats["decisions_dropped"], 1)

    def test_a_profile_decision_is_not_counted_as_lost_review(self):
        """The profile is re-applied every derivation, so it was never Adam's work to lose."""
        d = a_doc([(f, "FEMALE_BREAST_COVERED", 0.8) for f in range(0, 120, 12)])
        sm = a_map()
        first, _ = regroup.rederive(sm, d)
        self.assertEqual(first[0]["decision_source"], "profile")
        sm["moments"] = first
        _out, stats = regroup.rederive(sm, d, cal=CAL)
        self.assertEqual(stats["decisions_dropped"], 0)

    def test_a_map_with_no_shots_still_re_derives(self):
        sm = a_map()
        sm["shots"] = []
        out, _ = regroup.rederive(sm, a_doc(self.DETS))
        self.assertTrue(out)


class CacheTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_a_film_that_was_never_scanned_says_so(self):
        doc, why = regroup.cached_detections(self.d)
        self.assertIsNone(doc)
        self.assertIn("has not been scanned", why)

    def test_a_corrupt_cache_is_a_reason_not_an_exception(self):
        open(os.path.join(self.d, "detections.json"), "w").write("{nope")
        self.assertIsNone(regroup.cached_detections(self.d)[0])

    def test_a_cache_with_no_detection_list_is_refused(self):
        with open(os.path.join(self.d, "detections.json"), "w") as fh:
            json.dump({"stride": 12}, fh)
        doc, why = regroup.cached_detections(self.d)
        self.assertIsNone(doc)
        self.assertIn("no detection list", why)


class CliTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.map = os.path.join(self.d, "map.json")
        self.work = os.path.join(self.d, "work")
        os.makedirs(self.work)
        sm = a_map()
        first, _ = regroup.rederive(sm, a_doc([(f, "FEMALE_BREAST_EXPOSED", 0.50)
                                               for f in range(0, 120, 12)]))
        first[0]["decision"] = "black_box"
        first[0]["decision_source"] = "me"
        sm["moments"] = first
        segmap.save(sm, self.map)
        with open(os.path.join(self.work, "detections.json"), "w") as fh:
            json.dump(a_doc([(f, "FEMALE_BREAST_EXPOSED", 0.50) for f in range(0, 120, 12)]), fh)
        self.cal = os.path.join(self.d, "calibration.json")
        with open(self.cal, "w") as fh:
            json.dump(CAL, fh)

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_it_reports_without_writing_by_default(self):
        before = open(self.map).read()
        rc = regroup.main([self.map, "--work-dir", self.work, "--state-dir", self.d])
        self.assertEqual(rc, 0)
        self.assertEqual(open(self.map).read(), before)

    def test_it_REFUSES_to_write_when_decisions_would_be_lost(self):
        """"Re-derive and lose four hours of review" and "re-derive and lose nothing" must not be
        the same keystroke."""
        before = open(self.map).read()
        rc = regroup.main([self.map, "--work-dir", self.work, "--state-dir", self.d, "--write"])
        self.assertEqual(rc, 2)
        self.assertEqual(open(self.map).read(), before)

    def test_it_writes_when_told_the_loss_is_acceptable(self):
        rc = regroup.main([self.map, "--work-dir", self.work, "--state-dir", self.d,
                           "--write", "--max-dropped", "5"])
        self.assertEqual(rc, 0)
        sm, _ = segmap.load(self.map)
        self.assertEqual([m for m in sm["moments"] if m["category"] != "language"], [])

    def test_a_film_filtered_by_vidangels_list_is_never_re_derived(self):
        """Its scenes and whole-slot mutes are in no detection and no transcript: a map written
        from those alone would play them."""
        with open(self.map) as f:
            sm = json.load(f)
        sm["moments"].append({"id": "m0999", "category": "language", "start_frame": 10, "end_frame": 190,
                              "decision": "mute", "vidangel": {"tags": [7], "slot": True}})
        before = json.dumps(sm)
        with open(self.map, "w") as f:
            f.write(before)
        rc = regroup.main([self.map, "--work-dir", self.work, "--state-dir", self.d, "--relang",
                           "--write", "--max-dropped", "99"])
        with open(self.map) as f:
            self.assertEqual((rc, f.read()), (1, before))

    def test_an_unscanned_film_exits_nonzero(self):
        self.assertEqual(regroup.main([self.map, "--work-dir", self.d,
                                       "--state-dir", self.d]), 1)


class RederiveShotsTests(unittest.TestCase):
    """Shots come from a cached score file too, and leaving them out of this tool was a hole in its
    own guarantee. It mattered immediately: natural_threshold was fixed after it declared a
    52-minute film to have 2 cuts and 3 shots, and without this the only way to apply that fix to a
    map already on disk was to re-scan the film."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.sm = a_map()
        # metadata=print shape: an integer pts against a 1/1000 base, plus the scene score.
        rows = []
        for i in range(400):
            pts = i * 100
            score = 9.0 if i % 40 == 0 else 0.02
            rows.append("frame:%d pts:%d pts_time:%.3f\nlavfi.scd.score=%.3f"
                        % (i, pts, pts / 1000.0, score))
        with open(os.path.join(self.d, "cuts.txt"), "w") as fh:
            fh.write("\n".join(rows))

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_shots_are_re_derived_from_the_cached_scores(self):
        sh, why = regroup.rederive_shots(self.sm, self.d)
        self.assertIsNotNone(sh, why)
        self.assertGreater(len(sh), 1)
        self.assertIn("cached score", why)

    def test_the_shots_cover_the_film_contiguously(self):
        sh, _why = regroup.rederive_shots(self.sm, self.d)
        self.assertEqual(sh[0][0], 0)
        self.assertEqual(sh[-1][1], self.sm["media"]["total_frames"])
        self.assertTrue(all(sh[i][1] == sh[i + 1][0] for i in range(len(sh) - 1)))

    def test_a_missing_score_file_leaves_the_shots_alone(self):
        sh, why = regroup.rederive_shots(self.sm, tempfile.mkdtemp())
        self.assertIsNone(sh)
        self.assertIn("no cached scene scores", why)

    def test_a_map_with_no_rate_or_frame_count_is_refused(self):
        sm = a_map()
        sm["media"]["rate"] = "0/0"
        self.assertIsNone(regroup.rederive_shots(sm, self.d)[0])
        sm = a_map()
        sm["media"]["total_frames"] = 0
        self.assertIsNone(regroup.rederive_shots(sm, self.d)[0])


class RederiveLanguageTests(unittest.TestCase):
    """The single flagged word on the first real film had a mute span of 15.2 seconds because of a
    DTW mis-alignment. The cap that fixes it lives in asr.py, and without re-derivation the only
    way to apply it to a map already on disk was to re-transcribe."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.sm = a_map()
        self.sm["shots"] = [[0, 14400]]

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def _transcript(self, segs):
        with open(os.path.join(self.d, "transcript.json"), "w") as fh:
            json.dump({"transcription": segs}, fh)

    def _seg(self, text, start_ms, end_ms):
        return {"text": text, "offsets": {"from": start_ms, "to": end_ms},
                "tokens": [{"text": " " + w, "t_dtw": (start_ms // 10) + i * 20, "p": 0.9,
                            "offsets": {"from": start_ms + i * 30, "to": start_ms + (i + 1) * 30}}
                           for i, w in enumerate(text.split())]}

    def test_language_is_re_derived_from_the_cached_transcript(self):
        # "fuck", not "damn": damn is severity 1 and the PG profanity floor is 2, so a damn fixture
        # tests that the tier works rather than that re-derivation does.
        self._transcript([self._seg("oh fuck it", 1000, 2000)])
        got, why = regroup.rederive_language(self.sm, self.d)
        self.assertIsNotNone(got, why)
        self.assertTrue(any(m["category"] == "language" for m in got))

    def test_a_word_no_subtitle_says_is_there_as_well(self):
        self._transcript([self._seg("the girl was naked there", 1000, 2000)])
        got, why = regroup.rederive_language(self.sm, self.d)
        self.assertEqual([m["text"] for m in got], ["naked"], why)

    def test_a_missing_transcript_leaves_the_existing_mutes_alone(self):
        """Losing a reviewed mute to a missing file would be the expensive direction."""
        got, why = regroup.rederive_language(self.sm, tempfile.mkdtemp())
        self.assertIsNone(got)
        self.assertIn("no cached transcript", why)

    def test_an_unreadable_transcript_leaves_them_alone_too(self):
        with open(os.path.join(self.d, "transcript.json"), "w") as fh:
            fh.write("{not json")
        self.assertIsNone(regroup.rederive_language(self.sm, self.d)[0])

    def test_the_report_names_what_it_dropped_and_capped(self):
        segs = [self._seg("looped line here", i * 1000, i * 1000 + 900) for i in range(10)]
        segs.append(self._seg("oh fuck it", 20000, 21000))
        self._transcript(segs)
        _got, why = regroup.rederive_language(self.sm, self.d)
        self.assertIn("looped segment", why)
