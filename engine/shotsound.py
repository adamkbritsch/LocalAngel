"""What stands for a gunshot where no shot may be heard: the sound of what happened there.

WHY (user-dictated 2026-12-29, of a shotgun behind a black screen of a G edition): what replaces it has to make the plot
make sense. A shot may stay one where the setting "Gunshots" says so (plan.no_shots), soft and far off; where it does
not, not even that is heard, and one fixed thud for everything would tell nothing. So it is read off the sentence
VidAngel's people wrote: somebody who is shot drops, a door that is shot open is a door, a shot at a car is a car, and
where nobody is hit people run. READ on 4,220 lists: 27,129 such entries, 97 % of them somebody who is hit.

The names are kinds of the library (worker/lib/softsounds), each said in plain words here (SAYS). worker/lib/softscene.py
lands them: one for a whole burst, at the first shot's moment, and none in which anything violent is heard.

THE RULE READS A VERB, A THING and what it says somebody falls on, and no more. What tells a scene best hangs on where it is and what is said round it, so
the chooser (the describing model, asked once a film) is given a handful of these to choose from (answers), the rule's own
first. What it says counts only when it was offered; without it, or beside it, the rule stands (stands_for).
"""

import re

import dialogue

SAYS = {"thud": "Something falls with a soft thud.",
        "drop_wood": "Something heavy drops on a wooden floor.",
        "drop_ground": "Something heavy drops on the ground outside.",
        "drop_carpet": "Something heavy drops on a thick carpet.",
        "chair": "A chair tips over in the room.",
        "boxes": "A stack of boxes tumbles down.",
        "clatter": "Small things scatter over the floor.",
        "dishes": "Plates and cups rattle on a table.",
        "clank": "Metal clanks against something hard.",
        "splash": "Something heavy falls into the water.",
        "door_open": "A door opens in the room.",
        "door_shut": "A door falls shut behind somebody.",
        "lock": "A lock springs open with a click.",
        "glass": "Glass breaks somewhere not far away.",
        "bottle": "A bottle falls over and rolls away.",
        "buzz": "A lamp flickers and buzzes.",
        "tyres": "Tyres squeal on the road.",
        "car_off": "A car drives off in a hurry.",
        "engine": "An engine runs and then stops.",
        "runs": "Several people run away in a hurry.",
        "run_hard": "Somebody runs away on a hard floor.",
        "birds": "A flock of birds flies up.",
        "dog": "A dog starts barking far off.",
        "horse": "A horse runs off in fright.",
        "bushes": "Leaves and branches rustle in the bushes.",
        "alarm": "An alarm bell rings far off.",
        "machine": "A machine slows down and stops.",
        "whoosh": "Something flies past very fast."}
DROPS, DOOR, GLASS, CAR, RUNS = NAMES = ("thud", "door_open", "glass", "clank", "runs")   # what the rule says
MOST_ANSWERS = 8
# Told apart by where it is and not by what happens: one of them at most is an answer, the one the sentence names.
ALIKE = ((DROPS, "drop_wood", "drop_ground", "drop_carpet"), (DOOR, "lock"), ("car_off", "tyres"), (RUNS, "run_hard"))
# What else may tell it, by what the rule says; and by what the sentence names beside it, which comes first.
_LIKE = {DROPS: ("chair", "clatter", "boxes"),
         DOOR: ("door_shut", "clank"),
         GLASS: ("bottle", "buzz", "clatter", "dishes", "clank"),
         CAR: ("car_off", "engine", "door_shut"),
         RUNS: ("birds", "dog", "bushes", "whoosh"),
         "birds": ("bushes", "whoosh", "dog")}
_BLAST = ("boxes", "alarm", "clatter", "whoosh", "runs")
_IS_BLAST = re.compile(r"explo(?:d|si)|blast|bomb|grenade|dynamite|rocket|missile|detonat|blow")
_NEAR = {w: names for names, words in (
    (("door_open",), "door doors gate gates"), (("lock",), "lock locks padlock padlocks latch"), (("tyres",), "tire tires tyre tyres wheel wheels chase"),
    (("drop_wood",), "floor floorboards barn cabin porch deck saloon"), (("car_off",), "car cars truck trucks van vehicle vehicles jeep taxi bus suv"),
    (("glass", "bottle"), "window windows mirror glass bottle bottles bar"), (("buzz",), "light lights lamp bulb bulbs sign"),
    (("splash",), "water river lake pool sea ocean boat bridge ship harbor"), (("horse",), "horse horses horseback carriage wagon"),
    (("dog",), "dog dogs"), (("birds",), "bird birds"), (("run_hard",), "stairs staircase stairway stairwell steps"),
    (("bushes", "drop_ground"), "tree trees woods forest bushes jungle field grass"), (("drop_ground",), "cliff hill rocks rock desert mountain cave trench"),
    (("drop_ground",), "street road ground alley yard outside sidewalk"), (("chair",), "desk office bank library"),
    (("dishes", "chair"), "table kitchen restaurant diner cafe"), (("drop_carpet",), "bed bedroom couch sofa hotel"),
    (("clank", "machine"), "robot robots machine helicopter plane aircraft tank elevator factory"), (("chair",), "chair")) for w in words.split()}
_THINGS = {DOOR: "door doors lock locks padlock padlocks doorknob gate gates latch hinges",
           GLASS: "window windows mirror mirrors bottle bottles windshield windscreen vase light lights lamp lamps bulb bulbs "
                  "lightbulb chandelier television tv",
           CAR: "car cars truck trucks van vans vehicle vehicles suv bus jeep limousine taxi cab motorcycle motorcycles tire "
                "tires tyre tyres",
           "birds": "bird birds"}
