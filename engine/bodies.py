"""PURE. What a list's sentence says of a naked body or of sex, for the middle position of a switch (decided 2026-12-30).

These three rows were filtered at every level by their heading alone: a kiss in bed, a neon sign and a man in the shower as
well as a naked woman. On the middle position the film's own pictures decide (reading.py), and this module says which of
them are asked at all, and how mild they may make an entry.

`hard`: never asked, never left in: anybody who may be under 18, sexual violence, abuse, and whatever else stands on
levels.FLOOR beside nudity and sex themselves.
`grade`: None where the sentence says that it is SHOWN (a bare breast, a couple having sex, a strip club): whoever wrote
it saw it. "PG-13" or "PG" for the rest, and that is no more than a guess for the page: an entry stays there only where every
picture of it was looked at and none says otherwise."""
import re

import levels
import vidangel

ROWS = {"scene:Nudity & Immodesty": "nudity", "scene:Sex": "sex", "content:Sex": "suggestive"}      # a row of the page: its setting
KINDS = ("nudity", "sex", "suggestive")
_ASSAULT_LEAF = 40                      # vidangel.ASSAULT_LEAVES: what is only told of it is no scene to look at either


def _rx(words):
    return re.compile(r"\b(?:%s)\b" % words, re.I)


# Somebody who may be under 18 beside levels._YOUNG: what they go to, and whose child they are.
_YOUNG_TOO = _rx(r"cheerleaders?|high[- ]?school\w*|middle school|prom|classmates?|pupils?|freshm[ae]n|sophomores?|campers|puberty|jail ?bait|barely legal|"
                 r"young (?:wom[ae]n|m[ae]n|ladies|lady|couple|people|person|females?|males?)|(?:step ?|step-|grand)?(?:daughters?|sons?)|nieces?|nephews?")
# What no PG-13 film shows of a body, and what is done with one. A word that covers it ("her arms cover her breasts") counts as well: beside it something is seen.
_SHOWN = _rx(r"genital\w*|penis\w*|vagina\w*|vulva|testicle\w*|scrotum|groins?|crotch\w*|private(?:s| parts?| areas?)|pubic|nipples?|areola\w*|breasts?|boobs?|chest is (?:visible|exposed|shown)|"
             r"buttocks?|butts?|bottoms?|behinds?(?= (?:is|are|can|through))|rear ends?|backsides?|bums?|topless|bottomless|see-?through|transparent|sheer|thongs?|g-?strings?|lingerie|"
             r"pasties|frontal\w*|erect\w*|bulges?|"
             r"sex|sexual (?!references?|innuendo|remarks?|comments?|jokes?)\w+|sexually|intercourse|oral|masturbat\w*|orgasm\w*|climax\w*|thrust\w*|straddl\w*|grind\w*|hump\w*|gyrat\w*|penetrat\w*|"
             r"ejaculat\w*|semen|condoms?|moan\w*|pleasur\w*|pleas(?:es|ing) (?:a|an|the|him|her|himself|herself|each)|arous\w*|foreplay|(?:make|makes|making|made) love|"
             r"strip|strips|stripp(?:er|ers|ing)|striptease|pole[- ]danc\w*|lap[- ]?danc\w*|exotic danc(?:e|es|ing)|porn\w*|erotic\w*|brothels?|prostitut\w*|hookers?|orgy|orgies|threesomes?|swingers?|"
             r"bdsm|bondage|dominatri\w*|gags?|gagged|whips?|leash(?:es)?|harness\w*|handcuff\w*|tied|dildos?|vibrators?|"
             r"grop\w*|fondl\w*|squeez\w*|spank\w*|molest\w*|rap(?:e|es|ed|ing|ists?)|assault\w*|forc\w*|against (?:her|his|their) will|drugg\w*|incest\w*|necrophil\w*|bestial\w*|"
             r"pelvi\w*|pubes|strap-?ons?|mating|fluids?|menstrua\w*|grunt\w*|conjugal|kneel\w*|on (?:his|her) knees|push\w* (?:[\w']+ ){1,3}head|unbuckl\w*|"
             r"flash(?:es|ed|ing)? (?:him|her|them|his|the|a|an|people|someone)")
