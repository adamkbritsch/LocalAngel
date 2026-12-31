"""filehead: what a film on the NAS is, from its first megabytes, so that one the app cannot make is refused before its download."""
import os
import random
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import filehead
import probe
import transfer
import versions


@unittest.skipUnless(all(shutil.which(t) or os.path.exists(t) for t in (versions.FFMPEG, versions.FFPROBE, versions.MKVMERGE)), "needs the real tools")
class WhyNotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, cls.d, True)
        cls.films = {}
        for name, args in (("plain.mkv", ()), ("late.mp4", ()), ("early.mp4", ("-movflags", "+faststart")), ("old.avi", ()), ("stream.ts", ()),
                           ("woven.mkv", ("-x264-params", "tff=1", "-flags", "+ilme+ildct", "-vf", "setfield=tff")), ("full.mkv", ("-pix_fmt", "yuvj420p"))):
            cls.films[name] = os.path.join(cls.d, name)
            subprocess.run([versions.FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=25:d=12", "-f", "lavfi", "-i", "sine=d=12",
                            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "ac3"] + list(args) + [cls.films[name]], check=True)

    def setUp(self):
        p = mock.patch.object(filehead, "HEAD", 100 * 1024)
        p.start()
        self.addCleanup(p.stop)
        self.work = tempfile.mkdtemp(dir=self.d)

    def ask(self, name, size=None, there=None):
        """why_not of one of the films, of which `there` bytes are on the NAS."""
        self.asked, path = 0, self.films[name]
        size = size or there or os.path.getsize(path)

        def read(offset, length):
            self.asked += length
            with open(path, "rb") as f:
                f.seek(offset)
                return f.read(max(0, min(length, size - offset)))
        return filehead.why_not(read, size, name, self.work)

    def test_a_film_the_app_can_make_is_not_refused_and_only_its_head_is_read(self):
        for name in ("plain.mkv", "late.mp4", "early.mp4"):
            self.assertIsNone(self.ask(name), name)
            self.assertGreater(os.path.getsize(self.films[name]), 3 * filehead.HEAD, "the test's film is too small to say anything")
            self.assertLess(self.asked, 1.5 * filehead.HEAD, name)

    def test_what_the_render_would_refuse_is_refused_here_with_the_same_words(self):
        for name, word in (("old.avi", "an AVI"), ("stream.ts", "a transport stream"), ("woven.mkv", "interlaced"), ("full.mkv", "full range")):
            j = probe.probe(self.films[name])
            ok, why, _c = probe.picture_verdict(probe.video_stream(j), j.get("format"))
            self.assertFalse(ok, name)
            self.assertIn(word, why)
            self.assertEqual(self.ask(name), why, name)

    def test_a_file_that_is_cut_short_says_so_itself(self):
        for name in ("plain.mkv", "late.mp4", "early.mp4"):
            whole = os.path.getsize(self.films[name])
            why = self.ask(name, there=whole - 2000)
            self.assertIn("cut short", why or "", name)
        self.assertIn("still being copied", why)

    def test_a_length_the_file_does_not_know_is_no_shortage(self):
        """A film written to a pipe names no length: all ones."""
        live = os.path.join(self.d, "live.mkv")
        self.films["live.mkv"] = live
        with open(live, "wb") as f:
            subprocess.run([versions.FFMPEG, "-v", "error", "-i", self.films["plain.mkv"], "-c", "copy", "-f", "matroska", "-"], stdout=f, check=True)
        self.assertIsNone(self.ask("live.mkv"))

    def test_one_without_a_length_that_breaks_off_is_known_by_its_last_minute(self):
        """8 GB of a film of 2:41 (2026-12-30): written to a pipe that broke. Its scan would have taken it for a short film."""
        self.test_a_length_the_file_does_not_know_is_no_shortage()
        whole = os.path.getsize(self.films["live.mkv"])
        with mock.patch.object(filehead, "GONE_S", 2):
            self.assertIsNone(self.ask("live.mkv"))
            why = self.ask("live.mkv", there=whole // 2) or ""
            self.assertIn("cut short", why)
            self.assertIn("lasts 0:00:12", why)
            self.assertTrue(any("ends at 0:00:0%d" % s in why for s in (3, 4, 5, 6, 7)), why)
        self.assertIsNone(self.ask("live.mkv", there=whole // 2), "so little missing is no proof")

    def test_what_cannot_be_read_is_not_refused(self):
        def away(offset, length):
            raise OSError("the NAS is away")
        self.assertIsNone(filehead.why_not(away, 10 ** 9, "a.mkv", self.work))
        self.assertIsNone(filehead.why_not(lambda o, n: b"\0" * n, 10 ** 6, "a.mkv", self.work))
        self.assertIsNone(filehead.why_not(lambda o, n: b"", 10 ** 6, "a.mp4", self.work))
        noise = random.Random(5).getrandbits(8 * 10 ** 6).to_bytes(10 ** 6, "big")
        self.assertIsNone(filehead.why_not(lambda o, n: noise[o:o + n], 10 ** 6, "a.mp4", self.work))

    def test_letters_that_are_no_box_do_not_make_a_film_cut_short(self):
        noise = b"\x7f\xff\xff\xffAb3d" + b"\x99" * 4000
        self.assertIsNone(filehead.why_not(lambda o, n: noise[o:o + n], len(noise), "a.mp4", self.work))
        film = b"".join((8 + n).to_bytes(4, "big") + kind + b"\0" * n for kind, n in ((b"ftyp", 16), (b"moov", 200), (b"mdat", 5000)))
        for whole, kinds in ((film, 3), (film + b"Somebody wrote a line behind it.", 3)):
            boxes = filehead._boxes(lambda o, n, whole=whole: whole[o:o + n], whole[:64], len(whole))
            self.assertEqual((len(boxes), boxes[-1][1] + boxes[-1][2]), (kinds, len(film)))
        cut = film[:4000]
        self.assertIn("cut short", filehead.why_not(lambda o, n: cut[o:o + n], len(cut), "a.mp4", self.work))

    def test_nothing_is_left_behind_and_the_stand_in_ends_where_the_head_does(self):
        """As long as the film it was a hole of 25 GB, and ffprobe read through all of it when the head was not enough for it:
        half a minute a film (2026-12-30)."""
        seen = []
        real = probe.probe

        def look(path, **kw):
            seen.append(os.stat(path))
            return real(path, **kw)
        with mock.patch.object(probe, "probe", look):
            self.assertIsNone(self.ask("plain.mkv", size=80 * 10 ** 9))
        self.assertEqual(seen[0].st_size, filehead.HEAD)
        self.assertEqual(os.listdir(self.work), [])

    def test_the_nas_is_read_by_ranges_and_an_unknown_size_is_no_refusal(self):
        path, ranges = self.films["old.avi"], []

        def read(remote, offset, length, abort=None, on_wait=None):
            ranges.append((remote, abort, on_wait))
            with open(path, "rb") as f:
                f.seek(offset)
                return f.read(length)
        with mock.patch.object(transfer, "_read_range", read), mock.patch.object(transfer, "size", lambda *a, **k: os.path.getsize(path)):
            self.assertIn("an AVI", transfer.unusable("/Media/old.avi", self.work, abort="A", on_wait="W"))
        self.assertEqual(set(ranges), {("/Media/old.avi", "A", "W")})
        with mock.patch.object(transfer, "size", lambda *a, **k: None):
            self.assertIsNone(transfer.unusable("/Media/old.avi", self.work))


if __name__ == "__main__":
    unittest.main()
