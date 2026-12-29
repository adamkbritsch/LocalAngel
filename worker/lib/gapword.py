"""A clean word where a swear word was, in the voice of who swore: the sentence round the mute is
given to the voice model and it says what is missing (f5.Speaker.fill). run_voice.py asks.

WHY (the user's rule of 2026-12-28, after a trial in which a word said this way stood in for a muted
one): no mute is to be left empty. The voice is learned from the same sentence, just before
and after the mute, so nobody needs to know who speaks, and how it is said comes with it.

THE MUTE IS LONGER THAN THE WORD: it often takes a bit of its neighbours, and a sentence that comes
back without them is not the sentence. So what is left of it is listened to, laid beside its
subtitle in this edition's words, and whatever is in neither side of the mute is said in it with
the clean word (`parts`).

PROOF (`wrong`): the whole sentence is listened to again with the take in its place, and in the
mute there must be exactly those words."""

import collections
import difflib
import operator
import re

import numpy as np

import spelling

RATE = 24000
PEAK = 0.89                     # -1 dBFS
FADE_S = 0.012


# Of one mute: is any of what its speaker says heard beside it, only after it, which line of the
# text is it in, and what it took of somebody else's line (before it, after it)?
Own = collections.namedtuple("Own", "heard after turn others")


def _bare(token):
    return "".join(spelling.words(token))


def _tokens(text):
    return [t for t in str(text or "").split() if _bare(t)]


def _places(line, words):
    """[(first, last + 1)]: which tokens of the line each of the clean `words` is, in order, or None
    when the line does not have them all."""
    have, out, at = [_bare(t) for t in line], [], 0
    for word in words:
        want = [_bare(t) for t in _tokens(word)]
        # All of it, or the most of it there is: the word may be the transcript's.
        hit = next(((i, i + n) for n in range(len(want), 0, -1) for i in range(at, len(have) - n + 1)
                    if any(have[i:i + n] == want[k:k + n] for k in range(len(want) - n + 1))), None)
        if hit is None:
            return None
        out.append(hit)
        at = hit[1]
    return out


def _letters(token):
    """How long a token takes to say, in letters. A figure is said longer than it is written."""
    return sum(4 if c.isdigit() else 1 for c in _bare(token))


def _open(text):
    """A stretch a mute cuts off has no end of its own: the full stop there is the listener's."""
    return re.sub(r"[\s.,;:!?\u2026-]+$", "", text)


def parts(line, words, heard):
    """PURE. lay()'s sentence alone."""
    return lay(line, words, heard)[0]


# What subtitles leave out and somebody says all the same.
CALLS = frozenset(("ah", "hey", "oh", "okay", "well", "wow", "yeah"))


def calls(said, heard, first):
    """PURE. `said` of lay() with the "Oh," or "Hey," the film says right beside a mute, where the line has
    none: the last (or first) word there that both the worker (`heard`) and the first pass (`first`) hear."""
    out = list(said)
    for k in range(len(heard)):
        mine, theirs = _tokens(heard[k]), spelling.words(first[k])
        for i, at in ((2 * k + 1, -1), (2 * k - 1, 0)):         # the mute after this piece, and before it
            if not 0 < i < len(said) or not mine or not theirs:
                continue
            word, near = spelling.words(mine[at]), spelling.words(said[2 * k])
            if len(word) != 1 or word[0] not in CALLS or word[0] != theirs[at] \
                    or word[0] in spelling.words(said[i]) + (near[-3:] if at else near[:3]):
                continue
            out[2 * k] = " ".join(p for p in ((out[2 * k], mine[at]) if at else (mine[at], out[2 * k])) if p)
    return out


def _reach(line, heard):
    """PURE. (of `line`, of `heard`): how many of the line's words, from the first on, the last words
    heard before a mute are. What sounds like them is them ("laughter" is "laugh at her"); else a
    word heard is a word said. For the words after a mute, both come backwards."""
    best = max([(spelling.ratio(a, b), k, m) for k in range(1, len(line) + 1) for m in range(1, len(heard) + 1)
                for a, b in [("".join(line[:k]), "".join(heard[-m:]))]] or [(0.0, 0, 0)])
    return best[1:] if best[0] >= spelling.ALIKE else (min(len(line), len(heard)), len(heard))


