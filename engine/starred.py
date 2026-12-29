"""A swear word as it is written where somebody reads it: its ends, and stars between.

Adam, 2026-12-28: "put * in the swear words in the places they're listed in expurgate", and then
"don't leave them plain in plex either". The page has the same rule (web/words.js starred); this
one is for what the engine writes: an edition's name and the debug reel's labels.

It is handed swear words only, never a sentence or a film's title: every word in it is masked, so
one that no list knows is too."""
import re

STAR = "*"
IN_A_FILE_NAME = "-"        # a shared folder takes no star in a name
_NAMES = ("god", "gods", "jesus", "christ")         # said in vain, but no swear word to read
_WORD = re.compile(r"[^\W\d_]+")


def starred(text, mark=STAR):
    """PURE. "hell" -> "h**l", "damn+goddamn+god" -> "d**n+godd**n+god"."""
    def one(found):
        word = found.group(0)
        low = word.lower()
        if low in _NAMES or len(word) < 3:
            return word
        lead = 3 if low.startswith("god") else 0        # "goddamn" is God's name and a damn
        rest = word[lead:]
        return word[:lead] + (rest[0] + mark * (len(rest) - 2) + rest[-1] if len(rest) > 2 else rest)
    return _WORD.sub(one, str(text if text is not None else ""))
