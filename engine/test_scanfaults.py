"""A step of the scan that failed is not a wrong file (pass1.run, on a real small film).

Live-caught by reading 2026-12-29: with the filters chosen before the scan, which every film has since
2026-12-27, a whisper that died or a VidAngel that did not answer ended in "could not be confirmed for
this file". The runner reads that as a wrong version and deletes the download, up to 46 GB, and what had
really gone wrong was said nowhere."""
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import pass1
import versions
import vidangel


class ScanFaultTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = tempfile.mkdtemp()
        cls.src = os.path.join(cls.d, "Film (2011).mkv")
        subprocess.run([versions.FFMPEG, "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=24:d=4",
                        "-f", "lavfi", "-i", "sine=r=48000:d=4", "-c:v", "libx265", "-preset", "ultrafast",
                        "-pix_fmt", "yuv420p10le", "-x265-params", "log-level=error", "-c:a", "ac3",
                        cls.src], check=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.d)

    def scan(self, heard, info):
        """(map, report, how often VidAngel was asked) with whisper answering `heard`."""
        out = tempfile.mkdtemp(dir=self.d)
        with mock.patch.object(pass1.asr, "transcribe", return_value=heard), \
                mock.patch.object(pass1.wordplace, "place",
                                  return_value={"asked": 0, "placed": 0, "why": ""}), \
                mock.patch.object(pass1.vidalign, "fetch_timeline", return_value=(None, info)) as asked:
            sm, report = pass1.run(self.src, out_dir=out, plan={"tier": "PG"})
        return sm, report, asked.call_count

    def test_a_transcript_that_could_not_be_made_says_so_and_costs_no_download(self):
        sm, report, asked = self.scan((None, "whisper exited -6"), {"reason": "never asked"})
        self.assertIsNone(sm)
        self.assertIn("whisper exited -6", report["error"])
        self.assertNotIn("rejected", report)
        self.assertEqual(asked, 0, "nothing can be checked without it")

    def test_a_list_nobody_answered_for_costs_no_download_either(self):
        why = vidangel.UNREACHABLE + " (timed out)"
        sm, report, _asked = self.scan(([], "heard"), {"reason": why})
        self.assertIsNone(sm)
        self.assertIn(why, report["error"])
        self.assertNotIn("rejected", report)

    def test_a_title_vidangel_does_not_carry_is_still_refused_for_good(self):
        sm, report, _asked = self.scan(([], "heard"), {"reason": "no match on VidAngel"})
        self.assertIsNone(sm)
        self.assertEqual(report["rejected"], "vidangel")


if __name__ == "__main__":
    unittest.main()