def sides(line, words):
    """PURE. [[token], ...]: the words of the line before, between and after its clean `words`, or None when it does
    not have them. Which of them the film still says is asked by their letters (byletters.stretch)."""
    line = _tokens(line)
    places = _places(line, words)
    if places is None:
        return None
    return [line[p:q] for p, q in zip([0] + [b for _a, b in places], [a for a, _b in places] + [len(line)])]


def _told(line, at, heard, of, first, last):
    """PURE. What is said beside a mute: the line's own words `line`[at[0]:at[1]], and what is heard between two
    neighbours of them, or before (`first`) or after (`last`) them all, where the line has none. `heard` is
    [(number, token)], `of` the token of the line that a heard one is."""
    lo, hi = at
    known = [(k, of[j]) for k, (j, _t) in enumerate(heard) if j in of and lo <= of[j] < hi]
    if lo == hi:
        return [t for j, t in heard if j not in of]
    more = {}
    for (u, p), (v, q) in zip(known, known[1:]):
        if q == p + 1:
            more[q] = [t for _j, t in heard[u + 1:v]]
    if known and first:
        more[lo] = [t for _j, t in heard[:max(0, known[0][0] - (known[0][1] - lo))]]
    if known and last:
        more[hi] = [t for _j, t in heard[known[-1][0] + hi - known[-1][1]:]]
    return [t for i in range(lo, hi + 1) for t in more.get(i, []) + line[i:min(i + 1, hi)]]


