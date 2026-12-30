#!/usr/bin/python3
"""How strong a moment is that is seen and is not sexual: violence, gore, drugs and drink, what is medical.

Decided 2026-12-30: the heading a list files a moment under is only a hint. What its sentence says is done and
seen decides, to whom, and how much of it; so not everything filed as graphic is out at PG-13.

    judge(pairs, leaf) -> (level number, why), levels.LEVELS' numbers: 0 G, 1 PG, 2 PG-13, 3 R (out at all three)

`pairs` is [(what is there to see, what is only talked about)], one a sentence (levels.parts).

WHERE THE LEVELS COME FROM. Counted over the lists of 2,428 films from 1990 on, by the films' own ratings: a kind of
moment that films rated PG-13 have nearly as often as films rated R is PG-13; one that R films have four times as often
is R. Read apart by heading, because the heading holds what a short sentence leaves out: "shoots somebody" is as usual
in the one as in the other under the milder heading and six times as usual in R films under the graphic one. The counts
are in the hub's black-screen-text/request-49.md.

IN DOUBT THE STRICTER of two levels, never two up. No sentence of a list is quoted here or in the tests. PURE."""
import re

G, PG, PG13, R = range(4)

# The headings' leaves (vidangel.py). GRAPHIC ones raise by one level what the text leaves open.
VIOLENT, DRUGS, MEDICAL = (13, 14, 15, 16, 17), (10, 11, 12), (29, 30, 31, 32)
SEEN = VIOLENT + (26,) + DRUGS + MEDICAL
GRAPHIC = (12, 15, 16, 31)
# What is left where no kind below is named: under a graphic heading nobody can say, so it stays out.
_ELSE = {10: PG, 11: PG, 12: PG13, 13: PG, 14: PG, 15: R, 16: R, 17: PG13, 26: PG, 29: PG13, 30: PG, 31: R, 32: PG}


def _rx(words):
    return re.compile(r"\b(?:%s)\b" % words)


# ---- who --------------------------------------------------------------------------------------------------

_FOLK = (r"(?:(?:(?:police|service|gun|swords|work|business|fire|hang|stunt|crew|camera|horse)[ -]?)?(?:m[ae]n|wom[ae]n)|persons?|people|boys?|girls?|teen\w*|child(?:ren)?|kids?|toddlers?|bab(?:y|ies)|infants?|adults?"
         r"|soldiers?|guards?|officers?|victims?|patients?|prisoners?|human|humans|himself|herself|themselves|someone|somebody|others?|crowd|audience|passengers?|drivers?|knights?|warriors?|couple|students?|doctors?|nurses?"
         r"|cops?|policem[ae]n|cowboys?|pirates?|sailors?|shepherds?|farmers?|kings?|queens?|princes?|princess(?:es)?|priests?|nuns?|clowns?|waiters?|waitress(?:es)?|thie(?:f|ves)|robbers?|criminals?|villains?"
         r"|famil(?:y|ies)|fathers?|mothers?|brothers?|sisters?|sons?|daughters?|husbands?|wife|wives|boyfriends?|girlfriends?|individuals?|pedestrians?|hostages?|captives?|slaves?|gladiators?|inmates?|servants?)")
_BEAST = (r"(?:animals?|cats?|dogs?|horses?|birds?|monkeys?|apes?|gorillas?|pigs?|cows?|bulls?|fish(?:es)?(?! ?hooks?)|sharks?|bears?|wolf|wolves|elephants?|lions?|tigers?|goats?|sheep|rabbits?|mice|mouse|rats?|chickens?"
          r"|ducks?|dinosaurs?|snakes?|deer|creatures?|monsters?|aliens?|zombies?|dragons?|orcs?|ghosts?|vampires?|werewol(?:f|ves)|demons?|mutants?|skeletons?|giants?|trolls?|goblins?|beasts?|mummy|mummies|tentacles?|characters?)")
_THING = (r"(?:robots?|robotic|androids?|droids?|cyborgs?|machines?|snowm[ae]n|scarecrows?|toys?|dolls?|mannequins?|dummy|dummies|statues?|puppets?|figurines?|sculptures?|paintings?|drawings?|insects?|bugs?|spiders?|worms?|cockroach(?:es)?|mosquito(?:e?s)?|targets?)")
_NOT_FLESH = _BEAST[:-1] + "|" + _THING[3:]
_folk, _beast, _thing, _not_flesh = _rx(_FOLK), _rx(_BEAST), _rx(_THING), _rx(_NOT_FLESH)
_YOUNG = _rx(r"teen\w*|underage|under-age|minors?|boys?|girls?|child(?:ren)?|kids?|toddlers?|bab(?:y|ies)|infants?|newborns?|students?|adolescents?")
_NP = r"(?:(?:an?|the|two|three|four|several|some|many|multiple|another|one|other|numerous|various|dozens of|hundreds of|a group of|groups of) )?(?:[\w-]+ ){0,2}?"
_STARTS = re.compile(r"^(?:%s(?:%s|%s)(?:,? (?:and|or) |, )?)+(?!')" % (_NP, _FOLK, _NOT_FLESH))
_HURTS = (r"(?:shoot\w*|shot|stab\w*|kill\w*|hit\w*|strik\w*|struck|cut\w*|slic\w*|slash\w*|chop\w*|punch\w*|kick\w*|attack\w*|fight\w*|crush\w*|stomp\w*|step\w*|impal\w*|spear\w*|throw\w*|rip\w*|tear\w*|bit\w*|eat\w*|burn\w*|blow\w*|sever\w*|decapitat\w*|behead\w*"
          r"|dismember\w*|slay\w*|slaughter\w*|beat\w*|push\w*|smash\w*|destroy\w*|explod\w*|skin\w*|gut\w*|hold\w*|carr\w*|find\w*|see\w*|touch\w*|dissect\w*|twist\w*|break\w*|broken?|snap\w*|bend\w*|bent|of|at|into|through|from|off|with|is|are)")
_AT_A_BEAST = re.compile(r"\b(?:%s|dead|dying|injured|wounded|bloody) (?:[\w-]+ ){0,7}?%s\b" % (_HURTS, _NOT_FLESH))
# "... as a man shoots a creature": the man does it, it is not done to him.
_DOES = re.compile(r"\b%s%s (?=(?:shoots?|stabs?|kills?|hits?|strikes?|cuts?|slices?|slashes|chops?|punch\w*|kicks?|attacks?|fights?|crushes|stomps?|steps?|impales?|spears?|throws?|rips?|tears?|bites?|eats?|burns?|blows?|severs?|decapitates?|beheads?|slays?|beats?|smashes|destroys?|skins?|guts?|holds?|carries|finds?|touches|dissects?|butchers?|hunts?) (?:[\w-]+ ){0,4}?%s\b)" % (_NP, _FOLK, _NOT_FLESH))
_BY = re.compile(r"\bby (?:%s)(?:%s|%s)\b" % (_NP, _FOLK, _NOT_FLESH))
_PASSIVE = re.compile(r"^ ?(?:is|are|gets?|being|has been|was|were|can be seen being|is seen being|is shown being) (?:\w+ly )?(?:being )?(?:shot|hit|struck|cut|torn|bitten|eaten|beaten|thrown|\w+ed|blown|crushed|impaled)\b")
# "Pieces of an alien's flesh" on a man, and the arm that never was one.
_ITS_INSIDE = re.compile(r"\b%s(?:'s?)? (?:\w+ )?(?:flesh|guts|organs?|intestines|entrails|brains?|heart|skull|innards)\b" % _BEAST)
_HIS_INSIDE = re.compile(r"\b(?:%s'?s?|his|her) (?:\w+ )?(?:flesh|guts|organs?|intestines|entrails|brains?|heart|skull|innards)\b" % _FOLK)
_HIS_BODY = re.compile(r"\b(?:(?:dead|decapitated|headless|dismembered|mutilated) (?:\w+ )?%s|(?<!animal's )(?<!creature's )dead bod(?:y|ies)|(?<!animal )(?<!animal's )corpses?|cadavers?)\b(?! of (?:an? |the |several )?(?:\w+ )?(?:animal|creature))" % _FOLK)
# Whoever is no beast and no thing and has an arm is somebody: "bites the ferryman's arm".
_SOMEBODYS = re.compile(r"\b(?!%s'|it's|that's)[a-z]+'s (?:\w+ )?(?:heads?|face|arms?|hands?|legs?|foot|feet|fingers?|chest|back|neck|throat|stomach|shoulders?|eyes?|ears?|nose|body)\b" % _NOT_FLESH)
_NO_LIMB = re.compile(r"\brobot(?:ic)? (?:teenage )?(?:m[ae]n|wom[ae]n|boys?|girls?)\b|\b(?:mechanical|robotic|prosthetic|artificial|bionic|fake|glass|wooden|metal) (?:arms?|legs?|hands?|eyes?|eyeballs?|heads?|limbs?|fingers?|foot|feet)\b")
_OF_HIM = re.compile(r"\b(?:his|her|him|them|their|he|she)\b")


def victim(seen, folk_before=False, else_="folk"):
    """PURE. Who it is done to: "folk", "beast" (an animal, a creature) or "thing". Where a sentence names nobody it is
    `else_`: somebody, unless the whole entry speaks of beasts alone."""
    if _NO_LIMB.search(seen):
        return "thing"
    if _HIS_BODY.search(seen):
        return "folk"
    if _ITS_INSIDE.search(seen) and not _HIS_INSIDE.search(seen):
        return "beast"
    folk, other = _folk.search(seen), _not_flesh.search(seen)
    if other and not folk and _SOMEBODYS.search(seen):
        return "folk"
    if not other:
        return "folk" if folk else else_
    kind = "beast" if _beast.search(seen) else "thing"
    if not folk:
        return "folk" if folk_before and _OF_HIM.search(seen) else kind
    seen = _DOES.sub("it ", seen)
    if not _folk.search(seen):
        return kind
    m = _STARTS.match(seen)
    rest = _BY.sub(" ", seen[m.end():]) if m else _BY.sub(" ", seen)
    if m and _PASSIVE.search(rest):
        return "folk" if _folk.search(m.group(0)) else kind
    if _folk.search(rest):
        return "folk"
    if m and not _folk.search(m.group(0)):
        return kind
    return kind if _AT_A_BEAST.search(rest) else "folk"


# ---- what is done and seen ----------------------------------------------------------------------------------

_PART = (r"(?:heads?|arms?|hands?|legs?|foot|feet|fingers?|thumbs?|toes?|ears?|nose|tongue|limbs?|scalp|eyes?|jaw|body parts?|tails?|wings?|antenna\w*|tentacles?|claws?|trunk|horns?|paws?)")
_HEAD = r"(?:heads?|face|skull|forehead|eyes?|throat|neck|mouth|temple|chin|cheek)"
_BLADE = r"(?:kni(?:fe|ves)|swords?|ax|axes?|blades?|machetes?|hatchets?|daggers?|scissors|saws?|chainsaws?|razors?|spears?|pitchforks?|lances?|bayonets?|scythes?|sickles?|screwdrivers?|ice picks?|glass|sharp objects?)"
_WHOM = r"(?:(?:an?|the|two|three|four|several|some|many|multiple|another|other|his|her|each|one|numerous|more|both) )?(?:[\w'-]+ ){0,3}?"
_BLOOD_WORD = r"(?:blood(?! (?:tests?|pressure|types?|bank|sugar|samples?|drives?|relat\w+|brothers?|oranges?|moon|hounds?|donat\w*|transfusions?))\w*|bleed\w*|bled)"
_BLOOD = re.compile(r"\b%s" % _BLOOD_WORD)
def bloody(said):
    """PURE. Does the sentence name blood?"""
    return bool(_BLOOD.search(str(said or "").lower()))


