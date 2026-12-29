"""Who does what to whom in one of VidAngel's sentences, read word by word.

WHY (2026-12-29, 500 worded sentences read by somebody who had not written the rules). told.py took the
first person a sentence names for the one it is about: a bloody creature and a man with a torch became "A
man has blood on him", and a threat was told as done. What a black screen says has to have happened, so
here a word like "dead" or "bloody" belongs to the name it stands beside, what is only said, tried or
threatened is not done, and where a sentence does not say who, nobody is named.

Everything is PURE and works on plain words. told.py words the lines; this only reads."""
import re

# Somebody need not be a man: a creature, a robot and a bird do things and have things done to them.
BEASTS = frozenset("""creature creatures monster monsters zombie zombies robot robots alien aliens ogre ogres dragon
dragons ghost ghosts demon demons vampire vampires werewolf werewolves dinosaur dinosaurs bird birds dog dogs
cat cats horse horses insect insects spider spiders rat rats snake snakes bear bears wolf wolves lion lions
shark sharks ape apes monkey monkeys skeleton skeletons troll trolls goblin goblins fish cow cows pig pigs
mouse mice rabbit rabbits chicken chickens deer goat goats sheep bull bulls elephant elephants animal
animals""".split())
ADULTS = frozenset("""man men woman women person people teenager teenagers soldier soldiers human humans comedian
comedians gentleman gentlemen doctor doctors nurse nurses dancer dancers body bodies character characters
someone somebody""".split())
YOUNG = frozenset("boy boys girl girls child children baby babies".split())
FOLK = BEASTS | ADULTS | YOUNG
CREATURES_OF_NATURE = BEASTS - frozenset("""creature creatures monster monsters zombie zombies robot robots alien aliens ogre ogres
ghost ghosts demon demons vampire vampires werewolf werewolves skeleton skeletons troll trolls goblin goblins""".split())
# "a dog collar", "a zombie mask": a thing, not somebody.
_THING_NEXT = frozenset("""collar costume mask suit web cage statue carcass food meat bone leash head part parts blood
trap skin fur sculpture figurine doll""".split())
_HOW_MANY = frozenset("""a an the one two three four five six several many some another other multiple numerous both
various no""".split())
# What can stand before a name without "a" in front ("Bloody dead men lie there").
_SUCH = frozenset("""dead bloody bloodied injured wounded bleeding unconscious hurt beaten bruised battered burned burnt
severed male female teenage young old elderly armed masked naked nude topless shirtless other human undead restrained
decapitated headless lifeless mutilated bloodstained giant small large""".split())
# Words that never stand between "a" and "man" in "a tall man".
_SMALL = frozenset("""of with on in at to from by as and or but who that which is are was were be been being has have
his her their its him them it he she they into onto over under against through while when after before then not up down
out off away back near behind around across himself herself themselves itself for""".split())
_MANY_ONE = frozenset("""men women people children gentlemen they mice wolves werewolves both feet teeth group crowd
couple pair number""".split())
# Where the name of a thing ends and what is said about it begins.
_NAME_ENDS = frozenset("""of with on in from at who that as under near inside covered wearing by to for being after
attached made lying sitting standing""".split())

# EVERY WAY ONE HURTS ANOTHER THAT VIDANGEL'S PEOPLE NAME.
_HURTING = """shoot stab strangle choke beat kill murder punch kick stomp strike attack slash hit bludgeon execute torture
assault slap club smash whip bite cut burn crush drown suffocate electrocute behead decapitate slice impale spear
headbutt head-butt elbow knee slam ram tackle throw shove rape hurt injure gouge snap rip break slit drag hang
smack thrash pummel trample poison lash batter eat devour maul scratch claw shock tase zap vaporize disintegrate
dismember mutilate pierce saw hack chop scalp skin brand scald sting clobber whack bash blast bomb flog lynch smother
squash flatten knock fling hurl toss tear squeeze torch swallow twist jab crack bust mow yank uppercut backhand nail staple engulf pulverize
swat force-feed body-slam bodyslam clothesline consume blow constrict""".split()
_DOUBLED = frozenset("stab slap club whip hit cut ram snap rip slit drag chop jab body-slam bodyslam swat".split())
_WENT = dict(zip("""shoot beat strike hit bite cut hurt throw break slit hang eat saw sting fling tear blow""".split(),
                 """shot beaten struck hit bitten cut hurt thrown broken slit hanged eaten sawed stung flung torn blown""".split()))


def form(base, ending):
    """PURE. "stab" with "ing" is "stabbing", "strangle" is "strangling"."""
    if ending == "s":
        return base + ("es" if base.endswith(("s", "x", "z", "ch", "sh")) else "s")
    return (base + base[-1] if base in _DOUBLED else base[:-1] if base.endswith("e") else base) + ending


DOES = frozenset(form(b, "s") for b in _HURTING)
DO = frozenset(_HURTING)
DONE_ = frozenset("beaten burned burnt hurt cut shot hanged".split())
DOING = frozenset(form(b, "ing") for b in _HURTING)
DONE = frozenset(_WENT.get(b) or form(b, "ed") for b in _HURTING) | frozenset(("hung", "blown", "engulfed", "harmed", "wounded"))
_BE = frozenset("is are gets get been being was were".split())
_BLOODY = frozenset("""bloody bloodied bleeding injured wounded bruised beaten hurt battered bloodstained blood-covered
blood-soaked blood-stained mangled burned burnt mutilated""".split())
_WOUND = frozenset("""blood bloody bloodied bleeding bleeds bleed wound wounds wounded injured injury injuries gash gashes
cut cuts bruise bruises bruised shrapnel bloodstained""".split())
# What only somebody says, wants or fears has not happened.
_NOT_DONE = frozenset("""speaks speak speaking begs beg begging pleads plead euphemism try tries trying attempt attempts attempting about prepare prepares preparing want wants plan plans
offer offers pretend pretends pretending talk talks talking say says saying joke jokes joking mention mentions mentioning
refer refers referring reference references discuss discusses discussing suggest suggests suggesting describe describes
describing tell tells telling ask asks asking imagine imagines dream dreams fantasy fantasizes almost nearly narrowly
fail fails avoid avoids misses dodges mimic mimics imitate imitates acting demonstrates warn warns implies implied
comment comments remark remarks story stories movie cartoon without threat threats""".split())
_THREATENS = frozenset("threatens threaten threatening threatened".split())


class Word(object):
    """One word of a sentence: as it is compared, whether it ends on "'s", whether a comma follows."""

    def __init__(self, token):
        bare = token.strip(",.;:!?\"()").lower()
        self.comma = token.endswith((",", ";"))
        self.own = bare.endswith(("'s", "s'"))
        self.w = bare[:-2] if bare.endswith("'s") else bare[:-1] if bare.endswith("s'") else bare


def words(s):
    return [Word(t) for t in (s or "").split() if t.strip(",.;:!?\"()")]


def plural(noun):
    """PURE. Is this word for more than one? By its ending, but for the words that only look it."""
    return noun in _MANY_ONE or len(noun) > 3 and noun.endswith("s") and not noun.endswith(
        ("'s", "ss", "us", "is", "as"))


def are(who):
    """PURE. "are" for more than one, "is" for one."""
    ws = [x.w for x in words(who)]
    if ws[-1:] == ["and"]:
        ws.pop()
    first = ws[1:2] if ws[:1] == ["the"] else ws[:1]
    if first and first[0] in ("two", "three", "four", "five", "several"):
        return "are"
    name = []
    for w in ws:
        if name and w in _NAME_ENDS:
            break
        name.append(w)
    return "are" if name and (plural(name[-1]) or "and" in ws) else "is"


def called(many, kind):
    """PURE. Somebody as they open a sentence: ("the", "man") is "A man", ("", "men") "Several men"."""
    if kind in ("body", "character", "someone", "somebody"):
        return "Someone"
    if kind in ("bodies", "characters"):
        return "Several people"
    if many in ("", "a", "an", "the", "another", "other", "no", "both", "multiple", "numerous", "various"):
        many = "several" if plural(kind) else "an" if kind[:1] in "aeiou" else "a"
    return many[:1].upper() + many[1:] + " " + kind


def named(ws):
    """PURE. Everybody a sentence names, in order: who ("A man"), kind ("man"), how ({"bloody"}: the words
    that stand before THIS one and nobody else), own ("a man's"), and the words it runs from and to."""
    out = []
    for k, x in enumerate(ws):
        if x.w not in FOLK:
            continue
        after = ws[k + 1] if k + 1 < len(ws) else None
        if after and not x.own and not x.comma and (after.w in FOLK or after.w in _THING_NEXT):
            continue        # "a baby boy", "a baby animal's paw", "a dog collar"
        i, how, many = k, [], ""
        while i > 0 and k - i < 5:
            before = ws[i - 1]
            if before.w in _HOW_MANY and not before.own:
                many = before.w if not many or many in ("other", "man") else many
                i -= 1
                if before.w in ("other", "one") and i > 0 and ws[i - 1].w in _HOW_MANY:
                    continue
                break
            if before.w in _SMALL and not (before.w == "and" and i > 1 and ws[i - 2].w in _SUCH) or before.own or before.w in FOLK and before.w not in (
                    "human", "baby", "animal", "zombie", "robot", "alien", "skeleton"):
                break
            how.append(before.w)
            i -= 1
        if many in ("a", "an", "another", "one") and plural(x.w) and x.w not in ("fish", "deer", "sheep"):
            many = ""       # "A storm throws sailors": the "a" is the storm's
        if many and any(w in DO or w in DOES for w in how) and not any(w in DONE_ for w in how):
            many = ""       # "Several storms knock sailors over"
        if not many:
            # Without "a" in front only what can be nothing else belongs to the name: "shoots men".
            i, how = k, []
            while i > 0 and (ws[i - 1].w in _SUCH or ws[i - 1].w == "and" and i > 1 and ws[i - 2].w in _SUCH):
                how.append(ws[i - 1].w)
                i -= 1
        if i > 2 and ws[i - 1].w == "of" and ws[i - 2].w in ("group", "crowd", "couple", "pair") and ws[i - 3].w == "a" and not many:
            many, i = "a %s of" % ws[i - 2].w, i - 3
        young = "teenage " if "teenage" in how else ""
        out.append({"who": called(many, x.w).replace(" " + x.w, " " + young + x.w) if young else called(many, x.w), "kind": x.w, "how": frozenset(how), "own": x.own, "start": i,
                    "end": k + 1})
    return out


_MORE = {"man": "men", "woman": "women", "person": "people", "child": "children", "baby": "babies", "mouse": "mice",
         "wolf": "wolves", "fish": "fish", "deer": "deer", "sheep": "sheep", "gentleman": "gentlemen"}


def low(who):
    return who[0].lower() + who[1:]


def another(by, whom):
    """PURE. Whom, beside who does it: a man and "a man" are a man and another man."""
    whom = low(whom)
    return "another " + whom.split(" ", 1)[1] if whom == low(by) and whom.startswith(("a ", "an ")) else whom


def verb(who, one, many):
    return many if are(who) == "are" else one


def together(ws, ns, at, doer=False):
    """PURE. Who is named at this very word, with whoever is joined to them by "and": (who, the word their
    names end at), or None. "A man shoots a man and a woman screams" shoots one: a name with a verb of its
    own is not joined, but for the ones who do it (`doer`)."""
    starts = dict((n["start"], n) for n in ns)
    n = starts.get(at)
    if not n:
        return None
    who, end = n["who"], n["end"]
    while not n["own"] and end < len(ws):
        i = end + 1 if ws[end].w == "and" else end if ws[end - 1].comma else None
        n2 = starts.get(i) if i is not None else None
        if not n2 or n2["own"]:
            break
        after = ws[n2["end"]].w if n2["end"] < len(ws) else ""
        if not doer and (after in _BE or after.endswith("s") and after not in _SMALL):
            break
        # "Several men and women", and not "Several men and several women".
        more = low(n2["who"])
        many = who.split(" ", 1)[0].lower() + " "
        more = more[len(many):] if many == "several " and more.startswith(many) else more
        two = more == low(who) and more.startswith(("a ", "an "))
        kind = n2["kind"]
        who = "Two " + who.split(" ", 1)[1][:-len(kind)] + _MORE.get(kind, kind + "s") if two else "%s and %s" % (who, more)
        end, n = n2["end"], n2
    return who, end


def not_done(ws, until=None):
    """PURE. Is what the sentence tells only said, tried, wanted or feared? Up to the word `until`."""
    ws = ws if until is None else ws[:until]
    return any(x.w in _NOT_DONE or x.w in _THREATENS for x in ws)


def threat(s):
    """PURE. "A guard threatens to cut off a thief's ear" is who threatens whom, at every level."""
    ws = words(s)
    ns = named(ws)
    k = next((i for i, x in enumerate(ws) if x.w in ("threatens", "threaten", "threatening")), None)
    by = together(ws, ns, 0, True) if k else None
    whom = next((n for n in ns if k is not None and n["start"] > k), None)
    if not by or not whom or by[1] > k:
        return None
    return "%s %s %s" % (by[0], verb(by[0], "threatens", "threaten"), another(by[0], whom["who"]))


# --- who is hurt, and by whom --------------------------------------------------------------------

_BETWEEN = frozenset("""then also repeatedly violently seen shown visibly being accidentally brutally fatally badly
severely very and tied up briefly is are has have been who suddenly quickly nearly several times""".split())
_AT = frozenset("at on into through off over down open against out up in onto".split())
_STANDS_OUT = frozenset("protruding sticking lodged embedded stuck impaled".split())
_OF_FOLK = frozenset("group crowd couple pair number one two three some many several body bodies".split())
_PARTS = frozenset("""head heads face faces chest chests neck necks throat throats stomach stomachs gut guts back backs leg
legs arm arms eye eyes mouth mouths chin hip hips torso torsos abdomen thigh thighs shoulder shoulders side hand hands foot
feet knee knees nose jaw rib ribs temple forehead groin behind bottom thumb thumbs ear ears finger fingers wrist wrists ankle
ankles skull skulls tooth teeth tongue toe toes nail nails fingernail fingernails lip lips cheek skin flesh bone bones spine
body bodies hair tail wing wings limb limbs elbow heart brain brains scalp
shin shins calf wound wounds injury buttocks breast breasts waist lap crotch""".split())


def _does_it(ws, k):
    """PURE. Is word `k` a hurting word and not a thing: "a burn", "his cuts", "with bites"?"""
    if ws[k].w in DOING:
        return True
    if ws[k].w.startswith("blow") and any(x.w in ("nose", "kiss", "kisses", "smoke", "horn", "whistle", "bubble", "bubbles", "candles",
                                                  "raspberry", "raspberries") for x in ws[k + 1:k + 4]):
        return False
    if k and ws[k].w == "bomb" and ws[k - 1].w not in FOLK:
        return False
    if k and ws[k].w == "burn" and ws[k - 1].w in ("rope", "friction", "carpet"):
        return False
    return (ws[k].w in DOES or ws[k].w in DO) and not ws[k].own and not (k and (ws[k - 1].own or ws[k - 1].w in _HOW_MANY - {
        "one", "both", "another"} | {"his", "her", "their", "its", "of", "with", "by", "from", "has", "have", "gets", "get", "visible"} | _BLOODY - {"hurt"}))


def _is_hurt(who):
    return "%s %s hurt" % (who, are(who))


def _of_nobody(ws, n):
    """PURE. An effigy OF a woman, a photo OF a man: not somebody."""
    i = n["start"]
    return i > 1 and ws[i - 1].w == "of" and ws[i - 2].w not in _OF_FOLK and ws[i - 2].w not in _PARTS


