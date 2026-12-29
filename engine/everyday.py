#!/usr/bin/python3
"""What is said in the place of an everyday word that an edition mutes: "stupid", "shut up", "gosh", "freak".

VidAngel's lists file some 120 such words as childish, crude or a slur, G mutes them, and until 2026-12-29 no list here had a
word for them: the place was the film's background alone. They are ordinary words, so what stands for one depends on what it
does in its sentence: "mad at me" is cross, "a mad dog" is wild, "I hate to say" is "I dread to say".

    PLAIN, SILLY    {word: (choices), or a function of the text before and after that answers them}: sillyword.Table's form.
                    Every list has them, below its own words.
    PHRASES_PLAIN, PHRASES_SILLY    the same for "shut up" and its like, where any of the words is muted
    default(word, before, after, kind)    what fits the place of a word NOBODY listed, by how strong it is, or None

NOTHING HERE MAY BE A WORD THAT G MUTES, and none may sound like the word it stands for (sillyword.too_close): a voice
says it, and the listening afterwards must not hear the old one. test_everyday.py asks both of every word. PURE."""
import re

_END = r"\s*(?:$|[.!?,;:\u2026\u2014\"\u201d)-])"            # nothing follows in its clause
_THING = r"\s+(?!(?:at|about|with|to|for|of|in|on|as|and|or|but|that|if|when|because|than|enough|right|now|then|though|too|" \
         r"again|here|there|like|what|how|who|why|is|are|was|were|i|you|he|she|it|we|they|you're|i'm)\b)[a-z]"
_OWN = r"\b(?:my|your|his|her|their|our)\s(?:\w+\s)?$"
_VERB = r"(?:\b(?:to|i|you|we|they|don't|didn't|doesn't|not|never|can|can't|could|will|won't|would|wouldn't|should|shouldn't|" \
        r"gonna|gotta|wanna|let's|and|just|really|always|still|do|did|might|must|please)|'ll|'d)\s$"
_ONE = r"\b(?:an?|the|this|that|such an?|what an?|you|little|old|poor|big|some|any|another|every|no|total|complete|real)\s$"
_WHOM = r"\s+(?:me|you|him|her|us|them|it|that|this|everybody|everyone|anybody|anyone|people|yourself|myself|himself|herself|" \
        r"ourselves|themselves|my|your|his|our|their|the)\b"


def _is(pattern, text):
    return re.search(pattern, text, re.I) is not None


def _goes(pattern, text):
    return re.match(pattern, text, re.I) is not None


def _thing(wild, else_):
    """An adjective that says one thing before a noun ("a mad dog") and another alone ("he's mad")."""
    return lambda b, a: wild if _goes(_THING, a) and not _is(r"\b(?:so|too|very|be|been|get|getting|got)\s$", b) else else_


def _mad(wild, cross):
    def choose(b, a):
        if _is(r"\b(?:go|goes|going|gone|went|stark raving|like|(?:drive|drives|driving|drove)\s\w+)\s$", b) or _goes(r"\s+about\b", a):
            return ("wild",)
        return _thing(wild, cross)(b, a)
    return choose


def _fool(noun):
    def choose(b, a):
        if _goes(r"\s+around\b", a):
            return ("goof",)
        if _goes(_WHOM, a) and not _is(_ONE, b) or _is(_VERB, b) and not _is(r"\b(?:i|you)\s$", b) and not _goes(_END, a):
            return ("trick",)
        return ("fella",) if _is(r"\b(?:poor|old|lucky)\s$", b) else noun
    return choose


def _freak(noun):
    def choose(b, a):
        if _goes(r"\s+out\b", a):
            return ("flip",)
        if _goes(_WHOM + r"(?:\s+\w+)?\s+out\b", a):
            return ("wig",)
        return ("strange",) if _goes(r"\s+(?:accident|storm|occurrence|event|wave|snowstorm|thing)\b", a) else noun
    return choose


