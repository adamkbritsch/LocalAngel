"""The box gate: a word that is seen is under its box on every frame of the finished film."""
import os
import shutil
import subprocess
import tempfile
import threading
import unittest

import boxqc
import edgeqc
import versions

RATE = "25/1"
SIZE = (320, 180)


def _grey(level, small=(edgeqc.W, edgeqc.H)):
    return bytes(bytearray([level]) * (small[0] * small[1]))


class RunsTests(unittest.TestCase):
    BOX = [(10, 10, 50, 30)]

    def test_frames_with_a_box_one_after_another_are_one_run(self):
        boxes = dict((n, self.BOX) for n in list(range(10, 20)) + [30])
        self.assertEqual(boxqc.runs(boxes, []), [(10, 20), (30, 31)])
        self.assertEqual(boxqc.runs({}, []), [])

    def test_a_frame_under_a_black_screen_is_not_looked_at_here(self):
        """It is black, whole: the mask gate and the edge gate have it."""
        boxes = dict((n, self.BOX) for n in range(10, 30))
        self.assertEqual(boxqc.runs(boxes, [(15, 20)]), [(10, 15), (20, 30)])
        self.assertEqual(boxqc.runs(boxes, [(0, 40)]), [])


class ExpectedTests(unittest.TestCase):
    def test_what_a_small_pixel_loses_is_how_much_of_it_the_box_covers(self):
        """An average over a pixel that is half under the box is half as bright. Otherwise the edge of every box would
        read as a picture that is not the film's."""
        small = (edgeqc.W, edgeqc.H)                       # 2 film pixels each way to one of these
        got = bytearray(boxqc.expected(_grey(100), small, [(10, 10, 20, 14)], SIZE))
        row = lambda y: [got[y * small[0] + x] for x in range(4, 11)]
        self.assertEqual(row(4), [100] * 7)
        self.assertEqual(row(5), [100, 0, 0, 0, 0, 0, 100])
        self.assertEqual(row(6), [100, 0, 0, 0, 0, 0, 100])
        self.assertEqual(row(7), [100] * 7)
        wide = bytearray(boxqc.expected(_grey(100), small, [(0, 0, 6, 180)], (640, 180)))     # 4 to one, 1.5 of them covered
        self.assertEqual(list(wide[:3]), [0, 50, 100])

    def test_the_painted_pixels_are_the_painters_own(self):
        """A box that begins on an odd pixel is painted from the even one before it."""
        small = (edgeqc.W, edgeqc.H)
        self.assertEqual(boxqc.expected(_grey(9), small, [(11, 11, 19, 13)], SIZE), boxqc.expected(_grey(9), small, [(10, 10, 20, 14)], SIZE))

    def test_no_box_is_the_very_frame(self):
        same = _grey(77)
        self.assertIs(boxqc.expected(same, (edgeqc.W, edgeqc.H), [], SIZE), same)

    def test_what_the_engine_holds_of_a_film_at_a_time_is_small(self):
        """It is read by the engine itself, which nothing can end for an AI session."""
        w, h = boxqc.small_of((3840, 2160))
        self.assertLess(2 * boxqc.CHUNK * w * h, 20e6)

    def test_the_small_picture_is_never_larger_than_the_film(self):
        self.assertEqual(boxqc.small_of((3840, 1636)), (960, 540))
        self.assertEqual(boxqc.small_of((1920, 800)), (960, 540))
        self.assertEqual(boxqc.small_of((720, 480)), (640, 450))
        self.assertEqual(boxqc.small_of(SIZE), SIZE)


class ReaderTests(unittest.TestCase):
    """The other gates hold the edition to the film's own frame. Beside a black screen that frame may carry a box."""

    def test_the_films_frame_is_given_with_its_box_and_the_editions_as_it_is(self):
        asked = []

        def read(path, frame, count):
            asked.append((path, frame, count))
            return [_grey(100)] * count
        got = boxqc.reader("/film.mkv", {8: [(0, 0, 320, 90)]}, SIZE, RATE, read=read)
        self.assertEqual(got("/edition.mkv", 7, 2), [_grey(100)] * 2)
        first, second = got("/film.mkv", 7, 2, RATE, "ffmpeg", 5)         # as the mask gate asks
        self.assertEqual(first, _grey(100))
        self.assertEqual((second[0], second[-1]), (0, 100))
        self.assertEqual(asked[1], ("/film.mkv", 7, 2))

    def test_a_film_without_a_box_is_read_as_it_always_was(self):
        self.assertIsNone(boxqc.reader("/film.mkv", {}, SIZE, RATE))

    def test_the_edge_gate_passes_a_frame_with_its_box_and_refuses_one_without(self):
        boxes = {n: [(0, 0, 320, 60)] for n in range(5, 10)}
        painted = boxqc.expected(_grey(100), (edgeqc.W, edgeqc.H), boxes[9], SIZE)

        def read(path, frame, count, edition=painted):
            return [(_grey(0) if 10 <= n < 20 else edition if n == 9 else _grey(100)) if path == "/edition.mkv" else _grey(100)
                    for n in range(frame, frame + count)]
        ok, rep = edgeqc.check("/edition.mkv", "/film.mkv", [(10, 20)], RATE, 40, read=boxqc.reader("/film.mkv", boxes, SIZE, RATE, read=read))
        self.assertTrue(ok, rep)
        self.assertFalse(edgeqc.check("/edition.mkv", "/film.mkv", [(10, 20)], RATE, 40, read=read)[0], "what it was before")
        bare = lambda path, frame, count: read(path, frame, count, _grey(100))
        self.assertFalse(edgeqc.check("/edition.mkv", "/film.mkv", [(10, 20)], RATE, 40,
                                      read=boxqc.reader("/film.mkv", boxes, SIZE, RATE, read=bare))[0])