_SHOT = re.compile(
    r"\b(?:(?:shoots?|shooting|shot|guns? down|gunned down|gunning down)(?: (?:and|then) \w+)?(?: dead)? (?!at\b|(?:[\w'-]+ ){1,4}?(?:at|towards?) (?:an?|the|another|him|her|them|several|two)\b|toward|into the|in the (?:air|direction)|out\b|up (?:a|the)|(?:an?|his|her|their|the|several|two) (?:(?!m[ae]n|wom[ae]n|people)\w+ )?(?:guns?|weapons?|rifles?|pistols?|bows?|arrows?|cannons?|flares?|rockets?|missiles?|lasers?|hoops?|pool|webs?|flames?|fire))%s(?:%s|%s|him|her|them|each other|one another)\b"
    r"|(?:is|are|was|were|been|being|gets?|getting) (?:\w+ )?(?:shot|gunned|sniped)\b(?! (?:at|out|down (?:a|the) \w*(?:tube|slide|hole)))|shot (?:in|through|by|dead|to death|down|repeatedly|multiple|several|with)\b|(?:shoots?|shooting) (?:in|through) (?:the|his|her) (?:%s|chest|back|leg|arm|stomach|shoulder|foot|knee|hand|side)"
    r"|(?:bullets?|gun ?shots?|gunfire) (?:\w+ ){0,2}?(?:hits?|hitting|strikes?|striking|pierc\w*|enters?|goes? through|penetrat\w*|rips? through)|gunshot victims?|firing squad|(?:shoots?|shooting|fires?|firing) (?:[\w']+ ){0,5}?(?:into|on) (?:an? |the )?(?:\w+ )?(?:crowd|group|people|m[ae]n|wom[ae]n)"
    r"|(?:shots?|gunshots?|gunfire|guns?|shoots?)\b[^,;]*\b(?:falls? (?:down|over|dead|to|back\w*|forward|limp)|collaps\w*|drops? (?:dead|down|to)))\b" % (_WHOM, _FOLK, _NOT_FLESH, _HEAD))
_NO_BULLET = _rx(r"water (?:guns?|pistols?)|squirt guns?|paint ?balls?|nerf|toy guns?|fake guns?|stun guns?|tasers?|tased|tranquili[sz]\w*|darts?|bean ?bags?|snowballs?|rubber bands?|arrows?|basketball|rubber bullets?|video games?|sling ?shots?|beams?|lasers?|bb guns?|electric\w*|webs?")
_STABBED = re.compile(r"\b(?:stab(?:s|bed|bing)?(?! (?:wound|mark)s?)|spear(?:s|ed|ing)(?= (?:an?|the|another|several|two|many|multiple|him|her)\b)|bayonet(?:s|ed|ing)?|run through|runs? (?:%s) through)\b(?! at\b)|\b(?:thrust|plung|driv|jab|shov|stick|stuck|push|ram)\w* (?:[\w'-]+ ){0,4}?%s (?:in|into|through)\b" % (_WHOM + _FOLK, _BLADE))
_IN_THE_HEAD = re.compile(r"\b(?:in|through|into|to|at|under|across) (?:the|his|her|their|its|an?|another|a \w+'s|another \w+'s) ?(?:[\w'-]+ ){0,2}?%s\b" % _HEAD)

