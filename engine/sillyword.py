#!/usr/bin/python3
"""What a muted swear word becomes where the switch "Silly words" is on: a silly word.

The user, 2026-12-28: "on g tier have fun with the swear word replacements, they should be
silly words". Since 2026-12-29 that is a switch on the film's page, which picking G turns on and which works at every
level (plan.silly); off, a word becomes a plain one (plainword.py), put in by the same code.

THE RULES OF THE LIST
  - The same kind of word as the one it replaces, so the sentence still means what it meant;
    the same first sound and about the same length where one is funny enough.
  - Never a double meaning. (Out for that: "dingleberry", "fishstick", "ding-dong", and "pickled"
    for angry, which is drunk.) These words are SPOKEN: "shiitake" is out because it starts with the
    very word it stands for, "cheeses" because a listener wrote down the word it stood for
    (2 of 9 takes, 2026-12-29), and no animal somebody could be called for their skin is ever used.
  - GOD SPOKEN OF IN EARNEST ("God came down from heaven") is no joke either and no "gosh": where
    an edition mutes it, it is "the Lord", at every level (`in_earnest`).
  - A SLUR IS NOT A JOKE: it becomes a plain word, or goes where it only colours a noun.
  - A line about a sex act never gets one: lineword words that first (its `_EXPLICIT`).
  - NEVER A WORD THAT SOUNDS LIKE THE ONE IT STANDS FOR (decided 2026-12-29, for every list): no rhyme, not one sound away, and
    a compound does not keep its first half before a second that sounds alike. `too_close` asks it, and a test asks it of
    every pair of every list. "Fudge" stays: it is the usual one.
  - Phrases before words, longest first.
  - Only the muted word changes, and "a" or "an" before it still fits: with the picture showing
    the rest of the line is the film's own sound (muteword.py).
  - THE SAME LINE GETS THE SAME WORD EVERY TIME, whatever else is muted, so a caption and a voice
    agree and a kept voice stays right. Where a word has several choices the line picks (seed).

`put` and `slots` are PURE. They are handed the line with each muted word between OPEN and CLOSE,
and touch nothing else: a word this edition keeps (a reverent "God") is never replaced."""
import difflib
import re
import zlib

import everyday

OPEN, CLOSE = "\ue000", "\ue001"        # private characters: no film's line has them
# In what `slots` answers: a new word, after as many BEGINs as muted words it stands for.
BEGIN, END = "\ue002", "\ue003"

# Said as a phrase. At least one word of it must be a muted one.
def _sakes(christ, god, fuck):
    """PURE. "For ...'s sake" as it is written: with the 's or without, one sake or more."""
    return {"for %s%s %s" % (w, s, sake): ("for %s %s" % (new, sake),) for w, new in (
        ("christ", christ), ("jesus", christ), ("jesus christ", christ), ("god", god), ("fuck", fuck))
        for s in ("'s", "") for sake in ("sake", "sakes")}


def _loves(new):
    return {"for the love of " + w: ("for the love of " + new,) for w in ("god", "christ", "jesus", "jesus christ")}