def _out(way, whom, alone):
    """"freaked out" and "freaked me out": two different words are said for them."""
    return lambda b, a: way if _goes(r"\s+out\b", a) else whom if _goes(_WHOM, a) else alone


def _jerk(noun):
    return lambda b, a: ("yank",) if _goes(r"\s+(?:\w+\s+)?(?:around|away|back)\b", a) or _is(_VERB, b) and not _is(r"\byou\s$", b) \
        else ("spicy",) if _goes(r"\s+(?:chicken|pork|sauce|seasoning)\b", a) else noun


def _creep(noun):
    return lambda b, a: ("sneak",) if _goes(r"\s+(?:up|around|in|into|out|past|along|over|through)\b", a) else noun


def _creeps(nouns):
    return lambda b, a: ("shivers",) if _is(r"\bthe\s$", b) and _goes(_END, a) else \
        ("sneaks",) if _goes(r"\s+(?:up|around|in|into|past|along|over|through)\b", a) else nouns


def _gay(b, a):
    return ("silly",) if _is(r"\b(?:so|that's|this is|too)\s$", b) else ("different",)


def _fat(b, a):
    if _goes(r"\s+chance\b", a):
        return ("small",)
    if _goes(_END, a) and _is(r"\b(?:the|body|of|burns?|trims?|extra|any|some|more|less|much|baby|animal|and)\s$", b):
        return ("blubber",)
    return ("big",)


def _bum(b, a):
    if _is(_OWN, b) and _goes(_END, a) or _is(r"\bon (?:the|my|your|his|her)\s$", b):
        return ("behind",)
    if _goes(r"\s+(?:leg|knee|hip|arm|ankle|foot|shoulder|deal|rap|luck|steer|note)\b", a):
        return ("bad",)
    return ("borrow",) if _is(_VERB, b) and not _is(r"\byou\s$", b) else ("drifter", "loafer")


def _hump(b, a):
    return ("hill",) if _is(r"\b(?:an?|the|this|that|its|over|one|last)\s$", b) else ("kiss",)


def _shag(b, a):
    return ("fuzzy",) if _goes(r"\s+(?:carpet|rug|pile|haircut|pad)\b", a) else ("smooch",)


def _snatch(b, a):
    return ("tummy",) if _is(_OWN, b) and _goes(_END, a) else ("grab",)


def _hate(b, a):
    if _goes(r"\s+to\b", a):
        return ("dread",)
    if _goes(r"\s+(?:crimes?|mail|groups?|speech|letters?)\b", a):
        return ("spite",)
    if _goes(_END, a) and _is(r"\b(?:of|the|with|and|so much|such|your|his|her|my|their|pure|this|that|more|no|by|from)\s$", b):
        return ("anger", "spite")
    return ("can't stand",) if _is(r"(?:^|[^\w'\s]\s*|\b(?:and|but|because|really|just)\s|\s)(?:i|you|we|they)\s$", b) \
        and not _is(r"\b(?:do|did|don't|didn't|would|will|could|can|should|if|make|makes|made|let)\s\w+\s$", b) else ("loathe", "dislike")


def _hated(b, a):
    return ("dreaded",) if _goes(r"\s+to\b", a) else ("disliked",) if _is(r"\b(?:is|are|was|were|be|been|have|has|had|most|the)\s$", b) \
        else ("couldn't stand", "disliked")


def _junk(b, a):
    return ("sloppy",) if _goes(r"\s+(?:food|mail|science)\b", a) else ("wreck",) if _goes(r"\s+of an?\b", a) else ("garbage", "trash")


def _nut(noun):
    return lambda b, a: ("snack",) if _goes(r"\s+(?:allerg\w+|butter|bar|bread|roast|mix)\b", a) else noun


def _knob(noun):
    return lambda b, a: noun if _is(r"\b(?:you|such a|what a|little|a complete|a total|a real)\s$", b) else ("handle",)