# (what it is, a person: (milder heading, graphic heading), a creature or an animal: the same, the words).
# Asked of what is seen. The strongest one found counts.
KINDS = tuple((name, folk, beast, re.compile(r"\b(?:%s)\b" % words)) for name, folk, beast, words in (
    # nobody's level
    ("torture", (R, R), (PG13, R),
     r"tortur\w*|waterboard\w*|crucif\w+|flogg?\w*|branding irons?|(?:is|are|being|gets?) branded|brand(?:s|ed|ing) (?:an?|the|another|him|her|his|them)"
     r"|(?:pull|rip|yank|tear|drill)\w* (?:\w+ ){0,3}?(?:out |off |into )?(?:[\w']+ ){0,3}?(?:finger ?nails?|toe ?nails?|teeth|knee ?caps?)|drill\w* (?:[\w']+ ){0,4}?(?:in|into|through) (?:[\w']+ ){0,4}?(?:heads?|skulls?|arms?|hands?|legs?|knees?|foot|feet|chests?|backs?|bod(?:y|ies)|shoulders?|teeth|him|her|them|%s)"
     r"|nail(?:s|ed|ing)? (?:[\w']+ ){0,4}?(?:hands?|foot|feet|arms?|%s) (?:[\w']+ )?to|(?:fingers?|thumbs?|boots?|guns?|kni(?:fe|ves)|foot) (?:[\w']+ ){0,3}?(?:in|into|against|on|inside) (?:[\w']+ ){0,4}?wounds?|(?:squeez|pok|step|press(?!ure)|jab|twist)\w* (?:[\w']+ ){0,4}?wounds?"
     r"|(?:whip|lash)\w* (?:[\w']+ ){0,3}?(?:restrained|bound|tied|chained|shackled)|electrocut\w* (?:[\w']+ ){0,2}?(?:restrained|tied|bound)|electrodes?|cattle prod" % (_FOLK, _FOLK)),
    ("a part cut off", (R, R), (PG13, PG13),
     r"(?:partially |nearly |almost )?sever(?:s|ed|ing)?|decapitat\w*|behead\w*|dismember\w*|amputat(?:es|ed|ing|ion)|castrat\w*|headless|stumps? of (?:his|her|an? \w+'s|the \w+'s)|(?:bloody|gangrenous) stumps?|scalp(?:s|ed|ing)|guillotine\w*"
     r"|(?:cut|cuts|cutting|slic\w+|chop\w*|hack\w*|torn|tears?|tearing|ripp?(?:ed|s|ing)?|(?<!-)saw(?:ed|n|s|ing)?|pull\w*|blown|blows?|blowing|bites?|biting|bitten|shoots?|shot|knock\w*|falls?|falling|fell|comes?|pops?|twist\w*|lop\w*|break\w*|broken|bursts?|flies) (?:[\w'-]+ ){0,6}?(?<!his )(?<!her )(?<!their )%s (?:\w+ ){0,2}?off"
     r"|(?:cut|cuts|cutting|slic\w+|chop\w*|hack\w*|tears?|tearing|torn|rips?|ripping|ripped|(?<!-)saws?|sawing|bites?|biting|bitten|shoots?|blows?|blown|lop\w*) (?:[\w'-]+ ){0,4}?(?:his|her|their) (?:own )?%s off|(?:cuts?|cutting|slic\w+|chop\w*|hack\w*|tears?|tearing|rips?|ripping|saws?|sawing|bites?|biting|shoots?|blows?|lops?|lopping) off (?:[\w'-]+ ){0,6}?%s"
     r"|%s (?:\w+ )?(?:is |are |gets? |being |was )(?:\w+ )?(?:being )?(?:cut|sliced|chopped|hacked|torn|ripped|blown|bitten|shot|sawed|pulled|taken|knocked|chewed) off|(?:human|\w+'s|dead|own|cut-off|removed) heads? (?:is |are )?(?:\w+ )?(?:roll\w*|on a (?:stake|spike|pole|pike|plate|platter))|human heads?|(?:pull|twist|knock|punch)\w* off (?:[\w'-]+ ){0,3}?(?:heads?|arms?|legs?|hands?|fingers?|ears?)|(?:human )?body parts?|(?:faces?|heads?|hands?|hearts?|brains?|foot|feet|fingers?|ears?|eyes?|eyeballs?) (?:\w+ ){0,3}?in (?:an? |the |several )?(?:\w+ )?jars?|preserved (?:\w+ )?(?:faces?|heads?|hands?)|(?:spit|chew|swallow|eat|bit)\w* (?:out |off |on )?(?:[\w']+ ){0,3}?(?:fingers?|ears?|nose|tongue|toes?)(?! (?:food|sandwich\w*))|%s (?:\w+ )?(?:falls?|falling|comes?|coming|breaks?|flies|flying|pops?|drops?) off|limbs? back on|(?:human|dead|\w+'s) (?:limbs?|scalps?)|eat\w* (?:[\w'-]+ ){0,4}?alive|eat\w* (?:[\w'-]+ ){0,2}?\w+'s face|(?:is|are) exploded|(?:finger|toe)nail is separated"
     r"|(?:cuts?|cutting|slic\w+|chop(?:ped|s)?|splits?|torn|tears?|ripp?(?:ed|s)?|saw(?:ed|n|s)?|pull(?:s|ed)?|blown|bites?|bitten|broken|falls?|hacked) (?:[\w'-]+ ){0,4}?(?:in half|in two|into (?:\w+ )?pieces|to pieces|apart|to shreds)" % (_PART, _PART, _PART, _PART, _PART)),
    ("the inside of a body", (R, R), (PG13, PG13),
     r"gor(?:e|y)|guts|gutted|gutting|intestin\w+|entrails|innards|viscera|(?:internal|inner|vital|human|bloody|an?|the|several|removes?) organs?|organs|brain matter|brains(?! (?:damage|waves?|scans?))|disembowel\w*|eviscerat\w*|mutilat\w*|flay\w*|skinned(?! knees?)|skins (?:an?|the)|dissect\w*|autops\w*"
     r"|(?:pieces?|chunks?|bits) of (?:\w+ )?(?:flesh|skin)|human meat|(?:hold|carr|touch|eat|lick|squeez)\w* (?:an? |the |his |her |another |some )?(?:\w+ )?(?:brains?|heart|liver|kidneys?|lungs?)(?! (?:shap|scan|model|monitor|pendant|locket|necklace|box|balloon|card|cand|pillow|sign)\w*)|(?:bit\w*|tear\w*|torn|rip\w*|tak\w*|cut\w*) (?:an? |several )?(?:\w+ )?(?:chunks?|pieces?|bites?) (?:out )?of|flesh(?! wounds?)|(?:rip|tear|peel|cut|pull|slic|carv)\w* (?:[\w']+ ){0,3}?skin (?:off|from)|muscle tissue|uterus|(?:human|\w+'s) (?:hearts?|brains?) (?:is|are|can be) (?:visible|seen|shown|beating)|opens? (?:up )?(?:his|her|a \w+'s|another \w+'s) (?:own )?(?:chest|stomach|abdomen|head|skull)|butcher\w*|skinning|eyeballs?|eye sockets?|hollow eyes|pulls? out (?:\w+ ){0,2}?heart|(?:neck|chest|head|scalp|skull|stomach|body) (?:is |seen |opens? |being |are )*(?:torn |cut |ripped |split |slit )?open(?:s|ed|ing)?(?: up)?|opened (?:scalp|chest|head|skull|stomach|body)|piece of (?:[\w']+ ){0,2}?skin|vivisect\w*|(?:open|exposed) (?:\w+ )?skulls?|skull cavity|(?:pull|remov|tak|reach|dig)\w* (?:(?!kni|sword|arrow|bullet|glass|spear|blade|dagger|needle|shrapnel|object|piece|shard|tick|stitch|bandage)[\w']+ ){1,6}?(?:out of|from|into|inside) (?:[\w']+ ){0,2}?(?:abdomen|stomach|belly|chest cavity)|(?:pumping|beating) heart|human (?:scalps?|lungs?|livers?|kidneys?|remains|organs?)|(?:an?|the) (?:lung|heart|liver|kidney|brain) (?:lies|sits|is (?:seen|shown|visible|held))|(?:muscles?|bones?) (?:is |are )?(?:\w+ )?(?:visible|exposed|showing)|(?:shows?|showing|exposes?|exposing|exposed) (?:[\w']+ ){0,2}?(?:muscle|bone)|jaw out|out (?:[\w']+ ){0,3}?jaw(?:rip|tear|eat|remov)\w* (?:[\w']+ ){0,3}?(?:portion|part|piece) of (?:[\w']+ ){0,3}?brain|no eyes|exposed (?:bones?|muscles?|brains?|skulls?|flesh|ribs?|spine)|(?:bones?|brains?|tissue) (?:is|are|can be) (?:\w+ )?(?:visible|seen|shown|exposed)|visible tissue|operat\w* on (?:[\w'-]+ ){0,4}?(?:brain|heart)|(?:gash|wound|injury) and (?:the )?bones?|(?:bones?|muscles?|flesh|brain|skull|ribs|spine) (?:is |are |can be )?(?:exposed|protrud\w+|stick\w* out|visible through)"
     r"|(?:cuts?|cutting|slic\w+|carv\w+|rips?|ripping|tears?|tearing|splits?|slit\w*|blown?|blows) (?:open )?(?:[\w']+ ){0,4}?(?:%s|stomach|chest|belly|abdomen|heart|back|body|torso|man|woman|animal|creature) open|(?:heart|liver|lungs?|spine|eyeballs?|eyes?) (?:is |are )?(?:\w+ )?(?:ripped|pulled|torn|removed|cut|gouged|out of (?:his|her|a \w+'s))|(?:rip|pull|tear|cut|remov|tak)\w* (?:out )?(?:[\w']+ ){0,3}?(?:hearts?|livers?|lungs?|spines?|eyeballs?|eyes) (?:out|from)"
     r"|(?:head|face|body|bod(?:y|ies)|skull|torso|man|woman|person)s? (?:is |are |gets? )?(?:\w+ )?(?:explod\w+|melt\w*|burst\w*)|explod(?:es|ing) (?:head|body)|melt(?:s|ing|ed) (?:\w+ )?(?:face|skin|flesh)|cannibal\w*|maggots?|eat\w* (?:a |the )?(?:human|corpses?|dead (?:body|m[ae]n|wom[ae]n|person)|human flesh)|goug\w+|turned inside out|jaw ?bones?|burst\w* (?:out of|from|through) (?:his|her|an? \w+'s|another \w+'s|the \w+'s) (?:chest|stomach|belly|body|back|head)|(?:dead|aborted|bloody|preserved) f[oe]+tus\w*" % _PART),
    ("a throat cut", (R, R), (PG13, PG13), r"(?:slit|slic|slash|cut|cuts|cutting)(?:s|t?ing|ed|es)? (?:[\w']+ ){0,4}?(?:throats?|necks?)|(?:throats?|necks?) (?:is |are |being |gets? )?(?:\w+ )?(?:cut|sliced|slit|slashed|ripped)"),
    ("an open wound", (R, R), (PG13, PG13), r"(?:smash|cav|bash|crush)\w* in (?:an?|the|another|his|her)\b[^,;]*\b(?:heads?|skulls?|face)|through (?:his|her|an? \w+'s|another \w+'s|the \w+'s) (?:\w+ )?(?:heads?|face|skull|eyes?|neck|throat|chest|heart|torso|stomach|body)(?! with a needle)|holes? (?:\w+ ){0,2}?in (?:his|her|a \w+'s|another \w+'s|the \w+'s) (?:\w+ )?(?:chest|stomach|head|face|back|neck|torso|abdomen|forehead|throat|body)|carv\w* (?:[\w']+ ){0,4}?into (?:his|her|a \w+'s|another \w+'s|the \w+'s)|gash\w* (?:in|on|across) (?:his|her|a \w+'s|another \w+'s|the \w+'s) (?:neck|throat|head)|(?:open|gaping|deep|gruesome|gory|huge|exposed|infected) (?:\w+ )?(?:wounds?|lacerations?|cuts?|gash\w*|sores?|holes? in)"),
    ("a lot of blood", (R, R), (PG13, PG13),
     r"%s (?:[\w'-]+ ){0,4}?(?:spray\w*|spurt\w*|gush\w*|squirt\w*|pour\w*|splat\w*|spatter\w*|splash\w*|bursts?|shoots?|pools?|pooling|puddles?|everywhere|soak\w*|covers|covering|drench\w*|streams?|streaming|flow\w*|spews?|spewing|explod\w*|all over)"
     r"|(?:spray\w*|spurt\w*|gush\w*|squirt\w*|splat\w*|spatter\w*|splash\w*|pools?|puddles?|fountain|lots|large (?:amounts?|quantit\w+|pools?)|a lot|streams?|excessive|profuse\w*|spew\w*|heavily|heavy)\b[^,;]*? %s|surrounded by (?:\w+ ){0,3}?blood|(?:covered|soaked|drenched|bathed|caked|dripping|drenching) (?:[\w'-]+ ){0,5}?%s"
     r"|blood-?(?:soaked|drenched|covered|splattered|spattered|red)|bleed\w* (?:profusely|heavily|out|to death|badly)|drink\w* (?:[\w']+ ){0,3}?blood|(?:lies?|lying|lays?|laying) in (?:\w+ ){0,3}?blood" % (_BLOOD_WORD, _BLOOD_WORD, _BLOOD_WORD)),
    # a person hurt
    ("hurt in an eye", (PG13, R), (PG, PG13), r"(?:stab|pok|shoot|shot|cut|jab|thrust|push|press|burn|pierc)\w* [^,;]*\b(?:in|into|through|at) (?:[\w']+ ){0,3}?eyes?|(?:in|into|through|pull\w* [^,;]*out of) (?:his|her|their|a \w+'s|another \w+'s|the \w+'s) eyes?"),
    ("something in the body", (PG13, R), (PG, PG13),
     r"(?:face|head|body|hands?|back|neck|him|her) (?:down )?(?:in|on)to (?:an? |the |some |several )?(?:\w+ )?(?:rakes?|spikes?|nails?|blades?|saws?|hooks?|thorns|broken glass|shards?)|impal\w*|skewer\w*|pierc\w*(?! (?:ears?|scream\w*|sound|noise))|protrud\w*|lodged|embedded|penetrat\w*|nailed|protrusions?|sewn shut|thumb ?tacks?|(?:stick\w*|stuck) (?:out of|in|into|through) (?:[\w']+ ){0,3}?(?:%s|%s|chest|back|stomach|shoulders?|side|abdomen|torso|body)|shrapnel"
     r"|(?:arrows?|spears?|harpoons?|swords?|kni(?:fe|ves)|daggers?|blades?|nails?|spikes?|stakes?|poles?|bullets?|glass|needles?|hooks?|weapons?|hatchets?|ax|axes?) (?:[\w'-]+ ){0,3}?(?:in|into|through|hits?|strikes?|out of|from) (?:the |his |her |their |its |an? |another |several |two )?(?:[\w'-]+ ){0,2}?(?:%s|%s|%s|chest|back|stomach|shoulders?|side|abdomen|torso|body|thigh|knees?)" % (_PART, _HEAD, _PART, _HEAD, _FOLK)),
    ("shot with arrows", (PG13, PG13), (PG, PG13), r"(?:shot|shoot\w*|hits?|hit|kill\w*|struck) (?:[\w'-]+ ){0,8}?(?:with|by) (?:an? |several |multiple |two |the )?(?:\w+ )?(?:arrows?|spears?|harpoons?|crossbows?|bolts?)|(?:arrows?|spears?) (?:hits?|strikes?|kills?)"),
    ("cut with a blade", (PG13, PG13), (PG, PG13),
     r"(?:slash(?:es|ed|ing)?|slic(?:es|ed|ing)|slices?|carv(?:es|ed|ing)|hack(?:s|ed|ing)?|chop(?:s|ped|ping)?) (?:at )?%s(?:%s|%s|him|her|them|%s|chest|back|stomach|abdomen|side)|(?:cuts?|cutting) (?:himself|herself|themselves|him|her|(?:an?|another|the|his|her|their) (?:own )?(?:[\w'-]+ ){0,2}?(?:%s|%s|side|chest|back|stomach|skin|palms?|wrists?))(?! (?:hair|free|loose|down|rope\w*|ties|clothes|clothing|off))"
     r"|(?:is|are|being|gets?) (?:cut|slashed|sliced|hacked)|(?:hits?|struck|strikes?|kills?|swings?|attack\w*) (?:[\w'-]+ ){0,5}?with (?:an? |the |his |her |their |several )?(?:\w+ )?%s|(?:cuts?|cutting|slit\w*) (?:[\w']+ ){0,3}?wrists?" % (_WHOM, _FOLK, _NOT_FLESH, _PART, _FOLK, _PART, _BLADE)),
    ("a bone or a neck broken", (PG13, PG13), (PG, PG13), r"(?:snap|brak|break|broke|broken|crack|dislocat|fractur|twist)\w* (?:[\w'-]+ ){0,5}?(?:necks?|arms?|legs?|fingers?|bones?|wrists?|spines?|backs?|ribs?|nose|jaw|skulls?|knees?|ankles?|shoulders?)|(?:necks?|bones?|arms?|legs?|fingers?|spine|nose) (?:is |are |being |can be heard |heard )?(?:\w+ )?(?:snap\w*|crack\w*|broken|break\w*|dislocat\w*|bends? \w*)"),
    ("somebody burning", (PG13, PG13), (PG, PG13), r"on fire|(?:%s|he|she|they|clothes|clothing|hair|shirt|dress|coat|pants|sleeve) (?:is |are )?(?:\w+ )?catch\w* (?:on )?fire|in flames|aflame|ablaze|burn\w* (?:alive|to death|%s(?:%s|him|her|them|\w+'s))|(?:%s|he|she|they) (?:is |are )?(?:\w+ )?burn(?:s|ing)|engulfed|flamethrower\w*|scald\w*|(?:burn\w*|sizzl\w*|blister\w*|scorch\w*|melt\w*) (?:[\w']+ ){0,3}?(?:skin|face|hands?|flesh|arms?|back|chest)|fire (?:at|on|onto) (?:an?|the|another|several|two) (?:\w+ )?(?:m[ae]n|wom[ae]n|boys?|girls?|people)|(?:fire|flames) (?:is |are )?(?:on|over|all over|around|covers?) (?:his|her|their|an? \w+'s) (?:\w+ )?(?:heads?|bod(?:y|ies)|hair|face|back|arms?|clothes)|(?:badly|severely) burn\w*|molten|boiling|(?:skin|face|flesh|hands?) (?:is |are )?(?:\w+ )?(?:burn\w*|blister\w*|sizzl\w*|scorch\w*|charred)|acid" % (_FOLK, _WHOM, _FOLK, _FOLK)),
    ("a burned or rotting body", (PG13, PG13), (PG, PG13), r"charred|decompos\w*|decay\w*|rott(?:ing|ed|en)|mummif\w*|burn(?:ed|t) (?:\w+ )?(?:corpses?|bod(?:y|ies)|remains|m[ae]n|wom[ae]n|face|skin)|half-eaten|mangled|disfigur\w*|deform\w*|skin (?:is )?(?:\w+ )?peel\w*|peel\w* (?:[\w']+ ){0,3}?skin|mummy\w*|disturbing"),
    ("suicide", (PG13, R), (PG13, PG13), r"suicid\w*|(?:shoots?|hangs?|hanging|stabs?|kills?|poisons?|drowns?|cuts?) (?:himself|herself|themselves)|tak\w* (?:his|her|their) own li(?:fe|ves)|(?:gun|shotgun|pistol|rifle|revolver) (?:\w+ ){0,3}?(?:in|inside|into|to|under|beneath|against|at) (?:(?:his|her) own|(?:his|her) (?:own )?mouth)|(?:gun|shotgun|pistol|rifle|revolver|knife|razor|blade) to (?:his|her) (?:own )?(?:head|temple|chin|neck|throat|wrists?)|wrist [^,;]*\bcuts? it|(?:steps?|walks?|stands?|jumps?) (?:[\w']+ ){0,4}?in front of (?:an? |the )?(?:oncoming |moving |speeding )?(?:cars?|trains?|trucks?|bus)|(?:jumps?|leaps?) (?:to (?:his|her|their) death|in front of a \w*train)|(?:cuts?|cutting|slits?|slitting|slash\w*) (?:his|her|their) (?:own )?wrists?"),
    ("hanged", (PG13, R), (PG, PG13), r"hanged|noose\w*|lynch\w*|gallows|hang\w* (?:[\w']+ ){0,4}?(?:by (?:the|his|her|their) necks?|from (?:a |the )?(?:rope|tree|ceiling|rafters?|gallows)|dead)|rope (?:is )?around (?:[\w']+ ){0,3}?neck"),
    ("killed", (PG13, PG13), (PG, PG13), r"kill(?:s|ed|ing)?|murder\w*|execut(?:es|ed|ing|ion\w*)|assassinat\w*|massacr\w*|slaughter\w*|slain|slays?|to (?:(?:his|her|their|its) )?deaths?|dies|died|dying|die|perish\w*|casualt\w*|sacrific\w*|strang\w*|suffocat\w*|smother\w*|(?:bags?|plastic|pillow) (?:\w+ ){0,2}?over (?:[\w']+ ){0,3}?(?:heads?|face|mouth)|genocide|poison(?:s|ed|ing)?|obliterat\w*|gassed|(?:noxious|poison\w*|toxic|lethal|nerve|mustard) gas|(?:push|throw|threw|thrown|kick|shov|toss|knock|drop|sent fly|sends? \w+ fly)\w* (?:[\w']+ ){0,4}?(?:out of|off|from|over) (?:of )?(?:an? |the )?(?:\w+ )?(?:airplane|plane|helicopter|roof|building|bridge|balcony|tower|cliff|great height|skyscraper|ledge|(?:moving |speeding )?train)"),
    ("crushed or trampled", (PG13, PG13), (PG, PG13), r"crush(?:es|ed|ing)?|trampl\w*|squash\w*|flatten\w*"),
    ("eaten by a beast", (PG13, PG13), (PG, PG13), r"(?:eats?|eating|eaten|devour\w*|swallow\w*|maul\w*|feed\w* on|chew\w* on) (?:by |alive|%s(?:%s|him|her|them))|(?:being |is |are |gets? )(?:eaten|devoured|swallowed|mauled)" % (_WHOM, _FOLK)),
    ("whipped", (PG13, PG13), (PG, PG13), r"whip(?:s|ped|ping)|lash(?:es|ed|ing)|(?:beat|hit|strik)\w* (?:[\w']+ ){0,4}?with (?:a |his |her |the )?(?:\w+ )?(?:belt|whip|cane|switch|paddle|chain|hammer|crowbar|baseball bat)"),
    ("a wound", (PG13, PG13), (PG, PG13), r"wounds?|wounded|gash(?:es|ed)?|lacerat\w*|(?:bullet|stab) ?(?:holes?|marks?)|stitch\w*|sutur\w*|cauteri\w*|scars?|scarred|lesions?|tourniquets?|burn (?:injur\w+|wounds?|marks?)|burns (?:on|cover\w*|are|can)|sores?|(?:tooth|teeth) (?:is |are |falls? |fall |fly |flies |being )?(?:out|knocked|broken|missing|pulled)|(?:spits?|knock\w*|los\w*|break\w*|pull\w*|extract\w*) (?:[\w']+ ){0,4}?(?:tooth|teeth)|dead skin|finger ?nails?|toe ?nails?|remov\w* (?:[\w']+ ){0,3}?(?:teeth|tooth)|stapl\w*|bear ?traps?|boils|pus|blisters?|sew\w* (?:[\w']+ ){0,4}?(?:skin|limbs?|mouth|arm|leg)|missing (?:an? |his |her )?(?:%s)|(?:%s) (?:is |are )?missing" % (_PART, _PART)),
    ("sniffed for the smell", (PG13, PG13), (PG, PG), r"(?:sniff|huff|inhal)\w* (?:[\w']+ ){0,4}?(?:markers?|glue|paint|gasoline|fumes|aerosol\w*|nitrous\w*)"),
    ("dead", (PG13, R), (PG, PG13), r"dead(?! ?(?:lock|end|line|bolt|pan|lift|weight|sea|tired))|corpses?|cadavers?|lifeless|deceased|(?:several|many|piles? of|multiple|two|three|numerous|the|various) (?:\w+ )?bodies|bod(?:y|ies) (?:is|are|can be|lies|lying|lay|on|in|float\w*|hang\w*|bags?|falls?|drops?|being)|(?:body|bodies|remains) of|coffins?|caskets?|shrouds?|funeral pyres?|cremat\w*|morgue|drowned|unresponsive"),
    ("a little blood", (PG13, PG13), (PG13, PG13), _BLOOD_WORD),
    # everyday violence
    ("a blow", (PG, PG13), (PG, PG13),
     r"punch\w*|hits?|hitting|kick\w*|slap(?:s|ped|ping)?|headbutt\w*|head-butt\w*|beat(?:s|en|ing)?|fight\w*|fought|fistfight\w*|brawl\w*|strikes?|struck|striking|smack\w*|smash\w*|slam\w*|elbow\w*|kne(?:es|ed)|wrestl\w*|tackl\w*|clubs?|clubbed|bash\w*|knock\w*|whack\w*|stomp\w*|pistol[- ]whip\w*|attack\w*|assault\w*|spank\w*|backhand\w*|a blow|blows (?:to|are|on)|body ?slam\w*|unconscious|poke[sd]?|poking|pinch\w*|bit(?:es|ing|ten)|bite|bit (?:by|on|in|his|her|him)|scratch\w*|claw(?:s|ed|ing)|sting\w*|stung|spar\w*|duel\w*|martial arts|box(?:es|ing)|flips?|bonks?|swat\w*|swings?|charg\w*|violen\w*|mace|pepper[- ]?spray\w*|catapult\w*|collied|splash\w*|spray\w*|splatter\w*|whisk\w*|abus\w*|rough\w*|jab\w*|ram(?:s|med|ming)?|trip(?:s|ped|ping)|pelt\w*|step(?:s|ped|ping) on"),
    ("pushed or thrown", (PG, PG13), (PG, PG13), r"push\w*|shov\w*|throw\w*|threw|thrown|grab\w*|drag\w*|pull\w*|yank\w*|pin(?:s|ned|ning)|toss\w*|hurl\w*|fling\w*|flung|shak(?:es|ing)|squeez\w*|twist\w*|drops?|dropped|lifts?|launch\w*|jump\w* on|catch\w*|snatch\w*|manhandl\w*|chas\w*|hung upside|hang\w* upside|dangl\w*|hang\w*"),
    ("shots, nobody hit", (PG, PG13), (PG, PG13), r"shoots?|shooting|shot|shots|shootout|gunshots?|gunfire|fir(?:es|ed|ing)|bullets?|guns?|rifles?|pistols?|weapons?|cannons?|missiles?|rockets?|torpedo\w*|grenades?|battle\w*|war|combat|army|armies|arrows?|bows?|swords?|kni(?:fe|ves)|lasers?|spears?|axes?|blades?"),
    ("an explosion", (PG, PG13), (PG, PG13), r"explo(?:d\w*|s\w*)|blow(?:s|n|ing)? up|bombs?|bombed|bombing|blast\w*|detonat\w*|burst\w*|shatter\w*|destroy\w*|disintegrat\w*|vaporiz\w*|demolish\w*|electrocut\w*|electric\w*|shock(?:s|ed|ing)?|lightning|tasers?|tased|tasing|stun\w*|zap\w*"),
    ("a crash", (PG, PG13), (PG, PG13), r"crash\w*|collid\w*|collision|run(?:s)? (?:over|into)|ran (?:over|into)|wreck\w*|flips? over|roll(?:s|ed|ing) over|drives? (?:over|into|off)|plow\w*|avalanche|earthquake|tornado|collaps\w*|storm|flood\w*|sink\w*|swerv\w*|bump\w*"),
    ("a fire", (PG, PG13), (PG, PG13), r"fire|fires|flames?|burn\w*|smok(?:e|ing)|steam|lava|singed|hot"),
    ("choked or drowning", (PG, PG13), (PG, PG13), r"chok\w*|drown\w*|under ?water|gasp\w*|by the (?:throat|neck|collar)|throat|gag(?:s|ging)?|(?:head|face) (?:in|into) (?:\w+ ){0,3}water|submerg\w*|(?:tear|toxic|knock-?out|sleeping|poison\w*|nerve|mustard) gas|gassed|gas (?:leak|chamber|canister|grenade)s?"),
    ("tied up or held", (PG, PG13), (PG, PG13), r"tied|tying|ties|bound|gagged|handcuff\w*|restrain\w*|chain\w*|captiv\w*|hostages?|kidnap\w*|abduct\w*|captur\w*|imprison\w*|locked|cage\w*|trapped|arrest\w*|held|holds?|holding|threaten\w*|menac\w*|point\w*|aim\w*|shackle\w*|straps?|strapped|force[sd]?|forcing|struggl\w*|whip|cruel\w*"),
    ("hurt, no blood", (PG, PG13), (PG, PG13), r"injur\w*|bruis\w*|swollen|swell\w*|black eyes?|scrap(?:es?|ed|ing)|cuts?|hurt\w*|pain\w*|limp\w*|bandag\w*|passe[sd] out|faint\w*|tranquili[sz]\w*|darts?|scream\w*|agony|groan\w*|convuls\w*|seizures?|bleach|frozen|freez\w*|ill|sick|crutch\w*|casts?|splinters?|thorns?|puncture\w*|marks?|paraly[sz]\w*|stuck|dislodg\w*|relocat\w*|run(?:s|ning)? from|unnatural\w*|contort\w*"),
    ("bones", (PG, PG), (PG, PG), r"skelet\w*|skulls?|bones|taxiderm\w*|stuffed"),
    ("a fall from high up", (PG, PG13), (PG, PG13), r"(?:falls?|falling|fell|jumps?|jumping|leaps?|plummet\w*|tumbl\w*|slips?|slides?|sliding|rolls?) (?:[\w']+ ){0,6}?(?:cliffs?|buildings?|roof\w*|windows?|heights?|ledges?|stairs?|stairway|staircase|bridges?|balcon\w*|trees?|ladders?|horses?|vehicles?|cars?|trucks?|trains?|planes?|airplanes?|helicopters?|boats?|ships?|mountains?|hills?|holes?|pits?|death|distance|sky|tower\w*|ravine|water|animal|motorcycles?|bikes?|bicycles?)"),
    ("a fall", (G, PG13), (G, PG13), r"falls?|falling|fell|trips?|stumbl\w*|slips?|tumbl\w*|topples?|lands?|landing"),
    # what is medical
    ("born", (PG, PG13), (PG, PG13), r"births?|birthing|labou?r|labou?r pains|childbirth|(?:is|are|was) born|lays? (?:an? |several )?eggs?|deliver\w* (?:a |her |the |an )?(?:\w+ )?(?:bab(?:y|ies)|child|calf|foal|animal)|contractions?|newborns?|water breaks|midwi\w*|pregnan\w*"),
    ("seen of a birth", (PG13, PG13), (PG, PG13), r"f[oe]+tus\w*|placenta|afterbirth|umbilical|crowning|amniotic|c-?section|caesarean|cesarean|miscarr\w*|abort\w*|stillborn"),
    ("the body's own business", (PG13, PG13), (PG, PG13), r"menstru\w*|reproductive fluids?|between (?:her|a woman's|another woman's|the woman's) legs|tampons?|feminine (?:hygiene|products?)|sanitary (?:pads?|napkins?)|breast ?-?(?:feed\w*|pump\w*|milk)|lactat\w*|nursing (?:her|a)|condoms?|sperm|semen|insemin\w*|catheters?|enemas?|rectal|pelvic|gyn[ae]+colog\w*|stirrups|speculum|circumcis\w*"),
    ("an operation", (PG, PG13), (PG, PG13), r"surger\w*|surgical\w*|operat(?:es|ed|ing|ion|ions) (?:on|table|room)|an operation|procedures?|ultrasound|incisions?|scalpels?|transplant\w*|remov\w* (?:an? |the )?(?:bullet|splinter|arrow|tracker|chip|object|device)"),
    ("an opened body", (PG13, R), (PG, PG13), r"(?:brain|heart|open-heart) surger\w*|surgery on (?:[\w']+ ){0,2}?(?:brain|heart)"),
    ("a private part", (PG13, PG13), (PG, PG13), r"lubricants?|buttocks|crotch|groin|prophylactics?|contracepti\w*|underwear|panties|bra"),
    ("a needle", (PG, PG13), (PG, PG13), r"inject\w*|needles?|syringes?|ivs?|iv|vaccin\w*|epi-?pens?|defibrillat\w*|cpr|resuscitat\w*|intubat\w*|tubes?|oxygen|transfusions?|blood (?:tests?|samples?|pressure|transfusions?)|hospital\w*|medic\w*|x-?rays?|exam\w*|prosthe\w*|doctors?|nurses?|acupuncture|chest compressions?|narcan|swabs?|life support|stretchers?|wheelchair|dentist|dental|tattoo\w*|treat\w*|amputee\w*"),
    ("sick", (PG, PG13), (PG, PG13), r"vomit\w*|throw\w* up|threw up|retch\w*|regurgitat\w*|puk\w*|nause\w*|gagging|motion sickness|wretch\w*|foam\w* (?:at|from|out)|bodily fluids?"),
    ("disgusting", (PG, PG13), (PG, PG13), r"spits? (?:\w+ ){0,2}?(?:on|at|in|into) (?:an?|the|another|his|her|other|several)|(?:eat\w*|swallow\w*|chew\w*) (?:\w+ ){0,3}?(?:insects?|bugs?|worms?|cockroach\w*|spiders?|animals?|raw)|(?:insects?|bugs?|worms?|spiders?|parasites?|leech\w*) [^,;]*\b(?:on|in|into|out of|under|over) (?:an?|the|his|her|another)|covered in (?:insects|bugs|worms)|parasites?|leech\w*|ashes|slime\w*|goo|fluids?|dissolv\w*|transform\w*|distort\w*"),
    ("a toilet", (PG, PG13), (PG, PG13), r"urinat\w*|urine|urinals?|pee(?:s|d|ing)?|toilet\w*|defecat\w*|fec(?:es|al)|bowel\w*|excrement|diapers?|poop\w*|outhouse|bathroom|restroom|dung|manure|relie(?:f|v)\w*|wets?|bed ?pans?|diarrhea|laxative\w*|droppings|sewage|stool|soil(?:s|ed)|mud"),
    ("wind and spit", (G, PG), (G, PG), r"(?:passe?s?|passing|pass) gas|gas|flatul\w*|farts?|farting|burp\w*|belch\w*|spits?|spitting|spat|sneez\w*|hiccup\w*|drool\w*|slobber\w*|snot|cough\w*|saliva|mucus|phlegm|blows? (?:his|her) nose|picks? (?:his|her) nose|nose picking|boogers?|ear ?wax|sweat\w*|lick\w*|raspberr\w*|tongues? out|yawn\w*|snor(?:es|ing)|spittle|runny nose|(?:up|out of|from|in) (?:his|her|a \w+'s|its) (?:nose|nostrils?)"),
    # drink and drugs
    ("drugged by somebody", (PG13, PG13), (PG, PG13), r"drugged|rohypnol|spik(?:es|ed|ing) (?:[\w']+ ){0,3}?(?:drink\w*|food|water|punch)|chloroform\w*|roofie\w*|(?:handful|bottle|lots|many|several|multiple) (?:of )?(?:\w+ )?pills|knocks? (?:\w+ ){0,3}?out with"),
    ("drink", (G, PG), (G, PG), r"alcohol\w*|beers?|wine|liquor|vodka|whiske?y|champagne|cocktails?|drinks?|drinking|bar|bars|rum|martinis?|margaritas?|flasks?|pub|bartender|tequila|scotch|gin|kegs?|brandy|mead|ale|saloon|toast\w*"),
    ("drunk", (PG, PG13), (PG, PG13), r"drunk\w*|intoxicat\w*|tipsy|inebriat\w*|hung ?over|hangover|under the influence|high|chugs?|chugging|binge"),
    ("smoking", (PG, PG), (PG, PG), r"cigar\w*|smok\w*|tobacco|vap(?:es?|ing|ed)|vaporizers?|pipes?|hookah|snuff|chew\w* tobacco|ashtray|lights? (?:up|a)|puffs?"),
    ("a medicine", (PG, PG13), (PG, PG13), r"medicine\w*|medication\w*|pills?|tablets?|aspirin|capsules?|prescription|painkillers?|sedat\w*|anesthe\w*|morphine|antidepress\w*"),
))
_BY_NAME = {k[0]: k for k in KINDS}