def lay(line, words, heard, reach=None):
    """PURE. ([text, word, text, word, ..., text], [Own of each mute]): the sentence as it is to be
    said, by what is heard of it and what is not. `line` is its subtitle in this edition's words,
    with a line break where somebody else may begin to speak, `words` the clean word of each mute,
    `heard` what is heard before, between and after the mutes (one more than `words`).
    What a mute took of somebody else is not said in it. None for the second when the line does
    not have the words: nobody knows then who says them. `reach` is which of the line's words beside each mute
    (sides) are heard there, by their letters: then only the line says which words they are."""
    turns = [n for n, t in enumerate(str(line or "").split("\n")) for _t in _tokens(t)]
    line = _tokens(line)
    heard = [_tokens(h) for h in heard]
    places = _places(line, words)
    if places is None:
        out = []
        for i, h in enumerate(heard):
            text = " ".join(h)
            out += [_open(text) if i < len(words) else text] + ([str(words[i])] if i < len(words) else [])
        return out, None
    clean = set(i for a, b in places for i in range(a, b))
    left = [i for i in range(len(line)) if i not in clean]
    flat = [(n, t) for n, h in enumerate(heard) for t in h]
    of = {}                                     # the heard word's token of the line, by its number
    for block in difflib.SequenceMatcher(None, [_bare(line[i]) for i in left],
                                         [_bare(t) for _n, t in flat], autojunk=False).get_matching_blocks():
        for k in range(block.size):
            i, j = left[block.a + k], block.b + k
            n = flat[j][0]                      # and only on its own side of every mute
            if all((i < places[m][0]) == (n <= m) for m in range(len(places))):
                of[j] = i
    mine = [[j for j in range(len(flat)) if flat[j][0] == n] for n in range(len(heard))]
    text = [[line[of[j]] if j in of else flat[j][1] for j in m] for m in mine]
    muted = set()
    out, told, others = [], 0, []               # the line up to here is in a side of a mute already
    if reach is not None:
        ends = list(zip([0] + [b for _a, b in places], [a for a, _b in places] + [len(line)]))
        at = [(lo + i, lo + j) if j > i else (lo, lo) if not n else (hi, hi)
              for n, ((lo, hi), (i, j)) in enumerate(zip(ends, reach))]
        text = [_told(line, at[n], [(j, flat[j][1]) for j in mine[n]], of, not n, n == len(places))
                for n in range(len(ends))]
    for n, (a, b) in enumerate(places):
        # What is said in the mute: from after the last word heard before it to before the first heard
        # after it. A word heard there as something else is there all the same, and is the line's:
        # beside a mute a listener has half a sentence, and makes up the other half.
        lo = max(told, places[n - 1][1] if n else 0)
        hi = places[n + 1][0] if n + 1 < len(places) else len(line)
        if reach is not None:
            first, last = at[n][1], at[n + 1][0]
            muted |= set(range(first, last))
            out += [" ".join(text[n]), " ".join(line[i] for i in range(first, last) if turns[i] == turns[a])]
            others.append(tuple(" ".join(line[i] for i in range(first, last) if side(turns[i], turns[a]))
                                for side in (operator.lt, operator.gt)))
            continue
        seen = [k for k, j in enumerate(mine[n]) if j in of]
        known, at = (seen[-1] + 1, of[mine[n][seen[-1]]] + 1) if seen else (0, lo)
        more, m = _reach([_bare(t) for t in line[at:a]], [_bare(flat[j][1]) for j in mine[n][known:]])
        first = at + more
        if seen or m <= a - lo + 1:
            text[n][len(text[n]) - m:] = line[at:first]
        after = mine[n + 1]
        seen = [k for k, j in enumerate(after) if j in of]
        known, at = (seen[0], of[after[seen[0]]]) if seen else (len(after), hi)
        more, m = _reach([_bare(t)[::-1] for t in line[b:at][::-1]],
                         [_bare(flat[j][1])[::-1] for j in after[:known][::-1]])
        last = at - more
        if not after and n + 1 < len(places):   # nothing between two mutes: the first says it all
            last = told = hi
        if seen or m <= hi - b + 1:
            told = max(told, at)
            text[n + 1][:m] = line[last:at]
            mine[n + 1] = after[m:]
        muted |= set(range(first, last))
        out += [" ".join(text[n]), " ".join(line[i] for i in range(first, last) if turns[i] == turns[a])]
        others.append(tuple(" ".join(line[i] for i in range(first, last) if side(turns[i], turns[a]))
                            for side in (operator.lt, operator.gt)))
    own = []
    for (a, _b), other in zip(places, others):
        there = [i for i in range(len(line)) if turns[i] == turns[a] and i not in muted]
        own.append(Own(bool(there), bool(there) and there[0] > a, turns[a], other))
    return out + [" ".join(text[-1])], own


def length(text):
    """PURE. How much there is to say, in letters."""
    return sum(_letters(t) for t in _tokens(text))


def nearest(text, word, letters):
    """PURE. As much of what is said in a mute as `letters` letters hold: the clean word, and its
    neighbours from the nearest on."""
    return around(text, word, letters)[1]


def around(text, word, letters):
    """PURE. (before, nearest(), after): what there is no time for on either side of it."""
    said = _tokens(text)
    (lo, hi), = _places(said, [word]) or [(0, len(said))]
    size = [_letters(t) for t in said]
    while True:
        more = [(i, p, q) for i, p, q in ((lo - 1, lo - 1, hi), (hi, lo, hi + 1)) if 0 <= i < len(said)]
        more = [m for m in more if sum(size[m[1]:m[2]]) <= letters]
        if not more:
            return " ".join(said[:lo]), " ".join(said[lo:hi]), " ".join(said[hi:])
        _i, lo, hi = more[0]


def wrong(said, i, heard, others=("", "")):
    """PURE. (why, what is heard in it) for the mute whose words are said[i] of `parts`: "" when the
    `heard` sentence has exactly those words there. Outside it the film itself is heard, and how a
    listener writes that down is nothing against the take. `others` are the words of somebody else's
    line the mute was thought to have taken (Own): heard at its edge they are the film's after all."""
    first = None
    for before, after in ((0, 0), (0, 1), (1, 0), (1, 1)):
        parts = list(said)
        parts[i - 1] = " ".join(p for p in (parts[i - 1], before * others[0]) if p)
        parts[i + 1] = " ".join(p for p in (after * others[1], parts[i + 1]) if p)
        got = _wrong(parts, i, heard, before * len(spelling.words(others[0])), after * len(spelling.words(others[1])))
        if not got[0]:
            return got
        first = first or got
    return first


