"""Where a written word is on EVERY picture of one shot, from the few pictures it was read in.

`follow(pictures, looks)`: `pictures` are the shot's frames, grey, one after another; `looks` is {number of a picture: the
boxes the word was read at}. The answer has a box for the word on every picture, or says why nobody can.

HOW. The boxes of single looks are loose: the describing model cuts up to half of a word off at the right (MEASURED
2026-12-29 on 41 pictures of 16 films). The letters themselves are not. So the pictures say how the word MOVED, and the
looks together say how big it is:
  - from each look its letters are carried on to the next look and back again, one picture at a time. How they went is
    guessed from points that can be followed, on the letters and on what is round them, and each guess is held
    against the letters as they looked (`_Letters.look`): the one that has them under it is right. A title stands still
    over moving water, a hand moves in front of a sign, and neither is taken for the word's own way;
  - all looks are laid over each other in one drawing of the word (its "own space"), and the box is what the looks near
    a picture have together, with room to spare;
  - on a picture where the letters cannot be seen (a hand, a blur) it is where what is round them went, if the way on
    from the look before and the way back from the look after agree about it (APART). If they do not, it is between the
    two pictures on which it was seen, for BLIND pictures at most. Longer than that it is lost, and the whole screen has
    to be black.
"""

import cv2
import numpy as np

SURE = 0.55             # so alike are the same letters in two pictures (normalised correlation, 1 is the same)
SURE_AGAIN = 0.7        # and so alike to be found again after they were out of sight
BLIND = 12              # pictures in a row on which they need not be seen
APART = 0.5             # so far apart, in heights of the word, two ways to a picture may end that agree
LOOKS_BESIDE = 3        # a box is what this many looks on either side have together
# To spare, in heights of the word as it was read. MEASURED 2026-12-29 on 41 close looks in 13 films: the model's box
# ends up to half of that above the letters' feet, and on every look alike; with this much one look alone covers the word.
ROOM_ASIDE, ROOM_ABOVE, ROOM_BELOW = 0.35, 0.3, 0.5
ROOM_LONG = 0.1         # aside, in widths of the word, where that is more
SIDE = 240              # a word is followed at the size at which its longer side is no more than this
SMOOTH = 6              # pictures over which the box changes its size

_LK = dict(winSize=(21, 21), maxLevel=3, criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 20, 0.03))


# --- boxes and motions: a motion is a 3x3 matrix that takes a point of one picture to another --------------------

def _at(x, y):
    return np.array([[1.0, 0.0, x], [0.0, 1.0, y], [0.0, 0.0, 1.0]])


def carried(box, way):
    """The box round `box` once it has moved by `way`."""
    x0, y0, x1, y1 = box
    p = np.array([[x0, y0, 1], [x1, y0, 1], [x0, y1, 1], [x1, y1, 1]], float) @ way[:2].T
    return (p[:, 0].min(), p[:, 1].min(), p[:, 0].max(), p[:, 1].max())


def together(boxes):
    a = np.array(list(boxes), float)
    return (a[:, 0].min(), a[:, 1].min(), a[:, 2].max(), a[:, 3].max())


def grown(box, x, y):
    return (box[0] - x, box[1] - y, box[2] + x, box[3] + y)


def _apart(box, one, two):
    """How far from each other two ways bring the middle of `box`, in heights of it as it is there."""
    p, q = carried(box, one), carried(box, two)
    return float(np.hypot(p[0] + p[2] - q[0] - q[2], p[1] + p[3] - q[1] - q[3])) / 2.0 / max(1.0, min(p[3] - p[1], q[3] - q[1]))


def shared(a, b):
    """How much of the smaller of two boxes lies in the other."""
    w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    small = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return w * h / small if w > 0 and h > 0 and small > 0 else 0.0


def _inside(box, shape):
    x0, y0 = max(0, int(np.floor(box[0]))), max(0, int(np.floor(box[1])))
    x1, y1 = min(shape[1], int(np.ceil(box[2]))), min(shape[0], int(np.ceil(box[3])))
    return (x0, y0, x1, y1) if x1 - x0 >= 4 and y1 - y0 >= 4 else None


