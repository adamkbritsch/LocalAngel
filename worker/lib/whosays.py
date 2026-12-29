"""Who says a line that nobody can hear, because a mute took all of it, or too much for its voiceprint.

The talk round it tells. In one scene two or three people take turns, and most of the turns are heard: their
voiceprint names them. For the line in question that leaves how each turn follows the one before: a sentence that
goes on is the same person's, a "Yes." after a question is not. Talk.who() weighs all of it at once, from up to
12 turns before the line to 12 after it, and says who it is and how likely.

THE NUMBERS WERE COUNTED (2026-12-29) on 1458 pairs of turns of two films whose speakers are known, learned on one
and tried on the other. A line of which nothing is heard, held out: where the chance is SURE or more, it was right
94 times in 100 (and says somebody for 1 line in 3 to 5). A line that is heard, but not well enough for
voiceprint.sure: 96 in 100, if what is heard is most like that person too, and 92 without that. Below SURE nobody
says it: a line in the wrong voice misleads more than no line.

Not in it, because they did not help: the pitch of what is heard (94.0 against 93.7 in 100), and the pauses between
captions of less than a second and a half, which are the subtitler's and not the talk's."""
import re

import numpy as np

import voiceprint

SURE = 0.9
TURNS = 12               # as many turns on each side of it are weighed,
APART_S = 8.0            # up to a pause of this: then it is another talk
SCENE_S = 60.0           # who says something this near is in the scene,
SAYS_S = 1.5             # if it is as much as this altogether
KNOWN_S = 0.8            # a shorter turn names nobody
HEARD_S = 0.3            # and of a turn of which less is left nothing is told
HERE_S = 3.0             # how somebody sounds here counts from this much on
NOBODY = 0.04            # that it is somebody who is not in the scene,
NOBODY_LIKE = 0.22       # and what is heard of them is as like as this
STEEP = ((0.65, 18.0), (1.0, 22.0), (float("inf"), 24.0))      # what a voiceprint's likeness weighs, by its seconds
AT_LEAST, AT_MOST = 0.02, 0.985

ANSWERS = re.compile(r"^(yes|yeah|yep|no|nope|okay|ok|oh|well|sure|right|really|hm+|uh-huh|mm-hm+|what\?|why\?)\b", re.I)
JOINS = re.compile(r"^(and|but|so|or|because|'cause|then|which|who|that)\b", re.I)
CALLS = re.compile(r", [A-Z][a-z]+[.?!]*$")

ALWAYS = 0.72


def _words(text):
    return re.findall(r"[a-z']+", text.lower())


def _echo(p, t):
    """"You sold it?" after "I sold it": two of its words are in the turn before."""
    a, b = _words(p["text"]), _words(t["text"])
    return t["text"].endswith("?") and bool(set(zip(a, a[1:])) & set(zip(b, b[1:])))


# What tells that the one who spoke last goes on (+) or that it is somebody else (-): p is the turn before, t this one.
CLUES = (
    (-2.08, lambda p, t: p["cap"] == t["cap"]),                                  # two people in one caption
    (-0.97, lambda p, t: p["cap"] != t["cap"] and (t["dash"] or p["of"] == 2 and t["of"] == 2)),
    (-0.17, lambda p, t: p["cap"] != t["cap"] and p["of"] == 2 and not t["dash"] and t["of"] != 2),
    (-0.63, lambda p, t: t["begin"] - p["end"] >= 4),
    (-0.14, lambda p, t: 1.5 <= t["begin"] - p["end"] < 4),
    (-1.03, lambda p, t: p["text"].endswith("?")),
    (+1.89, lambda p, t: p["text"][-1:] not in ".?!\""),                         # the sentence is not at its end
    (+0.78, lambda p, t: p["text"].endswith(("...", "--"))),
    (+1.25, lambda p, t: t["text"][:1].islower() or t["text"].startswith("...")),
    (-1.66, lambda p, t: bool(ANSWERS.match(t["text"]))),
    (+0.43, lambda p, t: bool(JOINS.match(t["text"]))),
    (-0.30, lambda p, t: len(t["text"]) < 14),
    (+0.68, lambda p, t: len(p["text"]) > 45 and len(t["text"]) > 25),
    (-0.37, _echo),
    (+0.64, lambda p, t: bool(CALLS.search(p["text"]))),
)


def goes_on(p, t):
    """PURE. How likely the one who said `p` says `t` too, the turn after it."""
    x = ALWAYS + sum(w for w, clue in CLUES if clue(p, t))
    return min(AT_MOST, max(AT_LEAST, 1.0 / (1.0 + np.exp(-x))))


def _sum(x, axis):
    top = x.max()
    return np.log(np.exp(x - top).sum(axis=axis)) + top


