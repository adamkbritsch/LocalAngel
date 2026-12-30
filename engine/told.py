"""What VidAngel's own people wrote of a scene, as the line a black screen shows.

WHY (2026-12-29; it was asked for early on, when the black screens first got writing). Every scene VidAngel marks has a sentence a person wrote about it
("A man holds another man under in a lake."), and describe.py's small model, shown four frames of the dark, said
"A person swims out to sea at night." of the same one. So the order is: VidAngel's sentence says
WHAT happens; the model adds what that leaves out (who is there, where it is, how it ends);
and where the two disagree VidAngel is right (describe.notes, `told`).

NEVER RAW. Some of these sentences are explicit and all of them talk about the camera ("is shown
from the waist up as he ..."). `line` says one in the words of the edition's level, by the same
ladder as everything else on a black screen (describe.py): PG-13 as it happened, PG without where
or how badly and without blood, G not the act, the weapon or the death; sex is "have sex", "make
love", "kiss". A sentence that only says what can be SEEN of a body or a dress says nothing the
reason above it has not said, and is not shown. What is left still goes through describe.clean,
the same screen the model's answers go through: nothing here can get past it.

NEVER EARLY. VidAngel's times are the starts of six-second slots, so a tag says between which two
moments something begins and not when. A line comes up once the thing HAS begun, or, where the
black screen ends before that is certain, as late as it can still be read (`events`).

The rules are read off whole films (38 of them), never off a film kept back for the score.
None of their sentences is quoted here or in the tests: the list is theirs and this is public."""

import hashlib
import json
import re

import captions
import describe
import levels
import levelwords
import whodoes

LITERAL, PLAIN, SOFT = describe.LITERAL, describe.PLAIN, describe.SOFT
PREFIX = "v"        # what a line's id begins with; the model's begin with describe.NOTE_PREFIX

# --- one sentence, worded --------------------------------------------------------------------

_TYPOS = ((r"\b[Aa] a\b", "A"), (r"^Man\b", "A man"), (r"^Woman\b", "A woman"), (r"\b([Aa])n occupied\b", r"\1 occupied"),
          (r"\b([Aa]nd? (?:an? )?wom[ae]n) lays?(?= together)", r"\1 lie"), (r"\binjectss\b", "injects"), (r"\bpsitol\b", "pistol"),
          (r"^Bloody sprays\b", "Blood sprays"), (r"\bmachinegun\b", "machine gun"),
          (r"\b(lay)s?(?= (?:on|in|together))", "lies"), (r"\bmen and women lies\b", "men and women lie"),
          (r"\b([Aa]) (man|woman) and (man|woman)\b", r"\1 \2 and a \3"),
          (r"\bpicture of woman\b", "picture of a woman"), (r" until (?:bloody and )?unconscious\b", ""),
          (r"\b(danc\w+(?: together| with (?:each other|an?other \w+|an? \w+))?|yells?|propositions?|teases? \w+) sexually\b", r"\1"),
          (r"\bsexually (propositions?)\b", r"\1"),
          (r"^Aman\b", "A man"), (r"^A (?=(?:makes|gives|shoots|hits|stabs|kicks)\b)", "Someone "),
          (r"\b([Aa])(?= (?:accident|arrow|animal|explosion|injured|unconscious|old|elderly|officer)\b)", r"\1n"),
          (r"\b([Tt]wo|[Tt]hree|[Ss]everal) (?:dressed )?(wom|m)an\b", r"\1 \2en"), (r"^Also, (\w)", lambda m: m.group(1).upper()),
          (r"\b(?:nude|naked|topless) (?=(?:man|woman|men|women)'s\b)", ""),
          (r"\bMultiple\b", "Several"), (r"\bmultiple\b", "several"), (r"\bcloseup\b", "close-up"))

_SEEN = (r"(?:(?:is|are|can be|could be) (?:(?:briefly|partially|clearly|only|also) )?"
         r"(?:seen|shown|visible|focused on|heard|viewed)(?: up close| briefly)?)")
# How much of somebody the camera has: never news to a viewer who sees nothing.
_FRAMED = re.compile(
    r",? (?:from (?:the )?(?:waist|chest|shoulders?|neck|knees|behind)(?: (?:up|down))?(?=[ .,]|$)"
    r"|from (?:the |his |her |their )?(?:\w+ )?(?:waist|chest|shoulders?|neck|knees?|stomach|torso|hips?|navel|thighs?|back) (?:up|down)(?:wards?)?"
    r"(?: and (?:from )?(?:the |his |her )?\w+ (?:up|down))?(?=[ .,]|$)"
    r"|up close|in the background|off[- ]screen|on[- ]screen|in the distance|at a distance"
    r"|from a distance)", re.I)
_PARTS = (r"(?:breasts?|chests?|cleavage|midriffs?|buttocks|behinds?|bottoms?|butts?|genitals?|"
          r"genital areas?|genitalia|crotch(?:es)?|groins?|thighs?|legs|backs?|torsos?|stomachs?|"
          r"nipples?|curvatures?|bodies|pubic hair|skin)")
_CLOTHES = (r"(?:underwear(?: bottoms)?|lingerie|bikinis?(?: tops?)?|bras?(?: and panties)?|panties|"
            r"boxers|briefs|thongs?|swimsuits?|swimwear(?: and bikinis)?|bathing suits?|towels?|"
            r"t-shirts?(?: and underwear(?: bottoms)?)?|slips?|leotards?|robes?|"
            r"(?:low cut |see-through |tight |short )?(?:shirts?|skirts?|dress(?:es)?|clothing)|"
            r"tight fitting clothing|very little clothing|clothes)")
_CLOTHES_AND = _CLOTHES + (r"(?:,? and (?:\w+ ){0,2}?(?:shorts|pants|jeans|skirts?|stockings|tights|leggings|heels|boots|shoes|socks|hats?|caps?|jackets?|shirts?|tops?|"
                           r"vests?|gloves|jewelry|dress(?:es)?|robes?|aprons?|ties?|thongs?|panties)\b)*")
_NUDE = r"(?:nude|naked|topless|shirtless|pantless|undressed|unclothed|bottomless|bare-chested)"
_BARE = re.compile(r"\b(?:(?:fully|partially|completely|half|mostly)[- ])?%s (?=[a-z])" % _NUDE, re.I)
_WHO = (r"(?:[Aa]n?|[Oo]ne|[Tt]wo|[Tt]hree|[Ff]our|[Ff]ive|[Ss]everal|[Mm]any|[Ss]ome|[Tt]he|"
        r"[Aa]nother|[Aa] group of|[Aa] crowd of|[Cc]rowds of)")
_FOLK = "(?:%s)" % "|".join(sorted(whodoes.FOLK - {"someone", "somebody"}, key=len, reverse=True))
_ONES = re.compile(r"\b((?:%s )?(?:other )?)(?:\w+[- ])??(%s)\b" % (_WHO, _FOLK), re.I)
_COUPLE = re.compile(r"\b(?:an? )?(?:\w+ )?(man and (?:an? )?(?:\w+ )?woman|woman and (?:an? )?(?:\w+ )?man)\b", re.I)
_BOTH_KINDS = re.compile(r"\b(?:several |multiple )?(?:\w+ )?(?:men and women|women and men)\b", re.I)

_DRUG = (r"(?:cocaine|heroin|marijuana|weed|cannabis|crack|meth|opium|ecstasy|quaaludes?|lsd|pills|"
         r"drugs|(?:illegal|illicit|hard|recreational) drugs|an? (?:illegal |illicit )?drug|a crack pipe|a joint|a (?:marijuana cigarette|quaalude)|marijuana smoke)")
_TAKES = (r"(?:inhal|snort|smok|inject|ingest|consum|tak|us|do|swallow|exhal)")


_are = whodoes.are


# A slip of the pen must not go round a rule: asked before any of them, at every level (_written).
_SLIPS = ((re.compile(r"\b(he|she)'s (?=(?:being )?(?:burned|burnt|shot|stabbed|beaten|hit|thrown|dragged|choked|strangled|attacked|killed|cut|tied)\b)", re.I), r"\1 is "),
          (re.compile(r"\bmar[ia](?:jiu|jau|hu|ju)a?n+a\b", re.I), "marijuana"),
          (re.compile(r"\b(?:theatrical|stage|prop|movie|artificial|costume) blood\b", re.I), "fake blood"),
          (re.compile(r"\b((?:covered|smeared|soaked|splattered) (?:in|with) blood) and (?:broken |shattered )?(?:glass|mud|dirt|sweat|dust|soot|ash|paint)\b", re.I), r"\1"),
          (re.compile(r"^(?:Gun ?shots?|Gun ?fire) (?:is|are) (?:seen|heard) (?:as|while) they are\b", re.I), "They are"),
          (re.compile(r"\b(?!(?:had|that|no|very|so|half|her)\b)(\w+) \1\b(?!-)", re.I), r"\1"), (re.compile(r"\ban a and an? ", re.I), "a "),
          (re.compile(r"\b(danc(?:es?|ing))(?: \w+ly)? and danc(?:es?|ing) (?=with\b)", re.I), r"\1 "))
# Blood in somebody's nose, on whatever is put there.
_IN_THE_NOSE = re.compile(r"\b(?:bloody|bloodied) (?:tissues?|cotton|napkins?|gauze|cloth) (?:\w+ ){0,5}?(?:in|into|inside|up|out of|from|on|to|against) (his|her|(an?|another) (?:\w+ )??\w+(?='s))(?:'s)? nose\b", re.I)
_CARCASS = re.compile(r"\b(?:the )?(?:bloody )?carcass(?:es)? of (?:the |an? )?((?:\w+ )??\w+)\b|\b(?:an? |several |the |many |some |two )?(?:bloody |dead )?(\w+) carcass(es)?\b", re.I)


def _nose_and_carcass(s):
    """PURE. A cloth in somebody's nose is a nosebleed, and a carcass that nobody eats is a dead animal."""
    m = _IN_THE_NOSE.search(s)
    if m and len(whodoes.named(whodoes.words(s))) == 1:
        who = m.group(1) if m.group(2) else whodoes.named(whodoes.words(s))[0]["who"]
        return "%s has a nosebleed" % (who[:1].upper() + who[1:]) if _are(who) == "is" else s
    m = _CARCASS.search(s)
    beast = m and (m.group(1) or m.group(2) or "").lower().split(" ")[-1]
    if not m or re.search(r"\b(?:eat\w*|feed\w*|feast\w*|chew\w*|devour\w*|bit(?:es?|ing))\b", s, re.I) or beast not in whodoes.BEASTS:
        return s
    many = m.group(3) or beast.endswith("s") or "carcasses" in m.group(0).lower()
    dead = "several dead %s" % (beast if beast.endswith("s") or beast in ("deer", "sheep", "fish", "cattle") else beast + "s") if many else "a dead " + beast
    if [n for n in whodoes.named(whodoes.words(_CARCASS.sub("it", s))) if n["kind"] not in whodoes.BEASTS] and not re.search(r"\bskin(?:s|ned|ning)?\b", s, re.I):
        return s[:m.start()] + dead + s[m.end():] if m.start() else s
    return "%s %s seen" % (dead[:1].upper() + dead[1:], "are" if many else "is")
_TRAIL = re.compile(r",? leaving (?:behind )?an? (?:\w+ )?(?:trail|streak|smear|path) of blood\b", re.I)
_TITLE = re.compile(r"\b(St|Mr|Mrs|Ms|Dr|Jr|Sr|Lt|Sgt|Capt)\. (?=[A-Z])")
_LIMBS = frozenset("finger fingers toe toes hand hands foot feet arm arms leg legs limb limbs ear ears torso body bodies head heads".split())
_CUT_OFF = frozenset("severed decapitated detached dismembered".split())
_NOBODYS = frozenset("robot robots robotic android androids doll dolls mannequin mannequins dummy dummies toy toys puppet puppets prosthetic "
                     "plastic rubber wooden fake".split())
_CARERS = frozenset("surgeon surgeons doctor doctors nurse nurses medic medics paramedic paramedics dentist veterinarian butcher butchers".split())
_WORK_THINGS = frozenset("hand hands glove gloves apron aprons gown gowns clothes instrument instruments tool tools uniform scrubs coat".split())


def _dances_with(m):
    ahead = m.group(0).split(" on", 1)[0].lower()
    return "%s with%s" % ("dances" if ahead.endswith("grinds") else "dance", m.group(1))


def _nobodys(s):
    """PURE. A machine's arm and a doll's head are nobody's ("" then), and somebody's leg in a machine is said without it."""
    ws = whodoes.words(s)
    for i, x in enumerate(ws):
        if x.w in _CUT_OFF and any(y.w in _NOBODYS for y in ws[i + 1:i + 3]):
            return ""
    seen = [x.w for x in ws]
    if "chipper" in seen and any(x.w in _LIMBS and (ws[i - 1].w in ("human", "severed") or ws[i - 1].own) for i, x in enumerate(ws) if i and i < seen.index("chipper")):
        return "Someone is badly hurt"
    k = 1 if seen[:1] and seen[0] in ("a", "an", "several", "two", "three", "many", "some") else 0
    how = []
    while k < len(ws) and seen[k] in _CUT_OFF | {"bloody", "human"}:
        how.append(seen[k])
        k += 1
    if len(how) > 1 and set(how) & (_CUT_OFF | {"human"}) and k < len(ws) and seen[k] in _LIMBS - {"head", "heads", "body", "bodies"}:
        return "Someone is badly hurt"
    return s


def _verb(who, one, many):
    return many if _are(who) == "are" else one


def _person(text):
    """PURE. The first one a sentence is about ("a man" of "Blood is on a man's chin"), as it
    would open a sentence; "Someone" when it names nobody."""
    if _COUPLE.search(text):
        return "A man and a woman"
    if _BOTH_KINDS.search(text):
        return "Several men and women"
    found = whodoes.named(whodoes.words(text))
    if not found:
        return "Someone"
    return next((n for n in found if n["kind"] not in ("body", "bodies", "character", "characters")), found[0])["who"]


def _by(grade, literal, plain, soft):
    return literal if grade == LITERAL else plain if grade == PLAIN else soft


_WHERE = re.compile(r"\b((?:on|in|at|inside|near) (?:the |an? )(?:ground|floor|street|bed|hospital(?: bed)?|"
                    r"bathtub|car|road|room|hallway|river|water|office|club|bar|house))\b", re.I)


def _dead(s, g):
    """PURE. A line about somebody dead, or None when that is not all it says."""
    if not re.search(r"\b(?:dead|unconscious|passed out)\b", s, re.I):
        return None
    s = re.sub(r"\b(unconscious \w+)(?: %s)? from being \w+\b.*$" % _SEEN, r"\1", s, flags=re.I)
    if re.search(r"\b(?:shoots?|hits?|stabs?|kicks?|punch\w*|pierc\w*|knocks|rendering|dies|handle|grab|carry|"
                 r"drag|hold|holds|holding|held|hangs|gas)\b", s if g != SOFT else re.sub(r"\bpierc\w*", "", s, flags=re.I), re.I):
        return None
    seen = re.search(r"^(?:\w+ )?photos? (?:of|shows?) (?:bloody )?((?:an? )?dead (?:teenage )?\w+)", s, re.I)
    if seen:
        return "" if g == SOFT else "Photos of %s are shown" % seen.group(1).lower()
    # The dead one, not the first one named: "Flies sit on a dead guard", "dead cows and a farmer".
    if whodoes.not_done(whodoes.words(s)):
        return None
    of = whodoes.lying(s)
    if of is None:
        return None if "unconscious" in s.lower() else ""
    who = of[0]
    at = _WHERE.search(s)
    out = of[1] == "unconscious"
    how = "unconscious" if out else _by(g, "dead", "dead", "still")
    return "%s %s %s%s" % (who, _verb(who, "lies", "lie"), how, " " + at.group(1) if at else "")


_STAINED = (r"(?:shoes?|boots?|gloves?|aprons?|dress(?:es)?|pants|coats?|jackets?|shirts?|clothes|clothing|uniforms?|suits?|cars?|vehicles?|walls?|lockers?|floors?|"
            r"towels?|interior|seats?|gauze|doors?|windows?|sheets?)")


# A thing with blood on it, that nobody wears.
_BLOODY_THING = re.compile(
    r"\b(?:bloody|bloodied|blood-?stained|blood-covered) (?=(?:\w+ )?(?:kni(?:fe|ves)|swords?|axe?s?|blades?|rags?|scalpels?|saws?|objects?|weapons?|hammers?|machetes?|"
    r"daggers?|tools?|instruments?|towels?|cloths?|handkerchiefs?|tissues?|razors?|needles?|scissors|bats?|clubs?|stakes?|rocks?|ropes?|chains?|"
    r"claws?|hooks?|spears?|arrows?|bullets?|bags?)\b)", re.I)
_STANDS_IN = re.compile(r"\b(?:protrud\w*|stick(?:s|ing)? out|stuck|lodged|embedded|impal\w*|sticks? (?:in|into)|removed? from|pull(?:s|ed) (?:\w+ ){1,4}(?:out of|from))\b", re.I)
_OWN_BLOOD = re.compile(r"\b(?:blood|bloody|bloodied|bleed\w*|wound\w*|gash\w*|injur\w+|shrapnel)\b", re.I)


def _whose(who, be="is"):
    """PURE. "his", "her", "its" or "their" of whoever is named; nobody knows of a nurse or a person which."""
    last = whodoes.low(who).split()[-1:] or [""]
    if be == "are":
        return "their"
    if last[0] in ("man", "boy", "father", "son", "king"):
        return "his"
    return "her" if last[0] in ("woman", "girl", "mother", "daughter", "queen") else "its" if last[0] in whodoes.BEASTS else "their"


