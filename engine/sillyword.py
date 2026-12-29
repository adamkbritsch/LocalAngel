#!/usr/bin/python3
"""What a muted swear word becomes at G: a silly word.

The user, 2026-12-28: "on g tier have fun with the swear word replacements, they should be
silly words". G only: PG and PG-13 have plain words (plainword.py), put in by the same code.

THE RULES OF THE LIST
  - The same kind of word as the one it replaces, so the sentence still means what it meant;
    the same first sound and about the same length where one is funny enough.
  - Never a double meaning. (Out for that: "dingleberry", "fishstick", "ding-dong", and "pickled"
    for angry, which is drunk.) These words are SPOKEN: "shiitake" is out because it starts with the
    very word it stands for, and no animal somebody could be called for their skin is ever used.
  - GOD SPOKEN OF IN EARNEST ("God came down from heaven") is no joke either and no "gosh": where
    an edition mutes it, it is "the Lord", at every level (`in_earnest`).
  - A SLUR IS NOT A JOKE: it becomes a plain word, or goes where it only colours a noun.
  - A line about a sex act never gets one: lineword words that first (its `_EXPLICIT`).
  - Phrases before words, longest first.
  - Only the muted word changes, and "a" or "an" before it still fits: with the picture showing
    the rest of the line is the film's own sound (muteword.py).
  - THE SAME LINE GETS THE SAME WORD EVERY TIME, whatever else is muted, so a caption and a voice
    agree and a kept voice stays right. Where a word has several choices the line picks (seed).

`put` and `slots` are PURE. They are handed the line with each muted word between OPEN and CLOSE,
and touch nothing else: a word this edition keeps (a reverent "God") is never replaced."""
import re
import zlib

OPEN, CLOSE = "\ue000", "\ue001"        # private characters: no film's line has them
# In what `slots` answers: a new word, after as many BEGINs as muted words it stands for.
BEGIN, END = "\ue002", "\ue003"

# Said as a phrase. At least one word of it must be a muted one.
PHRASES = {
    "jesus h christ": ("cheese and extra rice",),
    "jesus fucking christ": ("cheese and fudging rice",),
    "jesus christ": ("cheese and rice",),
    "for christ's sake": ("for pancakes' sake",),
    "for god's sake": ("for goose's sake",),
    "for fuck's sake": ("for fudge's sake",),
    "oh my god": ("oh my goose",),
    "my god": ("my goose",),
    "god damn it": ("dagnab it",),
    "goddamn it": ("dagnab it",),
    "god damn": ("googly",),
    "damn it": ("dagnab it",),
    "holy shit": ("holy shrimp", "holy sherbet"),
    "holy hell": ("holy hiccups",),
    "son of a bitch": ("son of a biscuit",),
    "sons of bitches": ("sons of biscuits",),
    "give a fuck": ("give a fig",),
    "give a flying fuck": ("give a flying fig",),
    "give a shit": ("give a shrimp",),
    "give a damn": ("give a doughnut",),
    "give a god damn": ("give a googly doughnut",),
    "go to hell": ("go to Helsinki",),
    "hell of a": ("humdinger of a",),
    "as hell": ("as pickles",),
    "hell no": ("noodles, no",),
    "hell yes": ("yippee, yes",),
    "hell yeah": ("yippee, yeah",),
    "piece of ass": ("piece of cake",),
    "an ass": ("an armadillo",),
    "an arse": ("an armadillo",),
    "piss off": ("pickle off",),
    "pissed off": ("pickled off",),
    "pisses off": ("pickles off",),
    "pissing off": ("pickling off",),
    "take a piss": ("take a tinkle",),
    "taking a piss": ("taking a tinkle",),
    "took a piss": ("took a tinkle",),
    "take a shit": ("take a potty break",),
    "to piss": ("to tinkle",),
    "gotta piss": ("gotta tinkle",),
    "go piss": ("go tinkle",),
    "and piss": ("and tinkle",),
    "taking a shit": ("taking a potty break",),
    "took a shit": ("took a potty break",),
}


# The body's part, where the word is not an insult.
_OF_SOMEBODY = re.compile(r"\b(?:my|your|his|her|their|our|each other's|one another's) (?:\w+ )?$", re.I)
_EATING = re.compile(r"\beat(?:ing|s|en)? (?:\w+ ){1,3}$", re.I)


_GOD_DOES = re.compile(
    r"\s+(?:himself|came|comes|come|got|gets|puts?|makes?|made|stopped|wants?|wanted|gave|gives|is|was"
    r"|has|had|will|would|could|can|did|does|said|says|told|tells|spoke|speaks|sent|sees|saw|loves"
    r"|loved|chose|created|took|takes|works|changed|put|let|lets|saved|touched|decided|meant)\b", re.I)
