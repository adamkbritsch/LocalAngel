#!/usr/bin/python3
"""ONE plain word and ONE silly word for each swear word (decided 2026-12-30). It took the place of lists to pick from.

A swear word is its root: "-s", "-ed", "-ing" and "-er" are the endings of one clean word, in every sentence, at every level,
in a voice, a subtitle and on a word seen in the picture. A compound that is a word of its own has its own pair. The mild
word for a swear word ("heck"), where a level mutes it, has the pair of the strong one.

    PAIRS           {root: (plain, silly)}, read from _TABLE, where a word is swapped
    LISTED          every form there is
    words(silly)    sillyword.Table's form, for one of the two lists: {a form: (clean word,), or a Fitting}

A Fitting is asked with the text before and after, and answers () where the one word does not fit there: said alone, inside
the film's own sound, it is left out and the background fills the gap (so is one that does not fit the film's "a" or "an").
A line that is printed or said again as a whole has no such gap, and without its word it would be lost: there the one word
stands (`anyway`). NO OTHER WORD IS EVER PICKED.

A word here holds at G too, so it is none that G mutes ("darn", "jerk"), but for the two that are the joke
("golly", "crikey"); it does not sound like the word it stands for (sillyword.too_close). test_pairs.py asks both. PURE."""
import re

# The endings that no rule gets right.
_ODD = {("silly goose", "s"): "silly geese", ("silly goose", "y"): "silly", ("rascal", "y"): "rascally", ("stink", "ed"): "stank",
        ("clodhopper", "y"): "clodhopping", ("crumbs", "y"): "crumbly", ("blazes", "s"): "blazes", ("doofus", "ish"): "doofusy",
        ("dagnab", "ed"): "dagnabbed", ("dagnab", "ing"): "dagnabbing", ("dagnab", "est"): "dagnabbedest",
        ("doggone", "est"): "doggonedest",
        ("shoulders", "one"): "shoulder", ("turnips", "one"): "turnip", ("bullfrogs", "one"): "bullfrog",
        ("bullfrogs", "ing"): "bullfrogging", ("crumbs", "ed"): "crumbed", ("crumbs", "ing"): "crumbing",
        ("troublemaker", "ing"): "troublemaking", ("troublemaker", "ed"): "made trouble"}


def shape(word, ending):
    """PURE. A clean word with an ending: "flip", "ing" -> "flipping"."""
    if (word, ending) in _ODD:
        return _ODD[(word, ending)]
    if ending in ("", "one"):
        return word
    if ending == "it":
        return word + " it"
    if ending == "'s":
        return word + ("'" if word.endswith("s") else "'s")
    if ending == "in":
        return shape(word, "ing")[:-1] + "'"
    if ending == "ers":
        return shape(word, "er") + "s"
    if ending == "s":
        return word[:-1] + "ies" if re.search(r"[^aeiou]y$", word) else word + ("es" if re.search(r"(?:[sxz]|[cs]h)$", word) else "s")
    if ending in ("ish", "ally"):
        return word + ending
    if ending in ("er", "est", "ed") and re.search(r"[^aeiou]y$", word):
        return word[:-1] + "i" + ending
    if word.endswith("e"):
        return word[:-1] + ending
    twice = re.search(r"^[^aeiou]*[aeiou][^aeiouwxy]$", word)       # one short syllable: "crud", but not "tick" or "goof"
    return word + (word[-1] if twice else "") + ending