# ---- drugs, which are asked together with who and what is done with them ------------------------------------

_HARD = _rx(r"cocaine|coke (?:lines?|up)|heroin\w*|meth|methamphetamines?|crystal meth|crack(?: cocaine| pipes?)|crack(?=\W*$)|lsd|ecstasy|opium|(?<!battery )acid tabs?|ketamine|mdma|pcp|amphetamines?|quaaludes?|hallucinogen\w*|narcotics?|speedball|magic mushrooms?|psychedelic\w*|white powder|peyote|fentanyl|opi(?:oids?|ates?)|oxycod\w*|bath salts|laudanum|molly|ayahuasca|psilocybin|(?:tak|eat|consum|ingest)\w* (?:\w+ ){0,2}mushrooms|quaalude\w*|xanax|vicodin|percocets?|morphine")
_SURE_WEED = _rx(r"marijuana\w*|cannabis|bongs?|hash(?:ish)?|thc")
_WEED = _rx(r"marijuana\w*|weed|cannabis|pot(?! (?:of|belly|holes?|roast|luck|lid))|joints?(?! (?:is|are|account|custody|effort|venture))|bongs?|hash(?:ish)?|blunts?|reefers?|edibles?|water pipes?|pot brownies?|thc|dispensary")
_SOME_DRUG = _rx(r"(?:illegal|illicit|recreational|futuristic|unidentified|unknown|hard|street|party) (?:\w+ )?(?:drugs?|substances?|pills?|medications?|steroids?)|laced with|drugs|drug (?:use\w*|deal\w*|paraphernalia|addict\w*|abuse|overdose|trip)|a drug|drugged|(?:illegal |a )?stimulants?|chemical fumes|inhalants?|whippets?|paraphernalia|overdos\w*|addicts?|addicted|stoned|on drugs|getting high|gets? high|hallucinat\w*|dealers?|controlled substances?|(?:sell|sold|buy|bought|steal|stole)\w* (?:\w+ ){0,3}?(?:tranquilizers?|painkillers?|pills?|prescription\w*|medication\w*)")
_TAKES = _rx(r"bit(?:es|ing) into|snort\w*|smok\w*|inject\w*|inhal(?!er)\w*|shoot\w* up|freebas\w*|tak(?:es?|en|ing)|took|us(?:es?|ed|ing)|sniff\w*|eat\w*|swallow\w*|consum\w*|ingest\w*|lick\w*|huff\w*|high|puffs?|exhal\w*|to (?:his|her|their) (?:lips|mouth)|lights?|does|doing|do|rubs?|drinks?|stoned|lines?|overdos\w*|trip\w*|vap(?:es|ing)|shar(?:es?|ing)|tast\w*|abus\w*|chew\w*|on(?:to)? (?:[\w']+ ){0,3}?tongue|in(?:to)? (?:his|her|their|an? \w+'s|another \w+'s) (?:\w+ )?(?:mouth|arms?|nose|veins?|lips)|pass(?:es|ing) (?:\w+ ){0,3}?around")
_INTO_HIM = _rx(r"snort\w*|inject\w*|shoot\w* up|freebas\w*|needles?|syringes?|lines?|smok\w*|inhal(?!er)\w*|sniff\w*|exhal\w*|pipes?")
_TOBACCO_OR_DRINK = re.compile(_BY_NAME["drink"][3].pattern + "|" + _BY_NAME["smoking"][3].pattern + "|" + _BY_NAME["drunk"][3].pattern)


