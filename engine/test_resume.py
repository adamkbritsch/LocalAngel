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


if __name__ == "__main__":
    unittest.main()