def _poof(b, a):
    return ("whoosh",) if _is(r"(?:^|[.!?,;:\u2026\u2014-]\s*|\b(?:and|then|go|goes|went|just)\s)$", b) else ("fella",)


def _punk(noun):
    return lambda b, a: ("loud",) if _goes(r"\s+(?:rock\w*|bands?|music|records?|show|scene|kid)\b", a) else noun


def _kook(noun):
    """"He's a psycho" and "he went psycho on me"."""
    return lambda b, a: ("wild", "bonkers") if _is(r"\b(?:go|goes|going|gone|went|all|so|totally|completely|is|are|was|he's|she's|they're|you're)\s$", b) \
        else ("wild",) if _goes(_THING, a) else noun


def _dang(excl, before_it, colour):
    """"Dang!", "dang it", "the dang door"."""
    return lambda b, a: before_it if _goes(r"\s+it\b", a) else colour if _goes(_THING, a) else excl


def _gosh(excl):
    return lambda b, a: ("stars",) if _is(r"\bmy\s$", b) else excl


def _slur(one, many=False):
    """"A ... boy" is a local boy."""
    return lambda b, a: ("local",) if not many and _goes(_THING, a) else one


def _heck(b, a):
    if _is(r"\b(?:the|like|as|for|in)\s$", b):
        return ("blazes",) if not _goes(r"\s+with\b", a) else ("dickens",)
    if _goes(r"\s+of an?\b", a):
        return ("whale",)
    return ("oh",) if _goes(r"[\s,]+(?:no|yes|yeah|yep|nope)\b", a) else ("dickens",) if _is(r"\b(?:an?|one)\s$", b) else ("shucks",)


def _frick(b, a):
    return ("blazes",) if _is(r"\bthe\s$", b) else ("goof",) if _goes(r"\s+(?:up|around|off)\b", a) else ("shucks", "rats")


def _way(say):
    return lambda b, a: say