_SMOKES_WHAT = re.compile(r"\b(?:smok|inhal|snort)(?:e|es|ed|s|ing) (?!(?:an?|the|from|on|in|at|with|and|while|his|her|their|out|up|or|something|several|multiple|some|two|three|many|together|outside|inside|through|near|next|behind|during|before|after|by|as|for|e-?cig\w*|electronic|cigar\w*|tobacco|smoke|hookah|vap\w*|pipes?|cigs?|lit)\b)[a-z]{4,}")
_YOUNG_HAS_IT = re.compile(r"\b(?:boys?|girls?|teen\w*|kids?|child(?:ren)?|students?)\b[^.;]*\bdrugs?\b[^.;]*\b(?:he|she|they) (?:is |are |has |have )?(?:hand|sell|hold|carr|giv|buy|bought|sold|tak)\w*")


def _drug(seen, told, leaf):
    """PURE. (level, why) of an illegal drug, or of a young one with a drink or a smoke; None where there is neither."""
    if leaf in DRUGS:                         # "takes acid" is no burn
        seen, told = [re.sub(r"\bacid\b(?! (?:reflux|burn))", "lsd", x) for x in (seen, told)]
    text = seen + " " + told
    if leaf in MEDICAL and not re.search(r"\billegal|\billicit|\brecreational", text) and not _HARD.search(text) and not _SURE_WEED.search(text):
        return None                           # what a doctor gives is a medicine
    hard, weed, some = _HARD.search(text) or leaf in DRUGS and re.search(r"\bcoke\b(?! (?:can|bottle))", text), (_WEED if leaf in DRUGS + (26,) else _SURE_WEED).search(text), _SOME_DRUG.search(text)
    if leaf == 12 and not _YOUNG.search(seen) and not (hard or weed or some) and re.search(r"\b(?:smok|snort|inhal(?!er)|inject)", seen) and not re.search(r"\b(?:cigar|tobacco)", seen):
        some = True
    if hard or weed or some:
        there = _HARD.search(seen) or _WEED.search(seen) or _SOME_DRUG.search(seen) or some is True
        if there and _YOUNG.search(seen) or _YOUNG.search(text) and leaf in DRUGS and there:
            return R, "a young one and a drug"
        if _YOUNG_HAS_IT.search(text) or there and re.search(r"\bin(?:to)? (?:his|her|their) (?:own )?eyes?\b", seen):
            return R, "a drug taken, or a young one's"
        if there and _HARD.search(seen) and _INTO_HIM.search(seen):
            return R, "a drug taken"
        if there and (_HARD.search(seen) or _WEED.search(seen)) and _TAKES.search(seen):
            return R, "a drug taken"
        if there and _TAKES.search(seen) and (_INTO_HIM.search(seen) or re.search(r"\b(?:illegal|illicit|recreational|hard|street) (?:\w+ )?(?:drugs?|substances?|pills?|powders?|liquids?|tablets?|mushrooms?)\b", seen)):
            return R, "a drug taken"
        return PG13, "a drug"
    if leaf == 12 and _YOUNG.search(seen) and _SMOKES_WHAT.search(seen):
        return R, "a young one and a drug"        # what is smoked has a name, and it is not tobacco's
    if leaf == 12 and _YOUNG.search(seen) and re.search(r"\bsteroids?\b|\b(?:inhal|sniff|huff)\w* [^.;]*\b(?:chemicals?|glue|paint|gas\w*|aerosols?|markers?|fumes)\b", seen):
        return R, "a young one and a drug"
    if _YOUNG.search(seen) and _TOBACCO_OR_DRINK.search(seen) and leaf in DRUGS + (26,) and re.search(r"alcohol|beer|wine|liquor|cigar|smok(?:es|ing|ed)|tobacco|drunk|intoxicat|vodka|whisk|champagne|cocktail|drink|vap|pipe|bar\b" + ("|smoke" if leaf in DRUGS else ""), seen):
        return PG13, "a young one drinking or smoking"
    if leaf in (10, 12) and _YOUNG.search(seen) and re.search(r"\b(?:flasks?|kegs?|cans?|cups?|shots?|goblets?|six-?packs?)\b", seen) and not re.search(r"\bcan (?:be|hear|see)\b", seen):
        return PG13, "a young one drinking or smoking"
    if leaf in DRUGS and _YOUNG.search(seen) and re.search(r"\b(?:pills?|prescription|medications?|vapo\w+)\b", seen):
        return PG13, "a young one and pills"
    return None