_THING = {w: name for name, words in _THINGS.items() for w in words.split()}
_ARMS = re.compile(r"(?:\w*guns?|\w*rifles?|pistols?|revolvers?|weapons?|lasers?|shots?|rounds?|bullets?|rockets?|missiles?|cannons?|flares?|beams?|"
                   r"rpgs?|\w*grenades?|launchers?)$")
_SHOOTS = re.compile(r"\b(?:shoot(?:s|ing)?|fir(?:e|es|ed|ing)|opens? fire)\b(.*)")
_IS_SHOT = re.compile(r"^(.*?)\b(?:is|are|was|were|be|being|been|gets?|got|getting) (?:\w+ly |also |then |being )?shot\b")
_NOBODY = re.compile(r"\bmiss(?:es|ed)\b|\b(?:which|and|but|shots|all) miss\b|\bwarning shots?\b|\bat (?:each other|one another)\b|\b(?:gun ?fights?|fire ?fights?|shoot-?outs?|gun battles?)\b")
_UP = re.compile(r"\b(?:shoot|fir)(?:s|e|es|ed|ing)?\b(?: (?:up|a|an|the|his|her|their|several|lasers?|\w*guns?|\w*rifles?|pistols?|weapons?|shots?|rounds?))*"
                 r" (?:in|into|at|toward|towards)(?: to)? the (?:air|sky|ceiling)\b")
_IN_WATER = re.compile(r"\b(?:falls?|falling|drops?|tumbles?|plunges?|knock\w*|thrown|blown|collapses?)\b[^.;]*\b(?:in|into) (?:\w+ ){0,3}"
                       r"(?:water|river|lake|pool|sea|ocean|pond|harbou?r)\b")
# Where a new thing is named, and whether it is what is aimed at.
_AT = ("at", "into", "toward", "towards", "on", "off", "open", "out", "up", "down", "apart")
_BREAKS = _AT + ("in", "through", "from", "with", "by", "inside", "near", "behind", "beside", "over", "under", "across", "of", "to", "and",
                 "while", "as", "when", "after", "before", "until", "but", "who", "that", "which", "then", "during", "away")
_OFTEN = re.compile(r"\b(?:\w+ times|twice|once|repeatedly)\b")
_LEAST = ("", "a", "an", "the", "his", "her", "their", "its", "two", "three", "several", "multiple", "fire")


def _named(text):
    """PURE. [(what leads to it, the last word)] of each thing `text` names, in its order."""
    out, lead, last = [], "", ""
    for w in re.findall(r"[a-z]+(?:'s?)?|[.,;!?]", text):
        if w in _BREAKS or not w[0].isalpha() or (w.endswith("ing") and w not in ("building", "ceiling", "king", "moving", "passing")):
            out.append((lead, last))
            lead, last = w, ""
        else:
            last = w
    return [(lead, last) for lead, last in out + [(lead, last)] if last not in _LEAST]


def _of(sentence):
    """PURE. The sound of what one sentence says happened where something goes off."""
    s = _OFTEN.sub(",", sentence.lower())
    hit = _IS_SHOT.search(s)
    if hit:
        aimed = _named(s[hit.end():])                      # "lasers are shot at a bird"
        if aimed and aimed[0][0] == "at" and aimed[0][1] in _THING:
            return _THING[aimed[0][1]]
        who = _named(re.split(r"\b(?:as|while|when|after|before|until|and)\b|[,;]", hit.group(1))[-1])
        return _THING.get(who[0][1], DROPS) if who else DROPS
    if _UP.search(re.sub(r" ,(?= )", "", s)) or _NOBODY.search(s):
        return RUNS
    shoots = _SHOOTS.search(s)
    for lead, thing in _named(shoots.group(1)) if shoots else []:
        if (not lead or lead in _AT) and not _ARMS.match(thing):
            return _THING.get(thing, DROPS)
    return DROPS


def answers(moment):
    """PURE. [(name, what is heard, a whole sentence)]: the sounds that may stand for a shot in this violent moment, 3 to
    MOST_ANSWERS of them, no two nearly the same (ALIKE), and the rule's own first. [] where its list tells of none."""
    told = dialogue.goes_off(moment)
    if not told:
        return []
    first, words = _of(told[0]), re.findall(r"[a-z]+", re.sub(r"machine[ -]gun", "gun", " ".join(told).lower()))
    near = [name for w in words for name in _NEAR.get(w, ())]
    like = _BLAST if first == DROPS and any(_IS_BLAST.match(w) for w in words) else _LIKE[first]
    # What is named takes no more than half of the places: a sentence tells of much that is not where it happens.
    if first == DROPS and _IN_WATER.search(told[0].lower()):
        first = "splash"
    names = [first] + list(dict.fromkeys(near))[:MOST_ANSWERS // 2] + [DROPS] + list(like)
    for alike in ALIKE:
        named = next((n for n in near if n in alike), None)
        names = [named if named and n in alike else n for n in names]
    return [(name, SAYS[name]) for name in list(dict.fromkeys(names))[:MOST_ANSWERS]]


def stands_for(moment, chosen=None):
    """PURE. The name of the sound that stands for a shot in this violent moment, or None where its list tells of
    none (dialogue.goes_off): `chosen`, the chooser's answer, where it is one of `answers`, else the rule's."""
    names = [name for name, _words in answers(moment)]
    return (chosen if isinstance(chosen, str) and chosen in names else names[0]) if names else None