_OF_GOD = re.compile(
    r"\b(?:act|acts|touch|hand|hands|house|word|words|man|men|will|child|children|son|lamb|grace|voice"
    r"|power|presence|name|fear|wrath|eyes|sight|work|gift|kingdom|city|believe in|believed in|pray to"
    r"|prayed to|talk to|talked to|speak to|faith in|trust in|find|found|serve|met|meet)"
    r"(?: of)? $", re.I)


def in_earnest(before, after):
    """PURE. Is a "God" between these spoken OF, as somebody who does things, and not sworn by?"""
    return bool(_GOD_DOES.match(after) or _OF_GOD.search(before))


def _god(sworn):
    return lambda before, after: ("the Lord",) if in_earnest(before, after) else sworn


def _dick(insult, part):
    return lambda before, after: part if _OF_SOMEBODY.search(before) else insult


def _pussy(insult):
    def choose(before, after):
        if _EATING.search(before) and re.match(r"\s+out\b", after):
            return ("dinner",)
        if after[:1] == "-" or re.match(r"\s+(?:wagon|mobile|magnet|posse|palace)\b", after, re.I):
            return ("party",)
        if re.search(r"\b(?:some|any|no|that|get|gets|getting|got|find|found|for|of|want|wants|buy"
                     r"|chasing) $", before, re.I):
            return ("company",)
        return ("hand",) if _OF_SOMEBODY.search(before) else insult
    return choose