def _suffers(ws, n):
    """PURE. Is something done to this one: "is beaten", "'s arm is cut", "has a fork sticking out"?"""
    k = n["end"]
    if n["own"] and k < len(ws) and any(x.w in _WORN or x.w in _UNDER for x in ws[k:k + 2]):
        return False        # it is the pants that are torn
    if n["own"]:
        while k < len(ws) and k < n["end"] + 3 and ws[k].w not in _BE:
            k += 1
    rest = [x.w for x in ws[k:]]
    if not rest:
        return False
    if rest[0] in _BE or rest[0] in ("has", "have") and rest[1:2] == ["been"]:
        for w in rest[1:7]:
            if w in DONE:
                return True
            if w not in _BETWEEN:
                break
        if "burning" in rest[1:3] and (len(rest) < 4 or rest[rest.index("burning") + 1:][:1] in ([], ["in"], ["alive"], ["on"])):
            return True
        if any(w in _STANDS_OUT for w in rest[2:8]) and "with" in rest[1:4]:
            return True
        return " ".join(rest[1:4]).startswith(("on fire", "in flames", "covered in flames", "engulfed in", "run over", "set on fire"))
    if rest[0] in ("vaporizes", "disintegrates", "disintegrate") and k + 1 < len(ws) and ws[k + 1].w in _HOW_MANY:
        return False        # done to somebody else
    if rest[0] in ("explodes", "explode", "exploding", "combusts", "vaporizes", "disintegrates", "disintegrate") or rest[:2] in (
            ["blows", "up"], ["blow", "up"]) or rest[0] in _BE and "exploding" in rest[1:3]:
        return True
    if rest[0] in ("dies", "die", "drowns", "suffocates", "starves", "bleeds") and not any(
            x.w in _HOW_MANY for x in ws[k + 1:k + 2]):
        return True
    if rest[0] in ("catches", "catch") and "fire" in rest[1:4]:
        return True
    return rest[0] in ("with", "has", "have", "is", "are") and any(w in _STANDS_OUT for w in rest[1:7])


_LEAPS = frozenset("""throws throw throwing flings fling flinging hurls hurl hurling launches launch launching tosses toss
drops drop shakes shake drags drag pulls pull lifts lift""".split())


def _smothers(ws):
    """PURE. A bag over somebody's head."""
    all_ = [x.w for x in ws]
    return "bag" in all_ and any(w in all_ for w in ("head", "face", "heads")) and any(
        w in all_ for w in ("over", "covers", "cover", "around", "on"))


def _own_leg(ws, ns, k):
    """PURE. "Kicks her leg", "swings his foot", "scratches his nose": nobody is hurt by it."""
    if k + 2 < len(ws) and ws[k].w in ("bites", "biting") and ws[k + 1].w in ("his", "her") and ws[k + 2].w in ("hand", "finger", "thumb", "fist", "nails") \
            and len(ns) and ns[0]["kind"] in ("man", "woman", "boy", "girl") and (ns[0]["kind"] in ("man", "boy")) == (ws[k + 1].w == "his"):
        return True
    if k + 2 >= len(ws) or ws[k].w not in ("kicks", "kick", "kicking", "throws", "swings", "throwing", "scratches", "scratching", "snaps", "snapping"):
        return False
    if ws[k + 2].w not in ("leg", "legs", "foot", "feet", "heels", "arms", "fingers", "hair", "buttocks", "behind", "groin", "nose", "ear", "genitals", "crotch"):
        return False
    same = ns[0]["start"] == 0 and (ws[k + 1].w, ns[0]["kind"]) in (("her", "woman"), ("her", "girl"), ("his", "man"), ("his", "boy"))
    return ws[k + 1].w in ("his", "her", "their", "its") and (len(ns) == 1 or same and not any(0 < n["start"] < k for n in ns))


def _fire_or_fall(ws, ns, lead):
    """PURE. "Blows fire on a guard", "drops two guards from a roof": who is hurt by whom, or None."""
    for k in range(lead[1] if lead else 0, len(ws) - 2):
        w, then = ws[k].w, ws[k + 1].w
        if w in ("blows", "blow", "breathes", "breathe", "spits", "spit") and then == "fire" and ws[k + 2].w in ("on", "onto", "over", "at"):
            to = together(ws, ns, k + 3)
            if to and not ws[to[1] - 1].own:
                burns = ws[k + 2].w != "at" or any(x.w in ("fire", "flames", "burning", "burns", "burned", "engulfed") for x in ws[to[1]:])
                return "%s %s in danger" % (to[0], are(to[0])) if not burns else _is_hurt(to[0]) if not lead else "%s %s %s" % (
                    lead[0], verb(lead[0], "hurts", "hurt"), another(lead[0], to[0]))
        if w in ("drops", "drop") and lead:
            to = together(ws, ns, k + 1)
            if to and not ws[to[1] - 1].own and any(x.w in ("from", "off", "out") for x in ws[to[1]:to[1] + 1]) and any(
                    x.w in _HIGH for x in ws[to[1]:to[1] + 6]):
                return "%s %s %s" % (lead[0], verb(lead[0], "hurts", "hurt"), another(lead[0], to[0]))
    return None


_HIGH = frozenset("height heights roof rooftop building helicopter plane sky air cliff bridge ledge balcony window tower".split())


def hurt(s):
    """PURE. An act of violence as every level can say it, "A man hurts another man": who was hurt, and by
    whom, is the plot. None where the sentence does not say it plainly; a threat stays a threat."""
    ws = words(s)
    ns = named(ws)
    if not ns:
        return None
    if any(x.w in _THREATENS for x in ws):
        return threat(s)
    if not_done(ws) or any(x.w in ("fake", "umbilical", "newborn") for x in ws):
        return None
    if any(ws[i].w in ("bites", "bite", "biting", "cracks", "cracking") and any(x.w in ("knuckles", "lip", "lips", "fingertip", "nails", "fingernails", "tongue") or x.w == "fingers" and ws[i].w[0] == "c" for x in ws[i + 2:i + 4])
           and ws[i + 1].w in ("his", "her", "their", "its") for i in range(len(ws) - 2)):
        return None         # a bitten lip is nobody hurt
    lead = together(ws, ns, 0, True)
    for n in ns:
        if not _of_nobody(ws, n) and _suffers(ws, n):
            return _is_hurt(lead[0] if lead and lead[1] == n["end"] else n["who"])
    if _smothers(ws):
        whom = next((n for n in reversed(ns) if n["own"]), None)
        if whom and lead and whom["start"] >= lead[1]:
            return "%s %s %s" % (lead[0], verb(lead[0], "hurts", "hurt"), another(lead[0], whom["who"]))
        if whom:
            return _is_hurt(whom["who"])
    if ws[0].w in ("burns", "cuts", "bruises", "injuries", "wounds", "welts", "scratches") and ws[1:2] and ws[1].w in _BE | {"can"}:
        return _is_hurt(ns[0]["who"])
    if _fire_or_fall(ws, ns, lead):
        return _fire_or_fall(ws, ns, lead)
    for k, x in enumerate(ws):
        if _does_it(ws, k) and not _own_leg(ws, ns, k):
            got = _does(ws, ns, lead, k)
            if got:
                return got
        if x.w in ("sets", "set", "lights", "setting") and "fire" in [y.w for y in ws[k:]]:
            got = _does(ws, ns, lead, k)
            if got:
                return got
    n = next((n for n in ns if n["how"] & _BLOODY and not _of_nobody(ws, n)), None)
    return _is_hurt(n["who"]) if n else None


def _does(ws, ns, lead, k):
    """PURE. Of the hurting word `k`: "A man hurts another man", or None where it does not say who, or it is
    done to a thing."""
    before = [n for n in ns if n["end"] <= k and not _of_nobody(ws, n)]
    if ws[k].w in ("blow", "blows", "blowing") and k + 1 < len(ws) and ws[k + 1].w in _AT:
        return None
    by, him = None, lead[1] if lead else 0
    if before and not before[-1]["own"] and all(x.w in _BETWEEN for x in ws[before[-1]["end"]:k]):
        joined = lead and lead[1] == before[-1]["end"]
        if not ws[k - 1].w == "and":
            by, him = (lead[0], lead[1]) if joined else (before[-1]["who"], before[-1]["end"])
            for n in ns:
                all_ = together(ws, ns, n["start"], True)
                if all_ and all_[1] == him and are(all_[0]) == "are" and k + 1 < len(ws) and ws[k + 1].w == "their":
                    return _is_hurt(all_[0])    # "three sailors hit their heads"
    after = ws[k + 1].w if k + 1 < len(ws) else ""
    if by and ws[k].w in DOING and lead and him != lead[1] and after in ("him", "her", "them") and ws[k - 1].w not in ("is", "are"):
        # "rides into two guards knocking them over": it is he who knocks.
        return "%s %s %s" % (lead[0], verb(lead[0], "hurts", "hurt"), another(lead[0], by))
    if not by and lead and lead[1] <= k:
        by = lead[0]
    i = k + 1
    while i < len(ws) and i < k + 3 and ws[i].w in _AT and ws[i - 1].comma is False:
        i += 1
    # "the back of a man's head"
    if i + 2 < len(ws) and ws[i].w in ("the", "both", "one") and ws[i + 2].w == "of":
        i += 3
    to = together(ws, ns, i)
    if any(n["start"] == i and "dead" in n["how"] for n in ns):
        return None         # past being hurt
    if to and ws[to[1] - 1].own and to[1] < len(ws) and not any(
            x.w in _PARTS or x.w in _WORN or x.w in _PRIVATE for x in ws[to[1]:to[1] + 4]):
        return None         # "swallows a man's ring", "hits a man's gate"
    if ws[k].w.startswith("bit") and any(x.w in _PRIVATE for x in ws[k:k + 5]):
        return None
    if to and ws[k].w.startswith(("eat", "swallow", "bit")) and to[0].split()[-1] in ("insect", "insects", "bug", "bugs", "fish", "worm", "worms", "spider"):
        return None         # it is a meal
    if to:
        return "%s %s %s" % (by, verb(by, "hurts", "hurt"), another(by, to[0])) if by else _is_hurt(to[0])
    word = ws[i].w if i < len(ws) else ""
    # "sticks a fork into the cook's hand"; "shoots an arrow AT him" is danger.
    if by and word in _HOW_MANY | {"his", "her", "their"} and any(
            ws[k].w in (b, form(b, "s"), form(b, "ing")) for b in ("shoot", "stab", "jab", "bite", "slam", "smash", "twist", "tear")):
        j = next((j for j in range(i + 1, min(i + 9, len(ws))) if ws[j].w in ("into", "through", "in", "from", "onto", "against", "at", "on", "down")), None)
        if j and ws[j].w == "down" and j + 1 < len(ws) and ws[j + 1].w == "on":
            j += 1
        to = together(ws, ns, j + 1) if j and not any(x.w in ("and", "as", "while") for x in ws[i:j]) else None
        if to and (ws[j].w == "at" or ws[to[1] - 1].own or ws[j].w in ("into", "through", "on", "onto")):
            return "%s %s in danger" % (to[0], are(to[0])) if ws[j].w == "at" else "%s %s %s" % (
                by, verb(by, "hurts", "hurt"), another(by, to[0]))
    if not by or word not in ("him", "her", "them", "his", "their", "its", "himself", "herself", "themselves", "itself", "it"):
        return None
    if word.endswith(("self", "selves")) and ws[k].w in _LEAPS:
        return None         # "flings himself into the air" is a leap
    if word.endswith(("self", "selves")) and k and ws[k - 1].w == "to" and before and before[-1]["end"] == k - 1:
        by = before[-1]["who"]      # "makes a guard shoot himself"
    if word == "itself" and by.split()[-1] in ("man", "woman", "boy", "girl", "person"):
        return None
    if word.endswith(("self", "selves")):
        return "%s %s %s" % (by, verb(by, "hurts", "hurt"), word)
    if i + 1 < len(ws) and ws[i + 1].w == "own":
        return _is_hurt(by)
    theirs = word in ("his", "their", "its") or word == "her" and i + 1 < len(ws) and ws[i + 1].w not in _SMALL
    if theirs and not any(x.w in _PARTS or x.w in _PRIVATE for x in ws[i + 1:i + 4]):
        return None
    if word == "it" or word == "them" and any(x.w in _WORN for x in ws[:k]):
        return None
    others = [n["who"] for n in before if n["end"] != him and not (lead and him <= lead[1] and n["end"] <= lead[1])]
    if others:
        return "%s %s %s" % (by, verb(by, "hurts", "hurt"), another(by, others[-1]))
    if theirs:
        return _is_hurt(by)
    whom = {"him": "a man", "her": "a woman", "them": "several people"}[word]
    return "%s %s %s" % (by, verb(by, "hurts", "hurt"), another(by, whom))


# --- whose the blood is, and who is dead ------------------------------------------------------------

# What somebody does while they bleed that is done to nobody.
_ONLY_IS = frozenset("""is are has have lies lie sits sit stands stand walks walk looks look appears appear crawls crawl
bleeds bleed coughs cough spits spit gets get falls fall screams scream cries cry staggers stumbles limps wakes with
runs run""".split())


_UNDER = frozenset("bra bras underwear panties lingerie".split())
_WORN = frozenset("""clothes clothing shirt shirts pants dress jacket coat shoe shoes boot boots glove gloves hat helmet mask suit
uniform apron sleeve sleeves collar face-mask towel bandage bandages gown costume vest sweater jeans trousers socks sock""".split())


# Said at no level; a blow there is a blow.
_PRIVATE = frozenset("genital genitals genitalia crotch penis testicles privates".split())


def impaled(s):
    """PURE. "A sailor falls and is impaled on a hook": the sailor, where nobody else is named."""
    ws = words(s)
    ns = named(ws)
    said = " %s " % " ".join(x.w for x in ws)
    if len(ns) == 1 and ns[0]["start"] == 0 and not ns[0]["own"] and " impaled " in said and not not_done(ws) and not any(
            x.w in ("silhouette", "shadow", "drawing", "cartoon", "picture", "photo") for x in ws):
        return ns[0]["who"]
    return None


_LOOKS_AT = frozenset("look looks stare stares see sees watch watches find finds discover discovers notice notices examine examines "
                      "inspect inspects step steps slip slips walk walks swim swims point points".split())


def bleeder(s):
    """PURE. Whose the blood or the wound is: whoever the word stands beside, "Someone" where nobody is
    named, None where the sentence does not say or tells of something one does to another."""
    ws = words(s)
    ns = named(ws)
    if not ns:
        return "Someone"
    if not_done(ws) or any(x.w in ("fake", "umbilical", "newborn", "drinks", "drink", "drinking", "glass", "cup", "sample", "samples", "test", "tests", "testing", "donates", "transfusion", "vial", "vials", "bag", "bags") for x in ws):
        return None
    first = ns[0]
    if any(x.w in ("smears", "smear", "wipes", "washes", "cleans", "pours" if ws[0].w != "blood" else "smears", "paints", "tests", "smells", "licks", "tastes") for x in ws):
        return None         # it need not be their own
    if len(ns) == 1 and first["own"] and first["end"] < len(ws) and not first["how"] & _BLOODY and not any(
            x.w in _PARTS or x.w in _WORN or x.w in _WOUND for x in ws[first["end"]:first["end"] + 5]):
        return None         # blood on a girl's music box is not on the girl
    after = ws[first["end"]].w if first["end"] < len(ws) else ""
    if first["start"] == 0 and len(ns) == 1 and after in _LOOKS_AT and not any(
            x.w in ("his", "her", "their", "own", "from") or x.w.startswith("wound") for x in ws[first["end"]:]):
        return None         # "Two cooks look at blood in the sink"
    if first["start"] == 0 and not first["own"] and after.endswith("s") and after not in _ONLY_IS and (
            len(ns) > 1 or any(x.w == "own" for x in ws)):
        return None
    going = [x.w for x in ws[first["end"]:first["end"] + 3]]
    if first["start"] == 0 and len(ns) > 1 and going[:1] and going[0] in _BE and any(
            w.endswith("ing") and w not in ("bleeding", "lying", "standing", "sitting", "being", "coughing", "falling") for w in going[1:]):
        return None
    for n in ns:
        if n["how"] & _BLOODY:
            return n["who"]
    for i, n in enumerate(ns):
        stop = ns[i + 1]["start"] if i + 1 < len(ns) else len(ws)
        if any(x.w in _WOUND for x in ws[n["end"]:min(stop, n["end"] + 7)]):
            return (together(ws, ns, n["start"], True) or [n["who"]])[0]
    k = next((i for i, x in enumerate(ws) if x.w in _WOUND), None)
    for n in ns:
        if k is not None and k < n["start"] <= k + 8 and ws[n["start"] - 1].w in (
                "on", "over", "from", "down", "covers", "cover", "covering", "across", "around", "of", "in"):
            return n["who"]
    return ns[0]["who"] if len(ns) == 1 and not (ns[0]["start"] and ws[ns[0]["start"] - 1].w == "by") else None


