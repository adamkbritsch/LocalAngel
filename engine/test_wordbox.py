"""wordbox.py: a black box that goes with a written word, and the proof that nobody can read it any more."""
# PARTS 4
import json
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from unittest import mock

import framepipe
import lexicon
import seen
import test_seen
import versions
import views
import wordbox
import worker

LX = lexicon.Lexicon()
RATE = "24000/1001"
WANT = {"words": frozenset(["fuck"]), "written": None}
SHOTS = [(0, 100), (100, 200), (200, 400)]


def said(*rows):
    return json.dumps([{"bbox_2d": [int(v) for v in b], "text_content": t} for t, b in rows])


class PieceTests(unittest.TestCase):
    """What of a mark's black screen can be a box: the parts of it in which the word was read, a shot at a time."""

    def mark(self, black, reads, found=True):
        return {"found": found, "black": black, "why": ""}, reads

    def pieces(self, black, reads, **kw):
        m, reads = self.mark(black, reads, **kw)
        got = wordbox.pieces([m], [WANT], [reads], SHOTS, LX)
        self.assertEqual([p["why"] for p in got], [""] * len(got))
        return [(p["first"], p["last"], p["looks"]) for p in got]

    def never(self, black, reads):
        """The parts of the black that no box is even tried for, each with its reason."""
        m, reads = self.mark(black, reads)
        return [(p["first"], p["last"], p["why"]) for p in wordbox.pieces([m], [WANT], [reads], SHOTS, LX) if p["why"]]

    def test_one_shot_with_the_word_in_it(self):
        here = ("FUCK", (100, 200, 300, 400))
        self.assertEqual(self.pieces([(10, 60)], {12: [], 18: [here], 24: [here, ("OTHER", (0, 0, 9, 9))], 60: [here]}),
                         [(10, 60, {18: [(.1, .2, .3, .4)], 24: [(.1, .2, .3, .4)]})])

    def test_a_cut_ends_a_piece(self):
        a, b = ("FUCK", (0, 0, 100, 100)), ("fucking", (500, 500, 600, 600))
        self.assertEqual(self.pieces([(80, 130)], {90: [a], 99: [a], 100: [b], 126: []}),
                         [(80, 100, {90: [(0, 0, .1, .1)], 99: [(0, 0, .1, .1)]}), (100, 130, {100: [(.5, .5, .6, .6)]})])

    def test_a_shot_in_which_it_was_not_read_is_no_piece(self):
        a = ("FUCK", (0, 0, 100, 100))
        self.assertEqual([p[:2] for p in self.pieces([(80, 230)], {90: [a], 150: [], 210: [a]})], [(80, 100), (200, 230)])

    def test_a_piece_of_the_word_counts_where_the_word_was_read_too(self):
        got = self.pieces([(10, 60)], {18: [("FUCK", (0, 0, 100, 100))], 24: [("FUC", (0, 0, 80, 100))]})
        self.assertEqual(sorted(got[0][2]), [18, 24])

    def test_an_answer_that_broke_off_is_none(self):
        reads = {0: [], 12: [("Dear all", (1, 1, 9, 9)), seen.BROKE_OFF], 24: []}
        self.assertEqual(self.never([(0, 36)], reads), [(0, 36, wordbox.NOT_LOOKED)])

    def test_what_is_black_for_a_piece_of_the_word_is_followed_like_the_word(self):
        """After the cut only its beginning is in the picture. The black screen reaches over it (seen.covered): so does this."""
        got = self.pieces([(80, 160)], {90: [("FUCK", (0, 0, 100, 100))], 118: [("FUC", (0, 0, 80, 100))]})
        self.assertEqual([g[:2] for g in got], [(80, 100), (100, 160)])
        self.assertEqual(got[1][2], {118: [(0, 0, .08, .1)]})

    def test_one_that_was_not_found_has_none(self):
        self.assertEqual(self.pieces([(0, 200)], {18: [("FUCK", (0, 0, 9, 9))]}, found=False), [])
        self.assertEqual(self.pieces([(0, 200)], {18: [("FUCK", (0, 0, 9, 9))]}, found=None), [])

    def test_what_cannot_have_a_box_is_still_there_to_be_black(self):
        """A word that was read, and nobody can say where; a shot nobody could look at. Beside them another shot has its box, and
        without a row of their own they would have been left with nothing."""
        a = ("FUCK", (0, 0, 9, 9))
        self.assertEqual(self.never([(10, 160)], {18: [("FUCK", None)], 24: [a], 118: [a]}), [(10, 100, wordbox.NO_PLACE)])
        self.assertEqual(self.never([(10, 160)], {18: [a], 118: None, 126: []}), [(100, 160, wordbox.NOT_LOOKED)])
        self.assertEqual(self.never([(10, 160)], {18: [a], 24: None, 118: [a]}), [], "it is followed past that one, and asked again")


