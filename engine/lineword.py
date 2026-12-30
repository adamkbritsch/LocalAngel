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
  - THE PLOT COMES SECOND, RIGHT AFTER CENSORSHIP (user-dictated 2026-12-28, of the sound behind
    a black screen: "should still stick to the plot, that's the 2nd most important point,
    immediately behind censorship"). So a line loses the words its level can't have, never the
    whole of what it says; in doubt it stays, reworded.
  - A SEXUAL LINE is reworded so that it keeps what it does in the conversation, down a ladder:
    PG-13 may say people make love or have sex, PG that they make love, G that they kiss. A
    body's part becomes the person ("He touched me."). What is left out is only the sound of the
    scene in words, and what hangs on it ("Me too."). A refusal ("Stop.", "No.") always stays.
  - URGING ("Don't stop", "Come on!", "Yes, baby!") in a scene filtered for sex is the sound of
    the scene in words, and is left out at every level. A "Yes." that answers a question stays.
  - IN AN ASSAULT a shout is left out at every level, and so is undressing somebody below PG-13.
    A calm line stays: it is the plot. At G somebody being held down is not said.
  - A LINE VIDANGEL MUTES FOR WHAT IS SAID (a sound-only tag under Sex) is shown only where
    something in it was reworded: which of its words VidAngel means, nobody can tell.
  - A MUTED WORD. spoken.lines says which word each dash stands for (a row's "muted"). After the
    rules above, so that none stands in for a sexual word, it becomes a clean one: a silly word
    where the switch "Silly words" is on (sillyword.py), else a plain one (plainword.py). Nobody
    moved the switch: silly at G, plain at PG and PG-13 (user-dictated 2026-12-28 and 12-29).
    The same line gets the same words every time. Of a word neither list knows, a gap grammar can
    close is closed ("Shut the \u2014 up!"), and any other dash stays.
  - WHAT THE WORD LIST DOES NOT KNOW ("knocked up", "a hooker", "busting my balls") is worded by
    `_EXPLICIT` as well, wherever it is said, from the level that cannot have it down. The hub's
    training films (2026-12-29) are where it learns more of them.

`fit` words whole lines; `slots` is the same line with nothing changed but its muted words, for a
mute with the picture showing (muteword.py), where the rest of it is the film's own sound.

Words that are sexual only because of the scene they are said in ("kiss it", "come on") are
looked at only in such a scene.

Everything here is PURE. Never a gate: pass2 keeps the film's own lines out of the render, not
the render out of the world, if this ever fails."""
import difflib
import re

import captions
import cleartalk
import describe
import pairs
import plainword
import sillyword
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
_ALL = lambda to: _to(to, to, to)       # noqa: E731
_BELOW = lambda to: _to(KEEP, to, to)   # noqa: E731  a PG-13 film says it; lower levels do not
_TOUCH = r"(?:kiss|lick|suck|taste|touch|stroke|rub)"
# A muted word's place: a bare dash, or (inside this module) the word itself between marks.
OPEN, CLOSE = sillyword.OPEN, sillyword.CLOSE

def _list(tier, silly=None, mutes=None):
    """PURE. The list a muted word's clean one comes from. HOW MILD a line is goes by the wording; WHICH WORD stands in a
    muted word's place goes by the switch "Silly words" (plan.silly): True, False, or anything else for the level's
    own, which is on at G alone. An edition that mutes "jerk" and "darn" (`mutes`: describe.words_muted) puts none in."""
    if silly is True or describe.grade(tier) == SOFT and silly is not False:
        return sillyword.SILLY
    return plainword.MILD if describe.words_muted(tier, mutes) & {"mild", "childish"} else plainword.TABLE


def _worded_at(tier, wording):
    """PURE. How mildly a line is worded: at the level `wording` names (plan.wording), or the edition's own."""
    return describe.grade(wording if wording in describe.WORDS_MUTED else tier)


_M = "(?:%s|%s[^%s]*%s)" % (MASK, OPEN, CLOSE, CLOSE)

_PART = r"(?:penis(?:es)?|vaginas?|clit(?:oris)?|genitals?|testicles?|scrotum)"
_BREAST = r"(?:(?<!chicken )(?<!turkey )(?<!duck )breasts|nipples?)"
_HIS = r"(my|your|his|her|their)"
_ME = {"my": "me", "your": "you", "his": "him", "her": "her", "their": "them"}
_I = {"my": "I", "your": "you", "his": "he", "her": "she", "their": "they"}
_BE = {"my": ("am", "was", "have"), "your": ("are", "were", "have"), "his": ("is", "was", "has"),
       "her": ("is", "was", "has"), "their": ("are", "were", "have")}


def _person(m):
    """"my breasts" -> "me"."""
    return _ME[m.group(1).lower()]


def _subject(m):
    """"Your breasts are" -> "You are": a body's part that does something is the person."""
    who, verb = m.group(1).lower(), m.group(2)
    now, was, have = _BE[who]
    verb = {"is": now, "are": now, "was": was, "were": was, "has": have, "have": have}.get(
        verb.lower(), verb)
    if who in ("my", "your", "their") and verb == m.group(2) and re.search(r"[^s]s$", verb):
        verb = verb[:-1]
    return "%s %s" % (_I[who], verb)


def _shoulders(m):
    """"my left breast", "your boobs": what is shown or talked about becomes another part."""
    side = m.group(2) or ""
    one = side or not re.search(r"s$", m.group(0), re.I)
    return "%s %sshoulder%s" % (m.group(1), side, "" if one else "s")


# WHOM. A line that names the act names a person right after it: "my wife", "somebody", or "him"
# with nothing after it that he could own or be hit on ("banged her head", "nailed him down").
_KIN = (r"(?:wife|husband|girlfriend|boyfriend|fianc[e\u00e9]e?|sister|brother|mother|mom|mama|daughter"
        r"|cousin|aunt|friend|boss|secretary|maid|nanny|babysitter|teacher|student|roommate|ex|girl|woman"
        r"|guy|chick|hooker|stripper|nurse|waitress|neighbor)s?")
_ROOM = (r"(?:bed|car|cab|back ?seat|kitchen|shower|tub|bathroom|elevator|desk|table|couch|sofa|floor"
         r"|bedroom|pool|office|beach|closet|hallway|stairs|truck|van|hotel|motel|parking lot|barn|tent"
         r"|woods|bathtub|jacuzzi|plane|limo|coat ?room|mail ?room)")
_IN_A_ROOM = r"(?:in|on) (?:the|a|an|my|your|his|her|our|their) (?:\w+ )?%s\b" % _ROOM
_HOW_LONG = (r"(?:all (?:night|day|weekend)|last night|tonight|yesterday|once|twice|again|yet|(?:two|three|four"
             r"|five|six|ten|\d+) times|every (?:night|day|time)|for (?:hours|days)|like (?:an? )?(?:animals?"
             r"|rabbits?|bunnies|dogs?|teenagers|newlyweds|crazy))")
_THEN = (r"(?=\s*(?:[.,!?;:\u2026\u2014\"]|$)|\s+(?:%s|%s|and|or|but|when|while|if|because|so|too|first|before"
         r"|after|until|till|anyway)\b)" % (_HOW_LONG, _IN_A_ROOM))
_SOMEONE = r"(?:somebody|someone|everybody|everyone|anybody|anyone|other (?:women|men|people|girls|guys))"
_KINFOLK = (r"(?:(?:my|your|his|her|their|our|the|an?|that|some|every|another|other people's) (?:\w+ )?%s"
            r"|%s)\b" % (_KIN, _SOMEONE))
_WHOM = r"(?:%s|(?:me|you|him|her|us|them)\b%s)" % (_KINFOLK, _THEN)


def _verbs(said, literal, plain, soft, whom=_WHOM):
    """The four forms of one verb before somebody: [(pattern, {grade: replacement})]."""
    return [(r"\b%s (?=%s)" % (s, whom), _to(*(x and x[i] + " " if x is not KEEP else KEEP
                                              for x in (literal, plain, soft))))
            for i, s in enumerate(said)]


_KISS = ("kiss", "kisses", "kissed", "kissing")
_SLEEP = ("sleep with", "sleeps with", "slept with", "sleeping with")
_CHEAT = ("cheat", "cheats", "cheated", "cheating")
_SLUR = (r"(?:wop|guinea(?! pig| fowl| hen)|greaseball|polack|jigaboo|moolie|heeb|hebe|yid|lesbo"
         r"|homo(?! sapiens| erectus| habilis| milk))")

def _slur(m):
    """Straight before a noun the slur goes ("You ... bastard"); else it is somebody."""
    if not m.group(2) and sillyword._names("", sillyword.bare(m.string[m.end():])):
        return m.group(1)
    return "%s fella%s" % (m.group(1), m.group(2))


_OPENS = r"(?:(?<=^)|(?<=, )|(?<=\bthat )|(?<=\bbecause )|(?<=\band ))"

# (pattern, {grade: replacement}). In order; each sees what the one before it left. What is left
# out (OUT) is the sound of a scene and tells the story nothing.
# Sexual wherever it is said.
_EXPLICIT = [(re.compile(p, re.I), to) for p, to in (
    (r"\b(?:into |like )?(?:the|a) tip of (?:an? |the |your |my |his )?%s" % _PART,
     _ALL(lambda m: (m.group(0).split()[0] + " " if m.group(0).split()[0].lower() in ("into", "like")
                     else "") + "a ticklish spot")),
    (r"\bone in (?:my|her|his|your) (?:%s|%s)\b" % (_PART, _BREAST), _ALL("one where you can't see it")),
    (r"\bgive %s (?:some |a little )?(?:oral(?: pleasure| sex)?|head(?! (?:start|of|first|to toe|on)\b)|an? (?:blow|hand)[ -]?job)\b"
     % _WHO, _to(r"make love to \1", r"kiss \1", r"kiss \1")),
    (r"\bgiving %s (?:some |a little )?(?:oral(?: pleasure| sex)?|head(?! (?:start|of|first|to toe|on)\b)|an? (?:blow|hand)[ -]?job)\b"
     % _WHO, _to(r"making love to \1", r"kissing \1", r"kissing \1")),
    (r"\b(?:gave|given) %s (?:some |a little )?(?:oral(?: pleasure| sex)?|head(?! (?:start|of|first|to toe|on)\b)|an? (?:blow|hand)[ -]?job)\b"
     % _WHO, _to(r"made love to \1", r"kissed \1", r"kissed \1")),
    (r"\b(?:go) down on %s\b" % _WHO, _to(r"make love to \1", r"kiss \1", r"kiss \1")),
    (r"\b(?:goes) down on %s\b" % _WHO, _to(r"makes love to \1", r"kisses \1", r"kisses \1")),
    (r"\b(?:going) down on %s\b" % _WHO, _to(r"making love to \1", r"kissing \1", r"kissing \1")),
    (r"\b(?:went|gone) down on %s\b" % _WHO, _to(r"made love to \1", r"kissed \1", r"kissed \1")),
    (r"\b(?:an? |some |the )?(?:oral (?:sex|pleasure)|anal (?:sex|intercourse)|(?:blow|hand|rim)[ -]?jobs?)\b", _ALL("a kiss")),
    (r"\b(?:come|cum) inside (?:of )?(me|her|you)\b", _to(r"make love to \1", r"make love to \1", r"kiss \1")),
    (r"\b(?:coming|cumming) inside (?:of )?(me|her|you)\b",
     _to(r"making love to \1", r"making love to \1", r"kissing \1")),
    (r"\bcame inside (?:of )?(me|her|you)\b", _to(r"made love to \1", r"made love to \1", r"kissed \1")),
    (r"\brape (?=(?:%s|someone|somebody|anyone|anybody|people|women|girls)\b)" % _WHO.strip("()"),
     _to(KEEP, "attack ", "hurt ")),
    (r"\braped\b", _to(KEEP, "attacked", "hurt")),
    (r"\braping\b", _to(KEEP, "attacking", "hurting")),
    (r"\brapes (?=\w)", _to(KEEP, "attacks ", "hurts ")),
    (r"\bthe rape\b", _BELOW("the attack")),
    (r"\b(?:a )?rapes?\b", _BELOW("an attack")),
    (r"\ba rapist\b", _BELOW("an attacker")),
    (r"\brapist\b", _BELOW("attacker")),
    (r"\brapists\b", _BELOW("attackers")),
    (r"\bsodomi[sz]e\b", _to("attack", "attack", "hurt")),
    (r"\bsodomi[sz]ed\b", _to("attacked", "attacked", "hurt")),
    (r"\bsodomi[sz]ing\b", _to("attacking", "attacking", "hurting")),
    (r"\bsodomy\b", _ALL("an attack")),
    (r"\b(mak(?:e|es|ing)|made) %s (?:so |really |very )?horny\b" % _WHO, _ALL(r"\1 \2 happy")),
    (r"\b(?:so |really |very )?horny\b", _ALL("in the mood")),
    (r"\bforeplay\b", _ALL("kissing")),
    (r"\bturn %s on\b" % _WHO, _BELOW(r"make \1 happy")),
    (r"\bturns %s on\b" % _WHO, _BELOW(r"makes \1 happy")),
    (r"\bturned %s on\b" % _WHO, _BELOW(r"made \1 happy")),
    (r"\bturning %s on\b" % _WHO, _BELOW(r"making \1 happy")),
    (r"\b(?:naked|nude)\b(?! (?:truth|eyes?|ambition|flames?))", _BELOW("undressed")),
    (r"\b(?:an? |any )?condoms?\b", _BELOW("protection")),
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
    (r"\bsexual(?:ly)? (?=(?:assault|abuse|harass|offen[cds]|predator|attack|violen|misconduct))",
     _BELOW("")),
    (r"\bsexually transmitted\b", _BELOW("catching")),
    (r"\bsexually\b", _BELOW("romantically")),
    (r"\bsexual\b", _BELOW("romantic")),
    (r"\b(opposite|same|other) sex\b", _BELOW(r"\1 kind")),
    (r"\bsexy\b", _to(KEEP, "lovely", "snazzy")),
    (r"\bsex\b", _BELOW("romance")),
    (r"\b(?:a )?threesome\b", _BELOW("a date for three")),
    (r"\bthreesomes\b", _BELOW("dates for three")),
    (r"\b(?:an? |the )?orgasms?\b", _ALL("a good time")),
    (r"\b(?:an? )?(?:erections?|hard-ons?|boners?)\b(?: for\b)?",
     _ALL(lambda m: "a crush on" if m.group(0).lower().endswith(" for") else "a crush")),
    (r"\bmasturbate\b", _ALL("spend time alone")),
    (r"\bmasturbates\b", _ALL("spends time alone")),
    (r"\bmasturbated\b", _ALL("spent time alone")),
    (r"\bmasturbati(?:ng|on)\b", _ALL("spending time alone")),
    (r"\b(?:semen|sperm)(?= (?:donor|bank|count|whale)s?\b)", _to(KEEP, KEEP, KEEP)),
    (r"\b(?:semen|sperm)\b(?! (?:donor|bank|count|whale))", _BELOW("traces")),
    (_OPENS + _HIS + r" %s ([a-z']+)\b" % _PART, _ALL(_subject)),
    (_OPENS + _HIS + r" %s ([a-z']+)\b" % _BREAST, _BELOW(_subject)),
    (r"\b((?:show|flash|expos|cover|bare|baring)\w*(?: (?:me|you|him|her|us|them|off))?) %s %s\b" % (_HIS, _BREAST),
     _BELOW(r"\1 \2 shoulders")),
    (r"\b((?:show|flash|expos|cover|pull|whip|put|took|take|taking|hid|draw|drew)\w*(?: (?:me|you|him|her|us|them|off|out"
     r"|away|back))*) %s %s\b" % (_HIS, _PART),
     _to(r"\1 \2 private parts", r"\1 \2 private parts", r"\1 \2 underwear")),
    (r"\b%s %s\b" % (_HIS, _PART), _ALL(_person)),
    (r"\b%s %s\b" % (_HIS, _BREAST), _BELOW(_person)),
    (r"\b(?:an? |the )?%s\b" % _PART, _BELOW("private parts")),
    (r"\b(?:the )?nipples? of (?=(?:my|your|his|her)\b)", _BELOW("")),
    (r"\b%s ((?:left |right )?)(?:breast|boob|tit)\b(?! cancer)" % _HIS, _BELOW(_shoulders)),
    (r"\bnipples?\b", _BELOW("chest")),
) + tuple(
    # WHAT OTHER FILMS CALL IT (the hub's training list, 2026-12-29). None of these is on the word
    # list, which knows single words. The insult and the cheating first, then the act.
    [(r"\bgive(s|n)? good head\b", _ALL(r"give\1 good kisses")),
     (r"\b(gave|giving) good head\b", _ALL(r"\1 good kisses")),
     (r"\b(give|gives|gave|giving|get|gets|got|getting) head(?=\s*(?:[.,!?]|$)| in | behind )",
      _ALL(r"\1 kisses")),
     (r"\b(you|a|an|that|this|the|big|fucking|little|some) (?:jerk|jack)-?offs?\b(?=\s*(?:[.,!?]|$)| who\b)",
      _ALL(lambda m: m.group(1) + (" jerks" if m.group(0).lower().endswith("s") else " jerk"))),
     (r"\b(?:jerk|jack|wack|whack|beat)(s|ed|ing|in['\u2019])?[ -]off\b(?! (?:the|a|an|my|your|his|her|their|our|any"
      r"|some|those|these|all|\d+)\b)", _ALL(lambda m: "goof%s off" % (m.group(1) or ""))),
     (r"\bjizz(?:ed|es|ing)\b", _ALL(lambda m: {"d": "made", "s": "makes", "g": "making"}[
         m.group(0)[-1].lower()] + " a mess")),
     (r"\b(?:jizz|jism|cumshots?)\b", _ALL("goo")),
     (r"\b(so|too|be|being|very|really|bit|little) anal\b", _ALL(r"\1 fussy")),
     (r"\beat(ing|s|en)? (?:me|her|him|you) out\b(?! of)",
      _ALL(lambda m: "kiss%s somebody" % {"ing": "ing", "s": "es", "en": "ed"}.get(
          (m.group(1) or "").lower(), ""))),
     (r"\beat(ing|s|en)? (?:an?|the|some|that|my|your|his|her) (?:bitch|girl|woman|chick|broad|lady"
      r"|wife|girlfriend) out\b(?! (?:of|to|on|for|at|there|here|back)\b)",
      _ALL(lambda m: "kiss%s somebody" % {"ing": "ing", "s": "es", "en": "ed"}.get(
          (m.group(1) or "").lower(), ""))),
     (r"\b(?:an )?orgy\b", _ALL(lambda m: "a wild party" if " " in m.group(0) else "wild party")),
     (r"\borgies\b", _ALL("wild parties")),
     (r"\b(?:a )?gang ?-?bang\b", _ALL("a wild party")),
     (r"\b(?:dildo|vibrator|strap-on|butt plug)(s?)\b", _ALL(r"gadget\1")),
     (r"^((?:\W*(?:oh|well|hey|yeah|no|you can(?: just)?|just),? )?)(?:blow|eat) me\b(?=\s*(?:[.,!?]|$))",
      _ALL(r"\1get lost")),
     (r"\bblew (me|him|you|them)\b(?=\s*(?:[.,!?]|$)|\s+(?:%s|%s)\b)" % (_IN_A_ROOM, _HOW_LONG),
      _to(r"made love to \1", r"kissed \1", r"kissed \1")),
     # to cheat, to be cheated
     (r"(?:(?<=^)|(?<=[.,!?;] )|(?<=\bsay )|(?<=\bsaid )|(?<=\bso )|(?<=\bwell )|(?<=\band ))screw "
      r"(?=(?:you|him|her|them|that|this|it|everybody|everyone|me)\b(?! (?:up|over|in|on|into|down|out)\b)"
      r"|(?:the|your|my|his|her|their) [\w']+\b(?! (?:on|in|into|down|off|back|to|together|up)\b))",
      _BELOW("forget ")),
     (r"\bscrew(ed|ing|s)? (me|you|him|her|us|them|people|everybody|my \w+|your \w+) over\b",
      _BELOW(r"cheat\1 \2")),
     (r"\bscrew(ed|ing|s)? (?=(?:me|you|him|her|us|them|people|everybody|my \w+|your \w+) out of\b)",
      _BELOW(r"cheat\1 ")),
     (r"\b(got|get|gets|getting|been) screwed\b(?! (?:in|on|into|down|up|together)\b)",
      _BELOW(r"\1 cheated"))]
    + _verbs(("screw", "screws", "screwed", "screwing"), KEEP, _SLEEP, _KISS,
             r"(?:%s|(?:him|her)\b%s)" % (_KINFOLK, _THEN))
    + _verbs(("screw", "screws", "screwed", "screwing"), KEEP, _CHEAT, _CHEAT,
             r"(?:me|you|us|them)\b%s" % _THEN)
    + _verbs(("bang", "bangs", "banged", "banging"), KEEP, _SLEEP, _KISS)
    + _verbs(("shag", "shags", "shagged", "shagging"), KEEP, _SLEEP, _KISS)
    + _verbs(("hump", "humps", "humped", "humping"), KEEP, ("hug", "hugs", "hugged", "hugging"),
             ("hug", "hugs", "hugged", "hugging"))
    + _verbs(("bone", "bones", "boned", "boning"), KEEP, _SLEEP, _KISS)
    + [(r"\bget(ting|s)? laid\b(?! (?:off|out|up|down|to|by|on|in)\b)",
        _BELOW(lambda m: "find%s a date" % {"ting": "ing", "s": "s"}.get((m.group(1) or "").lower(), ""))),
       (r"\bgot(?:ten)? laid\b(?! (?:off|out|up|down|to|by|on|in)\b)", _BELOW("found a date")),
       (r"\bknock(ed|ing|s)? (me|you|her|somebody|someone|a girl|(?:my|your|his|the|some|that) \w+) up\b"
        r"(?=\s*(?:[.,!?]|$)|\s+(?:and|when|at|with|before|after|in high)\b)",
        _BELOW(lambda m: "%s %s pregnant" % ({"ed": "got", "ing": "getting", "s": "gets"}.get(
            (m.group(1) or "").lower(), "get"), m.group(2)))),
       (r"\bknocked up\b", _BELOW("pregnant")),
       # who and where
       (r"\b(?:hooker|prostitute|call girl|streetwalker)(s?)\b", _BELOW(r"party girl\1")),
       (r"\bprostitution\b", _BELOW("shady business")),
       (r"\bturn(ing)? tricks\b", _BELOW(lambda m: "hustl" + ("ing" if m.group(1) else "e"))),
       (r"\b(?:stripper|pole dancer|exotic dancer)(s?)\b", _BELOW(r"dancer\1")),
       (r"\b(?:strip|titty) (?:club|joint|bar)(s?)\b", _BELOW(r"dance club\1")),
       (r"\blap ?dance(s?)\b", _BELOW(r"dance\1")),
       (r"\bporn(?:o|ographic)? star(s?)\b", _BELOW(r"movie star\1")),
       (r"\bporn(?:o|ographic)? (?=(?:movie|film|flick|video|mag|magazine|picture|tape|site|website|shop"
        r"|store|theater)s?\b)", _BELOW("trashy ")),
       (r"\ba porno\b", _BELOW("a bad movie")),
       (r"\bporn(?:os?|ography)?\b", _BELOW("bad movies")),
       (r"\bbrothel(s?)\b", _BELOW(r"roadhouse\1")),
       (r"\bpimp(s?)\b(?! my\b)", _BELOW(r"crook\1")),
       (r"\bskank\b", _to(KEEP, "floozy", "hooligan")), (r"\bskanks\b", _to(KEEP, "floozies", "hooligans")), (r"\bskanky\b", _BELOW("trashy")),
       (r"\bperv(?:ert)?(s?)\b", _BELOW(r"creep\1")), (r"\bpervy\b", _BELOW("creepy")),
       (r"\b(?:child )?molester(s?)\b|\bp(?:a)?edophile(s?)\b", _BELOW(
           lambda m: "bad men" if m.group(0).lower().endswith("s") else "bad man")),
       (r"\bmolest(?:ed)\b", _to(KEEP, "attacked", "hurt")),
       (r"\bmolesting\b", _to(KEEP, "attacking", "hurting")),
       (r"\bmolest\b", _to(KEEP, "attack", "hurt")),
       (r"\bkinky\b", _BELOW("silly")), (r"\berotic\b", _BELOW("romantic")),
       (r"\barous(?:ed|ing)\b(?! suspicion)", _BELOW("happy")),
       (r"\bone[- ]night stand(s?)\b", _BELOW(r"quick date\1")),
       (r"\bpanties\b", _BELOW("underwear")),
       # bodies
       (r"\b(?:boobs|boobies|knockers|ta-?tas)\b", _BELOW("shoulders")),
       (r"\b(nice|great|big|huge|her|those|fake|your|my) (?:jugs|hooters)\b(?! of\b)", _BELOW(r"\1 shoulders")),
       (r"\b(nice|great|hell of a|quite a|some) rack\b(?=\s*(?:[.,!?]|$)| on\b)", _BELOW(r"\1 smile")),
       (r"\bboob job(s?)\b", _BELOW(r"makeover\1")),
       (r"\b((?:kick|knee|hit|punch|shoot|shot|smack|whack|boot|sock|slug|tase|nail|squeez)\w*(?: [\w']+){0,3}?)"
        r" (?:right |square )?in (?:the|my|your|his|their) (?:balls|nuts|nads|gonads|nutsack|crotch|groin"
        r"|testicles|privates|family jewels)\b", _BELOW(r"\1 where it hurts")),
       (r"\bby the (?:balls|nuts|short hairs)\b", _BELOW("by the collar")),
       (r"\b((?:bust|break|brok)\w*) (my|your|his|her|our|their|everybody's) (?:balls|nuts)\b",
        _BELOW(r"\1 \2 chops")),
       (r"\b(my|your|his|their|our) (?:balls|nuts) off\b", _BELOW(r"\1 toes off")),
       (r"\bballs to the wall\b", _BELOW("full speed")), (r"\bblue balls\b", _BELOW("a headache")),
       (r"\bballsy\b", _BELOW("gutsy")), (r"\bgrow a pair\b(?! of)", _BELOW("toughen up")),
       (r"\bthe balls (?=to (?!the\b))", _BELOW("the nerve ")),
       (r"\b((?:got|has|have|had|take|takes|took|grow|show|showed)(?: (?:some|any|no|real|the|a lot of|the biggest"
        r"|such|more|enough|serious|really))*)(?: (?:big|huge|giant|brass|massive))* balls\b"
        r"(?! (?:in|on|out|and|from|for|left|here|to play|of|at|with)\b)", _BELOW(r"\1 nerve")),
       (r"\b(my|your|his|their) (?:balls|nutsack|ballsack|nads|gonads)\b(?! (?:is|are) (?:in|on|over|under)\b)",
        _BELOW(r"\1 knees")),
       # G alone
       (r"\b(lose|lost|losing|loses|took|take|taking|takes) %s virginity\b" % _HIS,
        _to(KEEP, KEEP, lambda m: "%s %s first kiss" % (
            {"lost": "had", "took": "had", "losing": "having", "taking": "having", "loses": "has",
             "takes": "has"}.get(m.group(1).lower(), "have"), m.group(2)))),
       (r"\bvirginity\b", _to(KEEP, KEEP, "innocence")),
       (r"\b(an?(?: \w+)?) virgin(?=\s*(?:[.,!?]|$)|\s+(?:and|until|till|when|or|at|who|again|anymore)\b)",
        _to(KEEP, KEEP, r"\1 beginner")),
       (r"\bvirgins\b", _to(KEEP, KEEP, "beginners")),
       (r"\bhaving an affair with\b", _to(KEEP, KEEP, "seeing")),
       (r"\bhaving an affair\b", _to(KEEP, KEEP, "seeing somebody")),
       (r"\bhad an affair with\b", _to(KEEP, KEEP, "went out with")),
       (r"\bhad an affair\b", _to(KEEP, KEEP, "went out with somebody")),
       (r"\bhave an affair with\b", _to(KEEP, KEEP, "go out with")),
       (r"\bhave an affair\b", _to(KEEP, KEEP, "go out with somebody")),
       (r"\b(we|they|you two|you guys|and (?:i|me|him|her)|never|just|people|wanna|let's) hook(ed|ing)? up\b"
        r"(?=\s*(?:[.,!?]|$)|\s+(?:with|at|%s|%s)\b)" % (_HOW_LONG, _IN_A_ROOM),
        _to(KEEP, KEEP, lambda m: "%s %s up" % (m.group(1), {"ed": "met", "ing": "meeting"}.get(
            (m.group(2) or "").lower(), "meet")))),
       (r"\bmade out with\b", _to(KEEP, KEEP, "kissed")),
       (r"\bmaking out with\b", _to(KEEP, KEEP, "kissing")),
       (r"\bmake out with (?=%s)" % _WHOM, _to(KEEP, KEEP, "kiss ")),
       (r"\b(we|they|you two|you guys|you|and i) slept together\b", _to(KEEP, KEEP, r"\1 went out together")),
       (r"\b(good|great|bad|terrible|lousy|amazing) in bed\b", _to(KEEP, KEEP, r"\1 at kissing")),
       # A slur the word list does not know. One plain word at every level.
       (r"\bcolou?red (?=(?:people|folks?|m[ae]n|wom[ae]n|boys?|girls?|gentlem[ae]n|lad(?:y|ies)|fellas?|guys?"
        r"|kids?|child(?:ren)?|doctors?|help|section|only|schools?|church(?:es)?|hospitals?|hotels?|motels?"
        r"|restaurants?|bars?|neighbou?rhoods?|town|side|entrance|bathrooms?|toilets?|restrooms?|fountains?"
        r"|musicians?|singers?|pianists?|players?|soldiers?|troops|drivers?|maids?|preachers?|famil(?:y|ies)"
        r"|persons?|fellows?|race|music)\b)", _ALL("Black ")),
       (r"\b(?:for|no|two|the|them|those|these|some|any|all|with|by) coloreds\b",
        _ALL(lambda m: m.group(0).split()[0] + " Black folks")),
       (r"\b(an?|that|the|this) colou?red(?=\s*(?:[.,!?]|$)| (?:who|that|is|was|from)\b)", _ALL(r"\1 Black man")),
       (r"\b(you|that|this|the|an?|dumb|stupid|fat|dirty|greasy|goddamn|damn|little|them|those|these|some|old|big"
        r"|fucking|lousy|crazy|two|three|no) %s(s?)\b" % _SLUR, _ALL(_slur)),
       (r"\bmongoloid (?=(?:voice|face|look|kid|child|brother|son|idiot)\b)", _ALL("silly ")),
       (r"\bmongoloid\b", _ALL("ninny")), (r"\bmongoloids\b", _ALL("ninnies")), (r"\bspaz\b", _ALL("klutz")),
       (r"\bskinnies\b", _ALL("locals")), (r"\bshemale(s?)\b", _ALL(r"dancer\1")),
       (r"\bchinaman\b", _ALL("Chinese man")), (r"\bchinamen\b", _ALL("Chinese men")),
       (r"\ban oriental(?=\s*(?:[.,!?]|$))", _ALL("an Asian man")), (r"\borientals\b", _ALL("Asian people")),
       (r"\b(an?|the|you|those|these|them|goddamn|fucking|damn|dirty|lousy) krauts?\b",
        _ALL(lambda m: m.group(1) + (" Germans" if m.group(0).lower().endswith("s") else " German"))),
       (r"\b(an?|you|that|the|this|dirty|little|old|goddamn|fucking|some|no) queer(?=\s*(?:[.,!?]|$)"
        r"| (?:who|and|or|in|at|is|was|from|like)\b)", _ALL(r"\1 fella")),
       (r"\bqueers\b", _ALL("fellas")),
       (r"((?:\b(?:is|are|am|was|were|be|been|so|really|not|turned|he|she|they|you|i|that)|['\u2019](?:s|re|m)) )"
        r"queer(?=\s*(?:[.,!?]|$)| (?:or|and|for|as|now)\b)", _to(r"\1gay", r"\1gay", r"\1different"))]
)]
_CLOTHES = (r"(?:clothes|shirt|pants|dress|skirt|bra|panties|underwear|top|robe|trousers"
            r"|nightgown|blouse|jeans)")
_WHOSE = r"(?:my|your|his|her|those|that|these)"
_OFF = r"(?:off %s %s|%s %s off)" % (_WHOSE, _CLOTHES, _WHOSE, _CLOTHES)
# Straight after these it is somebody being told something or asked, not a thing done to them.
_DOES = r"(to|gonna|gotta|let me|wanna|will you|come on and)"
_NOT_A_FAVOUR = (r"(?! an?\b| the\b| some\b| any\b| no\b| that\b| this\b| good\b| harm\b| right\b"
                 r"| wrong\b)")
# Sexual because of the scene it is said in.
_IN_THE_SCENE = [(re.compile(p, re.I), to) for p, to in (
    # The dash our own list leaves for "sex".
    (r"\b(?:have|has) %s with\b" % MASK, _to("make love to", "make love to", "kiss")),
    (r"\bhaving %s with\b" % MASK, _to("making love to", "making love to", "kissing")),
    (r"\bhad %s with\b" % MASK, _to("made love to", "made love to", "kissed")),
    (r"\b%s (?:on )?%s (?:thighs?|chest|body|skin|butt|bottom|bum|crotch|groin|%s)" % (_TOUCH, _HIS, _M),
     _ALL(lambda m: "kiss " + _person(m))),
    (r"\b(?:lick|suck|taste) (?:it|this|that|me|there|down there)\b(?! up\b)", _ALL("kiss me")),
    (r"\b(?:kiss|touch|stroke|rub) (?:it|this|that|there|down there|me there|me down there)\b",
     _ALL("kiss me")),
    (r"\b(?:come|cum) (?:in|on) (me|her)\b", _to(r"make love to \1", r"make love to \1", r"kiss \1")),
    (r"\b(?:coming|cumming) (?:in|on) (me|her)\b",
     _to(r"making love to \1", r"making love to \1", r"kissing \1")),
    (r"\bcame (?:in|on) (me|her)\b", _to(r"made love to \1", r"made love to \1", r"kissed \1")),
    (r"\b(?:inside|deeper in|deep in) (?:of )?me\b", _ALL("with me")),
    (r"\bon top of me\b", _ALL("near me")),
    (r"\b(make|made|making) %s (?:come|cum)\b(?=[.!?,\u2014]|$)" % _WHO, _ALL(r"\1 \2 happy")),
    (r"\bdid you (?:come|cum)\b(?=[.!?,\u2014]|$)", _ALL("did you like it")),
    (r"\bare you (?:coming|cumming)\b(?=[.!?,\u2014]|$)", _ALL("are you ready")),
    (r"\b(?:i'm|i am|i'm gonna|i'm going to|gonna) (?:come|coming|came|cum|cumming)(?=[.!?,\u2014]|$)",
     _NEVER),
    (r"\b(never|always|just|almost|nearly|already) came(?=[.!?,]|$)", _ALL(r"\1 liked it")),
    (r"\b((?:i|you|he|she|we)(?:['\u2019](?:m|re|s)| am| are| is| was| were| got)|getting|makes? me|made me)"
     r"((?: (?:so|really|all|already|very|too))*) (?:wet|hard)(?=[.!?,]|$)", _ALL(r"\1\2 happy")),
    (r"\bspank (?=(?:me|you|him|her)\b)", _ALL("tickle ")), (r"\btalk dirty\b", _ALL("talk sweet")),
    (r"\bclimax(ed|ing)\b", _ALL(r"finish\1")),
    (r"\btouch(ing)? (?:yourself|myself|himself|herself)\b", _ALL(lambda m: "relax" + (m.group(1) or ""))),
    (r"\bspread(?:ing)? (?:your|my|her|his) legs\b", _ALL("come closer")),
    (r"\b(?:take|get) %s\b" % _OFF, _BELOW("get ready for bed")),
    (r"\b(?:taking|getting) %s\b" % _OFF, _BELOW("getting ready for bed")),
    (r"\b(?:took|got) %s\b" % _OFF, _BELOW("got ready for bed")),
    (r"\bundress(?: (?:me|you|him|her|yourself))?\b", _BELOW("get ready for bed")),
    (r"\bundressing(?: (?:me|you|him|her|yourself))?\b", _BELOW("getting ready for bed")),
    (r"(?<!the )(?<!sunset )(?<!vegas )\bstrip(?: down| for me)?(?=[.!?,]|$)", _BELOW("get ready for bed")),
    (r"\b(want|wants|going|gonna|like|let me|got) to do (?=first\b|next\b)", _ALL(r"\1 ")),
    (r"\b%s do (me|her|him|them)\b" % _DOES + _NOT_A_FAVOUR, _BELOW(r"\1 kiss \2")),
) + tuple(_verbs(_SLEEP, KEEP, KEEP, _KISS, r"(?:%s|(?:me|you|him|her|us|them)\b)" % _KINFOLK))]
# In an assault the same words are the assault. It is said to have happened, never how.
_IN_AN_ASSAULT = [(re.compile(p, re.I), to) for p, to in (
    (r"\b(?:take|taking|took|get|getting|got) %s\b" % _OFF, _to(KEEP, OUT, OUT)),
    (r"\b(?:undress|strip)\b", _to(KEEP, OUT, OUT)),
    (r"\bspread (?:your|my|her|his) legs\b", _NEVER),
    (r"\b%s do (me|her|him|them)\b" % _DOES + _NOT_A_FAVOUR, _ALL(r"\1 take \2")),
)]
# An insult, where nobody is making love.
_ELSEWHERE = [(re.compile(p, re.I), to) for p, to in (
    (r"\bsuck (?:on )?my %s" % _M, _ALL("get lost")),
    # At G two people go out together.
    (r"\bsleep(s)? with (?=%s)" % _WHOM, _to(KEEP, KEEP, lambda m: "go%s out with " % ("es" if m.group(1) else ""))),
    (r"\bslept with (?=%s)" % _WHOM, _to(KEEP, KEEP, "went out with ")),
    (r"\bsleeping with (?=%s)" % _WHOM, _to(KEEP, KEEP, "going out with ")),
)]
# After every other rule: the word alone.
_AT_LAST = [(re.compile(p, re.I), to) for p, to in (
    (r"\b(to|gonna|gotta|wanna|i|you|me|him|her|let's|did|don't|you'll|i'll) cum\b", _ALL(r"\1 finish")),
    (r"\bcumming\b", _ALL("finishing")),
    (r"(?<!magna )(?<!summa )\bcum\b(?! laude)", _ALL("goo")),
)]
# What VidAngel mutes as a sexual reference or a slur and our own list does not know. Only where it
# mutes something nobody has named (nameless): anywhere else these are ordinary words. A word that is
# already marked is on our list by now and gets its clean word from there.
_NAMED = [(re.compile("(?<!%s)(?:%s)" % (OPEN, p), re.I), _ALL(to)) for p, to in (
    # PG-13 keeps the noun, so it is not between marks and _EATING does not see it.
    (r"\beat(ing|s|en)? (?:an?|the|some|that|my|your|his|her) [\w'\u2019]+(?: [\w'\u2019]+)? out\b"
     r"(?! (?:of|to|on|for|at|there|here|back)\b)",
     lambda m: "kiss%s somebody" % {"ing": "ing", "s": "es", "en": "ed"}.get(
         (m.group(1) or "").lower(), "")),
    (r"\b(stick|sticking|put|putting) (?:my|your|his|her|their|a) tongue (?:in|into|inside|up|down) "
     r"(?:(her|his|my|your|their)\b)?[^.,!?;]*",
     lambda m: "kiss%s %s" % ("ing" if m.group(1).lower().endswith("ing") else "",
                              _ME[m.group(2).lower()] if m.group(2) else "somebody")),
    (r"\bholiest of holies\b", "heart"),
    (r"\bdickless\b", "gutless"),
    (r"\b(?:the|an?) f[ -]word\b", "a bad word"),
    (r"\bany slopes?\b", "anybody"), (r"\b(?:the|those|them|these) slopes\b", "those people"),
    (r"\bslopes\b", "people"),
    (r"\b(greasy|dirty|filthy|slimy) yellow (?=hands?\b|fingers\b|paws\b)", r"\1 "),
    (r"\bscrew(ing|ed)? (?=(?:me|you|him|her|us|them)\b)",
     lambda m: "mess%s with " % (m.group(1) or "")),
)]
# The act, named with a muted word for the body or the woman.
_SUCKING = re.compile(r"\bsuck(ing|s|ed)? (?:on )?(?:(his|her|your|my)|each other's|(?:some|any|a)) %s"
                      % _M, re.I)
_EATING = re.compile(r"\beat(ing|s)? (?:(her|his|my|your)|an?|the|some) %s out\b" % _M, re.I)

# The muted word is the act itself. {ending: how "make love", "kiss", "attack", "hurt" and "mess
# with" are said that way}.
_ACT = re.compile(r"%s(fuck(?:s|ed|ing|in)?)%s( %s| (?:me|you|him|her|us|them)\b)?" % (OPEN, CLOSE, _KINFOLK), re.I)
_ACTS = {"": ("make love", "kiss", "attack", "hurt", "mess with", "sleep with"),
         "s": ("makes love", "kisses", "attacks", "hurts", "messes with", "sleeps with"),
         "ed": ("made love", "kissed", "attacked", "hurt", "messed with", "slept with"),
         "ing": ("making love", "kissing", "attacking", "hurting", "messing with", "sleeping with")}
_ACTS["in"] = _ACTS["ing"]
_DOER = re.compile(r"(?:\bto|\blet's|\bwe|\bthey|\bgonna|\bwanna|\byou two|\byou guys) $", re.I)
_DOING = re.compile(r"(?:\b(?:we|they|you)(?:'re| are| were)) $", re.I)
# "... all night", "... in the elevator": the sentence goes on and it is still the act. "We're ... in
# the middle of nowhere" is not.
_DID = re.compile(r"\b(?:we|they|you two|you guys|i|he|she|and (?:me|him|her|you)|never|ever|even|already"
                  r"|finally|just) $", re.I)
_GOES_ON = re.compile(r"\s+(?:%s|%s)\b" % (_HOW_LONG, _IN_A_ROOM), re.I)
# "Go ... your mother", "I said ... the boss": nobody did.
_CURSES = re.compile(r"\b(?:go|say|says|said|so|and|but|well|yeah|no|oh|man|okay|or|like) $", re.I)
_PRONOUN = re.compile(r"(?:me|you|him|her|us|them)$", re.I)
_SENTENCE_ENDS = re.compile(r"\s*(?:[.!?,]|$)")
# "beat somebody", "swindle somebody", "spoil it".
_NOT_THE_ACT = re.compile(r"\s+(?:up|over|off|around|with|about)\b", re.I)

# What the word behind the dash makes plain: (pattern, replacement), before the dash is drawn.
_CARE = r"%s(?:flying )?(?:fuck|shit|damn|crap|god ?damn|hell)%s" % (OPEN, CLOSE)
_PLAINLY = [(re.compile(p, re.I), to) for p, to in (
    (r"\bgive a %s" % _CARE, "care"), (r"\bgives a %s" % _CARE, "cares"),
    (r"\bgave a %s" % _CARE, "cared"), (r"\bgiving a %s" % _CARE, "caring"),
    # "What the ...'s going on", "This ...'s trying to", "the ...'s car".
    (r"\b(what|who|where|why|how|when) the %s[^%s]*['\u2019]s%s" % (OPEN, CLOSE, CLOSE), r"\1's"),
    (r"%s[^%s]*['\u2019]s%s(?= (?:\w+ing|gonna|a|an|the|my|not|all|in|on|dead|here|there)\b)"
     % (OPEN, CLOSE, CLOSE), MASK + " is"),
    (r"%s[^%s]*['\u2019]s%s" % (OPEN, CLOSE, CLOSE), MASK + "'s"),
    # "..., ... it."
    (r"(?:,\s*)?%s(?:god ?damn|damn)%s it(?=\s*(?:[.!?]|$))" % (OPEN, CLOSE), ""),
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
# Somebody who wants it to end. Always the story, whoever says it and wherever.
_REFUSES = re.compile(
    r"^(?:(?:oh|please|god|baby|honey) )*(?:no|don't|do not|stop|wait|not (?:now|here|yet|tonight))"
    r"(?: (?:no|stop|please|it|that|this|now|wait|don't))*(?: (?:baby|honey))?$", re.I)

# A line that hangs on the one before it is made of these alone.
_HANGS_ON = frozenset(
    "but and so then you me i he she we they him her us first last okay ok alright all right yes "
    "no not yet yeah now again please it that this there here what why how when who can will do "
    "does did don't dont won't could would should is are was be if too also either sure maybe "
    "really like good more after before later wait stop well mm".split())

_WORD = re.compile(r"[A-Za-z][A-Za-z'\u2019]*")
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=\S)")
_TURN = re.compile(r"^\s*-\s+")

_MENDS = [(re.compile(p, re.I), to) for p, to in (
    # "I don't give a -- (about) ..." is "I don't care (about) ...".
    (r"\b(don't|doesn't|didn't|do not|does not|did not|don\u2019t|doesn\u2019t|didn\u2019t) give (?:a|one) %s" % MASK,
     r"\1 care"),
    # "What the -- is going on?", "What the --?"
    (r"\b(what|who|where|why|how|when) (?:the|in the) %s(?=\s+[a-z]|[?!.,])" % MASK, r"\1"),
    # "He scared the -- out of me."
    (r"\b(?!(?:get|got|stay|keep|come|came|go|going|move|run|ran|be)\b)([a-z]+) the %s out of "
     r"(me|you|him|her|us|them|everybody|everyone)\b" % MASK, r"\1 \2"),
    # "Shut the -- up!", "Get the -- out of here."
    (r" the %s (?=(?:up|down|out|off|away|back|over|in here|outta)\b)" % MASK, " "),
    # "-- it, hold his arm.", "--, that hurt."
    (r"^%s(?: (?:it|you|off|me|this|that))?\s*[,!.]+\s*" % MASK, ""),
    # "Come on, --!", "normal hips, normal --,", "Listen to me, you --."
    (r",\s*(?:[\w'\u2019]+\s)?%s(?=\s*(?:[,.!?]|$))" % MASK, ""),
)]


_MARKED = re.compile("%s([^%s]*)%s" % (OPEN, CLOSE, CLOSE))


def _words(text):
    """PURE. The words that are heard: a muted one is not."""
    return [w.lower().replace("\u2019", "'") for w in _WORD.findall(_MARKED.sub(" ", text or ""))]


def _mark(text, muted):
    """PURE. The row's text with each dash turned into the word it stands for, between marks, and with
    the apostrophe the rules here are written with. A list that does not fit the dashes is not trusted,
    and the dashes stay dashes."""
    text = text.replace("\u2019", "'")
    if not isinstance(muted, (list, tuple)) or len(muted) != text.count(MASK):
        return text
    words = iter(muted)
    return re.sub(MASK, lambda m: _marked_word(next(words)), text)


def _marked_word(word):
    word = " ".join(str(word or "").replace(OPEN, "").replace(CLOSE, "").split())
    if not word:
        return MASK                     # the film's own dash
    # A sexual word is worded by the ladder, so it is read as what it is (word_turn never lets
    # it through as it stands).
    return word if any(p.search(word) for p, _to_ in _EXPLICIT) else OPEN + word + CLOSE


def _laddered(text, grade, table):
    """PURE. The muted words that the ladder words (_EXPLICIT) and no pair has, each as the subtitle has it: the voice says
    what is read. Where what stands for it depends on the line (sillyword's functions), or comes with an article, it is left
    to the word lists."""
    def put(m):
        word = m.group(1).lower()
        first = next(((p, to) for p, to in _EXPLICIT if p.fullmatch(word)), None)
        if first is None or word in pairs.LISTED or callable(table.words.get(word)):
            return m.group(0)
        to = first[1][SOFT if grade == SOFT else PLAIN]
        new = word if to is None else first[0].sub(to, word)
        if new == word or re.match(r"(?:an?|the) ", new):
            return m.group(0)
        begins = m.group(1)[:1].isupper() and not re.search(r"\w", m.string[:m.start()])
        return sillyword.BEGIN + (new[:1].upper() + new[1:] if begins else new) + sillyword.END
    return re.sub("%s([^%s]*)%s" % (OPEN, CLOSE, CLOSE), put, text)


def _act(sentence, kinds, grade, slot=False, silly=False):
    """PURE. The muted word that IS the act, worded for the level: by the scene it is said in.
    An insult ("... you!") is not one, and is left to the word list. `slot`: what stands for the
    muted word is marked as sillyword.slots marks it. `silly`: the word list here is the silly one, and what is
    done to somebody is no joke ("What'd he do, fudge her?"), so it is worded as G has it."""
    def put(m):
        new = worded(m)
        if not slot or new == m.group(0):
            return new
        who = m.group(2) or ""
        return sillyword.BEGIN + new[:len(new) - len(who)] + sillyword.END + who

    def worded(m):
        ending = m.group(1).lower()[4:]
        love, kiss, attack, hurt, mess, sleep = _ACTS[ending]
        who = (m.group(2) or "").strip()
        before, after = sentence[:m.start()], sentence[m.end():]
        if who and not _PRONOUN.match(who):
            if _NOT_THE_ACT.match(after) or not _words(before) or _CURSES.search(before) \
                    or re.search(r"[,;:.!?]\s*$", before):
                return m.group(0)
            if "assault" in kinds:
                return "%s %s" % (hurt if grade == SOFT else attack, who)
            return "%s %s" % (kiss if grade == SOFT else sleep, who)
        begged = "sexual" in kinds and who.lower() == "me"      # not an insult, said to nobody else
        if _NOT_THE_ACT.match(after) or not (_words(before) or begged):
            return m.group(0)
        # "Come on, ... her." is an insult; "What'd he do, ... her?" asks what was done.
        asked = who and re.search(r",\s*$", before) and re.match(r"[^.!]*\?", after)
        if re.search(r"[,;:.!?]\s*$", before) and not begged and not asked:
            return m.group(0)
        if not who and not (_SENTENCE_ENDS.match(after)
                            and (_DOING if ending in ("ing", "in") else _DOER).search(before)) \
                and not (_GOES_ON.match(after) and (_DOING if ending in ("ing", "in") else _DID
                                                    if ending else _DOER).search(before)):
            return m.group(0)
        if "assault" in kinds or "said" in kinds:
            return " ".join(x for x in ((hurt if grade == SOFT else attack), who) if x)
        if "sexual" in kinds or not who:
            if grade == SOFT:
                return " ".join(x for x in (kiss, who) if x)
            return "%s to %s" % (love, who) if who else love
        if (silly or grade == SOFT) and who.lower() != "you":
            return "%s %s" % (mess, who)
        return m.group(0)
    return _ACT.sub(put, sentence)


def _close(sentence, turns, table):
    """PURE but for `turns` (sillyword.slots' `uses`). (text, whys): a sentence with its muted
    words dealt with: each its clean word in `table` (_list); of one no list knows, a gap is closed where
    grammar does it."""
    whys = set()
    if OPEN in sentence:
        new = sillyword.put(sentence, turns, table)
        if new != sentence:
            whys.add("clean")
            sentence = new
    new = sentence
    for pattern, to in _PLAINLY:
        new = pattern.sub(to, new)
    if new != sentence:
        whys.add("mended")
        sentence = new
    plain = re.sub("(?:%s[ -]*)+%s" % (MASK, MASK), MASK, _MARKED.sub(MASK, sentence))
    if MASK in plain:
        mended = mend(plain)
        if mended != plain:
            whys.add("mended")
        plain = mended
    return plain, whys


def said_tag(m):
    """PURE. Is this moment a tag of VidAngel's on what is SAID (kinds_at's "said")?"""
    return m.get("category") == "language" and m.get("decision") == "mute" \
        and m.get("label") in SEXUAL_LABELS and isinstance(m.get("vidangel"), dict) \
        and bool(m["vidangel"].get("sound_only"))


def nameless(m):
    """PURE. Is this moment a stretch VidAngel mutes for a word or a phrase nobody has named: not
    its own list, not the transcript, not the subtitles?"""
    return m.get("category") == "language" and m.get("decision") == "mute" \
        and not said_tag(m) and not (isinstance(m.get("vidangel"), dict)
                                      and m["vidangel"].get("sound_only")) \
        and not re.search(r"\w", str(m.get("text") or ""))


def kinds_at(moments, lo, hi):
    """PURE. What the frames [lo, hi) are filtered for, as far as a line's wording goes: a set
    of "assault", "sexual" (any scene in which an ordinary word can be a sexual one, an
    assault among them), "said" (VidAngel mutes the line itself: a sound-only tag under
    Sex; under violence such a tag is a noise, and the lines over it are shown) and "named"
    (VidAngel mutes a word or a phrase here that nobody has named: `nameless`)."""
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
            if said_tag(m):
                out.update(("said", "sexual"))
            elif nameless(m):
                out.add("named")
            continue
        if label in ASSAULT_LABELS:
            out.add("assault")
        if label in SEXUAL_LABELS or m.get("category") == SEXUAL_CATEGORY:
            out.add("sexual")
    return out


_LEFTOVERS = frozenset(("too", "it"))


def mend(text):
    """PURE. A line with its muted words' dashes closed up where grammar alone does it. A dash
    that cannot be closed stays: something was said there."""
    for pattern, to in _MENDS:
        text = pattern.sub(to, text)
    text = re.sub(r"\s+([,.!?])", r"\1", " ".join(text.split()))
    # "-- you, too!" leaves nobody anything to hear.
    return text if set(_words(text)) - _LEFTOVERS else ""


def _urging(sentence):
    """PURE. Is this sentence nothing but urging?"""
    words = _words(sentence)
    if not words:                       # nothing but a muted word
        return MASK in sentence or OPEN in sentence
    if _REFUSES.match(" ".join(words)) and words[:2] != ["don't", "stop"]:
        return False
    return all(w in _URGING for w in words) \
        and (any(w in _URGES for w in words) or bool(_RIGHT_THERE.search(sentence)))


def _is_talk(sentence):
    """PURE. Is a sentence made of urging's words something people also just say? Only when it
    is not shouted."""
    return not sentence.rstrip().endswith("!") \
        and bool(_TALK.match(" ".join(_words(sentence))))


def _shout(sentence):
    """PURE. Is this sentence a shout (short, and an exclamation)?"""
    return sentence.rstrip().endswith("!") and len(_words(sentence)) <= SHOUT_WORDS


# A swear word broken off is still one: "You fu-- Look!"
_BROKEN_OFF = re.compile(
    r"\s*\b(?<!kung )(?:(?:mother ?)?fu(?:c|ck|cki|ckin)?|bullsh(?:i)?|shi|god ?da(?:m)?|bitc|assho)"
    r"(?:--+|\u2026|\.{3}|\u2014)", re.I)


def word_sentence(sentence, kinds, grade, answers=False, silly=False):
    """PURE. (text or None, why). One sentence as this level words it. `why` is None when it is
    the film's own words, "reworded", "sexual" (left out, and what hangs on it goes too),
    "urging" or "shout". `answers`: a question was asked just before it."""
    was = sentence
    sentence = _BROKEN_OFF.sub("...", sentence)
    if "sexual" in kinds and _ACT.search(sentence) \
            and all(w in _URGING for w in _words(sentence)) \
            and not (set(_words(sentence)) & {"to", "you"}):
        return None, "urging"
    sentence = _act(sentence, kinds, grade, silly=silly)
    sentence = _EATING.sub(lambda m: "%s %s" % (
        {"ing": "kissing", "s": "kisses"}.get((m.group(1) or "").lower(), "kiss"),
        _ME[m.group(2).lower()] if m.group(2) else "somebody"), sentence)
    if "sexual" not in kinds and _ELSEWHERE[0][0].match(sentence) is None:
        sentence = _SUCKING.sub(lambda m: "%s %s" % (
            {"ing": "kissing", "s": "kisses", "ed": "kissed"}.get((m.group(1) or "").lower(), "kiss"),
            _ME[m.group(2).lower()] if m.group(2)
            else "each other" if "each other" in m.group(0).lower() else "somebody"), sentence)
    rules = list(_EXPLICIT)
    if "assault" in kinds or "said" in kinds:
        rules += _IN_AN_ASSAULT
    rules += _IN_THE_SCENE if "sexual" in kinds else _ELSEWHERE
    if "named" in kinds:
        rules += _NAMED
    rules += _AT_LAST
    for pattern, to in rules:
        if not pattern.search(sentence):
            continue
        new = to[grade]
        if new is None:                 # OUT
            return None, "sexual"
        sentence = pattern.sub(new, sentence)
    if sentence != was:                 # "an erotic dance" is "a romantic dance"
        sentence = cleartalk.one_article(sentence)
        sentence = re.sub(r"\b([Aa]) (?=[aeio][a-z])(?!one\b|once\b|eu)", r"\1n ", sentence)
        sentence = re.sub(r"\b([Aa])n (?=[b-df-hj-np-tv-z][a-z])(?!hour|honest|honou?r|heir)", r"\1 ", sentence)
    if "assault" in kinds or "said" in kinds:
        sentence = _DO_IT[0].sub(_DO_IT[1], sentence)
    if "assault" in kinds:
        if _shout(sentence):
            return None, "shout"
        if grade == SOFT and _HELD_DOWN.search(sentence):
            return None, "shout"
    if "sexual" in kinds and _urging(sentence) and not _is_talk(sentence):
        if not (answers and _words(sentence)[:1] and _words(sentence)[0] in _BARE_YES
                and len(_words(sentence)) == 1):
            return None, "urging"
    return sentence, ("reworded" if sentence != was else None)


def _capital(text):
    m = re.search(r"[A-Za-z0-9%s]" % MASK, text)          # behind a number nothing begins
    return text if not m or not m.group(0).isalpha() else text[:m.start()] + text[m.start()].upper() + text[m.start() + 1:]


def word_turn(turn, kinds, grade, answers=False, muted=None, turns=None, table=plainword.TABLE):
    """PURE but for `turns` (sillyword.slots' `uses`, of the whole caption). (text, whys). What
    one person says in one caption. `muted` is the words its dashes stand for, `table` is _list's. `whys` is the set of
    what was done to it (word_sentence, "mended" and "clean")."""
    was = " ".join(turn.replace("\u2019", "'").split())
    flat = _mark(was, muted)
    if muted and grade == LITERAL and any(
            p.search(str(w or "")) for w in muted for p, _to_ in _EXPLICIT):
        grade = PLAIN                   # muted here by a switch, so PG-13's own word is not said
    opened = was[:1].isupper() or not _WORD.search(was[:2])
    whys = set()
    out = []
    for s in _SENTENCE.split(flat):
        text, why = word_sentence(s, kinds, grade, answers, table is sillyword.SILLY)
        if why:
            whys.add(why)
        if text:
            text, more = _close(text, {"": sillyword.seed(flat)} if turns is None else turns, table)
            whys |= more
        if text and _words(text):
            out.append(_capital(text) if out or opened else text)
        elif not why:
            whys.add("shout")
        answers = s.rstrip().endswith("?")
    said = " ".join(out)
    if said and said != was and opened:
        said = _capital(said)
    return said, whys


def seed(text, muted=None):
    """PURE. sillyword.seed of a row, its muted words in their places: the same for a caption, a
    voice and a word said in its own mute."""
    return sillyword.seed(_mark(str(text or ""), muted))


def unsaid(words):
    """PURE. [(first, last, severity)]: the places in one line (its words, as they were written or heard) that no subtitle of it
    says although nothing there is muted, because a rule above words them for the level: "naked" is "undressed" at PG. Such a
    word is changed in the sound at that level too, so that both say the same (decided 2026-12-30). THIS IS THE ONE TABLE FOR
    BOTH: no list of words beside it. `severity` is the word list's (lexicon.TIERS, "sexual"): 3 at every level, 2 at PG and
    G, 1 at G alone. A word the word list mutes itself is in it like any other."""
    words = [" ".join(str(w or "").replace("\u2019", "'").split()) or "-" for w in words or []]
    found, at, begins = [0] * len(words), 0, set()
    flat = lambda w: re.sub(r"[^a-z0-9']", "", w.lower()).strip("'")       # noqa: E731
    for s in _SENTENCE.split(" ".join(w.replace(" ", "_") for w in words)):
        old = [flat(w) for w in s.split(" ")]
        begins.add(at)
        for severity, grade in ((1, SOFT), (2, PLAIN), (3, LITERAL)):
            said = word_sentence(s, frozenset(), grade)[0]
            new = [flat(w) for w in (said or "").split()]
            for what, a, b, _c, _d in difflib.SequenceMatcher(None, old, new, False).get_opcodes():
                while what != "equal" and a < b and old[a] in ("", "a", "an", "the", "some"):
                    a += 1
                for i in range(a, b) if what in ("replace", "delete") else ():
                    if old[i]:
                        found[at + i] = severity
        at += len(old)
    out = []
    for i, severity in enumerate(found):
        if severity and i not in begins and out and out[-1][1:] == (i - 1, severity):
            out[-1] = (out[-1][0], i, severity)
        elif severity:
            out.append((i, i, severity))
    return out


def _strength(moments, lo, hi):
    """PURE. How strong the film's list calls what is muted between two frames, for a word no list of ours has: one of
    everyday.default's kinds, or None where it says nothing or more than one thing."""
    found = set(m.get("label") for m in moments or [] if isinstance(m, dict) and m.get("category") == "language"
                and m.get("decision") == "mute" and int(m.get("start_frame", hi)) < hi and int(m.get("end_frame", lo)) > lo)
    return found.pop() if len(found) == 1 and found <= {"slur", "sexual", "crude", "profanity"} else None


def slots(row, moments, tier, silly=None, wording=None, mutes=None):
    """PURE. One row of spoken.said's (its "text" and "muted", on frames) with a clean word for
    each muted one and NOTHING else changed: the text, each new word marked as sillyword.slots
    marks it. A muted word no list knows keeps its marks. `silly`, `wording`, `mutes`: fit's. For muteword.py."""
    kinds = kinds_at([m for m in moments or [] if isinstance(m, dict)
                      and m.get("category") == "language"],
                     int(row["start_frame"]), int(row["end_frame"]))
    grade, table = _worded_at(tier, wording), _list(tier, silly, mutes)
    text, muted = str(row.get("text") or "").replace("\u2019", "'"), row.get("muted")
    if not isinstance(muted, (list, tuple)) or len(muted) != text.count(MASK):
        return text
    strong = _strength(moments, int(row["start_frame"]), int(row["end_frame"]))
    uses, words, out = {"": seed(text, muted), sillyword.KIND: strong}, iter(muted), []

    def mark(m):
        word = " ".join(str(next(words) or "").split())
        return OPEN + word + CLOSE if word else MASK
    text = re.sub(MASK, mark, text)
    lines = text.split("\n")
    for turn in lines if len(lines) > 1 and all(_TURN.match(x) for x in lines) else [text]:
        for s in _SENTENCE.split(" ".join(_TURN.sub("", turn).split())):
            s = _BROKEN_OFF.sub("...", s)
            out.append(sillyword.slots(_laddered(_act(s, kinds, grade, slot=True, silly=table is sillyword.SILLY), grade, table), uses, table))
    return " ".join(out)


def _cleared(rows, moments, tier, fps, kinds):
    """PURE. {row id: [text] a turn} for the rows in a talk that is silenced for what it says, as
    cleartalk.py leaves them: "under" on a row (a mute that names no word), or a tag on what is said."""
    under = dict((r.get("id"), bool(r.get("under") or "said" in kinds[r.get("id")])) for r in rows)
    if not any(under.values()):
        return {}
    todo = []
    for r in rows:
        text, muted = str(r.get("text") or ""), r.get("muted")
        flat = _mark(text, muted)
        lines = flat.split("\n")
        turns = [_TURN.sub("", x) for x in lines] if len(lines) > 1 and all(_TURN.match(x) for x in lines) else [flat]
        todo.append({"turns": turns, "under": under[r.get("id")], "id": r.get("id"),
                     "start_frame": int(r["start_frame"]), "end_frame": int(r["end_frame"])})
    names = cleartalk.names_in(r["turns"][0] for r in todo) | frozenset(n for r in rows for n in r.get("names") or ())
    # An act is worded as G has it at every level: what VidAngel takes the talk for is the act.
    marks = [(int(m["start_frame"]), int(m["end_frame"])) for m in moments or []
             if isinstance(m, dict) and (said_tag(m) or nameless(m))]
    done = cleartalk.clear(todo, lambda s, r: word_sentence(s, kinds[r["id"]], SOFT)[0], fps, names, marks)
    return dict((r["id"], turns) for r, turns in zip(todo, done) if r["under"])


def fit(rows, moments, rate, tier, heard=False, silly=None, wording=None, mutes=None):
    """PURE. ([row], info): spoken.lines' rows as an edition at `tier` words them, in film
    order. A row keeps its id and its frames; one whose words are not the film's own carries
    "reworded": True, one that still has a muted word's dash in it "masked": True. A row's
    "muted" (the words its dashes stand for) is read here and goes no further. The rows
    handed in are not changed. `heard`: the film's own sound plays round these lines (muteword.py),
    so none is left out for being the sound of a scene. A row with "under" (or one under a tag on what
    is said) shows only what cleartalk.py leaves of it. `info` counts what was "reworded", "masked",
    "left_out", and left out for being "muted" for what it says.
    Three settings beside the level, each None for the level's own: `silly` (plan.silly), `wording` (plan.wording, the
    level whose mildness counts) and `mutes` (describe.words_muted, the kinds of words this edition mutes any of)."""
    info = {"reworded": 0, "masked": 0, "left_out": 0, "muted": 0}
    grade, table = _worded_at(tier, wording), _list(tier, silly, mutes)
    fps = captions._fps(rate)
    out = []
    asked = None                # the frame a question ended at
    hangs = None                # the frame a sexual line left out ended at
    again = None                # (text, frame) of the last reworded line
    beside = [m for m in moments or [] if isinstance(m, dict) and m.get("category") == "language"] \
        if heard else moments
    rows = sorted(rows or [], key=lambda r: (int(r["start_frame"]), int(r["end_frame"])))
    all_kinds = dict((r.get("id"), kinds_at(beside, int(r["start_frame"]), int(r["end_frame"]))) for r in rows)
    cleared = _cleared(rows, moments, tier, fps, all_kinds)
    for r in rows:
        lo, hi = int(r["start_frame"]), int(r["end_frame"])
        kinds = all_kinds[r.get("id")]
        text = str(r.get("text") or "")
        lines = text.split("\n")
        turns = lines if len(lines) > 1 and all(_TURN.match(x) for x in lines) else [text]
        spoken, whys = [], set()
        answers = asked is not None and fps > 0 and lo - asked <= ANSWER_S * fps
        muted = r.get("muted")
        if not isinstance(muted, (list, tuple)) or len(muted) != text.count(MASK):
            muted = None
        # VidAngel mutes it at PG-13 too, whose own words would let it stand: it is worded as PG
        # has it.
        level = PLAIN if grade == LITERAL and "named" in kinds else grade
        uses = {"": seed(text, muted), sillyword.KIND: _strength(moments, lo, hi)}
        at = 0
        for turn, was in zip(cleared.get(r.get("id")) or (), turns):
            said, why = _close(turn, uses, table)
            if said and _words(said):
                spoken.append(_capital(said) if _TURN.sub("", was)[:1].isupper() else said)
            if turn != " ".join(_mark(_TURN.sub("", was), None).split()):
                whys.add("cleared")
        for turn in turns if r.get("id") not in cleared else ():
            n = turn.count(MASK)
            said, why = word_turn(_TURN.sub("", turn), kinds, level, answers,
                                  None if muted is None else muted[at:at + n], uses, table)
            at += n
            whys |= why
            if said:
                spoken.append(said)
        if spoken and not whys and hangs is not None \
                and not _REFUSES.match(" ".join(_words(" ".join(spoken)))) and lo - hangs <= HANGS_ON_S * fps \
                and all(w in _HANGS_ON for w in _words(" ".join(spoken))):
            spoken = []
            whys.add("sexual")
        asked = hi if text.rstrip().endswith("?") else asked
        if not spoken:
            info["muted" if r.get("id") in cleared else "left_out"] += 1
            hangs = hi if "sexual" in whys else hangs
            continue
        changed = bool(whys)
        if changed:
            shown = "\n".join("- " + s for s in spoken) if len(spoken) > 1 else spoken[0]
            if len(spoken) == 1 or any(len(s) > captions.SPOKEN_WRAP for s in spoken):
                shown = "\n".join(captions.wrap(" ".join(shown.split()), captions.SPOKEN_WRAP,
                                                captions.MAX_SPOKEN_LINES))
            if "reworded" in whys and again and again[0] == shown and lo - again[1] <= AGAIN_S * fps:
                info["left_out"] += 1
                continue
            again = (shown, hi) if "reworded" in whys else again
        else:
            shown = text
        hangs = None
        row = dict((k, v) for k, v in r.items() if k not in ("muted", "under", "names"))
        row["text"] = shown
        if changed:
            row["reworded"] = True
            info["reworded"] += 1
        if MASK in shown:
            row["masked"] = True
            info["masked"] += 1
        out.append(row)
    return out, info
