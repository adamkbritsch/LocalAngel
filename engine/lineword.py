#!/usr/bin/python3
"""How a line that is said behind a silent black screen is WORDED for the edition's level.

spoken.py finds the lines people say while a scene is black with its sound off; this module
decides what each one reads (and, spoken by a generated voice, SAYS) at G, PG and PG-13. It is
the one place for that: pass2.spoken_for calls `fit` last, so a caption and a voice can never
word a line differently.

WHY. The caption was the film's own line, letter for letter, minus the listed words. MEASURED
2026-12-28 on Pulp Fiction at PG: the screen was black and silent because of a sex scene and
read "Will you give me oral pleasure?"; during the assault it printed what the attackers
shouted ("Yeah! Yeah, baby!"); and two lines VidAngel mutes for what they SAY were printed
under the mute. The user's rules: "make sure the summary doesn't detract from the main goal of
'censorship'" and, of a line said again by a voice, "without the sexual undertones"
(2026-12-27, 2026-12-28); and of a G edition "say they kissed, lying is okay or revising the
statement if the plot is still maintained".

THE RULE.
  - A SEXUAL LINE is reworded where a plain replacement keeps what the line does in the
    conversation, down a ladder: PG-13 may say people make love or have sex, PG that they make
    love, G that they kiss. Where no plain replacement does, it is left out. What only answers
    a line that was left out ("But not yet.") goes with it.
  - URGING ("Don't stop", "Come on!", "Yes, baby!") in a scene filtered for sex is the sound of
    the scene in words, and is left out at every level. A "Yes." that answers a question stays.
  - IN AN ASSAULT a shout is left out at every level. A calm line stays: it is the plot. At G
    somebody being held down is not said.
  - A LINE VIDANGEL MUTES FOR WHAT IS SAID (a sound-only tag under Sex) is reworded or left
    out at every level.
  - A MUTED WORD'S DASH is closed up where grammar alone does it ("Shut the \u2014 up!"). No clean
    word is ever chosen here: which word stands for which is the user's to say.

Words that are sexual only because of the scene they are said in ("kiss it", "come on") are
looked at only in such a scene.

Everything here is PURE. Never a gate: pass2 keeps the film's own lines out of the render, not
the render out of the world, if this ever fails."""
import re

import captions
import describe
import timing
import vidangel

MASK = "\u2014"                 # spoken.MASK: what a muted word was printed as

# A scene in which an ordinary word can be a sexual one, by the label its black screen carries.
ASSAULT_LABELS = (vidangel.ASSAULT_LABEL,)
SEXUAL_LABELS = ("Sex", vidangel.CONTENT_LABEL, "Nudity & Immodesty", "Kissing") + ASSAULT_LABELS
SEXUAL_CATEGORY = "sexual"

# A shout: an exclamation this short. A longer one tells somebody something ("Somebody is
# coming down the stairs!").
SHOUT_WORDS = 4
# What hangs on a line left out: said this soon after it.
HANGS_ON_S = 5.0
# A reworded line is not said again this soon ("Will you kiss me?" stands for two lines).
AGAIN_S = 10.0
# A "Yes." is an answer when a question ended this recently.
ANSWER_S = 4.0

LITERAL, PLAIN, SOFT = describe.LITERAL, describe.PLAIN, describe.SOFT
OUT = None                      # a rewrite that leaves the whole sentence out


def _to(literal, plain, soft):
    return {LITERAL: literal, PLAIN: plain, SOFT: soft}


KEEP = r"\g<0>"
_WHO = r"(me|you|him|her|us|them)"
_NEVER = _to(OUT, OUT, OUT)
_GROWN = _to(KEEP, OUT, OUT)            # a PG-13 film says it; lower levels do not
_TOUCH = r"(?:kiss|lick|suck|taste|touch|stroke|rub)"

