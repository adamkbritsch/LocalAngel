#!/usr/bin/python3
"""What a muted swear word becomes at G: a silly word.

The user, 2026-12-28: "on g tier have fun with the swear word replacements, they should be
silly words". G only: which clean word stands in at PG and PG-13 is still the user's to say, and
there the dash stays or closes up (lineword.py).

THE RULES OF THE LIST
  - The same kind of word as the one it replaces, so the sentence still means what it meant;
    the same first sound and about the same length where one is funny enough.
  - Never a double meaning. (Out for that: "dingleberry", "fishstick", and "pickled" for angry,
    which is drunk.)
  - A SLUR IS NOT A JOKE: it becomes a plain word, or goes where it only colours a noun.
  - A line about a sex act never gets one: lineword words that first (its `_EXPLICIT`).
  - Phrases before words, longest first. Several choices are taken in turn through the film.

`put` is PURE. It is handed the line with each muted word between OPEN and CLOSE, and touches
nothing else: a word this edition keeps (a reverent "God") is never replaced."""
import re

OPEN, CLOSE = "\ue000", "\ue001"        # private characters: no film's line has them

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
    "god damn it": ("good gravy",),
    "goddamn it": ("good gravy",),
    "god damn": ("googly",),
    "damn it": ("dingbats",),
    "holy shit": ("holy shrimp",),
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
    "kiss my ass": ("go kiss a frog",),
    "piece of ass": ("peach",),
    "piss off": ("pickle off",),
    "pissed off": ("pickled off",),
    "pisses off": ("pickles off",),
    "pissing off": ("pickling off",),
    "take a piss": ("take a tinkle",),
    "taking a piss": ("taking a tinkle",),
    "took a piss": ("took a tinkle",),
    "take a shit": ("go potty",),
    "to piss": ("to tinkle",),
    "gotta piss": ("gotta tinkle",),
    "go piss": ("go tinkle",),
    "and piss": ("and tinkle",),
    "taking a shit": ("going potty",),
    "took a shit": ("went potty",),
}
WORDS = {
    "fuck": ("fudge",), "fucks": ("fudges",), "fuck's": ("fudge's",), "fucked": ("fudged",),
    "fucking": ("fudging", "flapping", "frizzling"), "fuckin": ("fudgin'",),
    "fucker": ("flapjack",), "fuckers": ("flapjacks",),
    "fuckhead": ("fiddlehead",), "fuckheads": ("fiddleheads",), "fuckup": ("fudge-up",),
    "clusterfuck": ("cluster-fudge",),
    "motherfucker": ("mother-clucker",), "motherfuckers": ("mother-cluckers",),
    "motherfucker's": ("mother-clucker's",),
    "motherfucking": ("mother-clucking",), "motherfuckin": ("mother-cluckin'",),
    "motherfuck": ("mother-cluck",), "motherfucka": ("mother-clucka",),
    "motherfuckas": ("mother-cluckas",), "mothafucka": ("mother-clucka",),
    "mothafuckas": ("mother-cluckas",), "muthafucka": ("mother-clucka",),
    "muthafuckas": ("mother-cluckas",), "mothafucker": ("mother-clucker",),
    "mothafuckers": ("mother-cluckers",), "fuckface": ("fudge-face",), "fuckwit": ("flapdoodle",),
    "mindfuck": ("mind-fudge",), "fuckups": ("fudge-ups",),
    "shit": ("shrimp",), "shits": ("shrimps",), "shit's": ("shrimp's",), "shitty": ("shrimpy",),
    "shitting": ("shrimping",), "shittin": ("shrimpin'",), "shithead": ("shrimphead",),
    "shitless": ("silly",), "dipshit": ("dip-shrimp",),
    "bullshit": ("bullfrogs",), "horseshit": ("horsefeathers",),
    "bullshitting": ("bamboozling",), "bullshittin": ("bamboozlin'",),
    "bullshitter": ("bamboozler",), "dipshits": ("dip-shrimps",), "shitheads": ("shrimpheads",),
    "chickenshit": ("chicken-shrimp",), "batshit": ("bananas",), "apeshit": ("bananas",),
    "shithole": ("shrimp shack",), "shitholes": ("shrimp shacks",), "shitload": ("shipload",),
    "shitface": ("shrimp-face",), "shitfaced": ("sozzled",),
    "goddamn": ("googly",), "goddamned": ("googly",),
    "goddamnit": ("good gravy",), "goddammit": ("good gravy",), "goddamit": ("good gravy",),
    "goddam": ("googly",),
    "god": ("golly",), "god's": ("golly's",), "gods": ("great goslings",),
    "jesus": ("cheeses",), "christ": ("crikey",),
    "damn": ("ding-dang",), "damned": ("ding-danged",), "damning": ("ding-danging",),
    "damnin": ("ding-dangin'",), "dammit": ("dingbats",), "damnit": ("dingbats",),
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
    "arse": ("caboose",), "arses": ("cabooses",), "arsehole": ("acorn",), "arseholes": ("acorns",),
    "fine-ass": ("fancy-pants",), "smart-ass": ("smarty-pants",), "smartass": ("smarty-pants",),
    "crap": ("crabcakes",), "crappy": ("crabby",),
    "piss": ("pickle juice",), "pissed": ("prickly",), "pissing": ("tinkling",),
    "pissin": ("tinklin'",), "pisses": ("tinkles",),
    "prick": ("pretzel",), "pricks": ("pretzels",),
    "dick": ("doofus",), "dicks": ("doofuses",), "dickhead": ("doorknob",),
    "dickheads": ("doorknobs",), "cock": ("rooster",), "cocks": ("roosters",),
    "cocksucker": ("corn-shucker",), "cocksuckers": ("corn-shuckers",),
    "cocksucking": ("corn-shucking",), "cocksuckin": ("corn-shuckin'",),
    "tits": ("turnips",), "titties": ("turnips",), "titty": ("turnip",),
    "blowjob": ("backrub",), "blowjobs": ("backrubs",), "handjob": ("backrub",),
    "handjobs": ("backrubs",), "twat": ("twit",), "twats": ("twits",),
    "wanker": ("wally",), "wankers": ("wallies",), "wanking": ("waffling",),
    "wankin": ("wafflin'",),
    "pussy": ("puffin",), "pussies": ("puffins",), "cunt": ("cabbage",), "cunts": ("cabbages",),
    "whore": ("hooligan",), "whores": ("hooligans",), "whoring": ("hootenannying",),
    "whorin": ("hootenannyin'",),
    "whorehouse": ("pancake house",), "whorehouses": ("pancake houses",),
    "slut": ("silly goose",), "sluts": ("silly geese",), "slutty": ("silly",),
    "sexy": ("snazzy",),
}
# "crazy-ass", "short-ass".
_ANY_ASS = re.compile(r"^([a-z]+)-ass$")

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
    "nigger", "nigga", "chink", "spic", "wetback", "kike", "gook", "jap", "paki", "coon", "darkie",
    "darky", "faggot", "fag", "halfbreed", "half-breed", "redskin", "towelhead", "raghead",
    "honky", "honkey", "negro", "beaner", "dago", "injun"))
