"""Is what a listener wrote down what was to be said? PURE, all of it.

A listener spells a name as it likes ("Fabian" for Fabienne), a number in figures and "pot belly"
as one word: none of that is another word. A word missing, added or changed is: what is said has to
stay with the story, which comes right after censorship (the user's rule, 2026-12-28)."""

import difflib
import re

_NUMBERS = dict(enumerate("zero one two three four five six seven eight nine ten eleven twelve".split()))
_SPELLINGS = {"ok": ("okay",), "geez": ("jeez",), "alright": ("allright",), "gotta": ("got", "to"), "gonna": ("going", "to"),
              "wanna": ("want", "to"),
              # and what nobody can tell apart by ear
              "too": ("to",), "two": ("to",), "youre": ("your",), "theyre": ("their",), "there": ("their",)}
_SHORT = {"em": ("them", "him")}   # what is said so short is either, by ear
_HAVE = ("i", "you", "we", "they")  # "I been", "we got": a listener's grammar puts the "'ve" in
ALIKE = 0.7                     # letters two spellings of one word share, at least
LONG = 6                        # letters: in a shorter one a vowel makes another word


def words(text):
    """The words of a text, lower case, without their marks and without what is in brackets."""
    text = re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", str(text or "").lower().replace("\u2019", "'"))
    out = []
    for w in re.findall(r"[a-z0-9']+", text):
        w = re.sub(r"in'$", "ing", w).replace("'", "")
        w = _NUMBERS.get(int(w), w) if w.isdigit() else w
        out += _SPELLINGS.get(w, (w,))
    return [w for w in out if w]


def _sound(word):
    """The consonants of a word by how they sound."""
    w = re.sub(r"[sc]?ch|sch", "C", word)
    for a, b in (("ph", "f"), ("ck", "k"), ("x", "ks"), ("q", "k"), (r"c(?=[eiy])", "s"),
                 ("c", "k"), (r"g(?=[eiy])", "j"), ("z", "s"), ("[aeiouyhw]", "")):
        w = re.sub(a, b, w)
    return re.sub(r"(.)\1+", r"\1", w)


def ratio(a, b):
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() if a and b else 0.0


def _start(word):
    """A word as far as its first vowel."""
    return (re.match(r"[^aeiouy]*[aeiouy]?", word) or [""])[0]


def same(a, b):
    """Are these two spellings of one word? Only of a long one, a name mostly: "where" and what one
    vowel makes of it are two words, and so are "what" and "that"."""
    if a == b or b in _SHORT.get(a, ()) or a in _SHORT.get(b, ()):
        return True
    return min(len(a), len(b)) >= LONG and _start(a) == _start(b) and _sound(a) == _sound(b) \
        and ratio(a, b) >= ALIKE


def _runs_on(said, heard, after):
    """Is `heard` the word `said` with what the next one brings? "Fella storage" is "fellas storage"."""
    if not after:
        return False
    return (heard == said + after[0][0] and len(said) >= 4) or \
        (said in _HAVE and heard == said + "ve" and after[0] in ("been", "got"))


def differences(said, heard):
    """[(a0, a1, b0, b1)]: the stretches of the words `heard` ([b0, b1)) that are not those of the
    words `said` ([a0, a1)). Words run together or taken apart are the same words."""
    out = []
    for op, a0, a1, b0, b1 in difflib.SequenceMatcher(None, said, heard, autojunk=False).get_opcodes():
        if op == "equal" or same("".join(said[a0:a1]), "".join(heard[b0:b1])):
            continue
        if a1 - a0 == b1 - b0:
            out += [(a0 + i, a0 + i + 1, b0 + i, b0 + i + 1) for i in range(a1 - a0)
                    if not same(said[a0 + i], heard[b0 + i])
                    and not _runs_on(said[a0 + i], heard[b0 + i], said[a0 + i + 1:a0 + i + 2])]
        else:
            out.append((a0, a1, b0, b1))
    return out