def _points(picture, box, parts):
    """Points that can be known again in another picture, as many in each of parts x parts pieces of the box: the hand that
    writes has the clearest ones, and the word goes with the page."""
    x, y = np.linspace(box[0], box[2], parts + 1).astype(int), np.linspace(box[1], box[3], parts + 1).astype(int)
    out = [np.zeros((0, 1, 2), np.float32)]
    for x0, x1 in zip(x, x[1:]):
        for y0, y1 in zip(y, y[1:]):
            found = cv2.goodFeaturesToTrack(picture[y0:y1, x0:x1], 90 if parts == 1 else 6, 0.02, 4) \
                if min(x1 - x0, y1 - y0) >= 4 else None
            if found is not None:
                out.append(found + np.float32([[x0, y0]]))
    return np.concatenate(out)


def motions(a, b, box):
    """How what is at `box` may have gone from picture `a` to picture `b`: as points on the letters did, and last as those
    on everything round them did."""
    out, longer = [], max(box[2] - box[0], box[3] - box[1])
    for room, parts in ((0.1 * longer, 1), (1.2 * longer + 20, 5)):
        near = _inside(grown(box, room, room), a.shape)
        wide = near and _inside(grown(near, 70, 70), a.shape)
        if not near:
            continue
        points = _points(a, near, parts)
        if len(points) < 6:
            continue
        wx, wy, wx1, wy1 = wide
        points = (points - np.float32([[wx, wy]])).astype(np.float32)
        one, two = a[wy:wy1, wx:wx1], b[wy:wy1, wx:wx1]
        there, ok, _e = cv2.calcOpticalFlowPyrLK(one, two, points, None, **_LK)
        back, ok2, _e = cv2.calcOpticalFlowPyrLK(two, one, there, None, **_LK)
        good = (ok.ravel() == 1) & (ok2.ravel() == 1) & (np.abs(back - points).reshape(-1, 2).max(1) < 1.0)
        if good.sum() < 6:
            continue
        for slack in (0.5, 1.5):        # with more of it a page that moves slowly and the wall behind it are one, half way
            m, held = cv2.estimateAffinePartial2D(points[good], there[good], method=cv2.RANSAC, ransacReprojThreshold=slack)
            if m is not None and held.sum() >= max(6, 0.35 * good.sum()) and 0.8 < np.hypot(m[0, 0], m[1, 0]) < 1.25:
                out.append(_at(wx, wy) @ np.vstack([m, [0, 0, 1]]) @ _at(-wx, -wy))
                break
    return out


class _Letters(object):
    """What stands at `box` in one picture, to be known again in another."""

    def __init__(self, picture, box):
        x0, y0, x1, y1 = _inside(box, picture.shape) or (0, 0, 4, 4)
        self.corner, self.patch = _at(x0, y0), picture[y0:y1, x0:x1].copy()

    def look(self, picture, way, reach):
        """(how alike, the way set right): is it there in `picture` if it went `way`, or within `reach` of that? Only what is
        still in the picture is compared."""
        h, w = self.patch.shape
        r, place = int(round(reach)), way @ self.corner
        whole = np.full(picture.shape, 255, np.uint8)
        seen = cv2.warpAffine(whole, place[:2], (w, h), flags=cv2.INTER_NEAREST | cv2.WARP_INVERSE_MAP) > 0
        cols, rows = np.nonzero(seen.mean(0) > 0.9)[0], np.nonzero(seen.mean(1) > 0.9)[0]
        if len(cols) * len(rows) < 0.35 * w * h or len(cols) < 4 or len(rows) < 4:
            return 0.0, way
        c0, c1, r0, r1 = cols[0], cols[-1] + 1, rows[0], rows[-1] + 1
        there = cv2.warpAffine(picture, (place @ _at(c0 - r, r0 - r))[:2], (int(c1 - c0) + 2 * r, int(r1 - r0) + 2 * r),
                               flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REPLICATE)
        like = cv2.matchTemplate(there, self.patch[r0:r1, c0:c1], cv2.TM_CCOEFF_NORMED)
        _low, high, _p, (x, y) = cv2.minMaxLoc(like)
        if not np.isfinite(high):
            return 0.0, way
        return float(high), place @ _at(x - r, y - r) @ np.linalg.inv(self.corner)