def _blood(s, g):
    """PURE. A line about blood that names no blow, or None. PG-13 says it; below that somebody
    who bleeds is hurt, and a thing with blood on it is stained: whose blood it is a sentence
    seldom says, and a man who has come through a fight is not the one who was hurt."""
    if not re.search(r"\b(?:blood\w*|bleed\w*|wound\w*|gash\w*|injur\w+|shrapnel)\b", s, re.I):
        return None
    ws = whodoes.words(s)
    if any(x.w in ("carcass", "carcasses") for x in ws):
        return ""                       # somebody's dinner
    if _BLOODY_THING.search(s) and not _OWN_BLOOD.search(_BLOODY_THING.sub("", s)) and not _STANDS_IN.search(s):
        return None                     # "grabs a bloody knife" has no wound
    carer = next((i for i, x in enumerate(ws) if x.w in _CARERS), None)
    if g != LITERAL and carer is not None and len(whodoes.named(ws)) < 2 and any(x.w in _WORK_THINGS for x in ws[carer:]) and (
            ws[carer].own or any(x.w in ("has", "have", "with") for x in ws[carer:carer + 2])):
        return ""
    if re.search(r"\b(?:is|are|been) %s\b" % describe._HURT_DONE, s, re.I) \
            or re.search(r"\b(?:surgery|staples|pours|hospital|treat|cleans|wipes|pulls|sword|dies|crash|"
                         r"gauze|holds|shoots?|stabs|punches|hits|kicks|slashes)\b", s, re.I):
        return None
    if re.search(r"\b(?:giv(?:es|ing|en)|gave) birth\b|\bchildbirth\b", s, re.I):
        # Not hurt: she has had a baby.
        whose = [n["who"] for n in whodoes.named(whodoes.words(s)) if re.search(r"wom[ae]n|girl|mother", n["who"], re.I)]
        return "%s %s had a baby" % (whose[0], _verb(whose[0], "has", "have")) if whose else ""
    cut = re.match(r"^(.*?)\bblood from a (?:cut|wound|gash) on (?:his|her|their)\b", s, re.I)
    if cut and _ONES.search(cut.group(1)):
        return "%s %s hurt" % (_person(cut.group(1)), _are(_person(cut.group(1))))
    who = whodoes.bleeders(s)
    if who == "Someone" and re.match(r"(?:his|her) ", s, re.I):
        who = "A man" if s[:3].lower() == "his" else "A woman"
    if who is None or whodoes.on_a_thing(s) and not re.search(r"\b%s\b" % _STAINED, s, re.I):
        return None
    of = re.match(r"^(?:a small amount of )?blood\b(?:(?! an? ).)*\b(?:on|under|across) (his|her) (?:face|forehead|chest|head|neck)\b", s, re.I)
    if who == "Someone" and of:
        who = "A man" if of.group(1).lower() == "his" else "A woman"
    be = _are(who)
    own = re.search(r"\b(?:wound\w*|injur\w+|bleed\w*|shrapnel|coughs|from (?:his|her|an?|the) |"
                    r"(?:nose|mouth|head|forehead)\b|runs?\b|out of)", s, re.I)
    thing = re.search(r"\b(%s)\b" % _STAINED, s, re.I)
    if g != LITERAL:
        if thing and not own:
            t = thing.group(1).lower()
            if re.search(r"cars?|vehicles?|interior|seats?", t):
                return "The inside of a car is stained" if "interior" in s.lower() else "A car is stained"
            if re.search(r"shoe|boot|glove|apron|dress|pants|coat|jackets?|shirts?|cloth|uniform|suits?", t) and len(whodoes.named(whodoes.words(s))) < 2 and who != "Someone":
                return "%s %s stained clothes" % (who, _verb(who, "wears", "wear"))
            return "" if who == "Someone" else None
        if who == "Someone":
            return None
        if own:
            return "%s %s hurt" % (who, be)
        # Blood on a face or a hand is told as somebody hurt, like blood that runs down it (decided 2026-12-29). Not where
        # the sentence says who does what to whom, and where it is another's blood it is the other who is hurt.
        does = whodoes.hurt(s) or ""
        if whodoes.fight(s) or re.search(r"\bhurts? (?!and\b|but\b|himself|herself|themselves)\w", does) and not re.search(r"\b(?:is|are) hurt\b", does):
            return None
        if re.search(r"\b(?:spits?|spitting|smears?|smearing|throws?|squirts?|wipes?) (?:\w+ )?blood (?:on|onto|at|in|into|over)\b", s, re.I) and len(whodoes.named(whodoes.words(s))) > 1:
            return ""
        its = re.search(r"\b(?:an?|another|the) ((?:teenage )?\w+)'s blood\b(?!-)", s, re.I)
        if its:
            return "%s %s is hurt" % ("An" if its.group(1)[0].lower() in "aeiou" else "A", its.group(1).lower())
        both = re.search(r"\b(several|two|three|some|many) men and women\b|\bmen and women\b", s, re.I)
        if both and who.split()[-1] in ("men", "women"):
            who, be = "%s men and women" % (both.group(1) or "Several").capitalize(), "are"
        return "%s %s hurt" % (who, be)
    if who == "Someone" and (own or not thing):
        return ""
    if thing:
        t = thing.group(1).lower()
        if re.search(r"cars?|vehicles?|interior|seats?", t):
            return "A car has blood all over it"
        if re.search(r"shoe|boot|glove|apron|dress|pants|coat|jackets?|shirts?|cloth|uniform|suits?", t) and len(whodoes.named(whodoes.words(s))) < 2 and who != "Someone":
            return "%s %s blood on %s clothes" % (who, _verb(who, "has", "have"),
                                                 _whose(who, be))
        many = t in ("shoes", "boots", "gloves", "pants", "clothes", "clothing", "gauze", "sheets")
        return "Blood is on %s" % t if many else "A %s has blood on it" % (t[:-1] if t.endswith("s") and not t.endswith("ss") else t)
    if who == "Someone":
        return None
    their = _whose(who, be)
    if re.search(r"\b(?:wound\w*|wounded|injur\w+|shrapnel)\b", s, re.I) and "body" not in s:
        return "%s %s wounded" % (who, be)
    part = re.search(r"\b(face|nose|mouth|head|forehead|hand|arm)s?\b", s, re.I)
    if be == "are" and len(set(re.findall(r"\b(face|nose|mouth|head|hand|arm|leg|back|neck|chest|shoulder|foot|feet|stomach|hair)s?\b", s.lower()))) > 1 and (
            len(re.findall(r"'s?\s", s)) > 1 or re.search(r"\band (?:an?|another) (?:\w+ )?\w+'s ", s)):
        part = None                     # one on the hand, the other on the face
    if part and part.group(1).lower() in ("nose", "mouth") or re.search(r"\bbleed", s, re.I):
        return "%s %s bleeding" % (who, be)
    if part:
        p = part.group(1).lower()
        many = be == "are" or p + "s" in s.lower().split()
        return "%s %s blood on %s %s" % (who, _verb(who, "has", "have"), their, p + "s" if many else p)
    return "%s %s blood on %s" % (who, _verb(who, "has", "have"),
                                  {"his": "him", "her": "her", "their": "them", "its": "it"}[their])


_DRUG_NAMES = ("cocaine", "heroin", "marijuana", "opium", "ecstasy", "quaalude", "lsd", "molly", "meth", "drugs", "needle",
               "syringe")


def _drugs(s, g):
    """PURE. A line about a drug taken, or None. At G a line names no drug (describe.G_WORDS): what
    it did to somebody is all that is said."""
    low = s.lower()
    # Nobody has one in the chest, the heart or the neck but by another's hand: they are being saved.
    put = re.search(r"\b(?:protrud\w+ from|stick\w* out of|(?:stuck|lodged) in) (an?(?:other)? (?:\w+ )??\w+)'s (?:chest|heart|neck)\b", s, re.I)
    if put and ("needle" in low or "syringe" in low):
        whom = re.sub("^another ", "a ", put.group(1), flags=re.I)
        whom = whom[:1].upper() + whom[1:]
        return "%s has a syringe in %s chest" % (whom, _whose(whom)) if g == LITERAL else "%s is given %s" % (whom, "a shot" if g == PLAIN else "medicine")
    who = _person(s)
    ns = whodoes.named(whodoes.words(s))
    both = whodoes.together(whodoes.words(s), ns, ns[0]["start"], True) if ns and _person(s) == ns[0]["who"] else None
    who = both[0] if both else who
    drug = [w for w in _DRUG_NAMES if any(x.w.startswith(w) for x in whodoes.words(s))]
    drug = drug or (["drugs"] if re.search(r"\b(?:illegal|illicit|hard|recreational) drugs?\b", low) else [])
    if "unknowingly" in low and not drug[:1] == ["cocaine"]:
        return None                     # that somebody was given it is what happens
    sings = re.match(r"^(.+?) (sings?|raps?|singing)(?: an? (?:\w+ )?(?:song|tune|rap))? about\b", s, re.I) if drug else None
    if sings and _person(sings.group(1)) != "Someone":
        return "%s %s%s" % (_person(sings.group(1)), _verb(_person(sings.group(1)), "sings", "sing"),
                            "" if g == SOFT else " about " + (drug[0] if g == LITERAL and drug[0] in _DRUG_NAMES[:3] else "drugs"))
    # Only spoken or joked about: nobody does it here.
    other = None if drug else re.search(r"\b(crack|weed|a drug|a joint)\b", low)
    if other and whodoes.talks(s):
        return "" if g == SOFT else "%s %s about %s" % (whodoes.talks(s), _verb(whodoes.talks(s), "talks", "talk"), "crack" if g == LITERAL and other.group(1) == "crack" else "drugs")
    said = whodoes.talks(s) if drug else None
    if said is not None:
        return "" if g == SOFT or not said else "%s %s about %s" % (
            said, _verb(said, "talks", "talk"), drug[0] if g == LITERAL and drug[0] in _DRUG_NAMES[:3] else "drugs")
    if drug and who == "Someone":
        return ""
    if drug and re.search(r"\b(?:wip|brush|clean|wash|rub|dust)(?:e?s|ing)\b.*\b(?:from|off)\b", low):
        # Off somebody's nose: it is they who have taken it.
        whose = next((n["who"] for n in whodoes.named(whodoes.words(s)) if n["own"]), None) or (
            who if re.search(r"\b(?:his|her|their) (?:\w+ )?(?:nose|nostrils?|lips?|face|mouth)\b", low) else None)
        if g == SOFT or not whose or not re.search(r"\b(?:nose|nostrils?|lips?|face|mouth)\b", low):
            return ""
        return "%s %s taken %s" % (whose, _verb(whose, "has", "have"), drug[0] if g == LITERAL and drug and drug[0] in _DRUG_NAMES[:3] else "drugs")
    given = re.search(r"\b(?:inserts?|pushes|puts|places|presses|sticks|injects|plunges) (?:an? |the )?(?:\w+ )?(?:syringe|needle) (?:in|into|through) (an?(?:other)? (?:\w+ )??\w+)"
                      r"'s (?:\w+ )?(?:arm|chest|neck|leg|thigh|shoulder|back|vein|heart|skin|hip)\b", s, re.I)
    if given and g == LITERAL:
        return None                     # not into his own
    if given and not any(w in low for w in _DRUG_NAMES[:9]):
        whom = re.sub("^another ", "a ", given.group(1), flags=re.I)
        return "%s is given %s" % (whom[:1].upper() + whom[1:], "a shot" if g == PLAIN else "medicine")
    if ("needle" in low or "syringe" in low) and len(whodoes.named(whodoes.words(s))) > 1 and "protrud" not in low:
        return None if g != SOFT else ""
    if ("needle" in low or "syringe" in low) and "protrud" not in low and (" out of " in low or " removes " in low or " from " in low):
        return "" if g != LITERAL else None
    if "overdos" in low:
        return "%s %s" % (who, _by(g, "overdoses on heroin" if "heroin" in low else "overdoses",
                                   "overdoses on drugs", "gets very sick"))
    if re.search(r"\b(?:syringe|needle)\b(?!-)", low):
        if re.search(r"\bprotrud", low):
            part = re.search(r"'s (?:\w+ )?(arm|leg|neck|thigh|foot|hand|back|shoulder)\b", low)
            part = part.group(1) if part else "chest"
            return _by(g, "%s has a syringe in %s %s" % (who, _whose(who), part),
                       "%s has a needle in %s %s" % (who, _whose(who), part),
                       "%s needs help" % who)
        what = "draws blood into a syringe" if "draws blood" in low else "puts a needle into his arm" \
            if "woman" not in low else "puts a needle into her arm"
        return "" if g == SOFT else "%s %s" % (_person(s.replace("syringe", "").replace("needle", "")),
                                                _by(g, what, "uses a needle", ""))
    m = re.search(r"\b(%s(?:es|e|s|ing)?) (?:several )?(%s)\b" % (_TAKES, _DRUG), s, re.I)
    if not m and not re.search(r"\bcocaine\b", low):
        return None
    if g == SOFT:
        return ""
    if g == PLAIN:
        return "%s %s drugs" % (who, _verb(who, "takes", "take"))
    if not m or "nostril" in low:
        return "%s %s cocaine" % (who, _verb(who, "takes", "take"))
    what = m.group(2)
    if "marijuana" in what.lower():
        return "%s %s marijuana" % (who, _verb(who, "smokes", "smoke"))
    root = m.group(1).lower()
    does = {"inhal": "inhale", "snort": "snort", "smok": "smoke", "inject": "inject", "swallow": "swallow"}
    base = next((v for k, v in does.items() if root.startswith(k)), "take")
    return "%s %s %s" % (who, _verb(who, base + "s", base), what[0].lower() + what[1:]
                         if not what.lower().startswith("quaal") else what)


_SEX = re.compile(
    r"\b(?:(?:have|has|having) (?:sexual intercourse|sexual relations|group sex|sex)|oral sex|sexual acts?|"
    r"manually stimulat\w+|pleasures? each other|intercourse|stimulates|during sex|"
    r"engag\w+ in (?:various |a )?sexual \w+|sexual activit\w+)\b", re.I)
_SAYS = (r"(?:talks?|tells?|orders?|begs?|discuss|discusses|sings?|says?|said|asks?|refers?|jokes?|comments?|mentions?|remarks?|exchanges?|"
         r"makes? (?:a |several |numerous |crude )*(?:\w+ )?(?:comments?|remarks?|jokes?|references?))")


# Said for what it is at PG-13, "assaults" at PG and "hurts" at G, like the word itself.
_FORCED = r"\b(?:sexually )(assault(?:s|ed|ing)?|abus(?:es?|ed|ing)|attack(?:s|ed|ing)?|molest(?:s|ed|ing)?|violat(?:es?|ed|ing))\b"


def _sex(s, g):
    """PURE. A line about sex, by the ladder: have sex, make love, kiss. None when it is not one."""
    if g != LITERAL and re.search(_FORCED, s, re.I) and not re.search(r"\b%s\b" % _SAYS, s, re.I):
        s = re.sub(_FORCED, lambda m: _by(g, "", "assault", "hurt") + {"ed": "ed" if g == PLAIN else "", "es": "s", "s": "s", "ing": "ing"}.get(
            (re.search(r"(ed|es|s|ing)$", m.group(1).lower()) or [None, ""])[1], ""), s, flags=re.I)
        return plainly(s)
    low = s.lower()
    if re.search(r"\b(?:rap(?:e|es|ed|ing)|against (?:her|his) will)\b", low):
        if "against" in low and re.search(r"\b(?:describes?|describing|talks?|says?|tells?|recalls?|remembers?)\b", low[:low.index("against")]):
            who = _person(s)
            return "%s %s%s" % (who, _verb(who, "talks", "talk"), _by(g, " about an assault", " about an assault", ""))
        if "against" in low:
            two = [_person(x.group(0)) for x in _ONES.finditer(s)][:2]
            if len(two) == 2:
                by, whom = two
            else:
                # Whose will it is says who it is done to; the other is whatever the sentence opens on.
                whom = "A man" if re.search(r"\bagainst his\b", low) else "A woman"
                opens = re.match(r"^((?:an?|the|one) \w+)\b", s, re.I)
                by = opens.group(1) if opens and not _ONES.search(opens.group(1)) else "A man"
            whom = whom[0].lower() + whom[1:]
            if whom.split()[-1] == by.split()[-1] and whom.startswith("a "):
                whom = "another " + whom[2:]
            theirs = "them" if _are(whom) == "are" else "her" if "wom" in whom or "girl" in whom else "him"
            return "%s %s %s%s" % (
                by, _by(g, _verb(by, "forces himself" if "wom" not in by.lower() else "forces herself",
                                 "force themselves") + " on", _verb(by, "grabs", "grab"),
                        _verb(by, "bothers", "bother")),
                whom, _by(g, "", " against %s will" % {"him": "his", "her": "her", "them": "their"}[theirs], ""))
        s = re.sub(r" and masturbates\b", "", s)
        s = re.sub(r"^(.*?) %s as they " % _SEEN, r"\1 ", s)
        for a, b in (("rapes", ("rapes", "assaults", "hurts")), ("rape", ("rape", "assault", "hurt")),
                     ("raped", ("raped", "assaulted", "hurt")),
                     ("raping", ("raping", "assaulting", "hurting"))):
            s = re.sub(r"\b%s\b" % a, _by(g, *b), s)
        return plainly(s)
    if re.search(r"\b(?:gestur\w+|mim\w+|motions?)\b", low) and \
            re.search(r"\b(?:sex\w*|masturbat\w+|genital\w*|suggestive|lewd|crude|vulgar)\b", low):
        who = _person(s)
        return "%s %s a rude gesture" % (who, _verb(who, "makes", "make"))
    hand = re.search(r"\b((?:another|an?) \w+)'s hand\b.*\bpleasur\w+ (?:him|her|it)self\b", low)
    if hand:
        return _by(g, "%s does something rude with %s's hand" % (_person(s), hand.group(1)), "", "")
    if re.search(r"\b(?:masturbat\w+|pleasur\w+ (?:him|her|it)self|rubs her(?! (?:hand|arm|back|face|hair|shoulder|feet|foot|leg|belly|neck)\b)|touches (?:him|her)self)\b", low) \
            and "then has sex" not in low:
        return "" if re.search(r"\b(?:while|as|front|another)\b", low) else "%s is alone" % _person(s)
    if re.search(r"\bkiss(?:es)?\b.* and talks? about\b", low):
        return plainly(re.sub(r" and talks? about .*", "", s))
    if re.search(r"\b(?:imitat\w+|simulat\w+|pretend\w*|acts? out)\b", low) and re.search(r"\b(?:sex\w*|masturbat\w+)\b", low):
        who = _person(s)
        return "%s %s a rude gesture" % (who, _verb(who, "makes", "make"))
    talk = re.search(r"\b%s\b" % _SAYS, low)
    if talk and re.search(r"\b(?:sex\w*|(?:mak(?:e|es|ing)|made) love|love-?making|lovers?|to love (?:her|him|them)|condoms?|prostitut\w+|strippers?|breasts?|genital\w*)\b", low) \
            and "after sex" not in low:
        before = s[:talk.start()]
        who = _person(before[max(before.rfind(" as ") + 1, 0):])
        if re.search(r"\b(?:assault\w*|rap(?:e|es|ed|ing))\b", low):
            return "%s %s%s" % (who, _verb(who, "talks", "talk"), _by(g, " about an assault", " about an assault", ""))
        return "%s %s" % (who, _by(
            g, _verb(who, "talks", "talk") + (" about prostitutes" if "prostitut" in low else " about sex"),
            _verb(who, "talks", "talk") + " about private things", _verb(who, "talks", "talk")))
    if re.search(r"\b(?:after sex|after having sex)\b", low):
        who = _person(s)
        if _are(who) == "is":
            who = "A man and a woman" if re.search(r"\bman\b", low) and re.search(r"\bwoman\b", low) else "Two people"
        return "%s %s" % (who, _by(g, "lie in bed together", "lie in bed together", "are together"))
    if re.search(r"\bkiss\w*\b", low) and re.search(
            r"\bundress\w*\b|\b(?:takes?|taking|removes?|removing) off (?:their|each other's) cloth|\bremov\w+ (?:their|each other's) cloth", low):
        both = re.search(r"\bman\b.*\bwoman\b|\bwoman\b.*\bman\b", low)
        who = "A man and a woman" if both else _person(s) if _are(_person(s)) == "are" else "Two people"
        return "%s kiss" % who
    act = _SEX.search(s)
    if not act:
        if g != LITERAL and " on top of " in low and re.search(r"\bman\b.*\bwoman\b|\bwoman\b.*\bman\b", low) and re.search(
                r"\bbed\b|\blies\b|\blying\b|\bstraddl", low):
            return "A man and a woman %s" % _by(g, "", "lie in bed together", "are together")
        if g != LITERAL and " on top of " in low and re.search(r"\bbed\b", low):
            return "Two people %s" % _by(g, "", "lie in bed together", "are together")
        return None
    if re.search(r"\banimals?\b", low):
        return ""
    if re.search(r"\bacts? out\b|\bpretend\w*|\bsimulat", low):
        return "%s %s a rude gesture" % (_person(s), _verb(_person(s), "makes", "make"))
    if re.search(r"\btries to\b", low):
        return _by(g, "A man tries to have sex with a woman", "A man makes advances on a woman",
                   "A man tries to kiss a woman")
    both = re.search(r"\bman\b.*\bwoman\b|\bwoman\b.*\bman\b", low)
    who = "Two men and a woman" if "two men and a woman" in low else \
        "Several men and women" if _BOTH_KINDS.search(s) else \
        "Several men and women" if re.search(r"^\W*(?:several )?(?:men|women) (?:have|having) \w+ with (?:several )?(?:men|women)\b", low) else \
        _person(s[:act.start()]) if _are(_person(s[:act.start()])) == "are" else \
        "A man and a woman" if both or re.search(r"\b(?:on|with) (?:her|him)\b", low) else _person(s)
    if _are(who) == "is":
        who = "Two people"
    both = whodoes.together(whodoes.words(s), whodoes.named(whodoes.words(s)), 0, True)
    if both and " and " in both[0]:
        who = both[0]
    return "%s %s" % (who, _by(g, "have sex", "make love", "kiss"))