def _wrong(said, i, heard, before, after):
    """PURE. wrong() for the words of said[i], and so many before and after it that have to be there."""
    mine = [spelling.words(p) for p in said]
    lo = sum(len(p) for p in mine[:i])
    hi = lo + len(mine[i])
    want, got = [w for p in mine for w in p], spelling.words(heard)
    p, q = lo - before, hi + after
    bad = [d for d in spelling.differences(want, got)
           if (d[0] < q and d[1] > p) or (d[0] == d[1] and p <= d[0] <= q)]
    at = set()
    for op, a0, a1, b0, b1 in difflib.SequenceMatcher(None, want, got, autojunk=False).get_opcodes():
        if op == "equal" or a1 - a0 == b1 - b0:
            at |= set(b0 + k - a0 for k in range(max(a0, lo), min(a1, hi)))
        elif (a0 < hi and a1 > lo) or (a0 == a1 and lo <= a0 <= hi):
            at |= set(range(b0, b1))
    there = " ".join(got[k] for k in sorted(at))
    if not bad:
        return "", there
    return "other words are heard in it" if there else "no words are heard in it", there


def alone(said, i, word, there, whole):
    """PURE. "" when what is heard in the mute alone (`there`) is what was to be said in it, said[i]
    of `parts`, or why not. Its clean `word` has to be there. A neighbour may be missing if the
    `whole` sentence has something where it belongs, which then is the film's own."""
    mine = [spelling.words(p) for p in said]
    want, got = mine[i], spelling.words(there)
    if not got:
        return "no words are heard in it"
    if not spelling.differences(want, got):
        return ""
    must, lo = spelling.words(word), sum(len(p) for p in mine[:i])
    filled = set()
    for _op, a0, a1, b0, b1 in difflib.SequenceMatcher(None, [w for p in mine for w in p],
                                                       spelling.words(whole), autojunk=False).get_opcodes():
        if a1 - a0 == b1 - b0:
            filled |= set(range(a0, a1))
    for k in range(len(want) - len(got) + 1):
        if want[k:k + len(got)] == got and any(got[j:j + len(must)] == must for j in range(len(got))) \
                and all(lo + j in filled for j in range(len(want)) if not k <= j < k + len(got)):
            return ""
    return "other words are heard in it"


def outside(x, gaps):
    """PURE. How loud `x` is outside its gaps, rms."""
    keep = np.ones(len(x), dtype=bool)
    for lo, hi in gaps:
        keep[max(0, int(lo)):int(hi)] = False
    y = np.asarray(x, dtype=np.float64)[keep]
    return float(np.sqrt((y ** 2).mean())) if len(y) else 0.0


def cut(take, real, gaps, i, n):
    """The i-th gap of a take, as it goes into the film: `n` samples at 48 kHz, as loud beside the
    sentence as the model said it (`real` is the sentence, silent in its gaps), no click at either
    end. Both at RATE; `gaps` in samples of it."""
    import julius
    import torch
    m = min(len(take), len(real))
    loud = outside(real[:m], gaps) / max(outside(take[:m], gaps), 1e-9)
    lo, hi = gaps[i]
    x = np.asarray(take[int(lo):int(hi)], dtype=np.float32) * loud
    y = julius.resample_frac(torch.as_tensor(x), 1, 2).numpy() if len(x) else x
    y = np.concatenate([y[:n], np.zeros(max(0, n - len(y)), dtype=np.float32)])
    top = float(np.abs(y).max()) if len(y) else 0.0
    if top > PEAK:
        y *= PEAK / top
    f = min(len(y) // 4, int(FADE_S * 2 * RATE))
    if f:
        y[:f] *= np.linspace(0.0, 1.0, f, dtype=np.float32)
        y[len(y) - f:] *= np.linspace(1.0, 0.0, f, dtype=np.float32)
    return y.astype(np.float32)
