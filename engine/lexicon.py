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
    "G":     {"slur": 1, "deity": 1, "sexual": 1, "profanity": 1, "crude": 1},
    "PG":    {"slur": 1, "deity": 1, "sexual": 2, "profanity": 2, "crude": 3},
    "PG-13": {"slur": 1, "deity": 2, "sexual": 3, "profanity": 3, "crude": 4},
}
# NOT A TIER ANYONE PICKS (segmap.TIERS is that list). It is what a scan CARDS at when the
# filters were chosen before it ran (plan.py): every listed word becomes a card, and the chosen
# filters, not a floor, say which are muted. Without it a word the film's tier keeps ("hell" at
# PG) could not be switched on at all, because the scan never made anything to mute
# (user-dictated 2026-12-27: the experience mirrors VidAngel's, where every filter has a switch).
EVERY = "EVERY"
TIERS[EVERY] = {"slur": 1, "deity": 1, "sexual": 1, "profanity": 1, "crude": 1}

# (word, category, severity, extra variants)
# Variants exist for exactly one reason: the ASR's spelling must hit an entry. Fused forms
# ("dammit"), dropped-g forms ("fuckin"), and hyphenations are all live-caught shapes.
#
# THE SLUR LIST WAS EMPTY UNTIL 2026-09-24, and that was the worst defect in this tool. CATEGORIES
# declares "slur" and TIERS maps it to severity 1 at EVERY tier — the strictest rule in the whole
# profile table, the one thing muted unconditionally at G, PG and PG-13 alike — and DEFAULT_ENTRIES
# contained no slur at all. The category was wired end to end and enforced by nothing, so every
# racial, ethnic, homophobic and ableist slur passed through at every tier while the UI reported the
# film filtered. Caught by asking the matcher what it did with a list of real words rather than by
# reading the table, which had looked correct for weeks.
#
# Severity 5 throughout, not because the tiers need it — slur >= 1 already mutes everywhere — but
# because severity is what the review card shows, and a reviewer scanning a language queue should
# see these at the top of it.
#
# THE LIST IS NECESSARILY INCOMPLETE. Slurs are regional, generational and constantly renewed, and
# no fixed list survives contact with a real library. It is a floor, not a ceiling: ~/.expurgate/
# lexicon.json overrides it entirely, which is the supported way to extend it. Some entries below
# have innocent homographs in other dialects or as surnames; for a filter whose stated posture is
# over-coverage, muting one harmless line is the cheap error and letting a slur reach the family is
# the expensive one.
DEFAULT_ENTRIES = [
    ("nigger",      "slur",      5, ["niggers", "nigga", "niggas", "niggaz", "niggah",
                                     "niggahs", "nigguh", "nigguhs"]),
    ("chink",       "slur",      5, ["chinks"]),
    ("spic",        "slur",      5, ["spics"]),
    ("wetback",     "slur",      5, ["wetbacks"]),
    ("kike",        "slur",      5, ["kikes"]),
    ("gook",        "slur",      5, ["gooks"]),
    ("jap",         "slur",      5, ["japs"]),
    ("paki",        "slur",      5, ["pakis"]),
    ("coon",        "slur",      5, ["coons"]),
    ("darkie",      "slur",      5, ["darkies", "darky"]),
    ("faggot",      "slur",      5, ["faggots", "fag", "fags", "faggy", "faggotry"]),
    ("dyke",        "slur",      5, ["dykes"]),
    ("tranny",      "slur",      5, ["trannies"]),
    ("retard",      "slur",      5, ["retards", "retarded"]),
    ("cripple",     "slur",      5, ["cripples", "crippled"]),
    ("midget",      "slur",      5, ["midgets"]),
    ("savage",      "slur",      5, ["savages"]),
    ("half-breed",  "slur",      5, ["halfbreed", "half-breeds", "halfbreeds"]),
    ("redskin",     "slur",      5, ["redskins"]),
    ("squaw",       "slur",      5, ["squaws"]),
    ("towelhead",   "slur",      5, ["towelheads", "raghead", "ragheads"]),
    ("cracker",     "slur",      4, ["crackers"]),
    ("honky",       "slur",      4, ["honkies", "honkey"]),
    ("gypsy",       "slur",      4, ["gypsies", "gyp", "gypped"]),
    # VidAngel marks it with the word above it (leaf 97; Pulp Fiction 2:01:30, 2026-12-28).
    ("negro",       "slur",      4, ["negroes", "negros"]),
    ("beaner",      "slur",      5, ["beaners"]),
    ("dago",        "slur",      5, ["dagos", "dagoes"]),
    ("injun",       "slur",      5, ["injuns"]),
    ("polack",      "slur",      5, ["polacks"]),
    ("chinaman",    "slur",      5, ["chinamen"]),
    ("greaseball",  "slur",      5, ["greaseballs"]),
    ("yid",         "slur",      5, ["yids"]),
    ("heeb",        "slur",      5, ["heebs"]),
    ("damn",        "profanity", 1, ["dammit", "damnit", "damned", "damning", "damnedest",
                                     "damndest", "damns"]),
    ("goddamn",     "deity",     3, ["goddammit", "goddamnit", "god-damn", "goddamned", "goddam",
                                     "goddamit"]),
    ("hell",        "profanity", 1, ["hells", "hellhole", "hellholes"]),
    ("crap",        "crude",     1, ["crappy", "crapped", "crapping", "crapper"]),
    ("god",         "deity",     1, ["gods"]),
    ("jesus",       "deity",     2, []),
    ("christ",      "deity",     2, []),
    ("ass",         "crude",     2, ["asses", "asshole", "assholes", "dumbass", "dumbasses",
                                     "jackass", "jackasses", "badass", "badasses", "smartass",
                                     "smartasses", "asswipe", "asswipes", "asshat", "asshats",
                                     "fatass", "lardass", "assed", "half-assed", "wiseass",
                                     "wiseasses", "hardass", "hardasses", "kickass", "tightass",
                                     "tightasses", "asskicker", "asskickers", "asskicking",
                                     "assface"]),
    ("bastard",     "profanity", 2, ["bastards"]),
    ("bitch",       "profanity", 2, ["bitches", "bitching", "bitchy", "sonofabitch"]),
    ("piss",        "crude",     2, ["pissed", "pissing", "pisses", "pissant", "pissants",
                                     "pisser"]),
    ("shit",        "crude",     3, ["shits", "shitty", "shitting", "bullshit", "horseshit",
                                     "dipshit", "dipshits", "shithead", "shitheads", "chickenshit",
                                     "batshit", "apeshit", "shithole", "shitholes", "shitless",
                                     "shitload", "shitface", "shitfaced", "bullshitting",
                                     "bullshitter", "shite", "shat"]),
    ("dick",        "sexual",    3, ["dicks", "dickhead", "dickheads", "dickless", "dickwad",
                                     "dickwads", "dickish", "dicked", "dicking"]),
    # "pricks" was missing (review 2026-12-27, Pulp Fiction: "any of you fucking pricks move" —
    # VidAngel tags it, the transcript had it, and the list only knew the singular).
    ("prick",       "sexual",    3, ["pricks"]),
    ("sex",         "sexual",    2, ["sexy", "sexual", "sexier", "sexiest", "sexually"]),
    ("whore",       "sexual",    3, ["whores", "whoring", "whorehouse", "whorehouses", "whored",
                                     "whorish"]),
    # MEASURED on Drive 2026-12-27: VidAngel takes this word twice and the list did not know
    # it, so the scan could not place either one (a 7 s stretch was muted for one of them) and
    # a black screen's caption printed it (spoken.py).
    ("pussy",       "sexual",    3, ["pussies"]),
    ("slut",        "sexual",    3, ["sluts", "slutty"]),
    # "fuckhead" was missing (live-caught 2026-12-28, Pulp Fiction: "Shut up, fuckhead!" was
    # heard AND read and matched nothing; the tag for it silenced 7.5 s of the scene).
    ("fuck",        "profanity", 4, ["fucks", "fucked", "fucking", "fuckin", "fucker", "fuckers",
                                     "motherfucker", "motherfuckers", "motherfucking",
                                     "clusterfuck", "fuckup", "fuckhead", "fuckheads", "fuckups",
                                     "motherfucka", "motherfuckas", "mothafucka", "mothafuckas",
                                     "muthafucka", "muthafuckas", "mothafucker", "mothafuckers",
                                     "motherfuck", "fuckface", "fuckwit", "mindfuck", "mofo",
                                     "mofos"]),
    ("cunt",        "profanity", 5, ["cunts"]),
    # Asked of the list and missing, 2026-12-28. "tit" alone is left out (a bird, and "tit for
    # tat"), and so is "wop" ("doo-wop" would be read as it: see _compound).
    ("cock",        "sexual",    3, ["cocks", "cocksucker", "cocksuckers", "cocksucking"]),
    ("tits",        "sexual",    3, ["titties", "titty"]),
    ("blowjob",     "sexual",    3, ["blowjobs", "handjob", "handjobs"]),
    ("twat",        "sexual",    3, ["twats"]),
    ("wanker",      "crude",     3, ["wankers", "wanking", "wank", "wanks", "wanked"]),
    ("arse",        "crude",     2, ["arses", "arsed", "arsing", "arsehole", "arseholes"]),
    # Asked of the list and missing, 2026-12-29: words neither of the first two films says. Words with an innocent use ("cum laude",
    # "homo sapiens", "the boob tube") are muted only where a tag means them: slotfit.ONLY_WHERE_*.
    ("boner",       "sexual",    3, ["boners", "hard-on", "hard-ons"]),
    ("jizz",        "sexual",    3, ["jizzed", "jizzing"]),
    ("jerkoff",     "sexual",    3, ["jerkoffs", "jackoff", "jackoffs"]),
    ("schlong",     "sexual",    3, ["schlongs"]),
    ("dildo",       "sexual",    3, ["dildos"]),
    ("boobs",       "sexual",    2, ["boobies"]),
    ("bollocks",    "crude",     2, []),
    ("douchebag",   "crude",     2, ["douchebags"]),
    ("turd",        "crude",     2, ["turds"]),
]