WORDS = {
    "fuck": ("fudge",), "fucks": ("fudges",), "fuck's": ("fudge's",), "fucked": ("fudged",),
    "fucking": ("fudging", "flapping", "frizzling", "flipping"),
    "fuckin": ("fudgin'", "flappin'", "frizzlin'", "flippin'"),
    "fucker": ("flapjack",), "fuckers": ("flapjacks",),
    "fuckhead": ("fiddlehead",), "fuckheads": ("fiddleheads",), "fuckup": ("fudge-up",),
    "clusterfuck": ("cluster-fudge",),
    "motherfucker": ("mother-clucker", "mother-plucker"),
    "motherfuckers": ("mother-cluckers", "mother-pluckers"),
    "motherfucker's": ("mother-clucker's",),
    "motherfucking": ("mother-clucking",), "motherfuckin": ("mother-cluckin'",),
    "motherfuck": ("mother-cluck",), "motherfucka": ("mother-clucka",),
    "motherfuckas": ("mother-cluckas",), "mothafucka": ("mother-clucka",),
    "mothafuckas": ("mother-cluckas",), "muthafucka": ("mother-clucka",),
    "muthafuckas": ("mother-cluckas",), "mothafucker": ("mother-clucker",),
    "mothafuckers": ("mother-cluckers",), "fuckface": ("fudge-face",), "fuckwit": ("flapdoodle",),
    "mindfuck": ("mind-fudge",), "fuckups": ("fudge-ups",),
    "shit": ("shrimp", "sherbet"), "shits": ("shrimps",), "shit's": ("shrimp's",), "shitty": ("shrimpy",),
    "shitting": ("shrimping",), "shittin": ("shrimpin'",), "shithead": ("shrimphead",),
    "shitless": ("silly",), "dipshit": ("dip-shrimp",),
    "bullshit": ("bullfrogs",), "horseshit": ("horsefeathers",),
    "bullshitting": ("bamboozling",), "bullshittin": ("bamboozlin'",),
    "bullshitter": ("bamboozler",), "dipshits": ("dip-shrimps",), "shitheads": ("shrimpheads",),
    "chickenshit": ("chicken-shrimp",), "batshit": ("bananas",), "apeshit": ("bananas",),
    "shithole": ("shrimp shack",), "shitholes": ("shrimp shacks",), "shitload": ("boatload",),
    "shitface": ("shrimp-face",), "shitfaced": ("sozzled",), "shite": ("shrimp",),
    "goddamn": ("googly",), "goddamned": ("googly",),
    "goddamnit": ("dagnab it",), "goddammit": ("dagnab it",), "goddamit": ("dagnab it",),
    "goddam": ("googly",),
    "god": _god(("golly",)), "god's": ("golly's",), "gods": ("great goslings",),
    "jesus": ("cheeses",), "christ": ("crikey",),
    "damn": ("ding-dang",), "damned": ("ding-danged",), "damning": ("ding-danging",),
    "damnin": ("ding-dangin'",), "dammit": ("dagnab it",), "damnit": ("dagnab it",),
    "hell": ("hiccup",),
    "bitch": ("biscuit",), "bitches": ("biscuits",), "bitch's": ("biscuit's",),
    "bitching": ("bickering",), "bitchin": ("bickerin'",), "bitchy": ("bickery",),
    "sonofabitch": ("son of a biscuit",),
    "bastard": ("buzzard",), "bastards": ("buzzards",),
    "ass": ("caboose",), "asses": ("cabooses",), "asshole": ("acorn",), "assholes": ("acorns",),
    "dumbass": ("dumpling",), "dumb-ass": ("dumpling",), "jackass": ("jackrabbit",),
    "dumbasses": ("dumplings",), "jackasses": ("jackrabbits",), "smartasses": ("smarty-pantses",),
    "badass": ("big cheese",), "badasses": ("big cheeses",), "fatass": ("fathead",),
    "asswipe": ("applehead",), "asswipes": ("appleheads",), "asshat": ("applehead",),
    "asshats": ("appleheads",), "lardass": ("marshmallow",), "assed": ("baked",),
    "half-assed": ("half-baked",), "halfassed": ("half-baked",),
    "arse": ("caboose",), "arses": ("cabooses",), "arsehole": ("acorn",), "arseholes": ("acorns",),
    "fine-ass": ("fancy-pants",), "smart-ass": ("smarty-pants",), "smartass": ("smarty-pants",),
    "crap": ("crabcakes",), "crappy": ("crabby",),
    "piss": ("pickle juice",), "pissed": ("prickly",), "pissing": ("tinkling",),
    "pissin": ("tinklin'",), "pisses": ("tinkles",), "pissant": ("pipsqueak",),
    "pissants": ("pipsqueaks",), "pisser": ("pickle",),
    "prick": ("pretzel",), "pricks": ("pretzels",),
    "dick": _dick(("doofus",), ("thumb",)), "dicks": _dick(("doofuses",), ("thumbs",)),
    "dickhead": ("doorknob",), "dickheads": ("doorknobs",), "dickless": ("doughless",), "dickwad": ("doorknob",),
    "dickwads": ("doorknobs",), "dickish": ("doofusy",), "cock": _dick(("rooster",), ("thumb",)),
    "cocks": _dick(("roosters",), ("thumbs",)),
    "cocksucker": ("corn-shucker",), "cocksuckers": ("corn-shuckers",),
    "cocksucking": ("corn-shucking",), "cocksuckin": ("corn-shuckin'",),
    "tits": ("turnips",), "titties": ("turnips",), "titty": ("turnip",),
    "blowjob": ("kiss",), "blowjobs": ("kisses",), "handjob": ("kiss",),
    "handjobs": ("kisses",), "twat": ("twit",), "twats": ("twits",),
    "wanker": ("wally",), "wankers": ("wallies",), "wanking": ("waffling",),
    "wankin": ("wafflin'",),
    "pussy": _pussy(("puffin",)), "pussies": ("puffins",), "cunt": ("cabbage",), "cunts": ("cabbages",),
    "whore": ("hooligan",), "whores": ("hooligans",), "whoring": ("hootenannying",),
    "whorin": ("hootenannyin'",),
    "whorehouse": ("pancake house",), "whorehouses": ("pancake houses",),
    "slut": ("silly goose",), "sluts": ("silly geese",), "slutty": ("silly",),
    "sexy": ("snazzy",), "sex": ("romance",), "sexual": ("romantic",),
}
_PISSED = {"piss": "pickle", "pissed": "pickled", "pisses": "pickles", "pissing": "pickling"}
# "crazy-ass", "short-ass".
_ANY_ASS = re.compile(r"^([a-z]+)-ass(?:ed)?$")

# Plain words, no jokes. Straight before a noun the word goes ("... food").
_ONE, _MANY = "fella", "fellas"
PLAIN = {
    "retard": "dummy", "retards": "dummies", "retarded": "silly", "gyp": "cheat",
    "gypped": "cheated", "gypsy": "traveler", "gypsies": "travelers", "cripple": "hurt fella",
    "cripples": "hurt fellas", "crippled": "hurt", "midget": "little fella",
    "midgets": "little fellas", "savage": "wild", "savages": "wild ones",
    "cracker": "cookie", "crackers": "cookies", "squaw": "lady", "squaws": "ladies",
    "dyke": "lady", "dykes": "ladies", "tranny": "person", "trannies": "people", "faggy": "silly",
}
PLAIN.update((w, _ONE) for w in (
    "nigger", "nigga", "niggah", "nigguh", "chink", "spic", "wetback", "kike", "gook", "jap", "paki", "coon", "darkie",
    "darky", "faggot", "fag", "halfbreed", "half-breed", "redskin", "towelhead", "raghead",
    "honky", "honkey", "negro", "beaner", "dago", "injun"))
