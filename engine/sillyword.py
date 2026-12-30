#!/usr/bin/python3
"""What a muted word becomes: the lists and the code that puts a clean word into its sentence. Here with the switch "Silly
words" on; plainword.py is the same with it off. WHICH word stands for a swear word is in pairs.py: one, for all its forms.

Silly words at G are the user's wish of 2026-12-28. Since 2026-12-29 that is a switch on the film's page, which picking G
turns on and which works at every level (plan.silly); off, a word becomes a plain one (plainword.py), put in by the same code.

THE RULES OF THE LIST
  - One silly word for each swear word, and where it does not fit its sentence none (pairs.py). Slurs, words of the body and
    everyday words have their own, here and in everyday.py.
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
    agree and a kept voice stays right. Where an everyday word has several choices the line picks (seed).

`put` and `slots` are PURE. They are handed the line with each muted word between OPEN and CLOSE,
and touch nothing else: a word this edition keeps (a reverent "God") is never replaced."""
import difflib
import re
import zlib

import everyday
import pairs

OPEN, CLOSE = "\ue000", "\ue001"        # private characters: no film's line has them
# In what `slots` answers: a new word, after as many BEGINs as muted words it stands for.
BEGIN, END = "\ue002", "\ue003"

# The body's part, where the word is not an insult.
_OF_SOMEBODY = re.compile(r"\b(?:my|your|his|her|their|our|each other's|one another's) (?:\w+ )?$", re.I)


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
                       r"|darn|jesus|arsing|blooming|blasted|ruddy|flaming)\s$", re.I)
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
                     r"|vengeful|jealous|angry|cruel|heavenly|help me)\s$"
                     # "my dear sweet ...": a word between them that says what he is like.
                     r"|\b(?:an?|the|no|one|any|every|another|your|our|his|her|their|my|whose)\s(?:(?:dear|old|sweet|great|big|good|kind|real|one|only|own|same|new|[a-z]+(?:ing|ful|less|ous|y))\s){1,2}$", re.I)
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


def _christ(sworn):
    def choose(before, after):
        if re.search(r"\bname(?:['\u2019]s|\s+is|d)\s$", before, re.I) and _CUT_OFF.match(after):
            return ("Jose",)                    # a man of that name
        if re.match(r"\s+freaks?\b", after, re.I):
            return ("Bible",)
        return (in_earnest(before, after),) if in_earnest(before, after) else sworn
    return choose


_TO_DO = re.compile(r"(?:\b(?:to|gonna|gotta|wanna|will|would|could|might|can't|can\u2019t)|['\u2019]ll) $", re.I)
_ENDS = re.compile(r"\s*(?:$|[.!?,;:\u2026\u2014\"\u201d])")


def _god(sworn):
    return lambda before, after: (in_earnest(before, after),) if in_earnest(before, after) else sworn


def words(silly):
    """PURE. One list's words: pairs.py's, and the holy names, which are a swear word only where they are called out."""
    return dict(pairs.words(silly), **{
        "god": _god((pairs.one("god", silly),)), "gods": ("heavens",), "god's": of_the_lord,
        "jesus": _christ((pairs.one("jesus", silly),)), "jesus's": of_the_lord,
        "christ": _christ((pairs.one("christ", silly),)), "christ's": of_the_lord})