_LIMB = r"(?:faces?|arms?|legs?|hands?|foot|feet|fingers?|thumbs?|ears?|nose|limbs?|toes?|scalp|tongue)"
_OFF = r"(?:off|open|in (?:two\b(?!-)|half)|apart|to pieces)"
_KILLED = re.compile(
    r"\b(?:heads?|skulls?|throats?|stomachs?|bod(?:y|ies)|torsos?)\b(?: \w+){0,4}? %s\b(?! of| the)|"
    r"\b(?:in|into) (?:half\b|two(?=$| by | with ))|\b(?:decapitat\w*|behead\w*|headless|disembowel\w*|brains?)\b|"
    r"\b(?:pieces|parts) of (?:his|her|their|the|an?|\w+) (?:bod\w+|\w+'s body)|\bbody parts\b|\bsplatters? into\b|"
    r"\b(?:blown|blows|blow|torn|tears|cut|cuts|ripped|rips|hacked) (?:\w+ ){0,3}?(?:to|into) pieces\b" % _OFF, re.I)
_MAIMED = re.compile(
    r"\b%s\b(?: \w+){0,4}? %s\b(?! of| the)|\b(?:sever(?:s|ed|ing)|amputat\w*|dismember\w*|mutilat\w*|scalp(?:s|ed)|"
    r"castrat\w*|gouge\w*|goug\w+|carv\w+|frayed|skin|bones?|flesh|intestines?|entrails)\b|\bcuts? (?!(?:[\w']+ ){0,3}(?:blouse|shirt|dress|top|bra|jacket|coat|sleeve|clothes|clothing|pants|gown|package|bag|box|envelope)\b)(?:[\w']+ ){1,4}open\b|"
    r"\b(?:cuts?|chops?|slices?|saws?|bites?|rips?|tears?|shoots?|blows?) off\b|\beyes? (?:\w+ ){0,3}out\b" % (_LIMB, _OFF), re.I)
_NOT_MAIMED = re.compile(r"\b(?:robot\w*|takes? off|masks?|tricks?|toys?|dolls?|dummy|puppets?|shackles|clothes|shirt|glasses|helmet|bullets?|arrows?|glass|surg\w+|"
                         r"doctors?|lets? go|falls? off|see-?saws?|pulls? an? \w+ out)\b", re.I)
_MEANS = re.compile(r"\b((?:with|by) (?:an? |the )?(?:\w+ )?(?:machine gun fire|gun ?fire|swords?|axe?s?|kni(?:fe|ves)|machetes?|bayonets?|guns?|"
                    r"explosions?|grenades?|bombs?|chainsaws?|cars?|trains?|trucks?|chariots?|shotguns?|"
                    r"cannons?|rockets?))\b(?! gun)", re.I)


# "Open" of these is nobody cut open: "slaps him with an open hand", "a large open wound".
_OPEN_THINGS = frozenset("hand hands palm palms mouth mouths eye eyes fire door doors window windows wound wounds sore sores".split())
_DOCTORS_WORK = frozenset("jar model scan surgery surgeon medical procedure procedures".split())


def _apart(pattern, s):
    """PURE. `pattern` found in a sentence, but not over an "and" ("hits a man in the face and throws a man off a
    roof" takes nobody's face off), and not of an open hand."""
    m = pattern.search(s)
    while m:
        found = m.group(0).lower()
        after = [x.w for x in whodoes.words(s[m.end():])][:1]
        if found.endswith((" off", " open")) and " and " in found:
            m = pattern.search(s, m.start() + found.index(" and ") + 4)
        elif found.endswith(" open") and after and after[0] in _OPEN_THINGS:
            m = pattern.search(s, m.end())
        else:
            return m
    return None


def _self(who):
    kind = who.split()[-1]
    return "themselves" if _are(who) == "are" else "herself" if kind in ("woman", "girl") else "itself" if kind in whodoes.BEASTS else "himself"


def _maimed(s, g):
    """PURE. A line about somebody taken apart, or None: who was killed or badly hurt, by whom and
    with what. HOW is graphic at every level ("plain and literal but never graphic")."""
    said = set(x.w for x in whodoes.words(s))
    if said & {"brain", "brains"} and said & _DOCTORS_WORK:
        return ""                                        # nobody's, or a doctor's work
    for seen in ("is shown ", "is seen ", "are shown ", "are seen "):
        for does in ("biting", "cutting"):
            s = s.replace(seen + does, "%s %s" % (seen.split()[0], does))
    s = re.sub(r"^Blood \w+ as an? ", "A ", s)
    dead, maimed = _apart(_KILLED, s), _apart(_MAIMED, s)
    if dead and re.match(r"brains?\b", dead.group(0), re.I) and re.search(r"\bbrains?\b.*\b(?:on|onto|over)\b", s, re.I) \
            and not re.search(r"\b(?:shoots?|shot|heads?)\b", s, re.I):
        return "Someone has been killed"                 # not the one it is on
    names = whodoes.named(whodoes.words(s))
    if names and names[0]["start"] == 0 and "dead" in names[0]["how"] and (dead or maimed):
        who, at = (whodoes.lying(s) or (names[0]["who"],))[0], _WHERE.search(s)
        return "%s %s %s%s" % (who, _verb(who, "lies", "lie"), _by(g, "dead", "dead", "still"), " " + at.group(1) if at else "")
    if not dead and whodoes.only_bones(s):
        return None
    if (dead or maimed) and whodoes.dead_already(s):
        return None
    if "headless" in said:
        if any(w.startswith(("danc", "rid", "walk", "run", "fight", "chas", "talk")) for w in said):
            return None                                  # a ghost, or a costume
        if len(names) > 1:
            return "Someone has been killed"             # and not by whoever carries him
    fate = whodoes.death(s) if said & {"explodes", "explode", "disintegrates", "disintegrate"} else None
    if fate and not fate[0] and (dead or maimed):
        return _end_of(fate, g, s)
    if (dead or maimed) and whodoes.not_done(whodoes.words(s)):
        return whodoes.threat(s) or ""
    if "bounces off" in s or not (dead or maimed) or _NOT_MAIMED.search(s) or re.search(r"\bshatter", s, re.I):
        return None
    if re.search(r"\bdead\b", s, re.I) and not re.search(r"\b(?:cuts?|chops?|saws?|shoots?)\b", s, re.I):
        return None                                      # `_dead` says it
    if dead and re.search(r"\b%s(?: \w+){0,4}? (?:in|into) (?:half|two)\b" % _LIMB, s, re.I):
        dead = None
    dead = dead or re.search(r"\bkilled\b", s, re.I)
    if dead and "brain" in s.lower() and re.search(r"\bremov|\boperat|\bsurg", s, re.I):
        dead = None
    found = list(_ONES.finditer(s))
    if not found:
        return None
    if len(found) > 1 and not whodoes.cuts_somebody(s):
        return "Someone has been killed" if dead else "Someone is %s" % _by(g, "badly hurt", "badly hurt", "hurt")
    lead = re.match(r"^%s (?!is\b(?! (?:cutting|tearing|ripping|sawing|chopping|biting|eating|severing|slicing|pulling|hacking)\b)|are\b|has\b|have\b|gets?\b|can\b)\w+" % re.escape(found[0].group(0)), s)
    first, others = _person(found[0].group(0)), [x for x in found[1:]]
    by = whom = None
    if lead and others:
        by, whom = first, _person(others[0].group(0))
    elif lead:
        by = first
    else:
        whom = first
        actor = next((x for x in others if re.search(r"\b(?:by|as|while) $", s[:x.start()])), None)
        if actor:
            by = _person(actor.group(0))
    if by and whom and by == "Someone":
        by = None
    means = _MEANS.search(s)
    means = " " + means.group(1) if means and g != SOFT and not _ONES.search(means.group(1)) else ""
    if by and whom:
        does = _by(g, *((("kills", "kills", "hurts") if dead else ("badly hurts", "badly hurts", "hurts"))
                        if _are(by) == "is" else
                        (("kill", "kill", "hurt") if dead else ("badly hurt", "badly hurt", "hurt"))))
        return "%s %s %s%s" % (by, does, whodoes.another(by, whom), means)
    who = whom or by
    return "%s %s %s%s" % (who, _are(who), _by(g, *(("killed", "killed", "hurt") if dead else
                                                    ("badly hurt", "badly hurt", "hurt"))), means)


def _sick(s, g):
    """PURE. The body's own business: somebody is sick, or uses the toilet."""
    low = s.lower()
    if not re.search(r"\b(?:vomit\w*|defecat\w*|urinat\w*|pass(?:es)? gas|gags?|enema|feces|diarrhea)\b", low) \
            or "ball gag" in low or re.search(r"\ba gag\b", low):
        return None
    if re.search(r"\b(?:enema|feces)\b", low):
        return ""
    if re.search(r"\b(?:mimics?|imitates?|pretends?|motions?|fake)\b", low):
        return ""
    who = _person(s)
    if re.search(r"\b(?:talks?|says?|mentions?|refers?|jokes?|describes?|asks?|tells?|sings?|references?|discuss(?:es)?|comments?|euphemism)\b", low):
        # Of somebody else: "A cook talks about a goat being sick" is no talk of his own stomach.
        return "" if len(whodoes.named(whodoes.words(s))) > 1 else "%s %s about being sick" % (who, _verb(who, "talks", "talk"))
    if "passes gas" in low or "pass gas" in low:
        return "" if g == SOFT else "%s %s gas" % (who, _verb(who, "passes", "pass"))
    # "A nurse helps a man urinate": it is the one who does it.
    ws = whodoes.words(s)
    k = next((i for i, x in enumerate(ws) if x.w.startswith(("vomit", "defecat", "urinat", "gag"))), None)
    who = k and whodoes.who_does(s, k) or who
    who = "Several people" if who.count(" and ") > 2 else who
    if "vomit" in low or "gag" in low or "sink" in low:
        return "%s %s sick%s" % (who, _verb(who, "gets", "get"), " in a sink" if "sink" in low
                                 and "vomit" not in low else "")
    return "%s %s the toilet" % (who, _verb(who, "uses", "use"))


def _rules(rows):
    return tuple((re.compile(row[0], re.I),) + tuple(row[1:]) for row in rows)


_RUDE = (r"\b(?:gives?|makes?|shows?|holds? up|is making|performs?|uses?|gestures? with|grabs|adjusts|scrapes)\b.*\b"
         r"(?:middle fingers?(?: gesture)?|rude hand gesture|sexual gesture|genitals through his pants|"
         r"zipper of his pants|under his chin|represent masturbation)\b(?: (?:to|at|towards?) (.*))?")

# SAID ANOTHER WAY AT EVERY LEVEL, before anything else: what is told is the same.
_FIRST = _rules((
    # Only played, or put right again: nobody is dead.
    (r"^.*\b(?:pretend(?:s|ing)?|plays?|playing) (?:to be |being )?dead\b.*$",
     lambda m: "%s %s to be dead" % (_person(m.group(0)), _verb(_person(m.group(0)), "pretends", "pretend"))),
    (r"^.*\bmagic(?:ian's)? (?:tricks?|shows?|acts?)\b.*$",
     lambda m: "%s %s a magic trick" % (_person(m.group(0)), _verb(_person(m.group(0)), "does", "do")) if m.group(0).startswith(_person(m.group(0))) else ""),
    (r"^.*\b(?:remov\w+|(?:takes?|pulls?|taking|pulling) off|detach\w*) (?:his|her|its|their) (?:own )?(?:heads?|arms?|legs?|hands?|eyes?)\b.*\bback\b.*$", ""),
    (r"\b(?:rips?|pulls?|tears?) off (another \w+|an? \w+)'s (mask|hat|helmet|wig|glasses|hood)\b", r"takes off \1's \2"),
    (r"\bperforms (?:brain surgery|a procedure|a medical procedure) on\b", "operates on"),
    (r"\bperform (?:brain surgery|medical procedures) on (?:the brains of )?", "operate on "),
    (r"\b(?:performs surgery|operates) on (another \w+|an? (?:\w+ )?\w+)'s brain\b", r"operates on \1"),
    # An operation somebody talks about is an operation, whatever it is done to.
    (r"^(?=.*\b(?:surger\w+|operations?|implants?|augmentation|reassignment|transplants?)\b).*?\b(?:sings?|talks?|speaks?|discuss(?:es)?|mentions?|"
     r"describes?|asks?|tells?|jokes?|refers?|comments?|singing|talking)\b.*$",
     lambda m: "%s %s about an operation" % (_person(m.group(0)), _verb(_person(m.group(0)), "talks", "talk")) if _person(m.group(0)) != "Someone" else ""),
    # How much of a face is gone is said at no level.
    (r"^(?:about |almost |nearly )?(?:half|part|some|most|one side|the side|a (?:piece|part|chunk|portion)) of (another \w+|an? (?:\w+ )?\w+)'s (?:%s|head|body)\b.*\b(?:gone|missing|blown (?:off|away)|torn (?:off|away)|ripped off)\b.*$" % _LIMB,
     lambda m: "%s is badly hurt" % (m.group(1)[:1].upper() + m.group(1)[1:])),
    (r"^(an?other \w+|an? (?:\w+ )?\w+)'s (?:internal )?(?:organs|insides|innards) (?:fall|spill|come|are|hang)\b.*$",
     lambda m: "%s is badly hurt" % (m.group(1)[:1].upper() + m.group(1)[1:])),
    # What somebody is hit with is a thing.
    (r"\b(hits?|strikes?|beats?|slaps?|smacks?|clubs?|hitting|beating|striking) (.+?) with (?:the|an?|another)(?: \w+'s)? (?:severed|decapitated) \w+\b", r"\1 \2"),
    # A bitten lip is nobody hurt.
    (r"^.*\b(?:her|his) (?:form|outline)\b.*$", ""),
    (r"^.*\bsigns?\b.*\b(?:nude|exotic|topless) dancers?\b.*$", ""),
    (r"^.*\bmilks (?:her|him|a (?:wo)?man)\b.*$", ""),
    (r"^.*\b(?:bites?|biting) (?:his|her|their|its) (?:own |lower |bottom )?(?:lips?|fingertips?|fingernails?|nails?|tongue)\b.*$", ""),
    (r"^(?:An? )?(?:animated )?(?:wom[ae]n|animals?|creatures?) (?:on|in) a video game .*$", ""),
    # Not a scene but a picture of somebody on a wall.
    (r"^.*\b(?:statues?|posters?|billboard|photos?(?! (?:of|shows?) (?:bloody )?(?:an? )?dead)|pictures? of|drawings?|sculptures?|"
     r"(?<!is )paintings?|silhouettes?|mannequins?|magazine covers?|on the cover|neon sign can)\b.*$", ""),
    (r"^(?:Several |Two )?(?:nude )?(?:women|men) %s (?:in (?:a )?magazines?|on (?:tv|television|a computer(?: screen)?))$" % _SEEN, ""),
    (r"^An? (?:injured|bloody|bruised) (?:nose|mouth|face|hand|arm|leg)\b.*$", ""),
    (r"^An? close-up of .*? %s as (?:an?|another) (\w+) " % _SEEN, r"A \1 "),
    (r"^(.*?) %s who (has|have|is|are) " % _SEEN, r"\1 \2 "),
    (r"^(An? \w+)'s (?:severed |decapitated )?head (?:%s|is) (?:in|on) (?:a|the) (?:\w+ )?(?:bag|freezer|box|fridge|refrigerator|spike|pole)\b.*$" % _SEEN,
     r"\1 lies dead"),
    # Whoever carries it is not the one who was hurt.
    (r"^.*?\b(?:carr\w+|h[eo]ld\w*|throw\w*|lift\w*|picks? up|puts?|kick\w*)\b.*\b(?:severed|decapitated|cut off) (heads?|\w+)\b.*$",
     lambda m: ("" if " its " in m.group(0) else "%s %s been killed" % (lambda who: (who, _verb(who, "has", "have")))(
         whodoes.beheaded(m.group(0)) or "Someone")) if m.group(1).startswith("head") else "Someone is badly hurt"),
    (r"\band exposes (?:him|her|the|them)\b.*$", ""),
    (r"\bbegins? to kiss and make out(?: on \w+ \w+)?\b", "kiss"),
    (r"\b(?:performs?|does) an? (?:pelvic exam|pelvic procedure|ultrasound|pelvic exam and ultrasound)\b(?: and ultrasound)? on\b"
     r"|\bchecks the dilation of\b", "examines"),
    (r"\bis seen between a woman's legs while she is in labor\b", "helps a woman in labor"),
    (r"\b(?:perform lap dances and )?grinds? on\b(.*?)(?: while dancing)?$", _dances_with),
    (r"\bshimm\w+ (?:his|her|their) chests? while (?:he|she|they) dances?\b", "dance"),
    (r"\b(?:wom[ae]n )?adult entertainers\b", "dancers"), (r"^((?:Several|Two|Three) \w+) dances\b", r"\1 dance"),
    (r"\bperforms surgery on it$", "performs surgery on another man"), (r"\b(?:a )?date[- ]rape drugs?\b", "a dangerous drug"),
    (r"^(?:The )?bodies of (?:hanged |dead |burned )?(?:men|women|people|children)\b.*$", "Several people lie dead"),
    (r"^(.*?) compares (another \w+|an? \w+) to .*\bvulgar\b.*$", r"\1 insults \2"),
    (r"\bmakes an? (?:crude|vulgar|lewd|sexual) (?:joke|comment|remark)\b.*$", "makes a crude joke"),
    (r"\blicks the face of a non-responsive (?:fe)?male\b", "bothers an unconscious woman"),
    (r"\b(lies|lie|(?:is|are) lying)( [\w ]+)? in a (?:pool|puddle) of (?:\w+ )?blood\b.*$",
     lambda m: "%s%s badly hurt" % (m.group(1), m.group(2) or "")),
    (r"\blying in a (?:pool|puddle) of (?:\w+ )?blood\b.*$", "lying badly hurt"),
    (r"^An? close-up of (an? \w+)'s face covered in blood(?: is shown)?$", r"\1's face is covered in blood"),
    (r"^(An? \w+)'s beaten face is \w+ and he coughs up blood$", r"\1 has been beaten and coughs up blood"),
    (r"^(An? \w+)'s beaten face is \w+$", r"\1 has been beaten"),
    (r"^Blood runs down (an? \w+)'s face as (?:he|she) (.*)$", r"\1 \2"),
    (r"^Blood\b.*\bas (an? \w+) (dies|is shot)\b.*$", r"\1 \2"),
    (r"^(An? \w+)'s forehead bleeds from a car crash$", r"\1 is hurt in a car crash"),
    # Somebody's part, where it is somebody who does the thing: "A nurse's hand can be seen as she
    # drops a coin into it", "A dancer's knees are seen as he sits on a bench".
    (r"^(An? \w+)'s (\w+) %s as (he|she) (.*) into it$" % _SEEN,
     lambda m: "%s %s into %s %s" % (m.group(1), m.group(4), "his" if m.group(3) == "he" else "her",
                                     m.group(2))),
    (r"^(An? \w+)'s [\w ]+? %s,? as (?:he|she) " % _SEEN, r"\1 "),
    (r"^An? \w+'s (?:open )?wound is seen as (an? \w+) ", r"\1 "),
    (r"^A syringe %s as (an? \w+) draws blood into it$" % _SEEN, r"\1 draws blood into a syringe"),
    (r"'s (?:dead )?body\b", ""),
    # A gag and a costume, by what they are and no more.
    (r"^(.*?) %s with ball gags in their mouths$" % _SEEN, r"\1 are gagged"),
    (r"^(.*?) (?:wearing a|is seen in a) bdsm (?:outfit|suit)\b.*$", r"\1 wears a leather costume"),
    (r"^(.*?)restrained (man|woman) is (?:shown|seen|visible)$", r"\1\2 is tied up"),
    (r"^(.*?)restrained (men|women) are (?:shown|seen|visible)$", r"\1\2 are tied up"),
    (_RUDE, lambda m: "makes a rude gesture" + (" at " + m.group(1) if m.group(1) else "")),
    (r"\bcrudely gestures\b", "makes a rude gesture"),
    (r"\b(makes a rude gesture)(?! at\b).*$", r"\1"),
    (r"^((?:Two|Three|Several|Many|A man and a woman|A group of) ?\w*) makes\b", r"\1 make"),
    (r"\bin his behind\b|\bin the (?:genitals|groin)\b", ""),
    (r"\bwith the butt of a gun\b", "with a gun"),
    (r"\bspreads her legs\b.*", "teases a man"),
    (r"\bwiggles his hips\b|\bshakes her chest while dancing\b", "dances"),
    (r"\bmen put money into her bra\b", "men give her money"),
    (r"\bdances (?:suggestively|seductively)\b", "dances"),
    (r"\bfemale strippers\b|\bstrippers\b", "Dancers"),
    (r" with (?:his|her|their) knees up to (?:his|her|their) chests?\b", ""),
    (r"\bknees (him|her|another man|a man)(?: in the \w+)?\b", r"kicks \1"),
    # What goes on, not what is left on the floor.
    (r"^An? (?:trail|pool|puddle) of blood (?:is|can be) (?:seen|visible|shown)(?: (?:on|across|along) the (?:ground|floor|street))? as (?=(?:an?|two|three|several) )", ""),
    # A death, in other words.
    (r"\b(is|are|gets|get) finished off(?: with (?:a|one|another|the final|a final|a last) (?:shot|gunshot|bullet))\b", r"\1 shot and killed"),
    (r"\b(is|are|gets|get) finished off\b", r"\1 killed"),
    (r"\btakes (?:his|her|its|their) (?:last|final) breath\b", "dies"), (r"\btake their (?:last|final) breaths?\b", "die"),
    # Who is hurt, where the sentence only shows them.
    (r"^((?:an?|the|two|three|several|some|many) (?:\w+ )??\w+),? impaled (with|on|by|through) (.+?),? (is|are) (?:seen|shown|visible)$", r"\1 \4 impaled \2 \3"),
    # VidAngel's catch-all words.
    (r"\boccupied (vehicle|building)\b", r"\1 with people in it"),
    (r"^An object crushes (an? \w+)$", r"\1 is crushed"),
    (r"\b(into|against) an object\b", r"\1 something"),
    (r"\ban? (?:thrown )?object\b", "something"),
    (r"\ba concrete post\b", "a post"),
    (r"^(?:something|an object) explodes$", "An explosion occurs"),
    (r"^Blood is (?:seen )?on (.*?) as they ", lambda m: m.group(1)[:1].upper() + m.group(1)[1:] + " "),
    (r"^An? mixed-gender (.*?) wearing only underwear ", r"A \1 "),
    (r"^Flashback of (an? \w+) being (.*)$", r"\1 is \2 in a flashback"),
    (r"\b(yells|shouts|screams|says) the word \w+\b", r"\1"), (r" and the word \w+ is mentioned\b.*$", ""),
    (r"^.*\bblood is on .* as (an? \w+) cleans it off$", r"\1 cleans blood off"),
    (r"(?:,| and)? ?(?:binds (?:her|him),? )?(?:and )?(?:unclothes|undresses|strips) (?:her|him),? (?=and )", " "),
    (r"\bmakes a sexual threat to(?:wards?)?\b|\bsexually threatens\b", "threatens"),
    (r"^(An?) \w+'s [\w ]+? %s,? as (?:an?|another) (\w+) (.*?) (him|her)\b(.*)$" % _SEEN,
     lambda m: "%s %s %s %s%s" % (m.group(1), m.group(2), m.group(3),
                                  "another man" if m.group(4) == "him" and m.group(2) == "man" else
                                  "a man" if m.group(4) == "him" else
                                  "another woman" if m.group(2) == "woman" else "a woman", m.group(5))),
    (r"\bstomps on his foot\b", "stomps on him"),
    (r"\b(is|are) shot down\b", r"\1 shot"),
    (r"\brams another man's vehicle\b", "drives into another man's car"),
    (r"\bGunfire is heard\b.*|^An? gunshot is heard\b.*", "Shots are fired nearby"),
    # A wound, by what it does to somebody.
    (r"\bin a (?:pool|puddle) of blood\b", ""),
    (r"\bin a bathtub of blood(?: from an apparent suicide)?\b", "in a bathtub"),
    (r"\b(?:gets|is) impaled by a rocket\b", "is hit by a rocket"),
    (r"\bis blown to pieces\b", "is killed by an explosion"),
    (r"^(.*?) with (?:his|their) legs missing is shown$", r"\1 is badly wounded"),
    (r"^(An? \w+) is missing his lower torso$|^(An? \w+)'s hand is seen with a finger missing$",
     lambda m: (m.group(1) or m.group(2)) + " is badly wounded"),
    (r"^A severed \w+\b.*", "Someone is badly hurt"),
    (r"^A knife protrudes from (an? \w+)'s (\w+)$", r"\1 has a knife in his \2"),
    (r"^Blood squirts out of a wound on (an? \w+)'s leg\b.*", r"\1 is badly wounded"),
    (r"\band blood spatter (?:is shown|can be seen)\b.*", ""),
    (r"^A (?:pool|puddle) of blood\b.* around a dead man$", "A man lies dead"),
    (r"^A (?:stream|trail) of blood\b.*|^Blood is shown$|^.*\bgauze\b.*$", ""),
    (r"^Two men (?:hold|pull|put) a (?:plastic )?bag over another man's head$", "Two men suffocate another man with a bag"),
    (r"^(An? \w+) is (?:seen )?lying on the floor choking$", r"\1 chokes on the floor"),
))

