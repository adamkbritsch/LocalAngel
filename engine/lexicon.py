"""The flagged-word lexicon, and the rating-tier thresholds that decide what gets muted.

The risk this module exists to manage is NOT that the ASR censors itself. Measured 2026-09-22
against nine ground-truth clips, whisper.cpp large-v3-turbo transcribed 8 of 9 exactly, and the
ninth was not a censored word at all: "Damn it" came back as the single token "Dammit", and
"damn" (d-a-m-n) is not a substring of "dammit" (d-a-m-m-i-t).

So the real failure mode is ORTHOGRAPHY: the lexicon and the ASR must agree on surface forms.
A word the lexicon cannot match is a word the filter never mutes, silently. Every entry therefore
carries explicit fused and elided variants, and matching is done on a normalised form.

Severity is 1-5 within a category. A tier preset sets the mute threshold PER CATEGORY, which is
what makes deity terms fall out of the profile rather than needing their own policy.
"""

import json
import os
import re
import unicodedata

CATEGORIES = ("slur", "deity", "sexual", "profanity", "crude")

# Tier presets. These approximate the rating tiers as a CONTENT FILTER; they are not an MPAA
# mapping and nothing here is certified by anyone. A category mapped to None is never muted.
TIERS = {
    "G":     {"slur": 1, "deity": 1, "sexual": 1, "profanity": 1, "crude": 2},
    "PG":    {"slur": 1, "deity": 1, "sexual": 2, "profanity": 2, "crude": 3},
    "PG-13": {"slur": 1, "deity": 2, "sexual": 3, "profanity": 3, "crude": 4},
}

# (word, category, severity, extra variants)
# Variants exist for exactly one reason: the ASR's spelling must hit an entry. Fused forms
# ("dammit"), dropped-g forms ("fuckin"), and hyphenations are all live-caught shapes.
DEFAULT_ENTRIES = [
    ("damn",        "profanity", 1, ["dammit", "damnit", "damned", "damning"]),
    ("goddamn",     "deity",     3, ["goddammit", "goddamnit", "god-damn", "goddamned"]),
    ("hell",        "profanity", 1, []),
    ("crap",        "crude",     1, ["crappy"]),
    ("god",         "deity",     1, ["gods"]),
    ("jesus",       "deity",     2, []),
    ("christ",      "deity",     2, []),
    ("ass",         "crude",     2, ["asses", "asshole", "assholes", "dumbass", "jackass"]),
    ("bastard",     "profanity", 2, ["bastards"]),
    ("bitch",       "profanity", 2, ["bitches", "bitching", "bitchy", "sonofabitch"]),
    ("piss",        "crude",     2, ["pissed", "pissing"]),
    ("shit",        "crude",     3, ["shits", "shitty", "shitting", "bullshit", "horseshit",
                                     "dipshit", "shithead"]),
    ("dick",        "sexual",    3, ["dicks", "dickhead"]),
    ("prick",       "sexual",    3, []),
    ("sex",         "sexual",    2, ["sexy", "sexual"]),
    ("whore",       "sexual",    3, ["whores", "whoring"]),
    ("slut",        "sexual",    3, ["sluts", "slutty"]),
    ("fuck",        "profanity", 4, ["fucks", "fucked", "fucking", "fuckin", "fucker", "fuckers",
                                     "motherfucker", "motherfuckers", "motherfucking",
                                     "clusterfuck", "fuckup"]),
    ("cunt",        "profanity", 5, ["cunts"]),
]

_PUNCT = re.compile(r"[^\w\s']", re.UNICODE)
_APOS = dict.fromkeys(map(ord, "’ʼ´`"), "'")


def normalize(word):
    """PURE. ASR surface form -> the matchable key.

    Lowercases, folds smart apostrophes to ASCII, strips surrounding punctuation, and removes a
    trailing possessive. Keeps internal apostrophes so "fuckin'" survives to be matched."""
    if not word:
        return ""
    s = unicodedata.normalize("NFKC", str(word)).translate(_APOS).lower().strip()
    s = _PUNCT.sub("", s)
    s = s.strip("'")
    if s.endswith("'s"):
        s = s[:-2]
    return s.strip()


def _expand(word, variants):
    """PURE. The full set of surface forms one entry should match.

    Generates the elided form (fucking -> fuckin) and the apostrophe form, because those are what
    the ASR actually emits for casual speech, and adds the hyphen-stripped spelling."""
    forms = set()
    for w in [word] + list(variants or []):
        n = normalize(w)
        if not n:
            continue
        forms.add(n)
        forms.add(n.replace("-", ""))
        forms.add(n.replace("'", ""))
        if n.endswith("ing"):
            forms.add(n[:-1])            # fucking -> fuckin
            forms.add(n[:-3] + "in")
    return {f for f in forms if f}


class Lexicon(object):
    """Matches normalised words to (category, severity). Built once, queried per word."""

    def __init__(self, entries=None, allow=None):
        self.index = {}
        self.allow = {normalize(a) for a in (allow or [])}
        for word, cat, sev, variants in (entries if entries is not None else DEFAULT_ENTRIES):
            if cat not in CATEGORIES:
                continue
            for form in _expand(word, variants):
                prev = self.index.get(form)
                # A form claimed by two entries keeps the more severe one, so "goddamn" does not
                # get downgraded to plain "damn".
                if prev is None or sev > prev[1]:
                    self.index[form] = (cat, sev, normalize(word))

    def match(self, word):
        """PURE-ish. (category, severity, base) for a surface form, or None."""
        n = normalize(word)
        if not n or n in self.allow:
            return None
        return self.index.get(n)

    def flagged(self, words, tier="PG"):
        """[(index, word, category, severity)] for every word this tier would mute.

        `words` is the list of dicts from asr.words_from_tokens."""
        thresholds = TIERS.get(tier) or TIERS["PG"]
        out = []
        for i, w in enumerate(words or []):
            hit = self.match(w.get("text"))
            if not hit:
                continue
            cat, sev, _base = hit
            floor = thresholds.get(cat)
            if floor is not None and sev >= floor:
                out.append((i, w, cat, sev))
        return out


def load(path=None, entries=None):
    """Lexicon from a user-editable JSON file, falling back to the built-in defaults.

    The file format is {"entries": [[word, category, severity, [variants]], ...],
    "allow": [words]}. A malformed file falls back rather than failing the run — but the caller
    should surface that, because a silently-default lexicon is a filter that misses his edits."""
    if entries is not None:
        return Lexicon(entries), "explicit entries"
    if path and os.path.exists(path):
        try:
            with open(path) as f:
                doc = json.load(f)
            return Lexicon(doc.get("entries"), doc.get("allow")), "loaded %s" % path
        except (OSError, ValueError) as e:
            return Lexicon(), "lexicon at %s unreadable (%s) — using defaults" % (path, e)
    return Lexicon(), "built-in defaults"