# THE PLACE TO SWAP A WORD: "swear word | plain | silly | its forms, each with the ending its clean word takes". The endings of
# a clean word follow by themselves (shape). No forms given: the word and its plural.
_TABLE = """
fuck | flip | fudge | fuck- fucks-s fuck's-'s fucked-ed fucking-ing fuckin-in fucker-er fuckers-ers frigging-ing friggin-in fricking-ing frickin-in freaking-ing freakin-in effing-ing frick- frack- fricked-ed fracked-ed effed-ed fracking-ing
motherfucker | rascal | marshmallow | motherfucker- motherfuckers-s motherfucker's-'s mofo- mofos-s motherfucking-y motherfuckin-y motherfucka- motherfuckas-s motherfuck- mothafucka- mothafuckas-s muthafucka- muthafuckas-s mothafucker- mothafuckers-s
shit | crud | shrimp | shit- shits-s shit's-'s shitty-y shitting-ing shittin-in shat-ed shite-
bullshit | baloney | bullfrogs | bullshit- bullshitting-ing bullshittin-in bullshitter-one
goddamn | doggone | googly | goddamn- goddamned- goddam- goddamnit-it goddammit-it goddamit-it
damn | doggone | dagnab | damn- damns-s damned-ed damning-ing damnin-in damnedest-est damndest-est dammit-it damnit-it darn- darned-ed darnedest-est dang- danged-ed
hell | blazes | hiccup | hell- hells-s heck-
bitch | grouch | biscuit | bitch- bitches-s bitch's-'s bitching-ing bitchin-in bitchy-y
son of a bitch | son of a gun | son of a biscuit | sonofabitch-
bastard | scoundrel | buzzard
ass | behind | caboose | ass- asses-s arse- arses-s butt- butts-s
asshole | oaf | acorn | asshole- assholes-s arsehole- arseholes-s
piss | tick | pepper | piss- pisses-s pissed-ed pissing-ing pissin-in
crap | crud | crumbs | crap- crappy-y crapped-ed crapping-ing crappin-in
dick | clown | doofus | dick- dicks-s dickish-ish dicked-ed dicking-ing dickin-in
cock | clown | rooster
prick | rascal | pretzel
pussy | chicken | puffin
cocksucker | snake | clodhopper | cocksucker- cocksuckers-s cocksucking-y cocksuckin-y
cunt | snake | cabbage
whore | troublemaker | hooligan | whore- whores-s ho- hoe- hos-s hoes-s whoring-ing whorin-in whored-ed
slut | flirt | silly goose | slut- sluts-s slutty-y whorish-y
twat | goofball | ninny
wanker | pipsqueak | wally | wanker- wankers-s wanking-ing wankin-in wanked-ed
screw | goof | goof | screw- screws-s screwed-ed screwing-ing
suck | stink | stink | suck- sucks-s sucked-ed sucking-ing
bloody | blooming | blooming | bloody-
bollocks | nonsense | balderdash | bollocks-
god | goodness | golly | =
gosh | goodness | jeepers | gosh- golly- crikey- cripes-
jesus | goodness | jinkies | jeez- geez-
christ | goodness | crikey | =
jesus christ | good grief | Jiminy Cricket | =
dumbass | goof | dumpling | dumbass- dumb-ass- dumbasses-s
jackass | clown | jackrabbit
smartass | smart aleck | smarty-pants | smartass- smart-ass- smartasses-s wiseass- wiseasses-s
badass | tough guy | hotshot | badass- badasses-s
fatass | slowpoke | fathead
lardass | slowpoke | marshmallow
hardass | hard case | grump
tightass | tightwad | pickle
half-assed | half-baked | half-baked | half-assed- half-ass- halfassed- assed-
kickass | terrific | razzle-dazzle | kickass-
asswipe | airhead | applehead
asshat | airhead | applehead
assface | oaf | acorn-face
asskicker | tough guy | rump-thumper
asskicking | beating | rump-thumping | asskicking- asskickin-
fine-ass | fancy | fancy-pants | fine-ass-
arsed | bothered | bothered | arsed-
dickhead | numbskull | doorknob | dickhead- dickheads-s dickwad- dickwads-s
dickless | gutless | doughless | dickless-
fuckhead | blockhead | fiddlehead
fuckface | blockhead | funny-face
fuckwit | nitwit | flapdoodle
fuckup | foul-up | flop
clusterfuck | train wreck | hullabaloo
mindfuck | mind game | mind-boggler
shithead | blockhead | shrimphead
shitface | blockhead | shrimp-face
dipshit | numbskull | doodlebug
shithole | dump | shrimp shack
hellhole | dump | henhouse
shitload | boatload | boatload
shitfaced | sloshed | sozzled | shitfaced-
shitless | silly | silly | shitless-
horseshit | hogwash | horsefeathers | horseshit-
chickenshit | chicken | chicken noodle
batshit | bananas | bananas | batshit- apeshit-
crapper | john | broom closet
pissant | pipsqueak | pipsqueak
pisser | bummer | pickle
pissy | cranky | peppery | pissy-
whorehouse | roadhouse | pancake house
scumbag | scoundrel | scallywag
douche | drip | noodle
douchebag | drip | noodlehead
sex | romance | romance | sex-
sexy | lovely | snazzy | sexy- sexier-er sexiest-est
sexual | romantic | romantic | sexual- sexually-ally
tits | shoulders | turnips | tits- titties- titty- tit-one boobs- boobies- boob-one
balls | nerve | nerve | balls-
blowjob | kiss | kiss
handjob | kiss | kiss
"""