def phrases(silly):
    """PURE. What is more than one word and has one pair of its own. At least one word of it must be a muted one."""
    def one(root, ending=""):
        return pairs.one(root, silly, ending)
    both = one("jesus christ")
    more = one("fuck", "ing")
    said = {"jesus christ": _christ((both,)), "jesus h christ": (both,), "jesus fuck": (both,), "jesus christ's": of_the_lord,
            "jesus fucking christ": (both.replace(" ", " %s " % (more.capitalize() if both[0].isupper() else more), 1),),
            "god damn": (one("goddamn"),), "god damn it": (one("goddamn", "it"),),
            "good god": ("good golly" if silly else "good grief",),       # "good goodness" is no English
            "mother fucker": (one("motherfucker"),), "mother fuckers": (one("motherfucker", "s"),),
            "mother fucking": (one("motherfucker", "y"),),
            "son of a bitch": (one("son of a bitch"),), "son of bitch": (one("son of a bitch"),),
            "sons of bitches": (one("son of a bitch").replace("son of a ", "sons of ") + "s",),
            "blow job": (one("blowjob"),), "blow jobs": (one("blowjob", "s"),),
            "hand job": (one("handjob"),), "hand jobs": (one("handjob", "s"),)}
    for word, new in (("christ", one("christ")), ("jesus", one("jesus")), ("jesus christ", one("christ")), ("god", one("god")), ("fuck", one("fuck"))):
        for his in ("'s", ""):
            for sake in ("sake", "sakes"):
                said["for %s%s %s" % (word, his, sake)] = ("for %s %s" % (pairs.shape(new, "'s"), sake),)
        if word != "fuck":
            said["for the love of " + word] = ("for the love of " + new,)
    return said


def roots(silly):
    """PURE. [(root, what it becomes)] for a word nobody listed that has a listed one inside it."""
    return tuple((r, pairs.one(root, silly, ending)) for r, root, ending in (
        ("fucking", "fuck", "ing"), ("fuck", "fuck", ""), ("goddamn", "goddamn", ""), ("goddam", "goddamn", ""), ("bitch", "bitch", ""),
        ("asshole", "asshole", ""), ("whore", "whore", ""), ("shit", "shit", "")))


def off(silly):
    """PURE. The four forms of "... somebody off"."""
    return dict((form, pairs.one("piss", silly, ending)) for form, ending in (("piss", ""), ("pissed", "ed"), ("pisses", "s"), ("pissing", "ing")))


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


def _cursed(before, after):
    """"... off", "... it", "... the lot of you": what is wished on somebody. () where it is a name for him."""
    if re.match(r"\s+off\b", after, re.I):
        return ("buzz",)
    return ("bother",) if not re.search(r"[\w'\u2019]\s*$", before) and re.match(r"\s+(?:it|that|this|you|him|her|them|the|all)\b", after, re.I) else ()


# WHAT VIDANGEL ALONE MUTES. It cuts by time, so any word can be under it, and our own list
# (lexicon.py) knows none of these. The same plain word at every level, unless a list has its own.
OTHERS = {
    "bang": ("kiss",), "banged": ("kissed",), "banging": ("kissing",), "laid": ("a date",),
    "blow": lambda b, a: ("spare",) if re.match(r"\s+me\b", a, re.I) else ("candy",),
    "blows": ("stinks",),
    "hooker": ("party girl",), "hookers": ("party girls",), "prostitute": ("party girl",),
    "prostitutes": ("party girls",), "prostitution": ("shady business",),
    "stripper": ("dancer",), "strippers": ("dancers",), "porn": _porn, "porno": _porn,
    "pornos": ("bad movies",), "pornography": ("bad movies",), "pornographic": ("trashy",),
    "skank": ("floozy",), "skanks": ("floozies",), "tramp": ("flirt",), "tramps": ("flirts",),
    "wank": lambda b, a: ("break",) if re.search(r"\ba $", b, re.I) else ("goof off",),
    "wanks": ("goofs off",),
    "skanky": ("trashy",), "pimp": ("crook",),
    "pimps": ("crooks",), "brothel": ("roadhouse",), "bimbo": ("airhead",), "bimbos": ("airheads",),
    "knockers": ("shoulders",), "hooters": ("shoulders",), "jugs": ("shoulders",),
    "breast": ("shoulder",), "breasts": ("shoulders",), "nipple": ("elbow",), "nipples": ("elbows",),
    "ballsy": ("gutsy",), "nuts": _balls, "nutsack": ("knapsack",),
    "ballsack": ("knapsack",), "testicle": ("knee",), "testicles": ("knees",), "scrotum": ("knee",),
    "penis": ("thumb",), "penises": ("thumbs",), "vagina": ("tummy",), "vaginas": ("tummies",),
    "clit": ("knee",), "genitals": ("knees",), "crotch": ("lap",), "groin": ("hip",),
    "anus": ("backside",), "butthole": ("backside",), "booty": ("behind",), "pecker": ("thumb",), "peckers": ("thumbs",),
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
    "jerkoff": ("jerk",), "jerkoffs": ("jerks",), "jackoff": ("jerk",), "jackoffs": ("jerks",), "schmuck": ("chump",), "schmucks": ("chumps",), "putz": ("goof",),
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
    "bugger": lambda b, a: _cursed(b, a) or ("rascal",),
    "sod": lambda b, a: _cursed(b, a) or ("fella",),
    "tosser": ("twit",), "tossers": ("twits",),
    "arsing": lambda b, a: ("goofing",) if re.match(r"\s+(?:about|around)\b", a, re.I) else ("awful",) if re.search(r"\ban $", b, re.I) else ("blooming",),
    "lord": lambda b, a: ("grief",) if re.search(r"\bgood $", b, re.I) else ("goodness",),
    "lords": ("goodness",), "lordy": ("goodness",),
}
OTHERS["arsin"] = OTHERS["arsing"]


