"""A step of the scan that failed is not a wrong file (pass1.run, on a real small film).

Live-caught by reading 2026-12-29: with the filters chosen before the scan, which every film has since
2026-12-27, a whisper that died or a VidAngel that did not answer ended in "could not be confirmed for
this file". The runner reads that as a wrong version and deletes the download, up to 46 GB, and what had
really gone wrong was said nowhere."""
import os
import shutil
import subprocess
import tempfile
import threading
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

    def test_a_scan_stopped_in_its_picture_goes_on_where_it_was(self):
        """Deactivated, or ended for an AI session, in the longest step it has: what was decoded is kept."""
        out, abort, asked = tempfile.mkdtemp(dir=self.d), threading.Event(), []
        decode = pass1.frames_mod._decode

        def one(cmd, *a, **kw):
            asked.append(cmd)
            if len(asked) == 3:
                abort.set()
            return decode(cmd, *a, **kw)

        def scan(abort=None):
            with mock.patch.object(pass1.frames_mod, "_decode", side_effect=one), \
                    mock.patch.object(pass1.frames_mod, "PIECE_SECONDS", 1):
                return pass1.run(self.src, out_dir=out, skip_asr=True, skip_detect=True, skip_faces=True,
                                 use_vidangel=False, abort=abort)
        sm, report = scan(abort)
        self.assertIsNone(sm)
        self.assertTrue(report.get("cancelled"), report)
        first = len(asked)
        sm, report = scan()
        self.assertIsNotNone(sm, report)
        self.assertEqual(report["stages"]["extract"]["frames"], 8)
        films = [c for c in asked if self.src in c]
        self.assertLess(len(films) - first, 3, "it began again")
        self.assertEqual(len({next(x for x in c if x.endswith("%d.jpg")) for c in films}), 4)
        self.assertEqual(report["stages"]["structure"]["scored_frames"], 95)

    def test_a_finished_decode_with_a_file_gone_is_made_again(self):
        """Noted as finished, it was never looked at: without its pictures the film failed at every
        further Start, and without its cuts it was one shot from end to end (bug read 2026-12-29)."""
        out = tempfile.mkdtemp(dir=self.d)

        def scan():
            return pass1.run(self.src, out_dir=out, skip_asr=True, skip_detect=True, skip_faces=True,
                             use_vidangel=False)
        self.assertIsNotNone(scan()[0])
        frames = os.path.join(out, "frames")
        for gone in (os.path.join(frames, sorted(os.listdir(frames))[3]), os.path.join(out, "cuts.txt"),
                     os.path.join(out, "crop.txt"), os.path.join(out, "proxy.mp4")):
            os.unlink(gone)
            sm, report = scan()
            self.assertIsNotNone(sm, report)
            self.assertFalse(report["stages"]["extract"]["reused"], gone)
            self.assertTrue(os.path.exists(gone))
        self.assertTrue(scan()[1]["stages"]["extract"]["reused"])

    def test_the_map_says_which_word_stands_in_a_muted_words_place(self):
        """And whose wording a line gets (plan.silly, plan.wording): the setting, or the level's own."""
        out = tempfile.mkdtemp(dir=self.d)
        for tier, plan, silly, wording in (("G", None, True, "G"), ("G", {"set": {"silly": False}}, False, "G"), ("PG", None, False, "PG"),
                                           ("PG", {"set": {"silly": True, "wording": "PG-13"}}, True, "PG-13")):
            sm, report = pass1.run(self.src, out_dir=out, tier=tier, plan=plan, skip_asr=True, skip_detect=True, skip_faces=True, use_vidangel=False)
            self.assertIsNotNone(sm, report)
            self.assertEqual((sm["tier"], sm["silly"], sm["wording"]), (tier, silly, wording), plan)

    def test_a_film_whose_pictures_are_uneven_is_refused_before_its_decode(self):
        """Every black screen and mute is placed by counting pictures. It took the whole decode to learn
        it, 22 minutes of a film, and the reason was "first pts [0, 12, 24, 36] with stride 12"."""
        whole = os.path.join(self.d, "Whole (2012).mkv")
        subprocess.run([versions.FFMPEG, "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=24:d=15",
                        "-c:v", "libx265", "-preset", "ultrafast", "-pix_fmt", "yuv420p10le", "-x265-params",
                        "log-level=error", whole], check=True)
        for lost, early in (("lt(t,8)+gte(t,9)", True), ("not(eq(n,180))", False)):
            path = os.path.join(self.d, "Uneven (2012).mkv")
            subprocess.run([versions.FFMPEG, "-v", "error", "-y", "-i", whole, "-vf", "select='%s'" % lost,
                            "-fps_mode", "passthrough", "-c:v", "libx265", "-preset", "ultrafast",
                            "-pix_fmt", "yuv420p10le", "-x265-params", "log-level=error", path], check=True)
            with mock.patch.object(pass1.frames_mod, "extract",
                                   side_effect=pass1.frames_mod.extract) as decode:
                sm, report = pass1.run(path, out_dir=tempfile.mkdtemp(dir=self.d), skip_asr=True,
                                       skip_detect=True, skip_faces=True, use_vidangel=False)
            self.assertIsNone(sm)
            self.assertIn("not evenly spaced", report["error"])
            self.assertEqual(decode.call_count, 0 if early else 1, "after the decode")

    def test_the_join_is_told_which_slots_were_heard_again(self):
        """Without it no word marked twice is ever answered (vidalign.join_language)."""
        class Joined(Exception):
            pass
        row = {"window": (1.0, 3.0), "kinds": frozenset(("fuck",)), "family": None, "written": None,
               "remark": None, "stretch": False, "ends": [(1.0, 3.0)], "events": [], "leaf_id": 61, "tag_id": 5}
        with mock.patch.object(pass1.vidalign, "open_join", return_value={"events": [], "tags": [], "fit": {}}), \
                mock.patch.object(pass1.vidalign, "rejection", return_value=None), \
                mock.patch.object(pass1.vidalign, "lean", return_value=True), \
                mock.patch.object(pass1.vidalign, "unheard_rows", return_value=([row], [0])), \
                mock.patch.object(pass1.asr, "transcribe_window", return_value=([], "heard")), \
                mock.patch.object(pass1.vidalign, "join_language", side_effect=Joined) as join:
            with self.assertRaises(Joined):
                self.scan(([], "heard"), {})
        self.assertEqual(join.call_args[1].get("listened"), {(1.0, 3.0)})


if __name__ == "__main__":
    unittest.main()