def bleeders(s):
    """PURE. bleeder's answer, and both where two are named and the blood is on both: "a cook's face and a guard's hands",
    "the faces of a cook and a guard". Only what is somebody's, an "and" and "on" may stand between the two."""
    ws, who = words(s), bleeder(s)
    ns = named(ws)
    if who is None or who == "Someone" or len(ns) != 2 or any(are(n["who"]) == "are" for n in ns):
        return who
    a, b = ns
    if b["who"] == who and a["how"] & _BLOODY:
        return who
    between = [x.w for x in ws[a["end"]:b["start"]] if not (x.w in _PARTS or x.w in _WORN or x.w in ("on", "the", "his", "her"))]
    if between != ["and"] or a["start"] and ws[a["start"] - 1].w == "by" or b["how"] & _BLOODY and not a["how"] & _BLOODY and not b["own"]:
        return who
    after = ws[b["end"]].w if b["end"] < len(ws) else ""
    if not b["own"] and after.endswith("s") and after not in _SMALL and after not in _PARTS and after not in _WORN:
        return who          # "a cook's face and a guard screams"
    pair = words("%s and %s" % (a["who"], low(b["who"])))
    return (together(pair, named(pair), 0, True) or (who,))[0]


def on_a_thing(s):
    """PURE. Is what is "covered in blood" a thing: "opens a trunk and the inside is covered in blood"?"""
    ws = words(s)
    for k, x in enumerate(ws):
        if x.w in ("covered", "smeared", "splattered", "stained", "soaked", "filled") and k > 2 and ws[k - 1].w in _BE and any(
                y.w in ("blood", "bloody") for y in ws[k + 1:k + 4]):
            it, of = ws[k - 2].w, [y.w for y in ws[max(0, k - 5):k - 2]]
            return ("the" in of[-2:] or "a" in of[-2:] or "an" in of[-2:]) and it not in _ALSO_FOLK and it not in _PARTS and not any(
                y.own for y in ws[:k]) and not any(w in ("his", "her", "their", "on", "in", "at", "of", "with") for w in of) and "fake" not in [y.w for y in ws]
    return False


def lying(s):
    """PURE. (who, "dead" or "unconscious") of whoever the word stands beside, or None."""
    ws = words(s)
    ns = named(ws)
    for n in ns:
        out = n["how"] & frozenset(("dead", "unconscious"))
        if out and n["kind"] in ("body", "bodies"):
            # "the dead bodies of two animals", "a man's dead body"
            of = next((m for m in ns if m["start"] == n["end"] + 1 and ws[n["end"]].w == "of" or m["own"] and m["end"] == n["start"]), None)
            n = dict(of, how=n["how"]) if of else n
        if out:
            joined = together(ws, ns, n["start"], True)
            # "a dead man and woman" and "a dead man and a dead woman" are both dead; "dead cows and a farmer" are not.
            both = joined and joined[0] != n["who"] and (" and a" not in joined[0] or all(
                m["how"] & out for m in ns if n["start"] <= m["start"] and m["end"] <= joined[1]))
            return joined[0] if both else n["who"], "unconscious" if "unconscious" in out else "dead"
    for k, x in enumerate(ws):
        how = "dead" if x.w == "dead" else "unconscious" if x.w == "unconscious" or x.w == "passed" and [
            y.w for y in ws[k + 1:k + 2]] == ["out"] else None
        near = [n for n in ns if n["end"] <= k]
        if how and near and all(y.w in _BETWEEN or y.w in ("lies", "lie", "lying", "lays", "laying", "sits", "appears",
                                                           "appear", "body", "bodies", "to", "be", "found", "on", "the",
                                                           "ground", "floor") for y in ws[near[-1]["end"]:k]):
            return (together(ws, ns, 0, True) if ws and near[-1]["end"] == (together(ws, ns, 0, True) or (0, 0))[1]
                    else None or (near[-1]["who"],))[0], how
    return None


def dead_already(s):
    """PURE. Is the one it is done to dead: "cuts a dead goat in half"?"""
    ws = words(s)
    ns = named(ws)
    return bool(ns) and any("dead" in n["how"] for n in ns[1:]) and "dead" not in ns[0]["how"]


_CUTS = frozenset("""amputates severs saws chops decapitates beheads scalps skins dismembers mutilates disembowels castrates eats eat
kills kill explodes amputate sever saw chop decapitate behead scalp dismember severing sawing chopping decapitating beheading
amputating eating killing removes remove takes pulls pull carves carve carving slices slice hacks hack gouges tears rips rip blows blow""".split())


def cuts_somebody(s):
    """PURE. Does anybody do that here, or is it only there: "keeps his keys in a severed hand"?"""
    ws = words(s)
    return any(_does_it(ws, k) or x.w in _CUTS or x.w in _INTO_A_BODY for k, x in enumerate(ws))


def only_bones(s):
    """PURE. Bones, skin or flesh that are nobody's: "a cellar full of bones" is a place."""
    ws = words(s)
    at = [i for i, x in enumerate(ws) if x.w in ("bone", "bones", "skin", "flesh", "fur")]
    return bool(at) and not any(
        ws[i - k].own or ws[i - k].w in ("his", "her", "their", "its", "broken", "exposed", "to", "breaks", "snaps", "through")
        for i in at for k in (1, 2, 3) if i >= k) and not any(x.w in DONE or x.w in ("severed", "missing", "peels", "peel", "peeling", "peeled") for x in ws)


_MEANT = {"male": ("man", "men"), "female": ("woman", "women")}


def men_and_women(s):
    """PURE. VidAngel's "a female character and male character" as people: "a woman and a man"."""
    for a in (" whose body is off-screen", " who is off-screen", " off-screen", " off screen", " offscreen", " on-screen"):
        s = s.replace(a, "")
    ts = s.split()
    for i in range(1, len(ts)):
        if ts[i] == "references" and ts[i - 1].lower() in FOLK:
            ts[i] = "mentions"
    s = " ".join(ts)
    if s.lower().startswith("blood") and not named(words(s)):
        for a, b in ((" on his ", " on a man's "), (" on her ", " on a woman's "), (" down his ", " down a man's "), (" down her ", " down a woman's ")):
            s = s.replace(a, b, 1)
    for a, b in ((" genital area", " groin"), (" a multiple ", " several "), ("A baby animal's", "An animal's"),
                 (" a baby animal's", " an animal's"), (" bra and shorts", " bra"), (" into the side of a", " into a"),
                 (" against the side of a", " against a"), (" in the side of a ", " in a "), (" bra top", " bra"),
                 (" bra tops", " bras"), (" bullet hole", " bullet wound"), (" pubic area", " groin"), ("deceased ", "dead "), (" in body armor", ""), (" rib cage", " ribs"), ("is stepped on", "is crushed"), ("are stepped on", "are crushed"), ("him of the ", "him off the "), (" falls dead", " dies"), (" skin-tight ", " tight "), (" bunk bed ", " bunk "), ("'s body explodes", " explodes"), (" a women", " a woman"), ("An animals ", "An animal "), ("A creatures ", "A creature "), (" animals arm ", " animal's arm "), (" wearing body armor", ""), (" without clothes", ""), (" with no clothes on", ""), (" and scratches his buttocks", ""), (" and scratches his behind", ""), (" thong bikinis", " bikinis"), ("bloody-faced ", ""), (" on the side of an airplane", " on an airplane"), (" on the side of a ", " on a "), ("discuss on ", "discuss "), (" wrapped in towels and", ""), ("-shaped", "-like"), (" is see ", " is seen "),
                 (" on her hands and knees", ""), (" from the neck of ", " from "), (" in a bra and slip", " in her underwear"), (" on his hands and knees", ""), (" her clothed ", " her "), (" his clothed ", " his "), ("Deceased ", "Dead "),
                 (" the back of a ", " a "), (" the back of an ", " an "), (" the back of another ", " another "),
                 (" the side of a man's", " a man's"), (" the side of a woman's", " a woman's")):
        s = s.replace(a, b)
    # "a cook with a bloody face opens a shop": what he does is the news.
    for a in (" with a blood-covered face ", " with a bloody face ", " with blood on his face ", " with blood on her face "):
        k = s.find(a)
        if k > 0 and s[k + len(a):].split()[0] not in ("is", "are", "can", "looks", "and"):
            s = s[:k] + " " + s[k + len(a):]
    for a in ("fights", "fight", "fighting"):
        s = s.replace(a + " off ", a + " ")
    # Where the blood goes is no news of who did what: "A guard shoots a thief and blood runs down a door".
    for a in (" and blood ", ", blood ", " as blood ", " and his blood ", " and her blood ", " while blood ", " causing blood "):
        k = s.lower().find(a)
        if k > 0 and len(s[:k].split()) > 3 and "blood" not in s[:k].lower():
            s = s[:k].rstrip(",")
    out, ts = [], s.split()
    i = 0
    while i < len(ts):
        a, b = ts[i].lower(), ts[i + 1].lower() if i + 1 < len(ts) else ""
        stem = "characters" if b.startswith("characters") else "character" if b.startswith("character") else ""
        if a in _MEANT and b == "and" and [t.lower() for t in ts[i + 2:i + 3]][:1] in (["male"], ["female"]) and i + 3 < len(
                ts) and ts[i + 3].lower().startswith("character"):
            out.append(_MEANT[a][ts[i + 3].lower().startswith("characters") and not (out and out[-1].lower() in ("a", "an"))])
            i += 1
            continue
        if a in _MEANT and stem:
            kind = _MEANT[a][stem == "characters"]
            if out and out[-1].lower() == "and" and stem == "character":
                out.append("a")
            if out and out[-1].lower() == "an":
                out[-1] = out[-1][0]
            out.append(kind + b[len(stem):])
            i += 2
            continue
        out.append(ts[i])
        i += 1
    s = " ".join(out)
    return s[:1].upper() + s[1:]


# --- the finished line, read once more ---------------------------------------------------------------

_CANNOT_END = frozenset("""a an the and or but who whom whose which that is are was were be being been has have with without
of in on at to from by for as while when where his her their its another into onto near toward towards then these some
after before during about against around between through until because if so than he she they also like across
beside upon within what how why causing leading saying making several two three other only""".split())
_CLAUSE = frozenset("and while as then when before after but until".split())
# Where somebody is hurt may stay; which way they fly may not: "hurts him to the ground" is no sentence.
_PLACE = frozenset("""car elevator room house club restaurant garage kitchen bathroom bathtub street alley hallway forest
field river lake pool building office store bar school hospital fight crash accident explosion battle fire war cell prison
truck bus train boat ship plane helicopter tunnel cave castle church park desert jungle video dream flashback vision
storm flood ring arena bedroom bed parking hotel motel apartment warehouse factory barn tent village city town""".split())
_ONE_BY_ONE = frozenset("another a an the him her them his someone several two three".split())
_HURT_WORDS = frozenset("hurts hurt hurting".split())


_DO_TOO = frozenset("use make take hold pick lie sit stand rest kiss grab push pull carry fall run jump touch lift wrestle".split())
_MANY_DO = frozenset("flip crash collide fly roll slide drive ride swim float sink climb slip trip tumble chase explode burst spin".split())
_ONE_DOES = dict((form(b, "s"), b) for b in DO | _DO_TOO)
_NOT_AFTER_A_NAME = frozenset("""with by in on at from into onto over through against under around while as and then off across toward
towards until behind because when where""".split())


def _tidied(ts):
    """PURE. What a word taken out leaves standing: "screams from as", "while lying", "hurt as a trap"."""
    low_ = [_plain(t) for t in ts]
    ts = [t for i, t in enumerate(ts) if not (low_[i] in ("from", "in", "on", "at", "with", "of", "to") and i + 1 < len(ts)
                                              and low_[i + 1] in ("as", "while") and not t.endswith(","))]
    low_ = [_plain(t) for t in ts]
    if any(low_[i] in ("only", "partially") and low_[i + 1] in ("seen", "shown") for i in range(len(ts) - 1)):
        return None
    if " ".join(low_).endswith("are together talking"):
        ts = ts[:-3] + ["talk"]
        low_ = low_[:-3] + ["talk"]
    k = next((i for i in range(1, len(ts) - 3) if low_[i] in ("himself", "herself", "itself") and low_[i + 1] == "and"
              and low_[i + 3] in ("it", "them") and i + 4 == len(ts)), None)
    if k:
        ts, low_ = ts[:k + 1], low_[:k + 1]
    k = next((i for i in range(2, len(ts)) if low_[i] in ("fight", "fighting") and low_[i - 1] == "and" and low_[i - 2] in (
        "hit", "push", "punch", "kick", "shove", "grab", "slap", "hurt", "hitting", "pushing", "punching", "kicking")), None)
    if k:
        ts, low_ = ts[:k - 2] + ts[k:], low_[:k - 2] + low_[k:]
    if len(ts) > 3 and low_[-2] == "while" and low_[-1] in ("lying", "sitting", "standing", "laying"):
        ts, low_ = ts[:-2], low_[:-2]
    for i in range(len(ts) - 2):
        if low_[i] in ("is", "are") and low_[i + 1:i + 4] in (["on", "a", "shirt"], ["on", "a", "wall"]) and i + 4 == len(ts) and low_[i - 1] in FOLK:
            return None
        if low_[i] in ("is", "are") and low_[i + 1] in ("during", "after", "before", "because", "until"):
            return None
        if low_[i] in ("is", "are") and (low_[i + 1:i + 3] in (["visible", "top"], ["visible", "bra"])):
            return None
        if low_[i] in ("is", "are") and low_[i + 1] in ("shown", "seen") and not (
                low_[i + 2].endswith(("ing", "ed", "en")) or low_[i + 2] in _NOT_AFTER_A_NAME or low_[i + 2] in (
                    "inside", "outside", "near", "to", "up", "together", "alone", "lying", "caught", "close") or low_[i + 2] in DONE):
            return None
        if low_[i] == "hurt" and low_[i + 1] == "as" and low_[i + 2] in ("a", "an", "the", "part") and not any(
                w in FOLK for w in low_[i + 2:i + 6]):
            return ts[:i + 1]
    return ts


def _once(ts):
    """PURE. "another man and another man" are two men; "kicks him and stomps" stomps on nothing."""
    low_ = [_plain(t) for t in ts]
    for i in range(len(ts) - 4):
        if low_[i] == low_[i + 3] in ("another", "a", "an") and low_[i + 1] == low_[i + 4] in FOLK and low_[i + 2] == "and" \
                and not plural(low_[i + 1]) and i and not ts[i + 4].endswith("'s") and not (
                    i + 5 < len(ts) and low_[i + 5].endswith("s") and low_[i + 5] not in _SMALL) and low_[i - 1] in DOES | DO | DOING:
            return ts[:i] + ["two", _MORE.get(low_[i + 1], low_[i + 1] + "s") + ("," if ts[i + 4].endswith(",") else "")] + ts[i + 5:]
    if len(ts) > 5 and low_[-2] == "and" and low_[-1] in DOES and low_[-1] not in ("hurts", "breaks", "burns", "drowns", "suffocates", "chokes"):
        return ts[:-2]
    return ts


def _has_a_verb(ws, start, be):
    """PURE. Does anybody do anything from this word on: "on a sledge runs into a fence"?"""
    for i in range(start, len(ws)):
        w = ws[i].w
        if w in _BE | {"has", "have"} or be == "are" and (w in DO | _DO_TOO | _MANY_DO or w == "fight" and ws[i - 1].w not in _HOW_MANY | _SMALL):
            return True
        if w.endswith("s") and not ws[i].own and i > start and w not in _SMALL and ws[i - 1].w not in _HOW_MANY | _SMALL | {
                "metal", "wooden", "black", "white", "red", "large", "small"} and not w.endswith("ss"):
            return True
    return False


def _join(ts):
    return " ".join(ts).strip(" ,")


def _plain(token):
    return token.strip(",.;:!?\"()").lower()


def _clauses_end(ts, i):
    """PURE. The word a clause that goes on at `i` ends before: a comma, or "and", "while", "as"."""
    while i < len(ts):
        if _plain(ts[i]) == "and" and i + 1 < len(ts) and _plain(ts[i + 1]) in (
                "into", "onto", "through", "off", "over", "out", "down", "across", "against"):
            i += 1
            continue
        if _plain(ts[i]) == "and" and i + 3 == len(ts) and _plain(ts[i + 1]) in ("a", "an", "the", "his", "her") and _plain(ts[i + 2]) not in FOLK:
            return len(ts)      # "onto a table and the floor"
        if _plain(ts[i]) in _CLAUSE:
            return i
        if ts[i].endswith(","):
            return i + 1
        i += 1
    return i


def _nobodys(t):
    """PURE. "cook" of "cook's", "cooks" of "cooks'"; what stands behind it (a comma) stays."""
    return re.sub(r"['\u2019]s?(?=\W*$)", "", t)