# (pattern, {grade: replacement}). In order; each sees what the one before it left.
# Sexual wherever it is said.
# A line that names an act keeps what it does in the story (the user, 2026-12-28: the sound
# behind a black screen "should still stick to the plot, that's the 2nd most important point,
# immediately behind censorship"): it is reworded wherever plain words do that. What is left out
# names a body or the act itself and tells the story nothing.
_ALL = lambda to: _to(to, to, to)       # noqa: E731
_EXPLICIT = [(re.compile(p, re.I), to) for p, to in (
    (r"\bgive %s (?:some |a little )?(?:oral(?: pleasure| sex)?|head|an? (?:blow|hand)[ -]?job)\b"
     % _WHO, _to(r"make love to \1", r"kiss \1", r"kiss \1")),
    (r"\bgiving %s (?:some |a little )?(?:oral(?: pleasure| sex)?|head|an? (?:blow|hand)[ -]?job)\b"
     % _WHO, _to(r"making love to \1", r"kissing \1", r"kissing \1")),
    (r"\b(?:gave|given) %s (?:some |a little )?(?:oral(?: pleasure| sex)?|head|an? (?:blow|hand)[ -]?job)\b"
     % _WHO, _to(r"made love to \1", r"kissed \1", r"kissed \1")),
    (r"\b(?:go) down on %s\b" % _WHO, _to(r"make love to \1", r"kiss \1", r"kiss \1")),
    (r"\b(?:goes) down on %s\b" % _WHO, _to(r"makes love to \1", r"kisses \1", r"kisses \1")),
    (r"\b(?:going) down on %s\b" % _WHO, _to(r"making love to \1", r"kissing \1", r"kissing \1")),
    (r"\b(?:went|gone) down on %s\b" % _WHO, _to(r"made love to \1", r"kissed \1", r"kissed \1")),
    (r"\b(?:an? |some )?(?:oral (?:sex|pleasure)|(?:blow|hand|rim)[ -]?jobs?)\b", _ALL("a kiss")),
    (r"\brape (?=(?:%s|someone|somebody|anyone|anybody|people|women|girls)\b)" % _WHO.strip("()"),
     _to(KEEP, "attack ", "hurt ")),
    (r"\braped\b", _to(KEEP, "attacked", "hurt")),
    (r"\braping\b", _to(KEEP, "attacking", "hurting")),
    (r"\brapes (?=\w)", _to(KEEP, "attacks ", "hurts ")),
    (r"\b(?:a |the )?rapes?\b", _to(KEEP, "an attack", "an attack")),
    (r"\b(?:a )?rapist\b", _to(KEEP, "an attacker", "an attacker")),
    (r"\brapists\b", _to(KEEP, "attackers", "attackers")),
    (r"\b(mak(?:e|es|ing)|made) %s (?:so |really |very )?horny\b" % _WHO, _ALL(r"\1 \2 happy")),
    (r"\b(?:so |really |very )?horny\b", _ALL("in the mood")),
    (r"\bforeplay\b", _ALL("kissing")),
    (r"\bturn %s on\b" % _WHO, _to(KEEP, r"make \1 happy", r"make \1 happy")),
    (r"\bturns %s on\b" % _WHO, _to(KEEP, r"makes \1 happy", r"makes \1 happy")),
    (r"\bturned %s on\b" % _WHO, _to(KEEP, r"made \1 happy", r"made \1 happy")),
    (r"\bturning %s on\b" % _WHO, _to(KEEP, r"making \1 happy", r"making \1 happy")),
    (r"\b(?:naked|nude)\b", _to(KEEP, "undressed", OUT)),
    (r"\b(?:an? |any )?condoms?\b", _to(KEEP, "protection", OUT)),
    (r"\bhave sex with\b", _to(KEEP, "make love to", "kiss")),
    (r"\b(?:having|has) sex with\b", _to(KEEP, "making love to", "kissing")),
    (r"\bhad sex with\b", _to(KEEP, "made love to", "kissed")),
    (r"\bhave sex\b", _to(KEEP, "make love", "kiss")),
    (r"\bhaving sex\b", _to(KEEP, "making love", "kissing")),
    (r"\bhad sex\b", _to(KEEP, "made love", "kissed")),
    (r"\bmake love to\b", _to(KEEP, KEEP, "kiss")),
    (r"\bmaking love to\b", _to(KEEP, KEEP, "kissing")),
    (r"\bmade love to\b", _to(KEEP, KEEP, "kissed")),
    (r"\bmake love\b", _to(KEEP, KEEP, "kiss")),
    (r"\bmaking love\b", _to(KEEP, KEEP, "kissing")),
    (r"\bmade love\b", _to(KEEP, KEEP, "kissed")),
    (r"\b(?:orgasms?|climax(?:ed|ing)?|erections?|hard-on|boner|penis|vagina|clit(?:oris)?"
     r"|genitals?|masturbat\w+|threesome|semen|sperm|sodom\w+)\b", _NEVER),
    (r"\b(?:come|coming|came|cum|cumming) (?:inside|in|on) %s\b" % _WHO, _NEVER),
    (r"\bspread (?:your|her|his) legs\b", _NEVER),
    (r"\btouch(?:ing)? (?:yourself|myself|himself|herself)\b", _NEVER),
    (r"\b(?:sexual|breasts?|nipples?)\b", _GROWN),
)]
# Sexual because of the scene it is said in.
_IN_THE_SCENE = [(re.compile(p, re.I), to) for p, to in (
    # The dash our own list leaves for "sex".
    (r"\b(?:have|has) %s with\b" % MASK, _to("make love to", "make love to", "kiss")),
    (r"\bhaving %s with\b" % MASK, _to("making love to", "making love to", "kissing")),
    (r"\bhad %s with\b" % MASK, _to("made love to", "made love to", "kissed")),
    (r"\b%s (?:my|your|his|her) (?!hands?\b|face\b|cheeks?\b|heads?\b|hair\b|lips\b|mouth\b"
     r"|arms?\b|back\b|foreheads?\b|necks?\b|feet\b|foot\b|shoulders?\b)\w+" % _TOUCH, _NEVER),
    (r"\b(?:lick|suck|taste) (?:it|this|that|me|there|down there)\b", _to("kiss me", "kiss me", "kiss me")),
    (r"\b(?:kiss|touch|stroke|rub) (?:it|this|that|there|down there|me there|me down there)\b",
     _to("kiss me", "kiss me", "kiss me")),
    (r"\b(?:inside|deeper in|on top of|behind) (?:of )?me\b", _to(OUT, OUT, OUT)),
    (r"\b(?:i'm|i am|i'm gonna|i'm going to|gonna|make me|made me|are you|did you) (?:come|coming|came|cum|cumming)"
     r"(?=[.!?,\u2014]|$)", _NEVER),
    (r"\b(?:take|taking|took|get|getting|got) (?:off )?(?:your|my|her|his|those|that|these) "
     r"(?:clothes|shirt|pants|dress|skirt|bra|panties|underwear|top|robe|trousers|nightgown)"
     r"(?: off)?\b", _GROWN),
    (r"\b(?:undress|strip)\b", _GROWN),
    (r"\b(want|wants|going|gonna|like|let me|got) to do (?=first\b|next\b)", _to(r"\1 ", r"\1 ", r"\1 ")),
    (r"\b(?:to|gonna|gotta|let me|wanna|will you|come on and) do (?:me|her|him|them)\b"
     r"(?! an?\b| the\b| some\b| any\b| no\b| that\b| this\b| good\b| harm\b| right\b| wrong\b)",
     _GROWN),
    (r"\b(?:sleep|slept|sleeping) with (?=me\b|you\b|him\b|her\b|us\b|them\b)",
     _to(KEEP, KEEP, "kiss ")),
)]
# In an assault, and in a line VidAngel mutes for what it says: "do it" is the assault.
_DO_IT = (re.compile(r"\b(do|doing|did|done|does) it\b", re.I), r"\1 this")
_HELD_DOWN = re.compile(
    r"\b(?:hold|holding|held|pin|pinned|tie|tied|grab|bend) (?:him|her|his|them|their|me|still"
    r"|down|on to)\b", re.I)