_PARTS_HIT = (r"(?:heads?|body|bodies|faces?|chests?|necks?|throats?|stomachs?|guts?|backs?|legs?|arms?|eyes?|mouths?|"
              r"chins?|hips?|torsos?|abdomens?|thighs?|shoulders?|sides?|hands?|foot|feet|knees?|nose|"
              r"jaw|ribs|temple|forehead|groin|behind|bottom|thumb|ears?)")
_THE = r"(?:the |his |her |their |an? )?"
# Where on the body, however many places VidAngel names: "in the foot, chest, and face".
_AT = re.compile(r"(?:,| and)? (?:in|on|through|into|against|onto) %s(?:(?:back|side|top) of %s)?%s"
                 r"(?:(?:, and |, | and )(?:in |on )?%s%s)*\b" % (_THE, _THE, _PARTS_HIT, _THE, _PARTS_HIT),
                 re.I)
_BLOW = re.compile(r"\b(?:elbows?|flips?|slams?|steps?|shoot|shove|punch|stab|kick|hit|beat|strangle)\b", re.I)
_SOMEONE = (r"(?:him|her|them|(?:an?|another|one|two|three|several|other|the)(?: \w+)?? "
            r"(?:man|men|woman|women|animal|child|boy|girl))")


# "A cook tells a guard to commit suicide": it is the guard who is to.
_WANTS_IT = re.compile(r"\b(encourag|tell|order|ask|urg|convinc|persuad|want|command|pressur|instruct|forc|influenc|compel|mak)(?:e?s|ing|ed|e)? (an?other \w+|an? (?:teenage |old |young )?\w+|two \w+|several \w+|him|her|them) (?:to )?commit suicide\b", re.I)


_A_HAND = re.compile(r"\b(?:hands?|fingers?|arms?|reach\w*|looks?|looking|peeks?|peeking|peers?|peering|camera|phone)\b", re.I)
_UP_A_SKIRT = re.compile(r"\b(?:up|under|underneath|beneath|inside|down) (her|another \w+'s|an? (?:\w+ )??\w+'s|the \w+'s|their) (?:\w+ )?(?:skirt|dress)(?:s|es)?\b", re.I)
_AT_HIMSELF = re.compile(r"\b(?:grabs|rubs|touches|scratches|adjusts|holds|points (?:at|to)|gestures (?:at|to|towards?)) (his|her) (?:own )?$", re.I)


# Plain words, that _held_back looks for.
_NOT_NAMED = ("private areas", "private area", "private parts", "private part", "private regions", "private region")
_ALONE_IN = ("private rooms", "private room", "private booths", "private booth", "private areas", "private area")
_A_DANCE = ("a private dance", "private dances")


def _held_back(s, g):
    """PURE. More of a dance than these levels tell, and a hand where it does not belong: said another way below PG-13, or
    not at all ("")."""
    low = s.lower()
    if "fake blood" in low or "exotic massage" in low or re.search(r"\b(?:cuts?|slices?|slits?) (?:[\w']+ ){0,3}(?:blouse|shirt|dress|top|bra|clothes|clothing|gown) open\b", low):
        return ""
    at = next((low.index(w) for w in _NOT_NAMED if w in low), None)
    if at is not None:
        m = _AT_HIMSELF.search(s[:at])
        whose = _person(s[:m.start()]).split()[-1] if m else ""
        # At his own trousers it is a gesture; at somebody else's it is not told.
        own = m and whose in (("man", "boy") if m.group(1).lower() == "his" else ("woman", "girl"))
        return "%smakes a rude gesture" % s[:m.start()] if own else ""
    at = next((low.index(w) for w in _A_DANCE if w in low), None)
    for gives, dance in ((" gives ", "dances"), (" give ", "dance")):
        if at is not None and gives in s[:at]:
            who, whom = s[:at].strip().split(gives, 1)
            return "%s %s%s" % (who, dance, " for " + whom if g == PLAIN else "")
    if at is not None:                  # "performs a private dance for ..."
        does = re.match(r"^((?:an?|the|two|three|several) (?:\w+ )?\w+) (performs?|does|do) $", s[:at], re.I)
        whom = re.search(r"^dances? (?:for|to|with) ((?:an?|the|two|three|several|another) (?:\w+ )?(?:m[ae]n|wom[ae]n|people|person|crowd))\b", s[s.lower().index("dance", at):], re.I)
        return "" if not does else "%s dance%s%s" % (does.group(1), "" if does.group(2) in ("perform", "do") else "s", " for " + whom.group(1) if whom and g == PLAIN else "")
    if "danc" in low:
        for w in _ALONE_IN:
            for lead in (" in a ", " in the ", " in "):
                if lead + w in low:
                    s = s[:low.index(lead + w)]
                    return re.sub(r"\b(dances?|dancing) (?:for|with) (?:\w+ )?\w+$", r"\1", s) if g == SOFT else s
    hand = _A_HAND.search(s)
    up = _UP_A_SKIRT.search(s, hand.end()) if hand else None
    if not up:
        return s
    who = whodoes.named(whodoes.words(s))
    if up.group(1).lower() in ("her", "their") and who and who[0]["start"] == 0 and not who[0]["own"] and re.search(r"wom[ae]n|girl", who[0]["who"]):
        return s                        # her own dress, and what she has under it
    return "A woman pushes a man's hand away" if "push" in low and " away" in low and any(n["kind"] == "man" for n in who) else ""


def _wants_it(m):
    whom = m.group(2)
    own = {"him": "himself", "her": "herself", "them": "themselves"}.get(whom.lower()) or _self(whom)
    return "%s %s to hurt %s" % ("forces" if m.group(1).lower() in ("forc", "compel", "mak") else "tells", whom, own)


def _him(m, does):
    return "%s %s" % (does, "him" if m.group(1).lower().startswith("his") else "another man")