def mend(text):
    """PURE. A finished line, put right where a word taken out of it left it no sentence; None where what
    is left cannot be one. Without its full stop."""
    ts = text.rstrip(".!? ").split()
    # VidAngel's own slip: "is punches another man".
    ts = [t for i, t in enumerate(ts) if not (_plain(t) in ("is", "are") and i + 2 < len(ts) and (
        _plain(ts[i + 1]) in DOES or _plain(ts[i + 1]) in _ONE_DOES)
                                              and _plain(ts[i + 2]) in _ONE_BY_ONE)]
    low_ = [_plain(t) for t in ts]
    if low_[-1:] == ["st"]:
        return None         # cut at the full stop of "St."
    # "he slowly is badly hurt", "his skin are sizzling", "kiss and lies", "kisses her together"
    ts = [t for i, t in enumerate(ts) if not (low_[i] in ("slowly", "suddenly", "quickly") and low_[i + 1:i + 2] == ["is"]
                                              or low_[i] == "together" and i == len(ts) - 1 and any(w.startswith("kiss") for w in low_))]
    low_ = [_plain(t) for t in ts]
    for i in range(1, len(ts) - 1):
        if low_[i] == "skin" and low_[i + 1] == "are":
            ts[i + 1] = "is"
        if low_[i - 1:i + 2] == ["kiss", "and", "lies"]:
            ts[i + 1] = "lie"
    # "holds a dead man, hurt," and "a man drop hurts another": what a word taken out left standing.
    ts = [t for i, t in enumerate(ts) if not (i and _plain(t) == "hurt" and ts[i - 1].endswith(",") and _plain(ts[i - 1]) not in ("is", "are"))
          and not (i + 1 < len(ts) and _plain(t) in ("drop", "body", "head", "karate", "roundhouse", "pistol") and not t.endswith(",")
                   and _plain(ts[i + 1]) in _HURT_WORDS)]
    # "is hurt's windshield", "causes him to is hurt", "with an and a rake"
    k = next((i for i, t in enumerate(ts) if i and t.lower() == "hurt's"), None)
    if k:
        ts[k:_clauses_end(ts, k + 1)] = ["hurt"]
    k = next((i for i in range(2, len(ts) - 1) if _plain(ts[i]) == "to" and _plain(ts[i + 1]) in ("is", "are")), None)
    if k:
        k = max([i for i in range(k) if _plain(ts[i]) in ("and", "as", "while") or ts[i].endswith(",") and i] or [0])
        if not k:
            return None
        ts = ts[:k + 1] if ts[k].endswith(",") else ts[:k]
    k = next((i for i in range(1, len(ts) - 1) if _plain(ts[i]) in ("a", "an") and _plain(ts[i + 1]) == "and"), None)
    if k:
        del ts[k:k + 2 if k + 2 < len(ts) and _plain(ts[k + 2]) in ("a", "an") else k + 1]
    # "punches the cook and face", of "the cook's ear and face".
    low_ = [_plain(t) for t in ts]
    k = next((i for i in range(2, len(ts) - 1) if low_[i] == "and" and low_[i + 1] in _PARTS and (low_[i - 1] in FOLK or low_[i - 1] in ("him", "her", "them"))
              and not ts[i - 1].endswith(("'s", "s'", ",")) and low_[i - 2] not in _BE), None)
    if k:
        end = ts[k + 1].endswith(",")
        del ts[k:k + 2]
        ts[k - 1] += "," if end else ""
    ts = _tidied(_once(ts))
    ws = words(" ".join(ts or []))
    if not ts or len(ws) != len(ts):
        return None
    ns = named(ws)
    lead = together(ws, ns, 0, True)
    # "A cook and drops a pan": what stood before the "and" is gone.
    if lead and lead[1] + 1 < len(ts) and ws[lead[1]].w == "and" and ws[lead[1] + 1].w not in (
            "groups", "crowds", "pieces", "parts", "bits", "birds", "vehicles", "cars", "objects") and not any(n["start"] == lead[1] + 1 for n in ns) \
            and ws[lead[1] + 1].w.endswith("s") and ws[lead[1] + 1].w not in _SMALL and ws[lead[1] + 1].w not in _HOW_MANY:
        del ts[lead[1]]
        ws = words(" ".join(ts))
        ns = named(ws)
        lead = together(ws, ns, 0, True)
    # Nobody is hurt in a direction, nor twice in one breath.
    # EVERY TURN goes on a word or takes something away, so four a word are plenty. A turn that did neither ("two
    # boys' heads", 2026-12-29) went round for good, and the film with it: past the count the line is left out.
    i, turns = 0, 4 * len(ts) + 8
    while i < len(ts):
        turns -= 1
        if turns < 0:
            return None
        if _plain(ts[i]) not in _HURT_WORDS:
            i += 1
            continue
        ws = words(" ".join(ts))
        to = together(ws, named(ws), i + 1)
        end = to[1] if to else i + 2 if i + 1 < len(ts) and _plain(ts[i + 1]) in (
            "him", "her", "them", "himself", "herself", "themselves", "itself") else i + 1
        if to and ws[end - 1].own:
            if end < len(ts) and ws[end].w in _PARTS:
                del ts[end]
            ts[end - 1] = _nobodys(ts[end - 1])
            continue
        if end == i + 1 and i + 1 < len(ts) and _plain(ts[i]) != "hurt":
            i += 1
            continue
        stop = end if ts[end - 1].endswith(",") else _clauses_end(ts, end)
        tail = [_plain(t) for t in ts[end:stop]]
        stays = tail[:1] and (tail[0] == "by" or tail[0] in ("in", "at", "inside", "outside", "near", "during")
                              and any(w in _PLACE for w in tail[1:5]))
        if tail and not stays:
            comma = ts[stop - 1].endswith(",")
            if any(w in ("causing", "causes", "forcing", "sending", "making", "that", "which") for w in tail):
                stop = len(ts)
                comma = False
            del ts[end:stop]
            if comma and end < len(ts):
                ts[end - 1] = ts[end - 1].rstrip(",") + ","
            continue
        # "hurts another man, hurts another man, and holds a rope"
        if to and end < len(ts) and ts[end - 1].endswith(",") and _plain(ts[end]) == _plain(ts[i]) and [_plain(t) for t in ts[end + 1:end + 1 + end - i - 1]] == [_plain(t) for t in ts[i + 1:end]]:
            del ts[end:end + end - i]
            continue
        # "hurts a man and hurts him"
        j = stop
        if [_plain(t) for t in ts[j:j + 2]] in (["hurts", "him"], ["hurts", "her"]) and ts[j - 1].endswith(","):
            last = ts[j + 1].endswith(",")
            del ts[j:j + 2]
            ts[j - 1] = ts[j - 1].rstrip(",") + ("," if last else "")
            continue
        if j + 1 < len(ts) and _plain(ts[j]) == "and" and _plain(ts[j + 1]) in ("hurts", "hurt", "hurting", "is", "are"):
            again = [_plain(t) for t in ts[j + 1:j + 3]]
            if again[0] in _HURT_WORDS and again[1:2] and again[1] in ("him", "her", "them", "himself", "herself") \
                    or again in (["is", "hurt"], ["are", "hurt"]) and end == i + 1:
                del ts[j:j + 3]
                continue
        # "hurts one man and hurts another man" is two men hurt.
        if j + 2 < len(ts) and _plain(ts[j]) == "and" and _plain(ts[j + 1]) == _plain(ts[i]) and to:
            ws = words(" ".join(ts))
            two = together(ws, named(ws), j + 2)
            if two and not ws[two[1] - 1].own:
                a, b = to[0].split(), two[0].split()
                kind = a[-1]
                if kind == b[-1] and kind in FOLK and not plural(kind) and len(a) == len(b) == 2:
                    ts[end - 2:two[1]] = ["two", _MORE.get(kind, kind + "s")]
                elif kind in ("men", "women") and _MORE.get(b[-1], b[-1]) == kind or b[-1] in ("men", "women") and _MORE.get(kind, kind) == b[-1]:
                    ts[end - len(a):two[1]] = ["several", b[-1] if b[-1] in ("men", "women") else kind]
                else:
                    del ts[j + 1]
                continue
        # "hurts two men and spoons", "hurts one man and one man"
        if to and j + 1 < len(ts) and _plain(ts[j]) == "and" and to[0].split()[-2:-1] and j == end:
            ws = words(" ".join(ts))
            whose = next((n["end"] for n in named(ws) if n["start"] == j + 1 and n["own"]), len(ws))
            if whose < len(ws) and ws[whose].w in _PARTS:       # "hurts two cooks and one cook's hand"
                ts[whose - 1] = _nobodys(ts[whose - 1]) + ("," if ts[whose].endswith(",") else "")
                del ts[whose]
                continue
            two = together(ws, named(ws), j + 1, True)
            if not two and _clauses_end(ts, j + 1) == j + 2 and _plain(ts[j + 1]) not in FOLK | DO | DOES and not _has_a_verb(ws, j, "is") \
                    and _plain(ts[j + 1]) not in ("falls", "fall", "runs", "leaves", "escapes", "laughs", "screams", "cries"):
                del ts[j:j + 2]
                continue
            if two and two[0].lower().split() == to[0].lower().split() and to[0].split()[0].lower() == "one" and to[0].split()[-1] in _MORE:
                ts[end - 2:two[1]] = ["two", _MORE[to[0].split()[-1]]]
                continue
        # "hurts another man and paint his door": no clause of this sentence.
        if j + 1 < len(ts) and _plain(ts[j]) == "and" and _plain(ts[i]) in ("hurts", "hurting") and not _plain(ts[j + 1]).endswith(("s", "ing")) \
                and _plain(ts[j + 1]) not in _HOW_MANY | FOLK | {"he", "she", "it", "they", "his", "her", "their", "then", "both", "the"}:
            del ts[j:_clauses_end(ts, j + 1)]
            continue
        # "A man hurts a guard and vanish": of a clause that was taken out before.
        if j + 1 < len(ts) and _plain(ts[j]) == "and" and _plain(ts[i]) == "hurts" and _plain(ts[j + 1]) in DO - DOES - {"hurt"}:
            del ts[j:_clauses_end(ts, j + 1)]
            continue
        i = stop
    # "A man hurts another man, and two men": what the two did is gone.
    k = next((i for i in range(len(ts) - 2, 0, -1) if _plain(ts[i]) == "and"), None)
    if k and ts[k - 1].endswith(",") and sum(t.endswith(",") for t in ts) == 1 and any(_plain(t) in _HURT_WORDS for t in ts[:k]):
        ws = words(" ".join(ts))
        two = together(ws, named(ws), k + 1, True)
        if two and two[1] == len(ws):
            del ts[k:]
    while ts and _plain(ts[-1]) in _CANNOT_END and not ("that" in [_plain(t) for t in ts] and _plain(ts[-1]) in ("from", "on", "onto", "in", "by") and len(ts) > 2
                                                        and _plain(ts[-2]) in ("hangs", "hang", "hanging", "holds", "holding", "stands", "sits", "sitting", "standing")) and " ".join(_plain(t) for t in ts[-2:]) not in (
            "hanging from", "each other", "one another", "come from", "comes from", "came from") and not (len(ts) > 2 and _plain(ts[-2]) in _HURT_WORDS and _plain(ts[-1]) == "her"):
        if _plain(ts[-1]) == "her" and len(ts) > 2:
            break
        ts.pop()
    if not ts:
        return None
    ts[-1] = ts[-1].rstrip(",")
    # "opens a door, hurts a man": the "and" went with the rest.
    # "hurts a woman and breaks it", "hurts a hurt animal", "hurts a man and send him flying"
    low_ = [_plain(t) for t in ts]
    if len(ts) > 4 and low_[-3] == "and" and low_[-1] in ("it", "them") and "hurts" in low_[:-3] and low_[-2] in DOES:
        ts, low_ = ts[:-3], low_[:-3]
    for i in range(1, len(ts) - 1):
        if low_[i] == "hurt" and low_[i - 1] in ("a", "an", "another", "the") and low_[i + 1] in FOLK and "hurts" in low_[:i]:
            del ts[i]
            break
    low_ = [_plain(t) for t in ts]
    for i in range(1, len(ts) - 1):
        if low_[i] == "and" and low_[i + 1] in ("send", "cause", "force", "make", "drag", "knock") and "hurts" in low_[:i]:
            ts[i + 1] = form(low_[i + 1], "s")
    k = max([i for i, t in enumerate(ts) if t.endswith(",")] or [0])
    if k and k + 1 < len(ts) and (_plain(ts[k + 1]) in ("hurts", "hurt", "falls", "is") or _plain(ts[k + 1]) in DOES
                                  or _plain(ts[k + 1]) in _ONE_DOES) and "and" not in [_plain(t) for t in ts[k:]]:
        ts[k:k + 1] = [ts[k].rstrip(","), "and"]
    for i in range(1, len(ts) - 1):
        if ts[i] == "are" and _plain(ts[i - 1]) in ("he", "she", "it") and (i < 2 or _plain(ts[i - 2]) != "and" or i > 4):
            ts[i] = "is"
    # "in bloody clothes" was news; "in clothes" is none.
    k = next((i for i in range(1, len(ts)) if _plain(ts[i]) in ("clothes", "clothing") and _plain(ts[i - 1]) in ("in", "with")), None)
    if k and k - 1 > 0:
        del ts[k - 1:k + 1]
    ts = [t for i, t in enumerate(ts) if not i or _plain(t) != _plain(ts[i - 1]) or _plain(t) in ("her", "that")]
    for i, t in enumerate(ts[:-1]):
        # The word after it may be another one now: "a rape case", "an assault case".
        if _plain(t) in ("a", "an") and _plain(ts[i + 1])[:1].isalpha():
            n = _plain(ts[i + 1])
            an = n[0] in "aeio" and not n.startswith(("one", "eu")) or n.startswith(("un", "um", "ul", "up", "hour", "honest", "heir"))\
                and not n.startswith(("uni", "unanim"))
            if (_plain(t) == "an") != an and not (n[0] == "u" and not an):
                ts[i] = t[0] + ("n" if an else "")
    for i in range(len(ts) - 1):
        n = _plain(ts[i + 1])
        if _plain(ts[i]) in ("several", "two", "three", "four", "many") and n in FOLK and not plural(n) and n not in _MORE.values() \
                and not (i + 2 < len(ts) and _plain(ts[i + 2]) in FOLK):
            ts[i + 1] = ts[i + 1].replace(n, _MORE.get(n, n + "s"))
    # One is, more are.
    ws = words(" ".join(ts))
    k = next((i for i, x in enumerate(ws[:12]) if x.w in ("is", "are")), None)
    if k:
        ns = named(ws)
        lead = together(ws, ns, 0, True)
        near = next((n for n in ns if n["end"] == k and not n["own"]), None)
        i = next((i for i in range(2, min(5, k)) if ws[i].w in ("with", "carrying", "containing")), None)
        if i and ws[0].w in ("a", "an", "one", "another") and not ws[i - 1].w.endswith("s") and " of " not in " ".join(ts[:i]) and not any(
                x.w in _BE or x.w in DOES or x.w in _ONE_DOES for x in ws[1:k]) and not any(x.w == "and" for x in ws[:i]):
            ts[k] = are(" ".join(ts[:i]))
        elif ws[k - 1].w in ("and", "or", "but", "other", "another", "one", "he", "she", "it", "they", "who", "that", "which", "there", "what", "this", "both"):
            pass
        elif near and not (lead and lead[1] == k):
            of = near["start"] > 1 and ws[near["start"] - 1].w == "of" and ws[near["start"] - 2].w not in _OF_FOLK
            both = near["start"] > 0 and ws[near["start"] - 1].w == "and"
            ts[k] = "are" if both else are(near["who"]) if not of else "are" if plural(ws[near["start"] - 2].w) else "is"
        elif lead and not ns[0]["own"]:
            ts[k] = are(lead[0])
        elif not any(x.w in _CLAUSE - {"and"} or x.w in DOES for x in ws[:k]):
            head = " ".join(ts[:k])
            if " of " in head and ws[0].w in ("a", "an") and ws[1].w not in ("group", "crowd", "couple", "pair", "number"):
                head = head.split(" of ")[0]
            if " of " in head and plural(ws[0].w):
                head = ws[0].w
            last = _plain(head.split()[-1])
            if not (last == "remains" or "remains of" in head):
                ts[k] = "are" if len(last) > 3 and last in ("skulls", "bones", "bodies", "skeletons") else are(head)
            else:
                ts[k] = "are"
    ns = named(ws)
    lead = together(ws, ns, 0, True)
    if lead and not ns[0]["own"]:
        if [x.w for x in ws[lead[1]:lead[1] + 1]] == ["then"] and lead[1] + 1 < len(ts):
            del ts[lead[1]]
            ws = words(" ".join(ts))
        rest = [x.w for x in ws[lead[1]:]]
        # Their own slips: "a man shoot several people", "two men stabs another man".
        if rest and are(lead[0]) == "is" and rest[0] in DO | _DO_TOO and rest[0] not in DONE:
            ts[lead[1]] = form(rest[0], "s")
        elif rest and are(lead[0]) == "are" and lead[0].split()[1] != "group" and rest[0] in _ONE_DOES:
            ts[lead[1]] = _ONE_DOES[rest[0]]
        if rest and rest[0] in ("hurting", "holding", "smoking", "drinking", "kissing", "lying", "sitting", "standing", "fighting") and not _has_a_verb(
                ws, lead[1] + 1, are(lead[0])):
            ts.insert(lead[1], are(lead[0]))
            ws = words(" ".join(ts))
            rest = [x.w for x in ws[lead[1]:]]
        if not rest or rest[0] in ("of", "or", "to", "for", "about") or rest[0] in _NOT_AFTER_A_NAME and not (
                rest[0] in ("with", "in", "on", "at", "from", "under", "behind", "inside") and _has_a_verb(ws, lead[1] + 1, are(lead[0]))) or (
                rest[0] == "hurt" and (are(lead[0]) == "is" or len(rest) == 1)):
            return None
    low_ = [x.w for x in ws]
    if low_[-1] == "broken" and "has" in low_[:-1]:
        return None
    # What a line without its last words cannot say.
    if low_[-1] == "hurt" and low_[-2] not in _BE | {"be", "both", "all", "lying", "badly", "lies", "lie", "not", "himself", "themselves", "seriously"}:
        return None
    if low_[-1] in ("either", "focused") or low_[-2:-1] == ["either"] or "focused" in low_ and "on" not in low_[low_.index("focused"):][1:2]:
        return None
    if low_[-2:] in (["his", "hand"], ["her", "hand"]) and low_[-3] in ("holds", "hold") and len(low_) < 6:
        return None
    for i in range(1, len(low_) - 2):
        if low_[i] in _BE and low_[i + 1] in ("shown", "seen", "visible") and low_[i + 2] == "and" and low_[i + 3:i + 4] in (["a"], ["an"]):
            return None
    if "hurting" in low_ and low_[-1] in ("herself", "himself", "itself") and lead and low_[lead[1]:lead[1] + 1] == ["has"]:
        return "%s is hurt" % lead[0]
    if len(low_) in (5, 6) and low_[0] in ("a", "an", "the") and low_[2] == "of" and low_[3] in ("a", "an", "the", "several", "two"):
        return None         # "A drawing of a guard"
    if low_[-1] in ("hand", "hands", "palm", "palms", "finger", "fingers", "mouth", "tongue") and low_[-2] in ("his", "her", "their", "its") and any(
            w in ("runs", "run", "running", "moves", "move", "moving", "puts", "put", "places", "place", "placing", "clamps", "covers", "presses", "sticks", "slams", "slam", "slides", "rubs") for w in low_[-4:-2]):
        return None
    if low_[0] in ("in", "on", "at", "under", "behind", "during", "inside", "after", "as", "while") and not any(t.endswith(",") for t in ts) and not any(
            w in _BE | {"has", "have"} or w in DOES or w in _ONE_DOES or w.endswith("s") and w not in _SMALL for w in low_[2:]):
        return None
    for i in range(3, len(low_) - 1):
        if low_[i] == "by" and low_[i + 1] in ("hurting", "being") and any(w in _HURT_WORDS for w in low_[:i]):
            ts, low_ = ts[:i], low_[:i]
            break
    if low_[-1] in _PARTS and (low_[-4:-1] == ["each", "other", "and"] or low_[-4:-1] == ["one", "another", "and"]):
        ts, low_ = ts[:-2], low_[:-2]
    if lead and low_[lead[1]:lead[1] + 1] in (["has"], ["have"]) and any(n["start"] == lead[1] + 1 and n["end"] == len(low_) and not n["how"] for n in named(ws)):
        return None         # "has another man" in what?
    if low_[-2:] == ["are", "bikinis"]:
        return None
    if low_[-1] == "head" and low_[-3:-2] and low_[-3] in ("lies", "lays", "rests", "lay", "rest", "leans"):
        return None
    if low_[-1] in ("visible", "clothed") and len(low_) < 6:
        return None
    if low_[-3:] in (["is", "in", "danger"], ["are", "in", "danger"]) and not any(w in FOLK for w in low_[:-3]):
        return None
    if low_[-1] in ("loaded", "filled", "dipped", "tied", "either") and low_[-2] not in _BE:
        ts, low_ = ts[:-1], low_[:-1]
    if len(low_) > 4 and low_[-2] == "and" and low_[-3] != "bow" and low_[-1] in ("arrow", "arrows", "bow", "holds", "sword", "shield", "knife"):
        ts, low_ = ts[:-2], low_[:-2]
    if any(ws[i].own and ws[i + 1].w == "hurt" for i in range(len(ws) - 1)):
        return None
    if lead and low_[lead[1]:] and low_[lead[1]] == "wearing" and lead[1] + 3 > len(low_):
        return None         # "Several women wearing tops"
    for a, b in zip(low_, low_[1:] + [""]):
        # A thing that was done, turned into a word that is only felt: "mentions hurt", "a reference to hurt".
        if a in ("mentions", "mention", "to", "about", "of", "a", "the") and b == "hurt" and (
                a not in ("to", "a", "the") or low_.index(b) + 1 == len(low_) or low_[low_.index(b) + 1] in ("is", "on", "in", "are")):
            return None
        if a in ("a", "an", "the", "another") and b == "hurt" and low_[low_.index(b) + 1:low_.index(b) + 2] and low_[low_.index(b) + 1] not in FOLK:
            return None
        if a in ("him", "them") and b == "of":
            return None
        if a in ("his", "her", "its", "their") and b == "hurt" and not (low_.index(b) + 1 < len(low_) and low_[low_.index(b) + 1] in _PARTS):
            return None
    if low_[-1] in ("stepped", "wrapped", "attached", "steps") and low_[-2] not in ("the", "of", "some", "stone") or low_[-2:-1] and low_[-2] == "and" and low_[-1] in ("puts", "sticks"):
        k = max([i for i, w in enumerate(low_) if w in ("and", "as", "while")] or [0])
        if k < 3 or "wrapped" in low_[:k]:
            return None
        ts = ts[:k]
    return _join(ts) if _hurts_right(ts) else None