PLAIN.update((w, _MANY) for w in (
    "niggers", "niggas", "niggaz", "chinks", "spics", "wetbacks", "kikes", "gooks", "japs",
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


def _phrase(words):
    """One phrase, any of its words muted, a hyphen as good as a space."""
    one = "%s?%%s%s?" % (OPEN, CLOSE)
    return re.compile(r"(?<![\w-])" + r"[ -]".join(one % re.escape(w) for w in words.split())
                      + r"(?![\w-])", re.I)


_PHRASES = [(_phrase(p), p, PHRASES[p]) for p in sorted(PHRASES, key=lambda p: (-len(p), p))]


def _cased(new, was, first):
    """`new` in the case of what it stands for: shouted in capitals, or a sentence's start."""
    letters = [c for c in was if c.isalpha()]
    if len(letters) > 1 and all(c.isupper() for c in letters):
        return new.upper()
    return new[:1].upper() + new[1:] if first and letters and letters[0].isupper() else new


def _articles(text, at, new):
    """The text before a word put in at `at`, its "a" or "an" made to fit."""
    head = text[:at]
    m = re.search(r"\b(a)(n?)( )$", head, re.I)
    if not m:
        return head
    return head[:m.start()] + m.group(1) + ("n" if new[:1].lower() in "aeiou" else "") + " "


def _swap(text, m, new):
    first = not re.search(r"\w", text[:m.start()])
    new = _cased(new, m.group(0).replace(OPEN, "").replace(CLOSE, ""), first)
    return _articles(text, m.start(), new) + new, text[m.end():]


def put(text, turns):
    """PURE but for `turns`. One sentence, each muted word of it between OPEN and CLOSE -> the
    sentence with a silly (or, for a slur, a plain) word in the place of every muted word the
    list knows. One it does not know keeps its marks. `turns` is {key: how often it was used},
    kept by the caller through a film."""
    def pick(key, choices):
        n = turns.get(key, 0)
        turns[key] = n + 1
        return choices[n % len(choices)]

    text = _PISSED_OFF.sub(lambda m: "%s %s off" % (
        _cased({"piss": "pickle", "pissed": "pickled", "pisses": "pickles",
                "pissing": "pickling"}[m.group(1).lower()], m.group(1),
               not re.search(r"\w", text[:m.start()])), m.group(2)), text)
    for pattern, key, choices in _PHRASES:
        at = 0
        while True:
            m = pattern.search(text, at)
            if not m:
                break
            if OPEN not in m.group(0):
                at = m.end()
                continue
            head, tail = _swap(text, m, pick(key, choices))
            text, at = head + tail, len(head)
    at = 0
    while True:
        m = _MUTED.search(text, at)
        if not m:
            return text
        word = re.sub(r"[^a-z'-]", "", m.group(1).lower().replace("\u2019", "'")).strip("'-")
        after = _WORDS_IN.match(text[m.end():].replace(OPEN, "").lstrip())
        beside = text[m.end():m.end() + 1] == " " and after is not None
        if word in _COLOURS and beside and after.group(0).lower() not in _NOT_A_NOUN:
            head, text = text[:m.start()], text[m.end() + 1:]
            if not re.search(r"\w", head):
                text = text[:1].upper() + text[1:]
            head = _articles(head + text, len(head), text)
            text, at = head + text, len(head)
            continue
        new = PLAIN.get(word) or PLAIN.get(word.replace("-", ""))
        if new is None and word not in WORDS and word.endswith("'s"):
            stem = word[:-2]
            new = PLAIN.get(stem) or (pick(stem, WORDS[stem]) if stem in WORDS else None)
            new = new and new + "'s"
        if new is None and word in WORDS:
            new = pick(word, WORDS[word])
        if new is None and _ANY_ASS.match(word):
            new = _ANY_ASS.match(word).group(1) + "-pants"
        parts = m.group(1).split() if " " in m.group(1).strip() else None
        joint = " "
        if new is None and parts is None and "-" in word:
            parts, joint = m.group(1).split("-"), "-"       # "messed-up": the part it is
            parts = parts if any(p.lower() in WORDS for p in parts) else None
        if new is None and parts:
            # A run of muted words under one dash: each on its own.
            text = text[:m.start()] + joint.join(
                w if joint == "-" and w.lower() not in WORDS else OPEN + w + CLOSE
                for w in parts) + text[m.end():]
            at = m.start()
            continue
        if new is None:
            at = m.end()
            continue
        head, tail = _swap(text, m, new)
        text, at = head + tail, len(head)
