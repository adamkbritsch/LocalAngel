"""Tests for the subtitle reader's worker: which reader a machine gets, what Tesseract is handed,
and that a machine with no reader says so in one line instead of dying on an import."""

import contextlib
import io
import json
import os
import tempfile
import unittest
from unittest import mock

import run_ocr

FONTS = ("/System/Library/Fonts/Helvetica.ttc", "/System/Library/Fonts/Supplemental/Arial.ttf",
         "/usr/share/fonts/google-noto/NotoSans-Regular.ttf",
         "/usr/share/fonts/liberation-sans-fonts/LiberationSans-Regular.ttf",
         "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans.ttf")


def _tesseract():
    try:
        return run_ocr.TesseractReader()
    except OSError:
        return None


def _bitmap(text, path):
    """A subtitle bitmap the way engine/pgs.write_pngs leaves one: mid-grey text with a paler
    outline on white, cropped to the ink."""
    from PIL import Image, ImageDraw, ImageFont
    font = next((ImageFont.truetype(f, 44) for f in FONTS if os.path.exists(f)), None)
    if font is None:
        return False
    left, top, right, bottom = font.getbbox(text)
    im = Image.new("L", (right - left + 4, bottom - top + 4), 255)
    ImageDraw.Draw(im).text((2 - left, 2 - top), text, font=font, fill=112,
                            stroke_width=1, stroke_fill=200)
    im.save(path)
    return True


class _Fake(object):
    name, version, revision = "fake", "Fake 1", "Fake 1"

    def __init__(self, answers):
        self.answers, self.closed = dict(answers), False

    def read(self, path):
        got = self.answers[os.path.basename(path)]
        if isinstance(got, Exception):
            raise got
        return got

    def close(self):
        self.closed = True


def _run(argv, reader=None, opener=None):
    out = io.StringIO()
    opener = opener or (lambda name, custom, revision: reader)
    with mock.patch.object(run_ocr, "open_reader", side_effect=opener), \
            contextlib.redirect_stdout(out):
        code = run_ocr.main(argv)
    return code, out.getvalue().splitlines()


class PickTests(unittest.TestCase):
    def test_a_mac_reads_with_vision_and_everything_else_with_tesseract(self):
        self.assertEqual(run_ocr.pick("darwin"), "vision")
        self.assertEqual(run_ocr.pick("linux"), "tesseract")
        self.assertEqual(run_ocr.pick("win32"), "tesseract")

    def test_a_reader_can_be_forced_and_an_unknown_one_is_refused(self):
        self.assertEqual(run_ocr.pick("darwin", forced="tesseract"), "tesseract")
        with self.assertRaises(ValueError):
            run_ocr.pick("linux", forced="abbyy")

    def test_the_module_loads_with_no_reader_installed(self):
        """Live-caught 2026-12-27: Vision was imported at the top, so on the Ally the worker
        died on its first line and every film read "0 subtitle line(s)"."""
        with open(run_ocr.__file__) as f:
            head = f.read().split("\ndef ", 1)[0]
        for name in ("Vision", "Quartz", "Foundation", "PIL"):
            self.assertNotIn("import " + name, head)
            self.assertNotIn("from " + name, head)


class TidyTests(unittest.TestCase):
    def test_lines_top_to_bottom_with_the_blank_ones_dropped(self):
        self.assertEqual(run_ocr.tidy("-Is he a bad guy?\n\n  -Yeah.  \n\x0c"), ["-Is he a bad guy?", "-Yeah."])
        self.assertEqual(run_ocr.tidy(""), [])
        self.assertEqual(run_ocr.tidy(None), [])

    def test_an_upright_bar_is_the_capital_i_it_was_read_from(self):
        """MEASURED on Drive (2011): nearly every cue Tesseract read differently from Vision."""
        self.assertEqual(run_ocr.tidy("| give you a five-minute window."), ["I give you a five-minute window."])
        self.assertEqual(run_ocr.tidy("-| love you. -| love you."), ["-I love you. -I love you."])


class PrepareTests(unittest.TestCase):
    def test_grey_ink_becomes_black_with_white_all_round(self):
        from PIL import Image
        im = Image.new("L", (40, 10), 255)
        for x in range(10, 30):
            im.putpixel((x, 5), 112)
        data, w, h = run_ocr.TesseractReader.prepare(im)
        b = run_ocr.TesseractReader.BORDER
        self.assertEqual((w, h), (40 + 2 * b, 10 + 2 * b))
        self.assertEqual(len(data), w * h)
        self.assertEqual(min(data), 0)                       # the ink, at full contrast
        self.assertEqual(data[0], 255)                       # the border
        self.assertEqual(data[(5 + b) * w + 10 + b], 0)      # the same pixel, moved by the border


