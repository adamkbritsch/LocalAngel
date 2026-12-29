"""followcore.py: a written word is followed through a shot. Every picture here is drawn by the test, so where the word
really is on each frame is known to the pixel."""
import unittest

# PARTS 5

import cv2
import numpy as np

import followcore

W, H, N = 640, 360, 49
FONT = cv2.FONT_HERSHEY_SIMPLEX


def texture(seed, size, coarse=6, low=60, high=170):
    """Something for the eye to hold on to: smooth random patches."""
    rng = np.random.default_rng(seed)
    small = rng.integers(low, high, (size[1] // coarse + 2, size[0] // coarse + 2)).astype(np.uint8)
    return cv2.resize(small, size, interpolation=cv2.INTER_CUBIC)


def word_layer(text, tall):
    """(picture, mask, box) of a word on a layer of the frame's size, in its middle."""
    scale = cv2.getFontScaleFromHeight(FONT, tall, max(2, tall // 10))
    (w, h), below = cv2.getTextSize(text, FONT, scale, max(2, tall // 10))
    x, y = (W - w) // 2, (H + h) // 2
    ink = np.zeros((H, W), np.uint8)
    cv2.putText(ink, text, (x, y), FONT, scale, 255, max(2, tall // 10), cv2.LINE_AA)
    ys, xs = np.nonzero(ink > 40)
    return ink, (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)


def pose(dx=0.0, dy=0.0, zoom=1.0, turn=0.0):
    m = cv2.getRotationMatrix2D((W / 2.0, H / 2.0), turn, zoom)
    m[:, 2] += (dx, dy)
    return m


def moved(box, m):
    x0, y0, x1, y1 = box
    p = np.array([[x0, y0, 1], [x1, y0, 1], [x0, y1, 1], [x1, y1, 1]], float) @ m.T
    return p[:, 0].min(), p[:, 1].min(), p[:, 0].max(), p[:, 1].max()


class Scene(object):
    """A word on a sign (`sign`: the sign is textured and moves with it) in front of a background that has its own motion."""

    def __init__(self, path, text="WORD", tall=36, sign=True, behind=None, over=None, noise=3.0, edge=(60, 40)):
        self.path, self.over, self.behind, self.edge = path, over, behind or (lambda n: (0.0, 0.0)), edge
        self.ink, self.box = word_layer(text, tall)
        self.back = texture(1, (W * 2, H * 2))
        self.sign = texture(2, (W, H), coarse=4, low=70, high=120) if sign else None
        self.rng, self.noise = np.random.default_rng(5), noise

    def frame(self, n):
        bx, by = self.behind(n)
        shift = np.array([[1, 0, -W / 2.0 + bx], [0, 1, -H / 2.0 + by]], float)
        out = cv2.warpAffine(self.back, shift, (W, H), borderMode=cv2.BORDER_REFLECT).astype(np.float32)
        m = self.path(n)
        if self.sign is not None:
            plate = np.zeros((H, W), np.float32)
            x0, y0, x1, y1 = self.box
            cv2.rectangle(plate, (x0 - self.edge[0], y0 - self.edge[1]), (x1 + self.edge[0], y1 + self.edge[1]), 1.0, -1)
            plate = cv2.warpAffine(plate, m, (W, H))
            out = out * (1 - plate) + cv2.warpAffine(self.sign, m, (W, H)).astype(np.float32) * plate
        ink = cv2.warpAffine(self.ink, m, (W, H)).astype(np.float32) / 255.0
        out = out * (1 - ink) + 235.0 * ink
        if self.over:
            self.over(n, out)
        out += self.rng.normal(0, self.noise, out.shape)
        return np.clip(out, 0, 255).astype(np.uint8)

    def frames(self, n=N):
        return [self.frame(i) for i in range(n)]

    def true(self, n):
        return moved(self.box, self.path(n))


def hand_over(n, out):
    """A hand over the middle of the picture, on pictures 9 to 45. It moves by itself."""
    if 9 <= n < 46:
        x, y = int(W / 2 - 80 + 9 * np.sin(n / 2.0)), int(H / 2 - 30 + 6 * np.cos(n / 3.0))
        out[y:y + 80, x:x + 160] = texture(7, (160, 80), coarse=5, low=90, high=200)


def sloppy(box, n, amount=0.2):
    """A look's box as the model gives it: now and then a letter short at the right, a little off everywhere."""
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    cut = amount if (n // 6) % 3 else 0.02
    return (x0 + 0.03 * w, y0 + 0.05 * h, x1 - cut * w, y1 - 0.12 * h)


class Follow(unittest.TestCase):
    def follow(self, scene, looks=None, n=N, first=0):
        pictures = scene.frames(n)
        looks = looks if looks is not None else dict((f, [sloppy(scene.true(f), f)]) for f in list(range(0, n, 6)) + [n - 1])
        return followcore.follow(pictures, looks)

    def covered(self, scene, got, frames=range(N), most=2.6):
        """The word is under a box on every one of these frames, to the last pixel, and the box is no wall."""
        self.assertEqual(got["why"], "")
        for f in frames:
            x0, y0, x1, y1 = scene.true(f)
            x0, y0, x1, y1 = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
            if x1 - x0 < 2 or y1 - y0 < 2:
                continue
            holds = [b for b in got["boxes"][f] if b[0] <= x0 and b[1] <= y0 and b[2] >= x1 and b[3] >= y1]
            self.assertTrue(holds, "frame %d: %s in none of %s" % (f, (x0, y0, x1, y1), got["boxes"][f]))
            b = holds[0]
            self.assertLess((b[2] - b[0]) / (x1 - x0), most, f)
            self.assertLess((b[3] - b[1]) / (y1 - y0), most + 0.6, f)


class OneWordTests(Follow):
    def test_on_a_sign_that_moves(self):
        s = Scene(lambda n: pose(3.1 * n - 70, 1.3 * n - 30))
        self.covered(s, self.follow(s))

    def test_in_a_camera_that_shakes(self):
        shake = np.random.default_rng(3).normal(0, 5.0, (N, 2))
        s = Scene(lambda n: pose(*shake[n]), behind=lambda n: tuple(shake[n]))
        self.covered(s, self.follow(s))

    def test_that_comes_nearer_and_turns(self):
        s = Scene(lambda n: pose(0.5 * n, 0, 0.6 * 1.018 ** n, 0.35 * n))
        self.covered(s, self.follow(s), most=3.2)

    def test_a_title_that_stands_still_over_moving_water(self):
        s = Scene(lambda n: pose(), sign=False, behind=lambda n: (6.0 * n, 25 * np.sin(n / 5.0)))
        got = self.follow(s)
        self.covered(s, got)
        centres = [((b[0] + b[2]) / 2, (b[1] + b[3]) / 2) for f in range(N) for b in got["boxes"][f]]
        self.assertLess(np.ptp(np.array(centres), axis=0).max(), 14)         # it does not swim along

    def test_small_writing(self):
        s = Scene(lambda n: pose(1.7 * n - 40, 0.9 * n - 20), tall=11, noise=2.0)
        self.covered(s, self.follow(s), most=4.0)

    def test_something_passes_in_front_of_it(self):
        def hand(n, out):
            x = int(18 * n - 120)
            cv2.rectangle(out, (x, 60), (x + 110, H), 30.0, -1)
        s = Scene(lambda n: pose(1.2 * n - 30, 0), over=hand)
        self.covered(s, self.follow(s))

    def test_a_hand_writes_over_it_for_a_second_and_a_half(self):
        """Two of the first fifteen real shots: a page somebody writes on. The page is there to be followed all the time."""
        s = Scene(lambda n: pose(16 * np.sin(n / 9.0), 9 * np.sin(n / 13.0)), over=hand_over, edge=(170, 120))
        looks = dict((f, [sloppy(s.true(f), f)]) for f in (0, 6, 48, 54, 60))
        self.covered(s, self.follow(s, looks, n=61), frames=range(61))

    def test_it_leaves_the_picture(self):
        s = Scene(lambda n: pose(9.0 * n, 0))
        looks = dict((f, [sloppy(s.true(f), f)]) for f in range(0, 30, 6))       # after that it is half out and is not read
        self.covered(s, self.follow(s, looks), frames=range(0, 34))

    def test_looks_that_all_cut_a_piece_off(self):
        """MEASURED 2026-12-29 on 41 close looks in 13 films, in heights of the model's box: it ends up to 0.5 above the
        letters' feet, begins up to 0.24 below their tops, and up to 0.2 and 0.33 are missing at the left and the right.
        It errs the same way on every look at a word, so many looks do not help."""
        for text, tall, ends in (("WORD", 36, (0.2, 0.08, 0.33, 0.5)), ("WORD", 36, (0.2, 0.24, 0.33, 0.25)),
                                 ("MOTHERWORDS", 24, (0.2, 0.08, 0.7, 0.5))):
            s = Scene(lambda n: pose(1.1 * n - 30, 0.4 * n), text=text, tall=tall)
            looks = {}
            for f in range(0, N, 6):
                x0, y0, x1, y1 = s.true(f)
                h = (y1 - y0) / (1 + ends[1] + ends[3])
                looks[f] = [(x0 + ends[0] * h, y0 + ends[1] * h, x1 - ends[2] * h, y1 - ends[3] * h)]
            self.covered(s, self.follow(s, looks))

    def test_looks_that_missed_it_do_not_lose_it(self):
        s = Scene(lambda n: pose(2.4 * n - 60, 0.8 * n))
        looks = dict((f, [sloppy(s.true(f), f)]) for f in (0, 6, 30, 48))
        self.covered(s, self.follow(s, looks))


class ManyWordsTests(Follow):
    def test_two_in_one_picture_each_have_a_box_of_their_own(self):
        a = Scene(lambda n: pose(1.5 * n - 120, -90), text="ONE")
        b = Scene(lambda n: pose(120 - 1.5 * n, 90), text="TWO")

        def both(n):
            one, two = a.frame(n), b.frame(n)
            return np.vstack([one[:H // 2], two[H // 2:]])
        looks = dict((f, [sloppy(b.true(f), f), sloppy(a.true(f), f)][::1 if f % 12 else -1]) for f in range(0, N, 6))
        got = followcore.follow([both(n) for n in range(N)], looks)
        self.covered(a, got)
        self.covered(b, got)
        self.assertEqual({len(got["boxes"][f]) for f in range(N)}, {2})


    def test_a_piece_of_it_that_was_read_by_itself_is_under_the_same_box(self):
        """What can still be read beside the black is one more place, right beside the others: of the same word."""
        s = Scene(lambda n: pose(1.5 * n - 40, 0.5 * n), text="WORDS", tall=40)
        looks = {}
        for f in range(0, N, 6):
            x0, y0, x1, y1 = s.true(f)
            cut = x0 + 0.62 * (x1 - x0)
            looks[f] = [(x0, y0, cut, y1)] + ([(cut + 4, y0 + 2, x1, y1)] if f in (12, 30) else [])
        got = self.follow(s, looks)
        self.covered(s, got)
        self.assertEqual({len(got["boxes"][f]) for f in range(N)}, {1})

    def test_two_words_of_one_line_are_two(self):
        s = Scene(lambda n: pose(1.5 * n - 40, 0.5 * n), text="ONE TWO", tall=30, edge=(60, 40))
        looks = {}
        for f in range(0, N, 6):
            x0, y0, x1, y1 = s.true(f)
            w = x1 - x0
            looks[f] = [(x0, y0, x0 + 0.42 * w, y1), (x1 - 0.42 * w, y0, x1, y1)]
        got = self.follow(s, looks)
        self.assertEqual({len(got["boxes"][f]) for f in range(N)}, {2})


class LostTests(Follow):
    def test_a_word_that_cannot_be_followed_is_said_to_be_lost(self):
        """Between two looks the picture is torn away: nobody can say where the word was."""
        s = Scene(lambda n: pose(0, 0))
        pictures = s.frames()
        rng = np.random.default_rng(9)
        for n in range(8, 40):
            pictures[n] = rng.integers(0, 255, (H, W)).astype(np.uint8)
        got = followcore.follow(pictures, {0: [s.true(0)], 6: [s.true(6)], 42: [s.true(42)], 48: [s.true(48)]})
        self.assertNotEqual(got["why"], "")

    def test_what_is_round_it_says_nothing_where_that_does_not_go_with_it(self):
        """The hand is over the sign as well, and all that can be seen is a wall that stands still: the way on from the
        look before and the way back from the look after end in two places."""
        s = Scene(lambda n: pose(16 * np.sin(n / 9.0), 9 * np.sin(n / 13.0)), over=hand_over, edge=(30, 20))
        got = self.follow(s, dict((f, [s.true(f)]) for f in (0, 6, 48, 54, 60)), n=61)
        self.assertIn("lost", got["why"])

    def test_looks_that_do_not_fit_the_motion_are_no_place(self):
        """The model put the word somewhere else in every second picture."""
        s = Scene(lambda n: pose(2.0 * n - 40, 0))
        looks = {}
        for f in range(0, N, 6):
            x0, y0, x1, y1 = s.true(f)
            looks[f] = [(x0, y0, x1, y1) if f % 12 else (x0 + 25, y0 + 1.4 * (y1 - y0), x1 + 25, y1 + 1.4 * (y1 - y0))]
        got = followcore.follow(s.frames(), looks)
        if not got["why"]:                                      # both places are covered then, which is as good
            self.covered(s, got)

    def test_nothing_was_read_nothing_is_followed(self):
        s = Scene(lambda n: pose())
        self.assertNotEqual(followcore.follow(s.frames(3), {})["why"], "")


if __name__ == "__main__":
    unittest.main()
