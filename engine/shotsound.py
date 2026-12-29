"""What stands for a gunshot where no shot may be heard: the sound of what happened there.

WHY (user-dictated 2026-12-29, of a shotgun behind a black screen of a G edition): what replaces it has to make the plot
make sense. A shot may stay one where the setting "Gunshots" says so (plan.no_shots), soft and far off; where it does
not, not even that is heard, and one fixed thud for everything would tell nothing. So it is read off the sentence
VidAngel's people wrote: somebody who is shot drops, a lock that is shot open is a door, a shot at a car is a car, and
where nobody is hit people run. READ on 4,220 lists: 27,129 such entries, 97 % of them somebody who is hit.

The names are kinds of the library (worker/lib/softsounds). worker/lib/softscene.py lands them: one for a whole burst,
at the first shot's moment, and none in which anything violent is heard.
"""

import re

import dialogue

DROPS, DOOR, GLASS, CAR, RUNS = NAMES = ("thud", "door", "glass", "car", "steps")
_THINGS = {DOOR: "door doors lock locks padlock padlocks doorknob gate gates latch hinges",
           GLASS: "window windows mirror mirrors bottle bottles windshield windscreen vase light lights lamp lamps bulb bulbs "
                  "lightbulb chandelier television tv",
           CAR: "car cars truck trucks van vans vehicle vehicles suv bus jeep limousine taxi cab motorcycle motorcycles tire "
                "tires tyre tyres"}
_THING = {w: name for name, words in _THINGS.items() for w in words.split()}
_ARMS = re.compile(r"(?:\w*guns?|\w*rifles?|pistols?|revolvers?|weapons?|lasers?|shots?|rounds?|bullets?|rockets?|missiles?|cannons?|flares?|beams?|"
                   r"rpgs?|\w*grenades?|launchers?)$")
_SHOOTS = re.compile(r"\b(?:shoot(?:s|ing)?|fir(?:e|es|ed|ing)|opens? fire)\b(.*)")
_IS_SHOT = re.compile(r"^(.*?)\b(?:is|are|was|were|be|being|been|gets?|got|getting) (?:\w+ly |also |then |being )?shot\b")
_NOBODY = re.compile(r"\bmiss(?:es|ed)\b|\bwarning shots?\b|\bat (?:each other|one another)\b|\b(?:gun ?fights?|fire ?fights?|shoot-?outs?|gun battles?)\b")
_UP = re.compile(r"\b(?:shoot|fir)(?:s|e|es|ed|ing)?\b(?: (?:up|a|an|the|his|her|their|several|\w*guns?|\w*rifles?|pistols?|weapons?|shots?|rounds?))*"
                 r" (?:in|into|at|toward|towards)(?: to)? the (?:air|sky|ceiling)\b")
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
        who = _named(re.split(r"\b(?:as|while|when|after|before|until|and)\b|[,;]", hit.group(1))[-1])
        return _THING.get(who[0][1], DROPS) if who else DROPS
    if _UP.search(s) or _NOBODY.search(s):
        return RUNS
    shoots = _SHOOTS.search(s)
    for lead, thing in _named(shoots.group(1)) if shoots else []:
        if (not lead or lead in _AT) and not _ARMS.match(thing):
            return _THING.get(thing, DROPS)
    return DROPS


def stands_for(moment):
    """PURE. The name of the sound that stands for a shot in this violent moment, or None where its list tells of
    none (dialogue.goes_off)."""
    told = dialogue.goes_off(moment)
    return _of(told[0]) if told else None