def _read():
    pairs, forms = {}, {}
    for line in _TABLE.strip().split("\n"):
        root, plain, silly, its = (line.split(" | ") + [""])[:4]
        pairs[root] = (plain, silly)
        its = its.split() or ["%s-" % root, "%s-s" % shape(root, "s")]
        forms[root] = [tuple(f.rpartition("-")[::2]) for f in its if f != "="]
    return pairs, forms


PAIRS, FORMS = _read()
LISTED = frozenset(form for its in FORMS.values() for form, _ending in its)


# WHERE THE ONE WORD DOES NOT FIT.
_ENDS = r"\s*(?:$|[.!?,;:\u2026\u2014\"\u201d-])"
_HIS = r"\s+(?:my|your|his|her|their|our)(?:\s+\w+)?\s"
_WHO = r"\s+(?:me|you|him|her|us|them|'em|\u2019em)\b"
_SELF = r"\s+(?:my|your|him|her|our|them)sel(?:f|ves)\b"
_BODY = r"\b(?:my|your|his|her|their|our|each other's|one another's) (?:\w+ )?$"
_HAS = r"\b(?:have|has|had|got|having) (?:an? |the )?(?:\w+ ){0,2}$"
_TO_DO = r"(?:\b(?:to|gonna|gotta|wanna|will|would|could|might|can't|can\u2019t|go|and)|['\u2019]ll) $"


def _is(pattern, text):
    return re.search(pattern, text, re.I) is not None


def _goes(pattern, text):
    return re.match(pattern, text, re.I) is not None


def _starts(before):
    return not _is(r"\w[^\w]*$", before) or _is(r"[.!?,;:\u2026\u2014\"\u201c-]\s*$", before)


def _fuck(form, silly, b, a):
    if form.startswith("fucker"):
        return not _is(r"\bmother[\s-]$", b)        # half of it is still heard: any word behind it gives the rest away
    return silly or _is(r"\bthe $", b) or not (_goes(r"\s+off\b", a) or _goes(_WHO + r"\s+off\b", a))     # "flip off" is a rude sign of its own


def _shit(form, silly, b, a):
    """The thing, and what somebody calls out: not what somebody does."""
    if form in ("shat", "shitting", "shittin"):
        return False
    if _is(r"\b(?:this|that|the|other|some|any|no|more|of|same|your|my|his|her|their|our|all) $", b) \
            or _is(r"\band $", b) and not _is(r"\b(?:eat|sleep|drink|sit|squat|piss|puke|go) and $", b):
        return True                                 # "all this other ... you bought", "serious and ..."
    return not (_goes(_HIS + r"*(?:pants|trousers|shorts|britches|drawers|bed)\b", a) or _goes(_SELF, a) or _goes(_WHO, a) and not _starts(b)
                or _is(_TO_DO, b) and _goes(_ENDS, a) or _is(r"\b(?:take|takes|taking|took|taken|have|having|need) a $", b)
                or _is(r"\b(?:i|he|she|we|they|who|somebody|someone|dog|cat|bird|horse|pigeon|baby|kid) $", b)
                and _goes(r"\s+(?:on|in|all over)\b", a))


def _bullshit(form, silly, b, a):
    return form == "bullshitter" or form == "bullshit" and not _goes(r"\s+(?:me|you|him|her|us|them|your|my|around)\b", a)