_PUNCT = re.compile(r"[^\w\s']", re.UNICODE)
_APOS = dict.fromkeys(map(ord, "’ʼ´`"), "'")
# The hyphens a compound is written with (hyphen, non-breaking hyphen, en dash).
_HYPHENS = dict.fromkeys(map(ord, "‐‑–"), "-")


# Words that, near a deity term, mark it as REVERENT rather than exclamatory.
#
# WHY THIS EXISTS. At PG the deity floor is severity 1 and plain "god" is severity 1, so every
# occurrence was muted identically: "oh my god that hurt" and "God bless you", "god damn it" and "we
# pray to God for guidance". For a household filtering films to watch together that is not
# protective, it is the opposite — a prayer scene becomes a run of silent gaps, and the one use of
# the word nobody objects to is the one the filter removes most often.
#
# The plan's own table models severity but not USE: it marks PG-13 as keeping exclamatory deity
# terms by leaving them under the floor, and has no way at all to say that the same word can be
# reverent. This is that missing axis, and it is deliberately cheap: a two-word window, no parsing,
# no model.
#
# WHAT IT CALLS REVERENT IS HEARD IN THE FILM. It was written for a reviewer who looked at the card;
# since the filters are chosen up front nobody does, and plan.decide keeps the word unless VidAngel
# has a tag on it. So when in doubt it is an exclamation (2026-12-28: "with a goddamn hand cannon"
# was a prayer for the word "hand", "God, I love this song" for "love", and "Holy Christ!" for
# "holy"). Words that are only ever religious count from either side, within a sentence.
REVERENT_MARKERS = frozenset("""
bless blessed blessing blesses praise praised praising pray prayed prayer prayers praying
thank thanks thankful worship worshipped lord almighty grace mercy merciful glory glorious
kingdom heaven heavenly faith faithful forgive forgiven amen hallelujah scripture gospel church
temple altar priest commandment commandments
""".split())
# Everyday words count only where a prayer puts them, with no comma between:
_OF_GOD = frozenset("word words hand hands house love will son spirit gift gifts plan voice".split())
_TO_GOD = frozenset("speak speaks spoke spoken believe believes believed trust serve served".split())
_LOVES_GOD = frozenset("love loves loved serve serves served trust trusts praise fear".split())
_GOD_DOES = frozenset("will willing loves loved spoke speaks".split())
_HIS = frozenset("word words hand hands house love will son plan gift gifts voice".split())
_DAMNS = frozenset("damn damned dammit damnit dam damns".split())
_CRIES = frozenset("oh my good holy".split())         # "Oh God will you stop"