# SAID LESS OF BELOW PG-13, beyond what describe.plainer and soften do: (pattern, at PG, at G).
_LOWER = _rules((
    (r"\b(?:bloody|bloodied|bleeding),? (?:and )?(?=(?:injured|burned|burnt|wounded|beaten|bruised|infected|mangled|battered|unconscious|dead|hurt)\b)", "", ""),
    (r"\b(injured|burned|burnt|wounded|beaten|bruised|battered),? and (?:bloody|bloodied|bleeding)\b", r"\1", r"\1"),
    (r"\bfrench[- ]kiss", "kiss", "kiss"), (r"\b(danc(?:es?|ing)) exotically\b", r"\1", r"\1"),
    (_WANTS_IT.pattern, _wants_it, _wants_it),
    (r"\bpistol[- ]?whips? (an?other \w+|an? (?:teenage |old |young )?\w+|two \w+|several \w+|him|her|them)(?:'s \w+)?", r"hits \1 with a gun", r"hurts \1"),
    (r"\b(is|are|gets?|being) pistol[- ]?whipped\b", r"\1 hit with a gun", r"\1 hurt"),
    # "Picks a guard up by his throat" is no kindness.
    (r"\b(?:picks|lifts|grabs|holds|drags|pulls|hoists|pins|raises|grasps|grips|clutches|seizes|yanks|hauls) (an?other \w+|an? (?:teenage |old |young )?\w+|two \w+|several \w+|him|her|them)(?: up| down)? by (?:his|her|their|the) (?:neck|throat|hair)\b",
     lambda m: m.group(0), lambda m: m.group(0) if m.group(1).split()[-1] in whodoes.CREATURES_OF_NATURE else "hurts " + m.group(1)),
    (r"\b(?:wood ?)?chippers?\b", "machine", "machine"),
    (r"\b(wash|rins|wip|clean|scrub)(es|s|ing)? (?:the |some )?blood (?:off|from) (?:of )?((?:his|her|their|its) (?:hands?|face|arms?))\b", r"\1\2 \3", r"\1\2 \3"),
    # Down from a rope is no blow.
    (r"\bcut(s|ting)? (another \w+|an? \w+|him|her|them|\w+ \w+) down(?: from .*)?$",
     lambda m: m.group(0), lambda m: "help%s %s down" % ((m.group(1) or "").replace("t", ""), m.group(2))),
    (r"\bperform(s|ing)? (?:emergency )?surgery\b(?: (?:to remove \w+ from|on) (an?|another) man's (?:arm|leg))?",
     lambda m: "operat%s on %s man" % ({"s": "es", "ing": "ing"}.get(m.group(1), "e"), m.group(2) or "another"),
     lambda m: "help%s a hurt man" % (m.group(1) or "")),
    (r"\bstaples his own abdominal wound closed\b|\bpours hydrogen peroxide on his (?:bleeding )?"
     r"abdominal wound\b|\bpulls a knife from his abdomen\b", "treats his own wound", "takes care of himself"),
    (r"\bholds? (?:his|her) hands over a bleeding abdominal wound\b|\bbleeds and holds pressure to a wound\b",
     "is hurt and holds his side", "is hurt"),
    (r"\bdislocates her own thumb\b", "hurts her own hand", "hurts her own hand"),
    (r"\bsuffocates? (another man) with a bag\b", r"attack \1", r"hurt \1"),
    (r"\bto death\b", "", ""),
    (r"\bbites another woman's bottom\b", "bites another woman", "hurts another woman"),
    (r"\bbites another man's thumb and gouges his eyes before killing him\b", "attacks and kills another man",
     "hurts another man"),
    (r"^(An? \w+) wraps a sheet around (an? \w+)'s head and punches her in the face$",
     r"\1 covers \2's head with a sheet and punches her", r"\1 hurts \2"),
    (r"^(An? \w+) draws blood into a syringe$", r"\1 uses a needle", ""),
    (r"\bbloody wounded man\b", "wounded man", "hurt man"),
    (r"\bis badly wounded\b", "is badly hurt", "is hurt"),
    (r"\bhas been beaten(?: and coughs up blood)?\b", "has been beaten", "is hurt"),
    (r"\bis cut with a knife and he bleeds heavily\b", "is cut with a knife", "is hurt"),
    (r"\bhas a knife in his \w+$", "has been stabbed", "is hurt"),
    (r"\bcleans blood off\b", "cleans", "cleans"),
    (r"\bwipes blood on a towel\b", "wipes his hands", "wipes his hands"),
    (r"\bdies with a knife protruding\b.*", "dies", "is badly hurt"),
    (r"\bpulls a (?:bloody )?sword from a man's chest and he falls to the floor\b",
     "pulls a sword out of another man, who falls to the floor", "stands over a man who falls to the floor"),
    (r"\bin a previously-stitched \w+ wound\b", "", ""),
    (r"\bbreaks another man's neck\b", "kills another man", "hurts another man"),
    (r",? and breaks his nose\b", "", ""),
    (r"\b(is|are) breaking (another \w+|an? \w+)'s (?:arm|leg|wrist|fingers?|hand|foot|knee|ankle|ribs?)"
     r"(?:,? and (?:his |her )?\w+)?(?=$|,| and | with )", r"\1 badly hurting \2", r"\1 hurting \2"),
    (r"\b(pretends?) to be dead\b", r"\1 to be dead", r"\1 to be hurt"),
    # The blood is a thing's: "opens a trunk and the inside is covered in blood".
    (r"(?:,|,? and|,? as|,? while) (?:the|its|his|her|their) (?!(?:%s)\b)\w+ (?:is|are) (?:covered|smeared|splattered|stained|soaked|filled) (?:in|with) blood\b.*$"
     % "|".join(sorted(whodoes._PARTS)), "", ""),
    (r"\babout an operation$", "about an operation", "about a hospital"),
    (r"\bhas a nosebleed\b", "has a nosebleed", "is hurt"),
    (r"(?<=\w) (?:in|with|using) an? torture (?:device|machine|instrument)\b", "", ""),
    (r"\b(?:breaks|crushes|snaps|shatters|dislocates) (another \w+|an? \w+)'s (?:arm|leg|wrist|fingers?|hand|foot|knee|ankle|ribs?|shoulder)s?"
     r"(?:,? and (?:his |her )?\w+)?(?=$|,| and | with )", r"badly hurts \1", r"hurts \1"),
    (r"\bhas a hand covered in blood and wipes it\b", "is hurt and wipes his hand", "is hurt and wipes his hand"),
    (r"\ban adult (?=magazine|movie|video|website)", "a ", "a "), (r"\badult (?=magazines|movies|videos|websites)", "", ""),
    (r"\bexposes (?:him|her)self to\b", "bothers", "bothers"),
    (r"(?:(?:,| and|, and) )?\blicks (?:his|her|another \w+'s|an? \w+'s) \w+", "", ""),
    (r"^An? (?:man|woman) (?!.*\b(?:another man|another woman)\b).*\b(?:man|woman)\b.* (?:as|while) they kiss$",
     "A man and a woman kiss", "A man and a woman kiss"),
    (r"\broll around on top of each other while they kiss\b", "kiss", "kiss"),
    (r"\s*\band lies on top of (?:her|him)\b", "", ""),
    (r"^.*\blift\w* up a woman's skirt\b.*$", "", ""),
    (r"\bsticks (?:his|her|their) hand down (another \w+|an? \w+)'s throat\b.*$", r"chokes \1", r"hurts \1"),
    (r"\bturns to ash and dies\b", "dies", "is badly hurt"),
    (r"\bcleans blood off$", "cleans up", "cleans up"),
    (r"\bslits? (another \w+|an? \w+)'s throat\b", r"kills \1", r"hurts \1"),
    (r"^(An? \w+)'s throat is slit\b", r"\1 is killed", r"\1 is hurt"),
    (r"\bshoots one\b.*\band two\b.*$", "shoots three people", "hurts three people"),
    (r"\b(lies|lie|is lying|are lying) badly hurt\b", r"\1 badly hurt",
     lambda m: ("lies" if m.group(1).lower() in ("lies", "is lying") else "lie") + " hurt"),
    (r"\b(is|are) badly hurt\b", r"\1 badly hurt", r"\1 hurt"),
    (r"\b(wash(?:es)?|wipes?|cleans?) (his|her|their) (face|hands?|arms?) and (?:out of|off|from) .*$", r"\1 \2 \3", r"\1 \2 \3"),
    (r" by (?:his|her|their) (?:ankles?|feet|legs?|arms?|wrists?|hair)$", lambda m: m.group(0), ""),
    # "A man's arm is bloody as he holds a blade in another man's ear": what he does is what counts.
    (r"^(An? \w+)'s \w+ (?:is|are) (?:bloody|bleeding|injured|hurt) as (?:he|she) (?=(?:holds?|puts?|pushes|drives|sticks|has) (?:an? |the )?(?:knife|blade|sword|spike|needle) in )",
     r"\1 ", r"\1 "),
    (r"\bbreaks a bottle over (his|another man's) head\b",
     lambda m: _him(m, "hits") + " with a bottle", lambda m: _him(m, "hurts")),
    (r"\bkicks (his|another man's) legs? out from under him\b",
     lambda m: _him(m, "knocks") + " down", lambda m: _him(m, "hurts")),
    (r"\bslams (his|another man's) head\b.*?(?=,|$)", lambda m: _him(m, "hits"), lambda m: _him(m, "hurts")),
    (r"\bshoves something into another man's mouth\b", "forces something into another man's mouth",
     "threatens another man"),
    (r"\bsteps on another man's throat\b", "steps on another man", "hurts another man"),
    (r"\bhangs from a leash\b.*", "hangs from a leash", "is not moving"),
    (r"\bchokes on (food|the floor)\b", r"chokes on \1", "needs help"),
    (r"\bhits several men and sets them on fire\b", "hurts several men", "hurts several men"),
    # Who does what with whom in bed, below PG-13.
    (r"\blies on top of a woman while kissing her\b|\bgrabs and kisses a woman while on top of her\b",
     "kisses a woman", "kisses a woman"),
    (r"\b(?:lies|is lying) on top of a woman\b(?: in bed)?", "lies in bed with a woman", "is with a woman"),
    (r"\b(kisses|licks) (an? \w+)'s neck\b", r"kisses \2", r"kisses \2"),
    (r"^A man spanks a woman (?:while|as) they kiss$", "A man and a woman kiss", "A man and a woman kiss"),
    (r"^.*\b(?:spanks|(?:his|her|their|m[ae]n's|wom[ae]n's) behind)\b.*$", "", ""),
    (r"\bstrip club\b", "club", "club"),
    (r"\bexotic dancers\b", "dancers", "dancers"),
    (r"\bwhistle and catcall\b(.*?) as her dress .*", r"whistle at\1", r"whistle at\1"),
    (r"\b(?:gets into bed|is pulled into bed) with an? man\b", "gets into bed with a man", "is with a man"),
))
# The rest of the way to G. A bed is left out of the sentence, not the sentence for the bed.
_G_REST = _rules((
    (r"^An? (car|vehicle|truck|bus|van|train) with .*?\b(?:men|man|women|woman|people|boys?|girls?|passengers)\b.*? is (?:hit|struck|crushed|smashed)\b.*$",
     r"People in a \1 are hurt"),
    (r"\boperates on\b", "helps"), (r"\boperate on\b", "help"),
    # "Gunshots are seen as a man and a girl fight men"
    (r"^(?:gun ?shots?|gun ?fire) (?:is|are|can be) (?:being )?(?:seen|heard)? ?(?:as|while) (?=\w+ )", ""),
    (r"^(they) are (both |all )?%s\b(?! (?:at|with an? (?:arrow of|photo|camera))).*$" % describe._HURT_DONE, r"\1 are \2hurt"),
    (r"\b(?:(is) lying|(are) lying|(lies)|(lie)) badly hurt\b", lambda m: "lies hurt" if m.group(1) or m.group(3) else "lie hurt"),
    (r"^(an?other \w+|an? (?:\w+ )?\w+) (?:loses|lost|has lost) (?:his|her|an?|the|two|three|several) (?:\w+ )?(?:fingers?|hands?|arms?|legs?|foot|feet|toes?|ears?|eyes?)\b.*$", r"\1 is hurt"),
    (r"^(?:%s)$" % r"(an?other \w+|an? (?:\w+ )?\w+) (?:is|are) hanging (?:from|by) (?:a |the |his |her |its )?(?:neck|noose|throat)\b.*", r"\1 is hurt"),
    (r" as they head into a bedroom and lie on a bed\b| while (?:they roll around )?in bed\b", ""),
    (r"\b(?:lies|is lying) in bed$", "rests"),
    (r"\blie (?:together )?in bed(?: together)?\b", "are together"),
    (r" (?:in|on|into) (?:a |the )?hospital bed\b", " in a hospital"),
    (r" (?:in|on|into) (?:a |the )?bed\b", ""),
    (r"\b(has a heart attack) and dies\b", r"\1"),
    (r"^(An?) (?:dead |hurt )?(\w+) (?:hangs|is hung|is hanged) (?:from a noose|by (?:his|her) neck)\b.*$", r"\1 \2 is hurt"),
    (r"\bis hung and (?:shot|hurt)\b.*$", "is hurt"),
    (r" with (?:an? )?\w+ (?:protruding|sticking out)\b.*$", " and is hurt"),
    (r"\bpulls a woman onto a bed\b", "is with a woman"),
    (r"\b(is|are) shot at\b(?! (?:close|point)).*$", r"\1 in danger"),
    (r",? and causes \w+ to explode\b.*$", ""),
    (r"\bheadbutts? one (\w+) and (?:hits|hurts|punches|kicks) another\b.*$", lambda m: "hurts two " + re.sub("an$", "en", m.group(1))),
    (r"\bknocks (him|her) down\b", r"hurts \1"),
    # A death is said here too, whatever the sentence began with.
    (r" by (?:an? |another |the )?\w+ and dies$", " and does not get up again"), (r"\band dies$", "and does not get up again"), (r"(?<!to fall )\band die$", "and do not get up again"),
    (r"\bdies(?: from his injuries)?$", "is badly hurt"),
    (r"\bdies(?= in a hospital)\b", "is very sick"),
    (r"\bwhile he is dying\b", ""),
    (r"^Shots are fired nearby$", "People fight nearby"),
    (r"\b(?:are|is) hitting(?= %s)" % _SOMEONE, "hurt"),
    (r"\bstrangles another man who punches and kicks him\b", "and another man fight"),
    (r"^A vehicle with people in it is crushed$", "People in a vehicle are hurt"),
    (r"\bshoot(?= (?:men|women|people)\b)", "hurt"),
    (r"\b(is|are) (?:shot|hurt)(?: and bombed)?(?: several times)? by a helicopter\b", r"\1 hurt by a helicopter"),
    (r"\b(is|are) (?:\w+ )?(?:shot|killed|hit|thrown|knocked|bombed)\b.*\b(?:by|in) an explosion\b.*",
     r"\1 hurt in an explosion"),
    (r"^(An? \w+)'s \w+ is (?:cut|pounded|hurt|smashed|crushed)\b.*", r"\1 is hurt"),
    (r"\buses \w+(?: \w+)? to (?:electrocute|shoot|hurt|hit)(?= %s)" % _SOMEONE, "hurts"),
    (r"\bfalls? from a helicopter and hits the ground hard\b", "falls from a helicopter"),
    (r"\bfires (?:a |the )?(?:weapon|gun|machine gun) (?:at|into) |\bshoots at (?=a vehicle)", "attacks "),
    (r"\bshoot at (?=a vehicle)", "attack "),
    (r"\battacks a crowd of\b", "hurts a crowd of"),
    (r"\b(?:fire weapons|shoot|attack and shoot|hit|punch|strangle|shove) (?:at )?each other\b.*", "fight"),
    (r"\bstruggle and knock each other down\b", "fight"),
    (r"\bfires a gun\b|\bshoots a gun\b", "uses a weapon"),
    (r"\bfire weapons\b", "use weapons"),
    (r"\b(?:shoots|stabs|strangles|electrocutes|elbows|knees|slams|breaks|flips|throws|tackles|gouges|bites|"
     r"crushes|suffocates|kills|drowns|chokes|punches|kicks|hits|beats|slaps|head-butts(?: and flips)?|"
     r"jumps on and kicks|badly hurts|slashes|steps on|knocks)(?: at)?(?= %s)" % _SOMEONE, "hurts"),
    (r"\b(?:shoot|stab|strangle|kill|attack|beat|are hitting)(?= %s)" % _SOMEONE, "hurt"),
    (r"\bdrives a car into(?= %s)" % _SOMEONE, "hurts"),
    (r"\bdead (?=man|child|woman|boy|animal)", "hurt "),
    # Who was hurt by whom is told; how often, with what and what came after it is not.
    (r"\b(hurts? %s)(?:'s \w+)?(?: \w+ times| twice| who hurts? him|(?:,| and|,? and then) hurts? him"
     r"| (?:in|on|with|to|into|from|through|onto|against) (?!(?:a|an|the) (?:car|elevator|room|house|club|"
     r"restaurant|garage|kitchen|bathroom)\b)[^,]*?)+(?=$|,| and | while | as )" % _SOMEONE, r"\1"),
    (r"\b(hurts? %s)(?:,|,? and|,? and then)+ (?:hurts?|throws?|knocks?|stomps on) (?:him|her|them)\b.*$" % _SOMEONE, r"\1"),
    (r"\b(is|are) %s\b" % describe._HURT_DONE, r"\1 hurt"),
    (r"\bhurts (?:one|another|an?) man and another man\b", "hurts two men"),
    (r"^(.*\bhurts? .*?) and an? \w+ hurts? an? \w+$", r"\1"),
    (r"^(An? (\w+) is hurt)\b.*, and an? \2 is hurt\b.*$", r"\1"),
    (r"\b(hurts? %s)(?: and (?:chain|an? (?:spear|sword|knife))| (?:across|on) the \w+| with axe| off of an? \w+|"
     r" out of an? \w+| over an? \w+| down| to the ground| at close range| repeatedly| several times|"
     r" and hurts? (?:him|her|them))+(?=$|,| and | while | as )" % _SOMEONE, r"\1"),
    (r"^(An?) (?:hurt|injured) (\w+) is (?:badly )?hurt\b", r"\1 \2 is hurt"),
    (r"^((?:An?|The) (?:vehicle|car|truck|building|helicopter|plane|house)) is hurt\b", r"\1 is damaged"),
    (r"\b(fight)(?: and|,)(?: fight| hurting each other| hurt each other)\b", r"\1"),
    (r"\b(is|are) hurt hard\b", r"\1 hurt"), (r"\b(is|are) hurt (?:alive|repeatedly|underwater|to his \w+)\b", r"\1 hurt"),
    (r"\blies with (?=an? (?:man|woman))", "is with "),
    (r"\bhurts an? (?:hurt|injured) man\b", "hurts another man"),
    (r"\b((?:is|are) hurt)(?: (?:several times|with|in the|on the|by (?!another|an? |shattered)).*)$", r"\1"),
))
_NOTHING = re.compile(
    r"\b(?:cleavage|midriff|chest outline|ogles?|winks|low cut|see-through|tight|genital\w*|"
    r"breasts?|buttocks|nipples|proposes|bulge|legs crossed|half off|upper chest|not (?:shown|seen|visible)|showing|midriffs|sheer|"
    r"(?:one|two)-piece|bathing suits?|smell and taste|menstrual|feminine products?|cleavages?|skin is)\b", re.I)
# What is left of a sentence whose words were all about what can be seen: no line at all.
_HALF = re.compile(
    r"\b(?:is|are|was|has|have|wears?)(?:,| and\b.*|)$|\b(?:is|are) (?:and|or|but|,)|"
    r"^(?:%s )?(?:\w+ )?(?:%s|he|she|they)(?:'s)?(?: (?:is|are))? (?:(?:fully|briefly|partially|clearly) )?%s\b(?: (?:but|from|with|in|on)\b.*)?$|"
    r"\b(?:is|are) (?:placed|put|set|laid|pressed|shoved)$|"
    r"^\S+(?: \S+)?$|^(?:%s )?%s (?:lies|lie|sits|sit|stands?)$"
    % (_WHO, _FOLK, r"(?:seen|shown|visible|heard)", _WHO, _FOLK), re.I)


# WHAT A CUT LEFT THAT IS NO SENTENCE, asked in general (2026-12-29): somebody "tells" another and nobody hears what, something
# "is as", a thing is moved along nothing, a word that wants "with" stands at the end.
_TOLD_WHAT = re.compile(r"\b(tells?|telling) ((?:%s )?(?:\w+[- ]){0,2}?%s(?: of (?:\w+[- ]){0,2}?%s)?(?: and (?:\w+[- ]){0,2}?%s)?|him|her|them)(?=$|,| (?:while|as|then)\b| and (?!(?:\w+[- ]){0,2}?%s\b))" % (_WHO, _FOLK, _FOLK, _FOLK, _FOLK), re.I)
# Whole words, one way to read them: "(\w+ ?)*" tried every way to cut the words up, and a few more of them took
# minutes (2026-12-29). test_linetime.PatternTests asks it of every pattern here.
_NO_SENTENCE = re.compile(
    r"\b(?:is|are) (?:while|when|because|as (?:he|she|it|they|an?|the|another|two|his|her|their))\b|"
    r"\b(?:runs?|slides?|moves?|draws?|drags?|traces?|glides?) (?:the|an?|his|her|their) (?:(?!into|onto|over|across|along|down|up|through|"
    r"against|under|toward|towards|to|from|on|in|off|out|back|away|around|at|by|behind)\w+ )*(?:(?!into|onto|over|across|along|down|up|through|"
    r"against|under|toward|towards|to|from|on|in|off|out|back|away|around|at|by|behind)\w+?)??(?:blade|tip|edge|point|knife|razor|sword|finger|fingers|hand|hands)"
    r"(?: of (?:the|an?|his|her|their) (?:\w+ )?\w+)?(?=$|,| (?:and|as|while)\b)", re.I)
_WANTS_WITH = re.compile(r"\b(an? (?:\w+ )?\w+) (?:laced|spiked|filled|covered|mixed|soaked|coated|smeared|stuffed|loaded|lined|topped|poisoned)$", re.I)
def _hurt_once(text):
    """PURE. "A cook hurts a guard, then hurts him" is "A cook hurts a guard". Not where it is the guard who does it back
    ("who then hurts him"), and not at the end of a list."""
    for join in (", and then ", " and then ", ", then ", ", and ", " then ", " and "):
        head, found, tail = text.rpartition(join)
        if found and tail in ("hurts him", "hurts her", "hurts them", "hurts it", "hurt him", "hurt her", "hurt them", "hurt it"):
            plain = "," not in head and " and " not in head and " who" not in head
            return head if plain and (" hurts " in head or " hurt " in head) else text
    return text


# "A man is tied up and a bag is put", of "over his head".
_LEFT_HANGING = re.compile(r"(?:,|,? and|,? as|,? while) (?:an?|the|his|her|their) \w+ (?:is|are) (?:placed|put|set|laid|pressed|shoved)$", re.I)


def sentences(text):
    """PURE. What VidAngel wrote of one tag, a sentence at a time, without the full stops."""
    text = " ".join(str(text or "").replace("\u2019", "'").split())
    text = _TITLE.sub(r"\1 ", text)         # no end of a sentence
    out = [s.strip().rstrip(".!? ") for s in re.split(r"(?<=[.!?])\s+", text)
           if len(s.split()) >= 3]
    for i in range(1, len(out)):
        out[i] = whodoes.whom_he_is(out[i - 1], out[i])
    return out


def plainly(s):
    """PURE. A sentence without the camera in it, and without what somebody has or hasn't on:
    "Two naked men are shown from the waist up as they shave" is "Two men shave". "" when nothing
    but that was said."""
    s = _FRAMED.sub("", s)
    s = re.sub(r"\b(is|are) (?:%s) and (?=is |are )(?:is |are )" % _NUDE, r"\1 ", s, flags=re.I)
    s = re.sub(r"\b(lies|lie|poses|dances?) %s\b" % _NUDE, r"\1", s, flags=re.I)
    s = _BARE.sub("", s)
    s = re.sub(r",? (?:wearing|dressed in|in) (?:only |just |a |an |her |his |their |tight |matching )*%s"
               r"(?: that \w+ (?:her|his) .*)?(?=[ ,]|$)" % _CLOTHES_AND, "", s, flags=re.I)
    s = re.sub(r"\b(?:with|and) (?:her|his|their) hands? (?:over|on) (?:her|his|their) %s\b" % _PARTS, "", s,
               flags=re.I)
    s = re.sub(r"\band (?:grabs|gropes|fondles|touches) her (?:%s)\b" % _PARTS, "", s, flags=re.I)
    s = re.sub(r"\b(?:kisses and (?:fondles|caresses|gropes))\b", "kisses", s, flags=re.I)
    s = re.sub(r"(?:\b| )(?:passionately|suggestively|seductively|on the lips)\b", "", s, flags=re.I)
    s = " ".join(s.split())
    # "... is shown as he VERBs", "... is seen VERBing", "... is seen with", "... is seen in"
    s = re.sub(r"^(.*?) %s,? (?:from \w+ )?(?:as|while) (?:he|she|they|it) " % _SEEN, r"\1 ", s, flags=re.I)
    s = re.sub(r"^(?!.*\b(?:him|her|them)\b)(?:An?|Two|Several) (?:wom[ae]n|m[ae]n) %s,? (?:as|while) (an?|another) (?=man|woman)" % _SEEN,
               "A ", s, flags=re.I)

    def doing(m):
        # The one it is about, and not the last thing named before the "and" ("Men are hit by a bomb and").
        about = _person(m.group(1)) if re.search(r"\b(?:is|are) .*\band$", m.group(1)) else m.group(1)
        if m.group(1).endswith(" and"):
            ws = whodoes.words(m.group(1))
            about = (whodoes.together(ws, whodoes.named(ws), 0, True) or (about,))[0]
        return "%s %s %s" % (m.group(1), _are(about), m.group(2))
    s = re.sub(r"^(.*?) %s ((?:\w+ly )?\w+ing\b.*)$" % _SEEN, doing, s, flags=re.I)
    s = re.sub(r"^((?:%s )?(?:\w+ )?%s) (\w+ing\b.*?) %s$" % (_WHO, _FOLK, _SEEN), doing, s, flags=re.I)
    s = re.sub(r"^((?:%s )?(?:\w+ )?%s) (?:%s )?with (.*?)(?: %s)?$" % (_WHO, _FOLK, _SEEN, _SEEN),
               lambda m: "%s %s %s" % (m.group(1), _verb(m.group(1), "has", "have"), m.group(2))
               if re.search(_SEEN, m.group(0), re.I) else m.group(0), s, flags=re.I)
    s = re.sub(r"^(.*?) %s ((?:in|on|at|inside|near|under|by) .*)$" % _SEEN, doing, s, flags=re.I)
    if re.search(_SEEN + r"$", s, re.I) or re.search(
            r"\b(?:is|are) (?:%s|bare|dressed)$|\bwears?\b(?!.*costume)|\bshows?\b|^(?:Only|You|Her|His|Their|Both)\b"
            r"|^(?:%s )?(?:\w+ )?%s poses?$" % (_NUDE, _WHO, _FOLK), s, re.I):
        return ""
    s = re.sub(r"\ba (man|woman) while another \1 watches\b", r"another \1 while a third watches", s)
    s = re.sub(r"^(Men|Women)(?= (?!and\b))", lambda m: "Several " + m.group(1).lower(), s, flags=re.I)
    return s.strip(" ,")


def _other(s):
    """PURE. "A man shoots a man" is two men: "A man shoots another man"."""
    return re.sub(r"^((?:A|One) (man|woman) \w+(?:s|es)(?: and \w+s| \w+ing)?) a \2\b(?! and a )",
                  r"\1 another \2", s)


# THE LAST CHECK, whatever the rules above made of a sentence: a line with one of these is not said at
# that level. The rules are read off some seventy films and VidAngel's people write as they like; on
# two films nobody had read, a word had come through (2026-12-29). Censorship is first.
_NO_BODY = (r"nud\w+|naked|topless|bottomless|shirtless|undress\w*|unclothed|breasts?|genital\w*|masturbat\w*|"
            r"nipples?|erect\w*|arous\w*|underwear|lingerie|panties|penis\w*|vagina\w*|testicl\w*|intercourse|oral|anal|"
            r"buttocks|butts?|(?:his|her|their|m[ae]n's|wom[ae]n's) behinds?|cleavage|crotch\w*|groins?|fondl\w*|grop\w+|caress\w*|orgasm\w*|thrust\w*|"
            r"ejaculat\w*|semen|condoms?|dildo\w*|vibrator\w*|porn\w*|bdsm|bondage|erotic\w*|seduc\w*|straddl\w*|"
            r"moan\w*|strip(?:s|ping|tease)|incest\w*|pubic|molest\w*|sodom\w*|privates|menstrua\w*|tampons?|"
            r"feminine products?|midriffs?|lap dances?|sex toys?")
_NEVER_SAID = {
    LITERAL: r"%s|gore|gory|entrails|intestines|brains?|guts|flesh|sever(?:s|ed|ing)|decapitat\w*|behead\w*|dismember\w*|"
             r"mutilat\w*|disembowel\w*|scalp\w*|castrat\w*|feces|urin\w+" % _NO_BODY}
_NEVER_SAID[PLAIN] = _NEVER_SAID[LITERAL] + (
    r"|burn\w* alive|sex\w*|rap(?:e|es|ed|ing|ist)|blood\w*|bleed\w*|bled|corpses?|prostitut\w*|stripp\w*|strip club|hookers?|"
    r"cocaine|heroin|marijuana|meth\w*|opium|crack pipe|to death|slit\w*|gash\w*|"
    r"in(?:to)? the (?:head|face|chest|neck|throat|stomach|abdomen|eyes?|legs?|arms?|back|mouth)")