def _piss(form, silly, b, a):
    if form in ("pissing", "pissin", "piss", "pisses") and _goes(r"\s+off\b", a):
        return silly or not _starts(b)              # "tick off!" tells nobody to go
    if form == "pissed":
        return not (_goes(r"\s+(?:on|in|all over|away)\b", a) and not _is(
            r"(?:\b(?:is|are|was|were|am|be|so|get|got)|['\u2019](?:s|re|m)) $", b) or _goes(_HIS, a) or _goes(_SELF, a))
    return False                                    # what somebody does, or takes


def _dick(form, silly, b, a):
    if form in ("dicked", "dicking", "dickin"):
        return _goes(r"\s+around\b", a)
    return not (_is(_BODY, b) or _is(_HAS, b) or _is(r"\bsuck(?:s|ed|ing|in['\u2019]?)? (?:some |a )?$", b)
                or _goes(r"\s+(?:pics?|pictures?|photos?|jokes?)\b", a)
                or _goes(r"\s+(?:the|your|that|his|my) (?:gun|pistol|hammer|rifle)\b", a)
                or _is(r"\b(?:know|knows|mean|means|do|does|did) $", b) and _goes(_ENDS, a))


def _pussy(form, silly, b, a):
    return not (_is(_BODY, b) or a[:1] == "-" or _goes(r"\s+(?:out|wagon|mobile|magnet|posse|palace)\b", a) or _is(
        r"\b(?:some|any|no|that|get|gets|getting|got|find|found|for|of|want|wants|buy|chasing) $", b))


def _screw(form, silly, b, a):
    return _goes(r"\s+(?:up|with|around|(?:\w+ ){1,2}up)\b", a)


def _suck(form, silly, b, a):
    return not _goes(r"\s+(?:my|your|his|her|on|it|me|him|a|some|each)\b(?! up\b)", a)


def _balls(form, silly, b, a):
    return not (_is(_BODY, b) or _is(r"\b(?:by|in|on) (?:the|my|your|his|her|their) $", b))


FITS = {
    "fuck": _fuck, "shit": _shit, "bullshit": _bullshit, "piss": _piss, "dick": _dick, "cock": _dick, "pussy": _pussy,
    "screw": _screw, "suck": _suck, "balls": _balls,
    "ass": lambda form, silly, b, a: not (_is(r"\bpieces? of $", b) or form.startswith("butt") and _goes(r"\s+(?:in|out)\b", a)),
    "batshit": lambda form, silly, b, a: not _goes(r"\s+(?:crazy|insane|nuts|mad)\b", a),
    "damn": lambda form, silly, b, a: form != "damning",        # "... evidence"
    "crap": lambda form, silly, b, a: form in ("crap", "crappy") and not _is(r"\b(?:take|takes|taking|took|taken|need) a $", b),
    "whore": lambda form, silly, b, a: form not in ("whoring", "whorin", "whored"),
    "wanker": lambda form, silly, b, a: form in ("wanker", "wankers"),
    "bitch": lambda form, silly, b, a: not _goes(r"\s+out\b", a),
    "motherfucker": lambda form, silly, b, a: form != "motherfuck",
    "tits": lambda form, silly, b, a: form != "titty" and not (_goes(r"[\s-]+up\b", a) or _is(r"\bcalm (?:my|your|his|her|their) $", b)),
}


def one(root, silly, ending=""):
    """PURE. The clean word of a root with an ending."""
    return shape(PAIRS[root][1 if silly else 0], ending)


class Fitting(object):
    """The clean word of one form, where it may not fit: see this module's docstring."""

    def __init__(self, root, form, ending, silly):
        self.root, self.form, self.ending, self.silly = root, form, ending, silly

    def anyway(self, before, after):
        # "He's an ass" calls him what "asshole" does.
        root = "asshole" if self.root == "ass" and _is(r"\ban $", before) else self.root
        return (one(root, self.silly, self.ending),)

    def __call__(self, before, after):
        return self.anyway(before, after) if FITS[self.root](self.form, self.silly, before, after) else ()


def words(silly):
    """PURE. As this module's docstring says. The holy names are not here: whether one is called out is for
    sillyword.in_earnest to say."""
    return dict((form, Fitting(root, form, ending, silly) if root in FITS else (one(root, silly, ending),))
                for root, forms in FORMS.items() for form, ending in forms)
