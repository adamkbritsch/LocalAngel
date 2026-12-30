"""diskroom: does one film fit on the disk the engine works on."""
import os
import shutil
import tempfile
import unittest

import diskroom

GIB = 2 ** 30


class NeedTests(unittest.TestCase):
    def test_a_film_needs_room_for_itself_and_its_picture_twice(self):
        """The download, the pieces of the picture and the edition made of them, and the working files of the sound."""
        self.assertEqual(diskroom.need_gb(50 * GIB, 40 * GIB), 50 + 2 * 40 + diskroom.WORKING_GB)

    def test_a_picture_nobody_could_measure_is_the_whole_file(self):
        for junk in (None, 0, -5, True, "40", 51 * GIB):
            self.assertEqual(diskroom.need_gb(50 * GIB, junk), 3 * 50 + diskroom.WORKING_GB, repr(junk))

    def test_what_was_measured_fits_inside_what_is_asked_for(self):
        """2026-12-29, Pulp Fiction: 43.0 GiB, its pieces 33.5, the edition 30.7 and 6.6 of working files."""
        self.assertGreaterEqual(diskroom.need_gb(46171607292, 43846820354), 43.0 + 33.5 + 30.7 + 6.6)

    def test_a_size_that_is_not_known_has_no_need(self):
        for junk in (None, 0, -1, True, "47400494055", []):
            self.assertIsNone(diskroom.need_gb(junk), repr(junk))


class VerdictTests(unittest.TestCase):
    def test_a_film_that_fits_starts(self):
        self.assertEqual(diskroom.verdict(159.0, 49 * GIB), (True, ""))
        self.assertEqual(diskroom.verdict(160.0, 50 * GIB), (True, ""), "exactly enough is enough")
        self.assertEqual(diskroom.verdict(140.0, 50 * GIB, picture=40 * GIB), (True, ""))

    def test_a_film_that_does_not_fit_is_told_both_numbers(self):
        ok, why = diskroom.verdict(76.4, 63 * GIB, picture=58 * GIB)
        self.assertFalse(ok)
        self.assertEqual(why, "needs 113 GB more room on the Ally: this film is 63 GB and takes 189 GB while it is made, "
                              "with 76 GB free")

    def test_what_the_film_already_holds_counts_toward_it(self):
        self.assertEqual(diskroom.verdict(40.0, 50 * GIB, held=130.0), (True, ""))
        ok, why = diskroom.verdict(20.0, 50 * GIB, held=130.0)
        self.assertFalse(ok)
        self.assertIn("needs 10 GB more room", why)

    def test_a_disk_that_was_not_read_is_not_a_refusal(self):
        self.assertEqual(diskroom.verdict(None, 50 * GIB), (True, ""))

    def test_a_size_that_was_not_read_is_not_a_refusal(self):
        self.assertEqual(diskroom.verdict(1.0, None), (True, ""))


class _Stat(object):
    def __init__(self, blocks, size):
        self.f_bavail, self.f_frsize = blocks, size


class FreeTests(unittest.TestCase):
    def test_it_is_what_this_user_may_still_write(self):
        self.assertEqual(diskroom.free_gb("/", statvfs=lambda p: _Stat(196 * 262144, 4096)), 196.0)

    def test_a_folder_not_made_yet_asks_the_one_above_it(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        asked = []
        diskroom.free_gb(os.path.join(tmp, "scratch", "in"),
                         statvfs=lambda p: asked.append(p) or _Stat(1, 1))
        self.assertEqual(asked, [tmp])

    def test_a_disk_that_cannot_be_read_gives_no_answer(self):
        def broken(p):
            raise OSError("stale handle")
        self.assertIsNone(diskroom.free_gb("/", statvfs=broken))


class SettleTests(unittest.TestCase):
    """A deleted file's room is not free until the disk has written the deletion down
    (live-caught 2026-12-27 on the Ally's btrfs: 6 GB deleted read as 0 GB regained for 31 s,
    and as all 6 GB 0.08 s after a sync)."""

    def test_it_asks_the_disk_to_finish(self):
        calls = []
        self.assertTrue(diskroom.settle(sync=lambda: calls.append(1)))
        self.assertEqual(calls, [1])

    def test_a_disk_that_cannot_be_asked_is_an_answer_not_an_error(self):
        def broken():
            raise OSError("no")
        self.assertFalse(diskroom.settle(sync=broken))


class HeldTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def _file(self, rel, nbytes):
        p = os.path.join(self.tmp, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(b"\0" * nbytes)
        return p

    def test_a_file_and_a_whole_folder_are_added_up(self):
        src = self._file("in/a.mkv", 3000)
        self._file("pass2/f1/masked.hevc", 2000)
        self._file("pass2/f1/segments/seg0000.hevc", 1000)
        got = diskroom.held_gb([src, os.path.join(self.tmp, "pass2", "f1")])
        self.assertAlmostEqual(got * GIB, 6000, places=3)

    def test_what_is_not_there_counts_nothing(self):
        self.assertEqual(diskroom.held_gb([os.path.join(self.tmp, "nope.mkv"),
                                           os.path.join(self.tmp, "pass2", "nope")]), 0)
        self.assertEqual(diskroom.held_gb(None), 0)


class FullTests(unittest.TestCase):
    """MEASURED 2026-12-29 on a disk too small for the film: ffmpeg and mkvmerge say so in the middle
    of a page of text, Python raises, and x265 says nothing at all and exits 0 with half a file."""

    def test_a_tool_that_says_so_is_believed(self):
        for why in ("segment 2 (copy): copy failed: [vost#0:0/copy @ 0xa] Error submitting a packet to "
                    "the muxer: No space left on device",
                    "OSError: [Errno 28] No space left on device: '/s/masked.hevc.part'",
                    "mux failed: Error: An exception occurred when writing the destination file. The drive may "
                    "be full. Exception details: reading from/writing to the file error; No space left to "
                    "write to"):
            said = diskroom.full(why, 9.0)
            self.assertIn("is full (9.0 GB free)", said)
            self.assertIn("is kept", said)

    def test_one_that_does_not_is_known_by_the_disk(self):
        self.assertIn("(0.3 GB free)", diskroom.full("segment 4: 90 of 1440 frames", 0.3))
        self.assertEqual(diskroom.full("segment 4: 90 of 1440 frames", 60.0), "")
        self.assertEqual(diskroom.full("segment 4: 90 of 1440 frames", None), "")
        self.assertIn("is full. What", diskroom.full("No space left on device", None))
        self.assertEqual(diskroom.full("", 60.0), "")


if __name__ == "__main__":
    unittest.main()