def _nothing(before, after):
    """"It means ... all": nothing at all. "... all of you!" is a curse, and its word stays the word's own."""
    if re.search(r"(?:\b(?:is|was|be|been|there's|it's|that's|means?|meant|know|knows|knew|do|does|did|done|doing|get|gets|got|have|has|had|see|saw|say|says|said|hear|heard|for|with|about|to|worth|earn\w*|make|makes|made"
                 r"|pay|pays|paid|give|gives|gave|left|than|or|absolutely|sweet|find|found|change[sd]?|eat|ate|sell|sold|tell|tells|told|learn\w*|remember\w*|understand\w*) )$", before, re.I):
        return ("nothing at all",)
    return ("nothing at all",) if re.search(r"\w[^.!?]*$", before) and _ENDS.match(after) else ()


# The same of two words.
OTHER_PHRASES = {
    "sod all": _nothing, "bugger all": _nothing, "fuck all": _nothing, "damn all": _nothing,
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
          "an": {"fella": "old fella", "private": "intimate", "backside": "armpit", "crush": "infatuation", "good time": "adventure",
                 "wild party": "evening party"}}


def _fits(new, head):
    """PURE. `new`, or what stands for it behind the "a" or "an" that `head` ends on."""
    m = _ARTICLE.search(head)
    return _AFTER[(m.group(1) + m.group(2)).lower()].get(new, new) if m else new


def _stands(one, before, after):
    """PURE. May the one word of a swear word (pairs.words) be said alone between these, behind the film's own "a" or "an"?"""
    new = one(before, after) if callable(one) else one
    m = _ARTICLE.search(before)
    return bool(new) and (not m or (new[0][:1].lower() in "aeiou") == bool(m.group(2)))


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
SILLY = Table(dict(everyday.PHRASES_SILLY, **phrases(True)), dict(
    words(True), queer=lambda b, a: ("fella",) if PLAIN["queer"](b, a) == "fella" else ("different",)), "%s-pants", off(True), roots(True), {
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
            if not some:
                continue                    # not what is meant here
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

        if not whole and word in pairs.LISTED and not _stands(table.words[word], before, behind):
            at = m.end()                        # its one word does not fit here, and no other is said
            continue

        def known(w, left=before, right=behind):
            got = table.words.get(w)
            got = got.anyway(left, right) if isinstance(got, pairs.Fitting) else got(left, right) if callable(got) else got
            plain = PLAIN.get(w)
            new = pick(w, got, left) if got else plain(left, right) if callable(plain) else plain
            return new and table.mild(new if whole or w in pairs.LISTED else _fits(new, left), left, right)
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
        head, tail = _swap(text, m.start(), m.end(), new if whole or word in pairs.LISTED else _fits(new, before), 1, whole)
        text, at = head + tail, len(head)


def put(text, uses=None, table=None):
    """PURE but for `uses`. slots(whole=True), with nothing to show which words are new."""
    return _PIECE.sub(r"\1", slots(text, uses, table, whole=True))