# "word: plain choices | silly choices", of somebody: with their plurals.
_PEOPLE = """
bozo: goof, oaf | noodle, airhead
brat: rascal, grouch | pickle, stinker
butthead: numbskull, oaf | noodle, goofball
chump: goof, oaf | noodle, goose
coward: chicken | chicken, scaredy-cat
dimwit: numbskull, oaf | noodle, airhead
dipstick: goof, oaf | noodle, airhead
dirtbag: weasel | stinker, weasel
do-che: drip | drip
dork: goof, oaf | noodle, airhead
dummy: goof, oaf | noodle, airhead
fatty: slowpoke | dumpling
git: rascal, oaf | noodle, airhead
idiot: goof, oaf | noodle, airhead
knucklehead: numbskull, oaf | noodle, goofball
liar: fibber | fibber, storyteller
loser: flop, washout | lemon, stinker
maggot: worm, grub | worm, slug
monster: beast, ogre | beast, ogre
moron: goof, oaf | noodle, airhead
nerd: bookworm, egghead | bookworm, egghead
nimrod: goof, oaf | noodle, airhead
runt: squirt, shrimp | squirt, shrimp
sicko: weasel, oddball | weasel, oddball
slag: troublemaker | hooligan
sucker: rascal | rascal, lollipop
twerp: pipsqueak, squirt | pipsqueak, squirt
twit: ninny, oaf | noodle, airhead
weenie: chicken | noodle, chicken
weiner: sausage | sausage
weirdo: kook, oddball | goofball, oddball
wiener: sausage | sausage
wimp: chicken | chicken
wuss: chicken | chicken
bosom: chest | chest
gonad: knee | knee
sphincter: backside | backside
"""
# The same of what is no person: as it stands.
_OTHERS = """
blimey: goodness, mercy | jeepers, wowzers
crikey: goodness, mercy | jeepers, wowzers
gee: wow, boy | wowzers, boy
geez: wow, boy | wowzers, boy
jeez: wow, boy | wowzers, boy
stupid: silly | goofy, loopy
stupider: sillier | goofier, loopier
stupidest: silliest | goofiest, loopiest
stupidity: silliness | goofiness
stupidly: carelessly | carelessly
dumb: silly | goofy, loopy
dumber: sillier | goofier, loopier
dumbest: silliest | goofiest, loopiest
crazier: wilder | wackier
craziest: wildest | wackiest
craziness: nonsense | nonsense
crazily: wildly | wildly
crazies: kooks, oddballs | fruitcakes, oddballs
insanity: nonsense, awful nonsense | nonsense, awful nonsense
insanely: wildly, awfully | wildly, awfully
madder: crosser, angrier | grumpier
maddest: wildest | wackiest
madness: nonsense | nonsense
madman: wild man | wild man
madmen: wild men | wild men
weird: odd, strange | odd, funky
weirder: stranger, odder | funkier
weirdest: strangest, oddest | funkiest
weirdly: strangely, oddly | strangely, oddly
ugly: plain, awful | lumpy, awful
uglier: plainer | lumpier
ugliest: plainest | lumpiest
nasty: awful, mean | icky, yucky
nastier: meaner | yuckier
nastiest: meanest | yuckiest
disgusting: awful, revolting | icky, yucky
pathetic: sad, hopeless | soggy, droopy
ridiculous: absurd, silly | absurd, goofy
useless: no good | no good, floppy
lame: poor, weak | soggy, corny
lamest: poorest | soggiest
lamer: poorer | soggier
idiotic: absurd, silly | absurd, goofy
moronic: absurd, silly | absurd, goofy
creepy: eerie, spooky | eerie, spooky
creepier: spookier | spookier
creepiest: spookiest | spookiest
creeping: sneaking | sneaking
fatter: bigger | rounder
fattest: biggest | roundest
nerdy: brainy | brainy
dorky: goofy | goofy
wimpy: feeble | noodly
pissy: cranky, grumpy | cranky, grumpy
genital: private | private
foolish: silly, unwise | silly, unwise
foolishness: nonsense | nonsense
fooled: tricked | tricked
gays: fellas | fellas
scum: slime, filth | slime, sludge
labia: lap | lap
pubes: whiskers | whiskers
danged: doggone | googly
humping: smooching | smooching
humped: kissed | kissed
humps: hills | hills
shagging: smooching | smooching
shagged: smooched | smooched
shags: smooches | smooches
snatched: grabbed | grabbed
snatches: grabs | grabs
snatching: grabbing | grabbing
hates: can't stand, dislikes | can't stand, dislikes
hating: disliking | disliking
hater: grouch | grouch
haters: grouches | grouches
jerked: yanked | yanked
jerking: yanking | yanking
junky: crummy | crummy
nutty: silly | loopy
fracking: doggone | googly
fracked: ruined | ruined
fricked: ruined | ruined
bugged: bothered | bothered
buggered: ruined | ruined
buggers: rascals | rascals
sods: fellas | fellas
punked: tricked | tricked
jewed: cheated | cheated
pooper: spoiler | spoiler
poops: makes a mess | makes a mess
bummed: disappointed | disappointed
bummer: letdown | letdown
bums: drifters, loafers | drifters, loafers
"""
_PLURAL = {"wild man": "wild men", "chicken": "chickens", "goose": "geese", "scaredy-cat": "scaredy-cats"}


def _many(word):
    """PURE. More than one of them."""
    if word in _PLURAL:
        return _PLURAL[word]
    if word.endswith("y") and word[-2:-1] not in "aeiou":
        return word[:-1] + "ies"
    return word + ("es" if word.endswith(("s", "ch", "sh", "x")) else "s")


def _read(text):
    for line in text.strip().split("\n"):
        word, both = line.split(": ", 1)
        plain, silly = both.split(" | ")
        yield word, tuple(plain.split(", ")), tuple(silly.split(", "))


