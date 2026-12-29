"""Which words of a line does the film still say itself beside a mute, and does a take really say its own? By their
letters, as the aligner scores them (run_align.py). PURE, all of it.

WHY (2026-12-29): what is left of a line beside a mute is a third of a second as often as not. A listener with a
language model makes "Thank you." of the "What the" that is said there, or writes down what should be there and is
not. Then the clean word came with words the film had just said, squeezed into its mute, or with a question word
that is not the subtitle's. The LINE says which words there are; the letters say on which side of the mute."""
import numpy as np

import run_align

SKIPPED = 6.0                   # what a word of the subtitle that nobody says costs, in log probability
# And what speaks for a word before any sound does, a letter: film sound is hard to read. MEASURED on 1,200 lines' ends
# of Drive and Pulp Fiction beside a mute of our own, up to three words from it: with none, 87 in 100 words that are
# all there are found; with this 98, half of those that are cut in half, and 6 in 100 of those that are not there.
A_LETTER = 4.0
NOT_SAID = -99.0
_NEVER = -1e18


def spelled(word, vocab):
    """The letters of a word the aligner knows, or "" (a figure: how it is said, who knows)."""
    return "".join(c for c in str(word).upper().replace("\u2019", "'") if c in vocab and (c.isalpha() or c == "'"))


def stretch(logp, words, vocab, since=True, to=True):
    """(i, j): `words`[i:j] are what is said in the frames `logp` ([frames, letters], log probabilities), the
    best way through all of them: a letter nobody can hear costs, and so does one that is heard and has no word.
    `since`: the first words may be missing, a mute before has them; `to`: the last ones may. Any other word that is
    missing is one the subtitle has and nobody says (SKIPPED). (n, n) or (0, 0) when none is said."""
    n = len(words)
    none = (0, 0) if to else (n, n)
    if logp is None or not len(logp) or not n:
        return none
    pad = logp[:, vocab[run_align.BLANK]]
    rest = np.logaddexp(pad, logp[:, vocab[run_align.BAR]])
    # A state for the pause before each word, one for each of its letters and for the nothing between two of them, one
    # for the pause after the last word there is. A figure is letters too: any.
    kind, cols, first, last, letter, bonus = [], [], [], [], [], []
    for w in words:
        kind.append(0)
        cols.append(rest)
        letter.append(None)
        text = spelled(w, vocab) or None
        first.append(len(cols))
        bonus.append(A_LETTER * len(text or ""))
        for k, c in enumerate(text or "?"):
            if k:
                kind.append(1)
                cols.append(pad)
                letter.append(None)
            kind.append(2)
            cols.append(logp[:, vocab[c]] if text else logp.max(axis=1))
            letter.append(c if text else None)
        last.append(len(cols) - 1)
    first, last, at = np.array(first), np.array(last), np.array(first) - 1
    e, size, order = np.stack(cols, 1), len(cols), np.arange(n)
    # Two letters in a row need nothing between them unless they are the same one.
    hop = np.array([s >= 2 and kind[s] == 2 and kind[s - 2] == 2 and letter[s] != letter[s - 2] for s in range(size)])
    free = 0.0 if since else SKIPPED
    v, who = np.full(size, _NEVER), np.zeros(size, dtype=int)      # the best way to each state, and its first word
    v[at] = -free * order
    who[at] = order
    v[first] = v[at] + bonus
    who[first] = order
    v = v + e[0]
    end, begun = np.full(n, _NEVER), np.zeros(n, dtype=int)         # the k-th word is said and nothing since
    for t in range(1, len(e)):
        # out of a word: into the pause after it, which is the pause before the next
        done, whose = v[last], who[last]
        better = done > end
        end, begun = np.where(better, done, end) + rest[t], np.where(better, whose, begun)
        old, was = v, who
        v, who = old.copy(), was.copy()
        old[at] += bonus                        # which is the way into a word's first letter
        for step, ok in ((1, np.arange(size) > 0), (2, hop)):
            came = np.roll(old, step)
            up = ok & (came > v)
            v, who = np.where(up, came, v), np.where(up, np.roll(was, step), who)
        # words nobody says are stepped over
        gate = v[at] + SKIPPED * order
        top = np.maximum.accumulate(gate)
        src = np.maximum.accumulate(np.where(gate >= top, order, 0))
        v[at], who[at] = top - SKIPPED * order, np.where(src == order, who[at], who[at][src])
        v = v + e[t]
    done = np.maximum(end, v[last])
    begun = np.where(v[last] > end, who[last], begun)
    if not to:
        done = done - SKIPPED * (n - 1 - order)
    k = int(np.argmax(done))
    nothing = float(rest.sum()) - (0.0 if since or to else SKIPPED * n)
    return (int(begun[k]), k + 1) if done[k] > nothing else none


def scores(logp, words, vocab):
    """How surely each of `words` is said in the frames `logp`, in this order: 0 is certain, below about -2 it is a
    guess (run_align.align). NOT_SAID for all where there is no room for them."""
    ids, own = run_align.letters(list(words), vocab)
    got = run_align.align(logp, ids, own, len(words), vocab[run_align.BLANK]) if len(logp) else None
    return [float(s) for _p, _q, s, _each in got] if got else [NOT_SAID] * len(words)