class TesseractTests(unittest.TestCase):
    def setUp(self):
        self.reader = _tesseract()
        if self.reader is None:
            self.skipTest("no Tesseract library on this machine")
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        self.reader.close()

    def test_a_subtitle_bitmap_is_read(self):
        png = os.path.join(self.tmp, "cue.png")
        if not _bitmap("You give me a time and a place,", png):
            self.skipTest("no font to draw a bitmap with")
        lines, conf = self.reader.read(png)
        self.assertEqual(lines, ["You give me a time and a place,"])
        self.assertGreater(conf, 0.8)

    def test_one_reader_reads_picture_after_picture(self):
        a, b = os.path.join(self.tmp, "a.png"), os.path.join(self.tmp, "b.png")
        if not (_bitmap("Take a hike.", a) and _bitmap("Where should we put this?", b)):
            self.skipTest("no font to draw a bitmap with")
        self.assertEqual(self.reader.read(a)[0], ["Take a hike."])
        self.assertEqual(self.reader.read(b)[0], ["Where should we put this?"])
        self.assertEqual(self.reader.read(a)[0], ["Take a hike."])

    def test_a_blank_picture_is_no_lines_and_no_confidence(self):
        from PIL import Image
        png = os.path.join(self.tmp, "blank.png")
        Image.new("L", (300, 60), 255).save(png)
        self.assertEqual(self.reader.read(png), ([], 0.0))

    def test_it_says_which_version_it_is(self):
        self.assertRegex(self.reader.version, r"^Tesseract \d+\.\d+")

    def test_a_reader_closed_twice_is_harmless(self):
        self.reader.close()
        self.reader.close()


class MainTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.manifest = os.path.join(self.tmp, "s6_full.manifest.json")
        self.out = os.path.join(self.tmp, "ocr.json")
        with open(self.manifest, "w") as f:
            json.dump({"track": "s6_full", "cues": [
                {"cue": 0, "start_cs": 100, "end_cs": 250, "images": [{"png": "/x/a.png"}, {"png": "/x/b.png"}]},
                {"cue": 1, "start_cs": 300, "end_cs": 400, "images": [{"png": "/x/bad.png"}]},
                {"cue": 2, "start_cs": 500, "end_cs": 600, "images": [{"png": "/x/none.png"}]}]}, f)

    def test_a_machine_with_no_reader_says_so_in_one_line(self):
        def opener(name, custom, revision):
            raise OSError("Tesseract's library is not on this machine: tried libtesseract.so.5")
        for argv in (["--probe"], ["--manifest", self.manifest, "--out", self.out]):
            code, lines = _run(argv, opener=opener)
            self.assertEqual(code, 1)
            self.assertEqual(len(lines), 1)
            self.assertTrue(lines[0].startswith("ERR no subtitle reader"), lines)
            self.assertIn("not on this machine", lines[0])
        self.assertFalse(os.path.exists(self.out))

    def test_the_probe_names_the_reader_and_reads_nothing(self):
        reader = _Fake({})
        code, lines = _run(["--probe"], reader)
        self.assertEqual((code, lines), (0, ["READER Fake 1"]))
        self.assertTrue(reader.closed)

    def test_a_cue_is_its_bitmaps_top_to_bottom_and_a_bad_one_is_a_failure_not_a_dead_worker(self):
        reader = _Fake({"a.png": (["-Is he a bad guy?"], 0.9), "b.png": (["-Yeah."], 0.7),
                        "bad.png": IOError("unreadable image"), "none.png": ([], 0.0)})
        code, lines = _run(["--manifest", self.manifest, "--out", self.out], reader)
        self.assertEqual(code, 0)
        self.assertEqual(lines[0], "READER Fake 1")
        self.assertIn("PROGRESS 3/3", lines)
        self.assertEqual(lines[-1], "OCR " + self.out)
        with open(self.out) as f:
            doc = json.load(f)
        self.assertEqual(doc["reader"], "Fake 1")
        self.assertEqual([r["text"] for r in doc["results"]], ["-Is he a bad guy?\n-Yeah.", "", ""])
        self.assertEqual(doc["results"][0]["confidence"], 0.8)
        self.assertEqual((doc["results"][0]["start_cs"], doc["results"][0]["end_cs"]), (100, 250))
        self.assertEqual(len(doc["failures"]), 1)
        self.assertTrue(reader.closed)
        self.assertFalse(os.path.exists(self.out + ".part"))

    def test_a_reader_that_could_read_none_of_the_pictures_has_failed(self):
        """As "0 subtitle lines" that was kept, and every later scan took the film for one without any."""
        broken = IOError("unreadable image")
        reader = _Fake({"a.png": broken, "b.png": broken, "bad.png": broken, "none.png": broken})
        code, lines = _run(["--manifest", self.manifest, "--out", self.out], reader)
        self.assertEqual(code, 1)
        self.assertEqual(lines[-1], "ERR none of the 4 subtitle pictures could be read: unreadable image")
        self.assertFalse(os.path.exists(self.out))
        self.assertTrue(reader.closed)

    def test_reading_needs_a_manifest_and_somewhere_to_write(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            run_ocr.main(["--out", self.out])


if __name__ == "__main__":
    unittest.main()