# ROOTS THAT NO ORDINARY WORD HAS INSIDE IT (2026-12-28, against the Mac's dictionary of 235,976
# words; test_lexicon.py asks it again). "shit" is the one with innocent neighbours: "shittim",
# "Washita", a mishit ball.
_ROOTS = tuple((re.compile(rx), base) for rx, base in (
    (r"fuck", "fuck"), (r"goddam", "goddamn"), (r"bitch", "bitch"), (r"asshole", "ass"),
    (r"^whore", "whore"),
    (r"^shit(?!a|e|her|tah|tim|tle)|(?<!mi)(?<!ere)(?<!ara)shit(?:s|ted|ting|tin|ter|ters|ty)?$", "shit")))

# A word that breaks off, and the beginnings that can be of no other word: "mother--" and "bull--" are
# ordinary ones. Pulp Fiction has a "fu--" that whisper hears as "f-" (2026-12-29).
_BREAKS_OFF = re.compile(r"(?:^|[^a-z'-])([a-z]+)(?:-+|[\u2013\u2014\u2026]|\.{3})[^a-z]*$")
_BEGINNINGS = tuple((re.compile(rx + "$"), base) for rx, base in (
    (r"(?:motherf(?:uc?)?|f(?:uc?)?)", "fuck"), (r"(?:bullshi?|shi)", "shit"), (r"assh(?:ol?)?", "ass"),
    (r"bitc", "bitch")))