class JudgeTests(unittest.TestCase):
    BOX = [(40, 40, 120, 80)]

    def pic(self, level, box=None, inside=0):
        import numpy as np
        a = np.full((SIZE[1], SIZE[0]), level, np.uint8)
        for x0, y0, x1, y1 in box or []:
            a[y0:y1, x0:x1] = inside
        return a.tobytes()

    def judge(self, edition, source, boxes=BOX, around=(None, None)):
        return boxqc.judge(100, edition, dict((n, f) for n, f in ((99, around[0]), (100, source), (101, around[1])) if f),
                           {100: boxes} if boxes else {}, SIZE, RATE)

    def test_a_covered_word_in_the_films_own_picture_is_right(self):
        row = self.judge(self.pic(90, self.BOX), self.pic(90))
        self.assertEqual((row["verdict"], row["lightest"], row["difference"]), ("same", 0, 0.0))

    def test_a_word_that_can_be_seen_is_refused_and_its_time_is_named(self):
        for edition in (self.pic(90), self.pic(90, self.BOX, 60), self.pic(90, [(60, 40, 120, 80)])):
            row = self.judge(edition, self.pic(90))
            self.assertEqual(row["verdict"], "shown")
            self.assertIn("0:00:04", row["message"])

    def test_one_letter_is_enough(self):
        import numpy as np
        a = np.frombuffer(self.pic(90, self.BOX), np.uint8).reshape(180, 320).copy()
        a[55:65, 70:73] = 120
        self.assertEqual(self.judge(a.tobytes(), self.pic(90))["verdict"], "shown")

    def test_a_box_that_lies_off_the_picture_covers_nothing(self):
        """Nothing is painted for it, so nothing under it is black: it passed as "same" with the word in sight (2026-12-29)."""
        off = [(320, 40, 400, 80)]
        self.assertEqual(self.judge(self.pic(90), self.pic(90), boxes=off)["verdict"], "shown")
        self.assertEqual(self.judge(self.pic(90, self.BOX), self.pic(90), boxes=self.BOX + off)["verdict"], "shown", "one of two")

    def test_what_the_encoder_leaves_at_the_edge_of_a_box_is_no_letter(self):
        import numpy as np
        a = np.frombuffer(self.pic(90, self.BOX), np.uint8).reshape(180, 320).copy()
        a[40:42, 40:120] = a[78:80, 40:120] = a[40:80, 40:42] = a[40:80, 118:120] = 45
        self.assertEqual(self.judge(a.tobytes(), self.pic(90))["verdict"], "same")

    def test_another_picture_round_the_box_is_refused(self):
        row = self.judge(self.pic(130, self.BOX), self.pic(90))
        self.assertEqual(row["verdict"], "wrong")
        self.assertIn("not the film's", row["message"])

    def test_the_picture_of_the_frame_next_door_is_refused_too(self):
        """The whole picture slipped: the box is where the word was a moment ago."""
        row = self.judge(self.pic(94, self.BOX), self.pic(90), around=(self.pic(94), None))
        self.assertEqual(row["verdict"], "wrong")
        self.assertIn("99", row["message"])

    def test_the_frame_beside_a_run_is_the_films_own_without_a_box(self):
        self.assertEqual(self.judge(self.pic(90), self.pic(90), boxes=None)["verdict"], "same")
        self.assertEqual(self.judge(self.pic(90, [(0, 0, 320, 90)]), self.pic(90), boxes=None)["verdict"], "wrong")

    def test_a_frame_the_edition_does_not_give_is_a_refusal_and_one_the_film_does_not_give_is_not(self):
        self.assertEqual(self.judge(None, self.pic(90))["verdict"], "missing")
        self.assertEqual(self.judge(self.pic(90, self.BOX), None)["verdict"], "unread")
        self.assertEqual(self.judge(self.pic(90), None)["verdict"], "shown", "whether the word is covered needs no film to compare with")