_NEVER_SAID[SOFT] = _NEVER_SAID[PLAIN] + (
    r"|abortions?|birth control|wound\w*|kill\w*|dead|deaths?|deadly|die[sd]?|dying|murder\w*|suicid\w*|execut\w*|shoot\w*|shot|stab\w*|strangl\w*|"
    r"chok\w*|suffocat\w*|punch\w*|kick\w*|beat\w*|slap\w*|drown\w*|hang(?:s|ed|ing)? (?:him|her)self|guns?|gunfire|"
    r"gunshots?|pistols?|rifles?|shotguns?|machine guns?|revolvers?|knife|knives|bullets?|grenades?|bombs?|needles?|syringes?|"
    r"inject\w*|drugs?|alcohol\w*|drunk\w*|beer|wine|whiske?y|liquor|overdos\w*|love|beds?|assault\w*|"
    r"tortur\w*|corps\w+|dangl\w*|crucif\w*|impal\w*|burn\w* (?:alive|a |an |the )?(?:man|woman|person|people|body|bodies)")
_NEVER_SAID = dict((g, re.compile(r"\b(?:%s)\b" % words, re.I)) for g, words in _NEVER_SAID.items())


# A wound nothing else could be made of is still somebody hurt, unless it is a dead one's or nobody's.
_WOUNDED = re.compile(r"\bwounds?\b|\bbleed|\bimpaled\b", re.I)
_NOT_THEIRS = re.compile(r"\b(?:dead|body|bodies|corpses?|fake|silhouette|sever\w+|decapitat\w+|drawing|birth|surgery|baby)\b", re.I)


# A DEATH IS SAID AT EVERY LEVEL (decided 2026-12-29): who is dead is plot, and at G "A man is hurt" was all
# that was left of it. A line that says one of these has told it.
_DEATH = r"kill\w*|dies?|died|dying|dead|deaths?|drown\w*|murder\w*|execut\w*|assassinat\w*|slaughter\w*|hanged|suicide"
_TELLS_IT = {LITERAL: r"%s|alive|riddled|run through with|lifeless|until \w+ stops? (?:moving|breathing)|(?:fore)?heads?|throats?|necks?|explod\w*|blown|disintegrat\w*|vaporiz\w*|eats?|eaten|devour\w*" % _DEATH,
             PLAIN: r"%s|explod\w*|blown|disintegrat\w*|vaporiz\w*" % _DEATH, SOFT: r"get up again|still"}
_TELLS_IT = dict((g, re.compile(r"\b(?:%s)\b" % words, re.I)) for g, words in _TELLS_IT.items())
_SICKBED = re.compile(r"\b(?:hospital|sick\w*|ill|illness|disease|pollution|natural causes|old age|cancer|fever|plague|virus)\b", re.I)
_HARM = re.compile(r"\b(?:shot|gun\w*|wound\w*|injur\w+|bleed\w*|blood\w*|stab\w*|impaled|poison\w*|fire|burn\w*|crash\w*|falls?|falling|"
                   r"hit|attack\w*|bitten|explosion|electrocuted|crushed|slams|knife|sword|strangl\w*|chok\w*)\b", re.I)


def _end_of(fate, g, plain):
    """PURE. How a level says that somebody dies (whodoes.death): "A man shoots and kills another man", at G "A
    man hurts another man, who does not get up again"."""
    by, who, how = fate
    many = whodoes.are(who) == "are"
    whom = whodoes.another(by, who) if by else ""
    if g == SOFT:
        up = "%s not get up again" % ("do" if many else "does")
        if (who == "Someone" and how != "dies" or how == "been") and not by:
            return "%s %s hurt and did not get up again" % (who, "were" if many else "was")
        if who in ("him", "her", "them"):
            return "%s %s %s, and %s not get up again" % (
                by, _verb(by, "hurts", "hurt"), who, {"him": "he does", "her": "she does", "them": "they do"}[who])
        if by:
            kind = who.split()[-1]
            return "%s %s %s, %s %s" % (by, _verb(by, "hurts", "hurt"), whom, "which" if kind in whodoes.CREATURES_OF_NATURE else "who", up)
        if how == "dies" and _SICKBED.search(plain):
            return "%s %s very sick and %s" % (who, _are(who), up)
        if how == "dies" and not _HARM.search(plain):
            return "%s %s still and %s" % (who, _verb(who, "lies", "lie"), up)
        return "%s %s hurt and %s" % (who, _are(who), up)
    if how == "himself":
        return "%s %s %s" % (who, _verb(who, "kills", "kill"), _self(who))
    if by:
        return "%s %s %s" % (by, _verb(by, "shoots and kills", "shoot and kill") if how == "shot" else _verb(by, "kills", "kill"), whom)
    if how == "dies":
        return "%s %s" % (who, _verb(who, "dies", "die"))
    if how == "been":
        return "%s %s been killed" % (who, _verb(who, "has", "have"))
    if how == "hanged":
        return "%s %s been hanged" % (who, _verb(who, "has", "have"))
    return "%s %s %skilled" % (who, _are(who), "shot and " if how == "shot" else "")


def _looked_after(care, g):
    """PURE. How a level below PG-13 says that somebody is looked after (whodoes.tended): "A man treats another man's
    wound", at G "A man helps another man, who is hurt". A weapon pulled out of somebody says that they are hurt."""
    who, whom, how = care
    own = whom == "self"
    other = None if own or not whom else whodoes.another(who, whom) if who else whom
    if how == "stuck":
        hurt = who if own else whom
        return "%s %s hurt" % (hurt, _are(hurt)) if hurt else None
    if g == SOFT:
        if own:
            return "%s %s hurt and %s care of %s" % (who, _are(who), _verb(who, "takes", "take"), _self(who))
        if not who:
            return "%s %s being taken care of" % (whom, _are(whom))
        return "%s %s %s" % (who, _verb(who, "helps", "help"), ("somebody who is hurt" if how == "treats" else "somebody") if not other else other if how != "treats" else
                             "%s, who %s hurt" % (other, _are(other)))
    if how == "helps":
        return "%s %s %s" % (who, _verb(who, "treats", "treat"), other or "somebody") if who else "%s %s being treated" % (whom, _are(whom))
    if how == "operates":
        return "%s %s being operated on" % (whom, _are(whom)) if not who else "%s %s" % (who, _verb(who, "performs", "perform") + " an operation") \
            if not other else "%s %s on %s" % (who, _verb(who, "operates", "operate"), other)
    if own:
        many = _are(who) == "are"
        return "%s %s %s own wound%s" % (who, _verb(who, "treats", "treat"), "their" if many else "her" if who.split()[-1] in ("woman", "girl") else
                                         "his" if who.split()[-1] in ("man", "boy") else "its", "s" if many else "")
    of = lambda x: x + ("'" if x.endswith("s") else "'s")  # noqa: E731
    if not who:
        return "%s wound is being treated" % of(whom)
    return "%s %s %s wound" % (who, _verb(who, "treats", "treat"), of(other) if other else "a")


# What a line has to say to be left as it is where somebody is looked after.
_MORE_THAN_CARE = re.compile(r" (?:hurts?|kills?|stabs?|shoots?|cuts?|throws?|attacks?) ")


# One of two of a kind, whoever they are.
_ONE_OF_TWO = "|".join(sorted((w for w in whodoes.FOLK - {"men", "women", "children", "people", "mice"} if not w.endswith("s")), key=len, reverse=True)) + (
    "|guard|officer|cop|driver|fighter|warrior|prisoner|kid|robber|sailor|cowboy|wrestler|boxer|knight|player|guy")


# SOMEBODY WITH BLOOD ON HIM WHO DOES SOMETHING TO ANOTHER: what he does is what is told. Whose the blood is nobody says,
# and "A cook is hurt" was the cook who bit the guard.
_HIS_WORK = re.compile(
    r"^(An? (?:\w+ )??\w+)(?: with (?:an? )?(?:bloody|bloodied|blood-covered|bloodstained) (?:hands?|arms?|fingers?|gloves?)"
    r"|(?:'s \w+)? (?:is|are) (?:covered in blood|covered with blood|bloody|bloodied) (?:as|while) (?:he|she|it)) (\w+) ", re.I)
_BLOOD_AS_HE = re.compile(r"^Blood (?:(?:is|can be) )?(?:(?:seen|visible|shown) )?(?:on|around|covers|covering) (an? (?:\w+ )??\w+)'s \w+ (?:as|while) (?:he|she|it) (\w+) ", re.I)
_BITTEN = re.compile(r"^(An? (?:\w+ )??\w+)'s \w+ (?:is|are) (?:covered in blood|bloody) (?:as|while) (an?(?:other)? (?:\w+ )??\w+) (\w+) (?:him|her|it)$", re.I)


_MOVES = frozenset("pushes pulls grabs shoves throws drags chases lifts carries holds drops".split())


def _at_work(s):
    m = _HIS_WORK.match(s) or _BLOOD_AS_HE.match(s)
    if m and (m.group(2).lower() in whodoes.DOES or m.group(2).lower() in _MOVES):
        rest = s[m.end():]
        if whodoes.named(whodoes.words(rest)) or rest.split(" ")[0].lower() in ("him", "her", "them"):
            return "%s %s %s" % (m.group(1)[:1].upper() + m.group(1)[1:], m.group(2), rest)
    m = _BITTEN.match(s)
    if m and m.group(3).lower() in whodoes.DOES:
        return "%s %s %s" % (m.group(2)[:1].upper() + m.group(2)[1:], m.group(3), whodoes.another(m.group(2), m.group(1)))
    return s


def _written(sentence):
    """PURE. A sentence without its full stop, and without a guess at what it means: "it's implied that" is
    never said."""
    s = " ".join(str(sentence or "").split()).rstrip(".!? ")
    s = re.sub(r"(?:^|,? and |,? as |, )it(?:'s| is) implied that (\w)", lambda m: (". " if m.start() else "") + m.group(1).upper(), s)
    if "implied that" in str(sentence):
        s = s.split(". ")[-1]
        for a, b in (("The animal was", "An animal is"), ("The man was", "A man is"), ("The woman was", "A woman is")):
            s = b + s[len(a):] if s.startswith(a) else s
    for a, b in _SLIPS:
        s = a.sub(b, s)
    s = _nose_and_carcass(s)
    trail = _TRAIL.search(s)
    s = _at_work(s[:trail.start()] if trail else s)
    s = re.sub(r"\buses an? \w+ to decapitate\b", "decapitates", s)
    # "One man chokes the other": of two the sentence before may have named, or nobody did.
    s = re.sub(r"^(?:One|The) (%s) ((?!of\b)\w+s(?: and \w+s)?) the other(?: one| \1)?(?=$|[ ,]|'s\b)" % _ONE_OF_TWO,
               lambda m: "%s %s %s another %s" % ("An" if m.group(1)[0] in "aeiou" else "A", m.group(1).replace("character", "person"),
                                                  m.group(2), m.group(1).replace("character", "person")), s)
    s = re.sub(r"^(Some|Many|Several|Most|A few) of them (?=are\b|have\b)", r"\1 people ", s)
    # Who is hurt, where the sentence only shows them.
    s = re.sub(r"^((?:An?|The|Two|Three|Several|Some|Many) (?:\w+ )??\w+),? impaled ((?:with|on|by|through) .+?),? (is|are) (?:seen|shown|visible)$",
               r"\1 \3 impaled \2", s)
    s = re.sub(r"\b(puts?|putting) ((?:some|his|her|their|an?|the) \w+) on$", r"\1 on \2", s)
    # "A man's dead body falls": it is a dead man who does.
    s = re.sub(r"\b(an?|another) ((?:teenage |old )?\w+)'s (?:\w+ )?dead (?:body|corpse)(?='s |\W|$)", r"\1 dead \2's body", s, flags=re.I)
    s = s.replace(" hospital bed", " hospital") if re.search(r"\b(?:boy|girl|child|baby)\b", s) else s
    s = re.sub(r"\b(two|three|four|several|many) (zombie|creature|animal|robot|teenager)'s\b", r"\1 \2s'", s, flags=re.I)
    return _what_is_done(re.sub(r", (?:implying|suggesting|indicating)(?: that)? .*$", "", s))


_SEEING = r"(?:(?:is|are) (?:briefly |partially |clearly )?(?:seen|shown|visible|depicted|focused on)|can be seen)"
_ACTING = (r"(?:attack|crash|fall|fight|shoot|stabb|punch|kick|beat|hitt|burn|drown|chok|strangl|explod|bit|eat|chas|dragg|throw|bleed|push|fir|slapp|"
           r"struggl|hang|jump|collaps|dy|charg|whipp|smash|cut|hurt|kill)ing")
_A_SUBJECT = r"(?:An?|The|Two|Three|Several|Some|Many|Multiple) (?:(?!who |that |which |and )[\w-]+ ){0,2}?(?!and )[\w-]+"
_FALLS = {"fall": "fall", "drop": "fall", "collapse": "collapse", "topple": "fall", "slump": "fall", "keel": "fall", "crumple": "collapse"}


def _what_is_done(s):
    """PURE. A sentence that only shows an act, as the act: "a wolf attacking a man is visible". And who falls down dead dies:
    that is no word for how they fall."""
    def dies(m):
        how, end, where = _FALLS[m.group(1).lower()], m.group(2), m.group(3)
        where = where.replace(" on the floor", " to the floor").replace(" on the ground", " to the ground")
        return "%s%s%s and die%s" % (how, end, where or (" down" if how == "fall" else ""), end)
    s = re.sub(r"\b(fall|drop|collapse|topple|slump|keel|crumple)(s?) (?:(?:down|over|back|backwards?|forwards?) )?dead\b"
               r"((?: (?:to|on|onto|from|off|in|into|at) (?:the|a|an|his|her|their) \w+)?)(?=$|[,.]| and | during | as | while | after | in front )", dies, s, flags=re.I)
    s = re.sub(r"\band (?:falls? down|collapses?) and (dies?)$", r"and \1", s)
    if _ON_A_SCREEN.search(s):
        return s
    # "... and dead bodies are visible": what was done before it is the sentence.
    front = re.sub(r",? and (?:\w+ )?(?:dead bodies|dead people|dead m[ae]n|bodies|corpses|(?:some )?blood) %s$" % _SEEING, "", s)
    if front != s and whodoes.named(whodoes.words(front)) and (describe._ACT.search(front) or _BLOW.search(front)):
        return front
    m = re.match(r"^(?:An? (?:close[- ]?up|glimpse|view) (?:of|shows) )?(%s) (%s\b[^.]*?),? %s(?: (?:from|in the) [\w ]+)?$" % (_A_SUBJECT, _ACTING, _SEEING), s, re.I)
    if m:
        who = m.group(1)[:1].upper() + m.group(1)[1:]
        return "%s %s %s" % (who, _are(who), m.group(2))
    m = re.match(r"^(An?|The|Two|Three|Several|Some|Many) (burning|drowning|bleeding|falling|exploding) ([\w-]+) %s(?: [\w ]+)?$" % _SEEING, s, re.I)
    if m:
        one = m.group(1).lower() in ("a", "an")
        who = "%s %s" % (("An" if m.group(3)[0].lower() in "aeiou" else "A") if one else m.group(1), m.group(3))
        return "%s %s %s" % (who, _are(who), m.group(2).lower())
    m = re.match(r"^(%s) (?:who|that|which) ((?:\w+s|fall|crash|fight|die|jump|shoot)\b[^.]*?) %s$" % (_A_SUBJECT, _SEEING), s, re.I)
    if m and (describe._ACT.search(m.group(2)) or _BLOW.search(m.group(2)) or re.match(r"(?:falls?|crash(?:es)?|explodes?|jumps?|dies?|cuts?|smokes?|drinks?|bleeds?|burns?)\b", m.group(2))):
        return "%s %s" % (m.group(1), m.group(2))
    return re.sub(r"^(?:An?|The|Several|Multiple|Many) (?:\w+ )?explosions? %s(?: in the (?:distance|background))?$" % _SEEING, "Something explodes", s, flags=re.I)


_DONE_TO = r"(?:shot|stabbed|beaten|slapped|kicked|punched|slammed|strangled|choked|run over|thrown to the ground)"
_ON_A_SCREEN = re.compile(r"\b(?:movie|theater|television|tv|screen|video|photos?|pictures?|painting|cartoon|dream|puppets?)\b", re.I)


def _somebody_is(s, g):
    """PURE. The last question, of a sentence nothing could be made of: who is shot or beaten in it, wherever it stands
    ("... as a man behind it is shot", "a man is slammed into the ground, slapped, and ..."). None where nobody is."""
    if _ON_A_SCREEN.search(s):
        return None
    m = re.search(r"\b((?:an?|another|two|three|several|many) (?:crowd of |group of )?(?:large )?(?:\w+ )??\w+)('s \w+)?(?: (?:behind|beside|near|in|on) (?:it|him|her|them))?"
                  r" (?:is|are) (?:getting |being )?(?:[^.]*? and )?(%s)\b" % _DONE_TO, s, re.I)
    if m and whodoes.named(whodoes.words(m.group(1))):
        n = whodoes.named(whodoes.words(m.group(1)))[-1]
        who = "Several people" if re.search(r"\b(?:crowd|group) of\b", m.group(1), re.I) else n["who"][:1].upper() + n["who"][1:]
        return "%s %s %s" % (who, _are(who), "shot" if m.group(3).lower() == "shot" and g != SOFT else "hurt")
    m = re.match(r"^(An? (?:\w+ )??\w+) (?:kicks|punches|hits|slaps|beats|shoves|slams) and (?:\w+s) (another \w+|an? (?:\w+ )??\w+)\b", s, re.I)
    if m and whodoes.named(whodoes.words(m.group(2))):
        return "%s hurts %s" % (m.group(1), whodoes.another(m.group(1), m.group(2)))
    return None


def _and_kills_him(s):
    """PURE. "A rock falls on a guard and kills him": (None, "A guard", "dies"), as whodoes.death says it, else None."""
    m = re.search(r"\band kills (him|her|them)$", s)
    ns = [n for n in whodoes.named(whodoes.words(s[:m.start()])) if not n["own"]] if m else []
    if not ns or ns[-1]["start"] < 2:
        return None
    who = ns[-1]["who"]
    return (None, who[:1].upper() + who[1:], "dies") if (whodoes.are(who) == "are") == (m.group(1) == "them") else None