_BARE = _rx(r"nude\w*|naked\w*|nudity|undress\w*|unclothed|disrob\w*|no (?:clothes|clothing)|without (?:any |a |an |her |his |their )?(?:clothes|clothing|pants|underwear|top|bra|bottoms)|skinny[- ]?dip\w*|"
            r"(?:tak|remov|pull)\w* off (?:all )?(?:her|his|their|each other's) (?:clothes|bra|underwear|panties|boxers|briefs)|remov\w* (?:her|his|their|each other's) (?:clothes|bra|underwear|panties|boxers|briefs)")
_MAN_ABOVE = re.compile(r"\bfrom (?:the|his|their) (?:waist|chest|stomach|torso) up\b", re.I)
_NECK_ABOVE = re.compile(r"\bfrom (?:the|his|her|their) (?:shoulders?|necks?|collarbones?) up\b", re.I)
_WOMEN = _rx(r"wom[ae]n|lad(?:y|ies)|females?|actress\w*|she|hers?|people|person|couples?")
# Of what is left, what a PG film leaves out: somebody in less than clothes, a bed, a bath, and more of an embrace than a kiss.
_LESS_THAN_DRESSED = _rx(r"underwear|undies|under ?(?:pants|garments?|shirts?)|boxers?|briefs|bras?|panty|panties|bikinis?|speedos?|swim ?\w*|bathing|loin ?cloths?|towels?|robes?|corsets?|cleavage|low-?cut|"
                         r"bare\w*|expos\w*|shirtless|chests?|thighs?|stomachs?|waists?|hips?|legs?|lap|curves|silhouettes?|skimpy|revealing|tight|short (?:skirts?|dress\w*|shorts)|skirts?|"
                         r"tak\w* off|remov\w*|unbutton\w*|unzip\w*|zip\w*|lift\w*|getting dressed|get dressed|gets dressed|dressing|pants|"
                         r"beds?|bedrooms?|sheets?|covers|blankets?|mattress|couch\w*|sofas?|shower\w*|bath\w*|tubs?|hot tub|urinat\w*|toilets?|"
                         r"on top of|under him|under her|lies?|lying|lays?|laying|roll\w*|wrap\w*|press\w*|passionate\w*|heavily|lick\w*|suck\w*|bit(?:es?|ing)|neck|seduc\w*|provocativ\w*|sensual\w*|"
                         r"twerk\w*|adult|escorts?|affair|models?|playboy|magazines?|clubs?|dancers?|jock ?straps?|diapers?|enemas?|chastity|phall\w*|wedgies?|intimate\w*|massag\w*|opens?|behinds?|statues?|paintings?|sculptures?|drawings?|birth")


def _said(tag):
    return str((tag or {}).get("description") or "").strip()


def hard(tag):
    """The kinds of levels.FLOOR an entry has beside nudity and sex themselves, () for none."""
    kinds = [k for k in levels.floor(tag) or () if k not in (levels.NUDITY, levels.SEX, levels.TOUCH)]
    if levels.YOUNG not in kinds and _YOUNG_TOO.search(_said(tag)):
        kinds.append(levels.YOUNG)
    if levels.ASSAULT not in kinds and (tag.get("assault") or str(tag.get("leaf_id")) == str(_ASSAULT_LEAF)):
        kinds.append(levels.ASSAULT)
    return tuple(kinds)


def _content(tag):
    return vidangel.apart(tag) == vidangel.CONTENT_LABEL


def grade(tag):
    """The mildest level the sentence lets it stay at if the pictures agree, or None."""
    said = _said(tag)
    if not said or hard(tag) or _SHOWN.search(said):
        return None
    if _BARE.search(said) and not _NECK_ABOVE.search(said) and not (_MAN_ABOVE.search(said) and not _WOMEN.search(said)):
        return None
    # By the films' own ratings (3,470 lists): a PG film has one such scene of sex in a hundred films, and a look, a dance or a caress as often as any other.
    return "PG-13" if tag.get("root") == "Sex" and not _content(tag) or _BARE.search(said) or _LESS_THAN_DRESSED.search(said) else "PG"


def because(tag):
    """One sentence why `grade` says so."""
    kinds = hard(tag)
    if kinds:
        return "Never left in: %s." % ("somebody in it may be under 18" if levels.YOUNG in kinds else kinds[0])
    return "Nobody naked and no sex is described." if grade(tag) else "A naked body or sex is described."
