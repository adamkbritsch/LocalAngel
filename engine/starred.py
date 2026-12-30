"""A swear word as it is written where somebody reads it: one star for its vowel, as VidAngel writes it ("sh*t").

Decided 2026-12-28: a swear word is written with stars wherever it is listed, in the app and in Plex; since 2026-12-30 with one.
A slur keeps its ends only. The page has the same rule (web/words.js starred); this
one is for what the engine writes: an edition's name and the debug reel's labels.

It is handed swear words only, never a sentence or a film's title: every word in it is masked, so
one that no list knows is too."""
import re

import lexicon

STAR = "*"
IN_A_FILE_NAME = "-"        # a shared folder takes no star in a name
_NAMES = ("god", "gods", "jesus", "christ")         # said in vain, but no swear word to read
_WORD = re.compile(r"[^\W\d_]+")
_ROOT = re.compile(r"fuck|shit|bitch|cunt|cock|dick|prick|damn|piss|crap|ass(?=es$|$|holes?$|hats?$|wipes?$)", re.I)      # the word inside a longer one
_SLURS = {e[0] for e in lexicon.DEFAULT_ENTRIES if e[1] == "slur"}


def starred(text, mark=STAR):
    """PURE. "hell" -> "h*ll", "damn+goddamn+god" -> "d*mn+godd*mn+god"."""
    def one(found):
        word = found.group(0)
        low = word.lower()
        if low in _NAMES or len(word) < 3:
            return word
        if low in _SLURS or low[:-1] in _SLURS and low.endswith("s"):
            return word[0] + mark * (len(word) - 2) + word[-1]
        lead = 3 if low.startswith("god") else 0        # "goddamn" is God's name and a damn
        root = _ROOT.search(word, lead)
        at = root.start() if root else lead
        at += 1 if word[at].lower() in "aeiou" else next((n for n, c in enumerate(low[at:]) if c in "aeiouy"), 1)
        return word[:at] + mark + word[at + 1:]
    return _WORD.sub(one, str(text if text is not None else ""))
