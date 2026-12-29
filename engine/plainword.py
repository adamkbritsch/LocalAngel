#!/usr/bin/python3
"""What a muted swear word becomes where the switch "Silly words" is off: the word a person would say instead.

The user, 2026-12-28: "I want every mute covered with an audio thing". So each muted word needs a
clean one in its place, with the picture showing as well (muteword.py). With "Silly words" on it is a silly one
(sillyword.py); here it is a plain, natural one, chosen by us: he can change any of them. PG-13 only
mutes fewer words, so it has the same list. G mutes "jerk", "darn" and "butt" as well, so there the same list says
something milder (MILD): never a word that G itself takes out.

THE RULES OF THE LIST
  - The most natural word first. The same first sound and about the same length only decide between
    two that are equally natural (docs/NEW-AUDIO.md).
  - Never a word our own list knows (lexicon.py), at any level, and never a double meaning.
  - The sentence still means what it meant, so what a word becomes is read off the words round it:
    "the ...", "... you", "I'm ...", "... up" are five different words. Those words are the film's own
    sound and stay as they are.
  - A slur is one plain word at every level: sillyword.PLAIN.

PURE. sillyword.put and sillyword.slots do the work; this is only their other table."""
import re

import everyday
import sillyword

# "... him up", "... my stuff up": the first word of these is not "with".
_UP = (r"\s+(?:me|you|him|her|it|us|them|this|that|things|everything|everybody|people|(?:my|your|his"
       r"|her|their|our|this|that|the)\s+[\w'\u2019-]+)\s+(?:up|over)\b")
_OUT_OF = r"\s+(?:me|you|him|her|us|them|everybody|people)\s+out of\b"
_FOLKS = r"\s+(?:my|your|his|her|their)\s+(?:own\s+)?(?:mother|mom|mama|sister|father|dad|family|wife)\b"
# Somebody called something: "You dumb ...", "Poor ... never saw it coming."
_POOR = (r"\b(?:poor|dumb|stupid|sick|crazy|lucky|old|little|fat|ugly|silly|worthless|useless|sorry|lazy"
         r"|rich|miserable|skinny|arrogant|evil|sneaky|cheap|you) $")
# "(What) are you doing?", "(What) is this place?", "(Why) you rolling your eyes?"
_ASKS = r"\s*(?:(?:are|is|was|were|do|did|does|you're|you\u2019re)\b|['\u2019]s\b)"
_NOBODY = r"\s*(?:$|[.!?,;:\u2026\u2014\"\u201d-])"        # nothing follows in its sentence
_WHO = r"\s+(?:me|you|him|her|us|them|'em|\u2019em|it|that|this|everybody|everyone|somebody|anybody)\b"


def _is(pattern, text):
    return re.search(pattern, text, re.I) is not None


def _starts(before):
    """Does the sentence, or what is said after a comma or a dash, begin here?"""
    return not re.search(r"\w[^\w]*$", before) or _is(r"[.!?,;:\u2026\u2014\"\u201c-]\s*$", before)


def _asks(after):
    """Is this the rest of "What the ..."? ("... you eating here for?")"""
    if re.match(_ASKS, after, re.I):
        return ("What",)
    return ("Why",) if re.match(r"\s+you \w+ing\b", after, re.I) else None


