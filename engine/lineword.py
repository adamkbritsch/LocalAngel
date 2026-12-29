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
    rules above, so that none stands in for a sexual word, it becomes a clean one: a silly word at
    G (sillyword.py), a plain one at PG and PG-13 (plainword.py; both user-dictated 2026-12-28).
    The same line gets the same words every time. Of a word neither list knows, one that only
    strengthens another goes, a gap grammar can close is closed ("Shut the \u2014 up!"), and any
    other dash stays.

`fit` words whole lines; `slots` is the same line with nothing changed but its muted words, for a
mute with the picture showing (muteword.py), where the rest of it is the film's own sound.

Words that are sexual only because of the scene they are said in ("kiss it", "come on") are
looked at only in such a scene.

Everything here is PURE. Never a gate: pass2 keeps the film's own lines out of the render, not
the render out of the world, if this ever fails."""
import re

import captions
import describe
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
# {grade: the list a muted word's clean one comes from}.
_LISTS = {LITERAL: plainword.TABLE, PLAIN: plainword.TABLE, SOFT: sillyword.SILLY}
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


_OPENS = r"(?:(?<=^)|(?<=, )|(?<=\bthat )|(?<=\bbecause )|(?<=\band ))"

# (pattern, {grade: replacement}). In order; each sees what the one before it left. What is left
# out (OUT) is the sound of a scene and tells the story nothing.
# Sexual wherever it is said.
_EXPLICIT = [(re.compile(p, re.I), to) for p, to in (
    (r"\b(?:into |like )?(?:the|a) tip of (?:an? |the |your |my |his )?%s" % _PART,
     _ALL(lambda m: (m.group(0).split()[0] + " " if m.group(0).split()[0].lower() in ("into", "like")
                     else "") + "a ticklish spot")),
    (r"\bone in (?:my|her|his|your) (?:%s|%s)\b" % (_PART, _BREAST), _ALL("one where you can't see it")),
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
    (r"\b%s %s\b" % (_HIS, _PART), _ALL(_person)),
    (r"\b%s %s\b" % (_HIS, _BREAST), _BELOW(_person)),
    (r"\b(?:an? |the )?%s\b" % _PART, _BELOW("private parts")),
    (r"\b(?:the )?nipples? of (?=(?:my|your|his|her)\b)", _BELOW("")),
    (r"\bnipples?\b", _BELOW("chest")),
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
    (r"\b(?:lick|suck|taste) (?:it|this|that|me|there|down there)\b", _ALL("kiss me")),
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
    (r"\b(?:sleep|slept|sleeping) with (?=me\b|you\b|him\b|her\b|us\b|them\b)",
     _to(KEEP, KEEP, "kiss ")),
)]
# In an assault the same words are the assault. It is said to have happened, never how.
_IN_AN_ASSAULT = [(re.compile(p, re.I), to) for p, to in (
    (r"\b(?:take|taking|took|get|getting|got) %s\b" % _OFF, _to(KEEP, OUT, OUT)),
    (r"\b(?:undress|strip)\b", _to(KEEP, OUT, OUT)),
    (r"\bspread (?:your|my|her|his) legs\b", _NEVER),
    (r"\b%s do (me|her|him|them)\b" % _DOES + _NOT_A_FAVOUR, _ALL(r"\1 take \2")),
)]
# An insult, where nobody is making love.
_ELSEWHERE = [(re.compile(r"\bsuck (?:on )?my %s" % _M, re.I), _ALL("get lost"))]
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
    (r"\bjerk(ing)? off\b", lambda m: "relax" + (m.group(1) or "")),
    (r"\b(?:the|an?) f[ -]word\b", "a bad word"),
    (r"\bany slopes?\b", "anybody"), (r"\b(?:the|those|them|these) slopes\b", "those people"),
    (r"\bslopes\b", "people"),
    (r"\b(greasy|dirty|filthy|slimy) yellow (?=hands?\b|fingers\b|paws\b)", r"\1 "),
    (r"\bget(ting)? laid\b(?! off\b)", lambda m: "find%s a date" % (m.group(1) and "ing" or "")),
    (r"\bgot laid\b(?! off\b)", "found a date"),
    (r"\bscrew(ing|ed)? (?=(?:me|you|him|her|us|them)\b)",
     lambda m: "mess%s with " % (m.group(1) or "")),
)]
# The act, named with a muted word for the body or the woman.
_SUCKING = re.compile(r"\bsuck(ing|s|ed)? (?:on )?(?:(his|her|your|my)|each other's|(?:some|any|a)) %s"
                      % _M, re.I)
_EATING = re.compile(r"\beat(ing|s)? (?:(her|his|my|your)|an?|the|some) %s out\b" % _M, re.I)

# The muted word is the act itself. {ending: how "make love", "kiss", "attack", "hurt" and "mess
# with" are said that way}.
_ACT = re.compile(r"%s(fuck(?:s|ed|ing|in)?)%s( (?:me|you|him|her|us|them)\b)?" % (OPEN, CLOSE), re.I)
_ACTS = {"": ("make love", "kiss", "attack", "hurt", "mess with"),
         "s": ("makes love", "kisses", "attacks", "hurts", "messes with"),
         "ed": ("made love", "kissed", "attacked", "hurt", "messed with"),
         "ing": ("making love", "kissing", "attacking", "hurting", "messing with")}
_ACTS["in"] = _ACTS["ing"]
_DOER = re.compile(r"(?:\bto|\blet's|\bwe|\bthey|\bgonna|\bwanna) $", re.I)
_DOING = re.compile(r"(?:\b(?:we|they|you)(?:'re| are| were)) $", re.I)
_SENTENCE_ENDS = re.compile(r"\s*(?:[.!?,]|$)")
# "beat somebody", "swindle somebody", "spoil it".
_NOT_THE_ACT = re.compile(r"\s+(?:up|over|off|around|with|about)\b", re.I)

# A muted word that only makes the next one stronger. It goes, and nothing is lost.
_STRONGER = re.compile(
    r"%s(?:(?:fucking?|motherfucking?|god ?damn(?:ed)?|damn(?:ed)?|bloody|\w+-ass)\s?)+%s (?=[\"\u201c]?([\w'\u2019]+))"
    % (OPEN, CLOSE), re.I)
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
_NOT_STRONGER = frozenset(
    "what who how where why when if whether with up around over off about me you him her us them it and or in on at to for the a an this "
    "that these those my your his its our their".split())
_IS = re.compile(r"(?:'s|'re|'m|\bis|\bare|\bam|\bwas|\bwere|\bbeen|\bbe) $", re.I)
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
    """PURE. The row's text with each dash turned into the word it stands for, between marks. A
    list that does not fit the dashes is not trusted, and the dashes stay dashes."""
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


def _act(sentence, kinds, grade, slot=False):
    """PURE. The muted word that IS the act, worded for the level: by the scene it is said in.
    An insult ("... you!") is not one, and is left to the word list. `slot`: what stands for the
    muted word is marked as sillyword.slots marks it."""
    def put(m):
        new = worded(m)
        if not slot or new == m.group(0):
            return new
        who = m.group(2) or ""
        return sillyword.BEGIN + new[:len(new) - len(who)] + sillyword.END + who

    def worded(m):
        ending = m.group(1).lower()[4:]
        love, kiss, attack, hurt, mess = _ACTS[ending]
        who = (m.group(2) or "").strip()
        before, after = sentence[:m.start()], sentence[m.end():]
        begged = "sexual" in kinds and who.lower() == "me"      # not an insult, said to nobody else
        if _NOT_THE_ACT.match(after) or not (_words(before) or begged):
            return m.group(0)
        # "Come on, ... her." is an insult; "What'd he do, ... her?" asks what was done.
        asked = who and re.search(r",\s*$", before) and re.match(r"[^.!]*\?", after)
        if re.search(r"[,;:.!?]\s*$", before) and not begged and not asked:
            return m.group(0)
        if not who and not (_SENTENCE_ENDS.match(after)
                            and (_DOING if ending in ("ing", "in") else _DOER).search(before)):
            return m.group(0)
        if "assault" in kinds or "said" in kinds:
            return " ".join(x for x in ((hurt if grade == SOFT else attack), who) if x)
        if "sexual" in kinds or not who:
            if grade == SOFT:
                return " ".join(x for x in (kiss, who) if x)
            return "%s to %s" % (love, who) if who else love
        if grade == SOFT and who.lower() != "you":
            return "%s %s" % (mess, who)
        return m.group(0)
    return _ACT.sub(put, sentence)


def _close(sentence, grade, turns):
    """PURE but for `turns` (sillyword.slots' `uses`). (text, whys): a sentence with its muted
    words dealt with: each its level's clean word; of one no list knows, a word that only
    strengthens goes and a gap is closed where grammar does it."""
    whys = set()
    if OPEN in sentence:
        new = sillyword.put(sentence, turns, _LISTS[grade])
        if new != sentence:
            whys.add("clean")
            sentence = new

    def drop(m):
        after = m.group(1)
        before = sentence[:m.start()]
        if after.lower() in _NOT_STRONGER or (after[:1].isupper() and _IS.search(before)):
            return m.group(0)
        return ""
    new = sentence
    for pattern, to in _PLAINLY:
        new = pattern.sub(to, new)
    if new != sentence:
        whys.add("mended")
        sentence = new
    new = _STRONGER.sub(drop, sentence)
    if new != sentence:
        # "a ... idiot" is "an idiot".
        new = re.sub(r"\ba (?=[aeio]\w)", "an ", new)
        new = re.sub(r"\bA (?=[aeio]\w)", "An ", new)
        new = re.sub(r"\ban (?=[^aeiou\W\d]\w)(?!h(?:our|onest|onou?r|eir))", "a ", new)
        whys.add("mended")
        sentence = new
    plain = re.sub("(?:%s[ -]*)+%s" % (MASK, MASK), MASK, _MARKED.sub(MASK, sentence))
    if MASK in plain:
        mended = mend(plain)
        if mended != plain:
            whys.add("mended")
        plain = mended
    return plain, whys


def _said_tag(m):
    """PURE. Is this moment a tag of VidAngel's on what is SAID (kinds_at's "said")?"""
    return m.get("category") == "language" and m.get("decision") == "mute" \
        and m.get("label") in SEXUAL_LABELS and isinstance(m.get("vidangel"), dict) \
        and bool(m["vidangel"].get("sound_only"))


def nameless(m):
    """PURE. Is this moment a stretch VidAngel mutes for a word or a phrase nobody has named: not
    its own list, not the transcript, not the subtitles?"""
    return m.get("category") == "language" and m.get("decision") == "mute" \
        and not _said_tag(m) and not (isinstance(m.get("vidangel"), dict)
                                      and m["vidangel"].get("sound_only")) \
        and not re.search(r"\w", str(m.get("text") or ""))


def _said_over(moments, lo, hi):
    """PURE. [(lo, hi)] of the tags on what is said that the frames [lo, hi) touch."""
    out = []
    for m in moments or []:
        try:
            if _said_tag(m) and int(m["start_frame"]) < hi and int(m["end_frame"]) > lo:
                out.append((int(m["start_frame"]), int(m["end_frame"])))
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
    return out


def _found(rows, moments):
    """PURE. ({row id}, {(lo, hi)}): the lines under a tag on what is said that PG's own rules
    would reword or leave out, and the frames of the tags they are under. VidAngel's slot is six
    seconds and more, so a tag on one word takes the talk round it too; with the word found, the
    rest is only the story."""
    which, spans = set(), set()
    for lo, hi in _said_over(moments, 0, float("inf")):
        for r in rows or []:
            a, b = int(r["start_frame"]), int(r["end_frame"])
            if a >= hi or b <= lo:
                continue
            kinds = kinds_at(moments, a, b)
            text = " ".join(str(r.get("text") or "").split())
            if word_turn(text, kinds, PLAIN)[1] & {"reworded", "sexual"}:
                which.add(r.get("id"))
                spans.add((lo, hi))
    return which, spans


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
            if _said_tag(m):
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


def word_sentence(sentence, kinds, grade, answers=False):
    """PURE. (text or None, why). One sentence as this level words it. `why` is None when it is
    the film's own words, "reworded", "sexual" (left out, and what hangs on it goes too),
    "urging" or "shout". `answers`: a question was asked just before it."""
    was = sentence
    sentence = _BROKEN_OFF.sub("...", sentence)
    if "sexual" in kinds and _ACT.search(sentence) \
            and all(w in _URGING for w in _words(sentence)) \
            and not (set(_words(sentence)) & {"to", "you"}):
        return None, "urging"
    sentence = _act(sentence, kinds, grade)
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
        if not (answers and _words(sentence)[:1] and _words(sentence)[0] in _BARE_YES
                and len(_words(sentence)) == 1):
            return None, "urging"
    return sentence, ("reworded" if sentence != was else None)


def _capital(text):
    m = re.search(r"[A-Za-z%s]" % MASK, text)
    return text if not m or m.group(0) == MASK else text[:m.start()] + text[m.start()].upper() + text[m.start() + 1:]


def word_turn(turn, kinds, grade, answers=False, muted=None, turns=None):
    """PURE but for `turns` (sillyword.slots' `uses`, of the whole caption). (text, whys). What
    one person says in one caption. `muted` is the words its dashes stand for. `whys` is the set of
    what was done to it (word_sentence, "mended" and "clean")."""
    was = " ".join(turn.split())
    flat = _mark(was, muted)
    if muted and grade == LITERAL and any(
            p.search(str(w or "")) for w in muted for p, _to_ in _EXPLICIT):
        grade = PLAIN                   # muted here by a switch, so PG-13's own word is not said
    opened = was[:1].isupper() or not _WORD.search(was[:2])
    whys = set()
    out = []
    for s in _SENTENCE.split(flat):
        text, why = word_sentence(s, kinds, grade, answers)
        if why:
            whys.add(why)
        if text:
            text, more = _close(text, grade, {"": sillyword.seed(flat)} if turns is None else turns)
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


def rewords(row, moments):
    """PURE. Would PG's own rules, before any word list, reword this row or leave it out? Then what
    VidAngel takes a line for was found in it."""
    kinds = kinds_at(moments, int(row["start_frame"]), int(row["end_frame"]))
    text = " ".join(str(row.get("text") or "").split())
    return bool(word_turn(text, kinds, PLAIN, muted=row.get("muted"))[1] & {"reworded", "sexual"})


def slots(row, moments, tier):
    """PURE. One row of spoken.said's (its "text" and "muted", on frames) with a clean word for
    each muted one and NOTHING else changed: the text, each new word marked as sillyword.slots
    marks it. A muted word no list knows keeps its marks. For muteword.py."""
    kinds = kinds_at([m for m in moments or [] if isinstance(m, dict)
                      and m.get("category") == "language"],
                     int(row["start_frame"]), int(row["end_frame"]))
    grade = describe.grade(tier)
    text, muted = str(row.get("text") or ""), row.get("muted")
    if not isinstance(muted, (list, tuple)) or len(muted) != text.count(MASK):
        return text
    uses, words, out = {"": seed(text, muted)}, iter(muted), []

    def mark(m):
        word = " ".join(str(next(words) or "").split())
        return OPEN + word + CLOSE if word else MASK
    text = re.sub(MASK, mark, text)
    lines = text.split("\n")
    for turn in lines if len(lines) > 1 and all(_TURN.match(x) for x in lines) else [text]:
        for s in _SENTENCE.split(" ".join(_TURN.sub("", turn).split())):
            s = _BROKEN_OFF.sub("...", s)
            out.append(sillyword.slots(_act(s, kinds, grade, slot=True), uses, _LISTS[grade]))
    return " ".join(out)


def fit(rows, moments, rate, tier, heard=False):
    """PURE. ([row], info): spoken.lines' rows as an edition at `tier` words them, in film
    order. A row keeps its id and its frames; one whose words are not the film's own carries
    "reworded": True, one that still has a muted word's dash in it "masked": True. A row's
    "muted" (the words its dashes stand for) is read here and goes no further. The rows
    handed in are not changed. `heard`: the film's own sound plays round these lines (muteword.py),
    so none is left out for being the sound of a scene. `info` counts what was "reworded", "masked"
    and "left_out"."""
    info = {"reworded": 0, "masked": 0, "left_out": 0}
    grade = describe.grade(tier)
    fps = captions._fps(rate)
    out = []
    asked = None                # the frame a question ended at
    hangs = None                # the frame a sexual line left out ended at
    again = None                # (text, frame) of the last reworded line
    guilty, known = _found(rows, moments)
    beside = [m for m in moments or [] if isinstance(m, dict) and m.get("category") == "language"] \
        if heard else moments
    for r in sorted(rows or [], key=lambda r: (int(r["start_frame"]), int(r["end_frame"]))):
        lo, hi = int(r["start_frame"]), int(r["end_frame"])
        kinds = kinds_at(beside, lo, hi)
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
        level = PLAIN if grade == LITERAL and (r.get("id") in guilty or "named" in kinds) else grade
        uses = {"": seed(text, muted)}
        at = 0
        for turn in turns:
            n = turn.count(MASK)
            said, why = word_turn(_TURN.sub("", turn), kinds, level, answers,
                                  None if muted is None else muted[at:at + n], uses)
            at += n
            whys |= why
            if said:
                spoken.append(said)
        # VidAngel takes this line for what it says. It is shown when something in it was
        # reworded, or when that was found in another line under the same tag (_found). With
        # nothing found in any of them, nobody can tell which it is about: none is shown.
        if "said" in kinds and "reworded" not in whys and spoken \
                and set(_said_over(moments, lo, hi)) - known:
            spoken = []
            whys.add("sexual")
        if spoken and not whys and hangs is not None \
                and not _REFUSES.match(" ".join(_words(" ".join(spoken)))) and lo - hangs <= HANGS_ON_S * fps \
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
            if "reworded" in whys and again and again[0] == shown and lo - again[1] <= AGAIN_S * fps:
                info["left_out"] += 1
                continue
            again = (shown, hi) if "reworded" in whys else again
        else:
            shown = text
        hangs = None
        row = dict((k, v) for k, v in r.items() if k != "muted")
        row["text"] = shown
        if changed:
            row["reworded"] = True
            info["reworded"] += 1
        if MASK in shown:
            row["masked"] = True
            info["masked"] += 1
        out.append(row)
    return out, info