def line(sentence, reasons=None, tier=None, banned=None):
    """PURE. (text, why): one sentence of VidAngel's as this level's black screen says it, or
    (None, why it is not shown). `reasons`, `banned` and `tier` are describe.clean's.

    What this level's own words cannot say is said in the next level's, and an act of violence that
    none of them can say is somebody hurt (`_at_least`): a film is not lost for a word."""
    g = describe.grade(tier) if tier else LITERAL
    first = None
    plain = plainly(_written(sentence))
    # "A severed head comes into view" is all camera, and somebody is dead all the same.
    fate = whodoes.death(plain or _written(sentence)) or _and_kills_him(plain) or (_gone(plain) if g != LITERAL else None)
    for level in {LITERAL: ("PG-13", "PG", "G"), PLAIN: ("PG", "G"), SOFT: ("G",)}[g]:
        text, why = _worded(sentence, reasons, level, banned)
        text = _finished(text, g, reasons) if text else text
        if text is None:
            why = why or "not for a %s edition" % level
        if text and level != tier:
            text, why = describe.clean(text, reasons, banned, tier=tier)
        # A skeleton or a skull cannot be hurt any more.
        if text and re.match(r"^(?:An?|The|Two|Three|Several|Many) (?:human|(?:\w+ )?skeletons?|(?:\w+ )?skulls?) (?:is|are) (?:badly )?hurt\.$", text) and re.search(r"\b(?:skeletons?|skulls?)\b", plain):
            return None, "says only what can be seen"
        if text and g != LITERAL and _CLOTHES_TORN.search(plain) and re.search(r" hurts? ", text) and not _HURTS_TOO.search(_CLOTHES_TORN.sub("", plain)):
            return None, "says only what can be seen"
        if text:
            text = _other(text)
            break
        first = first or why
        if why in ("names a child", "says only what can be seen"):
            break
    if first != "names a child":
        if not fate and g == SOFT:
            # Told at PG as a killing, whatever it was written as: "is torn in half".
            fate = whodoes.death((_worded(sentence, reasons, "PG", banned)[0] or "").rstrip("."))
        if fate and not _TELLS_IT[g].search(text or "") and not whodoes.only_a_picture(plain.lower(), "killed"):
            died, _why = describe.clean(_end_of(fate, g, plain) + ".", reasons, banned, tier=tier)
            if died and not _NEVER_SAID[g].search(died):
                return died, ""
    care = whodoes.tended(plain) if first != "names a child" and (g != LITERAL or not text) else None
    if care and (not text or care[2] in ("operates", "helps") or not _MORE_THAN_CARE.search(text) and (
            re.search(r" (?:pull|remov)\w+ ", text) and g == SOFT if care[2] == "stuck" else g == SOFT or re.search(r" (?:is|are) hurt\.$", text))):
        care = _looked_after(care, g)
        said, _why = describe.clean(care + ".", reasons, banned, tier=tier) if care else (None, "")
        if said and not _NEVER_SAID[g].search(said):
            return said, ""
    if text:
        return text, ""
    act = (whodoes.fight(plain) or whodoes.hurt(plain) or _somebody_is(plain, g)) if first != "names a child" else None
    if not act and first != "names a child" and _WOUNDED.search(plain) and not _NOT_THEIRS.search(plain):
        who = whodoes.impaled(plain) or whodoes.bleeder(plain)
        act = "%s %s hurt" % (who, _are(who)) if who and who != "Someone" else None
    if not act and g != LITERAL and first != "names a child":
        # "A man is squished by a door": no level has the word, and he is hurt.
        whole = _in_pieces(plain.rstrip(". ") + ".", g)
        act = whole.rstrip(".") if whole and whole.rstrip(".") != plain.rstrip(". ") else None
    if act and g != LITERAL and _CLOTHES_TORN.search(plain) and not _HURTS_TOO.search(_CLOTHES_TORN.sub("", plain)):
        act = None                      # "Two men rip a man's shirt off": nobody is hurt, and it is not told
    if act and not whodoes.only_a_picture(plain.lower(), act.lower()):
        text, _why = describe.clean(act + ".", reasons, banned, tier=tier)
        if text and _finished(text, g, reasons) == text:
            return text, ""
    return None, first


# Of a body, and so not said below PG-13 of a scene filtered for one.
_OF_A_BODY = frozenset("""chest chests thigh thighs hip hips lap laps behind backside back stomach waist torso undresses undress
undressing straddles lick licks licking""".split())
_CLOTHES_ON = frozenset("""clothes clothing shirt shirts pants dress dresses skirt blouse top robe towel trousers jeans shorts
outfit costume suit uniform uniforms sweater sweaters vest vests gown gowns robes tuxedo kimono stockings blouses skirts""".split())
_TAKES_OFF = frozenset("""removes remove removing takes take taking pulls pull pulling drops drop lifts lift rips tears opens
sheds changes changing""".split())


def _too_much(text, g, reasons):
    """PURE. The question a finished line is asked word by word (levelwords), or None at PG-13: is this
    word more than the level says?"""
    if g == LITERAL:
        return lambda w: w in ("behinds", "milks", "pleasured", "pleasures", "stimulates")
    body = any(r in describe.BODY_REASONS for r in reasons or ())
    never = levelwords.NOT_AT_PG if g == PLAIN else levelwords.NOT_AT_PG | levelwords.NOT_AT_G

    def ask(w):
        if w.isdigit() or w == "'s" or w.endswith(("-floor", "-story", "-storey")):
            return False
        return w in never or w not in levelwords.READ or body and (w in _OF_A_BODY or w == "top" and g == SOFT)
    return ask


def _undresses(text):
    ws = set(x.w for x in whodoes.words(text))
    return bool(ws & _TAKES_OFF and ws & _CLOTHES_ON)


# SOMEBODY IN PIECES, below PG-13 (decided 2026-12-29). No word of blood is in "half of her face explodes" or "burn to ashes",
# so no list of words caught it. A robot, a doll, a puppet and an insect may lose what they like.
_LOST_PART = (r"(?:arms?|legs?|hands?|foot|feet|fingers?|toes?|thumbs?|ears?|nose|eyes?|eyeballs?|eye sockets?|tongue|tooth|teeth|heads?|faces?|jaws?|skulls?|scalps?|limbs?|necks?|throats?|"
         r"abdomens?|stomachs?|chests?|bod(?:y|ies)|skin|muscles?|half|halves|insides|stumps?)")
_TAKEN_OFF = r"(?<!-)(?:cut|rip|tear|torn|tore|pull|bit|bitt|bite|knock|break|broke|chop|slic|hack|saw|yank|wrench|twist|blow|blown|shot|shoot)\w*"
_IN_PIECES = re.compile(
    r"\b(?:missing (?:\w+ )?%s|%s (?:is |are )?missing|(?:chunk|piece|part|half)s? (?:of [\w' ]+ )?missing|chunk missing|with (?:no|one) (?:arms?|legs?|head|hands?)"
    r"|(?:lower|upper|bottom|top) (?:half|part|body)\b[^.]*?\b(?:missing|falls?|runs?|melts?|hangs?|crawls?|explodes?|severed|gone)|(?:his|her|their) (?:lower|bottom|upper|top) (?:half|body) missing|(?:half|parts?|pieces?) of (?:an?|the|another|his|her|its|their) (?:[\w-]+ )?(?:\w+'s )?(?:missing )?%s"
    r"|insides|slimy inside|(?<!tree )stumps?(?! of (?:a|the) tree)|eaten alive|eats? \w+ alive|(?:in)?to ashes|(?:blown|torn|ripped|pulled) (?:apart|in half|in two|to (?:pieces|shreds))"
    r"|(?:tears?|rips?|pulls?|blows?) (?:him|her|them|an? \w+|the \w+|another \w+) (?:apart|in half|to pieces)"
    r"|%s (?:[\w'-]+ ){0,5}?%s (?:right |clean )?(?:off|out)(?! from under)|%s off (?:of )?(?:[\w'-]+ ){0,3}?%s|%s (?:is |are |being |is being |are being )?(?:torn|ripped|cut|bitten|blown|knocked|chopped|pulled) (?:off|out)"
    r"|%s (?:[\w'-]+ ){0,3}?teeth (?:out|from)|teeth from|(?:face|head|skull|body|chest) explodes?|pierc\w* (?:[\w'-]+ ){0,4}?%s|punctur\w*(?! wound)|squish\w*|squash\w*|melts?(?= |$)|(?:ate|eats?) (?:a|an|the|his|her|another) (?:own )?(?:\w+ )?(?:m[ae]n|wom[ae]n|person|people|boy|girl|child|baby|hand|arm|leg|foot|finger)"
    r"|(?:human|skeletal|burned|burnt|charred) remains|remains of|'s? (?:\w+ )?remains|burned skeletons?|his (?:own )?skin)\b"
    % (_LOST_PART, _LOST_PART, _LOST_PART, _TAKEN_OFF, _LOST_PART, _TAKEN_OFF, _LOST_PART, _LOST_PART, _TAKEN_OFF, _LOST_PART), re.I)
_MAY_LOSE_IT = re.compile(r"\b(?:robot\w*|androids?|cyborgs?|machines?|dolls?|puppets?|insects?|bugs?|spiders?|\w*fl(?:y|ies)|moths?|beetles?|caterpillars?|crickets?|grasshoppers?|mosquito\w*|bees?|wasps?|ants?|cockroach\w*|worms?|slugs?|snails?|stuffed|toys?|teddy|statues?|mannequins?|balloons?|"
                          r"snowm[ae]n|mumm(?:y|ies)|scarecrows?|figurines?|sculptures?|food|fruit|sandwich\w*|cakes?|chicken wing|imaginary)\b", re.I)
_DEAD_OF_IT = re.compile(r"\b(?:eaten alive|(?:in)?to ashes|(?:blown|torn|ripped) (?:apart|in half|in two|to pieces)|(?:tears?|rips?|blows?) (?:him|her|them|\w+ \w+) (?:apart|in half|to pieces)|"
                         r"(?:half|part|top half) of (?:his|her|their|its) (?:head|body|face)|(?:lower|bottom|top|upper) (?:half|body)(?! of (?:[\w']+ ){1,3}?face)|(?:burn\w*|set) alive|head (?:is )?missing|head off|(?:face|head|body) explodes?|remains)\b", re.I)
_CLOTHES_TORN = re.compile(r"(?<!low-)(?<!low )(?<!high-)\b(?:tear|rip|cut|tore|torn|yank)\w* (?:off |away )?(?:[\w'-]+ ){0,4}?(?:cloth(?:es|ing)|shirts?|dress|pants|blouse|top|skirt|underwear|bra)\b(?: off| away)?|"
                           r"\b(?:restrain|hold|pin|tie)\w* [^.]*?\b(?:remov|tak|pull)\w* (?:off )?(?:her|his|their|the \w+'s) (?:cloth(?:es|ing)|shirt|dress|pants|blouse|top|skirt|underwear|bra)\b|"
                           r"\b(?:cloth(?:es|ing)|shirts?|dress|pants|blouse|skirt) (?:is |are |being |are being |is being )?(?:torn|ripped|cut) off\b", re.I)


_HURTS_TOO = re.compile(r"\b(?:attack|punch|kick|slap|hit|beat|stab|shoot|chok|strangl|slam|knock|bit|throw|assault|whip)\w*\b", re.I)


def _gone(s):
    """PURE. Who is dead of it in a sentence with somebody in pieces, as whodoes.death says it, else None."""
    if not _DEAD_OF_IT.search(s) or not (_IN_PIECES.search(s) or re.search(r"\balive\b", s)) or _MAY_LOSE_IT.search(s) or whodoes.talks(s) or re.search(
            r"\b(?:zombies?|says?|threatens?|tries|blood\w*|cover\w*|remains|magic|trick|as though|as if|pretends?|dreams?|imagines?|fake|costume|drawing|painting|video|cartoon)\b", s):
        return None
    ns = [n for n in whodoes.named(whodoes.words(s)) if not n["own"]]
    owner = re.search(r"\b(?:half|part|top half|parts) of (an?|the|another) ((?:\w+ )??\w+)'s|\b(?:lower|bottom|top|upper) half of (an?|the|another) ((?:\w+ )??\w+)", s, re.I)
    he = re.search(r"\b(?:and|then|as|while|until) (he|she|they|it) ", s)
    torn = re.search(r"\b(?:tear|rip|blow|pull|cut|bite|chop|slice|split|saw)s? ((?:an?|the|another|two|three|several) (?:[\w-]+ )?\w+) (?:apart|in half|in two|to pieces|to shreds)\b", s, re.I)
    done = re.search(r"\b(?:is|are|been) (?:being )?(?:cut|blown|torn|ripped|knocked|chopped|shot|taken|bitten|eaten|pulled|sliced|split|sawn)\b|\bha(?:s|ve) (?:his|her|their|its)\b", s)
    if torn and whodoes.named(whodoes.words(torn.group(1))):
        who = torn.group(1)
    elif owner:
        who = " ".join(x for x in owner.groups() if x)
    elif he and len(ns) > 1 and _DEAD_OF_IT.search(s[he.start():]):
        who = next((n["who"] for n in reversed(whodoes.named(whodoes.words(s[:he.start()]))) if not n["own"]), None)
    elif len(whodoes.named(whodoes.words(s))) > 1 and not done and not re.search(r"\bmissing\b", s):
        return None                     # one does it to the other: whodoes.death knows who is who
    else:
        if ns and ns[0]["start"] > 2 and not re.search(r"\b(?:shown|seen|visible)\b", s):
            return None                 # somebody else stands first, whom the list of people does not know
        who = ns[0]["who"] if ns else (whodoes.whose_body(s) or "").split(" is ")[0].split(" are ")[0]
    who = who and re.sub(r"^(?:the|another) ", "a ", who, flags=re.I)
    return (None, who[:1].upper() + who[1:], "dies") if who and whodoes.named(whodoes.words(who)) else None


def _in_pieces(text, g):
    """PURE. A finished line below PG-13 with somebody in pieces in it, as who is hurt or dead; the line as it is where nobody
    is; None where nobody can be named. Clothes torn off somebody are never told."""
    t = text.rstrip(". ")
    if _CLOTHES_TORN.search(t) and not _MAY_LOSE_IT.search(t):
        cut = re.sub(r",? (?:and|while|as) (?:(?:he|she|they|\w+ \w+(?: \w+)?) )?(?:tears?|rips?|cuts?|tearing|ripping|cutting|yanks?) (?:off |away )?(?:[\w'-]+ ){0,4}?(?:cloth(?:es|ing)|shirts?|dress|pants|blouse|top|skirt|underwear|bra)(?: off| away)?$", "", t)
        t = cut if cut != t and not re.search(r"\b(?:restrain|hold|on top of|bed|table)\w*\b", cut) else ""
        return t + "." if t and not _CLOTHES_TORN.search(t) else None
    if g == SOFT:
        # What is left of "pulls a robot's arm off" when no part of a body may be named.
        t = re.sub(r"\b(?:pull|push|knock|rip|tear)(s?) ((?:an?|another|one|the) (?:\w+ )?robot(?: \w+)?) off$", r"break\1 \2", t)
        text = t + "."
    if not _IN_PIECES.search(t):
        return text
    ns = [n for n in whodoes.named(whodoes.words(t))]
    said = whodoes.talks(t) or (ns[0]["who"] if ns and ns[0]["start"] == 0 and re.search(r"^(?:[\w-]+ ){1,3}?(?:says?|talks?|jokes?|mentions?|refers?|threatens?|tells?|asks?)\b", t, re.I) else None)
    if said:
        return "%s %s about someone who %s." % (said, _verb(said, "talks", "talk"), "was killed" if g == PLAIN and _DEAD_OF_IT.search(t) else "was hurt")
    if _MAY_LOSE_IT.search(t):
        # A robot that does it to somebody alive is no toy that breaks.
        alive = [n for n in ns[1:] if not _MAY_LOSE_IT.search(n["who"])]
        if not (alive and _MAY_LOSE_IT.search(ns[0]["who"]) and not re.search(r"\b(?:robot\w*|dolls?|puppets?|insects?|toys?) (?:\w+ )?(?:m[ae]n|wom[ae]n)", t, re.I)):
            return text
    remains = re.sub(r"\bthe (?:\w+ )?remains of (an?|the|another) ", r"\1 dead ", re.sub(r"\b(an?|the|another) ((?:\w+ )??\w+)'s (?:\w+ )?remains\b", r"\1 dead \2", t, flags=re.I), flags=re.I)
    if re.search(r"\b(?:digs?|reach\w*) (?:in|inside|into)\b", t):
        return None
    if remains != t and g == PLAIN and not _IN_PIECES.search(remains):
        return re.sub(r"\ba (?=[aeiou])", "an ", remains[:1].upper() + remains[1:]).replace("dead dead", "dead") + "."
    if re.search(r"\bremains\b(?! (?:in|on|at|with|calm|still)\b)", t):
        return None
    m = re.match(r"^(.+?) (?:[^.]*? and )?(?:squish|squash|cut|rip|tear|pull|bite|knock|chop|slice)e?s (?:[\w'-]+ ){0,4}?(?:off (?:of )?|out of |from )?(an? |another |the |two |several )((?!(?:\w+ )?%s\b)(?:\w+ )??\w+)('s \w+(?: \w+)?)?" % _LOST_PART, t, re.I)
    dead = _gone(t)
    if dead:
        by = re.search(r" by (an? (?:\w+ )?\w+)$", t)
        if g == PLAIN and by and whodoes.named(whodoes.words(by.group(1))):
            return "%s %s killed by %s." % (dead[1], _are(dead[1]), by.group(1))
        if g == PLAIN and re.search(r"\bmissing\b", t):
            return "%s %s dead." % (dead[1], _are(dead[1]))
        return _end_of(dead, g, "hurt") + "."
    if ns and ns[0]["start"] == 0 and re.match(r"^(?:is|are) (?:\w+ )?(?:squish|squash|pierc|punctur|crush)", " ".join(x.w for x in whodoes.words(t)[ns[0]["end"]:])):
        return "%s %s %shurt." % (ns[0]["who"], _are(ns[0]["who"]), "badly " if g == PLAIN else "")
    if m and whodoes.named(whodoes.words(m.group(2) + m.group(3))) and ns and ns[0]["start"] == 0 and m.group(3).split()[-1].lower() not in ("own",):
        whom = whodoes.another(ns[0]["who"], (m.group(2) + m.group(3)).strip().lower())
        return "%s %s %s." % (ns[0]["who"], _verb(ns[0]["who"], "hurts", "hurt"), whom)
    if re.search(r"\b(?:squish|squash)e?s\b", t) and not whodoes.hurt(t):
        return None
    hurt = whodoes.hurt(t) or whodoes.whose_body(t) or ("%s %s hurt" % (ns[0]["who"], _are(ns[0]["who"])) if len(ns) == 1 and ns[0]["start"] < 6 else None)
    return re.sub(r" (is|are) hurt\.$", r" \1 badly hurt.", hurt + ".") if hurt and g == PLAIN and not re.search(r"\b(?:tooth|teeth)\b", t) else hurt + "." if hurt else None


def _finished(text, g, reasons=None):
    """PURE. _finish, and nobody in pieces below PG-13 (_in_pieces)."""
    done = _finish(text, g, reasons)
    if done is None or g == LITERAL:
        return done
    whole = _in_pieces(done, g)
    return done if whole == done else _finish(whole, g, reasons) if whole else None


def _finish(text, g, reasons=None):
    """PURE. A line as it goes on the screen, read once more: a sentence, and nothing in it that this level
    does not say. None where it is not one, or nothing is left.

    AT G IT IS TURNED ROUND (2026-12-29): what is done to somebody is told as who hurts whom, whatever the
    word for it, and any other word has to be one somebody has read (levelwords). The list of what a line
    must not have, below, always missed the next one."""
    body = any(r in describe.BODY_REASONS for r in reasons or ())
    text = whodoes.mend(text)
    text = text and re.sub(r"\bblood are\b", "blood is", re.sub(r"\band (?:drops|puts|throws|places|pulls|pushes|takes)$", "", text.rstrip(". ")).rstrip(" ,"))
    if text and g == SOFT and whodoes.a_noose(text):
        text = whodoes.hurt(text)
    if text and g == SOFT:
        text = whodoes.he_too(text)
        fight = whodoes.fight(text)
        if fight or whodoes.blows(text):
            text = fight or whodoes.hurt(text)
        elif _undresses(text):
            two = whodoes.named(whodoes.words(text)) if re.search(r"\bkiss", text) else []
            return None if len(two) != 2 else "%s kiss." % (whodoes.together(whodoes.words("%s and %s" % (two[0]["who"], whodoes.low(two[1]["who"]))), whodoes.named(
                whodoes.words("%s and %s" % (two[0]["who"], whodoes.low(two[1]["who"])))), 0, True) or ("%s and %s" % (two[0]["who"], whodoes.low(two[1]["who"])),))[0]
        elif body and ("shower" in text or "bath" in text) and " and " in text.split("shower")[0].split("bath")[0]:
            two = whodoes.together(whodoes.words(text), whodoes.named(whodoes.words(text)), 0, True)
            text = "%s are together" % two[0] if two and _are(two[0]) == "are" else None
    if text and g == PLAIN and whodoes.too_near(text):
        text = whodoes.hurt(text) or (None if whodoes.a_noose(text) else whodoes.whose_body(text))
    if text and g != LITERAL and (whodoes.stuck_in(text) or whodoes.runs_into(text) is not None):
        text = whodoes.runs_into(text) or whodoes.hurt(text)
        if text and whodoes.stuck_in(text):
            return None
    if not text or g != LITERAL and any(w in text for w in ("pulls them ", "pulls it up", "pull them ")) and body:
        return None
    text = whodoes.mend(text)
    if not text:
        return None
    text = whodoes.aside(text, _too_much(text, g, reasons)) if g != LITERAL else text
    cut = whodoes.shorter(text, _too_much(text, g, reasons), not body)
    text = cut if cut is None or cut == text else whodoes.mend(cut)
    text = _LEFT_HANGING.sub("", text) if text else text
    if text:
        text = _TOLD_WHAT.sub(lambda m: "%s to %s" % ({"tells": "talks", "tell": "talk", "telling": "talking"}[m.group(1).lower()], m.group(2)), text)
        text = _hurt_once(_WANTS_WITH.sub(r"\1", text))
    if text and text.endswith((" to put", " to put on", " puts on")):
        return None
    if text and (" kills " in text or "suicide" in text):        # how is what the level took out
        text = re.sub(r" by hurting (?:him|her|it)self$", "", text)
    if text and re.search(r"\bhas (?:his|her) arms,", text):
        return None
    # "scream as Shots are fired", "An explosions hurts": theirs, and seen only at the end.
    text = text and re.sub(r"\b(as|and|while|when|but|then) (Shots|Men|Women|People|Blood|Several|Two|Three|A|An|The|His|Her|He|She|They|Someone|Another)\b",
                           lambda m: m.group(1) + " " + m.group(2).lower(), text)
    text = text and re.sub(r"\b([Aa]n?) (explosion|gunshot|shot|bomb|car|fire)s (?=(?:hurts|hits|kills|is|has|goes)\b)", r"\1 \2 ", text)
    if text and g != LITERAL:
        text = re.sub(r"\bbegins? to explode(?: from the inside)?\b", "is badly hurt" if g == PLAIN else "is hurt", text)
    text = text and re.sub(r"\b(danc(?:es?|ing))(?: \w+ly)? and danc(?:es?|ing) (?=with\b)", r"\1 ", text)
    if text and re.match(r"^(?:an?|the|several|two|another) (?:\w+ )?\w+'s? \w+$", text, re.I):
        return None                     # "A man's hands"
    if not text or _HALF.search(text) or _NO_SENTENCE.search(text) or _NEVER_SAID[g].search(text):
        return None
    return text[:1].upper() + text[1:] + "."