# Words a scene's urging is made of: a sentence of nothing else, with one of the first set in
# it, says nothing to anybody. The second set alone is a line that broke off ("It's...").
_URGES = frozenset(
    "yeah yes yep oh ah ooh uh mm mmm god jesus baby come go more harder faster deeper slower "
    "stop keep good feels big".split())
_URGING = _URGES | frozenset(
    "my honey babe on now do don't dont right there here like that just going give it to me "
    "please ready again so feel boy girl that's thats it's its the this way easy".split())
_RIGHT_THERE = re.compile(r"\bright (?:there|here)\b|\blike that\b", re.I)
# ... but some sentences made of them are talk ("Give it to me.", "Come here.", "That's it.").
_TALK = re.compile(
    r"^(?:come here|come to me|give (?:it|that|this) to me|(?:it's|that's|this is) (?:here|me|now)"
    r"|that's my (?:girl|boy|baby)|go|go now|go there|go on|right here|here|there|now|please"
    r"|it's me|come on now|right now|that's right|good|good girl|good boy|right|easy|ready"
    r"|my (?:girl|boy|baby)|baby|honey|babe)$", re.I)
_BARE_YES = frozenset(("yes", "yeah", "yep"))

# A line that hangs on the one before it is made of these alone.
_HANGS_ON = frozenset(
    "but and so then you me i he she we they him her us first last okay ok alright all right yes "
    "no not yet yeah now again please it that this there here what why how when who can will do "
    "does did don't dont won't could would should is are was be if too also either sure maybe "
    "really like good more after before later wait stop well mm".split())