class _Chain(object):
    """The word at `box` in picture `at`, carried from there to the pictures after it (step 1) or before it (-1)."""

    def __init__(self, pictures, at, box, step):
        self.pictures, self.box, self.step, self.at, self.last = pictures, box, step, at, at
        self.letters = _Letters(pictures[at], grown(box, 0.1 * (box[3] - box[1]), 0.1 * (box[3] - box[1])))
        self.way, self.like, self.went, self.unseen = {at: np.eye(3)}, {at: 1.0}, np.eye(3), 0

    def sure(self, n):
        return self.like.get(n, 0.0) >= SURE

    def to(self, n):
        while n not in self.way:
            f, before = self.last + self.step, self.way[self.last]
            ways = motions(self.pictures[self.last], self.pictures[f], carried(self.box, before))
            tries = [m @ before for m in ways] + [self.went @ before, before]
            reach = max(4.0, 0.25 * (self.box[3] - self.box[1])) * (1 + 0.5 * self.unseen)
            like, way = max((self.letters.look(self.pictures[f], t, reach) for t in tries), key=lambda got: got[0])
            if like >= (SURE_AGAIN if self.unseen else SURE):
                self.went = np.eye(3) if self.unseen else way @ np.linalg.inv(before)
                self.unseen = 0
            else:                               # what is round it goes on as it goes
                like, way, self.unseen = 0.0, (ways[-1] @ before if ways else self.went @ before), self.unseen + 1
            self.way[f], self.like[f], self.last = way, like, f
        return self


# --- one word through the shot --------------------------------------------------------------------------------------

class _Word(object):
    def __init__(self, pictures, at, box):
        self.pictures, self.looks = pictures, [(at, box)]
        self.on = [_Chain(pictures, at, box, 1)]            # from each look onwards

    def expected(self, n):
        """Where it is in picture `n` by the way it went since it was last read."""
        chain = self.on[-1].to(n)
        return carried(chain.box, chain.way[n])

    def read(self, n, box):
        self.looks.append((n, box))
        self.on.append(_Chain(self.pictures, n, box, 1))

    def ways(self):
        """({picture: the way from the word's own space to it}, {picture: how sure}, why). The own space is the picture it
        was first read in."""
        count, own, like = len(self.pictures), {self.looks[0][0]: np.eye(3)}, {}
        here = np.eye(3)
        first, box = self.looks[0]
        self._tail(_Chain(self.pictures, first, box, -1), 0, here, own, like)
        for i, (a, _box) in enumerate(self.looks):
            if i + 1 == len(self.looks):
                self._tail(self.on[i], count - 1, here, own, like)
                break
            b, box = self.looks[i + 1]
            on, back = self.on[i].to(b), _Chain(self.pictures, b, box, -1).to(a)
            if on.sure(b):
                there = on.way[b] @ here
            elif back.sure(a):
                there = np.linalg.inv(back.way[a]) @ here
            else:                               # not seen from one to the other: the two boxes say where it went
                p, q = carried(self.looks[i][1], np.eye(3)), box
                there = _at((q[0] + q[2] - p[0] - p[2]) / 2, (q[1] + q[3] - p[1] - p[3]) / 2) @ here
            run, middle = 0, carried(self.looks[0][1], np.eye(3))
            for f in range(a, b + 1):
                both = [(float(b - f), on.way[f] @ here, on.sure(f)), (float(f - a), back.way[f] @ there, back.sure(f))]
                known = [(w, m) for w, m, sure in both if sure]
                if not known and _apart(middle, both[0][1], both[1][1]) <= APART:
                    known = [(w, m) for w, m, _sure in both]
                    like[f], run = 0.0, 0
                elif known:
                    like[f], run = max(c.like[f] for c in (on, back)), 0
                else:
                    run += 1
                    if run > BLIND:
                        return own, like, "the word was lost out of sight between two pictures that have it"
                    continue
                total = sum(w for w, _m in known)
                own[f] = sum(w * m for w, m in known) / total if total else known[0][1]
            here = there
        return own, like, ""

    def _tail(self, chain, to, here, own, like):
        """Before the first look and after the last: for as long as it is seen, and BLIND pictures more."""
        n, out = chain.at, 0
        own[n], like[n] = here, 1.0
        while n != to:
            n += chain.step
            out = 0 if chain.to(n).sure(n) else out + 1
            if out > BLIND:
                break
            own[n], like[n] = chain.way[n] @ here, chain.like[n]

    def places(self):
        """({picture: box}, {picture: how sure}, why)."""
        own, like, why = self.ways()
        if why:
            return {}, {}, why
        frames = sorted(own)
        for a, b in zip(frames, frames[1:]):    # out of sight: evenly from where it was seen to where it was seen again
            for f in range(a + 1, b):
                own[f], like[f] = own[a] + (own[b] - own[a]) * (f - a) / float(b - a), 0.0
        frames, need = sorted(own), []
        first, middle = self.looks[0][1], np.ones(3)
        middle[:2] = (first[0] + first[2]) / 2.0, (first[1] + first[3]) / 2.0
        at = [own[f] @ middle for f in frames]
        size = [max(0.05, float(np.hypot(own[f][0, 0], own[f][1, 0]))) for f in frames]
        for f, (x, y, _one), k in zip(frames, at, size):
            left = [i for i in self.looks if i[0] <= f][-LOOKS_BESIDE:]
            right = [i for i in self.looks if i[0] > f][:LOOKS_BESIDE]
            box = together(carried(b, own[f] @ np.linalg.inv(own[n])) for n, b in left + right)
            need.append(((box[0] - x) / k, (box[1] - y) / k, (x - box[2]) / k, (y - box[3]) / k))     # less is more room
        wide = np.pad(np.array(need), ((2 * SMOOTH, 2 * SMOOTH), (0, 0)), mode="edge")
        least = np.array([wide[i:i + 2 * SMOOTH + 1].min(0) for i in range(len(need) + 2 * SMOOTH)])
        out = {}
        for i, (f, (x, y, _one), k) in enumerate(zip(frames, at, size)):
            x0, y0, x1, y1 = least[i:i + 2 * SMOOTH + 1].mean(0) * k
            box = (x + x0, y + y0, x - x1, y - y1)
            tall = box[3] - box[1]
            aside = max(ROOM_ASIDE * tall, ROOM_LONG * (box[2] - box[0])) + 2
            out[f] = (box[0] - aside, box[1] - ROOM_ABOVE * tall - 2, box[2] + aside, box[3] + ROOM_BELOW * tall + 2)
        return out, like, ""


