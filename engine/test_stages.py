"""A part-sent edition is either finished or taken away, whoever stopped it and when."""

import os
import shutil
import tempfile
import unittest
from unittest import mock

import cancel
import pass2
import stages
import transfer


class RecordTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.path = stages.path_for(self.d)

    def test_what_was_begun_is_known_until_it_is_ended(self):
        stages.begin(self.path, "/M/a {edition-Filtered PG}.mkv", "f1")
        stages.begin(self.path, "/M/b {edition-Filtered G}.mkv", "f2")
        stages.end(self.path, "/M/a {edition-Filtered PG}.mkv")
        stages.end(self.path, "/M/never.mkv")
        self.assertEqual(stages.load(self.path), {"/M/b {edition-Filtered G}.mkv": "f2"})

    def test_a_record_that_cannot_be_read_is_an_empty_one(self):
        self.assertEqual(stages.load(self.path), {})
        with open(self.path, "w") as f:
            f.write("[1, 2")
        self.assertEqual(stages.load(self.path), {})

    def test_whose_is_left_over(self):
        doc = {"/M/a PG.mkv": "f1", "/M/a G.mkv": "f1", "/M/b.mkv": "f2"}
        self.assertEqual(stages.left(doc, {"f1"}), ["/M/b.mkv"])
        self.assertEqual(stages.left(doc, set()), sorted(doc))
        self.assertEqual(stages.others(doc, "/M/a G.mkv", "f1"), ["/M/a PG.mkv"])

    def test_a_stage_that_could_not_be_reached_stays_written_down(self):
        for f in ("/M/a.mkv", "/M/b.mkv"):
            stages.begin(self.path, f, "f")
        said = stages.discard(self.path, ["/M/a.mkv", "/M/b.mkv"],
                              drop=lambda f: (f == "/M/a.mkv", "the NAS said so"))
        self.assertEqual([ok for _f, ok, _w in said], [True, False])
        self.assertEqual(stages.load(self.path), {"/M/b.mkv": "f"})


class ShippingTests(unittest.TestCase):
    """pass2._ship writes the stage down before the first byte and strikes it off at the end."""

    FINAL = "/MediaVolume3/Filtered/a {edition-Filtered PG}.mkv"

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.path = stages.path_for(self.d)
        self.out = os.path.join(self.d, "a {edition-Filtered PG}.mkv")
        open(self.out, "w").close()
        self.during = None

    def ship(self, answer, abort=None, dropped=None):
        import streamgate

        def upload(*_a, **_kw):
            self.during = stages.load(self.path)
            return answer
        with mock.patch.object(transfer, "upload", upload), \
                mock.patch.object(transfer, "discard_stage",
                                  lambda f: (dropped.append(f) or True, "gone")), \
                mock.patch.object(streamgate, "wait_for_no_stream", return_value=True):
            return pass2._ship(self.out, "/MediaVolume3/Filtered/", abort, {"stages": {}},
                               {"fingerprint": "f1"}, stages_file=self.path)

    def test_a_finished_upload_leaves_nothing_written_down(self):
        self.assertIsNone(self.ship((True, self.FINAL, "uploaded")))
        self.assertEqual(self.during, {self.FINAL: "f1"})
        self.assertEqual(stages.load(self.path), {})

    def test_a_failed_one_is_kept_and_says_it_was_the_upload(self):
        failed = self.ship((False, self.FINAL, "upload failed: timed out"))
        self.assertTrue(failed["upload_failed"])
        self.assertEqual(stages.load(self.path), {self.FINAL: "f1"})

    def test_so_is_a_stopped_one(self):
        abort = cancel.token("/Media/stopped.mkv")
        self.addCleanup(cancel.release, "/Media/stopped.mkv")
        abort.set()
        failed = self.ship((False, self.FINAL, "aborted mid-upload"), abort=abort)
        self.assertTrue(failed["cancelled"])
        self.assertNotIn("upload_failed", failed)
        self.assertEqual(stages.load(self.path), {self.FINAL: "f1"})

    def test_another_edition_of_the_film_takes_the_first_ones_stage_away(self):
        stages.begin(self.path, "/MediaVolume3/Filtered/a {edition-Filtered G}.mkv", "f1")
        stages.begin(self.path, "/MediaVolume3/Filtered/b {edition-Filtered G}.mkv", "f2")
        dropped = []
        self.ship((True, self.FINAL, "uploaded"), dropped=dropped)
        self.assertEqual(dropped, ["/MediaVolume3/Filtered/a {edition-Filtered G}.mkv"])
        self.assertEqual(list(stages.load(self.path)),
                         ["/MediaVolume3/Filtered/b {edition-Filtered G}.mkv"])


if __name__ == "__main__":
    unittest.main()