# Listed, but not what a masked spelling stands for while anything else fits: "b****" is the other one.
_SELDOM = frozenset(("boner", "jizz", "jerkoff", "schlong", "dildo", "boobs", "bollocks",
                     "douchebag", "turd"))

# How far from the deity term a marker may sit. Two words catches "the word OF god", "in god WE
# trust" and "we PRAY to god", and stops short of dragging in a marker from the next sentence.
REVERENT_WINDOW = 2


def reverent_use(words, index, window=REVERENT_WINDOW):
    """PURE. Does the deity term at `index` read as reverent rather than exclamatory? Said with doubt
    it does not: an unmarked "oh my god" is muted, and what this calls reverent is heard."""
    n = len(words or [])
    if not 0 <= int(index) < n:
        return False
    index = int(index)

    def raw(j):
        return str((words[j] or {}).get("text") or "").strip() if 0 <= j < n else ""

    def at(j):
        return normalize(raw(j))

    def stops(a, b, marks):
        """Does a mark of `marks` end any word from a up to, not including, b?"""
        return any(raw(j)[-1:] in marks and raw(j) for j in range(a, b))

    here = at(index)
    if here.startswith(("goddam", "god-dam")) or at(index + 1) in _DAMNS:
        return False
    if at(index - 1) == "holy" and not stops(index - 1, index, ".!?"):
        return False
    ends, commas = ".!?\u2026", ".!?\u2026,;:-\u2014\u2013"
    for j in range(max(0, index - window), min(n, index + window + 1)):
        if j != index and at(j) in REVERENT_MARKERS \
                and not stops(min(j, index), max(j, index), ends):
            return True
    if not stops(index - 2, index, commas):
        link, word = at(index - 1), at(index - 2)
        if link in ("of", "from") and word in _OF_GOD:
            return not (word == "love" and at(index - 3) == "the" and at(index - 4) == "for")
        if link in ("to", "in") and word in _TO_GOD:
            return True
    if at(index - 1) in _LOVES_GOD and not stops(index - 1, index, commas):
        return True
    his = raw(index).translate(_APOS).lower().endswith("'s")
    if his and (at(index + 1) in _HIS
                or at(index + 2) in _HIS and not stops(index, index + 2, commas)):
        return True
    if stops(index, index + 1, commas):
        return False
    if at(index + 1) in _GOD_DOES and at(index - 1) not in _CRIES:
        return True
    return at(index - 1) == "in" and at(index + 1) == "we" and at(index + 2) == "trust"


# What stands before the word and never before a name.
_NO_NAME_AFTER = frozenset((
    "a an the my your his her our their its this that these those some any no what which you such big "
    "little small huge tiny long hard fucking fuckin goddamn damn stupid dumb limp wet of suck sucks sucked sucking "
    "eat eats eating lick licking blow like total real complete").split())


def name_use(words, index):
    """PURE. Is the "Dick" at `index` what somebody is called? Only with the capital a name has in the
    middle of a sentence, or with another name behind it. In doubt it is the other word."""
    def raw(j):
        return str((words[j] or {}).get("text") or "").strip() if 0 <= j < len(words) else ""

    here = raw(index).translate(_APOS).strip(".,!?;:\"'()- ")
    if here not in ("Dick", "Dick's") or normalize(raw(index - 1)) in _NO_NAME_AFTER:
        return False
    if index and raw(index - 1) and raw(index - 1)[-1] not in ".!?\u2026-\u2014\u2013\"":
        return True
    after = raw(index + 1)
    return raw(index)[-1:] == "k" and after[:1].isupper() and after[1:2].islower()