# ---- the sentence, and the whole entry ------------------------------------------------------------------------

# Only heard, or left to be guessed: nothing graphic is seen, whatever the heading says.
_NOT_SEEN = _rx(r"heard|hears?|sounds? of|noises?|off-?screen|off-?camera|out of (?:view|sight|frame)|implied|implying|implies|(?:is|are) not (?:shown|seen|visible)|silhouettes?|shadows?")
_THREAT_OF_DETAIL = _rx(r"in (?:\w+ )?details?|graphic(?:ally)?|abort\w*|suicid\w*|(?:kill|hang|shoot|drown|cut)\w* (?:him|her|them)sel\w+|rap(?:e|ed|es|ing|ist)|molest\w*|sex\w*|genital\w*|condoms?|penis\w*|vagina\w*|castrat\w*|incest\w*|prostitut\w*|orgasm\w*|sperm|reproductive fluids?")
_FAKE = _rx(r"fake|pretend\w*|costumes?|ketchup|make-?up|movie set|on stage|stage play|prop|props|plastic(?! (?:bags?|wrap\w*|sheet\w*|tight\w*|over|film|surg\w*))|rubber|imaginary|joke|jokingly|playful\w*|video games?|board game|play ?fight\w*|pillow fights?|with (?:a )?pillows?|snowballs?|food fight|water balloons?|toy (?:guns?|swords?|weapons?)")


_SMALL_ONE = re.compile(r"(?<!teenage )\b(?:boys?|girls?|child(?:ren)?|kids?|toddlers?|bab(?:y|ies)|infants?)\b(?! (?:animal|creature))")
_IN_DANGER = _rx(r"cliffs?|ledges?|roof\w*|buildings?|bridges?|balcon\w*|great height|skyscrapers?|towers?|under ?water|drown\w*|struggl\w* in|gasp\w*|hang\w* from")


_HAND_OR_SO = r"(?:fingers?|hands?|arms?|legs?|foot|feet|ears?|nose|eyes?|limbs?|toes?|jaw|teeth)"
# The heading is graphic, somebody is hurt, and these two stand together: more than a PG-13 film shows.
_WITH_BLOOD = _rx(r"impal\w*|skewer\w*|protrud\w*|sticking out|embedded|lodged|pierc\w*|mangled|(?:bullet|gunshot|stab|shotgun|head) (?:\w+ )?(?:wounds?|holes?)|wounds? (?:on|in|to) (?:his|her|the|a \w+'s|another \w+'s) (?:\w+ )?(?:head|neck|throat|forehead)|(?:several|many|multiple|piles? of|rows? of|full of|numerous|dozens of|hundreds of) (?:\w+ ){0,2}?(?:dead|bodies|corpses)|missing (?:\w+ ){0,3}?%s|%s (?:is |are )?missing|(?:cut|slash|slic|stab)\w* (?:[\w']+ ){0,4}?(?:face|neck|head|eyes?)|%s (?:[\w']+ ){0,2}?(?:out of|from|in|into) (?:[\w']+ ){0,3}?(?:back|chest|head|neck|stomach|side|shoulder|leg|arm|torso|abdomen|body)" % (_HAND_OR_SO, _HAND_OR_SO, _BLADE))
_CARED_FOR = _rx(r"stitch(?:es|ing)|(?:being|freshly) stitched|sew\w*|sutur\w*|clean\w*|clos(?:es|ed|ing)|bandag\w*|tweezers|treat\w*|tend\w*|dress(?:es|ed|ing)|wrap\w*|wash\w*|wip(?:es|ed|ing)|photos?|pictures?|healed|healing|heals")
_RUNNING = re.compile(r"\b%s (?:[\w']+ ){0,4}?(?:runs|running|ran|drips|dripping|trickl\w*|streams?|streaming) down (?:[\w']+ ){0,4}?(?:%s|chest|back|stomach|side|body|arms?|legs?)\b|\bbleed\w* from (?:[\w']+ ){0,3}?(?:%s|eyes?|ears?|head|neck|chest|stomach)\b" % (_BLOOD_WORD, _HEAD, "wounds?"))
_HIT_BY_A_SHELL = re.compile(r"\bsteps? on (?:an? |the )?(?:land ?)?mines?\b|\b%s\b[^.;]*\b(?:hit|struck|engulfed|caught|torn|consumed)\b[^.;]*\b(?:shells?|bombs?|explosi\w+|blasts?|grenades?|missiles?|mines?)\b|\b(?:explosions?|blasts?|bombs?|grenades?|shells?) (?:\w+ )?(?:hits?|strikes?|engulfs?|tears?|rips?|kills?) %s(?:%s|him|her|them)\b" % (_FOLK, _WHOM, _FOLK))
_DEEP = re.compile(r"\b(?:injur\w+|wounds?|cuts?) (?:in|into) (?:[\w']+ ){0,3}?(?:stomach|chest|abdomen|neck|head|side|back|throat)\b|\b%s (?:[\w']+ ){0,3}?(?:around|under|beneath|behind|next to|near) (?:[\w']+ ){0,2}?(?:heads?|bod(?:y|ies))\b" % _BLOOD_WORD)
_INTO_THE_TRUNK = _rx(r"(?:slic|slash|cut|carv|hack|chop)\w* (?:[\w']+ ){0,4}?(?:in|across|on|into) (?:[\w']+ ){0,3}?(?:stomach|chest|abdomen|belly|back|side|torso|neck|throat|head)|smash\w* (?:[\w']+ ){0,3}?(?:heads?|skulls?|face)|(?:throw|threw|swing|hurl)\w* (?:[\w']+ ){0,3}?%s (?:at|into) (?:[\w']+ ){0,4}?(?:neck|head|face|chest|throat|back)" % _BLADE)
_DONE_TO_HIM = ("cut with a blade", "a blow", "somebody burning", "crushed or trampled", "killed", "whipped", "a bone or a neck broken", "something in the body", "hurt in an eye", "hanged", "suicide",
                "choked or drowning", "a crash", "an explosion", "tied up or held", "pushed or thrown", "a fall", "a fall from high up")
_ACT_BESIDE = _rx(r"punch\w*|kick\w*|hit|hits|hitting|struck|strikes?|bites?|biting|bitten|slam\w*|smash\w*|crush\w*|strangl\w*|chok\w*|stomp\w*|beat|beats|beaten|beating|whip\w*|cuts? into|pinned to|nailed to|stabb?\w*(?! wounds?)|tortur\w*")
# What may stay under a graphic heading, done to or seen of a person, where no blood is told beside it.
_HARMLESS = ("a little blood", "a blow", "pushed or thrown", "shots, nobody hit", "a crash", "a fire", "a small burn", "tied up or held", "hurt, no blood", "bones", "a fall", "a fall from high up",
             "choked or drowning", "a needle", "a medicine", "drink", "drunk", "smoking", "sick", "disgusting", "a toilet", "wind and spit", "born", "the body's own business", "cut with a blade",
             "a bone or a neck broken", "an operation", "a picture of the inside of a body", "a private part", "sniffed for the smell", "drugged by somebody", "talked about", "talked about in detail")