class ViewTests(unittest.TestCase):
    def test_a_closer_look_is_three_words_wide_and_never_smaller_than_a_postcard(self):
        x0, y0, x1, y1 = views.near((.4, .4, .6, .5), 1920, 1080)
        self.assertAlmostEqual(x0, .2)
        self.assertAlmostEqual(x1, .8)
        self.assertAlmostEqual(y0, .25)
        self.assertAlmostEqual(y1, .65)
        x0, y0, x1, y1 = views.near((.5, .5, .51, .51), 1920, 1080)
        self.assertAlmostEqual((x1 - x0) * 1920, 320, delta=1)
        self.assertAlmostEqual((y1 - y0) * 1080, 180, delta=1)

    def test_it_stays_in_the_picture(self):
        self.assertEqual(views.near((0, 0, .1, .05), 1920, 1080)[:2], (0, 0))
        self.assertEqual(views.near((.5, .9, 1, 1), 1920, 1080)[2:], (1, 1))

    def test_there_and_back(self):
        crop = (.2, .25, .8, .65)
        self.assertEqual([round(v, 6) for v in views.back((500, 0, 1000, 500), crop)], [.5, .25, .8, .45])
        self.assertEqual([round(v, 6) for v in views.back((250, 0, 1000, 500), None)], [.25, 0, 1, .5])
        inside = views.within((.5, .25, .8, .45), crop)
        self.assertEqual([round(v) for v in inside], [500, 0, 1000, 500])


class ProofTests(unittest.TestCase):
    """The model points at a black box it is asked about, so a line that lies on black says nothing. Everything else that
    has the word, or a piece of it beside the black, can still be read."""

    BLACK = [(300, 400, 500, 600)]

    def left(self, *rows, **kw):
        return wordbox.still_there(list(rows), kw.get("want", WANT), kw.get("black", self.BLACK), LX, kw.get("spelled", ()))

    def test_a_line_on_the_black_says_nothing(self):
        self.assertEqual(self.left(("fuck", (290, 390, 510, 610))), [])
        self.assertEqual(self.left(("fuck", (320, 420, 480, 580))), [])
        self.assertEqual(self.left(), [])

    def test_another_one_that_was_missed(self):
        self.assertEqual(self.left(("fuck", (320, 420, 480, 580)), ("FUCK", (700, 100, 800, 150))), [(700, 100, 800, 150)])

    def test_half_of_it_beside_the_black(self):
        after, before = (500, 410, 600, 590), (200, 410, 300, 590)
        for text, box in (("UCK", after), ("CK", after), ("k", after), ("FU", before), ("F", before), ("ck is going on", after),
                          ("What the fu", before)):
            self.assertEqual(self.left((text, box)), [box], text)
        self.assertEqual(self.left(("UCK", (800, 410, 900, 590))), [], "far away it is no piece of ours")
        self.assertEqual(self.left(("UCK", (500, 700, 600, 900))), [], "nor is what stands on another line")

    def test_what_stands_beside_it_and_does_not_go_on_with_it_is_another_word(self):
        after, before = (500, 410, 600, 590), (200, 410, 300, 590)
        for text, box in (("What the", before), ("is going on", after), ("you", after), ("CK", before), ("FU", after), ("a", before),
                          ("back to the luck", after), ("fun for us", before), ("?!", after)):
            self.assertEqual(self.left((text, box)), [], text)

    def test_the_letter_the_black_cuts_through_may_be_misread(self):
        """MEASURED 2026-12-29: "FL" for the "FU" of a word whose other half was painted, "th" for a "ch"."""
        after, before = (500, 410, 600, 590), (200, 410, 300, 590)
        for text, box in (("FL", before), ("What the Fi", before), ("lk", after), ("IK that", after)):
            self.assertEqual(self.left((text, box)), [box], text)
        for text, box in (("tw", before), ("ese", after), ("is", after), ("OK", after), ("for", before), ("fly", before)):
            self.assertEqual(self.left((text, box)), [], text)
        for text, word, n in (("is", "ass", 0), ("us", "ass", 0), ("as", "ass", 0), ("at", "shit", 0), ("oh", "bitch", 0),
                              ("it", "shit", 1), ("ss", "ass", 1)):
            self.assertEqual(self.left((text, after), want={"words": frozenset([word]), "written": None}), [after] * n, text)

    def test_a_piece_is_of_the_word_as_it_was_read_there(self):
        """The list says the bare word, and the shirt a longer one, or letters that stand for it."""
        after, before = (500, 410, 600, 590), (200, 410, 300, 590)
        for text, box, spelled in (("F?", after, ("wtf",)), ("w", before, ("wtf",)), ("wad", after, ("fuckwad",)),
                                   ("ER", after, ("fucker",)), ("Mother", before, ("motherfucker",))):
            self.assertEqual(self.left((text, box)), [], text)
            self.assertEqual(self.left((text, box), spelled=spelled), [box], text)

    def test_the_words_as_they_were_read(self):
        rows = [("What the FUCK?", None), ("WTF", (0, 0, 9, 9)), ("fuckwads and others", None), ("duck", None)]
        self.assertEqual(wordbox.spelled(rows, WANT, LX), {"fuck", "wtf", "fuckwads"})
        self.assertEqual(wordbox.spelled([("f u c k", None)], WANT, LX), set(), "letter by letter: only the bare word is known")
        self.assertEqual(wordbox.spelled(None, WANT, LX), set())

    def test_a_line_that_is_mostly_beside_it(self):
        self.assertEqual(self.left(("what the fuck", (100, 400, 500, 600))), [(100, 400, 500, 600)])

    def test_one_without_a_place_cannot_be_ruled_out(self):
        self.assertEqual(self.left(("fuck", None)), [None])
        self.assertEqual(self.left(("hello", None)), [])

    def test_two_boxes_that_touch_are_one_black(self):
        black = [(300, 400, 400, 600), (400, 400, 500, 600)]
        self.assertEqual(self.left(("fuck", (300, 400, 500, 600)), black=black), [])