def _fuck(before, after):
    if not re.search(r"\w", before) and _asks(after):
        return _asks(after)
    if _is(r"\b(?:the|in|what|who|where|how|as) $", before):
        return ("heck",)
    if _is(r"\bholy $", before):
        return ("cow",)
    if re.match(r"\s+(?:buddy|buddies|friend|friends)\b", after, re.I):
        return ("kissing",)
    if _is(r"\b(?:good|great|lousy|terrible|decent) $", before) and re.match(_NOBODY, after):
        return ("kisser",)
    if _is(r"\b(?:just|only|quick|pity|mercy)(?: a)?(?: quick| pity| mercy)? $", before) \
            and re.match(_NOBODY, after):
        return ("fling",)
    if _is(r"\b(?:a|flying|one|two|single|solitary) $", before):
        return ("hoot",)
    if re.match(r"\s+knows\b", after, re.I):
        return ("who",)
    if _is(r"\bgo $", before) and re.match(_FOLKS, after, re.I):
        return ("bother",)
    if re.match(r"[\s-]+(?:up|with|around|about)\b", after, re.I):
        return ("mess",)
    if re.match(_UP, after, re.I):
        return ("mess",)
    if re.match(r"\s+off\b", after, re.I):
        return ("buzz",)
    if re.match(r"\s+(?:yes|yeah|no)\b", after, re.I):
        return ("heck",)
    if re.match(r"\s+me\b", after, re.I) and _starts(before):
        return ("bless",)
    if re.match(r"\s+(?:your|my|him|her|his|them)sel(?:f|ves)\b", after, re.I):
        return ("stuff",)
    if re.match(_WHO, after, re.I) or re.match(r"\s+(?:the|your|my|his|her|their|all)\b", after, re.I):
        asked = re.match(r"[^.!]*\?", after) and re.search(r"\w", before)
        return ("forget",) if _starts(before) and not asked else ("mess with",)
    if _starts(before) and re.match(_NOBODY, after):
        return ("shoot",)
    if re.match(_NOBODY, after) or _is(_POOR, before):
        return ("fool",)                # "You dumb ...!"
    if re.match(r"\s+(?!(?:man|dude|baby|buddy|sir|guys)\b)\w", after, re.I) and _starts(before):
        return ("forget",)              # "... pride!"
    return ("shoot",) if _starts(before) else ("mess",)


def _fucks(before, after):
    if re.match(r"\s+(?:up|with|around|about)\b", after, re.I) or re.match(_UP, after, re.I):
        return ("messes",)
    return ("messes with",) if re.match(_WHO, after, re.I) else ("hoots",)


def _fucked(before, after):
    if _is(r"^\W*(?:oh,? |just |go )?get $", before) and re.match(_NOBODY, after):
        return ("stuffed",)
    if re.match(_OUT_OF, after, re.I):
        return ("cheated",)
    if _is(r"\bwants? to get $", before):
        return ("kissed",)
    if _is(r"\b(?:get|gets|got|getting) $", before) and not re.match(r"\s+(?:up|over|with)\b", after, re.I):
        return ("burned",)
    if re.match(r"[\s-]+(?:up|with|around|about|over)\b", after, re.I):
        return ("messed",)
    if re.match(_UP, after, re.I):
        return ("messed",)
    if re.match(r"\s+(?:off)\b", after, re.I):
        return ("buzzed",)
    if re.match(_WHO, after, re.I) or re.match(r"\s+by\b", after, re.I) \
            or _is(r"(?<!going )\bto be $", before):
        return ("messed with",)
    return ("finished",)


def _fucking(before, after):
    if re.match(r"\s+(?:with|around|about)\b", after, re.I) or re.match(_UP, after, re.I) \
            or (re.match(r"\s+up\b", after, re.I) and not _is(r"\b(?:the|a|this|that|no) $", before)):
        return ("messing",)
    if re.match(_OUT_OF, after, re.I):
        return ("cheating",)
    if re.match(r"\s+freak", after, re.I):
        return ("flat-out",)
    if re.match(r"\s+(?:me|you|him|us|them)\b", after, re.I) \
            and _is(r"(?:'re|'m|'s|\u2019re|\u2019m|\u2019s|\b(?:are|am|is|was|were|been|stop)) $", before):
        return ("messing with",)
    return ("freaking",)