_TRUNK = _rx(r"stomachs?|chests?|abdomens?|bell(?:y|ies)|backs?|sides?|torsos?|necks?|throats?|heads?|faces?|skulls?|foreheads?|mouths?|breasts?|bod(?:y|ies)|hearts?|brains?|eyes?")
_ORGAN = _rx(r"(?:pull|remov|tak|cut|extract|hold|examin|touch|lift|operat|see|shown|visible)\w* (?:[\w']+ ){0,4}?(?:appendix|gall ?bladder|tumou?rs?|kidneys?|livers?|lungs?|spleens?|bowels?|intestines?|brains?|spines?|organs?)(?! (?:scan|cancer|damage|monitor|model|transplant))|(?:appendix|gall ?bladder|tumou?r|kidney|liver|lung|spleen|brain) (?:is |are )?(?:\w+ )?(?:removed|pulled|taken|cut|shown|seen|visible|out)")
_LEFT_IN_HIM = re.compile(r"\b(?:has|have|with|there (?:is|are)) (?:[\w']+ ){0,4}?%s (?:in (?:him|her|them|it)|stuck|sticking|still in)\b|\bbloody %s (?:\w+ )?(?:in|into|through)\b" % (_BLADE, _BLADE))
_PART_OF_AN_OPERATION = _rx(r"brain|hearts?|chest|stomach|abdomen|skull|spine|c-?section|caesarean|cesarean|cut open|lungs?|bloody (?:\w+ )?(?:procedure|operation|surgery)")
# "He grabs a bloody rag.", "He bleeds from a cut on his own hand."
_BY_ITSELF = _rx(r"(?:grab|pull|throw|hold|carr|drop|lift|pick|catch|squeez)\w* (?:up |out )?(?:an? |the |his |her |some |several )?(?:own )?(?:\w+ )?(?:rags?|towels?|cloth\w*|shirts?|bags?|gloves?|tissues?|gauze|vials?|samples?|kni(?:fe|ves)|weapons?|nose|hands?)")
_AGAIN = _rx(r"repeatedly|(?:several|multiple|many|numerous|three|four|five) times|over and over")
_IN_THE_NECK = _rx(r"(?:punctur|pierc|impal|penetrat|stab|protrud|embed|stick|stuck|lodg|spear|driv|jab)\w* [^,;]*\b(?:throat|neck|head|face|eyes?|skull|forehead|mouth|heart)")
_NOT_ASKED = {l: ("a blow", "pushed or thrown", "shots, nobody hit", "an explosion", "a crash", "a fire", "tied up or held", "hurt, no blood", "bones", "a fall", "a fall from high up", "choked or drowning", "disgusting", "a private part") for l in DRUGS}
_NOT_ASKED.update({l: ("a private part",) for l in VIOLENT + MEDICAL})
_LITTLE_AFTER_ALL = _rx(r"(?:teeth|gums|lips?|tooth) (?:is |are )?(?:covered|coated|stained)|(?:soaks?|soaking|seeps?|seeping) (?:through|into) (?:an? |the |his |her )?(?:\w+ )?(?:bandage\w*|gauze|dressing|shirt|cloth)|newborn[^,;]*covered|(?:baby|infant) (?:is |that is |who is )?covered|birth[^,;]*covered")
_ON_A_SCREEN = _rx(r"ultrasounds?|sonograms?|x-?rays?|scans?|diagrams?|monitor|medical (?:models?|drawings?|illustrations?|charts?)")
_SMALL_BURN = _rx(r"burn\w* (?:his|her|their) (?:own )?(?:\w+ )?(?:hands?|fingers?|tongue|mouth|lips?|thumb)(?: (?:on|with|while|when|by)\b|(?=\W*$))")
_BARE = _rx(r"breasts?(?! ?-?(?:feed\w*|fed|pump\w*|milk|cancer|exam\w*|implants?|surger\w*))|nipples?")


# A grown-up does it to somebody young, in this order; "a teenage girl kicks a man" is the other way round.
_TO_A_YOUNG_ONE = re.compile(r"(?<!teenage )\b(?:m[ae]n|wom[ae]n|adults?|fathers?|mothers?|teachers?|guards?|officers?|creatures?|monsters?|crowd|coach\w*|fists?)\b(?! (?:and|or) (?:an? )?(?:teen|boy|girl))[^.;]*?"
    r"\b(?:grab|shov|forc|throw|threw|push|drag|restrain|pin|yank|slam|tackl|seiz|shak|kidnap|abduct|hit|punch|kick|slap|smack|struck|strik|chok|trip|knock|twist|headbutt|elbow|knee|flip|lift|pull|attack|beat|fight)(?:s|es|ed|ing|ping|ting|bing|ging|ning)?\b"
    r"[^.;]*?\b(?:teen\w*|boys?|girls?|child(?:ren)?|kids?|toddlers?|adolescents?)\b(?! (?:animal|creature|robot))")
_CAUGHT_IN_IT = re.compile(
    r"\b(?:explo\w+|blast\w*|bomb\w*|blow(?:s|n)? up|blew up)\b[^.;]*\b(?:with (?:[\w']+ ){0,3}?(?:%s) (?:inside|in (?:it|them)|on board|aboard)|(?:engulf|kill|hit|catch|throw|burn|knock)\w* (?:[\w']+ ){0,2}?(?:%s|him|her|them))\b"
    r"|\b(?:%s)\b[^.;]*\b(?:engulfed|electrocut\w*)\b|\belectrocut\w*\b|\b(?:runs?|ran|running|drives?|driving|drove|plows?) (?:over|into|down|through) %s(?:%s)\b(?! (?:on foot|as))[^.;]*\b(?:vehicle|car|truck|van|bus|motorcycle|train)\b"
    r"|\b(?:vehicle|car|truck|van|bus|motorcycle|train)\b (?:\w+ )?(?:hits?|strikes?|struck|runs? (?:over|into|down)|plows? into) %s(?:%s)\b|\b(?:%s) (?:\w+ )?(?:is|are|gets?|being) (?:\w+ )?(?:hit|struck|run over|run down) by (?:an? |the )?(?:\w+ )?(?:vehicle|car|truck|van|bus|motorcycle|train)\b"
    % (_FOLK, _FOLK, _FOLK, _WHOM, _FOLK, _WHOM, _FOLK, _FOLK))
_OUT_OF_HIM = re.compile(r"\b(?:pull|yank|rip|tear|tak|remov|dig)\w* [^.;]*?\b(?:out of|from) (?:[\w']+ ){0,2}?(?:his|her|their|[\w]+'s) (?:\w+ )?(?:chest|stomach|back|neck|head|side|abdomen|torso|body|flesh)\b")


def _one(seen, told, leaf, folk_before, blood, else_="folk"):
    """PURE. (level, why) for one sentence."""
    drug = _drug(seen, told, leaf)
    if drug:
        return drug
    if not re.search(r"[a-z]{3}", seen):
        return (PG13, "talked about in detail") if _THREAT_OF_DETAIL.search(told) else (PG, "talked about")
    if leaf in MEDICAL and _BARE.search(seen) and not re.search(r"\b(?:covered|clothed|breast ?-?feed\w*|nurs\w*|animals?|cows?)\b", seen):
        return R, "bare"
    graphic = leaf in GRAPHIC and not _NOT_SEEN.search(seen)
    who = victim(seen, folk_before, else_)
    thing, folk = who == "thing", who == "folk"
    at, why = None, None
    shot = _SHOT.search(seen) and not _NO_BULLET.search(seen)
    if shot or _STABBED.search(seen):
        name = "shot" if shot else "stabbed"
        if not folk:
            at, why = (PG if thing or shot and not graphic else PG13), name + ", not a person"
        elif graphic or blood:
            at, why = R, name + (", and blood" if blood else ", under a graphic heading")
        else:
            at, why = PG13, name
    for name, of_folk, of_beast, rx in KINDS:
        if name in _NOT_ASKED.get(leaf, ()):
            continue
        level = (of_folk if folk else of_beast)[1 if graphic else 0]
        if at is not None and level <= at or not rx.search(seen):
            continue
        if thing and level > PG and not _BLOOD.search(seen):
            level = PG
        if at is None or level > at:
            at, why = level, name
    if why == "a lot of blood" and leaf in VIOLENT + MEDICAL and _LITTLE_AFTER_ALL.search(seen):
        at, why = PG13, "a little blood"
    if leaf in MEDICAL and folk and at != R and re.search(r"\bopen surger|\btissues? from\b|\bblood and tissue\b|\b(?:cut|saw)\w* (?:[\w']+ ){0,4}?(?:arm|leg|foot|hand|limb)\b[^.;]*\bsaw\b|\bthrough (?:his|her) (?:\w+ )?(?:shoulder|arm|leg|hand|side)\b", seen) and "needle" not in seen:
        at, why = R, "the inside of a body"
    if why == "the inside of a body" and _ON_A_SCREEN.search(seen):
        at, why = PG13 if _BLOOD.search(seen) else PG, "a picture of the inside of a body"
    if why == "somebody burning" and not (_folk.search(seen) or _beast.search(seen) or _OF_HIM.search(seen) or folk_before):
        at, why = PG13 if graphic else PG, "a fire"
    if why == "somebody burning" and _SMALL_BURN.search(seen):
        at, why = PG13 if graphic else PG, "a small burn"
    if why in ("something in the body", "hurt in an eye") and "acupunct" in seen:
        return PG, "a needle"
    if folk and graphic and at is not None and at < R:
        if _IN_THE_NECK.search(seen) or why in ("cut with a blade", "shot with arrows") and (_AGAIN.search(seen) or _IN_THE_HEAD.search(seen)) or re.search(r"\barrows?\b", seen) and _IN_THE_HEAD.search(seen) or why == "something in the body" and _IN_THE_HEAD.search(seen):
            at, why = R, "something in the head"
        elif _RUNNING.search(seen) or not _CARED_FOR.search(seen) and (_BLOOD.search(seen) and re.search(r"\bwound(?:s|ed)?\b", seen) or _DEEP.search(seen)):
            at, why = R, "a bloody wound"
        elif why in ("cut with a blade", "an operation") and _TRUNK.search(seen) and not re.search(r"\bstitch\w*|\bsew\w*|\bcheeks?\b", seen) or _ORGAN.search(seen) or _LEFT_IN_HIM.search(seen):
            at, why = R, "cut into the body"
        elif why in ("an operation", "a needle", "a little blood", "cut with a blade", "born", "seen of a birth") and re.search(r"\bprocedure|\boperat|\bsurg|\bc-?section|\bcaesarean|\bcesarean", seen) and _PART_OF_AN_OPERATION.search(seen) \
                or re.search(r"\bbloody (?:human )?(?:skin|flesh)\b|\bcut\w* [^.;]*\bopen\b", seen):
            at, why = R, "the inside of a body"
        elif why in ("eaten by a beast", "shot with arrows") or _HIT_BY_A_SHELL.search(seen) or _INTO_THE_TRUNK.search(seen):
            at, why = R, why + ", under a graphic heading"
        elif why not in _HARMLESS and (why != "an explosion" or _folk.search(seen)) and not _CARED_FOR.search(seen) and leaf != 12:
            at, why = R, why + ", under a graphic heading"      # nobody can say how much of it is seen
        elif (blood or re.search(r"\bwound", seen)) and (why in _DONE_TO_HIM or _ACT_BESIDE.search(seen)) and not _CARED_FOR.search(seen) and not _BY_ITSELF.search(seen):
            at, why = R, why + ", and blood"
        elif blood and _WITH_BLOOD.search(seen):
            at, why = R, why + ", and blood"
        elif re.search(r"\b(?:beat|bludgeon|club|kick|hack|chop)\w* [^,;]*\bto death", seen):
            at, why = R, "beaten to death"
        elif leaf == 16:
            at, why = R, why + ", filed as gore"
    if at is None:
        if re.search(r"[a-z]{3}", told):
            return (PG13, "talked about in detail") if _THREAT_OF_DETAIL.search(told) else (PG, "talked about")
        return min(_ELSE.get(leaf, R), PG if thing else PG13 if not folk or _NOT_SEEN.search(seen) else R), "nothing named"
    if folk and at == PG and why in ("choked or drowning", "an explosion", "a crash", "a blow", "pushed or thrown", "tied up or held", "a fire", "hurt, no blood"):
        if _CAUGHT_IN_IT.search(seen):
            at, why = PG13, "somebody caught in it"
        elif why in ("a blow", "pushed or thrown", "tied up or held", "choked or drowning") and _TO_A_YOUNG_ONE.search(seen) and not _FAKE.search(seen):
            at, why = PG13, "a grown-up and a young one"
        elif re.search(r"\bchok\w* [^.;]*\bwith (?:an? |the |his |her )?(?:\w+ )?(?:rope|cord|wire|belt|chain|strap|cable|scarf|tie|garrote)\b", seen):
            at, why = PG13, "strangled"
        elif _OUT_OF_HIM.search(seen):
            at, why = PG13, "something out of a body"
    if why == "born" and at == PG and re.search(r"\bbirth\w* (?:\w+ )?(?:can be|is|are) (?:\w+ )?(?:seen|shown|visible|watched)", seen):
        at = PG13
    if at == G and (why == "drink" and re.search(r"\bdrink\w* [^.;]*\bbottles? of (?:alcohol|liquor|vodka|whisk\w+|rum|gin|tequila|bourbon|scotch)", seen) or why == "wind and spit" and re.search(r"\bspits? (?:\w+ )?up\b", seen)
                    or why == "a fall" and re.search(r"\bpummel\w*|\bpelt\w*|\bthrough\b", seen)):
        at = PG
    if why == "a needle" and leaf in VIOLENT[1:] and re.search(r"\b(?:inject|needle|syringe)", seen):
        at = PG13                             # done to him, not for him
    if why in ("a fall from high up", "choked or drowning", "pushed or thrown", "tied up or held") and at == PG and _SMALL_ONE.search(seen) and _IN_DANGER.search(seen):
        at, why = PG13, "a child in danger"
    if _FAKE.search(seen) and at in (PG13, R) and not (at == R and why in ("a part cut off", "the inside of a body") and re.search(r"\bvideo games?\b|\bdrawings?\b|\bcartoon", seen)):
        at, why = at - 1, why + ", not real"
    if at == G and why == "a fall" and re.search(r"\b(?:hard|heav\w+|great|long|unconscious|hurt\w*|pain\w*|scream\w*|off|from|over|top|heads?|face|back|caus\w*|making|makes|unseen|down|(?:in|on)to|on (?:\w+ ){0,3}?(?:people|m[ae]n|wom[ae]n|boys?|girls?|him|her|them))\b", seen):
        at = PG
    return at, why