class Talk(object):
    """`turns` is everything the film says, in order, muted or not: [{"a", "b": where it is spoken, "begin",
    "end": where it is on the screen, "text", "cap": its caption, "of": how many people that has, "dash",
    "near": too near a mute to name anybody}]. `cast` is the film's voices (voiceprint.Cast) and `listen` says for some turns what
    may be heard of each: [(voiceprint or None, seconds)]. Only what is near a line in question is listened to."""

    def __init__(self, turns, cast, listen):
        self.turns, self.cast, self._listen = turns, cast, listen
        self.mid = np.array([(t["begin"] + t["end"]) / 2.0 for t in turns])
        self.heard, self.voice = {}, {}

    def _hear(self, first, last):
        """Everything from `first` to `last` has been listened to."""
        new = [n for n in range(first, last + 1) if n not in self.heard]
        for n, (v, seconds) in zip(new, self._listen([self.turns[n] for n in new]) if new else []):
            t = self.turns[n]
            self.heard[n], self.voice[n] = (v, seconds) if v is not None and seconds >= HEARD_S else (None, 0.0), None
            if v is not None and not t.get("near") and t["b"] - t["a"] >= KNOWN_S:
                w = self.cast.whose(v, t["a"], t["b"])
                self.voice[n] = w[0] if voiceprint.sure(w) else None

    def _says(self, n):
        """{voice: seconds} of what is said round turn `n`, itself left out."""
        out = {}
        for i in np.flatnonzero(np.abs(self.mid - self.mid[n]) <= SCENE_S):
            k = self.voice.get(int(i))
            if k is not None and i != n:
                out[k] = out.get(k, 0.0) + self.turns[i]["b"] - self.turns[i]["a"]
        return dict((k, s) for k, s in out.items() if s >= SAYS_S)

    def _likes(self, v, voices, i, n):
        """How like each of `voices` this is, as in the whole film and round turn `i`, `i` and `n` left out."""
        out = []
        for k in voices:
            mine = [int(j) for j in np.flatnonzero(np.abs(self.mid - self.mid[i]) <= SCENE_S)
                    if self.voice.get(int(j)) == k and j not in (i, n) and self.heard[int(j)][0] is not None]
            long = [self.turns[j]["b"] - self.turns[j]["a"] for j in mine]
            like = float(self.cast.centre[k] @ v)
            if sum(long) >= HERE_S:
                m = sum(self.heard[j][0] * s for j, s in zip(mine, long))
                like = (like + float(m @ v) / max(float(np.linalg.norm(m)), 1e-9)) / 2.0
            out.append(like)
        return np.array(out)

    def _at(self, a, b):
        """The turn that is said from `a` to `b`, or None."""
        both = [min(b, t["end"]) - max(a, t["begin"]) for t in self.turns]
        n = max(range(len(both)), key=both.__getitem__, default=None)
        return n if n is not None and both[n] > 0 else None

    def who(self, a, b, piece=None):
        """(voice, chance) of the line that is said from `a` to `b` seconds, or None where nobody can be told.
        `piece` is what is heard of it, (voiceprint, seconds), if anything is."""
        n = self._at(a, b)
        if n is None:
            return None
        first = last = n
        while first > 0 and n - first < TURNS and self.turns[first]["begin"] - self.turns[first - 1]["end"] < APART_S:
            first -= 1
        while last + 1 < len(self.turns) and last - n < TURNS and \
                self.turns[last + 1]["begin"] - self.turns[last]["end"] < APART_S:
            last += 1
        near = np.flatnonzero((self.mid >= self.mid[first] - SCENE_S) & (self.mid <= self.mid[last] + SCENE_S))
        self._hear(int(near[0]), int(near[-1]))
        says = self._says(n)
        voices = sorted(says)
        if not voices:
            return None
        k = len(voices)
        share = np.array([says[v] + 1.0 for v in voices])
        start = np.append(share / share.sum() * (1 - NOBODY), NOBODY)

        def told(i):
            v, seconds = (piece or (None, 0.0)) if i == n else self.heard[i]
            if v is None or seconds < HEARD_S:
                return np.zeros(k + 1)
            return np.append(self._likes(v, voices, i, n), NOBODY_LIKE) * next(s for at, s in STEEP if seconds < at)

        def follows(i):
            stay = goes_on(self.turns[i - 1], self.turns[i])
            t = np.tile(start, (k + 1, 1))
            np.fill_diagonal(t, 0.0)
            t *= ((1 - stay) / t.sum(axis=1))[:, None]
            np.fill_diagonal(t, stay)
            return np.log(t + 1e-9)

        before = told(first) + np.log(start)
        for i in range(first + 1, n + 1):
            before = _sum(before[:, None] + follows(i), 0) + told(i)
        after = np.zeros(k + 1)
        for i in range(last, n, -1):
            after = _sum(follows(i) + (told(i) + after)[None], 1)
        p = np.exp(before + after - (before + after).max())
        best = int(p.argmax())
        if best == k:
            return None
        if piece and piece[0] is not None and piece[1] >= HEARD_S and \
                int(self._likes(piece[0], voices, n, n).argmax()) != best:
            return None                         # the talk says one, and what is heard of it another
        return voices[best], float(p[best] / p.sum())