PHRASES = {
    "jesus h christ": ("Jiminy Jumping Cricket",),
    "jesus fucking christ": ("Jiminy Fudging Cricket",),
    "jesus christ": lambda b, a: _christ(("Jiminy Cricket",))(b, a),
    "blow job": ("kiss",), "blow jobs": ("kisses",),
    "hand job": ("kiss",), "hand jobs": ("kisses",),
    **_sakes("pancakes'", "goose's", "fudge's"), **_loves("pancakes"),
    "oh my god": ("oh my goose",),
    "my god": lambda b, a: ("my Lord",) if _DOES.match(a) else ("my goose",),
    "jesus christ's": lambda b, a: of_the_lord(b, a),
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
    "go to hell": ("go to Hackensack",),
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


# A HOLY NAME IS A JOKE ONLY WHERE IT IS CALLED OUT (turned round on 2026-12-29: "... died for our sins" got the funny word).
# Called out is: alone in its sentence or cut off by a mark, after "oh", "thank", "swear to" and the like, or in front of a
# sentence that is not about him ("... what a mess"). Everywhere else somebody is spoken of, and that is "the Lord".
_SWORN_BY = re.compile(
    r"\b(?:sweet|holy|good|great|dear|thank|my|by|(?:swear|swore|swearing|honest|hand) to)\s$", re.I)
_BEGINS = re.compile(r"(?:^|[.!?,;:\u2026\u2014\"\u201c\u201d\u266a]|--|(?:^|\s)-)\s*$")
_CALLS = re.compile(r"(?:\b(?:oh+|o|ooh|ah+|aw+|yeah|nah|hey|wow|ugh|uh|um|jeez)|(?:^|[^\w\s]\s*)(?:no|yes|well|man|boy|okay|ok))\s$", re.I)
_JOINS = re.compile(r"\b(?:and|but|so|then|because|'cause|cause)\s$", re.I)
_CUT_OFF = re.compile(r"\s*(?:$|[.!?,;:\u2026\u2014\"\u201d\u266a]|--?(?:\s|$)|almighty\b(?!\s+\w))", re.I)
_SWEARING = re.compile(r"\b(?:(?:fuck|fudg|flapp|frizzl|flipp|freak|frigg)in[g'\u2019]?|bloody|(?:god)?damn(?:ed)?|dagnab|googly|doggone"
                       r"|darn|jesus)\s$", re.I)
_WHO = r"(?:you|i|he|she|it|we|they|that|this|these|those|there|anyone|anybody)\b"
# What somebody does. A question turned round ("... did you see that?") is not about him.
_DOES = re.compile(
    r"\s+(?:(?:almighty|only|never|always|also|really|still|sometimes|already|probably|just)\s+)?(?:(?:is|was|can|could|will|would|did|does|has|had)\b(?!\s+" + _WHO + r")"
    r"|(?:is|was|did|does|would|could|has|wo|ca|ai)n['\u2019]?t\b(?!\s+" + _WHO + r")"
    r"|don['\u2019]t (?:like|love|make|care|want|need|give|play|listen|exist|hear|see|work|know|forgive)\b"
    r"|come(?! (?:on|here|back)\b)|keep (?:you|us|him|her|them|the|me)\b"
    r"|(?:himself|alone|came|got|puts?|make|made|gave|sent|saw|knew|said|told|spoke|chose|took|meant|built|brought|left|kept"
    r"|heard|rose|wept|wrote|taught|found|let|want|bless|be with|rest|save|strike|help|forbid|willing|protect|forgive|have mercy"
    r"|grant|watch over|and|or|of|in|only knows|the (?:lord|king|redeemer|savio\w+|son|father|almighty))\b"
    r"|(?!(?:this|his|its|yes|us|as|always|guys|boys|kids|girls|things|sometimes|perhaps|unless|plus|indeed|need|speed)\b)"
    r"[a-z]+(?:[^s\W]s|ed)\b(?!['\u2019]))", re.I)
# Behind these it is "Lord": "a ...", "no ...", "our almighty ...".
_A_LORD = re.compile(r"\b(?:an?|the|no|one|any|every|another|your|our|his|her|their|my|whose|little|poor|almighty|living|loving|true|merciful"
                     r"|vengeful|jealous|angry|cruel|heavenly|help me)\s$", re.I)
_TOLD_HER = re.compile(r"\b(?:tell|tells|told|telling|ask|asked|remind|reminded|promise|promised|show|showed|taught) (?:her|his)\s$", re.I)
# Spoken TO: "Thank you, ...", "Are you there, ...?", "Dear ..., please help my son."
_SPOKEN_TO = re.compile(
    r"\b(?:thank you|please|forgive (?:me|us|him|her|them)|help (?:me|us|him|her|them)|save (?:me|us|him|her|them)|hear (?:me|us)"
    r"|bless (?:me|us|him|her|them|you)|are you (?:there|up there|listening)|love you|praise you|amen),?\s$", re.I)
_ASKS_HIM = re.compile(r"\s*,\s*(?:please (?:let|help|make|don['\u2019]t|save|forgive|give|bless|watch)|are you (?:there|up there|listening)"
                       r"|(?:if|can) you(?:['\u2019]re| are)? (?:there|listening|hear)|forgive (?:me|us)|hear (?:me|us|my|our))\b", re.I)
_PRAYS = re.compile(r"\s*,\s*(?:please|help|thank|forgive|we|let|give|watch|bless|i|hear)\b", re.I)


def _called_out(before, after):
    """PURE. Is a holy name between these called out, and nobody spoken of?"""
    if _SWORN_BY.search(before):
        return not (re.search(r"\bmy\s$", before, re.I) and _DOES.match(after))
    begins = bool(_BEGINS.search(before) or _CALLS.search(before))
    if _CUT_OFF.match(after):
        return begins
    return (begins or bool(_JOINS.search(before))) and not _DOES.match(after)


def in_earnest(before, after):
    """PURE. What stands for a holy name that is spoken of or spoken to between these, "" where it is called out. After
    "baby" and after "Lord" the name itself would say it twice."""
    before = before.replace("\n", " ")
    while _SWEARING.search(before):
        before = _SWEARING.sub("", before)
    if re.search(r"\b(?:baby|infant|newborn)\s$", before, re.I):
        return "boy"
    if re.search(r"\blord\s$", before, re.I):
        return "above"
    if re.search(r"\blord,? (?:our|your|my|thy)\s$", before, re.I):
        return "King"
    if re.search(r"(?<!\bto )\bplease\s$", before, re.I) or _ASKS_HIM.match(after) and _BEGINS.search(before):
        return "Lord"
    if _CUT_OFF.match(after) and _SPOKEN_TO.search(before) or re.search(r"\bdear\s$", before, re.I) and _PRAYS.match(after):
        return "Lord"
    if _called_out(before, after):
        return ""
    return "Lord" if _A_LORD.search(before) and not _TOLD_HER.search(before) else "the Lord"


def of_the_lord(before, after):
    """PURE. The same for "...'s": nobody calls that out."""
    return (("Lord's" if _A_LORD.search(before.replace("\n", " ")) else "the Lord's"),)


def _god(sworn):
    return lambda before, after: (in_earnest(before, after),) if in_earnest(before, after) else sworn


def _christ(sworn):
    def choose(before, after):
        if re.search(r"\bname(?:['\u2019]s|\s+is|d)\s$", before, re.I) and _CUT_OFF.match(after):
            return ("Jose",)                    # a man of that name
        if re.match(r"\s+freaks?\b", after, re.I):
            return ("Bible",)
        return (in_earnest(before, after),) if in_earnest(before, after) else sworn
    return choose


# "I've got a big ...": the body's part again.
_HAS_ONE = re.compile(r"\b(?:have|has|had|got|having) (?:an? |the )?(?:\w+ ){0,2}$", re.I)
_PICTURE = re.compile(r"\s+(?:pics?|pictures?|photos?|jokes?)\b", re.I)


def _dick(insult, part, sucked, rude):
    def choose(before, after):
        if _PICTURE.match(after):
            return rude
        if re.search(r"\bsuck(?:s|ed|ing|in['\u2019]?)? (?:some |a )?$", before, re.I):
            return sucked
        return part if _OF_SOMEBODY.search(before) or _HAS_ONE.search(before) else insult
    return choose


_BODY = r"\s+(?:my|your|his|her|their|our)"
_SELF = r"\s+(?:my|your|his|her|our|him|them)sel(?:f|ves)\b"
_TO_DO = re.compile(r"(?:\b(?:to|gonna|gotta|wanna|will|would|could|might|can't|can\u2019t)|['\u2019]ll) $", re.I)
_ENDS = re.compile(r"\s*(?:$|[.!?,;:\u2026\u2014\"\u201d])")


_NOT_PAST = re.compile(r"(?:^|\b(?:do|does|did|don['\u2019]?t|doesn['\u2019]?t|didn['\u2019]?t|not|never|let's|please) )$", re.I)


def _shit(before, after):
    """The noun is funny as it is; what somebody does needs a word for doing it."""
    base = _TO_DO.search(before) or _NOT_PAST.search(before)
    if re.match(_BODY + r" (?:\w+ )?(?:pants|trousers|shorts|britches|drawers)\b", after, re.I):
        return ("rip",) if base else ("ripped",)
    if re.match(_SELF, after, re.I):
        return ("soak",) if base else ("soaked",)
    if _TO_DO.search(before) and _ENDS.match(after):
        return ("go potty",)
    return ("shrimp", "sherbet")


def _piss(before, after):
    if re.match(r"\s+(?:on|in|all over|away)\b", after, re.I) or _TO_DO.search(before):
        return ("tinkle",)
    return ("pickle juice",)


def _pissed(before, after):
    if re.match(_BODY + r"(?: \w+)? (?:pants|trousers|shorts|bed)\b", after, re.I) \
            or re.match(_SELF, after, re.I):
        return ("soaked",)
    if re.match(r"\s+(?:on|in|all over)\b", after, re.I) \
            and not re.search(r"(?:\b(?:is|are|was|were|am|be|so|get|got)|['\u2019](?:s|re|m)) $", before, re.I):
        return ("tinkled",)
    return ("peppery",)


def _tits(those):
    def choose(before, after):
        if re.match(r"[\s-]+up\b", after, re.I):
            return ("belly",)
        return ("nerves",) if re.search(r"\bcalm (?:my|your|his|her|their) $", before, re.I) else those
    return choose


def _bullshit(noun, verb):
    return lambda before, after: verb if re.match(
        r"\s+(?:me|you|him|her|us|them|your|my|around)\b", after, re.I) else noun


def _badass(before, after):
    return ("big cheese",) if _ENDS.match(after) or re.match(
        r"\s+(?:is|was|who|that|in|on|at|and|or|with|like|of)\b", after, re.I) else ("bodacious",)


def _batshit(before, after):
    return ("totally",) if re.match(r"\s+(?:crazy|insane|nuts|mad)\b", after, re.I) else ("bananas",)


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


_MF = ("marshmallow", "muffinhead", "mothball", "meatloaf")
_MFS = ("marshmallows", "muffinheads", "mothballs", "meatloaves")
WORDS = {
    "fuck": ("fudge",), "fucks": ("fudges",), "fuck's": ("fudge's",), "fucked": ("fudged",),
    "fucking": ("fudging", "flapping", "frizzling", "flipping"),
    "fuckin": ("fudgin'", "flappin'", "frizzlin'", "flippin'"),
    "fucker": ("flapjack",), "fuckers": ("flapjacks",),
    "fuckhead": ("fiddlehead",), "fuckheads": ("fiddleheads",), "fuckup": ("flop",),
    "clusterfuck": ("hullabaloo",),
    "motherfucker": _MF, "motherfuckers": _MFS, "motherfucker's": tuple(w + "'s" for w in _MF), "mofo": _MF, "mofos": _MFS,
    "motherfucking": ("moth-eaten", "marshmallowy", "mushy"), "motherfuckin": ("moth-eaten", "marshmallowy", "mushy"),
    "motherfuck": ("mothball",), "motherfucka": _MF, "motherfuckas": _MFS, "mothafucka": _MF, "mothafuckas": _MFS,
    "muthafucka": _MF, "muthafuckas": _MFS, "mothafucker": _MF, "mothafuckers": _MFS,
    "fuckface": ("funny-face",), "fuckwit": ("flapdoodle",), "mindfuck": ("mind-boggler",), "fuckups": ("flops",),
    "shit": _shit, "shits": ("shrimps",), "shit's": ("shrimp's",), "shitty": ("shrimpy",),
    "shitting": ("shrimping",), "shittin": ("shrimpin'",), "shithead": ("shrimphead",),
    "shitless": ("silly",), "dipshit": ("doodlebug",), "shat": ("shrimped",),
    "bullshit": _bullshit(("bullfrogs",), ("bamboozle",)), "horseshit": ("horsefeathers",),
    "bullshitting": ("bamboozling",), "bullshittin": ("bamboozlin'",),
    "bullshitter": ("bamboozler",), "dipshits": ("doodlebugs",), "shitheads": ("shrimpheads",),
    "chickenshit": ("chicken noodle",), "batshit": _batshit, "apeshit": ("bananas",),
    "shithole": ("shrimp shack",), "shitholes": ("shrimp shacks",), "shitload": ("boatload",),
    "shitface": ("shrimp-face",), "shitfaced": ("sozzled",), "shite": ("shrimp",),
    "goddamn": ("googly",), "goddamned": ("googly",),
    "goddamnit": ("dagnab it",), "goddammit": ("dagnab it",), "goddamit": ("dagnab it",),
    "goddam": ("googly",),
    "god": _god(("golly",)), "god's": of_the_lord, "gods": ("great goslings",),
    "jesus": _christ(("jinkies", "jeepers", "jiminy", "jellybeans")), "christ": _christ(("crikey",)),
    "jesus's": of_the_lord, "christ's": of_the_lord,        # "jesus": a list, decided 2026-12-29
    "damn": ("dagnab",), "damned": ("dagnabbed",), "damning": ("dagnabbing",),
    "damnedest": ("dagnabbedest",), "damndest": ("dagnabbedest",),
    "damnin": ("dagnabbin'",), "dammit": ("dagnab it",), "damnit": ("dagnab it",),
    "damns": ("dagnabs",), "hell": ("hiccup",), "hells": ("hiccups",), "hellhole": ("henhouse",),
    "hellholes": ("henhouses",),
    "bitch": ("biscuit",), "bitches": ("biscuits",), "bitch's": ("biscuit's",),
    "bitching": ("bickering",), "bitchin": ("bickerin'",), "bitchy": ("bickery",),
    "sonofabitch": ("son of a biscuit",),
    "bastard": ("buzzard",), "bastards": ("buzzards",),
    "ass": ("caboose",), "asses": ("cabooses",), "asshole": ("acorn",), "assholes": ("acorns",),
    "dumbass": ("dumpling",), "dumb-ass": ("dumpling",), "jackass": ("jackrabbit",),
    "dumbasses": ("dumplings",), "jackasses": ("jackrabbits",), "smartasses": ("smarty-pantses",),
    "badass": _badass, "badasses": ("hotshots",), "fatass": ("fathead",),
    "asswipe": ("applehead",), "asswipes": ("appleheads",), "asshat": ("applehead",),
    "asshats": ("appleheads",), "lardass": ("marshmallow",), "assed": ("baked",),
    "half-assed": ("half-baked",), "halfassed": ("half-baked",),
    "arse": ("caboose",), "arses": ("cabooses",), "arsehole": ("acorn",), "arseholes": ("acorns",),
    "arsed": ("bothered",),
    "wiseass": ("smarty-pants",), "wiseasses": ("smarty-pantses",), "hardass": ("grump",),
    "hardasses": ("grumps",), "kickass": ("razzle-dazzle",), "tightass": ("pickle",),
    "tightasses": ("pickles",), "asskicker": ("rump-thumper",), "asskickers": ("rump-thumpers",),
    "asskicking": ("rump-thumping",), "asskickin": ("rump-thumpin'",), "assface": ("pancake-face",),
    "fine-ass": ("fancy-pants",), "smart-ass": ("smarty-pants",), "smartass": ("smarty-pants",),
    "crap": ("crumbs",), "crappy": ("crumbly",), "crapped": ("crumpled",), "crapping": ("crumpling",),
    "crappin": ("crumplin'",), "crapper": ("broom closet",),
    "piss": _piss, "pissed": _pissed, "pissing": ("tinkling",),
    "pissin": ("tinklin'",), "pisses": ("tinkles",), "pissant": ("pipsqueak",),
    "pissants": ("pipsqueaks",), "pisser": ("pickle",), "pissy": ("peppery",),
    "prick": ("pretzel",), "pricks": ("pretzels",),
    "dick": _dick(("doofus",), ("thumb",), ("lollipops",), ("silly",)),
    "dicks": _dick(("doofuses",), ("thumbs",), ("lollipops",), ("silly",)),
    "dicked": ("doodled",), "dicking": ("doodling",), "dickin": ("doodlin'",),
    "dickhead": ("doorknob",), "dickheads": ("doorknobs",), "dickless": ("doughless",), "dickwad": ("doorknob",),
    "dickwads": ("doorknobs",), "dickish": ("doofusy",), "cock": _dick(("rooster",), ("thumb",), ("lollipops",), ("silly",)),
    "cocks": _dick(("roosters",), ("thumbs",), ("lollipops",), ("silly",)),
    "cocksucker": ("clodhopper",), "cocksuckers": ("clodhoppers",),
    "cocksucking": ("cantankerous",), "cocksuckin": ("cantankerous",),
    "tits": _tits(("turnips",)), "titties": ("turnips",), "titty": ("turnip",),
    "blowjob": ("kiss",), "blowjobs": ("kisses",), "handjob": ("kiss",),
    "handjobs": ("kisses",), "twat": ("twit",), "twats": ("twits",),
    "wanker": ("wally",), "wankers": ("wallies",), "wanking": ("waffling",),
    "wankin": ("wafflin'",), "wanked": ("waffled",),
    "pussy": _pussy(("puffin",)), "pussies": ("puffins",), "cunt": ("cabbage",), "cunts": ("cabbages",),
    "whore": ("hooligan",), "whores": ("hooligans",), "whoring": ("hootenannying",),
    "whorin": ("hootenannyin'",), "whored": ("hootenannied",), "whorish": ("hoity-toity",),
    "whorehouse": ("pancake house",), "whorehouses": ("pancake houses",),
    "slut": ("silly goose",), "sluts": ("silly geese",), "slutty": ("silly",),
    "sexy": ("snazzy",), "sex": ("romance",), "sexual": ("romantic",), "sexually": ("romantically",),
    "sexier": ("snazzier",), "sexiest": ("snazziest",),
    "screw": lambda b, a: screw("", b, a, "kiss"), "screwed": lambda b, a: screw("ed", b, a, "kissed"),
    "screwing": lambda b, a: screw("ing", b, a, "kissing"), "queer": lambda b, a: ("fella",) if PLAIN["queer"](b, a) == "fella" else ("different",),
    "ho": ("hooligan",), "hoe": ("hooligan",), "hos": ("hooligans",), "hoes": ("hooligans",),
    "scumbag": ("scallywag",), "scumbags": ("scallywags",), "douche": ("noodle",),
    "douchebag": ("noodlehead",), "douchebags": ("noodleheads",), "boobs": ("turnips",),
    "tit": ("turnip",), "douches": ("noodles",), "frigging": ("flapping",), "friggin": ("flappin'",),
    "bloody": ("blooming",), "bollocks": ("balderdash",),
}
_PISSED = {"piss": "pickle", "pissed": "pickled", "pisses": "pickles", "pissing": "pickling"}
_WIFE = (r"(?:wife|husband|girlfriend|boyfriend|fianc[e\u00e9]e?|sister|brother|mother|mom|mama|daughter"
         r"|cousin|aunt|friend|boss|secretary|maid|nanny|babysitter|teacher|partner|ex)")


def screw(ending, before, after, love):
    """PURE. "Screw", when it is muted: who is cheated and who is loved is read off what follows."""
    said = {"": ("mess", "cheat", "forget", "goof"), "ed": ("messed", "cheated", "forgot", "finished"),
            "ing": ("messing", "cheating", "forgetting", "goofing")}[ending]
    if re.match(r"\s+(?:up|with|around|(?:\w+ ){1,2}up)\b", after, re.I):
        return (said[0],)
    if not re.search(r"\w[^\w]*$", before) or re.search(r"[.!?,;:\u2026\u2014] *$", before):
        return (said[2],)
    if re.match(r"\s+(?:my|your|his|her|their|our|the|a) (?:\w+ )?%s\b" % _WIFE, after, re.I):
        return (love,)
    if re.match(r"\s+\w", after) or re.search(r"\b(?:got|get|gets|getting|been) $", before, re.I):
        return (said[1],)
    return (said[3],)


def _porn(before, after):
    if re.match(r"\s+stars?\b", after, re.I):
        return ("movie",)
    return ("trashy",) if re.match(r"\s+(?!(?:and|or|on|in|is|was|all|at|with|for|to)\b)\w", after) \
        else ("bad movies",)


def _balls(before, after):
    if re.search(r"\b(?:bust|break|broke)\w* (?:my|your|his|her|their|our|everybody's) $", before, re.I):
        return ("chops",)
    if re.search(r"\bby (?:the|my|your|his|her|their) $", before, re.I):
        return ("collar",)
    if re.search(r"\b(?:in|on) (?:the|my|your|his|her|their) $", before, re.I):
        return ("shins",)
    return ("knees",) if _OF_SOMEBODY.search(before) else ("nerve",)


def _suck(kiss, stink):
    return lambda before, after: kiss if re.match(
        r"\s+(?:my|your|his|her|on|it|me|him|a|some|each)\b(?! up\b)", after, re.I) else stink


# WHAT VIDANGEL ALONE MUTES. It cuts by time, so any word can be under it, and our own list
# (lexicon.py) knows none of these. The same plain word at every level, unless a list has its own.
OTHERS = {
    "screw": lambda b, a: screw("", b, a, "sleep with"),
    "screwed": lambda b, a: screw("ed", b, a, "slept with"),
    "screwing": lambda b, a: screw("ing", b, a, "sleeping with"), "screws": ("cheats",),
    "bang": ("kiss",), "banged": ("kissed",), "banging": ("kissing",), "laid": ("a date",),
    "suck": _suck(("kiss",), ("stink",)), "sucks": _suck(("kisses",), ("stinks",)),
    "sucked": _suck(("kissed",), ("stunk",)), "sucking": _suck(("kissing",), ("stinking",)),
    "blow": lambda b, a: ("spare",) if re.match(r"\s+me\b", a, re.I) else ("candy",),
    "blows": ("stinks",),
    "hooker": ("party girl",), "hookers": ("party girls",), "prostitute": ("party girl",),
    "prostitutes": ("party girls",), "prostitution": ("shady business",),
    "stripper": ("dancer",), "strippers": ("dancers",), "porn": _porn, "porno": _porn,
    "pornos": ("bad movies",), "pornography": ("bad movies",), "pornographic": ("trashy",),
    "ho": ("floozy",), "hoe": ("floozy",), "hos": ("floozies",), "hoes": ("floozies",),
    "skank": ("floozy",), "skanks": ("floozies",), "tramp": ("flirt",), "tramps": ("flirts",),
    "wank": lambda b, a: ("break",) if re.search(r"\ba $", b, re.I) else ("goof off",),
    "wanks": ("goofs off",),
    "douches": ("drips",), "skanky": ("trashy",), "pimp": ("crook",),
    "pimps": ("crooks",), "brothel": ("roadhouse",), "bimbo": ("airhead",), "bimbos": ("airheads",),
    "boob": ("shoulder",), "boobs": ("shoulders",), "boobies": ("shoulders",), "tit": ("shoulder",),
    "knockers": ("shoulders",), "hooters": ("shoulders",), "jugs": ("shoulders",),
    "breast": ("shoulder",), "breasts": ("shoulders",), "nipple": ("elbow",), "nipples": ("elbows",),
    "balls": _balls, "ballsy": ("gutsy",), "nuts": _balls, "nutsack": ("knapsack",),
    "ballsack": ("knapsack",), "testicle": ("knee",), "testicles": ("knees",), "scrotum": ("knee",),
    "penis": ("thumb",), "penises": ("thumbs",), "vagina": ("tummy",), "vaginas": ("tummies",),
    "clit": ("knee",), "genitals": ("knees",), "crotch": ("lap",), "groin": ("hip",),
    "anus": ("backside",), "butthole": ("backside",), "butt": ("behind",), "butts": ("behinds",),
    "booty": ("behind",), "pecker": ("thumb",), "peckers": ("thumbs",),
    "schlong": ("thumb",), "schlongs": ("thumbs",), "dong": ("thumb",),
    "boner": ("crush",), "boners": ("crushes",), "hard-on": ("crush",), "hard-ons": ("crushes",),
    "hardon": ("crush",), "hardons": ("crushes",), "erection": ("crush",),
    "jizz": ("goo",), "jizzed": ("made a mess",), "jizzing": ("making a mess",), "jizzin": ("making a mess",), "jism": ("goo",), "semen": ("goo",),
    "sperm": ("goo",), "cumming": ("finishing",), "cums": ("finishes",),
    "cum": lambda b, a: ("finish",) if _TO_DO.search(b) or re.search(
        r"\b(?:i|you|me|him|her|let's|did|don't) $", b, re.I) else ("goo",),
    "anal": lambda b, a: ("fussy",) if re.search(
        r"\b(?:so|too|be|being|very|that|really|is|are) $", b, re.I) else ("private",),
    "dildo": ("gadget",), "dildos": ("gadgets",), "vibrator": ("gadget",),
    "orgy": ("wild party",), "orgies": ("wild parties",), "threesome": ("date for three",),
    "orgasm": ("good time",), "orgasms": ("good times",), "masturbate": ("goof off",),
    "masturbates": ("goofs off",), "masturbated": ("goofed off",), "masturbating": ("goofing off",),
    "masturbation": ("goofing off",), "horny": ("in the mood",), "kinky": ("silly",),
    "naked": ("undressed",), "nude": ("undressed",), "topless": ("undressed",),
    "condom": ("precaution",), "condoms": ("precautions",), "panties": ("underwear",),
    "hickey": ("bruise",), "hickeys": ("bruises",), "intercourse": ("romance",),
    "virgin": ("beginner",), "virgins": ("beginners",), "virginity": ("innocence",),
    "rape": ("attack",), "raped": ("attacked",), "raping": ("attacking",), "rapes": ("attacks",),
    "rapist": ("attacker",), "rapists": ("attackers",), "molest": ("hurt",), "molested": ("hurt",),
    "molester": ("attacker",), "pedophile": ("bad man",), "pedophiles": ("bad men",),
    "jerkoff": ("jerk",), "jerkoffs": ("jerks",), "jackoff": ("jerk",), "jackoffs": ("jerks",), "douche": ("drip",),
    "douchebag": ("drip",), "douchebags": ("drips",), "scumbag": ("scoundrel",),
    "scumbags": ("scoundrels",), "schmuck": ("chump",), "schmucks": ("chumps",), "putz": ("goof",),
    "fart": lambda b, a: ("geezer",) if re.search(r"\bold $", b, re.I) else ("toot",),
    "farts": lambda b, a: ("geezers",) if re.search(r"\bold $", b, re.I) else ("toots",),
    "farted": ("tooted",), "farting": ("tooting",), "turd": ("stinker",), "turds": ("stinkers",),
    "pee": ("tinkle",), "peed": ("tinkled",), "peeing": ("tinkling",),
    "poop": lambda b, a: ("break",) if re.search(r"\ban? $", b, re.I) else
    ("go potty",) if _TO_DO.search(b) else ("dirt",),
    "pooped": lambda b, a: ("bushed",) if re.search(
        r"\b(?:i'm|i am|you're|he's|she's|we're|they're|is|are|was|were|look|so|all) $", b, re.I)
    else ("made a mess",),
    "pooping": ("going potty",), "buttocks": ("behind",), "clitoris": ("knee",),
    "cunnilingus": ("kissing",), "fellatio": ("kissing",),
    "frigging": ("doggone",), "friggin": ("doggone",), "fricking": ("doggone",),
    "frickin": ("doggone",), "freaking": ("doggone",), "freakin": ("doggone",),
    "effing": ("doggone",), "bloody": ("blooming",), "bollocks": ("nonsense",),
    "bugger": lambda b, a: ("buzz",) if re.match(r"\s+off\b", a, re.I) else ("rascal",),
    "sod": lambda b, a: ("buzz",) if re.match(r"\s+off\b", a, re.I) else ("fella",),
    "tosser": ("twit",), "tossers": ("twits",),
    "lord": lambda b, a: ("grief",) if re.search(r"\bgood $", b, re.I) else ("goodness",),
    "lords": ("goodness",), "lordy": ("goodness",),
}
# The same of two words.
OTHER_PHRASES = {
    "jerk off": ("goof off",), "jerks off": ("goofs off",), "jerked off": ("goofed off",),
    "jerking off": ("goofing off",), "jack off": ("goof off",), "jacks off": ("goofs off",),
    "jacked off": ("goofed off",), "jacking off": ("goofing off",), "oral sex": ("kisses",),
    "oral pleasure": ("kisses",), "hard on": ("crush",), "jungle bunny": ("fella",),
    "jungle bunnies": ("fellas",), "camel jockey": ("fella",), "camel jockeys": ("fellas",),
    "porch monkey": ("fella",), "porch monkeys": ("fellas",), "white trash": ("riffraff",),
}
# "crazy-ass", "short-ass".
_ANY_ASS = re.compile(r"^([a-z]+)-ass(?:ed)?$")

# Plain words, no jokes. Straight before a noun the word goes ("... food").
_ONE, _MANY = "fella", "fellas"
PLAIN = {
    "retard": "dummy", "retards": "dummies", "retarded": "silly", "gyp": "cheat",
    "gyps": "cheats", "jews": "folks", "lesbians": "ladies",
    "gypped": "cheated", "gypsy": "traveler", "gypsies": "travelers", "cripple": "hurt fella",
    "cripples": "hurt fellas", "crippled": "hurt", "midget": "little fella",
    "midgets": "little fellas", "savage": "wild", "savages": "wild ones",
    "cracker": "cookie", "crackers": "cookies", "squaw": "lady", "squaws": "ladies",
    "dyke": "lady", "dykes": "ladies", "tranny": "person", "trannies": "people", "faggy": "silly", "faggotry": "silliness",
    "lesbo": "lady", "lesbos": "ladies", "shemale": "person",
    "mongoloids": "ninnies", "spaz": "klutz", "kraut": "German", "krauts": "Germans",
    "chinaman": "Chinese man", "chinamen": "Chinese men", "orientals": "Asian people",
    "skinnies": "locals", "coloreds": "Black folks", "negroes": "Black folks",
    "negros": "Black folks", "negroid": "Black", "whitey": "mister", "mongol": "fool",
    "fairy": "softy", "fairies": "softies", "pansy": "softy", "pansies": "softies",
    "redneck": "country boy", "rednecks": "country boys", "hillbilly": "country boy",
    "hillbillies": "country boys",
}
PLAIN.update((w, _ONE) for w in (
    "nigger", "nigga", "niggah", "nigguh", "chink", "spic", "wetback", "kike", "gook", "jap", "paki", "coon", "darkie",
    "darky", "faggot", "fag", "halfbreed", "half-breed", "redskin", "towelhead", "raghead",
    "honky", "honkey", "beaner", "dago", "injun", "wop", "guinea", "greaseball", "polack", "homo",
    "hebe", "heeb", "yid", "jigaboo", "moolie", "eggplant", "sambo",
    "slope", "spook", "spade", "mick", "gimp", "hymie", "coolie", "zipperhead"))
PLAIN.update((w, _MANY) for w in (
    "niggers", "niggas", "niggaz", "niggahs", "nigguhs", "chinks", "spics", "wetbacks", "kikes", "gooks", "japs",
    "pakis", "coons", "darkies", "faggots", "fags", "halfbreeds", "half-breeds", "redskins",
    "towelheads", "ragheads", "honkies", "beaners", "dagos", "dagoes", "injuns", "wops", "guineas",
    "greaseballs", "polacks", "homos", "hebes", "heebs", "yids", "jigaboos", "moolies", "eggplants",
    "queers", "slopes", "spooks", "spades", "micks", "gimps", "coolies", "zipperheads"))
# After a slur these say it was the noun itself ("that ... is", "the ... who"); any other plain
# word after one of _COLOURS is the noun it colours.
_COLOURS = frozenset(("chink", "gook", "jap", "paki", "spic", "redskin", "dago", "wop", "guinea"))
_NOT_A_NOUN = frozenset(
    "is was are were has had have can could will would did does do and or but in on at to of with "
    "who that he she they you i we from for by as if so said says got gets came went ran took "
    "the a an over up down out here there again now too right wants thinks keeps knows makes gives "
    "looks owns runs owes needs likes even just still always never really ain't don't didn't won't "
    "can't gonna wanted started tried called told because when while like then".split())


# WHAT A WORD CAN COLOUR ("that ... lawyer") is asked by name since 2026-12-29. Nearly every next word was taken for one,
# so the person went and "What's a ... doing here?" was said as "What's a old doing here?". In doubt somebody is meant:
# "that fella barber" is odd, "the standing there" is no sentence.
_NOUNS = frozenset(
    "accent accountant actor agent army artist baby band bar barber bartender bastard bastards beggar boss bosses boy boys "
    "boyfriend brother brothers buddy bum bums business butcher cab captain car cat chick church clothes clown club coach community "
    "cook cooks cop cops country cousin cousins cowboy crew crook crooks crowd culture dad daughter dentist devil diner doctor doctors dog dogs dress "
    "driver drivers dude dudes face family farmer father feet fellow fellows fighter film finger fingers food fool fools friend friends gang "
    "gangster gangsters gentleman ghetto girl girls girlfriend god grandma grandpa guard guards guy guys hair hand hands hat head "
    "holiday home house husband idiot joint judge kid kids king kingpin lady ladies language lawyer lawyers leader lives lover "
    "maid man men market mayor mob money mom moron mother mouth movie music name names nanny neighbor neighborhood neighbors "
    "neighbour neighbours nose nurse owner pal part party pastor people person pig pigs pimp place player players police "
    "politician poet preacher president priest prince princess prisoner prisoners professor punk queen rapper rat restaurant "
    "sailor school section shirt shoes shop side singer sister sisters skin slave slaves soldier soldiers son song songs store street stuff teacher "
    "team teeth temple thief thieves thing things thug thugs tongue town trash village voice waiter waitress wife "
    "wives witch woman women word words worker workers world writer king ring string wedding building painting clothing bed shed "
    "belly coward cowards liar liars loser losers traitor traitors asshole assholes bitch bitches cocksucker cocksuckers cunt cunts "
    "dick fucker fuckers motherfucker motherfuckers prick pricks pussy whore whores".split())
_NOUN_END = re.compile(r"(?:[a-z](?:man|men|woman|women|people|folks?)|[a-z]{3}(?:ists?|ians?|ments?|tions?|ness|ship|hood))$")
_ASKED = re.compile(r"\b(?:did|does|do|can|could|will|would|should|has|have|had|is|are|was|were|let|make|made|see|saw|watch|hear|heard|"
                    r"help)(?:n['\u2019]t)? (?:the|that|this|these|those|an?|some|your|my|his|her|our|their|any|no) (?:\w+ )?$", re.I)


def _names(before, after):
    """PURE. Does the next word name what this one colours ("... doctor")?"""
    word = re.match(r" ([\w'\u2019-]+)", after)
    word = word and re.sub(r"'s$", "", word.group(1).lower().replace("\u2019", "'"))
    return bool(word) and word not in _NOT_A_NOUN and (word in _NOUNS or not _ASKED.search(before) and bool(_NOUN_END.search(word)))


# THE ARTICLE BEFORE A MUTED WORD IS THE FILM'S OWN, and is heard. Where the word alone is said, one that does not fit it
# gives way to one that does.
_AFTER = {"a": {"old": "local", "airhead": "dingbat", "attacker": "criminal", "undressed": "barefoot", "elbow": "knuckle",
                "attack": "crime", "attacked": "hurt"},
          "an": {"fella": "old fella", "private": "intimate", "backside": "armpit", "crush": "infatuation", "butt": "idiot",
                 "jerk": "idiot", "pancake-face": "acorn-face", "tough guy": "expert", "rump-thumper": "acrobat",
                 "beating": "earful", "rump-thumping": "earful", "doggone": "awful", "good time": "adventure",
                 "wild party": "evening party"}}


def _fits(new, head):
    """PURE. `new`, or what stands for it behind the "a" or "an" that `head` ends on."""
    m = _ARTICLE.search(head)
    return _AFTER[(m.group(1) + m.group(2)).lower()].get(new, new) if m else new


# What a film about segregation is about: the word goes and what the line says stays.
def _black(before, after):
    if _ENDS.match(after) and re.search(r"(?:^|[.,!?;:…—-])\s*$", before):
        return _ONE                     # somebody spoken to
    return "Black" if _names(before, after) or re.search(
        r"(?:\b(?:is|are|was|were|am|he|she|they)|['\u2019](?:s|re|m)) $", before, re.I) else "Black man"


def _nip(one, body):
    """The slur, or what somebody has two of."""
    return lambda b, a: body if re.search(r"\b(?:my|your|her|his|their|those) $", b, re.I) else one


# Words of every day, muted only where VidAngel's own people wrote the word (slotfit, 2026-12-29).
PLAIN.update({"jew": lambda b, a: "talk" if re.match(r" (?:me|you|him|her|us|them|it)\b.* down\b", a, re.I)
              else "old" if _names(b, a) else _ONE,
              "lesbian": lambda b, a: "gay" if _names(b, a) else "lady",
              "yellow": lambda b, a: "chicken" if not _names(b, a) else "little" if re.search(
                  r"\b(?:greasy|dirty|filthy|slimy|lousy) $", b, re.I) else "lousy",
              "skinny": lambda b, a: "scrawny" if _names(b, a) else "local",
              "nip": _nip(_ONE, "elbow"), "nips": _nip(_MANY, "elbows")})
PLAIN.update({"mongoloid": lambda b, a: "silly" if _names(b, a) else "ninny",       # never what "retard" becomes
              "negro": _black, "colored": _black, "coloured": _black,
              "oriental": lambda b, a: "Asian" if _names(b, a) else "Asian man",
              "queer": lambda b, a: "gay" if _names(b, a) or not re.search(
                  r"\b(?:an?|you|that|this|the|old|little|some) (?:\w+ )?$", b, re.I) else "fella"})
# A name, by its capital in the middle of a sentence, that the list takes for the word.
_NAME = {"dick": "Rick"}

_WORDS_IN = re.compile(r"[\w'\u2019]+(?:-[\w'\u2019]+)*")
_PISSED_OFF = re.compile(
    "%s(piss|pissed|pisses|pissing)%s (me|you|him|her|us|them|everybody|everyone|people) off\\b"
    % (OPEN, CLOSE), re.I)
_MUTED = re.compile("%s([^%s]*)%s" % (OPEN, CLOSE, CLOSE))
_PIECE = re.compile("%s+([^%s]*)%s" % (BEGIN, END, END))
_ONE_WORD = re.compile("(%s?)([^\\s%s%s-]+)(%s?)" % (OPEN, OPEN, CLOSE, CLOSE))
_ARTICLE = re.compile(r"\b(a)(n?)( )$", re.I)


def _phrase(words):
    """One phrase, any of its words muted, a hyphen as good as a space and a dot allowed behind an initial."""
    one = "%s?%%s%s?" % (OPEN, CLOSE)
    return re.compile(r"(?<![\w-])" + r"[ -]".join(
        one % (re.escape(w) + (r"\.?" if len(w) == 1 and w != "a" else "")).replace("'", "['\u2019]") for w in words.split()) + r"(?![\w-])", re.I)


class Table(object):
    """One list of clean words. `phrases` {what was said: (choices)}, `words` the same, or a
    function of the text before and after that answers the choices; `any_ass` what "crazy-ass"
    becomes; `pissed` the four forms of "... somebody off"; `roots` [(root, what it becomes)] for a
    word nobody listed that has one inside it ("un...believable": lexicon's _ROOTS); `milder` {a clean word:
    what this list says for it, or a function of the text before and after}: G mutes "jerk" too, so a list for
    G never puts one in. `everyday_words`: everyday.py's, below all the others."""

    def __init__(self, phrases, words, any_ass, pissed, roots, milder=None, everyday_words=None):
        self.milder = milder or {}
        self.roots, phrases = roots, dict(OTHER_PHRASES, **phrases)
        self.phrases = [(_phrase(p), p, phrases[p])
                        for p in sorted(phrases, key=lambda p: (-len(p), p))]
        own = dict(OTHERS, **words)
        self.words, self.any_ass, self.pissed = dict(everyday_words or {}, **own), any_ass, pissed
        self.everyday = frozenset(everyday_words or ()) - frozenset(own)

    def has(self, word):
        return word in self.words or word in PLAIN

    def mild(self, new, before, after):
        """PURE. `new`, a clean word between these two texts, as this list says it."""
        to = self.milder.get(new.lower())
        return new if to is None else to(before, after) if callable(to) else to


# What the lists share is said at PG too. "Golly" and "crikey" stay: they are the joke.
SILLY = Table(dict(everyday.PHRASES_SILLY, **PHRASES), WORDS, "%s-pants", _PISSED, (
    ("fucking", "fudging"), ("fuck", "fudge"), ("goddamn", "googly"), ("goddam", "googly"),
    ("bitch", "biscuit"), ("asshole", "acorn"), ("whore", "hooligan"), ("shit", "shrimp")), {
        "sleep with": "kiss", "slept with": "kissed", "sleeping with": "kissing", "jerk": "joker", "jerks": "jokers",
        "fool": "goof", "fools": "goofs", "dummy": "goof", "dummies": "goofs", "twit": "ninny", "twits": "ninnies",
        "chump": "goose", "chumps": "geese", "idiot": "oaf", "idiots": "oafs", "floozy": "hooligan", "floozies": "hooligans", "gay": "different"}, everyday.SILLY)


def bare(text):
    """PURE. A line without any of this module's marks."""
    return re.sub("[%s%s%s%s]" % (OPEN, CLOSE, BEGIN, END), "", text)


_SOUNDS = (("tch", "C"), ("ch", "C"), ("sh", "S"), ("ck", "k"), ("dge", "J"), ("ph", "f"), ("wh", "w"), ("qu", "kw"), ("igh", "I"), ("ee", "i"), ("ea", "i"),
           ("oo", "U"), ("ou", "V"), ("ow", "V"), ("x", "ks"), ("c", "k"), ("ing", "in"), ("ng", "N"), ("mn", "m"), ("ed", "d"))
_VOWELS = "aeiouyUIV"
_WEAK_END = ("in", "er", "ers", "y", "d", "s", "an", "on", "is", "ys", "iis", "ier", "iest", "aly", "est", "yest")


def _sound(word):
    """PURE. About how a word sounds: a letter a sound, no letter twice."""
    word = re.sub(r"[^a-z]", "", word.lower())
    for a, b in _SOUNDS:
        word = word.replace(a, b)
    return re.sub(r"e$", "", re.sub(r"([a-zA-Z])\1", r"\1", word))


def _rhyme(sound):
    """PURE. From the vowel of its last strong syllable on."""
    at = [i for i, c in enumerate(sound) if c in _VOWELS]
    weak = len(at) > 1 and (len(sound) - at[-1] < 3 or re.search(r"(?:in|er|ers|y|d|s)$", sound))
    return sound[at[-2 if weak else -1]:] if at else sound


def _one_off(a, b):
    """PURE. Are two sounds the same but for one sound?"""
    if len(a) > len(b):
        a, b = b, a
    i = next((i for i in range(len(a)) if a[i] != b[i]), len(a))
    return a[i:] == b[i + 1:] or len(a) == len(b) and a[i + 1:] == b[i + 1:]


def too_close(was, new):
    """PURE. Does a clean word sound like the word it stands for: a rhyme, one sound away, much the same all through, or one
    that begins with it ("prickly")? By the spelling, so roughly. What both have (a phrase's other words) is not asked."""
    olds, news = was.lower().split(), new.lower().split()
    for a in olds:
        for b in news:
            x, y = _sound(a), _sound(b)
            if a in news or b in olds or len(x) < 3 or len(y) < 3:
                continue
            end = _rhyme(x)
            if len(end) > 1 and end not in _WEAK_END and y.endswith(end) or y.startswith(x) \
                    or difflib.SequenceMatcher(None, x, y).ratio() >= 0.72 \
                    or any(_one_off(x, _sound(part)) for part in b.split("-") if len(_sound(part)) > 2):
                return True
    return False


# "In ...' name": the mark stands behind the muted word, or in it.
_HIS = re.compile("(?<!['\u2018])(" + OPEN + "(?:Jesus|Christ|God))(?:" + CLOSE + "['\u2019]s?|['\u2019]" + CLOSE + ")(?=\\s+[a-z])", re.I)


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


KIND = ("kind",)        # in `uses`, beside the counts: how strong the film's list calls what is muted here


def strength(word):
    """PURE. "slur", "sexual", "crude" or "profanity" of a form of a word slotfit.SPELLED has, else None."""
    import slotfit                      # which reads the word lists itself
    bases = slotfit._forms().get(word.replace(" ", "_")) or ()
    found = set(slotfit.SPELLED[b][0] for b in bases if b in slotfit.SPELLED)
    return next((k for k in ("slur", "sexual", "crude", "profanity") if k in found), None)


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
    text = _HIS.sub(lambda m: m.group(1) + "'s" + CLOSE, text)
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
            left, right = bare(text[:m.start()]), bare(text[m.end():])
            some = choices(left, right) if callable(choices) else choices
            new = table.mild(pick(key, some, text[:m.start()]), left, right).split(" ")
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
        if word in _COLOURS and _names(before, behind):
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
            plain = PLAIN.get(w)
            new = pick(w, got, left) if got else plain(left, right) if callable(plain) else plain
            return new and table.mild(new if whole else _fits(new, left), left, right)
        new = None
        if word in _NAME and re.search(r"[a-z],? $", before) and m.group(1)[1:].islower() \
                and m.group(1)[:1].isupper():
            new = _NAME[word]
        new = new or known(word) or known(word.replace("-", ""))
        if new is None and word.endswith("'s"):
            new = known(word[:-2])
            new = new and new + "'s"
        if new is None and _ANY_ASS.match(word):
            first = _ANY_ASS.match(word).group(1)
            # "crazy-ass": the first half is only muted with it. Where "crazy" alone is muted too, it goes as well.
            new = table.any_ass % (first not in table.everyday and known(first, before, "") or table.mild(first, before, behind))
        if new is None and "-" in word and any(table.has(p) for p in word.split("-")):
            parts = word.split("-")             # "messed-up": each part it is
            new = "-".join((table.milder or p not in table.everyday) and known(p, before if not i else "", "".join(
                "-" + x for x in parts[i + 1:])) or p for i, p in enumerate(parts))
        if new is None:
            new = next((word.replace(r, to) for r, to in table.roots if r in word), None)
        if new is None:                         # nobody listed it: what fits there, by how strong it is
            new = everyday.default(word, before, behind, strength(word) or uses.get(KIND))
        if new is None:
            at = m.end()
            continue
        head, tail = _swap(text, m.start(), m.end(), new if whole else _fits(new, before), 1, whole)
        text, at = head + tail, len(head)


def put(text, uses=None, table=None):
    """PURE but for `uses`. slots(whole=True), with nothing to show which words are new."""
    return _PIECE.sub(r"\1", slots(text, uses, table, whole=True))