# Somebody too, though no list of people names them.
_ALSO_FOLK = FOLK | frozenset("""witch witches wizard figure figures wife husband passenger passengers driver drivers rider riders guard
guards other others mother father son daughter brother sister friend crowd audience someone somebody people everyone""".split())


def _hurts_right(ts):
    """PURE. The last look: whoever "hurts" hurts somebody, and whoever "is hurt" is somebody."""
    ws = words(" ".join(ts))
    ns = named(ws)
    at = set(n["start"] for n in ns)
    for i, x in enumerate(ws):
        if x.w not in _HURT_WORDS:
            continue
        near = [y.w for y in ws[max(0, i - 3):i]]
        done = any(w in _BE | {"been", "be", "being", "gets", "get", "badly", "lies", "lie"} for w in (near if near[-1:] == ["and"] else near[-2:]))
        if x.w == "hurts" or x.w == "hurting" and not (near[-1:] == ["being"]) or x.w == "hurt" and not done:
            after = ws[i + 1].w if i + 1 < len(ws) else ""
            if i + 1 not in at and after not in ("him", "her", "them", "himself", "herself", "themselves", "itself", "someone", "people", "each", "one", "others",
                                                "everyone", "somebody", "whoever", "it") and not any(
                    y.w in _ALSO_FOLK for y in ws[i + 1:i + 6]) and not (x.w == "hurt" and (near[-1:] == ["a"] or not near or after in _ALSO_FOLK)):
                return False
        elif x.w == "hurt" and i > 1 and done and not any(y.w in _ALSO_FOLK or y.w in ("he", "she", "they", "someone", "who", "somebody", "it", "people", "everyone", "others", "another", "one")
                                                           for y in ws[:i]):
            return False
    return True


# --- a line made shorter, or told as who was hurt ------------------------------------------------------

_BREAKS_OFF = frozenset("""with by in on at from into onto over through against under around near while as and then after
before during out off across toward towards until behind inside outside beneath underneath between beside along above because
when where so""".split())
# What somebody can simply do, with nothing after it.
_ON_ITS_OWN = frozenset("""falls fall falling runs run running jumps jump jumping screams scream screaming cries cry crying
rolls roll crashes crash dances dance dancing swims swim swimming lands land explodes explode sleeps sleep sleeping walks
walk walking wrestle wrestles wrestling struggles struggle struggling collapses collapse faints faint trips trip slips slip
tumbles tumble flies fly climbs climb fights fight fighting kiss kisses kissing hug hugs embrace eats eat drinks drink
drives drive rides ride escapes escape hides hide spins spin bounces bounce laughs laugh smokes smoke smoking
yells yell shouts shout sings sing floats float crawls crawl hangs hang hanging sits stands sit stand lies lie rests
together away down up back apart alone unconscious still open fire""".split())
_LEFT_OPEN = frozenset("""tries try trying wants want threatens threaten pretends pretend refuses attempts attempt appears seems
about begins begin starts start continues going""".split())
_NOT_HIMSELF = frozenset("""throw toss fling stick squeeze kick drag hang snap eat bite knock swallow hurl shove flatten brand tear
smack slap club shake""".split())
_KEEPS_ITS_NAME = frozenset("cut burn shoot stab injure scald sting shock scratch hurt".split())
_SELF = {"his": "himself", "her": "herself", "their": "themselves", "its": "itself"}


# After these somebody can stand for a part of them: "lands on a man's head", "holds a man's arm".
_AT_HIM = frozenset("""on at over against around onto toward towards near by to grabs grab grabbing kisses kiss kissing holds hold
holding pushes push pushing pulls pull pulling touches touch hurts hurt hurting hits hit""".split())
_NEEDS_A_PLACE = frozenset("puts put places place forces force sets lays sticks stick presses press shoves shove".split())


def _without_the_part(ts, too_much):
    """PURE. "A shelf drops on a cook's head" is "A shelf drops on a cook" where a head is too much."""
    ws = words(" ".join(ts))
    if len(ws) != len(ts):
        return ts
    for i, x in enumerate(ws):
        if x.own and x.w in FOLK:
            j = next((j for j in (i + 1, i + 2) if j < len(ws) and ws[j].w in _PARTS), None)
            k = next((n["start"] for n in named(ws) if n["end"] == i + 1), i)
            on = ws[k - 1].w if k else ""
            if on not in _AT_HIM:
                continue
            if j and too_much(ws[j].w) and not (j + 2 < len(ws) and ws[j + 1].w == "and" and ws[j + 2].w in _PARTS):
                rest = ts[j + 1:]
                if "it" in rest and rest.index("it") and _plain(rest[rest.index("it") - 1]) in DOES | set(_ONE_DOES):
                    rest = rest[:rest.index("it")] + ["her" if x.w in ("woman", "girl") else "him"] + rest[rest.index("it") + 1:]
                comma = "," if ts[j].endswith(",") else ""
                return _without_the_part(ts[:i] + [ts[i].replace("'s", "").replace("s'", "s") + comma] + rest, too_much)
    return ts


def shorter(text, too_much, parts_go=False):
    """PURE. The line up to what this level does not say, where that leaves a sentence: "A man grabs another
    man by the throat" is "A man grabs another man". None where it does not. `too_much(word)`."""
    ts = text.rstrip(".!? ").split()
    if parts_go:
        ts = _without_the_part(ts, too_much)
        text = " ".join(ts)
    ws = words(text)
    if len(ws) != len(ts):
        return None
    bad = next((i for i, x in enumerate(ws) if too_much(x.w)), None)
    if bad is None:
        return text
    lead = together(ws, named(ws), 0, True)
    first = lead[1] if lead else 1
    # "and" may stand inside what is not said: "his head and his leg".
    cut = next((i for i in range(bad, first, -1) if ws[i].w in _BREAKS_OFF or ws[i].w == "that" and any(
        x.w in ("tells", "tell", "telling") for x in ws[first:i])), None)
    while cut and ws[cut - 1].w in _BREAKS_OFF:
        cut -= 1
    if cut and cut < bad and ws[cut].w in ("out", "off") and ws[cut + 1].w in _BREAKS_OFF:
        cut += 1            # "sticks his tongue out at", "takes off with"
    if not cut or cut <= first:
        return None
    last = ws[cut - 1].w
    left = [x.w for x in ws[first:cut]]
    if any(w in _LEFT_OPEN for w in left) or "of" in left[-1:]:
        return None
    if (len(left) == 1 or not lead and len(left) < 4) and last not in _ON_ITS_OWN and last not in DONE:
        return None
    if left[0] in _NEEDS_A_PLACE and not any(w in _BREAKS_OFF for w in left):
        return None
    if left[0] in ("hangs", "hang") and (len(left) == 1 or left[1] not in _BREAKS_OFF | _AT | {"upside", "by"}):
        return None         # "hangs food" of "from his nose"; and "A man hangs" would be another thing
    k = max([i for i, w in enumerate(left[:-1]) if w in ("and", "then")] or [0])
    if k and left[k + 1] in _NEEDS_A_PLACE and not any(w in _BREAKS_OFF for w in left[k + 1:]):
        cut = first + k     # "holds a cook and puts a towel"
    if left[0] in ("is", "are") and len(left) == 2 and last not in DONE and last not in _ON_ITS_OWN and not last.endswith("ed"):
        return None
    return _join(ts[:cut])


def himself(s, soft):
    """PURE. "A cook burns his hand on a stove" without the hand: "A cook burns himself on a stove"; and "hurts
    himself" where the word would not carry it ("breaks himself"), or `soft`."""
    ts = s.split()
    ws = words(s)
    ns = named(ws)
    lead = together(ws, ns, 0, True)
    if len(ws) != len(ts) or not lead or not_done(ws):
        return s
    for k, x in enumerate(ws):
        if not _does_it(ws, k) or k < lead[1]:
            continue
        # "makes a cook hit her head": it is her own.
        made = ws[k - 1].w == "by" or ws[k - 1].w == "to" and any(n["end"] == k - 1 for n in ns)
        begins = ws[k - 1].w == "to" and ws[k - 2].w in ("begins", "begin", "starts", "start", "tries", "try", "attempts", "attempt", "continues", "continue")
        if not made and (any(lead[1] <= n["start"] < k for n in ns) or ws[k - 1].w == "to" and not begins):
            continue
        base = next((b for b in _HURTING if x.w in (b, form(b, "s"), form(b, "ing"))), "")
        i = k + 1
        while i < len(ws) and i < k + 3 and ws[i].w in _AT:
            i += 1
        if i >= len(ws) or ws[i].w not in _SELF or base in _NOT_HIMSELF or ws[i].w != "their" and are(lead[0]) == "are":
            continue
        part = next((j for j in range(i + 1, min(i + 4, len(ws))) if ws[j].w in _PARTS and not ws[j].own), None)
        if part and any(x.w in _SMALL or x.w in _HOW_MANY for x in ws[i + 1:part]):
            continue        # "stabs her in the leg" is another one's leg
        if part is None or any(k < n["start"] <= part for n in ns):
            continue
        at = next((n for n in ns if n["start"] == part + 2), None)
        if at and at["own"] and ws[part + 1].w in ("against", "into", "on") and lead:
            # "slams its head against the other goat's side"
            return "%s %s %s" % (lead[0], verb(lead[0], "hurts", "hurt"), another(lead[0], at["who"]))
        him = named(words(lead[0]))[0]["kind"] if named(words(lead[0])) and "kind" in named(words(lead[0]))[0] else lead[0].split()[-1]
        if ws[i].w == "her" and him in ("man", "boy") or ws[i].w == "his" and him in ("woman", "girl"):
            return "%s hurts %s" % (lead[0], "a woman" if ws[i].w == "her" else "a man")
        does = x.w if base in _KEEPS_ITS_NAME and not soft else "hurt" + (
            "s" if x.w in DOES and x.w not in DO else "ing" if x.w in DOING else "")
        return " ".join(ts[:k] + [does, _SELF[ws[i].w]] + ts[part + 1:])
    return s