def _shit(before, after):
    if re.match(r"\s+(?:me|you|him|her|us|them)\b", after, re.I) \
            and (_is(r"\b(?:i|you|don't|don\u2019t|not|to|would|wouldn't) $", before)):
        return ("kid",)
    if re.match(r"\s+(?:my|your|his|her|their|our|him|them)(?:\s+\w+)?\s*(?:pants|trousers|shorts"
                r"|bed|sel(?:f|ves))\b", after, re.I):
        return ("wet",)
    if _is(r"\b(?:to|gotta|gonna|wanna) $", before) and re.match(_NOBODY, after):
        return ("go",)
    if _is(r"\b(?:i|he|she|we|they|who|somebody|someone|dog|cat|bird|horse|pigeon|baby|kid) $", before) \
            and re.match(r"\s+(?:on|in|all over)\b", after, re.I):
        return ("went",)
    if re.match(r"\s+happen(?:s|ed)?\b", after, re.I):
        return ("stuff",)
    if re.match(r"\s+creek\b", after, re.I):
        return ("salt",)
    if re.match(r"\s+out of luck\b", after, re.I):
        return ("plumb",)
    if _is(r"\btalk(?:s|ed|ing|in['\u2019]?)? $", before):
        return ("trash",)
    if _is(r"\b(?:load|loads|crock) of $", before):
        return ("baloney",)
    if _is(r"\b(?:worth|matter|matters) a $", before):
        return ("hoot",)
    if _is(r"(?:\b(?:you|he|she|i|we|they) (?:are|is|am|was|were)|\b(?:you|we|they)['\u2019]re|\bi['\u2019]m"
           r"|\bs?he['\u2019]s) the $", before) and re.match(_NOBODY, after):
        return ("best",)
    if re.match(_NOBODY, after) and _is(
            r"\b(?:you|he's a|he\u2019s a|she's a|that|an?|the) (?:\w+ )?(?:little|lying|miserable|ungrateful"
            r"|arrogant|sneaky|smug|sorry|lazy|selfish|dumb|crazy|rotten) $|\byou $", before):
        return ("punk",)
    if re.match(r"\s+of an? \w", after, re.I) and _is(r"\b(?:an?|this|that) (?:\w+ )?$", before):
        return ("junk",)
    if _is(r"\b(?!(?:get|gets|got|take|takes|took|move|carry|throw)\b)\w+ the (?:living |holy )?$", before) \
            and re.match(r"\s+out(?:ta| of)\b", after, re.I):
        return ("stuffing",)
    if _is(r"\b(?:give|gives|gave|giving) (?:a|one|two)(?: flying)? $", before):
        return ("hoot",)
    if _is(r"\b(?:take|takes|taking|took|taken|have|having|need) a $", before):
        return ("pit stop",)
    if _is(r"\bholy $", before):
        return ("smokes",)
    if _is(r"\bpieces? of $", before):
        return ("junk",)
    if _is(r"\bfull of $", before):
        return ("it",) if re.match(_NOBODY, after) else ("baloney",)
    if _is(r"\blike $", before):
        return ("garbage",)
    if _is(r"\beat(?:s|ing)? $", before):
        return ("dirt",)
    if _is(r"\b(?:take|takes|taking|took) $", before):
        return ("guff",)
    if _is(r"\bin $", before) and re.match(_NOBODY, after):
        return ("mud",)
    if _is(r"\bdeep $", before):
        return ("trouble",)
    if _is(r"\ba $", before) and re.match(r"\s+\w", after):
        return ("lousy",)
    if _is(r"\b(?:buy|buys|buying|bought) $", before) or (
            re.match(_NOBODY, after)
            and _is(r"(?:\b(?:is|are|was|were|be|am|total|pure|utter)|['\u2019](?:s|re|m)) $", before)):
        return ("junk",)
    if _is(r"\b(?:tough|oh|aw|ah|well|so) $", before) and re.match(_NOBODY, after):
        return ("luck",) if _is(r"\btough $", before) else ("shoot",)
    if _is(r"^\W*no $", before) and re.match(_NOBODY, after):
        return ("kidding",)
    if _is(r"\b(?:mean|means|know|knows|knew|worth|do|does|did|say|said|got|get|have|ain't|ain\u2019t|isn't|isn\u2019t) $",
           before) and _is(r"\b(?:ain|don|doesn|didn|isn|wasn|haven|hasn|won|can|couldn)['\u2019]t\b", before) \
            and (re.match(_NOBODY, after)
                 or re.match(r"\s+(?:unless|until|till|about|to|for|without)\b", after, re.I)):
        return ("squat",)
    if _starts(before):
        return ("shoot",)
    return ("stuff",)


def _shitting(before, after):
    return ("kidding",) if re.match(r"\s+(?:me|you|him|her|us|them)\b", after, re.I) else ("going",)


def _god(before, after):
    if _is(r"\bgood $", before):
        return ("grief",)
    if _is(r"\b(?:thank|thanks to|honest to|swear to) $", before) \
            or re.match(r"\s+(?:knows|only knows)\b", after, re.I):
        return ("goodness",)
    if re.match(r"\s+(?:forbid|help|willing)\b", after, re.I):
        return ("heaven",)
    if _is(r"\bby $", before):
        return ("golly",)
    said = sillyword.in_earnest(before, after)
    return (said,) if said else ("gosh",)