class HowOftenTests(unittest.TestCase):
    """A question is seconds of the card. A word that is up for five seconds had a hundred of them."""

    def test_the_first_the_last_and_no_more_than_needed_between(self):
        self.assertEqual(wordbox.apart(range(0, 121, 6), 12), list(range(0, 121, 12)))
        self.assertEqual(wordbox.apart([5, 6, 7, 30, 31], 12), [5, 30, 31])
        self.assertEqual(wordbox.apart([8], 12), [8])
        self.assertEqual(wordbox.apart([], 12), [])

    def test_a_frame_the_follower_was_not_sure_of_is_looked_at_as_well(self):
        p = {"frames": [0, 6, 12, 18, 24], "boxes": dict((f, [1]) for f in range(25)), "sure": dict((f, 0.9) for f in range(25))}
        self.assertEqual(wordbox.checked(p, 12), [0, 12, 24])
        p["sure"][16] = 0.6
        self.assertEqual(wordbox.checked(p, 12), [0, 12, 16, 24])
        del p["boxes"][0]
        self.assertEqual(wordbox.checked(p, 12), [6, 16, 18, 24])

    def test_what_is_shown_is_what_stands_right_beside_the_box(self):
        """Nothing else can be a piece of the word, and a page full of other words is a long answer that ends before the piece."""
        x0, y0, x1, y1 = wordbox.beside((.4, .5, .5, .55), 1920, 1080)       # 192 x 54 pixels
        self.assertEqual([round(v) for v in (x0 * 1920, y0 * 1080, x1 * 1920, y1 * 1080)], [714, 526, 1014, 608])
        self.assertEqual(wordbox.beside((0, .9, .1, 1), 1920, 1080)[::3], (0, 1), "the picture ends there")
        self.assertEqual([round(v) for v in (lambda b: (b[0] * 1920, b[1] * 1080, b[2] * 1920, b[3] * 1080))(
            wordbox.beside((.4, .5, .5, .55), 1920, 1080, 2))], [660, 513, 1068, 621], "from further off")
        small = wordbox.beside((.5, .5, .51, .505), 1920, 1080)
        self.assertGreaterEqual((small[2] - small[0]) * 1920, 19 + 2 * 24, "of a tiny word enough to see a letter")


class FilmPixelTests(unittest.TestCase):
    def test_a_box_of_the_small_picture_is_every_pixel_it_touches_in_the_film(self):
        self.assertEqual(wordbox.in_film([(100.2, 50.6, 200.1, 99.9)], (1920, 1080), (3840, 2160)), [[200, 100, 402, 200]])
        self.assertEqual(wordbox.in_film([(-5, -5, 20, 20), (1950, 0, 1990, 9)], (1920, 1080), (3840, 2160)), [[0, 0, 40, 40]])

    def test_how_large_the_small_picture_is(self):
        self.assertEqual(views.picture_size((3840, 2160)), (1920, 1080))
        self.assertEqual(views.picture_size((3840, 1636)), (1920, 818))
        self.assertEqual(views.picture_size((3840, 1606)), (1920, 804))
        self.assertEqual(views.picture_size((1280, 534)), (1280, 534))


class CommandTests(unittest.TestCase):
    def test_the_grey_pictures_of_a_shot(self):
        cmd = wordbox.build_grey_command("ff", "/f.mkv", 240, 48, "24", 0, (1920, 804), False, "/o.raw")
        line = " ".join(cmd)
        self.assertIn("-ss 9.979167 -i /f.mkv", line)
        self.assertIn("scale=1920:804", line)
        self.assertIn("format=gray", line)
        self.assertIn("-fps_mode passthrough", line)
        self.assertIn("-frames:v 48", line)
        self.assertNotIn("fps=", line)
        self.assertNotIn("tonemap", line)
        self.assertNotIn("-ss", wordbox.build_grey_command("ff", "/f.mkv", 0, 48, "24", 0, (1920, 804), False, "/o.raw"))
        self.assertIn("tonemap", " ".join(wordbox.build_grey_command("ff", "/f", 0, 48, "24", 0, (1920, 804), True, "/o")))