# NEVER MILDER THAN THIS (2026-12-30). A person, and one act that a milder word of the same sentence must not hide: "hits a
# woman with a car" is no blow. (name, level, level under a graphic heading, words, words it is not).
_P = r"(?:m[ae]n|wom[ae]n|boys?|girls?|person|people|child(?:ren)?|teenagers?|guards?|him|her|them)"
_A = r"(?:an? |the |another |several |two |three |some |his |her |their )?(?:[\w-]+ )?"
_WHEELS = r"(?:cars?|trucks?|vans?|vehicles?|suvs?|bus(?:es)?|trains?|motorcycles?|motorbikes?|jeeps?|tanks?|tractors?|boats?)"
_YOUNG_P = r"(?:boys?|girls?|child(?:ren)?|teenagers?|bab(?:y|ies)|infants?|toddlers?)"
AT_LEAST = (
    ("a young one and a drug", R, R, r"\b%s\b[^.;]*\binject\w* (?:himself|herself|themselves)\b[^.;]*\bdrugs?\b|\bunconscious %s%s\b[^.;]*\bsyringes?\b|\b%s\b[^.;]*\bunconscious\b[^.;]*\bsyringes?\b" % (_YOUNG_P, "(?:teenage )?", _YOUNG_P, _YOUNG_P),
     r"narcan|naloxone|insulin|inject\w* an"),
    ("a drug given", PG13, PG13, r"\binject\w*[^.;]*\b(?:drugs?|sedatives?|poison\w*|unknown|experimental|paralyz\w*)\b", r"narcan|naloxone|insulin"),
    ("foam at the mouth", PG13, PG13, r"\bfoam\w*\b[^.;]*\b(?:mouth|lips?)\b", r"alcohol|beer|coffee|latte|tooth\w*"),
    ("the inside of a body", R, R, r"\bopen (?:[\w-]+ )?(?:incision|chest|abdomen|torso|stomach|skull|cavity)\b|\b(?:chest|abdomen|torso|stomach|skull|head) (?:is |are |has been |was )?(?:\w+ )?(?:shot |cut |sliced |ripped |torn |split )?open(?:ed)?\b"
                                   r"|\b(?:slash|slic|cut|rip|split|tear|shoot)\w* [^.;]*\b(?:chest|abdomen|torso|stomach|skull|belly) open\b|\bpiece of [^.;]*\bskull\b", r"shirts?|jackets?|eyes open"),
    ("sawn or drilled into", R, R, r"\b(?:drill|bor|saw)(?:s|es|ed|ing)? (?:a hole )?(?:into|through|in|on)\b[^.;]*\b(?:skulls?|heads?|kneecaps?|knees?|legs?|arms?|hands?|feet|foot|eyes?|faces?|fingers?|chest|back)\b"
                                   r"|\b(?:power |electric )?(?:drill|saw) (?:on|to|into|through)\b[^.;]*\b(?:skulls?|heads?|knees?|legs?|arms?|hands?|feet|foot|eyes?|faces?|fingers?)\b", r"tooth|teeth|dentist|saw (?:an?|the|his|her|him|them)\b[^.;]*\bin"),
    ("hit with a hammer", PG13, R, r"\b(?:hit|strik|struck|beat|pound|smash|bang|slam|swing|swung|throw|threw|bludgeon|break|broke|crush|attack|tortur)\w*\b[^.;]*\b(?:hammers?|mallets?|sledge-?hammers?)\b", r"war hammer throw|toy|inflatable|hammers? (?:a |the )?(?:nails?|boards?|wood)|holds? (?:a |the )?hammer\W*$"),
    ("the inside of a body", R, R, r"\b(?:hold|carr|lift|pick|squeez|throw|eat|bit|tak|pull|remov|grab|drop)\w* [^.;]*?\b(?:m[ae]n's|wom[ae]n's|person's|human|boy's|girl's|people's|men's) (?:\w+ )?(?:brains?|hearts?|livers?|eyeballs?|intestines?|organs?|entrails|guts)\b(?! (?:scan|monitor|rate|beat|attack|surg\w*|stops?|medic\w*|condition))",
     r"model|picture|drawing|x-?ray|jar"),
    ("a child shot", R, R, r"(?<!teenage )\b%s\b[^.;]*\b(?:is|are|was|were|gets?|being) (?:\w+ )?(?:shot|stabbed)\b(?! at)|\b(?:shoots?|stabs?) (?:and kills? )?%s(?<!teenage )(?:boys?|girls?|child(?:ren)?|bab(?:y|ies)|infants?|toddlers?)\b"
     % (_YOUNG_P.replace("teenagers?|", ""), "(?:an? |the |another |his |her )?(?:young |little |small )?"), r"photos?|dart|water|toy|paintball|bb"),
    ("bones heard to break", PG13, R, r"\b(?:crunch|crack|snapp?)(?:s|es|ing|ed)?\b[^.;]*\b(?:heard|hears?|audible)\b|\b(?:heard|hears?|sounds? of)\b[^.;]*\b(?:crunch|crack|snapp?)(?:s|es|ing|ed)?\b", r"whips?|gun\w*|ice|glass|wood|thunder|knuckles?|eggs?|jokes?"),
    ("drowned", PG13, PG13, r"\bdrown(?:s|ed|ing)?\b", r""),
    ("somebody caught in it", PG13, R, r"\b(?:hit|hits|hitting|strikes?|struck|runs?|ran|knocks?|mows?|rams?) (?:down |over |into )?%s%s\b(?: (?:down|over|on an? \w+))? (?:with|using) %s%s\b" % (_A, _P, _A, _WHEELS)
                                       + r"|\b(?:(?:driv\w+|drove|rams?)|(?<=[a-z] )%s (?:crash\w*|plow\w*|speeds?|backs?|driv\w+|goes)) [^.;,]*?\b(?:into|over|through) %s%s\b" % (_WHEELS, _A, _P), r""),
    ("hanged", PG13, R, r"\b(?:hang|hangs|hanging|hung|hanged)\b[^.;]*\b(?:necks?|noose)\b|\bnecks?\b and (?:is |are )?(?:hung\b|hangs? (?:him|her|them)\b)", r"neck(?:lace|tie)|(?:camera|medal|sign|cross|chain|pendant|key|towel|scarf|whistle|badge|stethoscope)s? [^.;]*\bhang\w*|(?:from|on) (?:his|her|the \w+'s) neck"),
    ("a child burned", R, R, r"\b%s\b (?:is |are |was |being )?(?:shown |seen )?(?:being )?(?:on fire|in flames|burn(?:ed|t|ing) alive|burn(?:ed|t|s) to death|engulfed in (?:fire|flames))|\b(?:set|sets|setting|light|lights) %s%s\b(?: \w+)? on fire|\bon fire including %s%s\b" % (_YOUNG_P, _A, _YOUNG_P, _A, _YOUNG_P), r""),
    ("burned alive", R, R, r"\bburn\w* (?:\w+ )?(?:alive|to death)\b", r""),
    ("held down", PG13, PG13, r"\bm[ae]n (?:[^.;]* )?straddl\w* %s(?:wom[ae]n|girls?|her)\b" % _A, r""),
    ("somebody burning", PG13, PG13, r"\b%s (?:is|are|gets?) (?:\w+ )?burned\b" % _P, r"sun"),
    ("bloody dead", PG, R, r"\bblood(?:y|ied) (?:dead )?bod(?:y|ies)\b", r"cuts? on|drawing"),
)
AT_LEAST = tuple((n, a, b, re.compile(rx), re.compile(r"\b(?:%s)" % no) if no else None) for n, a, b, rx, no in AT_LEAST)


def _at_least(got, seen, leaf, folk):
    """PURE. `got`, or more where a person goes through one of AT_LEAST."""
    graphic = leaf in GRAPHIC and leaf != 12
    for name, mild, strong, rx, no in AT_LEAST:
        level = strong if graphic else mild
        if level <= got[0] or not (folk or name in ("a drug given", "foam at the mouth")) or not rx.search(seen) or no and no.search(seen):
            continue
        got = (max(level - 1, got[0]), name + ", not real") if _FAKE.search(seen) else (level, name)
    return got


def judge(pairs, leaf):
    """PURE. (level, why) of a whole entry: as strong as its strongest sentence, and blood told in one sentence is the
    blood of the shot told in another. None for a leaf that is none of these headings' (SEEN)."""
    if leaf not in SEEN or not pairs:
        return None
    blood = any(_BLOOD.search(seen) for seen, _ in pairs)
    whole = " ".join(seen for seen, _ in pairs)
    else_ = "folk" if _folk.search(whole) or not _not_flesh.search(whole) else "beast" if _beast.search(whole) else "thing"
    best, folk = None, False
    for seen, told in pairs:
        got = _one(seen, told, leaf, folk, blood, else_)
        if got[1] == "nothing named" and len(pairs) > 1:
            # "Her eyes are open.": another sentence says what it is about.
            got = (PG, got[1])
        got = _at_least(got, seen, leaf, victim(seen, folk, else_) == "folk")
        folk = folk or bool(_folk.search(seen))
        if best is None or got[0] > best[0]:
            best = got
    return best
