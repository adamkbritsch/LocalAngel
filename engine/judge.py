#!/usr/bin/python3
"""How bad a moment is by its own sentence, learned from people's grades: what Trust goes by for violence, gore, drugs and what is medical.

Decided 2026-12-30. With Trust off nobody asks this: a heading's own rule and the floor hold then (plan.unjudged).

    stays(tag) -> (the mildest level it may stay at, "G", "PG" or "PG-13"; None: at none, or nobody can say;  one sentence why)

TWO ANSWERS MAKE IT. The rules (acts.py) read who does what to whom. The weights (judge.json) are sums over single words and
pairs of words, over the heading and over what the rules said. They make an answer as strict as they like and one step milder
than the rules at most, and never for the kinds in _FIXED (`_mildest`). What is sexual, and what is done to a child, is out before
either is asked, and so is what stands under a hard rule (`hard`).

TWO TEACHERS made the weights: 5,200 sentences graded by hand, and the ratings of 2,400 films (what R films show more often than
PG-13 films, and those more often than PG films). The grades alone hid 84 in 100 of the graphic scenes of films that ARE rated PG-13.

HOW GOOD IT IS, each film judged by weights that had seen nothing of it. Hidden at PG-13: 45 in 100 of the graphic violence of
PG-13 films, 62 of R films; at PG: 17 of the milder violence of PG films, 50 of PG-13 films. Of the graded sentences that belong
out 4 in 100 are left in at PG-13 and 3 at PG; of those that may stay 12 and 26 are hidden. Two careful people differ on 6 to 8.

THE POINTS OF DOUBT (judge.json, "points") say how sure it has to be that a moment may stay, for each kind of heading (_AREA) and
each level: set by what films of that rating show. Whoever moves one has to measure again.

judge.json HOLDS NO SENTENCE of any list, only words and pairs that stand in three graded ones or more, and no name of a
person. A sentence nobody has read gets an answer like any other. Without the file every such moment is filtered.
Same sentence, same answer: no model process, no network, no clock."""
import json
import math
import os
import re

import acts
import harder
import levels

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "judge.json")
_STAY = levels.LEVELS[:3]
_AREA = dict([(leaf, "drugs") for leaf in acts.DRUGS] + [(leaf, "medical") for leaf in acts.MEDICAL] + [(13, "mild"), (14, "mild"), (15, "graphic"), (16, "gore")])      # the rest: "other"
_LEARNED = []                   # what is in the file, once it was read

# WHAT IS SEEN AND IS NOT SEXUAL HAS ITS LEVEL FROM ITS SENTENCE, the heading is only a hint. Of the floor (levels.floor) these stay above it.
_OUT = (levels.NUDITY, levels.SEX, levels.TOUCH, levels.ASSAULT, levels.CHILD, levels.YOUNG)
_SEXUAL = re.compile(r"\b(?:sex\w*|erotic\w*|orgasm\w*|porn\w*|prostitut\w*|brothels?|hookers?|strippers?|masturbat\w*|ejaculat\w*|semen|condoms?|suggestive\w*|seduc\w*|rap(?:e|es|ed|ing|ists?)"
                     r"|molest\w*|incest\w*|penis\w*|vagina\w*|erections?|lingerie|making out|makes? out|intercourse|pedophil\w*)\b")
_IN_A_FIGHT = re.compile(r"\b(?:straddl\w*|thrust\w*|mount\w*|grinds?|grinding)\b(?! (?:[\w']+ ){0,4}?(?:hips?|pelvis|groin))")

# WHAT THE WEIGHTS MAY NOT MAKE MILDER than the rules have it: anything not violence or medical, and these kinds of acts. The first line may
# still stay at PG-13 where the rules said nowhere: a shot into a leg is no execution.
_ONE_STEP = ("shot", "stabbed", "dead")
_FIXED = _OUT + _ONE_STEP + ("sexual", "killed", "suicide", "eaten by a beast", "a throat cut", "a part cut off", "a drug taken")
_INTO = re.compile(r"\b(?:sho[ot]\w*|stab\w*|bullets?|kni(?:fe|ves)|swords?|arrows?)\b[^.;]*?\b(?:in|into|through|to) (?:[\w']+ ){0,3}?(?:heads?|faces?|foreheads?|skulls?|necks?|throats?|chests?|torsos?|stomachs?|abdomens?|bell(?:y|ies)|backs?|sides?|bod(?:y|ies)|ribs?|hearts?|eyes?|mouths?)\b")
_HURT = re.compile(r"\b(?:whip\w*|blood\w*|bleed\w*|wound\w*|gash\w*|stab\w*|shot|shoots?|shooting|impal\w*|corpses?|burn(?:ed|t|s|ing)|on fire|strangl\w*|chok(?:es?|ed|ing))\b")

_DRUG = re.compile(r"\b(?:illegal (?:drugs?|substances?)|hashish|cocaine|heroin|meth|opioids?|opium|ecstasy|lsd)\b")