def _tables():
    plain, silly = {}, {}
    for word, p, s in _read(_PEOPLE):
        plain[word], silly[word] = p, s
        plain[_many(word)], silly[_many(word)] = tuple(map(_many, p)), tuple(map(_many, s))
    for word, p, s in _read(_OTHERS):
        plain[word], silly[word] = p, s
    for word, p, s in (
            ("crazy", _thing(("wild",), ("wild", "bonkers")), _thing(("wacky", "kooky"), ("bonkers", "cuckoo"))),
            ("insane", _thing(("wild", "awful"), ("wild", "unhinged")), _thing(("wacky", "awful"), ("bonkers", "unglued"))),
            ("gosh", _gosh(("mercy", "heavens")), _gosh(("jeepers", "wowzers"))), ("golly", _gosh(("mercy", "heavens")), _gosh(("jeepers", "wowzers"))),
            ("hajji", _slur(("fella",)), None), ("hajjis", _slur(("fellas",), True), None), ("kaffir", _slur(("fella",)), None),
            ("kaffirs", _slur(("fellas",), True), None), ("pikey", _slur(("drifter",)), None), ("pikeys", _slur(("drifters",), True), None),
            ("peckerwood", _slur(("yokel",)), None), ("peckerwoods", _slur(("yokels",), True), None),
            ("allah", lambda b, a: ("angels",) if _is(r"\ban\s$", b) else ("heaven",), None),
            ("limey", lambda b, a: ("British",) if _goes(_THING, a) else ("Brit",), None), ("limeys", _way(("Brits",)), None),
            ("effed", lambda b, a: ("messed",) if _goes(r"\s+up\b", a) else ("awful",), None),
            ("mad", _mad(("wild",), ("cross", "angry")), _mad(("wild", "wacky"), ("grumpy", "cranky"))),
            ("fool", _fool(("goof", "oaf")), _fool(("goof", "goose"))),
            ("fools", lambda b, a: ("tricks",) if _goes(_WHOM, a) else ("goofs", "oafs"), lambda b, a: ("tricks",) if _goes(_WHOM, a) else ("goofs", "geese")),
            ("fooling", lambda b, a: ("goofing",) if _goes(r"\s+around\b", a) else ("tricking",) if _goes(_WHOM, a) else ("kidding",), None),
            ("freak", _freak(("kook", "oddball")), _freak(("goofball", "oddball"))),
            ("freaks", _out(("flips",), ("wigs",), ("kooks", "oddballs")), _out(("flips",), ("wigs",), ("goofballs", "oddballs"))),
            ("freaked", _out(("flipped",), ("wigged",), ("scared",)), None),
            ("jerk", _jerk(("clown", "rat")), _jerk(("joker", "stinker"))),
            ("jerks", _way(("clowns", "rats")), _way(("stinkers",))),
            ("creep", _creep(("snake", "weasel")), _creep(("weasel", "slug"))),
            ("creeps", _creeps(("snakes", "weasels")), _creeps(("weasels", "slugs"))),
            ("gay", _gay, None), ("fat", _fat, None), ("bum", _bum, None), ("hump", _hump, None), ("shag", _shag, None),
            ("snatch", _snatch, None), ("hate", _hate, None), ("hated", _hated, None), ("junk", _junk, None),
            ("tush", _way(("behind",)), _way(("caboose", "behind"))),
            ("nut", _nut(("kook", "oddball")), _nut(("goofball", "oddball"))),
            ("knob", _knob(("goof",)), _knob(("noodle",))), ("knobs", _way(("handles",)), None),
            ("poof", _poof, None), ("poofs", _way(("fellas",)), None),
            ("punk", _punk(("rascal", "hoodlum")), _punk(("pickle", "stinker"))), ("punks", _way(("rascals", "hoodlums")), _way(("pickles", "stinkers"))),
            ("lunatic", _kook(("menace", "oddball")), _kook(("goofball", "oddball"))), ("lunatics", _way(("kooks", "oddballs")), _way(("goofballs",))),
            ("maniac", _kook(("kook", "oddball")), _kook(("goofball", "oddball"))), ("maniacs", _way(("kooks", "oddballs")), _way(("goofballs",))),
            ("psycho", _kook(("menace", "oddball")), _kook(("goofball", "oddball"))), ("psychos", _way(("kooks", "oddballs")), _way(("goofballs",))),
            ("wacko", _kook(("menace", "oddball")), _kook(("goofball", "oddball"))), ("wackos", _way(("kooks", "oddballs")), _way(("goofballs",))),
            ("dang", _dang(("rats", "shucks"), ("blast",), ("doggone",)), _dang(("rats", "fiddlesticks"), ("blast",), ("googly",))),
            ("darn", _dang(("rats", "shucks"), ("blast",), ("doggone",)), _dang(("rats", "fiddlesticks"), ("blast",), ("googly",))),
            ("darned", _dang(("doggoned",), ("doggoned",), ("doggone",)), _dang(("doggoned",), ("doggoned",), ("googly",))),
            ("heck", _heck, None), ("frick", _frick, None), ("frack", _frick, None)):
        plain[word], silly[word] = p, s or p
    return plain, silly