def blows(s):
    """PURE. Does a line still name something done to somebody by its own word? "Hurts" is nobody's."""
    ws = words(s)
    ns = named(ws)
    lead = together(ws, ns, 0, True)
    if "fire" in [x.w for x in ws] and any(
            x.w in ("sets", "set", "setting", "lights", "lighting") and _does(ws, ns, lead, k) for k, x in enumerate(ws)):
        return True
    if _smothers(ws) and any(n["own"] for n in ns) or ws[0].w in ("burns", "cuts") and ns or _fire_or_fall(ws, ns, lead):
        return True
    if any(_suffers(ws, n) and not any(x.w == "hurt" for x in ws[n["end"]:n["end"] + 5]) for n in ns):
        return True
    return any(_does_it(ws, k) and x.w not in _HURT_WORDS and _does(ws, ns, lead, k)
               for k, x in enumerate(ws))


_SAID = frozenset("""speaks speak speaking talk talks talking say says saying joke jokes joking mention mentions mentioning refer refers referring
reference references discuss discusses discussing suggest suggests suggesting describe describes describing tell tells
telling ask asks asking comment comments remark remarks makes declares declare admits admit claims brags boasts""".split())


def talks(s):
    """PURE. Who only talks, jokes or asks about it ("A man"), "" where a song or a sign does, or None where
    the sentence tells something else."""
    ws = words(s)
    if not any(x.w in _SAID - {"makes"} for x in ws):
        return None
    lead = together(ws, named(ws), 0, True)
    return lead[0] if lead and any(x.w in _SAID for x in ws[lead[1]:lead[1] + 3]) else ""


_STAINED = frozenset("""blood-covered blood-soaked blood-stained bloodstained mangled mutilated decomposing decomposed rotting
charred disfigured""".split())


def unstained(s):
    """PURE. "A blood-covered guard sleeps" is "A guard sleeps": how somebody looks goes, who it is stays."""
    s = s.replace("kisses and licks", "kisses").replace("licks and kisses", "kisses").replace("kiss and lick ", "kiss ")
    for a, b in (("kissing", "climbing"), ("kisses", "climbs"), ("kiss", "climb")):
        s = s.replace("%s and %s on top of" % (a, b), a)
    ts = s.split()
    return " ".join(t for i, t in enumerate(ts) if not (_plain(t) in _STAINED and i + 1 < len(ts)))


def he_too(s):
    """PURE. "... and he is thrown off the roof" is "... and he is hurt": the blows of the rest of a line."""
    ts = s.split()
    ws = words(s)
    if len(ts) != len(ws):
        return s
    for i, x in enumerate(ws):
        if x.w in ("he", "she", "they") and i and i + 1 < len(ws) and ws[i + 1].w in (
                "explode", "explodes", "disintegrate", "disintegrates", "burst", "bursts", "burn", "burns", "die", "dies"):
            return " ".join(ts[:i + 1] + ["are" if x.w == "they" else "is", "hurt"] + ts[_clauses_end(ts, i + 1):])
        if x.w in ("he", "she", "they") and i and i + 2 < len(ws) and ws[i + 1].w in ("is", "are"):
            j = i + 2
            while j < len(ws) and ws[j].w in _BETWEEN:
                j += 1
            if j < len(ws) and (ws[j].w in DONE or ws[j].w == "exploding" or [y.w for y in ws[j:j + 2]] == ["on", "fire"]) and ws[j].w != "hurt":
                return he_too(" ".join(ts[:i + 2] + ["hurt"] + ts[_clauses_end(ts, j):]))
    return s


def fight(s):
    """PURE. "Two cooks slap and shove each other" is a fight, at every level; None where it is not one."""
    ws = words(s)
    lead = together(ws, named(ws), 0, True)
    k = next((i for i, x in enumerate(ws[:-1]) if x.w in ("each", "one") and ws[i + 1].w in ("other", "another")), None)
    if not lead or not k or are(lead[0]) == "is" or not_done(ws):
        return None
    if any(x.w in DO or x.w in DOING for x in ws[lead[1]:k]):
        return "%s fight" % lead[0]
    return None


_BLADES = frozenset("""arrow arrows knife knives spear spears sword swords blade blades bullet bullets spike spikes stake stakes
needle needles syringe dagger daggers ax axe machete pole rod pipe stick pen pencil fork scissors screwdriver nail nails hook dart
darts harpoon shard shards glass metal object something drill tool stinger weapon""".split())
_NOT_A_WOUND = frozenset("mouth mouths hand hands hair ear ears lip lips finger fingers tooth teeth".split())


_PICTURES = ("photo", "photos", "photograph", "photographs", "picture", "pictures", "poster", "posters", "painting", "paintings",
             "drawing", "drawings", "cover", "depicts", "depict", "depicted", "depicting", "statue", "statues", "mannequin",
             "mannequins", "doll", "dolls", "dummy", "image", "images", "artwork", "sculpture", "figurine", "figurines", "tattoo",
             "tattoos", "illustration", "illustrations", "sketch", "sketches", "portrait", "portraits", "mural", "murals", "cartoon", "comic", "decoy", "puppet", "puppets", "filter", "filters", "sign", "signs", "carving", "carvings", "effigy", "toy", "toys", "simulated", "simulation", "replica", "costume")


def only_a_picture(written, told):
    """PURE. Is a dead man on a photo told as a dead man? What only hangs on a wall has not happened."""
    if not any(w in told for w in ("hurt", "talks about", "lies ", "lie ", "wounded", "bleeding", "killed", "blood", "kiss", "have sex", "make love")):
        return False
    # Hit by a statue, or with one: it is as good as a stone.
    ws = [x.w for x in words(written)]
    ws = [w for i, w in enumerate(ws) if not (w in ("statue", "statues", "carving", "mannequin", "portrait", "portraits") and any(p in ("by", "with", "into", "onto", "against", "falling") for p in ws[max(0, i - 3):i]))]
    return any(w in _PICTURES for w in ws) and not any(w in told for w in _PICTURES)


_INTO_A_BODY = frozenset("""cuts cut cutting stabs stab stabbing removes remove removing rips rip ripping tears tear tearing slices
slice slits slit pokes poke gouges gouge shoves shove pushes push drills drill burns burn bites bite snaps snap breaks break digs
kicks kick chops chop dig digging cutting claws claw scratches scratch pulls pull peels peel twists twist crushes crush""".split())
_SORE = frozenset("eye eyes skin stomach stomachs throat throats neck necks head heads face faces chest chests tongue tongues tooth teeth".split())


def aside(text, too_much):
    """PURE. "A man infected with nanomachines slides to the floor" without what stands between him and what he does,
    where that is what the level does not say; else the line as it is."""
    ts = text.rstrip(".!? ").split()
    ws = words(text)
    lead = together(ws, named(ws), 0, True) if len(ws) == len(ts) else None
    if not lead or lead[1] >= len(ws) or ws[lead[1] - 1].own:
        return text
    a = lead[1]
    if not (ws[a].w in ("in", "with", "on") or ws[a].w.endswith(("ed", "ing")) and ws[a].w not in _HURT_WORDS) or ws[a].w in _ONE_DOES:
        return text
    fits = (lambda w: w in DO | _DO_TOO | _MANY_DO or w == "are") if are(lead[0]) == "are" else (
        lambda w: w in _ONE_DOES or w == "is" or any(w == form(d, "s") for d in _MANY_DO))
    b = next((k for k in range(a + 2, len(ws)) if fits(ws[k].w) and ws[k - 1].w not in _SMALL and ws[k - 1].w not in _HOW_MANY), None)
    bad = [k for k, x in enumerate(ws) if too_much(x.w)]
    if b is None or not bad or bad[-1] >= b or bad[0] < a or any(x.w in _PICTURES or x.w in ("film", "movie", "video", "game", "dream") for x in ws[a:b]):
        return text
    return " ".join(ts[:a] + ts[b:])


def a_noose(s):
    """PURE. A rope round a neck, a gun in a mouth: whose, a sentence rarely says so that it could be told."""
    said = " %s " % " ".join(x.w for x in words(s))
    return " in a noose " in said or " by a noose " in said or " rope around " in said and " neck " in said or " mouth " in said and any(
        " %s " % w in said for w in ("gun", "pistol", "weapon", "threatens")) or " wound " in said and (
        " inside " in said or " into " in said) and len(named(words(s))) > 1


def taken_apart(s):
    """PURE. Somebody in pieces, a blade drawn out of them, a face that comes off, or somebody who ends their own life."""
    ws = words(s)
    ns = named(ws)
    all_ = [x.w for x in ws]
    said = " %s " % " ".join(all_)
    folk = any(n["start"] > 1 or n["own"] for n in ns)
    if folk and " it breaks " not in said and any(a in said for a in (" to pieces ", " into pieces ", " in half ", " in two ", " apart ", " to shreds ", " chops up ", " cuts up ",
                                        " garbage disposal ")):
        return True
    if ns and ns[0]["start"] == 0 and any(a in said for a in (" chopped into pieces ", " shatters into pieces ", " chopped to pieces ", " torn apart ",
                                                               " torn to pieces ", " ripped apart ", " cut into pieces ", " blown to pieces ")):
        return True
    if folk and (all_[-1] == "open" and any(w in ("rips", "rip", "cuts", "cut", "tears", "slices", "ripped", "sliced") for w in all_)
                 or "mouth" in all_ and any(w in ("gun", "pistol", "rifle", "shotgun") for w in all_) and any(w in ("shoots", "shoot", "fires") for w in all_)):
        return True
    if any(a in said for a in (" nailed to ", " chopped up ", " bursts her ear", " bursts his ear", " melting part of ", " head off of ", " neck is snapping ", " neck snaps ", " neck breaks ")) or a_noose(s) \
            or " wound " in said and (" inside " in said or " into " in said):
        return True
    for i, x in enumerate(ws):
        rest = all_[i + 1:i + 9]
        if x.w in ("pulls", "pull", "pulling", "removes", "remove", "removing", "takes", "yanks", "draws", "plucks") and any(w in _BLADES for w in rest[:4]) \
                and ("from" in rest or "out" in rest) and any(y.own or y.w in ("his", "her", "their", "its") for y in ws[i + 2:i + 10]) \
                and any(w in _PARTS for w in rest + all_[i + 9:i + 12]):
            return True
        if x.w in _PARTS and any(all_[i + 1:i + 3] == [w, "off"] for w in ("flies", "fly", "falls", "fall", "comes", "come", "melts", "peels", "burns")):
            return True
        if x.w in _PARTS and x.w not in ("hair",) and i and (ws[i - 1].own or ws[i - 1].w in ("his", "her", "their")) and rest[:1] in (["is"], ["are"]) \
                and any(w in ("cut", "sliced", "slit", "sawed", "sewn", "opened", "stitched") for w in rest[1:4]):
            return True
        if x.w in ("shoots", "shoot", "hang", "hangs", "stabs", "kills", "kill", "shooting", "hanging", "drowns") and rest[:1] in (["himself"], ["herself"], ["themselves"]):
            return True
    return False


def whose_body(s):
    """PURE. "A man is hurt" of whoever it is that something is drawn out of, or that comes apart; None where that is not said."""
    ws = words(s)
    ns = named(ws)
    if not ns or lying(s) or not_done(ws) or any(x.w in ("mask", "masks", "helmet", "hat", "hood", "wig", "glasses", "makeup", "false", "tape",
                                                        "beard", "mustache", "blindfold", "bag", "cap", "tie", "bandage") for x in ws):
        return None
    for i, x in enumerate(ws):
        if x.w not in _PARTS and x.w not in ("body", "side", "behind", "hip") or not i:
            continue
        n = next((n for n in ns if n["own"] and n["end"] in (i, i - 1)), None)
        if n:
            return _is_hurt(n["who"])
        if ws[i - 1].w in ("his", "her", "their", "its") or i > 1 and ws[i - 2].w in ("his", "her", "their", "its"):
            who = next((n for n in ns if n["start"] == 0), None)
            return _is_hurt(who["who"]) if who and not who["own"] else None
    return None


def too_near(s):
    """PURE. What PG tells without the part: an eye taken out, an arm down a throat, a neck pushed into a blade."""
    ws = words(s)
    all_ = [x.w for x in ws]
    if taken_apart(s):
        return True
    for i in range(len(ws) - 3):
        if all_[i] in ("sticks", "stick", "sticking") and all_[i + 1:i + 3] == ["out", "of"] and any(
                w in _PARTS and w not in _NOT_A_WOUND for w in all_[i + 3:i + 7]) or all_[i:i + 2] == ["blown", "apart"]:
            return True
    if ("missing" in all_ or "objects" in all_) and "eyes" in all_ or "wound" in all_ and ("open" in all_ or "throat" in all_) \
            or "eye" in all_ and "hanging" in all_ or any(
                ws[i].w in ("head", "heads") and ws[i + 1].w in ("explodes", "explode", "bursts", "burst") for i in range(len(ws) - 1)) or "hole" in all_ and any(w in _SORE for w in all_) or any(
                w in ("neck", "necks") for w in all_) and any(w in ("hanging", "hangs", "hang", "hung") for w in all_):
        return True
    for i, x in enumerate(ws):
        if x.w in _INTO_A_BODY and not (x.w in ("pushes", "push", "shoves", "shove", "pulls", "pull", "breaks", "break") and not any(
                y.w in ("into", "down", "out", "off") for y in ws[i + 1:i + 10])):
            for j in range(i + 1, min(i + 11, len(ws))):
                if ws[j].w in _PARTS and "off" in all_[i:j] and x.w.startswith(("cut", "slic", "rip", "tear", "peel", "kick", "chop", "bit", "snap", "pull", "break")) and (
                        ws[j - 1].own or ws[j - 1].w in ("his", "her", "their", "its")):
                    return True
                if ws[j].w in ("head", "heads") and [y.w for y in ws[i + 1:j]] in (["off", "the"], ["off"]):
                    return True
                if ws[j].w in _SORE and (ws[j - 1].own or ws[j - 1].w in ("his", "her", "their", "its", "and", "the")):
                    if x.w in ("pushes", "push", "shoves", "shove", "pulls", "pull") and ws[j].w in ("face", "faces", "head", "heads", "chest"):
                        continue
                    return True
    return False


# Into somebody's face or arms, and nobody is hurt.
_LOOKS = frozenset("""look looks looking stare stares staring gaze gazes gazing sings whispers yells breathes blows blow smoke water
falls fall falling jumps jump jumping leans leaps climbs moves crawls pours pour pouring spits spit sprays spray squirts squirt
splashes vomits food liquid crawl inject injects injecting cake pie cream snow sand sauce powder kisses kiss""".split())


# Who "his", "her", "its" and "their" can be.
_WHOSE = {"his": lambda n: n["kind"] in ("man", "boy", "gentleman"), "her": lambda n: n["kind"] in ("woman", "girl"),
          "its": lambda n: n["kind"] in BEASTS, "their": lambda n: are(n["who"]) == "are"}


def runs_into(s):
    """PURE. "A man hurts another man" for a blade that goes into somebody ("throws a fork into the cook's ear",
    "has a needle in her chest"); "" where it is not said whose head that is, None where no blade does."""
    ws = words(s)
    ns = named(ws)
    for i, x in enumerate(ws):
        if x.w not in _BLADES and (x.w in _SMALL or x.w in _LOOKS or any(y.w in _LOOKS for y in ws[:i]) or i + 1 >= len(ws)
                                   or ws[i + 1].w not in ("into", "through")):
            continue
        # "stabs a cook through the chest": the cook goes into nobody.
        if x.w not in _BLADES and any(not n["own"] and n["start"] and (n["end"] == i + 1 or n["end"] == i and (
                x.w.endswith("ly") or x.w in ("twice", "again", "once", "right", "straight"))) for n in ns):
            continue
        for j in range(i + 1, min(i + 4, len(ws))):
            if ws[j].w in ("into", "through") or ws[j].w in ("in", "inside") and any(
                    y.w in ("has", "have", "with", "holds", "holding", "hold", "puts", "sticks", "leaves", "impales", "drives", "thrusts", "plunges", "pushes", "shoves", "jams", "buries") for y in ws[max(0, i - 4):i]):
                if not any(y.w in _PARTS and y.w not in _NOT_A_WOUND and (ws[j + k].own or ws[j + k].w in (
                        "his", "her", "their", "its", "teenage", "the")) for k, y in enumerate(ws[j + 1:j + 7])):
                    continue
                lead = together(ws, ns, 0, True)
                whom = next((n for n in ns if n["start"] >= j and n["own"]), None)
                if not whom and lead and not lying(s):
                    # "hits a goat with a fork and sticks it in its neck": the goat's, not the cook's.
                    its = next((y.w for y in ws[j + 1:j + 4] if y.w in _WHOSE), None)
                    near = [n for n in ns if lead[1] <= n["start"] and n["end"] <= i and _WHOSE.get(its, lambda n: False)(n)]
                    if near and ws[near[-1]["end"]].w in ("has", "have", "with", "who") and not any(y.w == "and" for y in ws[near[-1]["end"]:i]):
                        return _is_hurt(near[-1]["who"])
                    if near and not not_done(ws):
                        return "%s %s %s" % (lead[0], verb(lead[0], "hurts", "hurt"), another(lead[0], near[-1]["who"]))
                if whom and lead and lead[1] <= i and not lying(s):
                    return "%s %s %s" % (lead[0], verb(lead[0], "hurts", "hurt"), another(lead[0], whom["who"]))
                if whom or lead and not lying(s):
                    return _is_hurt(whom["who"] if whom else lead[0])
                return None if lying(s) else ""
    return None