PLAIN.update((w, _MANY) for w in (
    "niggers", "niggas", "niggaz", "niggahs", "nigguhs", "chinks", "spics", "wetbacks", "kikes", "gooks", "japs",
    "pakis", "coons", "darkies", "faggots", "fags", "halfbreeds", "half-breeds", "redskins",
    "towelheads", "ragheads", "honkies", "negroes", "negros", "beaners", "dagos", "dagoes",
    "injuns"))
# After a slur these say it was the noun itself ("that ... is", "the ... who"); any other plain
# word after one of _COLOURS is the noun it colours.
_COLOURS = frozenset(("chink", "gook", "jap", "paki", "spic", "redskin"))
_NOT_A_NOUN = frozenset(
    "is was are were has had have can could will would did does do and or but in on at to of with "
    "who that he she they you i we from for by as if so said says got gets came went ran took "
    "the a an over up down out here there again now too right".split())

_WORDS_IN = re.compile(r"[\w'\u2019]+(?:-[\w'\u2019]+)*")
_PISSED_OFF = re.compile(
    "%s(piss|pissed|pisses|pissing)%s (me|you|him|her|us|them|everybody|everyone|people) off\\b"
    % (OPEN, CLOSE), re.I)
_MUTED = re.compile("%s([^%s]*)%s" % (OPEN, CLOSE, CLOSE))
_PIECE = re.compile("%s+([^%s]*)%s" % (BEGIN, END, END))
_ONE_WORD = re.compile("(%s?)([^\\s%s%s-]+)(%s?)" % (OPEN, OPEN, CLOSE, CLOSE))
_ARTICLE = re.compile(r"\b(a)(n?)( )$", re.I)


def _phrase(words):
    """One phrase, any of its words muted, a hyphen as good as a space."""
    one = "%s?%%s%s?" % (OPEN, CLOSE)
    return re.compile(r"(?<![\w-])" + r"[ -]".join(
        one % re.escape(w).replace("'", "['\u2019]") for w in words.split()) + r"(?![\w-])", re.I)


class Table(object):
    """One list of clean words. `phrases` {what was said: (choices)}, `words` the same, or a
    function of the text before and after that answers the choices; `any_ass` what "crazy-ass"
    becomes; `pissed` the four forms of "... somebody off"; `roots` [(root, what it becomes)] for a
    word nobody listed that has one inside it ("un...believable": lexicon's _ROOTS)."""

    def __init__(self, phrases, words, any_ass, pissed, roots):
        self.roots = roots
        self.phrases = [(_phrase(p), p, phrases[p])
                        for p in sorted(phrases, key=lambda p: (-len(p), p))]
        self.words, self.any_ass, self.pissed = words, any_ass, pissed

    def has(self, word):
        return word in self.words or word in PLAIN


SILLY = Table(PHRASES, WORDS, "%s-pants", _PISSED, (
    ("fucking", "fudging"), ("fuck", "fudge"), ("goddamn", "googly"), ("goddam", "googly"),
    ("bitch", "biscuit"), ("asshole", "acorn"), ("whore", "hooligan"), ("shit", "shrimp")))


def bare(text):
    """PURE. A line without any of this module's marks."""
    return re.sub("[%s%s%s%s]" % (OPEN, CLOSE, BEGIN, END), "", text)


def seed(line):
    """PURE. What a line's choices start from: its letters alone, so that a caption's dashes,
    line breaks and marks make no difference."""
    return zlib.crc32(re.sub(r"[^a-z]", "", bare(line).lower()).encode("ascii"))


def _cased(new, was, first):
    """`new` in the case of what it stands for: shouted in capitals, or a sentence's start."""
    letters = [c for c in was if c.isalpha()]
    if len(letters) > 1 and all(c.isupper() for c in letters):
        return new.upper()
    return new[:1].upper() + new[1:] if first and letters and letters[0].isupper() else new


def _articles(head, new):
    """The text before a new word, its "a" or "an" made to fit."""
    m = _ARTICLE.search(head)
    return head if not m else (head[:m.start()] + m.group(1)
                               + ("n" if new[:1].lower() in "aeiou" else "") + " ")


def _swap(text, a, b, new, n, whole):
    """(text before, text after) with `new`, which stands for `n` muted words, for text[a:b]."""
    head, was = text[:a], bare(text[a:b])
    new = _cased(new, was, not re.search(r"\w", head))
    return (_articles(head, new) if whole else head) + BEGIN * n + new + END, text[b:]