_WORD = re.compile(r"[A-Za-z][A-Za-z'\u2019]*")
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=\S)")
_TURN = re.compile(r"^\s*-\s+")

_M = MASK
_MENDS = [(re.compile(p, re.I), to) for p, to in (
    # "I don't give a -- (about) ..." is "I don't care (about) ...".
    (r"\b(don't|doesn't|didn't|do not|does not|did not|don\u2019t|doesn\u2019t|didn\u2019t) give (?:a|one) %s" % _M,
     r"\1 care"),
    # "What the -- is going on?", "What the --?"
    (r"\b(what|who|where|why|how|when) (?:the|in the) %s(?=\s+[a-z]|[?!.,])" % _M, r"\1"),
    # "Shut the -- up!", "Get the -- out of here."
    (r" the %s (?=(?:up|down|out|off|away|back|over|in here|outta)\b)" % _M, " "),
    # "-- it, hold his arm.", "--, that hurt."
    (r"^%s(?: (?:it|you|off|me|this|that))?\s*[,!.]+\s*" % _M, ""),
    # "Come on, --!", "normal hips, normal --,", "Listen to me, you --."
    (r",\s*(?:[\w'\u2019]+\s)?%s(?=\s*(?:[,.!?]|$))" % _M, ""),
)]


def _words(text):
    return [w.lower().replace("\u2019", "'") for w in _WORD.findall(text or "")]


def kinds_at(moments, lo, hi):
    """PURE. What the frames [lo, hi) are filtered for, as far as a line's wording goes: a set
    of "assault", "sexual" (any scene in which an ordinary word can be a sexual one, an
    assault among them) and "said" (VidAngel mutes the line itself: a sound-only tag under
    Sex; under violence such a tag is a noise, and the lines over it are shown)."""
    out = set()
    for m in moments or []:
        if not isinstance(m, dict) or m.get("decision") not in ("blackout", "blackout+mute", "mute"):
            continue
        try:
            a, b = int(m["start_frame"]), int(m["end_frame"])
        except (KeyError, TypeError, ValueError):
            continue
        if a >= hi or b <= lo:
            continue
        label = m.get("label")
        if m.get("category") == "language":
            if m["decision"] == "mute" and label in SEXUAL_LABELS \
                    and isinstance(m.get("vidangel"), dict) and m["vidangel"].get("sound_only"):
                out.update(("said", "sexual"))
            continue
        if label in ASSAULT_LABELS:
            out.add("assault")
        if label in SEXUAL_LABELS or m.get("category") == SEXUAL_CATEGORY:
            out.add("sexual")
    return out


def mend(text):
    """PURE. A line with its muted words' dashes closed up where grammar alone does it. A dash
    that cannot be closed stays: something was said there."""
    for pattern, to in _MENDS:
        text = pattern.sub(to, text)
    text = re.sub(r"\s+([,.!?])", r"\1", " ".join(text.split()))
    return text if _words(text) else ""


def _urging(sentence):
    """PURE. Is this sentence nothing but urging?"""
    words = _words(sentence.replace(MASK, " "))
    return bool(words) and all(w in _URGING for w in words) \
        and (any(w in _URGES for w in words) or bool(_RIGHT_THERE.search(sentence)))


def _is_talk(sentence):
    """PURE. Is a sentence made of urging's words something people also just say? Only when it
    is not shouted."""
    return not sentence.rstrip().endswith("!") \
        and bool(_TALK.match(" ".join(_words(sentence.replace(MASK, " ")))))


def _shout(sentence):
    """PURE. Is this sentence a shout (short, and an exclamation)?"""
    return sentence.rstrip().endswith("!") and len(_words(sentence)) <= SHOUT_WORDS


