#!/usr/bin/python3
"""How bad a moment is by its own sentence, learned from people's grades: what Trust goes by for violence, gore, drugs and what is medical.

Decided 2026-12-30. With Trust off nobody asks this: a heading's own rule and the floor hold then (plan.unjudged).

    stays(tag) -> (the mildest level it may stay at, "G", "PG" or "PG-13"; None: at none, or nobody can say;  one sentence why)

TWO ANSWERS, AND THE STRICTER ONE COUNTS. The rules (acts.py) read who does what to whom. The weights (judge.json) are sums
over single words and pairs of words, over the heading and over what the rules said; 5,200 sentences graded by hand taught
them. They look for what the rules do not know a word for, so they only ever make an answer stricter. What is sexual, and
what is done to a child, is out before either is asked.

HOW GOOD IT IS, on 2,800 of those sentences, each judged by weights that had seen none of its film: at PG-13 1.7 in 100 of
what belongs out stay in and 13 in 100 of what may stay are filtered; at PG 0.8 and 33. On 720 that never taught anything:
1.8 and 13, 2.0 and 31. None was two levels too mild. Two careful people differ on 6 to 8 of 100, nearly always by one level.

THE POINTS OF DOUBT (judge.json, "points") say how sure it has to be that a moment may stay, for each kind of heading and each
level. They were set so that what is wrongly left in stays under 2 in 100; whoever moves one has to measure again.

judge.json HOLDS NO SENTENCE of any list, only words and pairs that stand in three graded ones or more, and no name of a
person. A sentence nobody has read gets an answer like any other. Without the file every such moment is filtered.
Same sentence, same answer: no model process, no network, no clock."""
import json
import os
import re

import acts
import harder
import levels

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "judge.json")
_STAY = levels.LEVELS[:3]
_AREA = dict([(leaf, "drugs") for leaf in acts.DRUGS] + [(leaf, "medical") for leaf in acts.MEDICAL])
_LEARNED = []                   # what is in the file, once it was read

# WHAT IS SEEN AND IS NOT SEXUAL HAS ITS LEVEL FROM ITS SENTENCE, the heading is only a hint. Of the floor (levels.floor) these stay above it.
_OUT = (levels.NUDITY, levels.SEX, levels.TOUCH, levels.ASSAULT, levels.CHILD, levels.YOUNG)
_SEXUAL = re.compile(r"\b(?:sex\w*|erotic\w*|orgasm\w*|porn\w*|prostitut\w*|brothels?|hookers?|strippers?|masturbat\w*|ejaculat\w*|semen|condoms?|suggestive\w*|seduc\w*|rap(?:e|es|ed|ing|ists?)"
                     r"|molest\w*|incest\w*|penis\w*|vagina\w*|erections?|lingerie|making out|makes? out|intercourse|pedophil\w*)\b")
_IN_A_FIGHT = re.compile(r"\b(?:straddl\w*|thrust\w*|mount\w*|grinds?|grinding)\b(?! (?:[\w']+ ){0,4}?(?:hips?|pelvis|groin))")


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


def weighed(text, leaf, level, kind):
    """The level's number once the weights had their say: never milder than the rules' (`level`)."""
    m = _learned()
    got = [m["weights"][x] for x in _signs(text, leaf, level, kind, m["left_out"]) if x in m["weights"]]
    points = m["points"][_AREA.get(leaf, "violence")]
    return max([level] + [3 - k for k in range(3) if m["base"][k] + sum(v[k] for v in got) > points[k]])      # k: out at PG-13, at PG, at G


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


def floor(tag):
    """The hard rules that hold on Trust beside levels.floor (harder.py), as levels.floor gives them."""
    return harder.floor(tag)