def _one_word(a, b):
    """Are these two boxes of one look the same word? They lie in each other, or right beside each other on one line: what
    was still to be read beside a box is as far from it as the room the box had."""
    tall = min(a[3] - a[1], b[3] - b[1])
    return shared(a, b) > 0.4 or (max(a[0], b[0]) - min(a[2], b[2]) < 0.5 * tall
                                  and min(a[3], b[3]) - max(a[1], b[1]) > 0.5 * tall)


def _joined(boxes):
    """Boxes of one look, each word once."""
    out = []
    for b in boxes:
        b, rest = tuple(float(v) for v in b), []
        for o in out:
            if _one_word(b, o):
                b = together((b, o))
            else:
                rest.append(o)
        out = rest + [b]
    return out


def follow(pictures, looks):
    """{"boxes": {number of a picture: [box, ...]}, "sure": {number: 0 to 1, the least sure word on it}, "why": ""}. A box is
    (x0, y0, x1, y1) in pixels of the pictures and may reach out of them. `why` says what stopped it; there are no boxes then."""
    nothing = {"boxes": {}, "sure": {}, "why": "it was read in none of these pictures"}
    rows = dict((n, _joined(b)) for n, b in looks.items() if b and 0 <= n < len(pictures))
    if not rows:
        return nothing
    sizes, words = {}, []

    def at_size(box):
        k = 0
        while max(box[2] - box[0], box[3] - box[1]) / 2.0 ** k > SIDE:
            k += 1
        if k not in sizes:
            sizes[k] = pictures if not k else [cv2.resize(p, None, fx=0.5 ** k, fy=0.5 ** k, interpolation=cv2.INTER_AREA)
                                               for p in pictures]
        return k
    for n in sorted(rows):
        expected = [(w, k, w.expected(n)) for w, k in words]
        mine = {}
        for box in rows[n]:
            fits = [(shared(tuple(v * 0.5 ** k for v in box), there), i) for i, (_w, k, there) in enumerate(expected)]
            best = max(fits, default=(0.0, 0))
            if best[0] >= 0.3:
                mine.setdefault(best[1], []).append(tuple(v * 0.5 ** expected[best[1]][1] for v in box))
            else:
                k = at_size(box)
                words.append((_Word(sizes[k], n, tuple(v * 0.5 ** k for v in box)), k))
        for i, some in mine.items():
            expected[i][0].read(n, together(some))
    boxes, sure = dict((n, []) for n in range(len(pictures))), {}
    for w, k in words:
        got, like, why = w.places()
        if why:
            return dict(nothing, why=why)
        for n, box in got.items():
            boxes[n].append(tuple(float(v) * 2.0 ** k for v in box))
            sure[n] = min(sure.get(n, 1.0), like[n])
    if not all(boxes[n] for n in range(min(rows), max(rows) + 1)):
        return dict(nothing, why="it was read again after nothing of it had been seen for a while")
    return {"boxes": boxes, "sure": sure, "why": ""}
