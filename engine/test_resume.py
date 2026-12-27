"""Resume (user-dictated 2026-10-07: a restarted app started a scan from the beginning). Each test names
the work it would have thrown away."""

import os
import shutil
import tempfile
import unittest

import resume


class StageRecordTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_a_finished_stage_is_reused_for_the_same_file_and_settings_only(self):
        resume.done(self.d, "fp1", "extract", {"stride": 12})
        self.assertTrue(resume.reusable(self.d, "fp1", "extract", {"stride": 12}))
        self.assertFalse(resume.reusable(self.d, "fp2", "extract", {"stride": 12}), "another file")
        self.assertFalse(resume.reusable(self.d, "fp1", "extract", {"stride": 6}), "other settings")

    def test_re_extracting_forgets_what_was_built_on_the_old_frames(self):
        for st in ("extract", "transcribe", "detect"):
            resume.done(self.d, "fp1", st, {})
        resume.forget(self.d, "extract")
        self.assertFalse(resume.reusable(self.d, "fp1", "detect", {}))
        self.assertFalse(resume.reusable(self.d, "fp1", "transcribe", {}))

    def test_re_transcribing_keeps_a_detection_that_never_read_the_transcript(self):
        """2 h 42 min of detection on Drive must not be thrown away for a 6-minute transcript."""
        resume.done(self.d, "fp1", "detect", {})
        resume.done(self.d, "fp1", "transcribe", {})
        resume.forget(self.d, "transcribe")
        self.assertTrue(resume.reusable(self.d, "fp1", "detect", {}))

    def test_tuples_and_lists_compare_equal_after_a_reload(self):
        resume.done(self.d, "fp1", "subtitles", {"tracks": [(6, "pgs", "full")]})
        self.assertTrue(resume.reusable(self.d, "fp1", "subtitles", {"tracks": [[6, "pgs", "full"]]}))


class EmbeddingsOnDiskTests(unittest.TestCase):
    def test_vectors_are_reused_only_for_the_same_frames_and_revision(self):
        import json
        import pass1
        d = tempfile.mkdtemp()
        npz = os.path.join(d, "embeddings.npz")
        open(npz, "wb").close()
        with open(npz + ".json", "w") as f:
            json.dump({"count": 12057, "revision": 2}, f)
        self.assertTrue(pass1._embeddings_on_disk(npz, 2, 12057))
        self.assertFalse(pass1._embeddings_on_disk(npz, 3, 12057))
        self.assertFalse(pass1._embeddings_on_disk(npz, 2, 12000))
        shutil.rmtree(d, ignore_errors=True)

class DetectionsWindowsTests(unittest.TestCase):
    """The windows a scoped detections.json ran on (2026-12-26, Saw): a scoped result and a
    full-timeline one can share stride and frames count, and only the doc says which it is."""

    def test_windows_must_match_what_this_run_would_ask(self):
        import json
        import pass1
        d = tempfile.mkdtemp()

        def write(doc):
            p = os.path.join(d, "d.json")
            with open(p, "w") as f:
                json.dump(doc, f)
            return p

        doc = {"stride": 12, "frames": 10, "tiers": {"persons": False},
               "windows": [[100, 200]], "detections": []}
        p = write(doc)
        self.assertTrue(pass1._detections_on_disk(p, 12, 10, False, None, windows=[(100, 200)]))
        self.assertFalse(pass1._detections_on_disk(p, 12, 10, False, None),
                         "a full-timeline run must not adopt a scoped result")
        self.assertFalse(pass1._detections_on_disk(p, 12, 10, False, None, windows=[(100, 201)]))
        doc2 = dict(doc)
        del doc2["windows"]
        p2 = write(doc2)
        self.assertTrue(pass1._detections_on_disk(p2, 12, 10, False, None),
                        "a doc with no windows key is a full-run result")
        self.assertFalse(pass1._detections_on_disk(p2, 12, 10, False, None, windows=[(100, 200)]))
        self.assertFalse(pass1._detections_on_disk(os.path.join(d, "nope.json"), 12, 10, False, None))
        shutil.rmtree(d, ignore_errors=True)


class PreDetectTimelineTests(unittest.TestCase):
    """The scoped-detect pass fetches the timeline BEFORE detection. The helper must never raise:
    a failed fetch degrades the scan to full-timeline detection, it must not kill it."""

    def setUp(self):
        import pass1
        self.pass1 = pass1

    def _patch(self, module, name, value):
        old = getattr(module, name)
        setattr(module, name, value)
        self.addCleanup(setattr, module, name, old)

    def test_an_episode_path_goes_to_the_episode_chain(self):
        got = []
        self._patch(self.pass1.series, "parse_path",
                    lambda p: {"show": "Severance", "year": 2022, "season": 1, "ep": "S01E02"})
        self._patch(self.pass1.vidangel, "timeline_for_episode",
                    lambda *a: (got.append(a) or ({"tags": []}, None)))
        tl, why = self.pass1._pre_detect_timeline("/Media/TV/x.mkv", 2700.0)
        self.assertIsNone(why)
        self.assertEqual(tl, {"tags": []})
        self.assertEqual(got, [("Severance", 2022, 1, "S01E02")])

    def test_a_season_without_an_episode_number_never_fetches(self):
        self._patch(self.pass1.series, "parse_path",
                    lambda p: {"show": "Freaks and Geeks", "year": 1999, "season": 2, "ep": None})
        self._patch(self.pass1.vidangel, "timeline_for_episode",
                    lambda *a: (_ for _ in ()).throw(AssertionError("must not reach the network")))
        tl, why = self.pass1._pre_detect_timeline("/Media/TV/Fraggle Rock (1987)/s02/one.mkv", 1350.0)
        self.assertIsNone(tl)
        self.assertEqual(why, "season known but episode number missing")

    def test_a_film_path_goes_to_the_title_chain(self):
        got = []
        self._patch(self.pass1.series, "parse_path", lambda p: None)
        self._patch(self.pass1.vidangel, "timeline_for",
                    lambda *a: (got.append(a) or ({"tags": []}, None)))
        tl, why = self.pass1._pre_detect_timeline(
            "/MediaVolume3/Movies/Drive (2011)/Drive (2011) [2160p].mkv", 1000.0)
        self.assertIsNone(why)
        self.assertEqual(tl, {"tags": []})
        self.assertEqual(got, [("Drive", 2011, 1000.0)])

    def test_an_unparseable_path_degrades_with_a_reason(self):
        self._patch(self.pass1.series, "parse_path", lambda p: None)
        tl, why = self.pass1._pre_detect_timeline("/media/movie.mkv", 100.0)
        self.assertIsNone(tl)
        self.assertEqual(why, "no title/year in source path")

    def test_a_raising_fetcher_degrades_to_a_reason(self):
        self._patch(self.pass1.series, "parse_path",
                    lambda p: {"show": "X", "year": 2020, "season": 1, "ep": "S01E01"})

        def boom(*a, **k):
            raise RuntimeError("boom")

        self._patch(self.pass1.vidangel, "timeline_for_episode", boom)
        tl, why = self.pass1._pre_detect_timeline("/Media/TV/x.mkv", 100.0)
        self.assertIsNone(tl)
        self.assertEqual(why, "vidangel fetch failed: boom")

    def test_never_raises_on_any_source(self):
        self._patch(self.pass1.series, "parse_path", lambda p: None)
        for junk in (None, "", 42, "/media/movie.mkv"):
            tl, why = self.pass1._pre_detect_timeline(junk, 100.0)
            self.assertIsNone(tl)
            self.assertEqual(why, "no title/year in source path")


if __name__ == "__main__":
    unittest.main()