def slots(text, uses=None, table=None, whole=False):
    """PURE but for `uses`. One sentence, each muted word of it between OPEN and CLOSE -> the
    sentence with a clean word, between BEGIN and END, for every muted word the list knows. One
    it does not know keeps its marks. `uses` is {"": the line's seed} and counts within the line.
    `whole`: the line is said or printed as a whole, so a word that only colours the next one may
    go and "a" may become "an"; without it nothing but the muted words changes."""
    table = table or SILLY
    uses = {"": seed(text)} if uses is None else uses

    def pick(key, choices, head):
        m = _ARTICLE.search(bare(head))
        if m and not whole:
            choices = [c for c in choices
                       if (c[:1].lower() in "aeiou") == bool(m.group(2))] or choices
        n = uses.get(key, 0)
        uses[key] = n + 1
        return choices[(uses.get("", 0) + n) % len(choices)]

    # A run of muted words under one dash: each on its own.
    text = _MUTED.sub(lambda m: " ".join(OPEN + w + CLOSE for w in m.group(1).split())
                      or OPEN + CLOSE, text)
    at = 0
    while True:
        m = _PISSED_OFF.search(text, at)
        if not m:
            break
        head, tail = _swap(text, m.start(1) - 1, m.end(1) + 1, table.pissed[m.group(1).lower()],
                           1, whole)
        text, at = head + tail, len(head)
    for pattern, key, choices in table.phrases:
        at = 0
        while True:
            m = pattern.search(text, at)
            if not m:
                break
            at = m.end()
            if OPEN not in m.group(0):
                continue
            old = [(bool(w.group(1)), w.group(2).lower().replace("\u2019", "'"),
                    m.start() + w.start(), m.start() + w.end())
                   for w in _ONE_WORD.finditer(m.group(0))]
            new = pick(key, choices, text[:m.start()]).split(" ")
            i = j = 0
            while i < min(len(old), len(new)) and not old[i][0] and old[i][1] == new[i].lower():
                i += 1
            while j < min(len(old), len(new)) - i and not old[-1 - j][0] \
                    and old[-1 - j][1] == new[-1 - j].lower():
                j += 1
            mid = old[i:len(old) - j]
            if not mid or len(new) - j <= i or (not whole and not all(w[0] for w in mid)):
                continue                # it would change a word that is heard
            head, tail = _swap(text, mid[0][2], mid[-1][3], " ".join(new[i:len(new) - j]),
                               sum(w[0] for w in mid), whole)
            text, at = head + tail, len(head)
    at = 0
    while True:
        m = _MUTED.search(text, at)
        if not m:
            return text
        word = re.sub(r"[^a-z'-]", "", m.group(1).lower().replace("\u2019", "'")).strip("'-")
        before, behind = bare(text[:m.start()]), bare(text[m.end():])
        after = _WORDS_IN.match(behind.lstrip())
        if word in _COLOURS and behind[:1] == " " and after \
                and after.group(0).lower() not in _NOT_A_NOUN:
            if not whole:
                head, tail = _swap(text, m.start(), m.end(), "local", 1, whole)
                text, at = head + tail, len(head)
                continue
            head, text = text[:m.start()], text[m.end() + 1:]
            if not re.search(r"\w", head):
                text = text[:1].upper() + text[1:]
            head = _articles(head, bare(text))
            text, at = head + text, len(head)
            continue

        def known(w, left=before, right=behind):
            got = table.words.get(w)
            got = got(left, right) if callable(got) else got
            return pick(w, got, left) if got else PLAIN.get(w)
        new = known(word) or known(word.replace("-", ""))
        if new is None and word.endswith("'s"):
            new = known(word[:-2])
            new = new and new + "'s"
        if new is None and _ANY_ASS.match(word):
            first = _ANY_ASS.match(word).group(1)
            new = table.any_ass % (known(first, before, "") or first)
        if new is None and "-" in word and any(table.has(p) for p in word.split("-")):
            parts = word.split("-")             # "messed-up": each part it is
            new = "-".join(known(p, before if not i else "", "".join(
                "-" + x for x in parts[i + 1:])) or p for i, p in enumerate(parts))
        if new is None:
            new = next((word.replace(r, to) for r, to in table.roots if r in word), None)
        if new is None:
            at = m.end()
            continue
        head, tail = _swap(text, m.start(), m.end(), new, 1, whole)
        text, at = head + tail, len(head)


def put(text, uses=None, table=None):
    """PURE but for `uses`. slots(whole=True), with nothing to show which words are new."""
    return _PIECE.sub(r"\1", slots(text, uses, table, whole=True))
