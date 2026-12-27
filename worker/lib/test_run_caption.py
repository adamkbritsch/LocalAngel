"""The caption worker: text in, a coverage map out."""

import json
import os
import shutil
import tempfile
import unittest

import run_caption

FONTS = ("/System/Library/Fonts/SFNS.ttf", "/System/Library/Fonts/Helvetica.ttc",
         "/usr/share/fonts/google-noto/NotoSans-Regular.ttf",
         "/usr/share/fonts/liberation-sans-fonts/LiberationSans-Regular.ttf",
         "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans.ttf")


def a_font():
    for p in FONTS:
        if os.path.exists(p):
            return p
    return None


class FitTests(unittest.TestCase):
    def test_a_line_that_fits_keeps_its_size(self):
        self.assertEqual(run_caption.fitted_size(lambda s: s * 10, 54, 1000, 12), 54)

    def test_a_line_too_wide_shrinks_until_it_fits(self):
        got = run_caption.fitted_size(lambda s: s * 10 + 7, 54, 300, 12)
        self.assertLessEqual(got * 10 + 7, 300)
        self.assertGreater((got + 1) * 10 + 7, 300)

    def test_it_never_goes_below_the_floor(self):
        self.assertEqual(run_caption.fitted_size(lambda s: s * 1000, 54, 300, 12), 12)

    def test_no_limit_means_no_shrinking(self):
        self.assertEqual(run_caption.fitted_size(lambda s: s * 1000, 54, 0, 12), 54)


class DrawTests(unittest.TestCase):
    def setUp(self):
        self.font = a_font()
        if not self.font:
            self.skipTest("no font on this machine")
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)

    def test_text_becomes_a_coverage_map_with_ink_in_it(self):
        w, h, data, used = run_caption.draw("A sex scene \u2014 picture blacked out", self.font, 54)
        self.assertEqual(len(data), w * h)
        self.assertEqual(used, 54)
        self.assertGreater(max(bytearray(data)), 200)
        self.assertEqual(min(bytearray(data)), 0)
        self.assertGreater(w, 10 * h // 2)                  # a line, not a blob

    def test_a_long_line_is_drawn_smaller_to_fit(self):
        # Two sentences into 1,400 px: it must shrink, and it can, on any of the fonts above.
        # (Three into 900 fitted in San Francisco and not in Noto Sans, which is wider: at the
        # 12 px floor it was still 918 px. Found on the Ally, 2026-12-27.)
        text = "Graphic violence \u2014 picture blacked out, sound muted " * 2
        w, _h, _d, used = run_caption.draw(text, self.font, 54, max_width=1400)
        self.assertLessEqual(w, 1400)
        self.assertLess(used, 54)
        self.assertGreater(used, 12)

    def test_at_the_floor_a_line_is_left_too_wide_rather_than_unreadable(self):
        text = "Graphic violence \u2014 picture blacked out, sound muted " * 6
        w, _h, _d, used = run_caption.draw(text, self.font, 54, max_width=300, min_size=12)
        self.assertEqual(used, 12)
        self.assertGreater(w, 300)

    def test_main_writes_greymaps_and_says_where(self):
        spec = os.path.join(self.d, "spec.json")
        out = os.path.join(self.d, "out.json")
        with open(spec, "w") as f:
            json.dump({"font": self.font, "size": 40, "max_width": 2000, "dir": self.d,
                       "items": [{"id": "m1", "text": "Kissing \u2014 picture blacked out"},
                                 {"id": "m2", "text": "  "}]}, f)
        self.assertEqual(run_caption.main(["--spec", spec, "--out", out]), 0)
        with open(out) as f:
            res = json.load(f)["results"]
        self.assertEqual([r["id"] for r in res], ["m1"])     # an empty line draws nothing
        with open(res[0]["pgm"], "rb") as f:
            head = f.read(64)
        self.assertTrue(head.startswith(("P5\n%d %d\n255\n" % (res[0]["w"], res[0]["h"]))
                                        .encode("ascii")))
        self.assertEqual(os.path.getsize(res[0]["pgm"]),
                         len("P5\n%d %d\n255\n" % (res[0]["w"], res[0]["h"]))
                         + res[0]["w"] * res[0]["h"])

    def test_a_missing_font_is_an_error_not_a_blank_caption(self):
        spec = os.path.join(self.d, "spec.json")
        with open(spec, "w") as f:
            json.dump({"font": "/nonexistent.ttf", "items": [{"id": "m", "text": "x"}]}, f)
        self.assertEqual(run_caption.main(["--spec", spec, "--out",
                                           os.path.join(self.d, "o.json")]), 1)
        self.assertFalse(os.path.exists(os.path.join(self.d, "o.json")))


if __name__ == "__main__":
    unittest.main()