def harmless_use(words, index, category, base):
    """PURE. A listed word that is heard all the same, unless VidAngel has a tag on it: a prayer's God, a
    man's name."""
    return reverent_use(words, index) if category == "deity" else base == "dick" and name_use(words, index)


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


_GOD_DAMN = re.compile(r"\b(god)\s+(dam(?:n(?:ed|it|s)?|mit)?)\b", re.I)


def god_damn(text):
    """PURE. The text with "God damn" as the one word it is ("God damn it!" -> "Goddamn it!"). Written apart
    it is two mild words, and what is muted would hang on how somebody spelled it."""
    return _GOD_DAMN.sub(lambda m: m.group(1) + (m.group(2) if m.group(1).isupper() else m.group(2).lower()),
                         str(text or ""))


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


_MASK = re.compile(r"[*#@$%]")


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

    def categories(self):
        """PURE. {category: number of distinct BASE words} in this lexicon as loaded.

        Base words, not surface forms, because "fuck" carries eleven variants and counting those
        would make one entry look like a populated category. Preflight asks this to find a category
        that is declared, wired, and empty — which is what the slur list was until 2026-09-24.

        Reading it off the built index rather than off the entry list is deliberate: the index is
        what `match` actually consults, so a category that failed to load for any reason (an
        unknown name, a malformed row) reports as empty here rather than as however many rows
        somebody wrote down."""
        out = {}
        for cat, _sev, base in self.index.values():
            out.setdefault(cat, set()).add(base)
        return {c: len(v) for c, v in out.items()}

    def match(self, word):
        """PURE-ish. (category, severity, base) for a surface form, or None."""
        n = normalize(word)
        if not n or n in self.allow:
            return None
        hit = self.index.get(n)
        return hit or self._compound(word) or self._rooted(n) or self._broken(word)

    def _broken(self, word):
        """PURE-ish. A word that breaks off ("You motherf--") is the listed one it began, or None."""
        m = _BREAKS_OFF.search(str(word or "").lower())
        base = m and next((b for rx, b in _BEGINNINGS if rx.match(m.group(1))), None)
        return self.index.get(base) if base else None

    def _rooted(self, n):
        """PURE-ish. A word built on a listed one that no list will ever have whole ("dumbfuck",
        "shitstorm"): the listed word's own entry, or None."""
        for rx, base in _ROOTS:
            if rx.search(n):
                return self.index.get(base)
        return None

    def _compound(self, word):
        """PURE-ish. A hyphenated compound that is on the list under none of its spellings is
        the listed word inside it: the strongest part that matches.

        Live-caught 2026-12-28 on Pulp Fiction: "I've seen some crazy-ass shit" came through
        as ONE token, heard and read, and matched nothing, so the tag VidAngel has for the
        word found no word and silenced its whole slot (7.5 s) where the word alone would
        have gone. Drive has two (MEASURED the same day on the Ally's transcript: "fine-ass"
        and "pussy-mo", one token each). Neither was a heard word; both were muted only
        because the subtitles carry them, on their line's time and not their own.

        Never for a deity word: "god-given" and "God-fearing" are not exclamations, and the
        reverent check reads words either side of a word, not the other half of one. A part
        on the allow list is nobody's match."""
        s = unicodedata.normalize("NFKC", str(word or "")).translate(_HYPHENS)
        if "-" not in s:
            return None
        best = None
        for part in s.split("-"):
            n = normalize(part)
            if not n or n in self.allow:
                continue
            hit = self.index.get(n)
            if hit is None or hit[0] == "deity":
                continue
            if best is None or hit[1] > best[1]:
                best = hit
        return best

    def match_censored(self, word):
        """PURE-ish. (category, severity, base, True) for a CENSORED spelling — "f***", "sh*t", "f###",
        "f--k", "f\u2014" — or None. Subtitles censor (whisper too, now and then: unstarred reads its words
        before they get here), so without this a cue that prints a masked word proves nothing and the
        cross-check could not see the word it marks.

        "*", "#", "@", "$", "%" and each hyphen of a run of two or more stand for one letter; an em dash
        stands for one or more. A single hyphen is just a hyphen ("all-right"). A mask at the END is
        only read as one after at most two visible letters — "I was--" is a line breaking off, "f--"
        is a word. Of the forms that fit, a SLUR wins only when nothing else fits: "f***" fits a slur as
        well as the word it nearly always is, and reading it as the slur would mute it at every tier
        on a guess. Otherwise the most severe fit wins. At least one real letter is required."""
        w = (word or "").lower().strip("'\u2019")
        if not (_MASK.search(w) or re.search(r"-{2,}|\u2014", w)) or not any(ch.isalpha() for ch in w):
            return None
        parts = re.findall(r"-{2,}|\u2014+|[*#@$%]|.", w)
        if re.fullmatch(r"-{2,}|\u2014+", parts[-1]) and sum(ch.isalpha() for ch in w) > 2:
            return None
        rx_parts = []
        for part in parts:
            if part.startswith("--"):
                rx_parts.append("[a-z]{%d}" % len(part))
            elif part.startswith("\u2014"):
                rx_parts.append("[a-z]+")
            elif _MASK.fullmatch(part):
                rx_parts.append("[a-z]")
            else:
                rx_parts.append(re.escape(part))
        rx = re.compile("^" + "".join(rx_parts) + "$")
        fits = [hit for form, hit in self.index.items() if rx.match(form) and form not in self.allow]
        if not fits:
            return None
        plain = [h for h in fits if h[0] != "slur"] or fits
        plain = [h for h in plain if h[2] not in _SELDOM] or plain
        best = max(plain, key=lambda h: h[1])
        return (best[0], best[1], best[2], True)

    def match_any(self, word):
        """match(), then match_censored() — what the subtitle cross-check asks."""
        return self.match(word) or self.match_censored(word)

    def flagged(self, words, tier="PG"):
        """[(index, word, category, severity)] for every word this tier would mute.

        `words` is the list of dicts from asr.words_from_tokens."""
        thresholds = TIERS.get(tier) or TIERS["PG"]
        out = []
        for i, w in enumerate(words or []):
            hit = self.match(w.get("text"))
            if not hit:
                continue
            cat, sev, base = hit
            floor = thresholds.get(cat)
            if floor is not None and sev >= floor:
                # A reverent deity term is still REPORTED, never silently kept: the window rule is
                # cheap and will be wrong in both directions, so the reviewer gets a card that opens
                # saying "doesn't count" rather than a word that quietly went missing from the
                # queue. Only the deity category and a man's name are context-read — nothing makes a slur
                # reverent.
                rev = harmless_use(words, i, cat, base)
                out.append((i, w, cat, sev, rev) if rev else (i, w, cat, sev))
        return out