def injected(s, what):
    """PURE. A needle that helps is no wound: "gives a cook an injection in his neck" is "gives a cook a shot". `what`: how
    the level calls it. A shot of whiskey is a drink and stays."""
    ts, ws = s.split(), words(s)
    if len(ts) != len(ws):
        return s
    for n in named(ws):
        k = n["end"]
        if n["start"] and ws[n["start"] - 1].w in ("gives", "give", "giving") and not n["own"]:
            rest = [x.w for x in ws[k:]]
            if rest[:2] == ["an", "injection"] or rest[:2] == ["a", "shot"] and (
                    rest[2:4] and rest[2] in ("in", "into", "to") and rest[3] in ("his", "her", "their") or rest[2:3] == ["of"] and rest[3:4]
                    and rest[3] in ("adrenaline", "epinephrine", "medicine", "insulin", "morphine", "penicillin")):
                more = next((i for i in range(k + 2, len(ws)) if ws[i].w in ("and", "as", "while", "then", "before", "after")), len(ws))
                return " ".join(ts[:k] + [what] + ts[more:])
    return s


def stuck_in(s):
    """PURE. Does a line say what sticks out of somebody, or what they are taken apart or eaten by?"""
    ws = words(s)
    ns = named(ws)
    for i, x in enumerate(ws):
        near = [y.w for y in ws[i + 1:i + 6]]
        if x.w in _STANDS_OUT and any(w in _PARTS for w in near) or x.w == "embedded" and any(y.w in _PARTS for y in ws[max(0, i - 4):i]):
            return True
        if x.w in ("eats", "eat", "eating", "devours", "devour", "devouring", "swallows", "swallowing") and any(
                n["start"] == i + 1 for n in ns):
            return True
        if x.w in ("cuts", "cut", "cutting", "slices", "saws", "chops", "hacks", "tears", "rips", "bites") and "off" in [
                y.w for y in ws[i + 2:i + 9]] and any(y.own for y in ws[i + 1:i + 8]):
            return True
        if x.w in ("cuts", "cut", "cutting", "slices", "slice", "slicing", "saws", "chops", "hacks", "tears", "rips", "bites", "burns") and \
                near[:1] and near[0] in ("through", "off", "open", "into", "apart", "out") and (
                any(n["start"] in (i + 2, i + 3) for n in ns) or any(w in _PARTS for w in near)):
            return True
    return False


# --- who dies ----------------------------------------------------------------------------------------

_KILLING = frozenset(form(b, e) for b in ("kill", "murder", "execute", "behead", "decapitate", "assassinate", "slaughter", "slay")
                     for e in ("s", "ing", "")) | frozenset(("kill", "murder", "execute", "behead", "decapitate", "assassinate", "slaughter"))
_WAS_KILLED = frozenset("killed murdered executed beheaded decapitated assassinated slaughtered slain hanged".split())
_DIES = frozenset("dies die died dying drowns drown drowned".split())
# Of these a sentence tells no death: it is played, drawn, dreamt or did not hold.
_NOT_FOR_GOOD = frozenset("""play plays game trick toy toys doll dolls dummy mannequin puppet statue drawing drawings painting paintings
photo photos photograph picture pictures poster cartoon movie television dream dreams dreams nightmare vision visions imagines
hallucination simulated simulation rehearsal rehearse costume survives survive alive revives revived resuscitate resuscitates resuscitated
heals regenerates recovers transforms transform reappears reforms saves saved rescues rescued paintball tranquilizer dart darts stun rubber slingshot foam nerf water-gun
fake pretend pretends pretending mimics imitates joke jokes misses news newspaper headline note grave tomb tombstone scoreboard
effigy book magazine misfires empty blanks play-acts acts re-enacts reenact reenacts""".split())
_ONLY_MEANT = frozenset("""should would will could might if whether how explains explain explaining chant chants sing sings
singing song lyrics considers considering contemplates contemplating contemplation intends intending instructs recalls remembers
argue argues supposed""".split())
_HEAD = frozenset("head heads forehead foreheads skull skulls temple".split())
_ENDS_A_CLAUSE = frozenset("as while when before after until".split())
# What a shot in the head need not have ended.
_NEEDS_MORE = frozenset("""robot robots creature creatures alien aliens monster monsters ghost ghosts vampire vampires demon demons
skeleton skeletons""".split())
_SMALL_BEASTS = frozenset("insect insects spider spiders fish".split())


_DOWN = frozenset("shot shoots shoot shooting gunned guns gun gunning mowed mown mows mow mowing".split())
_GOES_OFF = frozenset("explodes explode exploding bursts burst bursting".split())


def _shot_down(ws, k):
    """PURE. "is shot down", "guns down two guards", "shoots a guard dead": who goes down like that is dead. Not a hall
    somebody shoots down, and not one who is shot down out of the air and crashes. "down", "dead" or None."""
    rest = [x.w for x in ws[k + 1:k + 5]]
    if ws[k].w not in _DOWN or not rest or any(x.w.startswith("crash") for x in ws[k:]):
        return None
    if rest[0] in ("down", "dead"):
        if ws[k].w in ("shot", "gunned", "mowed", "mown") or any(n["start"] == k + 2 and not n["own"] for n in named(ws)):
            return rest[0]
        return None
    ends = [n["end"] for n in named(ws) if n["start"] == k + 1 and not n["own"]] or ([k + 2] if rest[0] in ("him", "her", "them") else [])
    after = [x.w for x in ws[ends[0]:ends[0] + 2]] if ends else []
    return after[0] if after[:1] in (["down"], ["dead"]) and after[1:] not in (["a"], ["the"], ["some"]) else None


def _part_hit(ws, k, parts):
    """PURE. Does the blow of word `k` go into one of `parts`: "shoots two guards in the chest and head"?"""
    into = False
    for j in range(k + 1, min(k + 16, len(ws))):
        w = ws[j].w
        if w in _ENDS_A_CLAUSE or w in ("then", "at", "near", "past", "off", "toward", "towards") or w in DOES or w in DOING:
            return False
        if w == "and" and not any(x.w in _PARTS for x in ws[j + 1:j + 4]):
            return False
        into = into or w in ("in", "through", "into", "to")
        if w in parts and into and not any(x.w in ("holds", "with") for x in ws[j - 2:j]):
            return True
    return False


def _deadly(ws, k):
    """PURE. How word `k` ends somebody's life ("killed", "shot", "dies"), whether it says so outright and which
    word was the blow; or None. "Meant" is what a sentence needs no word more for: a shot in the head, a throat
    that is cut, a neck that is broken, somebody blown up. A shot in the chest is not."""
    w = ws[k].w
    rest = [x.w for x in ws[k + 1:k + 9]]
    if k and (ws[k - 1].own or ws[k - 1].w in ("his", "her", "their", "its", "of", "about", "a", "an", "the", "for")) and w not in ("dying",):
        return None
    if w in _KILLING or w in _WAS_KILLED:
        return ("shot" if any(x.w in ("shoots", "shoot", "shot", "shooting") for x in ws[max(0, k - 9):k]) else "killed"), True, k
    if w in ("commits", "commit", "committing") and "suicide" in rest[:2] and ws[k - 1].w != "to":
        return "himself", True, k
    if w in _DIES and rest[:1] != ["down"] and not (k and ws[k - 1].w in ("to", "or")):
        return "dies", True, k
    if w == "to" and (rest[:1] == ["death"] or rest[:1] in (["his"], ["her"], ["their"]) and rest[1:2] in (["death"], ["deaths"])):
        blow = next((j for j in range(k - 1, -1, -1) if ws[j].w in DOES | DO | DOING | DONE), None)
        return ("killed", True, blow) if blow is not None and rest[0] == "death" and not ws[blow].w.startswith(("burn", "blee")) else ("dies", True, k)
    if _shot_down(ws, k):
        return "shot", _shot_down(ws, k) == "dead", k
    if w == "cut" and rest[:1] == ["down"] and k and ws[k - 1].w in _BE and any(x.w in ("by", "with") for x in ws[k:]):
        return "killed", False, k
    if w == "riddled" and "bullets" in rest[:3]:
        return "shot", False, k
    if w == "run" and rest[:2] in (["through", "with"], ["through", "by"]) and k and ws[k - 1].w in _BE:
        return "killed", False, k
    if w == "lifeless" and k and ws[k - 1].w in ("falls", "fall", "lies", "lie", "drops", "drop", "ground", "floor") and not rest[:1] == ["body"]:
        return "dies", False, k
    if w in ("stops", "stop") and rest[:1] in (["moving"], ["breathing"]) and any(x.w == "until" for x in ws[:k]):
        return next((("killed", False, j) for j in range(k - 1, -1, -1) if ws[j].w in DOES | DO | DOING | DONE), None)
    if w in ("burned", "burnt", "burns", "burn", "burning") and "alive" in rest[:5] and rest[0] != "alive" or w in ("burned", "burnt") and rest[:1] == ["alive"]:
        return "killed", True, k
    if w in _GOES_OFF and k and ws[k - 1].w in _HEAD:
        return "head", False, k
    if w in ("shoots", "shoot", "shot", "shooting") and (_part_hit(ws, k, _HEAD) or "between the eyes" in " ".join(rest)):
        return "shot", False, k
    if w in ("slits", "slit", "slitting", "cuts", "cut", "cutting", "slashes", "slash", "slashed", "slashing", "slices", "slice", "sliced", "slicing"):
        near = [x.w for x in ws[k + 1:k + 6]]
        before = [x.w for x in ws[max(0, k - 5):k]]
        if any(p in near and "and" not in near[:near.index(p)] and "in" not in near[:near.index(p)] for p in ("throat", "throats")) or any(
                p in before for p in ("throat", "throats")) and ws[k - 1].w in ("is", "are", "being", "been", "gets", "throat", "throats"):
            return "killed", False, k
    if w in ("breaks", "break", "breaking", "snaps", "snap", "snapping") and any(p in rest[:5] and "and" not in rest[:rest.index(p)] for p in ("neck", "necks")) and "back" not in rest:
        return "killed", False, k
    if w in ("explodes", "explode", "vaporizes", "disintegrates") and k and ws[k - 1].w != "to" or w == "blown" and rest[:1] in (["up"], ["apart"]) or w == "blown" and rest[:2] in (["to", "pieces"], ["to", "bits"]):
        return "blown", False, k
    if w in ("eaten", "devoured", "disintegrated", "vaporized") and k and ws[k - 1].w in _BE:
        return "killed", True, k
    if w in ("eats", "eat", "devours", "devour") and any(x.w in BEASTS for x in ws[:k]) and ws[k - 1].w not in ("it", "they") and not any(
            x.w in ("dead", "part", "parts", "piece", "pieces", "spits", "spit") for x in ws):
        to = next((n for n in named(ws) if n["start"] == k + 1), None)
        if to and not to["own"]:    # a beast, and a whole somebody: a cook eats a goat for his dinner
            return "killed", True, k
    return None


def _whose_head(ws, ns, k):
    """PURE. (who did it or None, whose head it is) that goes off at word `k`: "A cook's head explodes", "shoots a guard
    and his head explodes"."""
    if any(x.w == "though" for x in ws[:k]):
        return None, None
    own = next((n for n in ns if n["own"] and n["end"] == k - 1), None)
    if own:
        return None, own["who"]
    before = [n for n in ns if n["end"] <= k]
    if k < 2 or ws[k - 2].w not in ("his", "her", "its", "their"):
        return None, None
    if not before:
        return None, {"his": "A man", "her": "A woman"}.get(ws[k - 2].w)
    done = re.match(r"(.+?) hurts? (.+)$|(.+?) (?:is|are) hurt$", hurt(" ".join(x.w + ("'s" if x.own else "") for x in ws[:k - 2])) or "")
    if done and "sel" not in (done.group(2) or ""):
        return done.group(1), re.sub(r"^another\b", "a", done.group(2) or done.group(3))
    return None, before[0]["who"] if len(before) == 1 else None


def _pronoun(ws, ns, k):
    """PURE. Who "he", "she", "it" or "they" at word `k` is, or None where it may be two."""
    fits = {"he": ("man", "boy", "gentleman"), "she": ("woman", "girl")}.get(ws[k].w)
    before = [n for n in ns if n["end"] <= k]
    mine = [n for n in before if (are(n["who"]) == "are") == (ws[k].w == "they") and (
        fits is None and (ws[k].w == "they" or n["kind"] in BEASTS) or fits and (n["kind"] in fits or n["kind"] not in ("man", "woman", "boy", "girl")))]
    if len(set(n["start"] for n in mine)) == 1:
        return mine[0]["who"]
    both = mine and ws[k].w == "they" and together(ws, ns, mine[0]["start"], True)
    if both and both[1] == mine[-1]["end"]:
        return both[0]
    if ws[k].w == "it":
        return None
    if not before:
        return {"he": "A man", "she": "A woman"}.get(ws[k].w)
    done = re.match(r"(.+?) hurts? (.+)$|(.+?) (?:is|are) hurt$", hurt(" ".join(x.w + ("'s" if x.own else "") for x in ws[:k])) or "")
    who = done and (done.group(2) or done.group(3))
    if who and "self" not in who:
        return re.sub(r"^another\b", "a", who)
    return None


def _who_does(ws, ns, lead, k):
    """PURE. Who the verb at `k` is told of."""
    b = next((j for j in range(k - 1, -1, -1) if ws[j].w in _ENDS_A_CLAUSE), -1) + 1
    if k and ws[k - 1].w == "and" and b == 0 and lead and not ns[0]["own"] and not any(
            ws[n["end"]].w == "to" for n in ns if lead[1] < n["end"] < k):
        return lead[0]              # "is bitten by a goat and dies"
    near = [n for n in ns if n["end"] <= k and n["start"] >= b]
    if k and ws[k - 1].w == "and" and near and near[-1]["start"] and ws[near[-1]["start"] - 1].w == "by":
        return None                 # "Somebody is bitten by a goat and dies": not the goat
    for n in reversed(near):
        if not n["own"] and all(x.w in _BETWEEN for x in ws[n["end"]:k]):
            both = next((t for t in (together(ws, ns, m["start"], True) for m in near) if t and t[1] == n["end"]), None)
            return both[0] if both else n["who"]
    if b < k and ws[b].w in ("he", "she", "they", "it"):
        return _pronoun(ws, ns, b)
    if len(near) > 1 and not near[-1]["own"] and ws[near[-1]["end"]].w == "to":
        return near[-1]["who"]      # "causes a guard to fall and die"
    j = k - 1
    while j > b and ws[j].w in _BETWEEN:
        j -= 1
    if j > b and ws[j].w in ("he", "she", "they", "it"):
        return _pronoun(ws, ns, j)
    if near and near[0]["start"] == b and not near[0]["own"]:
        return (together(ws, ns, b, True) or (near[0]["who"],))[0]
    if near and near[0]["start"] == b and near[0]["own"] and len(near) == 1:
        return near[0]["who"]
    return None


def who_does(s, k):
    """PURE. Who does what word `k` of a sentence says, or None: "A cook helps a guard climb" is the guard."""
    ws = words(s)
    ns = named(ws)
    return _who_does(ws, ns, together(ws, ns, 0, True), k)


