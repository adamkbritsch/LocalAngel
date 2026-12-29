"""Which seconds of a caption are whose.

WHY. Who says a line is asked of the film's own sound in that line's time (worker/lib/voiceprint.py), and so
is what a voice is learned from. A caption of two people has one time for both. Shared out by how many
letters each says, the border was more than 0.3 s off in every third such caption of two films
(measured 2026-12-29), and a "Yes. Yes." is no line of its own (spoken.said), so there the whole time was held to
be the other one's, and a question came in the voice of whoever answers it.

So the first pass says where the border is: where the last word of the one was heard and the first
of the other. Where it did not hear them, each has only what is surely theirs, away from the middle, and
where that is too little, nothing: then nobody is known to speak (voiceprint.sure), which misleads
nobody. A guess would."""

import collections
import difflib
import re

import spoken

# One person's part of a caption: when it begins and ends, `own` the seconds only they are heard in ([x, x]
# where that is too little or not known), what it says, and is there nobody else in the caption.
Turn = collections.namedtuple("Turn", "begin end own text alone")

LEAST_S = 0.4       # voiceprint.LEAST_S: a print of less is a print of nothing
APART_S = 0.6       # the border by letters is within this of the real one, 95 of 100 times
BESIDE_S = 0.6      # a word belongs to a caption this far outside it
AFTER_S = 0.1       # whisper's mark lies this long before a word's sound stops
FAR_S = 1.0         # a border further than this from where the letters put it is another place's
SAME = .5           # so much of a line's letters are those of its caption's
SURELY = .2         # and so much more than of the other person's

_TWO = re.compile(r"(?m)^\s*-\s+")


def people(text):
    """PURE. The lines of one caption by who says them: two for a caption of two people."""
    rows = str(text or "").splitlines()
    if len(rows) == 2 and all(_TWO.match(r) for r in rows):
        return rows
    return [" ".join(rows)]


def _letters(text):
    return re.sub(r"[\W_]", "", str(text or "").lower())


def _alike(a, b):
    return difflib.SequenceMatcher(None, _letters(a), _letters(b), autojunk=False).ratio()


def _heard(a, b, words):
    """PURE. [(letters, start, end)] seconds of what the first pass heard in the caption's time. A word
    begins where the one before it was marked, which is a little before that one stops."""
    out = []
    for w in words or []:
        try:
            exact = w.get("exact_cs")
            p, q = [float(t) / 100.0 for t in exact or (w["start_cs"], w["end_cs"])]
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
        if _letters(w.get("text")) and a - BESIDE_S <= (p + q) / 2.0 <= b + BESIDE_S:
            out.append((_letters(w["text"]), p, q, bool(exact)))
    out.sort(key=lambda w: w[1:3])
    ends = [w[2] if w[3] or i + 1 == len(out) else min(w[2], out[i + 1][1]) for i, w in enumerate(out)]
    return [(w[0], round(w[1] if w[3] else w[1] + AFTER_S, 3), round(max(w[1], e), 3)) for w, e in zip(out, ends)]


def _met(said, heard):
    """PURE. [(which word of `said`, which of `heard`)]: those that are the same, in order, letter by letter."""
    def owners(words):
        return [i for i, w in enumerate(words) for _c in w]
    mine, theirs, same = owners(said), owners(heard), collections.Counter()
    for i, j, n in difflib.SequenceMatcher(None, "".join(said), "".join(heard), autojunk=False).get_matching_blocks():
        for k in range(n):
            same[mine[i + k], theirs[j + k]] += 1
    return sorted(at for at, n in same.items() if 2 * n >= len(said[at[0]]) and 2 * n >= len(heard[at[1]]))


def _border(a, b, two, words):
    """PURE. (the first one's last sound, the second one's first), or None where that was not heard."""
    said = [[_letters(w) for w in p.split() if _letters(w)] for p in two]
    heard = _heard(a, b, words)
    if not all(said) or not heard:
        return None
    n = len(said[0])
    met = _met(said[0] + said[1], [w[0] for w in heard])
    last = max([m for m in met if m[0] < n] or [None], key=lambda m: m or 0)
    first = min([m for m in met if m[0] >= n] or [None], key=lambda m: m or 0)
    if first and first[0] == n:
        end = min(heard[first[1]][1], heard[first[1] - 1][2]) if first[1] else a
        return end, heard[first[1]][1]
    if last and last[0] == n - 1 and last[1] + 1 < len(heard):
        return heard[last[1]][2], heard[last[1] + 1][1]
    if last and first and last[1] < first[1]:
        return heard[last[1]][2], heard[first[1]][1]
    return None


def shares(a, b, two, words):
    """PURE. [Turn, Turn]: the time of a caption of two people, seconds."""
    size = [max(1, len(p)) for p in two]
    middle = a + (b - a) * size[0] / float(sum(size))
    border = _border(a, b, two, words)
    if border and (abs(border[1] - middle) > max(FAR_S, (b - a) / 2.0) or not a < border[1] < b):
        border = None
    end, begin = border or (round(middle - APART_S, 3), round(middle + APART_S, 3))

    def own(x, y, none):
        return [x, y] if y - x >= LEAST_S else [none, none]
    turn = begin if border else middle
    return [Turn(a, turn, own(a, min(end, turn), a), two[0], False), Turn(turn, b, own(begin, b, b), two[1], False)]


def _caption(parts, a, b, cues):
    """PURE. (start, end, who says what) of the film's own caption the line `parts` is, or the line itself. In
    the subtitles somebody may be there whose line was left out of it."""
    best = None
    for c in cues or []:
        try:
            p, q = float(c["start_cs"]) / 100.0, float(c["end_cs"]) / 100.0
        except (KeyError, TypeError, ValueError):
            continue
        if min(b, q) - max(a, p) < (b - a) / 2.0:
            continue
        text = "\n".join(spoken.said(c.get("text"), noises=True))
        like = max([_alike(" ".join(parts), text)] + [_alike(" ".join(parts), t) for t in people(text)])
        if text and (best is None or (like, len(people(text))) > best[0]):
            best = ((like, len(people(text))), (p, q, people(text)))
    return best[1] if best else (a, b, parts)


def of(parts, a, b, cues=None, words=None):
    """PURE. A Turn for each of `parts`, the lines of one caption that is up from `a` to `b` (people(), as an
    edition words them). `cues` are the film's own captions, `words` what the first pass heard."""
    p, q, all_of_it = _caption(parts, a, b, cues)
    if len(parts) > len(all_of_it):
        p, q, all_of_it = a, b, parts
    if len(all_of_it) < 2:
        return [Turn(a, b, [a, b], parts[0], True)]
    both = shares(p, q, all_of_it, words)
    if len(parts) == 2:
        mine = both
    else:
        like = [_alike(parts[0], t) for t in all_of_it]
        n = like.index(max(like))
        mine = [both[n]] if like[n] >= SAME and like[n] - like[1 - n] >= SURELY else [Turn(a, b, [a, a], parts[0], False)]

    def inside(t):
        return min(b, max(a, t))
    out = []
    for t, text in zip(mine, parts):
        x, y = inside(t.own[0]), inside(t.own[1])
        out.append(Turn(inside(t.begin), inside(t.end), [x, y if y - x >= LEAST_S else x], text, False))
    return out