def rule(tag):
    """PURE. (level, the kind of act that made it) by the rules alone, for a moment that is seen and not sexual by its
    heading; None for any other, and where nobody wrote anything."""
    if not isinstance(tag, dict) or tag.get("mapped_to") != "violence":
        return None
    leaf, said = levels._leaf(tag), levels.sentences(tag.get("description"))
    if leaf not in acts.SEEN or not said:
        return None
    # In a fight "straddles" and "thrusts" are no sex.
    plain = tag if leaf not in acts.VIOLENT else dict(tag, description=_IN_A_FIGHT.sub("pushes", " ".join(s + "." for s in said)))
    kinds = [k for k in levels.floor(plain) if k in _OUT]
    if kinds:
        return "R", kinds[0]
    if any(_SEXUAL.search(s) for s in said):
        return "R", "sexual"
    got, kind = acts.judge([levels.parts(s) for s in said], leaf)
    return levels.LEVELS[got], kind


def _learned():
    """What was learned, read once. OSError or ValueError where there is nothing to read."""
    if not _LEARNED:
        with open(PATH, encoding="utf-8") as f:
            _LEARNED.append(json.load(f))
    return _LEARNED[0]


def _stem(word):
    return re.sub(r"(?:ing|ed|es|s)$", "", word) if len(word) > 4 else word


def _signs(text, leaf, level, kind, left_out):
    """PURE. Everything a sentence is weighed by. The very same as when the weights were learned: a change here needs new
    weights."""
    w = [_stem(x) for x in re.findall(r"[a-z']+", text.lower()) if x not in left_out]
    h = "G" if leaf in acts.GRAPHIC else "M"
    return ({"L%d" % leaf, "H" + h, "R%d" % level, "K" + kind, "R%d%s" % (level, h)} | set(w) | {a + " " + b for a, b in zip(w, w[1:])}
            | {a + " _ " + b for a, b in zip(w, w[2:])} | {h + "|" + x for x in w})


def _mildest(text, leaf, level, kind):
    """PURE. The mildest level's number the weights may give: the rules' own (`level`), or one step under it. Somebody who may be under 18 and
    in the same sentence is whipped, has to do with a drug or, where the heading says it is graphic, is hurt, is out at every level."""
    young = [s for s in levels.sentences(text) if levels._YOUNG_ONE.search(s.lower())]
    hurt = _AREA.get(leaf) in ("graphic", "gore") and any(_HURT.search(s.lower()) for s in young) or any("whip" in s.lower() for s in young)
    if hurt or young and _AREA.get(leaf) == "drugs" and any(_DRUG.search(s.lower()) for s in young):
        return 3
    act, low = kind.split(",")[0], text.lower()
    beast = harder._BEAST.search(low)
    # A shot or a stab into an arm or a leg may stay at PG-13 under a graphic heading; into the head, the neck or the body it may not, whoever it is.
    if _AREA.get(leaf) in ("graphic", "gore") and _INTO.search(low) and not beast:
        return 3
    if young or level < 2 or _AREA.get(leaf) == "drugs":
        return level
    free = act not in _FIXED or "not a person" in kind and beast
    return level - bool(free or level == 3 and act in _ONE_STEP and not _INTO.search(low))


def weighed(text, leaf, level, kind):
    """The level's number once the weights had their say."""
    m = _learned()
    got = [m["weights"][x] for x in _signs(text, leaf, level, kind, m["left_out"]) if x in m["weights"]]
    points = m["points"][_AREA.get(leaf, "other")]
    # Rounded: a sum on the very point must not hang on the order the signs come in, which is another one in every process.
    return max([_mildest(text, leaf, level, kind), 2 * harder.past_pg(text)] + [3 - k for k in range(3) if round(m["base"][k] + math.fsum(v[k] for v in got), 6) > points[k]])      # k: out at PG-13, at PG, at G


def _because(kind, by_rule, got):
    said = kind[:1].upper() + kind[1:]
    if got > by_rule:
        said += ", in the words of worse scenes"
    return said + (": filtered at every level." if got > 2 else ": may stay from %s on." % levels.LEVELS[got])


def stays(tag):
    """(the mildest level a moment may stay at by its own sentence, or None; one sentence why). A moment that is none of
    the rules' (a kiss, nudity, a word) goes by levels.grade, as it did."""
    seen = rule(tag)
    if seen is None:
        said = levels.grade(tag)
        return (said, "") if said in _STAY else (None, "Filtered at every level." if said else "Nobody wrote what is seen.")
    by_rule = levels.LEVELS.index(seen[0])
    try:
        got = weighed(str(tag.get("description") or ""), levels._leaf(tag), by_rule, seen[1])
    except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
        return None, "The judge has nothing to go by (%s)." % type(exc).__name__
    return (levels.LEVELS[got] if got < 3 else None), _because(seen[1], by_rule, got)


def grade(tag):
    """The mildest level alone, None for none: what plan.JUDGE is asked, as levels.grade is."""
    return stays(tag)[0]


def hard(tag):
    """The hard rules that hold on Trust (harder.on_trust), as levels.floor gives those that hold without it."""
    return harder.on_trust(tag)
