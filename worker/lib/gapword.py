"""A clean word where a swear word was, in the voice of who swore: the sentence round the mute is
given to the voice model and it says what is missing (f5.Speaker.fill). run_voice.py asks.

WHY (user, 2026-12-28: "I want every mute covered with an audio thing", of a trial in which a word
said this way stood in for a muted one). The voice is learned from the same sentence, just before
and after the mute, so nobody needs to know who speaks, and how it is said comes with it.

THE MUTE IS LONGER THAN THE WORD: it often takes a bit of its neighbours, and a sentence that comes
back without them is not the sentence. So what is left of it is listened to, laid beside its
subtitle in this edition's words, and whatever is in neither side of the mute is said in it with
the clean word (`parts`).

PROOF (`wrong`): the whole sentence is listened to again with the take in its place, and in the
mute there must be exactly those words."""

import difflib
import re

import numpy as np

import spelling

RATE = 24000
PEAK = 0.89                     # -1 dBFS
FADE_S = 0.012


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
    """PURE. [text, word, text, word, ..., text]: the sentence as it is to be said, by what is heard
    of it and what is not. `line` is its subtitle in this edition's words, `words` the clean word of
    each mute, `heard` what is heard before, between and after the mutes (one more than `words`)."""
    line = _tokens(line)
    heard = [_tokens(h) for h in heard]
    places = _places(line, words)
    if places is None:
        out = []
        for i, h in enumerate(heard):
            text = " ".join(h)
            out += [_open(text) if i < len(words) else text] + ([str(words[i])] if i < len(words) else [])
        return out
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
    out, told = [], 0                           # the line up to here is in a side of a mute already
    for n, (a, b) in enumerate(places):
        # What is said in the mute: from after the last word heard before it to before the first heard
        # after it. A word heard there as something else is there all the same, and is the line's:
        # beside a mute a listener has half a sentence, and makes up the other half.
        lo = max(told, places[n - 1][1] if n else 0)
        hi = places[n + 1][0] if n + 1 < len(places) else len(line)
        seen = [k for k, j in enumerate(mine[n]) if j in of]
        known, at = (seen[-1] + 1, of[mine[n][seen[-1]]] + 1) if seen else (0, lo)
        first = min(a, at + len(mine[n]) - known)
        if seen or len(mine[n]) <= a - lo + 1:
            text[n][len(text[n]) - len(mine[n]) + known:] = line[at:first]
        after = mine[n + 1]
        seen = [k for k, j in enumerate(after) if j in of]
        known, at = (seen[0], of[after[seen[0]]]) if seen else (len(after), hi)
        last = max(b, at - known)
        if not after and n + 1 < len(places):   # nothing between two mutes: the first says it all
            last = told = hi
        if seen or len(after) <= hi - b + 1:
            told = max(told, at)
            text[n + 1][:known] = line[last:at]
            mine[n + 1] = after[known:]
        out += [" ".join(text[n]), " ".join(line[first:last])]
    return out + [" ".join(text[-1])]


def nearest(text, word, letters):
    """PURE. As much of what is said in a mute as `letters` letters hold: the clean word, and its
    neighbours from the nearest on."""
    said = _tokens(text)
    (lo, hi), = _places(said, [word]) or [(0, len(said))]
    size = [_letters(t) for t in said]
    while True:
        more = [(i, p, q) for i, p, q in ((lo - 1, lo - 1, hi), (hi, lo, hi + 1)) if 0 <= i < len(said)]
        more = [m for m in more if sum(size[m[1]:m[2]]) <= letters]
        if not more:
            return " ".join(said[lo:hi])
        _i, lo, hi = more[0]


def wrong(said, i, heard):
    """PURE. (why, what is heard in it) for the mute whose words are said[i] of `parts`: "" when the
    `heard` sentence has exactly those words there. Outside it the film itself is heard, and how a
    listener writes that down is nothing against the take."""
    mine = [spelling.words(p) for p in said]
    lo = sum(len(p) for p in mine[:i])
    hi = lo + len(mine[i])
    want, got = [w for p in mine for w in p], spelling.words(heard)
    bad = [d for d in spelling.differences(want, got)
           if (d[0] < hi and d[1] > lo) or (d[0] == d[1] and lo <= d[0] <= hi)]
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