_STARRED = re.compile(r"[a-z][a-z*]*", re.I)
_BUILT_IN = []


def unstarred(word):
    """PURE-ish. The word whisper meant where it wrote one with stars: "f***." -> "fuck.", and
    anything else as it came. MEASURED 2026-12-29: heard a few seconds at a time it does this to a
    swear word now and then, and nothing after it (the mute, the aligner, the clean word said
    instead) knows "f***". A star is one letter where a word fits so, else any number; a slur is
    read only where nothing else fits, as match_censored does."""
    s = str(word or "")
    m = _STARRED.search(s) if "*" in s else None
    if not m or "*" not in m.group():
        return word
    if not _BUILT_IN:
        _BUILT_IN.append(Lexicon())
    seen = m.group().lower()
    fits = []
    for star in ("[a-z]", "[a-z]*"):
        rx = re.compile(re.sub(r"\*+", lambda r: star * len(r.group()) if star == "[a-z]" else star, seen))
        fits.append([(f, hit) for f, hit in _BUILT_IN[0].index.items() if rx.fullmatch(f)])
    fits = next((k for k in [[x for x in some if x[1][0] != "slur"] for some in fits] + fits if k), None)
    if not fits:
        return word
    fits = [x for x in fits if x[1][2] not in _SELDOM] or fits
    best = max(fits, key=lambda x: (x[1][1], x[0] == x[1][2], -abs(len(x[0]) - len(seen))))[0]
    return s[:m.start()] + (best.capitalize() if m.group()[0].isupper() else best) + s[m.end():]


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
        except (OSError, ValueError, TypeError, AttributeError) as e:
            return Lexicon(), "lexicon at %s unreadable (%s) — using defaults" % (path, e)
    return Lexicon(), "built-in defaults"