def _worded(sentence, reasons, tier, banned):
    """PURE. (text, why): a sentence by the rules of one level (`line`)."""
    g = describe.grade(tier)
    s = _written(sentence)
    low = s.lower()
    words = set(w.strip("'") for w in re.findall(r"[a-z']+", low.replace("'s", "")))
    # A child in anything about a body: asked of what was WRITTEN, before any word of it goes.
    if words & describe.CHILD_WORDS and (
            any(r in describe.BODY_REASONS for r in reasons or ()) or words & describe.SMUT_WORDS
            or words & describe.PLAIN_BODY_WORDS or words & describe.WASHROOM_WORDS
            or _NOTHING.search(low)
            or re.search(r"\b(?:%s|sexual\w*|sex|dances? suggestively|bikinis?|swimsuits?)\b" % _NO_BODY, low)):
        return None, "names a child"
    s = whodoes.men_and_women(s)
    for a, b in _TYPOS:
        s = re.sub(a, b, s)
    s = re.sub(r"^(He|She)\b", lambda m: "A man" if m.group(1) == "He" else "A woman", s)
    if re.search(r"\bvideo game\b", s, re.I):
        s = "" if re.match(r"(?:an? )?(?:animated )?wom[ae]n\b", low) and re.search(r"\b(?:wears?|cleavage|bra|bikini|clothes|breasts?)\b", low) else "A man plays a video game"
    s = _nobodys(s)
    for pattern, new in _FIRST:
        s = " ".join(pattern.sub(new, s).split())
    for rule in (_sick, _sex, _drugs, _maimed, _dead, _blood):
        said = rule(s, g) if s else ""
        if said is not None:
            s = said
            break
    else:
        s = _other(plainly(s))
        if s and _NOTHING.search(s) and not describe._ACT.search(s):
            s = ""
    if s and g != LITERAL:
        s = whodoes.injected(s, "a shot" if g == PLAIN else "medicine")
        blade = whodoes.runs_into(s)
        if blade is not None:
            s = blade
        s = whodoes.himself(describe._their_own(whodoes.unstained(s)), g == SOFT)
        s = _held_back(s, g)
        for pattern, plain, soft in _LOWER:
            s = pattern.sub(plain if g == PLAIN else soft, s)
        if describe._ACT.search(s) or _BLOW.search(s):
            s = _AT.sub("", s)
    if s and g == SOFT and re.search(r"\b\w+s (?:him|her)self to commit suicide\b", low):
        s = "%s hurts %s" % (_person(s), _self(_person(s)))
    elif s and g == SOFT and " to commit suicide" in low and not _WANTS_IT.search(low) and not words & (whodoes._SAID | {"how", "ways", "demonstrates", "demonstrate"}):
        s = "%s %s to hurt %s" % (_person(s), _verb(_person(s), "wants", "want"), _self(_person(s)))
    if s and g == SOFT:
        for pattern, soft in _G_REST:
            s = " ".join(pattern.sub(soft, s).split())
    s = _other(" ".join(s.split()).strip(" ,"))
    if g == SOFT and any(r in describe.BODY_REASONS for r in reasons or ()) and re.search(r"\b(?:leash\w*|handcuff\w*|shackle\w*|chained)\b", s, re.I):
        return None, "not for a G edition"
    if not s or _HALF.search(s):
        return None, "says only what can be seen"
    if whodoes.only_a_picture(low, s.lower()):
        return None, "says only what can be seen"
    return describe.clean(s[:1].upper() + s[1:] + ".", reasons, banned, tier=tier)


# --- when it is said ---------------------------------------------------------------------------

# A TAG HAS CERTAINLY BEGUN this long after the start of its window: the slot (slotfit.SLOT_S),
# the pad (vidalign.PAD_S) and half of what the offset is known to. Said before that, a line can
# tell what the film has not come to yet.
BEGUN_S = 7.0
# What somebody IS, not what is done: said once a black screen. An act may come again, and does.
_IS_SO = re.compile(r"\b(?:has|have|(?:lies|lie)(?! still and do)|wears?|holds?|(?:is|are) (?:wounded|hurt(?! and do(?:es)? not)|bleeding|unconscious|"
                    r"dead|alone|gagged|(?:\w+ )?tied up|not moving))\b", re.I)


_LOVE = re.compile(r"\b(?:have sex|make love|kiss(?:es)?|are together|gagged|tied up)\b", re.I)


def _again(text, earlier, start, near):
    """PURE. Has a line of this black screen (`earlier`: [(frame, text)]) said this already?"""
    return any(describe.nothing_new(text, said) and (start - at < near or _IS_SO.search(text))
               for at, said in earlier)


# --- somebody young ------------------------------------------------------------------------------

# "He", "her" and "the man" go on into the next entry, which is six seconds later. So a scene of a body is asked about
# whoever is named this near to it, before or after.
NEAR_YOUNG_S = 30.0


def _told_of(moment, rows):
    """PURE. What VidAngel's people wrote of a moment: by the map's timeline, or what the moment itself carries. Of a word
    that is muted they wrote the word ("boy", "oh baby"), which names nobody: only a sentence counts there."""
    about = moment.get("vidangel") or {}
    if rows is None:
        said = [(None, d) for d in about.get("descriptions") or [] if isinstance(d, str) and d]
    else:
        tags = set(about.get("tags") or [])
        said = [(r, r["description"]) for r in rows if r.get("tag_id") in tags and r.get("description")] if tags else []
    return [(r, d) for r, d in said if moment.get("category") != "language" or len(d.split()) > 3]


def _of_a_body(moment):
    return moment.get("category") == "nudity" or captions.subject_of(moment) in describe.BODY_REASONS


def young(moments, rows=None):
    """PURE. Is somebody young in a scene of a body? ONE answer for one black screen, which is every moment in it
    (or for one moment), and nothing is said of it then, by VidAngel, by the model or by a voice.

    Decided 2026-12-29: whether somebody young is in it was asked of one sentence, and the next one says "he", "her" or
    "the man". Of 157,051 descriptions some 45 showed such a second sentence as if grown people were meant. So any sentence
    of any of them names the young one, and any other the love, the undressing, the bed or the body; a moment filed under
    sex or nudity is about a body by itself. With `rows` (the map's timeline) an entry near by counts too (NEAR_YOUNG_S).
    That another sentence is of grown people only does not matter: what is lost is small.

    False where nobody described anything."""
    moments = [moments] if isinstance(moments, dict) else list(moments or [])
    told = [(r, d) for m in moments for r, d in _told_of(m, rows)]
    body = any(_of_a_body(m) for m in moments)
    if (body or any(describe.about_a_body(d) for _r, d in told)) and any(describe.names_young(d) for _r, d in told):
        return True
    if not body or not rows:
        return False
    mine = set(t for m in moments if _of_a_body(m) for t in (m.get("vidangel") or {}).get("tags") or [])
    mine = [r for r in rows if r.get("tag_id") in mine and r.get("va_start") is not None]
    return any(any(r["va_start"] - m["va_end"] <= NEAR_YOUNG_S and m["va_start"] - r["va_end"] <= NEAR_YOUNG_S for m in mine)
               and describe.names_young(r["description"]) and (r.get("category") == "nudity" or describe.about_a_body(r["description"]))
               for r in rows if mine and r.get("description") and r.get("category") != "language" and r.get("va_start") is not None)


def child_hurt(moments, rows=None):
    """PURE. Is the abuse of a child marked in one of them? No picture of it is looked at, though what was written may be told."""
    return any(levels.CHILD in levels.floor({"description": d}) for m in moments for _r, d in _told_of(m, rows))


def quiet(tracks, moments, rows):
    """PURE. [(first frame, one after the last)] of the black screens `young` or `child_hurt` is true of."""
    by_id = dict((m.get("id"), m) for m in moments or [] if m.get("id"))
    if not any(_told_of(m, rows) for m in by_id.values()):
        return []
    out = []
    for a, b in describe.covered(tracks):
        here = [by_id[i] for i in (t.get("id") or t.get("moment") for t in tracks if int(t["start_frame"]) < b and int(t["end_frame"]) > a) if i in by_id]
        if young(here, rows) or child_hurt(here, rows):
            out.append((a, b))
    return out


_SHES = re.compile(r"\b(?:wom[ae]n|girls?|mothers?|she|her|nurse)\b", re.I)
_HES = re.compile(r"\b(?:m[ae]n|boys?|he|him|his)\b", re.I)
_EITHER = re.compile(r"\b(?:person|people|child|children|bab(?:y|ies)|someone|somebody|couple|%s)\b" % "|".join(sorted(whodoes.BEASTS, key=len, reverse=True)), re.I)
_NOT_WHOSE = frozenset("and as while with in on at to into onto from by off up down out over under until when then before after again but or across against through "
                       "around away back".split())


def _meant(text, before, shown):
    """PURE. "A cook hurts her", of a sentence whose "her" was named in one that is not `shown`: "a woman", or whoever the
    ones `before` it named last ("a teenage girl"). Where she stands on the screen already, "her" is right."""
    m = re.search(r"\b(?:him|her|his)\b", text)
    if not m:
        return text
    word, ahead = m.group(0), text[:m.start()]
    hers = word == "her"
    theirs = _SHES if hers else _HES
    lead = re.match(r"^(An? (?:\w+ )??(?:man|boy)) \w+s (?:\w+ )?$", ahead) if word == "him" else None
    if _EITHER.search(ahead) or theirs.search(ahead) and not lead or any(theirs.search(t) or _EITHER.search(t) for t in shown[-2:]
                                                                         if not (lead and t.startswith(lead.group(1)) and len(whodoes.named(whodoes.words(t))) < 2)):
        return text
    who = None
    for s in reversed(before):
        who = next((n["who"] for n in reversed(whodoes.named(whodoes.words(s))) if _are(n["who"]) == "is" and theirs.search(n["who"])
                    and not (lead and n["who"] == lead.group(1))), None)
        if who:
            break
    who = re.sub(r"^(?:the|one|another) ", "a ", whodoes.low(who or ("a woman" if hers else "a man")), flags=re.I)
    who = whodoes.another(lead.group(1), who) if lead else who
    after = re.match(r"^ ([\w-]+)", text[m.end():])
    whose = word == "his" or hers and after and after.group(1).lower() not in _NOT_WHOSE and not after.group(1).endswith("ly")
    return ahead + who + ("'s" if whose else "") + text[m.end():]


def lines(description, reasons=None, tier=None, banned=None):
    """PURE. [(text, why)]: everything one entry says at a level, a sentence at a time. Nothing at all where somebody young is
    in it and it is about a body (`young`)."""
    said = sentences(description)
    if describe.names_young(description) and (any(r in describe.BODY_REASONS for r in reasons or ()) or describe.about_a_body(description)):
        return [(None, "names a child") for _one in said]
    out = [line(one, reasons, tier, banned) for one in said]
    for i, (text, why) in enumerate(out):
        if text and i and re.search(r"\bhelps? a woman, who is hurt\b|\bhelps? a man, who is hurt\b", text) and not re.search(r"\b(?:wom[ae]n|an? (?:other )?man's|another man)\b", said[i]):
            # Out of "her arm": a girl, where it was a girl who was hurt.
            young = next((n["who"] for s in reversed(said[:i]) for n in reversed(whodoes.named(whodoes.words(s))) if _are(n["who"]) == "is" and re.search(r"girl|boy", n["who"])), None)
            if young and ("girl" in young) == ("a woman, who" in text):
                text = re.sub(r"\ba (?:woman|man), who", whodoes.low(young) + ", who", text)
                out[i] = (text, why)
        meant = _meant(text, said[:i], [t for t, _w in out[:i] if t]) if text and i else text
        if meant != text:
            meant, _why = describe.clean(meant, reasons, banned, tier=tier)
            if meant and not _NEVER_SAID[describe.grade(tier) if tier else LITERAL].search(meant):
                out[i] = (meant, "")
    return out


def asked(moments, rows, tier=None):
    """PURE. What `events` will word, a row a sentence and the reason of its scene, for linetime.py."""
    by_tag = dict((r.get("tag_id"), r["description"]) for r in rows or [] if r.get("description"))
    return [{"text": by_tag[tag], "reasons": [captions.subject_of(m)], "tier": tier, "theirs": True}
            for m in moments or [] for tag in (m.get("vidangel") or {}).get("tags") or [] if tag in by_tag]


def events(tracks, moments, rows, rate, tier=None, banned=None, busy=None):
    """PURE. What VidAngel says of each black screen, in time, one row a sentence, in film order.
    `rows` is the map's timeline (vidalign.timeline_rows). A row:
      stretch, until     the black screen it is in: its first frame and the one after its last
      from, to           the window of the tag it is of: while it lasts, what is DONE there is
                         VidAngel's to say (describe.notes)
      act                something is done there: a scene not filtered for a body, or one of love
      text, why          the line; None and the reason, for a sentence this level does not show or
                         has no time to read
      start_frame, end_frame, least     when a line is up, and the frame it can have been read by
    A tag nobody described is not in it at all.

    A line starts once its tag has certainly begun (BEGUN_S). Where the black screen ends before
    that is certain, or before there is time to read it, it starts as late as it can still be
    read. A tag's second sentence is of something later than its first, so they are spread over
    its window. Each is up for at most describe.MAX_SECONDS, one after another, and never before
    the reason above has been read. `busy(lo, hi)`: the characters of the film's own captions
    that are read, not heard, between two frames."""
    fps = describe._fps(rate)
    by_tag = dict((r.get("tag_id"), r) for r in rows or [] if r.get("description")
                  and r.get("local_start") is not None and r.get("local_end") is not None)
    if not by_tag or fps <= 0:
        return []
    by_id = dict((m.get("id"), m) for m in moments or [] if m.get("id"))
    said_above = captions.lines_for(tracks, moments, rate, tier=describe.reason_level(tier, banned))
    silent, out = quiet(tracks, moments, rows), []
    for a, b in describe.covered(tracks):
        reading = captions.read_seconds(describe.lead_chars(a, tracks, said_above))
        first = a + int(-(-reading * fps // 1))
        here, done = [], set()
        hush = any(lo == a for lo, _hi in silent)
        for t in tracks:
            if int(t["start_frame"]) >= b or int(t["end_frame"]) <= a:
                continue
            m = by_id.get(t.get("id") or t.get("moment"))
            if (m or {}).get("category") == "seen":
                continue                # the sentence says what is written, which is what is covered
            for tag in ((m or {}).get("vidangel") or {}).get("tags") or []:
                r = by_tag.get(tag)
                if r is None or tag in done:
                    continue
                done.add(tag)
                lo, hi = float(r["local_start"]) * fps, float(r["local_end"]) * fps
                # On a black screen with somebody young in a scene of a body, only what has nothing to do with one is said.
                said = lines(r["description"], [captions.subject_of(m)], tier, banned) if not hush or not (
                    _of_a_body(m) or describe.about_a_body(r["description"])) else [
                        (None, "names a child") for _one in sentences(r["description"])]
                begun = min(hi, lo + BEGUN_S * fps)
                for k, (text, why) in enumerate(said):
                    here.append({"stretch": a, "from": max(a, int(lo)), "to": min(b, int(hi)),
                                 "at": int(begun + (hi - begun) * k / len(said)),
                                 "text": text, "why": why, "reasons": [captions.subject_of(m)],
                                 "until": b,
                                 # Something is done here, whether or not this level says what.
                                 "act": captions.subject_of(m) not in describe.BODY_REASONS
                                 or bool(_LOVE.search(text or ""))})
        here.sort(key=lambda e: (e["at"], e["from"]))
        told, free = [], first
        for e in here:
            if not e["text"]:
                continue
            if _again(e["text"], told, e["at"], describe.REPEAT_SECONDS * fps):
                e["text"], e["why"] = None, "says nothing new"
                continue
            long_, step = int(describe.MAX_SECONDS * fps), max(1, int(fps))
            at = max(free, min(e["at"], b - int(describe.LEAST_SECONDS * fps)))
            read = int(busy(at, at + long_) or 0) if busy else 0
            # Under a talk that is read and not heard, the line waits for a gap in it.
            while read and at + step + long_ <= min(b, e["to"]) and \
                    captions.read_seconds(len(e["text"]) + read) > describe.MAX_SECONDS:
                at += step
                read = int(busy(at, at + long_) or 0)
            e["at"] = max(e["at"], at)
            if captions.read_seconds(len(e["text"]) + read) > describe.MAX_SECONDS:
                e["text"] = describe.fitted(e["text"], captions.chars_for(describe.MAX_SECONDS) - read)
                if not e["text"]:
                    e["why"] = "no time to read"
                    continue

            def need(text):
                return int(-(-max(describe.LEAST_SECONDS, captions.read_seconds(len(text) + read)) * fps // 1))
            start = max(free, min(e["at"], b - need(e["text"])))
            if start + need(e["text"]) > b:
                short = describe.fitted(e["text"], captions.chars_for((b - start) / fps) - read) \
                    if (b - start) / fps >= describe.LEAST_SECONDS else None
                if not short or start + need(short) > b:
                    e["text"], e["why"] = None, "no time to read"
                    continue
                e["text"] = short
            e["start_frame"], e["least"] = start, start + need(e["text"])
            free = e["least"]
            told.append((start, e["text"]))
        up = [e for e in here if e["text"]]
        for e, after in zip(up, up[1:] + [None]):
            e["end_frame"] = min(b, e["start_frame"] + int(describe.MAX_SECONDS * fps),
                                 after["start_frame"] if after else b)
        out.extend(here)
    for i, e in enumerate(out):
        e["id"] = "%s%04d" % (PREFIX, i + 1)
    return out


def digest(moments, rows):
    """PURE. What VidAngel says of these black screens, as a name for an edition to be known by
    (pass2.describing), or None where it says nothing: an edition made before there were any
    sentences keeps the name it has."""
    tags = set(t for m in moments or [] for t in (m.get("vidangel") or {}).get("tags") or [])
    said = sorted((str(r.get("tag_id")), r["description"]) for r in rows or []
                  if r.get("description") and r.get("tag_id") in tags)
    return hashlib.sha1(json.dumps(said).encode("utf-8")).hexdigest()[:10] if said else None