def _bitch(before, after):
    if _is(r"\b(?:son|sons) of a? ?$", before):
        return ("gun",)
    if sillyword._EATING.search(before) and re.match(r"\s+out\b", after):
        return ("dinner",)
    if _is(r"\blike (?:a|some|your|my) (?:little )?$|\b(?:my|your|his) $", before):
        return ("chump",)
    if _is(r"\b(?:it|that|this|life|payback|karma|what)(?:'s|\u2019s| is| was) (?:a|such a|one) $", before):
        return ("bear",)
    if _is(r"\b(?:to|don't|don\u2019t|always|and) $", before) \
            and re.match(r"\s+(?:about|at|and)\b", after, re.I):
        return ("gripe",)
    if _is(r"\b(?:eating|giving|give|gives|gave) (?:a|some) $", before):
        return ("girl",)
    return ("snake", "brat")


def _bitches(before, after):
    return ("guns",) if _is(r"\bsons of $", before) else ("snakes", "brats")


def _ass(before, after):
    if _is(r"\bpain in (?:the|my|your|his|her) $", before):
        return ("neck",)
    if _is(r"\bpieces? of $", before):
        return ("work",)
    if _is(r"\ban $", before):
        return ("idiot",)
    if _is(r"\b(?:a|such a|dumb|stupid|lazy) $", before):
        return ("jerk",)
    return ("butt",)


def _bastard(before, after):
    return ("guy",) if _is(r"\b(?:poor|lucky|old|tough|smart|clever) $", before) else ("jerk",)


def _dick(insult, part):
    body = sillyword._dick(insult, part, ("eggs",), ("rude",))

    def choose(before, after):
        if re.match(r"\s+around\b", after, re.I):
            return ("mess",)
        if _is(r"\b(?:know|knows|mean|means|do|does|did) $", before) and re.match(_NOBODY, after):
            return ("squat",)
        return body(before, after)
    return choose


def _cock(before, after):
    if re.match(r"\s+(?:the|your|that|his|my) (?:gun|pistol|hammer|rifle)\b", after, re.I):
        return ("load",)
    return _dick(("jerk",), ("thumb",))(before, after)


def _pissed(before, after):
    if re.match(r"\s+(?:on|in|all over|away)\b", after, re.I):
        return ("peed",)
    return ("mad",)


def _sex(before, after):
    if _is(r"\b(?:have|has|had|having|want|wants|wanted) $", before):
        return ("a date",)
    return ("romance",)


def _heck(before, after):
    """At G, for "heck"."""
    if re.match(r"\s+of an?\b", after, re.I):
        return "whale"                  # "one ... of a night"
    if _is(r"\bholy $", before):
        return "smokes"
    if re.match(r"\s+out(?:ta| of)\b", after, re.I) and _is(
            r"\b(?:scar|beat|bor|kick|knock|annoy|shock|surpris|bother|irritat|freak|confus)\w* the (?:living )?$", before):
        return "daylights"              # "scared the ... out of me", but "get her the ... out of here"
    if _is(r"\b(?:raise|raises|raised|raising) $", before):
        return "a ruckus"
    if re.match(r"\s+with\b", after, re.I) or _is(
            r"\b(?:the|in|like|as|what|who|where|how|why|when|to|from|bloody|blooming|doggone) $", before):
        return "blazes"
    if re.match(r"\s+(?:is|was|has|had|on|for|to|in)\b", after, re.I):
        return "trouble"
    if _starts(before) or _is(r"\b(?:oh|aw|ah|well|so) $", before) or re.match(r"\s+(?:yes|yeah|no)\b", after, re.I):
        return "goodness"
    return "trouble"                    # "It was ...", "go through ..."


def _doggone(before, after):
    """At G, for "freaking" and "darn": twice in a row it is another word."""
    twice = _is(r"\bdoggone $", before) or re.match(r"\s+doggone\b", after, re.I)
    return "rotten" if twice and re.match(r"\s+\w", after) else "doggone"


def _darn(before, after):
    if _is(r"\b(?:a|one|two|single) $", before) and (re.match(_NOBODY, after) or re.match(
            r"\s+(?:about|what|who|if|how|whether|where|why|for|either|when)\b", after, re.I)):
        return "hoot"
    return _doggone(before, after)