PLAIN, SILLY = _tables()
PHRASES_PLAIN = {
    "shut up": ("hush", "pipe down"), "shut the hell up": ("pipe down",), "shut your mouth": ("pipe down",), "shut it": ("hush", "pipe down"), "zip it": ("hush",),
    "suck it": ("beat it",), "nut job": ("kook", "oddball"), "nut jobs": ("kooks", "oddballs"), "whack job": ("kook", "oddball"),
    "whack jobs": ("kooks", "oddballs"), "nut sack": ("knees",), "nut case": ("kook", "oddball"),
}
PHRASES_SILLY = dict(
    PHRASES_PLAIN, **{"shut up": ("hush", "button up"), "shut your mouth": ("button your lip",), "nut job": ("goofball", "oddball"),
                      "nut jobs": ("goofballs", "oddballs"), "whack job": ("goofball", "oddball"), "whack jobs": ("goofballs", "oddballs")})


# WHAT NOBODY LISTED. Read by its ending and the place it stands in; `kind` is slotfit.SPELLED's ("slur", "sexual", "crude",
# "profanity") or a mark of the film's list. Where the place does not say what kind of word it is, there is none: the
# film's background is better than a word that makes no sense.
def default(word, before, after, kind):
    word = word.lower()
    many = word.endswith("s") and not word.endswith("ss")
    noun = _is(_ONE, before) or _is(_OWN, before) or _is(r"\b(?:those|these|them|bunch of|of|two|many|all)\s$", before)
    if kind == "slur":
        return "local" if _goes(_THING, after) and not many else "fellas" if many else "fella"
    if kind == "sexual":
        if word.endswith(("ing", "in'")):
            return "kissing"
        if word.endswith("ed") and not noun:
            return "kissed"
        if _is(r"\byou\s(?:\w+\s)?$", before) and _goes(_END, after):
            return "rascals" if many else "rascal"
        if noun and (_goes(_END, after) or not _goes(_THING, after)):
            return "things" if many else "thing"
        return "kiss" if _is(_VERB, before) and _goes(_WHOM, after) else None
    if kind in ("crude", "profanity"):
        if _is(r"\b(?:you|an?|the|that|this|those|these)\s(?:\w+\s)?$", before) and _goes(_END, after) and not word.endswith(("ing", "ed")):
            return "rascals" if many else "rascal"
        if _goes(_THING, after) and (word.endswith(("ing", "in'", "ed", "y")) or _is(_ONE, before)):
            return "doggone"
    return None
