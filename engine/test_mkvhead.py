"""mkvhead: how big a film's picture is, read from two short pieces of the file."""
import os
import shutil
import subprocess
import tempfile
import unittest

import mkvhead
import versions


@unittest.skipUnless(all(shutil.which(t) or os.path.exists(t) for t in (versions.FFMPEG, versions.MKVMERGE)), "needs the real tools")
class PictureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, cls.d, True)
        cls.raw, cls.film, cls.bare = [os.path.join(cls.d, n) for n in ("v.hevc", "film.mkv", "bare.mkv")]
        sound = os.path.join(cls.d, "a.ac3")
        subprocess.run([versions.FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=25:d=4", "-c:v", "libx265",
                        "-x265-params", "log-level=error", "-f", "hevc", cls.raw], check=True)
        subprocess.run([versions.FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "sine=d=4", "-c:a", "ac3", sound], check=True)
        # The sound first, as in The Odyssey: the picture is found by what it is, not by where it stands.
        subprocess.run([versions.MKVMERGE, "-q", "-o", cls.film, sound, cls.raw], check=True)
        subprocess.run([versions.MKVMERGE, "-q", "--disable-track-statistics-tags", "-o", cls.bare, sound, cls.raw], check=True)

    def ask(self, path, size=None, read=None):
        self.asked = []

        def of_the_file(offset, length):
            self.asked.append((offset, length))
            with open(path, "rb") as f:
                f.seek(offset)
                return f.read(length)
        return mkvhead.picture_bytes(read or of_the_file, size or os.path.getsize(path))

    def test_it_is_what_the_file_says_of_its_picture(self):
        got, raw = self.ask(self.film), os.path.getsize(self.raw)
        self.assertLess(abs(got - raw), raw * 0.05, (got, raw))
        self.assertLessEqual(len(self.asked), 2)
        self.assertLessEqual(max(n for _o, n in self.asked), mkvhead.TAGS_MOST)

    def test_a_file_that_does_not_say_is_not_guessed_at(self):
        self.assertIsNone(self.ask(self.bare))
        self.assertIsNone(self.ask(self.raw), "no Matroska file")

    def test_a_number_that_cannot_be_true_is_none(self):
        self.assertIsNone(self.ask(self.film, size=1000), "a picture larger than the file")

    def test_whatever_comes_back_is_an_answer_and_never_an_error(self):
        with open(self.film, "rb") as f:
            whole = f.read()
        for cut in range(0, 6000, 7):
            self.ask(self.film, read=lambda o, n, cut=cut: whole[o:o + n][:cut])
            self.ask(self.film, read=lambda o, n, cut=cut: whole[o:o + n][:cut] + os.urandom(64) + whole[o:o + n][cut + 64:])

        def broken(offset, length):
            raise OSError("the NAS is away")
        self.assertIsNone(self.ask(self.film, read=broken))


if __name__ == "__main__":
    unittest.main()