def _hell(before, after):
    return ("blazes",) if _is(r"\b(?:to|in|from) $", before) and re.match(_NOBODY, after) else ("heck",)


# Said as a phrase. At least one word of it must be a muted one.
PHRASES = {
    "jesus h christ": ("jeez Louise",),
    "jesus fucking christ": ("jeez Louise",),
    "jesus christ": sillyword._christ(("jeez Louise",)),
    "jesus fuck": ("jeez Louise",), "jesus christ's": sillyword.of_the_lord,
    "blow job": ("kiss",), "blow jobs": ("kisses",),
    "hand job": ("kiss",), "hand jobs": ("kisses",),
    **sillyword._sakes(*["Pete's"] * 3), **sillyword._loves("Pete"),
    "god damn it": ("darn it",),
    "god damn": ("darn",),
    "damn it": ("darn it",),
    "fucking a": ("freaking A",),
    "no fucking shit": ("no freaking kidding",),
    "fuck yourself": ("stuff yourself",),
    "bad motherfucker": ("bad dude",),
    "piss off": ("buzz off",),
    "pissed off": ("ticked off",),
    "pisses off": ("ticks off",),
    "pissing off": ("ticking off",),
    "take a piss": ("take a leak",),
    "taking a piss": ("taking a leak",),
    "took a piss": ("took a leak",),
}
_MF, _MFS = ("creep", "punk", "rat"), ("creeps", "punks", "rats")
WORDS = {
    "fuck": _fuck, "fucks": _fucks, "fuck's": ("heck's",), "fucked": _fucked,
    "fucking": _fucking,
    "fuckin": lambda b, a: tuple(w.replace("ing", "in'") for w in _fucking(b, a)),
    "fucker": lambda b, a: ("hubbard",) if _is(r"\bmother $", b) else ("creep", "rat"), "fuckers": ("creeps", "rats"),
    "fuckhead": ("knucklehead",), "fuckheads": ("knuckleheads",), "fuckface": ("fathead",),
    "fuckwit": ("nitwit",), "fuckup": ("foul-up",), "fuckups": ("foul-ups",),
    "clusterfuck": ("train wreck",), "mindfuck": ("mind game",),
    "motherfucker": _MF, "motherfuckers": _MFS, "motherfucker's": ("creep's", "punk's", "rat's"),
    "mofo": _MF, "mofos": _MFS,
    "motherfucking": ("freaking",), "motherfuckin": ("freakin'",), "motherfuck": ("forget",),
    "motherfucka": _MF, "motherfuckas": _MFS, "mothafucka": _MF,
    "mothafuckas": _MFS, "muthafucka": _MF, "muthafuckas": _MFS,
    "mothafucker": _MF, "mothafuckers": _MFS,
    "shit": _shit, "shits": ("hoots",), "shit's": ("stuff's",), "shitty": ("lousy",),
    "shitting": _shitting,
    "shittin": lambda b, a: tuple(w.replace("ing", "in'") for w in _shitting(b, a)),
    "shithead": ("knucklehead",), "shitheads": ("knuckleheads",), "shitless": ("silly",),
    "dipshit": ("dimwit",), "dipshits": ("dimwits",), "shat": ("went",),
    "bullshit": sillyword._bullshit(("baloney",), ("kid",)),
    "bullshitting": ("kidding",), "bullshittin": ("kiddin'",), "bullshitter": ("big talker",),
    "horseshit": ("hogwash",), "chickenshit": ("chicken",), "batshit": sillyword._batshit,
    "apeshit": ("bananas",), "shithole": ("dump",), "shitholes": ("dumps",),
    "shitload": ("boatload",), "shitface": ("fathead",), "shitfaced": ("sloshed",),
    "shite": ("rubbish",),
    "goddamn": ("darn",), "goddamned": ("darned",), "goddam": ("darn",),
    "goddamnit": ("darn it",), "goddammit": ("darn it",), "goddamit": ("darn it",),
    "god": _god, "god's": sillyword.of_the_lord, "gods": ("heavens",),
    "jesus": sillyword._christ(("jeez",)), "christ": sillyword._christ(("cripes",)),
    "jesus's": sillyword.of_the_lord, "christ's": sillyword.of_the_lord,
    "damn": ("darn",), "damned": ("darned",), "damning": ("harmful",),
    "damnedest": ("darnedest",), "damndest": ("darnedest",),
    "damnin": ("darnin'",),
    "dammit": ("darn it",), "damnit": ("darn it",),
    "damns": ("darns",), "hell": _hell, "hells": ("hecks",), "hellhole": ("dump",), "hellholes": ("dumps",),
    "bitch": _bitch, "bitches": _bitches, "bitch's": ("girl's",), "bitching": ("griping",),
    "bitchin": ("gripin'",), "bitchy": ("snippy",), "sonofabitch": ("son of a gun",),
    "bastard": _bastard, "bastards": ("jerks",),
    "ass": _ass, "asses": ("butts",), "asshole": ("jerk", "idiot"), "assholes": ("jerks", "idiots"),
    "dumbass": ("dummy",), "dumb-ass": ("dummy",), "dumbasses": ("dummies",),
    "jackass": ("jerk",), "jackasses": ("jerks",), "smartass": ("smart aleck",),
    "smart-ass": ("smart aleck",), "smartasses": ("smart alecks",), "badass": ("tough guy",),
    "badasses": ("tough guys",), "fatass": ("fatso",), "asswipe": ("airhead",),
    "asswipes": ("airheads",), "asshat": ("airhead",),
    "arse": ("butt",), "arses": ("butts",), "arsehole": ("idiot",), "arseholes": ("idiots",),
    "arsed": ("bothered",),
    "asshats": ("airheads",), "lardass": ("fatso",), "assed": ("baked",),
    "wiseass": ("wise guy",), "wiseasses": ("wise guys",), "hardass": ("hard case",),
    "hardasses": ("hard cases",), "kickass": ("terrific",), "tightass": ("tightwad",),
    "tightasses": ("tightwads",), "asskicker": ("tough guy",), "asskickers": ("tough guys",),
    "asskicking": ("beating",), "asskickin": ("beatin'",), "assface": ("jerk",),
    "half-assed": ("half-baked",), "half-ass": ("half-baked",), "halfassed": ("half-baked",),
    "crap": ("crud",), "crappy": ("crummy",), "crapped": ("messed",), "crapping": ("messing",),
    "crappin": ("messin'",), "crapper": ("john",),
    "piss": ("pee",), "pissed": _pissed, "pisses": ("pees",), "pissing": ("peeing",),
    "pissin": ("peein'",), "pissant": ("pipsqueak",), "pissants": ("pipsqueaks",),
    "pisser": ("bummer",), "pissy": ("cranky",),
    "prick": ("punk",), "pricks": ("punks",),
    "dick": _dick(("jerk",), ("thumb",)), "dicks": _dick(("jerks",), ("thumbs",)),
    "dicked": ("goofed",), "dicking": ("goofing",), "dickin": ("goofin'",),
    "dickhead": ("dimwit",), "dickheads": ("dimwits",), "dickwad": ("dimwit",),
    "dickwads": ("dimwits",), "dickless": ("gutless",), "dickish": ("rude",),
    "cock": _cock, "cocks": _dick(("jerks",), ("thumbs",)), "cocksucker": ("creep",),
    "cocksuckers": ("creeps",), "cocksucking": ("crooked",), "cocksuckin": ("crooked",),
    "tits": sillyword._tits(("shoulders",)), "titties": ("shoulders",), "titty": ("dance",),
    "blowjob": ("kiss",), "blowjobs": ("kisses",), "handjob": ("kiss",), "handjobs": ("kisses",),
    "twat": ("goofball",), "twats": ("goofballs",), "wanker": ("twerp",), "wankers": ("twerps",),
    "wanking": ("slacking",), "wankin": ("slackin'",), "wanked": ("slacked",),
    "pussy": sillyword._pussy(("wimp",)), "pussies": ("wimps",), "cunt": ("creep",),
    "cunts": ("creeps",),
    "whore": ("floozy",), "whores": ("floozies",), "whoring": ("carousing",), "whorin": ("carousin'",),
    "whored": ("caroused",), "whorish": ("trashy",),
    "whorehouse": ("roadhouse",), "whorehouses": ("roadhouses",),
    "slut": ("floozy",), "sluts": ("floozies",), "slutty": ("trashy",),
    "sexy": ("lovely",), "sex": _sex, "sexual": ("romantic",), "sexually": ("romantically",),
    "sexier": ("lovelier",), "sexiest": ("loveliest",),
}
_TICK = {"piss": "tick", "pissed": "ticked", "pisses": "ticks", "pissing": "ticking"}
TABLE = sillyword.Table(dict(everyday.PHRASES_PLAIN, **PHRASES), WORDS, "%s", _TICK, (
    ("fucking", "freaking"), ("fuck", "freak"), ("goddamn", "darn"), ("goddam", "darn"),
    ("bitch", "snake"), ("asshole", "jerk"), ("whore", "floozy"), ("shit", "crud")), None, everyday.PLAIN)