LETTERS = ("XXXXX  X   X  XXXXX  X   X",
           "X      X   X  X      X  X ",
           "XXXX   X   X  X      XXX  ",
           "X      X   X  X      X  X ",
           "X      XXXXX  XXXXX  X   X")
HERE = os.path.dirname(os.path.abspath(__file__))


def follow_here(spec_path, out_path, abort=None, on_progress=None):
    """This tree's follower, not the one that is installed."""
    r = subprocess.run([worker.WORKER_PY, os.path.join(HERE, "..", "worker", "lib", "run_follow.py"), "--spec", spec_path, "--out",
                        out_path], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    return (True, out_path) if r.returncode == 0 else (False, r.stdout.decode("utf-8", "replace")[-300:])


def read_bright(w, h, grey):
    """Every bright patch is the word, as a box 0 to 1000. A few bright dots are none."""
    import numpy as np
    bright = np.frombuffer(grey, np.uint8).reshape(h, w) > 190
    rows, start, found = bright.any(1), None, []
    for y in range(h + 1):
        if y < h and rows[max(0, y - h // 60):y + h // 60 + 1].any():
            start = y if start is None else start
        elif start is not None:
            part = bright[start:y]
            x = np.nonzero(part.any(0))[0]
            if part.sum() > 30:
                found.append(("FUCK", (x[0] * 1000 // w, start * 1000 // h, (x[-1] + 1) * 1000 // w, y * 1000 // h)))
            start = None
    return said(*found)


def look_at_what_is_bright(spec_path, said_path, asked, blind=lambda frame, whole: False):
    """The stand-in for the model: it reads the word in every picture in which some of it is really there to be seen."""
    with open(spec_path) as f:
        spec, out = json.load(f), []
    for item in spec["items"]:
        path, frame = item["images"][0], int(item["id"][:8])
        raw = subprocess.run([versions.FFMPEG, "-nostdin", "-v", "error", "-i", path, "-f", "image2pipe", "-c:v", "pgm", "-pix_fmt",
                              "gray", "-"], stdout=subprocess.PIPE, check=True).stdout
        w, h, grey = framepipe.read_pgm(raw)
        whole = os.path.basename(path).startswith("f")
        asked.append((frame, whole))
        out.append({"id": item["id"], "text": "[]" if blind(frame, whole) else read_bright(w, h, grey)})
    with open(said_path, "w") as f:
        json.dump({"results": out}, f)
    return True, said_path


def write_word(folder):
    rows = b"".join((b"".join((b"\xeb" if c == "X" else b"\x14") * 4 for c in line)) * 4 for line in LETTERS)
    with open(os.path.join(folder, "word.pgm"), "wb") as f:
        f.write(b"P5 104 20 255\n" + rows)


@unittest.skipUnless(os.path.exists(worker.WORKER_PY), "the worker is not installed here")
class PlaceTests(unittest.TestCase):
    """A bright word slides over a dim picture."""
    W, H, N, SIZE = 640, 360, 72, (104, 20)

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, cls.dir)
        write_word(cls.dir)
        cls.film = cls.drawn("film", ["overlay=x='%s':y='%s'" % ("60+5*n", "100+n")])

    @classmethod
    def drawn(cls, name, layers):
        """The word laid over the picture once for each of `layers`."""
        path, chain, last = os.path.join(cls.dir, name + ".mkv"), ["[0:v]lutyuv=y=40+val*0.3:u=128:v=128[p0]"], "p0"
        for n, layer in enumerate(layers):
            chain.append("[%s][1:v]%s[p%d]" % (last, layer, n + 1))
            last = "p%d" % (n + 1)
        subprocess.run([versions.FFMPEG, "-nostdin", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=%dx%d:r=24" % (cls.W, cls.H),
                        "-loop", "1", "-framerate", "24", "-i", os.path.join(cls.dir, "word.pgm"), "-filter_complex", ";".join(chain),
                        "-map", "[%s]" % last, "-frames:v", str(cls.N), "-pix_fmt", "yuv420p", "-c:v", "libx264", "-qp", "8", "-g", "24",
                        "-y", path], check=True)
        return path

    def setUp(self):
        self.work = tempfile.mkdtemp(dir=self.dir)
        self.asked, self.blind = [], lambda frame, whole: False

    def model(self, spec_path, said_path, abort=None, on_progress=None):
        return look_at_what_is_bright(spec_path, said_path, self.asked, self.blind)

    def look(self, film=None, first=0, last=72, shots=None, follow=follow_here, abort=None, black=None):
        seam = {"ready": lambda: (True, ""), "run": self.model, "take": lambda: (type("H", (), {"release": lambda self: None})(), "")}
        reader = seen._Reader(film or self.film, "24/1", False, self.work, "x", seam, None, abort, None, follow=follow)
        q, shots = seen.question(WANT), shots or [(0, self.N)]
        looks = seen.samples(first, last, "24/1", shots)
        got = reader.read([(f, q) for f in looks])
        marks = [{"found": True, "black": black or [(first, last)], "why": ""}]
        wordbox.place(marks, [WANT], [dict((f, got[(f, q)]) for f in looks)], shots, "24/1", reader, LX, (self.W, self.H), abort=abort)
        return marks[0]

    def painted(self, mark):
        """{frame: its boxes}"""
        return dict((r["first"] + i, b) for r in mark["boxes"] for i, b in enumerate(r["boxes"]))

    def covered(self, boxes, where, frames):
        w, h = self.SIZE
        for f in frames:
            x, y = where(f)
            self.assertTrue(any(b[0] <= x and b[1] <= y and b[2] >= x + w and b[3] >= y + h for b in boxes.get(f, [])),
                            "frame %d: the word at %s, boxes %s" % (f, (x, y), boxes.get(f)))
            for b in boxes[f]:
                self.assertLess((b[2] - b[0]) * (b[3] - b[1]), 6.0 * w * h, f)
                self.assertEqual([v % 2 for v in b], [0, 0, 0, 0])

    def test_the_box_goes_with_the_word_on_every_frame(self):
        mark = self.look()
        self.assertEqual((mark["black"], mark["why"]), ([], ""))
        self.covered(self.painted(mark), lambda f: (60 + 5 * f, 100 + f), range(self.N))

    def read_only(self, first, last):
        """The model reads the word in whole pictures on these frames alone, and from near by on every one."""
        self.blind = lambda frame, whole: whole and not first <= frame <= last

    def test_it_stays_for_as_long_as_the_letters_can_be_known(self):
        """The model read it for a second in the middle of the shot. A person reads it all the time."""
        self.read_only(24, 42)
        mark = self.look(black=[(12, 55)])
        self.assertEqual((mark["black"], mark["why"]), ([], ""))
        self.covered(self.painted(mark), lambda f: (60 + 5 * f, 100 + f), range(self.N))

    def test_and_no_longer(self):
        film = self.drawn("there", ["overlay=x='60+5*n':y='100+n':enable='between(n,10,62)'"])
        self.read_only(24, 42)
        mark = self.look(film, black=[(12, 55)])
        self.assertEqual(mark["black"], [])
        boxes = self.painted(mark)
        self.covered(boxes, lambda f: (60 + 5 * f, 100 + f), range(10, 63))
        self.assertTrue(4 <= min(boxes) and max(boxes) <= 68, (min(boxes), max(boxes)))

    def test_a_cut_is_where_it_ends(self):
        self.read_only(24, 36)
        mark = self.look(black=[(12, 42)], shots=[(6, 42), (42, 72)])
        self.assertEqual((mark["black"], min(self.painted(mark)), max(self.painted(mark))), ([], 6, 41))

    def test_where_it_can_still_be_read_all_of_that_is_black(self):
        """The follower knew the letters outside of the black screen too, so nobody may see them there without a box either."""
        self.read_only(24, 42)
        mark = self.look(black=[(12, 55)], follow=self.beside_it(0, 60))
        self.assertEqual((mark["black"], mark["boxes"], mark["why"]), ([(0, 72)], [], wordbox.STILL_READ))

    def test_a_word_nobody_could_follow_is_black_where_it_was(self):
        self.read_only(24, 42)
        mark = self.look(black=[(12, 55)], follow=lambda *a, **kw: (False, "it fell over"))
        self.assertEqual((mark["black"], mark["boxes"]), ([(12, 55)], []))

    def beside_it(self, right, down):
        """The follower, wrong by so many pixels on every picture."""
        def wrong(spec_path, out_path, **kw):
            ok, got = follow_here(spec_path, out_path)
            with open(out_path) as f:
                doc = json.load(f)
            for r in doc["results"]:
                r["boxes"] = [[[b[0] + right, b[1] + down, b[2] + right, b[3] + down] for b in some] for some in r["boxes"]]
            with open(out_path, "w") as f:
                json.dump(doc, f)
            return ok, got
        return wrong

    def test_what_can_still_be_read_is_covered_too_and_asked_for_again(self):
        """The first look saw one word of two; the picture with that one painted over shows the other."""
        film = self.drawn("two", ["overlay=x=60+3*n:y=80", "overlay=x=400-3*n:y=260"])
        both = self.model

        def one(spec_path, said_path, **kw):
            ok, got = both(spec_path, said_path, **kw)
            with open(said_path) as f:
                doc = json.load(f)
            for r in doc["results"]:
                rows = json.loads(r["text"])
                if len(rows) == 2 and len(self.asked) <= 13:
                    r["text"] = json.dumps(rows[:1])
            with open(said_path, "w") as f:
                json.dump(doc, f)
            return ok, got
        self.model = one
        mark = self.look(film)
        self.assertEqual((mark["black"], mark["why"]), ([], ""))
        self.covered(self.painted(mark), lambda f: (60 + 3 * f, 80), range(self.N))
        self.covered(self.painted(mark), lambda f: (400 - 3 * f, 260), range(self.N))

    def test_a_place_that_was_read_and_not_followed_gets_its_box_too(self):
        """Only every other look is taken again from near by. A second word that was read on the others alone is still a word that
        was read; nobody sees it again here, not in the painted pictures either."""
        film = self.drawn("rare", ["overlay=x=60+3*n:y=80", "overlay=x=400-3*n:y=260"])
        both = self.model

        def seldom(spec_path, said_path, **kw):
            with open(spec_path) as f:
                shown = dict((i["id"], os.path.basename(i["images"][0]).startswith("f")) for i in json.load(f)["items"])
            ok, got = both(spec_path, said_path, **kw)
            with open(said_path) as f:
                doc = json.load(f)
            for r in doc["results"]:
                rows = json.loads(r["text"])
                if not (shown[r["id"]] and int(r["id"][:8]) % 12 == 6):
                    r["text"] = json.dumps([row for row in rows if row["bbox_2d"][1] < 500])
            with open(said_path, "w") as f:
                json.dump(doc, f)
            return ok, got
        self.model = seldom
        mark = self.look(film)
        self.assertEqual((mark["black"], mark["why"]), ([], ""))
        self.covered(self.painted(mark), lambda f: (60 + 3 * f, 80), range(self.N))
        self.covered(self.painted(mark), lambda f: (400 - 3 * f, 260), range(6, 67))

    def test_three_seconds_of_a_word_cost_thirty_questions(self):
        """Each is a second or more of the card, and a film may have fifty such marks: 13 to find it, 7 from near by, 7 beside its
        box and 4 of the whole picture."""
        self.look()
        whole = [f for f, all_of_it in self.asked if all_of_it]
        self.assertEqual((len(whole), len(self.asked)), (13, 31), self.asked)

    def test_a_word_that_cannot_be_followed_leaves_the_screen_black(self):
        def lost(spec_path, out_path, **kw):
            ok, got = follow_here(spec_path, out_path)
            with open(out_path) as f:
                doc = json.load(f)
            doc["results"] = [dict(r, boxes=[], sure=[], why="the word was lost") for r in doc["results"]]
            with open(out_path, "w") as f:
                json.dump(doc, f)
            return ok, got
        mark = self.look(follow=lost)
        self.assertEqual((mark["black"], mark["boxes"], mark["why"]), ([(0, 72)], [], "the word was lost"))

    def test_a_box_beside_the_word_is_found_out(self):
        """The follower is wrong by two words, on every picture. Nothing believes it."""
        mark = self.look(follow=self.beside_it(0, 60))
        self.assertEqual((mark["black"], mark["boxes"], mark["why"]), ([(0, 72)], [], wordbox.STILL_READ))

    def breaks_off(self, times, text):
        """The first `times` that somebody asks what stands beside the boxes, every answer is `text`."""
        plain, left = self.model, [times]

        def model(spec_path, said_path, **kw):
            with open(spec_path) as f:
                beside = set(i["id"] for i in json.load(f)["items"] if i["question"] == seen.LETTERS)
            ok, got = plain(spec_path, said_path, **kw)
            if beside and left[0] > 0:
                left[0] -= 1
                with open(said_path) as f:
                    doc = json.load(f)
                for r in doc["results"]:
                    r["text"] = text if r["id"] in beside else r["text"]
                with open(said_path, "w") as f:
                    json.dump(doc, f)
            return ok, got
        self.model = model

    COUNTS = '[{"bbox_2d": [375, 0, 788, 178], "text_content": "1.2.3.4.5.6.7.8.9.10.11.'
    A_PAGE = '[{"bbox_2d": [0, 0, 90, 90], "text_content": "THE"}, {"bbox_2d": [700, 10, 9'

    def test_a_close_look_without_an_answer_is_taken_again_from_further_off(self):
        """Live-caught 2026-12-29 (Venom): in a picture with nothing to read in it the model counted from 1 to 78, and the shot was
        black for that. On a page full of words it had not come to those beside the box."""
        for text in (self.COUNTS, self.A_PAGE):
            self.setUp()
            self.breaks_off(1, text)
            mark = self.look()
            self.assertEqual((mark["black"], mark["why"]), ([], ""), text)
            self.covered(self.painted(mark), lambda f: (60 + 5 * f, 100 + f), range(self.N))

    def test_and_without_one_again_nobody_has_checked_it(self):
        for text in (self.COUNTS, self.A_PAGE):
            self.setUp()
            self.breaks_off(99, text)
            mark = self.look()
            self.assertEqual((mark["black"], mark["boxes"], mark["why"]), ([(0, 72)], [], wordbox.NOT_CHECKED), text)

    def test_what_is_seen_from_further_off_counts(self):
        """The follower is wrong by two words, and the first close look at that brings no answer."""
        self.breaks_off(1, self.COUNTS)
        self.assertEqual(self.look(follow=self.beside_it(80, 0))["black"], [(0, 72)])

    def test_a_follower_or_a_reader_that_does_not_answer_leaves_the_screen_black(self):
        mark = self.look(follow=lambda *a, **kw: (False, "it fell over"))
        self.assertEqual((mark["black"], mark["boxes"]), ([(0, 72)], []))
        self.assertTrue(mark["why"])

    def test_one_shot_of_two_can_have_its_box(self):
        """After the cut nobody can follow it: black from there, a box before."""
        def lost(spec_path, out_path, **kw):
            with open(spec_path) as f:
                late = [p for p in json.load(f).get("pieces") or [] if p["n"] == 30]
            ok, got = follow_here(spec_path, out_path)
            if late:
                with open(out_path, "w") as f:
                    json.dump({"schema": 1, "results": [{"id": late[0]["id"], "boxes": [], "sure": [], "why": "lost"}], "pictures": []}, f)
            return ok, got
        mark = self.look(shots=[(0, 42), (42, 72)], follow=lost)
        self.assertEqual((mark["black"], mark["why"]), ([(42, 72)], "lost"))
        boxes = self.painted(mark)
        self.assertEqual(max(boxes), 41)
        self.covered(boxes, lambda f: (60 + 5 * f, 100 + f), range(42))

    def test_where_the_model_names_no_place_it_is_black_and_the_other_shot_has_its_box(self):
        plain = self.model

        def nowhere(spec_path, said_path, **kw):
            ok, got = plain(spec_path, said_path, **kw)
            with open(said_path) as f:
                doc = json.load(f)
            for r in doc["results"]:
                if int(r["id"][:8]) < 42:
                    r["text"] = json.dumps([{"text_content": row["text_content"]} for row in json.loads(r["text"])])
            with open(said_path, "w") as f:
                json.dump(doc, f)
            return ok, got
        self.model = nowhere
        mark = self.look(shots=[(0, 42), (42, 72)])
        self.assertEqual((mark["black"], mark["why"]), ([(0, 42)], wordbox.NO_PLACE))
        self.covered(self.painted(mark), lambda f: (60 + 5 * f, 100 + f), range(42, 72))
        mark = self.look(shots=[(0, 41)], last=41)
        self.assertEqual((mark["black"], mark["boxes"], mark["why"]), ([(0, 41)], [], wordbox.NO_PLACE))

    def test_past_a_cut_it_is_still_one_box(self):
        mark = self.look(shots=[(0, 42), (42, 72)])
        self.assertEqual([(r["first"], len(r["boxes"])) for r in mark["boxes"]], [(0, 72)])
        self.assertEqual(mark["black"], [])

    def test_nothing_is_asked_twice_and_no_picture_is_left(self):
        first = self.look()
        n = len(self.asked)
        self.assertEqual(self.look(), first)
        self.assertEqual(len(self.asked), n)
        self.assertEqual([x for x in os.listdir(self.work) if x.endswith(".raw")], [])

    def test_a_stop_is_a_stop(self):
        stop = threading.Event()

        def follow(*a, **kw):
            stop.set()
            return False, "stopped"
        mark = self.look(follow=follow, abort=stop)
        self.assertEqual((mark["black"], mark.get("boxes", [])), ([(0, 72)], []))


@unittest.skipUnless(os.path.exists(worker.WORKER_PY), "the worker is not installed here")
class FromTheListToTheFilmTests(test_seen.WholeFilm, unittest.TestCase):
    """From VidAngel's list to the finished file, with a word that slides through the picture and past a cut: the real scan, the
    real follower, the real encoder and every gate."""
    CUT = 1308

    @classmethod
    def drawing(cls):
        write_word(cls.dir)
        a, b = cls.SIGN
        return ("testsrc2=s=640x360:r=24:d=%d,lutyuv=y=40+val*0.3:u=128:v=128,lutyuv=y=130-val:enable='gte(n,%d)'[p];"
                "movie=%s,loop=loop=-1:size=1,setpts=N/24/TB[w];"
                "[p][w]overlay=shortest=1:x='60+4*(n-%d)':y='100+(n-%d)/2':enable='between(n,%d,%d)'"
                % (cls.SECONDS, cls.CUT, os.path.join(cls.dir, "word.pgm"), a, a, a, b))

    def setUp(self):
        on = mock.patch.object(wordbox, "SWITCHED_ON", True)
        on.start()
        self.addCleanup(on.stop)

    def model(self, spec_path, said_path, abort=None, on_progress=None):
        return look_at_what_is_bright(spec_path, said_path, [])

    def follow(self, *a, **kw):
        return follow_here(*a, **kw)

    def compare(self, out, box, black=(0, 0)):
        """Every frame of the finished film round the word: covered where it is, and the film's own picture round the box."""
        first, last = self.SIGN[0] - 40, self.SIGN[1] + 40
        was, now = self.grey(self.film, first, last), self.grey(out, first, last)
        for f in range(first, last):
            if black[0] <= f < black[1]:
                self.assertLess(max(now[f][:60].max(), now[f][300:].max()), 24, f)      # its reason is written in the middle
                continue
            x, y = 60 + 4 * (f - self.SIGN[0]), 100 + (f - self.SIGN[0]) // 2
            if self.SIGN[0] <= f <= self.SIGN[1]:
                self.assertGreater(was[f][y:y + 20, x:x + 104].max(), 200, f)
                self.assertLess(now[f][y:y + 21, x:x + 104].max(), 24, f)
            off = abs(now[f] - was[f])
            for x0, y0, x1, y1 in box["boxes"][f - box["start_frame"]] if box["start_frame"] <= f < box["end_frame"] else []:
                self.assertLess((x1 - x0) * (y1 - y0), 5 * 104 * 20, f)
                off[max(0, y0 - 8):y1 + 8, max(0, x0 - 8):x1 + 8] = 0
            self.assertLess(off.mean(), 3.0, f)

    def grey(self, path, first, last):
        """{frame: its picture, 640 x 360} of [first, last): the film's own ten bits, through no scaler (it rounds differently
        on the engine's machine), told in eight. Black is 16."""
        import numpy as np
        raw = subprocess.run([versions.FFMPEG, "-nostdin", "-v", "error", "-i", path, "-vf", "select='between(n,%d,%d)',extractplanes=y"
                              % (first, last - 1), "-fps_mode", "passthrough", "-f", "rawvideo", "-"], stdout=subprocess.PIPE,
                             check=True).stdout
        return dict(zip(range(first, last), np.frombuffer(raw, "<u2").reshape(-1, 360, 640) / 4.0))

    def test_the_word_is_under_its_box_in_the_finished_film_and_the_rest_is_there_to_be_seen(self):
        sm, report = self.scan(self.tags + [self.sign])
        (m,) = [m for m in sm["moments"] if m["category"] == "seen"]
        self.assertEqual((m["decision"], sm["state"], len(m["boxes"])), ("box", "ready_for_pass_2", m["end_frame"] - m["start_frame"]))
        self.assertLessEqual(m["start_frame"], self.SIGN[0])
        self.assertGreater(m["end_frame"], self.SIGN[1])
        self.assertLess(m["end_frame"] - m["start_frame"], self.SIGN[1] - self.SIGN[0] + 30, "no longer than it is there")
        out, done = self.render(report)
        self.assertEqual((done["box_qc"]["ok"], done["box_qc"]["frames"]), (True, len(m["boxes"])))
        self.assertIn("box QC", done["verify"])
        self.compare(out, m)

    def test_while_it_is_switched_off_the_screen_is_black_for_as_long(self):
        with mock.patch.object(wordbox, "SWITCHED_ON", False):
            sm, _report = self.scan(self.tags + [self.sign])
        (m,) = [m for m in sm["moments"] if m["category"] == "seen"]
        self.assertEqual((m["decision"], m.get("boxes")), ("blackout", None))
        self.assertTrue(m["start_frame"] <= self.SIGN[0] and m["end_frame"] > self.SIGN[1], (m["start_frame"], m["end_frame"]))

    def test_the_shot_it_is_lost_in_is_black_and_the_next_one_has_its_box(self):
        """The frame beside the black screen carries a box, and the gates that hold it to the film's own know that."""
        calls = []

        def follow(spec_path, out_path, **kw):
            with open(spec_path) as f:
                calls.append("pieces" in json.load(f))
            if not calls[-1] or calls.count(True) > 1:
                return follow_here(spec_path, out_path)
            with open(out_path, "w") as f:
                json.dump({"schema": 1, "results": [{"id": 0, "boxes": [], "sure": [], "why": "it was lost"}], "pictures": []}, f)
            return True, out_path
        self.follow = follow
        sm, report = self.scan(self.tags + [self.sign])
        black, box = [m for m in sm["moments"] if m["category"] == "seen"]
        self.assertEqual((black["decision"], box["decision"]), ("blackout", "box"))
        self.assertEqual(black["end_frame"], box["start_frame"])
        self.assertTrue(self.SIGN[0] < box["start_frame"] < self.SIGN[1], "a cut with the word on both sides of it")
        self.assertIn("it was lost", sm["seen"]["marks"][0]["why"])
        out, done = self.render(report)
        self.assertEqual((done["edge_qc"]["same"], done["edge_qc"]["edges"], done["box_qc"]["frames"]), (2, 2, len(box["boxes"])))
        self.compare(out, box, (black["start_frame"], black["end_frame"]))


if __name__ == "__main__":
    unittest.main()