class DrawnFilmTests(unittest.TestCase):
    """The gate on real files: a bright word that wanders over a grainy picture, encoded as an edition is."""
    N = 40
    RUN = (8, 32)

    @classmethod
    def setUpClass(cls):
        import numpy as np
        for tool in (versions.FFMPEG, versions.X265):
            if not (tool and os.path.exists(tool)):
                raise unittest.SkipTest("needs ffmpeg and x265")
        cls.d = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, cls.d, True)
        rng = np.random.RandomState(4)
        ground = np.kron(rng.randint(200, 500, (18, 34)), np.ones((10, 10), int))
        cls.word = dict((n, (60 + 3 * n, 70 + n, 120 + 3 * n, 90 + n)) for n in range(*cls.RUN))
        raw = []
        for n in range(cls.N):
            y = ground[:, n % 20:n % 20 + 320] + rng.randint(-12, 13, (180, 320))
            if n in cls.word:
                x0, y0, x1, y1 = cls.word[n]
                y[y0:y1, x0:x1:8] = y[y0:y1, x0 + 1:x1:8] = y[y0:y1, x0 + 2:x1:8] = 900
            raw.append(y.astype("<u2").tobytes() + np.full(2 * 160 * 90, 512, "<u2").tobytes())
        cls.film = os.path.join(cls.d, "film.mkv")
        subprocess.run([versions.FFMPEG, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "yuv420p10le", "-s", "320x180", "-r", "25",
                        "-i", "pipe:0", "-c:v", "ffv1", cls.film], input=b"".join(raw), check=True)
        cls.boxes = dict((n, [(x0 - 8, y0 - 6, x1 + 8, y1 + 6)]) for n, (x0, y0, x1, y1) in cls.word.items())

    def edition(self, boxes, name="e"):
        import pass2
        hevc, out = os.path.join(self.d, name + ".hevc"), os.path.join(self.d, name + ".mkv")
        ok, why = pass2.encode_segment(self.film, 0, self.N, None, hevc, RATE, [], SIZE, None, None, boxes=boxes)
        self.assertTrue(ok, why)
        subprocess.run([versions.MKVMERGE, "-q", "-o", out, "--default-duration", "0:25fps", hevc], check=False)
        return out

    def check(self, path, boxes=None, **kw):
        return boxqc.check(path, self.film, self.boxes if boxes is None else boxes, [], RATE, SIZE, self.N, **kw)

    def test_painted_right_it_passes_and_says_how_much_it_looked_at(self):
        told = []
        ok, rep = self.check(self.edition(self.boxes), on_progress=lambda n, of: told.append((n, of)))
        self.assertTrue(ok, rep)
        self.assertEqual((rep["frames"], rep["places"], rep["unread"]), (24, 1, 0))
        self.assertIn("24 frame(s)", rep["verdict"])
        self.assertEqual(told[-1], (26, 26))
        self.assertLess(rep["largest"], 2.0)

    def test_every_way_the_word_can_show_is_refused(self):
        late = dict((n + 1, b) for n, b in self.boxes.items())
        hole = dict((n, b) for n, b in self.boxes.items() if n != 20)
        short = dict((n, [(x0, y0, x1 - 30, y1)]) for n, ((x0, y0, x1, y1),) in self.boxes.items())
        for i, (what, painted) in enumerate((("none", {}), ("a frame late", late), ("one frame bare", hole), ("too short", short))):
            ok, rep = self.check(self.edition(painted, "e%d" % i))
            self.assertFalse(ok, what)
            self.assertIn("box QC", rep["error"], what)
            self.assertEqual(rep["refused"] == [[20, 21]], what == "one frame bare", (what, rep["refused"]))

    def test_the_film_itself_is_no_edition(self):
        ok, rep = self.check(self.film)
        self.assertFalse(ok)
        self.assertEqual(rep["wrong"], 24)

    def test_the_first_and_the_last_picture_of_a_film_have_nobody_beside_them(self):
        whole = dict((n, [(0, 0, 320, 180)]) for n in range(self.N))
        ok, rep = self.check(self.edition(whole), whole)
        self.assertTrue(ok, rep)

    def test_nothing_to_look_at_is_said_and_reads_nothing(self):
        ok, rep = boxqc.check("/none.mkv", "/none.mkv", {}, [], RATE, SIZE, 40)
        self.assertTrue(ok)
        self.assertEqual(rep["frames"], 0)

    def test_an_edition_that_cannot_be_read_is_refused(self):
        self.assertFalse(self.check("/none.mkv")[0])

    def test_a_stop_is_no_verdict(self):
        ev = threading.Event()
        ev.set()
        ok, rep = self.check(self.film, abort=ev)
        self.assertFalse(ok)
        self.assertTrue(rep["cancelled"])


if __name__ == "__main__":
    unittest.main()