# The same list for G: {what it says at PG: what it says there}.
MILDER = {
    "heck": _heck, "heck's": lambda b, a: "blazes is" if _is(r"\bthe $", b) else "Pete's", "hecks": "blazes", "darn": _darn, "darns": "hoots", "darn it": "doggone it",
    "darned": lambda b, a: "doggoned" if _is(
        r"(?:\b(?:be|is|are|was|were|am)|['\u2019](?:s|re|m)) $", b) and re.match(_NOBODY, a) else _doggone(b, a),
    "darnedest": lambda b, a: "strangest" if _is(r"\bthe $", b) else "level best", "darnin'": "doggone",
    "freaking": _doggone, "freakin'": _doggone, "no freaking kidding": "no doggone kidding", "freaking a": "you bet",
    "gosh": "goodness", "golly": "gum", "jeez": "goodness", "jeez louise": "good grief", "cripes": "goodness",
    "jerk": "clown", "jerks": "clowns", "sucker": "rascal", "suckers": "rascals", "sucker's": "rascal's",
    "punk": "rascal", "punks": "rascals", "punk's": "rascal's", "creep's": "snake's", "brat": "grouch", "brats": "grouches", "creep": "snake", "creeps": "snakes", "idiot": "oaf", "idiots": "oafs",
    "dimwit": "numbskull", "dimwits": "numbskulls", "knucklehead": "blockhead", "knuckleheads": "blockheads",
    "fathead": "blockhead", "dummy": "goof", "dummies": "goofs", "twit": "ninny", "twits": "ninnies",
    "twerp": "pipsqueak", "twerps": "pipsqueaks", "chump": "sap", "chumps": "saps", "wimp": "chicken",
    "wimps": "chickens", "fatso": "slowpoke",
    "fool": lambda b, a: "fella" if _is(r"\b(?:poor|old|lucky) $", b) else "goof", "fools": "goofs",
    "floozy": "troublemaker", "floozies": "troublemakers", "trashy": "tacky", "gay": "different",
    "butt": "behind", "butts": "behinds", "pee": "tinkle", "pees": "tinkles", "peed": "tinkled", "peeing": "tinkling",
    "peein'": "tinklin'", "take a leak": "take a break", "taking a leak": "taking a break", "took a leak": "took a break",
    "mad": lambda b, a: "cross" if _is(r"\ba $", b) else "angry",
    "junk": lambda b, a: "wreck" if re.match(r"\s+of an? ", a, re.I) else "garbage",
    "stuffed": "lost", "stuff yourself": "chase yourself",
    "stuff": lambda b, a: "chase" if re.match(r"\s+\w+sel(?:f|ves)\b", a, re.I) else "stuff",
    "crazy": "wild", "stupid": "silly", "lame": "poor", "weird": "odd", "ugly": "plain", "nasty": "awful",     # "...-ass"
    "fling": "date", "sleep with": "kiss", "slept with": "kissed", "sleeping with": "kissing",
}
MILD = sillyword.Table(dict(everyday.PHRASES_PLAIN, **PHRASES), dict(
    WORDS, bastard=lambda b, a: ("scoundrel",) if _bastard(b, a) == ("jerk",) else _bastard(b, a),
    bastards=("scoundrels",)), "%s", _TICK, (
    ("fucking", "flipping"), ("fuck", "goof"), ("goddamn", "doggone"), ("goddam", "doggone"),
    ("bitch", "snake"), ("asshole", "clown"), ("whore", "troublemaker"), ("shit", "crud")), MILDER, everyday.PLAIN)