def word_sentence(sentence, kinds, grade, answers=False):
    """PURE. (text or None, why). One sentence as this level words it. `why` is None when it is
    the film's own words, "reworded", "sexual" (left out, and what hangs on it goes too),
    "urging" or "shout". `answers`: a question was asked just before it."""
    was = sentence
    rules = list(_EXPLICIT) + (_IN_THE_SCENE if "sexual" in kinds else [])
    for pattern, to in rules:
        if not pattern.search(sentence):
            continue
        new = to[grade]
        if new is None:                 # OUT
            return None, "sexual"
        sentence = pattern.sub(new, sentence)
    if "assault" in kinds or "said" in kinds:
        sentence = _DO_IT[0].sub(_DO_IT[1], sentence)
    if "assault" in kinds:
        if _shout(sentence):
            return None, "shout"
        if grade == SOFT and _HELD_DOWN.search(sentence):
            return None, "shout"
    if "sexual" in kinds and _urging(sentence) and not _is_talk(sentence):
        if not (answers and _words(sentence)[0] in _BARE_YES and len(_words(sentence)) == 1):
            return None, "urging"
    return sentence, ("reworded" if sentence != was else None)


def _capital(text):
    m = re.search(r"[A-Za-z]", text)
    return text if not m else text[:m.start()] + text[m.start()].upper() + text[m.start() + 1:]


def word_turn(turn, kinds, grade, answers=False):
    """PURE. (text, whys). What one person says in one caption. `whys` is the set of what was
    done to it (word_sentence, and "mended")."""
    flat = " ".join(turn.split())
    opened = flat[:1].isupper() or not _WORD.search(flat[:2])
    mended = mend(flat) if MASK in flat else flat
    whys = set(["mended"] if mended != flat else [])
    if not mended:
        return "", whys | set(["shout"])
    out = []
    for s in _SENTENCE.split(mended):
        text, why = word_sentence(s, kinds, grade, answers)
        if why:
            whys.add(why)
        if text:
            out.append(text)
        answers = s.rstrip().endswith("?")
    said = " ".join(out)
    if said and said != flat and (opened or whys - set(["mended"])):
        said = _capital(said)
    return said, whys


def fit(rows, moments, rate, tier):
    """PURE. ([row], info): spoken.lines' rows as an edition at `tier` words them, in film
    order. A row keeps its id and its frames; one whose words are not the film's own carries
    "reworded": True, one that still has a muted word's dash in it "masked": True. The rows
    handed in are not changed. `info` counts what was "reworded", "masked" and "left_out"."""
    info = {"reworded": 0, "masked": 0, "left_out": 0}
    grade = describe.grade(tier)
    fps = captions._fps(rate)
    out = []
    asked = None                # the frame a question ended at
    hangs = None                # the frame a sexual line left out ended at
    again = None                # (text, frame) of the last reworded line
    for r in sorted(rows or [], key=lambda r: (int(r["start_frame"]), int(r["end_frame"]))):
        lo, hi = int(r["start_frame"]), int(r["end_frame"])
        kinds = kinds_at(moments, lo, hi)
        text = str(r.get("text") or "")
        lines = text.split("\n")
        turns = lines if len(lines) > 1 and all(_TURN.match(x) for x in lines) else [text]
        spoken, whys = [], set()
        answers = asked is not None and fps > 0 and lo - asked <= ANSWER_S * fps
        for turn in turns:
            said, why = word_turn(_TURN.sub("", turn), kinds, grade, answers)
            whys |= why
            if said:
                spoken.append(said)
        # VidAngel takes this line for what it says. Which of its words, nobody can tell: it
        # is shown only when something in it was reworded.
        if "said" in kinds and "reworded" not in whys and spoken:
            spoken = []
            whys.add("sexual")
        if spoken and not whys and hangs is not None and lo - hangs <= HANGS_ON_S * fps \
                and all(w in _HANGS_ON for w in _words(" ".join(spoken))):
            spoken = []
            whys.add("sexual")
        asked = hi if text.rstrip().endswith("?") else asked
        if not spoken:
            info["left_out"] += 1
            hangs = hi if "sexual" in whys else hangs
            continue
        changed = bool(whys)
        if changed:
            shown = "\n".join("- " + s for s in spoken) if len(spoken) > 1 else spoken[0]
            if len(spoken) == 1 or any(len(s) > captions.SPOKEN_WRAP for s in spoken):
                shown = "\n".join(captions.wrap(" ".join(shown.split()), captions.SPOKEN_WRAP,
                                                captions.MAX_SPOKEN_LINES))
            if again and again[0] == shown and lo - again[1] <= AGAIN_S * fps:
                info["left_out"] += 1
                continue
            again = (shown, hi)
        else:
            shown = text
        hangs = None
        row = dict(r, text=shown)
        if changed:
            row["reworded"] = True
            info["reworded"] += 1
        if MASK in shown:
            row["masked"] = True
            info["masked"] += 1
        out.append(row)
    return out, info
