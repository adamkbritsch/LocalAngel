"""The final check's frames. Each test names the wrong picture or the wrong number it prevents."""

import os
import shutil
import tempfile
import unittest

import finalcheck as fc


class CommandTests(unittest.TestCase):
    def test_keeps_every_other_frame_at_native_size(self):
        cmd = fc.build_dense_command("ffmpeg", "in.mkv", "out/%d.jpg", hdr=False)
        graph = cmd[cmd.index("-filter_complex") + 1]
        self.assertIn("select='not(mod(n,2))'", graph)
        self.assertNotIn("scale", graph, "a scale would throw away the resolution the check is for")

    def test_hdr_is_tonemapped_like_the_scan_and_sdr_is_not(self):
        hdr = fc.build_dense_command("ffmpeg", "in.mkv", "o/%d.jpg", hdr=True)
        sdr = fc.build_dense_command("ffmpeg", "in.mkv", "o/%d.jpg", hdr=False)
        self.assertIn("tonemap=tonemap=hable", hdr[hdr.index("-filter_complex") + 1])
        self.assertNotIn("tonemap", sdr[sdr.index("-filter_complex") + 1])

    def test_the_download_format_follows_the_bit_depth(self):
        ten = fc.build_dense_command("ffmpeg", "i", "o", False, pix_fmt="yuv420p10le")
        eight = fc.build_dense_command("ffmpeg", "i", "o", False, pix_fmt="yuv420p")
        self.assertIn("format=p010le", ten[ten.index("-filter_complex") + 1])
        self.assertIn("format=nv12", eight[eight.index("-filter_complex") + 1])

    def test_numbered_by_ordinal_from_zero_not_by_pts(self):
        cmd = fc.build_dense_command("ffmpeg", "i", "o/%d.jpg", False)
        self.assertNotIn("-frame_pts", cmd, "MKV pts are milliseconds, not frames")
        self.assertEqual(cmd[cmd.index("-start_number") + 1], "0")
        self.assertEqual(cmd[cmd.index("-fps_mode") + 1], "passthrough")

    def test_software_decode_has_no_hwdownload(self):
        cmd = fc.build_dense_command("ffmpeg", "i", "o", False, hwaccel=False)
        self.assertNotIn("hwdownload", cmd[cmd.index("-filter_complex") + 1])
        self.assertNotIn("-hwaccel", cmd)


class CountTests(unittest.TestCase):
    def test_expected_count_includes_frame_zero(self):
        self.assertEqual(fc.expected_count(87332, 2), 43666)
        self.assertEqual(fc.expected_count(70009, 2), 35005)
        self.assertEqual(fc.expected_count(0, 2), 0)

    def test_one_frame_of_slack_and_no_more(self):
        self.assertTrue(fc.count_ok(43665, 43666))
        self.assertFalse(fc.count_ok(43600, 43666))
        self.assertFalse(fc.count_ok(0, 0))


class NamingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.out = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)
        shutil.rmtree(self.out, ignore_errors=True)

    def test_ordinals_become_source_frames(self):
        for k in (0, 1, 2, 10):
            open(os.path.join(self.tmp, "%d.jpg" % k), "w").close()
        self.assertEqual(fc.name_by_source(self.tmp, self.out, 2), 4)
        self.assertEqual(sorted(os.listdir(self.out)), ["0.jpg", "2.jpg", "20.jpg", "4.jpg"])

    def test_a_gap_stays_a_gap_instead_of_shifting_later_frames(self):
        for k in (0, 2):
            open(os.path.join(self.tmp, "%d.jpg" % k), "w").close()
        fc.name_by_source(self.tmp, self.out, 2)
        self.assertEqual(sorted(os.listdir(self.out)), ["0.jpg", "4.jpg"])

    def test_stray_files_are_left_alone(self):
        open(os.path.join(self.tmp, "notes.txt"), "w").close()
        self.assertEqual(fc.name_by_source(self.tmp, self.out, 2), 0)

    def test_complete_only_with_a_manifest(self):
        self.assertFalse(fc.is_complete(self.out))
        with open(os.path.join(self.out, fc.MANIFEST), "w") as f:
            f.write('{"frames": 3}')
        self.assertTrue(fc.is_complete(self.out))


if __name__ == "__main__":
    unittest.main()