def whom_he_is(before, s):
    """PURE. "He drags him along" after a sentence about a goat and another goat: "A goat drags another goat
    along". Only for a beast or a child, since a line takes "he" for a man, and for "they" of two."""
    ws, was = words(s), words(before)
    ns = named(was)
    lead = together(was, ns, 0, True)
    one = ns[0] if ns and all(n["who"] == ns[0]["who"] for n in ns) and are(ns[0]["who"]) == "is" else None
    if one and ws and ws[0].w in ("his", "her", "he", "she") and (one["kind"] in YOUNG or "teenage" in one["who"]) and (
            one["own"] or ws[0].w in ("his", "her")) and (ws[0].w in ("his", "he")) == (one["kind"] not in ("girl", "woman")):
        return " ".join([one["who"] + ("'s" if ws[0].w in ("his", "her") else "")] + s.split()[1:])
    if ws and ws[0].w == "blood" and lead and are(lead[0]) == "is" and not named(ws) and (ns[0]["kind"] in YOUNG or "teenage" in lead[0]) and (
            not ns[0]["own"] or one):
        whose = {"girl": "her", "boy": "his"}.get(ns[0]["kind"], "(?:his|her)")
        return re.sub(r"\b%s\b" % whose, low(lead[0]) + "'s", s, count=1)
    if not ws or not lead or not ns or ns[0]["own"] or ws[0].w not in ("he", "she", "it", "they"):
        return s
    who, kind = lead[0], ns[0]["kind"]
    if (are(who) == "are") != (ws[0].w == "they") or not (kind in BEASTS or kind in YOUNG or "teenage" in who or are(who) == "are"):
        return s
    if are(who) == "is" and (ws[0].w == "she" and kind == "boy" or ws[0].w == "he" and kind == "girl"):
        return s
    rest = [t for t in s.split()[1:] if _plain(t) != "both"]
    other = [n["who"] for n in ns[1:] if n["kind"] == kind and are(n["who"]) == "is"]
    if other and are(who) == "is":
        k = next((i for i, t in enumerate(rest) if _plain(t) in ("him", "her", "it")), None)
        if k is not None:
            rest[k] = low(another(who, other[0])) + rest[k][len(_plain(rest[k])):]
    return " ".join([who] + rest)


_NO_LONGER_ON = re.compile(r"\b(?:severed|decapitated|cut[- ]off|chopped[- ]off)(?:,? (?!hands?\b|and\b)(\w+))? heads?\b", re.I)


# --- who is looked after ----------------------------------------------------------------------------

_SURGERY = frozenset("surgery operation surgeries operations procedure procedures".split())
_STITCH = frozenset("stitches stitch stitching sutures suture suturing sews sew sewing bandages bandage bandaging staples stapling".split())
_CLEANS = frozenset("cleans clean cleaning treats treat treating dresses dress dressing tends tend tending wraps wrap wrapping closes "
                    "close closing".split())
_CARED_FOR = frozenset("wound wounds cut cuts gash gashes incision incisions stitches injury injuries".split())
_TAKES_OUT = frozenset("removes remove removing pulls pull pulling takes take taking digs dig digging extracts extract extracting picks "
                       "pick picking plucks pluck plucking cuts cut cutting".split())
_FOREIGN = frozenset("bullet bullets buckshot shrapnel glass shard shards splinter splinters fragment fragments pellet pellets slug".split())
_STUCK_IN = frozenset("knife knives arrow arrows dagger daggers sword swords blade blades spear spears scissors screwdriver spike "
                      "machete hatchet axe".split())
# Said, drawn or done to somebody who is past it.
_NO_CARE = _NOT_FOR_GOOD - frozenset("saves saved rescues rescued heals recovers survives survive alive empty book".split()) | frozenset(
    "talks talk talking says tells mentions discusses discuss asks describes abortion autopsy dead corpse corpses reduction augmentation "
    "implants gown gloves clothes".split())


def _looked_after(ws, ns, start, who):
    """PURE. Whom the care that begins at word `start` is for: a name, "self" where it is the one who gives it, or None."""
    end = next((j for j in range(start, len(ws)) if ws[j].w in _ENDS_A_CLAUSE or ws[j].w == "and" and any(
        y.w in DOES for y in ws[j + 1:j + 2])), len(ws))
    n = next((n for n in ns if start <= n["start"] < end), None)
    at = next((j for j in range(start, end) if ws[j].w in ("his", "her", "their", "himself", "herself", "themselves")), None)
    his = None if at is None else ws[at].w
    if n and (his is None or n["own"] or n["start"] < at):
        return together(ws, ns, n["start"])[0] if not n["own"] and together(ws, ns, n["start"]) else n["who"]
    if his is None or who is None:
        return None
    last = who.split()[-1]
    if his.startswith("the"):
        return "self" if are(who) == "are" else None
    is_he, is_she = last in ("man", "boy"), last in ("woman", "girl")
    if are(who) == "are" or is_he and his.startswith("her") or is_she and his.startswith("hi"):
        return "A man" if his.startswith("hi") else "A woman"
    return "self"


def tended(s):
    """PURE. (who gives it or None, whom or "self" or None, how) of a sentence in which somebody is looked after:
    "operates", "treats", or "stuck" where a weapon is pulled out of somebody, which says no more than that they are hurt."""
    ws = words(s)
    ns = named(ws)
    if any(x.w in _NO_CARE for x in ws):
        return None
    lead = together(ws, ns, 0, True)
    for k, x in enumerate(ws):
        rest = [y.w for y in ws[k + 1:k + 9]]
        start, how, passive = k + 1, None, k > 0 and ws[k - 1].w in _BE
        # "a man bandages a leg", "is seen stitching": and not the stitches or the bandage somebody has.
        done = any(n["end"] == k and not n["own"] for n in ns) or k > 0 and (ws[k - 1].w in ("he", "she", "they", "and", "to", "then", "who", "also") or
                                                                              x.w.endswith("ing"))
        if x.w in ("operates", "operate", "operating", "operated") and rest[:1] == ["on"]:
            how, passive = "operates", passive and x.w == "operated"
        elif x.w in ("performs", "perform", "performing", "undergoes", "undergo", "undergoing", "during"):
            m = next((j for j in range(k + 1, min(k + 6, len(ws))) if ws[j].w in _SURGERY), None)
            if m is None or ws[m].w.startswith("proc") and ws[m - 1].w not in ("surgical", "medical"):
                continue
            if x.w == "during":
                got = re.match(r"(.+?) hurts? (.+)$|(.+?) (?:is|are) hurt$", hurt(" ".join(s.split()[:k])) or "")
                if not got or "sel" in (got.group(2) or ""):
                    continue
                return got.group(1), got.group(2) or got.group(3), "operates"
            how, start, passive = "operates" if not ws[m].w.startswith("proc") or ws[m - 1].w == "surgical" else "helps", m + 1, x.w.startswith("under")
        elif x.w in ("gets", "getting", "receives") and "stitches" in rest[:2]:
            how, passive = "treats", True
        elif x.w in ("stitched", "sutured", "stapled", "bandaged") and passive:
            how = "treats"
        elif x.w in _STITCH and done and (any(w in _CARED_FOR or w in _PARTS and not x.w.startswith("stapl") for w in rest) or any(
                n["start"] == k + 1 for n in ns)):
            how, passive = "treats", False
        elif x.w in _CLEANS and done and any(w in _CARED_FOR for w in rest):
            how, passive = "treats", False
        elif x.w in _TAKES_OUT and done:
            m = next((j for j in range(k + 1, min(k + 8, len(ws))) if ws[j].w in _FOREIGN or ws[j].w in _STUCK_IN), None)
            o = m and next((j for j in range(k + 1, min(m + 7, len(ws))) if ws[j].w in ("out", "from", "off", "in", "of") and (j > m or ws[j].w == "out")), None)
            of = o and next((y.w for y in ws[max(o, m) + 1:max(o, m) + 10] if y.w in _PARTS), None)
            if not of or of in ("mouth", "mouths", "teeth", "waist", "lap") or of in ("hand", "hands", "finger", "fingers") and not any(
                    y.w in ("bloody", "bleeding", "stuck", "lodged", "impaled", "protruding", "embedded") or y.w in _FOREIGN - {"glass"} for y in ws):
                continue
            how, start, passive = "treats" if any(y.w in _FOREIGN for y in ws[k:o + 1]) else "stuck", max(o, m), False
        if not how:
            continue
        who = lead[0] if k and ws[k - 1].w == "to" and lead and not ns[0]["own"] else _who_does(ws, ns, lead, k)
        if passive:
            j = next((j for j in range(k + 1, len(ws)) if ws[j].w == "by"), None)
            by = together(ws, ns, j + 1, True) if j else None
            if who:
                return by and by[0], who, how
            continue
        whom = _looked_after(ws, ns, start, who)
        if who and who.split()[-1] in _SMALL_BEASTS or how == "stuck" and " hurts " in (fight(s) or hurt(s) or "").replace(" hurt ", " hurts "):
            continue                # "pulls the knife out and stabs him again" is a fight
        if whom or who and (how != "treats" or any(w in _CARED_FOR for w in rest)):
            return who, whom, how
    return None


def beheaded(s):
    """PURE. Whose severed head it is ("a cook's severed hand and severed head"), "Someone" where it is not said, or
    None: nobody lives without one."""
    m = _NO_LONGER_ON.search(s)
    ws = words(s)
    if not m or any(x.w in _NOT_FOR_GOOD for x in ws) or not_done(ws):
        return None
    ns = named(ws)
    at = len(words(s[:m.start()]))
    if ws[at - 1:at] and ws[at - 1].w == "its" or "with" in [x.w for x in ws[max(0, at - 4):at]]:
        return None             # a beast that lives on, or what somebody is hit with
    own = [n for n in ns if n["own"] and n["end"] <= at and not any(x.w in DOES or x.w in _BE for x in ws[n["end"]:at])]
    if own:
        who = own[-1]
    else:
        end = len(words(s[:m.end()]))
        who = next((n for n in ns if n["start"] == end + 1 and ws[end].w == "of"), None)
    if not who and m.group(1) and m.group(1).lower() in FOLK:
        kind = m.group(1).lower()
        return "Several " + _MORE.get(kind, kind + "s") if m.group(0).endswith("s") else ("An " if kind[0] in "aeiou" else "A ") + kind
    if not who or who["kind"] in ("body", "bodies"):
        return "Someone"
    return None if who["who"].split()[-1] in _NEEDS_MORE or who["who"].split()[-1] in _SMALL_BEASTS else who["who"]


def death(s):
    """PURE. (who does it or None, who dies, how) of a sentence somebody dies in, or None. Who dies is plot, and
    is said at every level. `how` is "shot", "killed", "blown", "dies" or "himself"."""
    ws = words(s)
    ns = named(ws)
    if any(x.w in _NOT_FOR_GOOD and not (x.w == "alive" and any(y.w in ("burned", "burnt", "burns", "burn", "burning") for y in ws)) for x in ws):
        return None
    if re.search(r"\b(?:gets?|stands?|rises?) (?:back )?up again\b|\b(?:gets?|stands?) back up\b", s):
        return None
    if not ns:
        if beheaded(s):
            return None, beheaded(s), "been"
        k = next((k for k in range(1, len(ws)) if ws[k].w in _GOES_OFF and ws[k - 1].w in _HEAD), None)
        if k and _whose_head(ws, ns, k)[1] and not not_done(ws, k):
            return None, _whose_head(ws, ns, k)[1], "killed"
        k = next((k for k in range(len(ws) - 1) if ws[k].w in ("he", "she") and ws[k + 1].w == "dies"), None)
        return None if k is None or not_done(ws, k) else (None, "A man" if ws[k].w == "he" else "A woman", "dies")
    if any("dead" in n["how"] for n in ns) and not any(_shot_down(ws, k) == "dead" for k in range(len(ws))):
        return None
    n = next((n for n in ns if n["how"] & {"dying", "hanged"}), None)
    if n:
        return None, n["who"], "dies" if "dying" in n["how"] else "hanged"
    lead = together(ws, ns, 0, True)
    for k in range(len(ws)):
        deadly = _deadly(ws, k)
        if not deadly or not_done(ws, k) or any(x.w in _ONLY_MEANT for x in ws[:k]):
            continue
        how, outright, at = deadly
        by = who = None
        w = ws[at].w
        be = next((j for j in range(at - 1, max(-1, at - 13), -1) if ws[j].w in _BE or ws[j].w in _ENDS_A_CLAUSE or ws[j].w in DOES), None)
        passive = be is not None and ws[be].w in _BE and (w in DONE or w in _WAS_KILLED) or w in ("shot", "blown", "gunned", "mowed", "mown", "riddled") or w in _WAS_KILLED or (
            w == "run" and how == "killed")
        if how == "head":
            by, who = _whose_head(ws, ns, at)
            how = "blown"           # of a creature too
        elif how == "himself":
            who = _who_does(ws, ns, lead, at)
        elif how == "dies" and "death" in [x.w for x in ws[at:at + 3]] and re.match(r".+? hurts? (?!\w+sel)", hurt(s) or ""):
            by, who = re.match(r"(.+?) hurts? (.+)$", hurt(s)).groups()     # "pushes a guard off a roof to his death"
            how = "killed"
        elif how == "dies" and not (w in ("drowns", "drown") and _does(ws, ns, lead, at)):
            who = _who_does(ws, ns, lead, at)
            if who is None and w == "dying" and ws[at - 1].w in ("before", "after", "until"):
                who = _who_does(ws, ns, lead, at - 1)
        elif how == "blown" and w != "blown":
            # Somebody, and not the car they shot at.
            who = _who_does(ws, ns, lead, at) if ws[at - 1].w in ("he", "she", "they", "and") and at < (lead or (0, 0))[1] + 5 or any(
                n["end"] == at and not n["own"] for n in ns) else None
            if who and ws[at - 1].w == "and" and any(n["own"] for n in ns if n["start"] == 0) or who and ws[at - 1].w == "and" and any((lead or (0, 0))[1] <= n["start"] < at for n in ns):
                who = None
        elif passive:
            i = be if be is not None and ws[be].w in _BE else at
            of = [n for n in ns if n["end"] <= i and all(x.w in _BETWEEN or n["own"] and x.w in _PARTS for x in ws[n["end"]:i])]
            who = (lead[0] if lead and lead[1] == of[-1]["end"] else of[-1]["who"]) if of else None
            while not who and i and ws[i - 1].w in _BETWEEN:
                i -= 1
            if not who and i and ws[i - 1].w in ("he", "she", "they", "it"):
                who = _pronoun(ws, ns, i - 1)
            elif not who and len([n for n in ns if n["end"] <= at]) == 1 and ns[0]["start"] == 0:
                who = ns[0]["who"]      # "A cook in a tower is killed"
            j = next((j for j in range(at + 1, len(ws)) if ws[j].w == "by"), None)
            to = together(ws, ns, j + 1, True) if j else None
            by = to[0] if to and not ws[to[1] - 1].own and ws[to[1] - 1].w not in ("body", "bodies") else None
        else:
            got = re.match(r"(.+?) hurts? (.+)$|(.+?) (?:is|are) hurt$", _does(ws, ns, lead, at) or "")
            if got:
                by, who = got.group(1), got.group(2) or got.group(3)
                if who.endswith(("self", "selves")):
                    by, who, how = None, by, "himself"
                elif by and at + 1 < len(ws) and ws[at + 1].w in ("him", "her", "them") and len([n for n in ns if n["end"] <= at]) == 1:
                    who = ws[at + 1].w      # of a sentence before this one
            elif at + 1 < len(ws) and ws[at + 1].w in ("him", "her", "it", "them") and len([n for n in ns if n["end"] <= at]) <= 2:
                # "A machine grabs a cook and kills him", "a goat attacks a cook and a guard kills it"
                fits = {"him": ("man", "boy"), "her": ("woman", "girl")}.get(ws[at + 1].w)
                mine = [n["who"] for n in ns if n["end"] <= at and (are(n["who"]) == "are") == (ws[at + 1].w == "them") and (
                    n["kind"] in fits if fits else n["kind"] in BEASTS or ws[at + 1].w == "them")]
                does = _who_does(ws, ns, lead, at)
                if len(mine) == 1 and mine[0] != does:
                    by, who = does, mine[0]
        if who == "Someone":        # "A guard's body explodes"
            who = next((n["who"] for n in ns for of in ns if n["own"] and of["kind"] in ("body", "bodies")
                        and n["end"] in (of["start"], of["start"] + 1)), who)
        if not who or who.split()[-1] in _SMALL_BEASTS or not outright and how != "blown" and who.split()[-1] in _NEEDS_MORE:
            continue
        return by, who[:1].upper() + who[1:] if not by else low(who), how
    return (None, beheaded(s), "been") if beheaded(s) else None
