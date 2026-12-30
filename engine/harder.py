#!/usr/bin/python3
"""What Trust never leaves in, beyond the floor (levels.floor): cruelty, blood, needles and a child that is hurt, in the words the floor misses.

Decided 2026-12-30: THE FLOOR IS THE FLOOR OF EVERY SWITCH, and it stays as it is, to the letter. A film without Trust comes out
as it did. Where Trust decides (judge.floor, asked by plan.hard, for violence, gore, drugs and what is medical) the stricter of the two holds: what
either of them names is filtered at every level, whatever a judge or a reading of the film says of it. This only ever adds.

A scene by its heading of nudity, a kiss or sex is not asked here: those go by the floor alone, in every position.

Everything here is PURE: the same sentence, the same answer."""
import re

import levels
from levels import ASSAULT, CHILD, DRUGS, FLOOR, GORE, TORTURE, YOUNG

_CHILD, _SMALL, _A, _LISTED = levels._CHILD, levels._SMALL, levels._A, levels._LISTED

# ---- a body that is opened, eaten or bleeds ----
_GORE = re.compile(
    r"\b(?:cuts? (?:\w+ ){0,3}?(?:in half|in two|into (?:\w+ )?pieces|to pieces|apart)|(?:kicks?|punch\w*|twists?|pull\w*|knock\w*|rips?|pops?) off (?:a |an |the |his |her |another )?(?:[\w']+ ){0,2}?(?:head|arm|leg|hand|limb)"
    r"|(?:organs?|kidneys?|livers?|hearts?|lungs?)\b[^.;]*\b(?:remov\w*|transplant\w*|harvest\w*|taken out|exposed)|(?:remov\w*|transplant|harvest\w*|tak\w* out)\b[^.;]*\b(?:organs?|kidneys?|livers?|hearts?|lungs?)\b"
    r"|(?:opens?|opening|cuts? open|cutting open) (?:up )?(?:a |an |the |another )?(?:[\w']+ ){0,2}?(?:body|corpse|chest|stomach|skull)|(?:stomach|chest|body|abdomen|head) (?:is |being |cut )?(?:open(?!s)|opened)\b"
    r"|(?:hand|hands|arm|fingers?|objects?) (?:into|inside|out of|from) (?:a |an |the )?(?:dead|man's body|woman's body|corpse|open)[\w' ]*|bursts? (?:out of|through|from) (?:a |his |her |the |another )?(?:[\w']+ )?(?:chest|stomach|body|head|skin)"
    r"|(?:eats?|eating|devour\w*|chew\w* on|gnaw\w*|feast\w*) (?:on )?(?:a |an |the |his |her |another |several |some )?(?:dead (?:m[ae]n|wom[ae]n|person|people|boy|girl|creature)|(?:dead |human |\w+'s )?(?:body|bodies|corpses?|flesh))"
    r"|hooks?\b[^.;]*\b(?:arms?|face|skin|flesh|back|cheeks?|mouth|body)|(?:knife|blade|nail|screwdriver|sword) (?:off )?in (?:a |his |her |another )?(?:\w+'s )?(?:head|skull|eye|face)|twist\w* (?:a |the )?(?:knife|blade|sword)"
    r"|(?:stab\w*|shoot\w*|cut\w*|kick\w*)\b[^.;]*\bpregnant|(?:face|heads?|hand|brain|eyes?|finger) (?:\w+ ){0,5}(?:in a|in the) jars?|chest cavity|abdominal cavity"
    r"|(?:drip|pour|drop|press|burn)\w*\b[^.;]*\b(?:hot metal|molten|soldering iron|branding iron|blow ?torch)|(?:hot metal|molten metal|soldering iron|blow ?torch)\b[^.;]*\b(?:drip\w*|burn\w*|pour\w*|leg|arm|face|skin|hand|chest)"
    r"|(?:pieces?|chunks?|bits|parts?|scraps?) of (?:\w+ )?(?:flesh|bod(?:y|ies)|skin|people|men|human\w*)|(?:dead \w+'s?|corpses?'?|human|men's|body) limbs|limbs (?:is |are )?(?:\w+ )?(?:shown|seen|scattered|strewn|lie|lying|visible|on)"
    r"|(?:blood\w*|dead|corpses?|lifeless)\b[^.;]*\bholes?\b|holes? (?:is |are )?(?:\w+ )?(?:in|through) (?:\w+ |\w+'s ){1,3}(?:chests?|stomachs?|heads?|bod(?:y|ies)|necks?|torsos?|legs?|arms?|hands?|backs?|abdomens?|foreheads?|faces?"
    r"|cheeks?|throats?|skulls?|shoulders?|sides?)|(?:chok|gag|gargl|gurgl|drown|suffocat)\w* (?:\w+ )?(?:on|in|with) (?:his |her |their |its )?(?:own )?(?:\w+ )?blood|(?:heavily|profusely|badly|severely) (?:bleed\w*|bloodied)"
    r"|bleed\w* (?:\w+ )?(?:heavily|profusely|badly|severely|excessively|uncontroll\w+|out|a lot|to death)|blood\w*\b[^.;]*\b(?:dead(?! end)|corpses?|cadavers?|lifeless)|(?:dead(?! end)|corpses?|cadavers?|lifeless)\b[^.;]*\bblood\w*"
    r"|blood\w* (?:bod(?:y|ies)|limbs?|remains|bones?|organs?)|blood and (?:a )?(?:\w+ )?(?:tooth|teeth|hair|skin|bones?)|(?:tooth|teeth|finger|ear|toe)\b[^.;]*\bblood\w* (?:in|on) (?:the|a) (?:floor|drain|sink)"
    r"|lick\w*\b[^.;]*\bblood\b|blood wounds?|clouds? of blood|blood (?:clouds?|fills?|erupts?|sprinkles?|rains?|floods?))\b")
# Blood that runs, drips or pours, but for a nose, a mouth or a lip.
_RUNS = re.compile(r"\bblood\b[^.;]*\b(?:run|runs|running|drip\w*|flow\w*|stream\w*|pour\w*|ooz\w*|seep\w*|leak\w*|trickl\w*|coming|comes)\b|\b(?:drip\w*|flow\w*|stream\w*|pour\w*|ooz\w*|seep\w*|leak\w*)\b[^.;]*\bblood\b")
_RUNS_LITTLE = re.compile(r"\b(?:nose|nostrils?|mouth|lips?|fingers?|finger ?tips?)\b")
# Filed as medical, and gore all the same: inside a head, an open chest, a child that is cut.
_OPERATED = re.compile(r"\b(?:operat\w*|surger\w*|surgical\w*|incisions?|cuts?|cutting|procedure)\b[^.;]*\b(?:brains?|heads?|skulls?|open)\b(?! (?:the |his |her |a )?(?:eyes|door|hair))|brain surger\w*|open.heart"
                       r"|(?:incisions?|cuts?|cutting|scalpel)\b[^.;]*\b(?:%s)\b" % levels._YOUNG)
# An alien's flesh, a tentacle, an insect.
_ODD_FLESH = re.compile(r"\b(?:tentacles?|insects?'?s?|alien\w*(?:'s)? (?:\w+ )?(?:flesh|fluids?|blood|goo|slime)|(?:flesh|fluids?|blood) .*\baliens?)\b")

# ---- somebody who cannot get away, a whip, fire ----
_HELD = r"(?:tied|restrain\w*|chained|bound|strapped|captives?|prisoners?|hostages?|handcuffed|gagged)"
_TOOL = (r"(?:pliers|blow ?torch\w*|drills?|scalpels?|bolt ?cutters|branding irons?|hot (?:irons?|pokers?|metal)|electrodes?|cattle prods?|meat hooks?|thumb ?screws?|iron maidens?|bone saws?|whips?|cat o'? ?nine tails"
         r"|syringes?|car battery|jumper cables|cigarette)")
_CRUEL = re.compile(
    r"\b(?:(?:whips|whipped|whipping|lash(?:es|ed|ing)|flogs|flogged|flogging) (?:a |an |the |another |several |two |some )?(?:restrained |tied |shirtless |bound )?(?:m[ae]n|wom[ae]n|boys?|girls?|teen\w*|person|people|slaves?|prisoners?"
    r"|him|her|them|\w+'s (?:back|legs?|arms?|face|chest|body))\b(?!'s (?:hat|hand))|whipped off|being (?:whipped|lashed|flogged)|(?:being|is|are) hung (?:up )?(?:from|by) (?:his|her|their) (?:wrists?|arms?|hands?|ankles?|feet)"
    r"|knife that is lodged|%s\b[^.;]*\b%s|%s\b[^.;]*\b%s|(?:devices?|tools?|instruments?|equipment)\b[^.;]*\btortur\w*|tortur\w*\b[^.;]*\b(?:devices?|tools?|instruments?|equipment)|thumb ?screws?|iron maidens?"
    r"|(?:^|(?<=\W))%s (?:[^.;]{0,60}?(?:\band |, )(?:then )?|(?:on|in|with) (?:an?|the|his|her) \w+ )(?:(?:is|are) )?(?:(?:seen|shown|caught|set) )?(?:catch(?:es)? on fire|on fire|ablaze)"
    r"|(?:engulf|swallow|cover|envelop)\w* (?:an?|the|two|three|several|many|some|him|her|them)? ?(?:\w+ )?(?:m[ae]n|wom[ae]n|people|person|boys?|girls?|child\w*|teen\w*|soldiers?|guards?|creatures?|him|her|them)? ?in (?:flames|fire)"
    r"|mouths? (?:is |are )?(?:full of|fill\w* with|filled with) (?:[\w']+ ){0,3}?blood)\b" % (_HELD, _TOOL, _TOOL, _HELD, levels._SOMEBODY))
_ASSAULT = re.compile(r"\b(?:(?:forc\w*|made|makes?) (?:\w+ ){0,3}?(?:to )?(?:undress|strip|disrobe|(?:remove|take off) (?:her|his|their))|(?:sexual|reproductive) fluids?)\b")

# ---- what goes into an arm, a nose or a mouth ----
_DRUGS = re.compile(
    r"\b(?:tak(?:es|ing|en)|consum\w*|tast(?:es|ing)|inhal\w*|inject\w*|swallow\w*|drink\w*|smok\w*|snort\w*|lick\w*|eat\w*|us(?:es|ing))\b[^.;]*\b(?:morphine|oxy(?:contin|codone)?|laudanum|fentanyl|vicodin|percocets?|stimulants|opioids?|opiates?"
    r"|cocaine|heroin|meth|ecstasy|mdma|molly|lsd|amphetamines?|quaaludes?|ketamine|mescaline|peyote|acid tabs?)\b(?! rain)|\b(?:cocaine|heroin|meth|white powder)\b[^.;]*\b(?:nose|nostrils?|mouth|gums|arm|vein)\b"
    r"|\b(?:nose|nostrils?)\b[^.;]*\b(?:cocaine|white powder)\b|\b(?:abus|crush|snort|inhal|inject)\w*\b[^.;]*\b(?:pills?|substances?|painkillers?|drugs?)\b|\bpours? (?:\w+ ){0,4}(?:pills|pain ?killers|pain killers|capsules)\b[^.;]*\bmouth\b")

# ---- somebody young ----
_CHILD_ABUSE = re.compile(r"(?<!teenage )\b%s (?:is|are|being|gets?) (?:\w+ )?(?:suffocated|smothered|burned|on fire|engulfed in (?:fire|flames)|set on fire|hanged|poisoned|neglected|starved)\b" % _CHILD)
_GIRL = re.compile(r"\bgirls?\b.*\b(?:(?:without|no) (?:a |her |their )?(?:shirts?|tops?)|shirtless|chests?|behinds?|backsides?|bottoms|abs|hips)\b|\b(?:chests?|behinds?|backsides?) of (?:a |the |several )?(?:\w+ )?girls?\b")
_GIRL_HIT = re.compile(r"\b(?:hits?|hitting|punch\w*|kick\w*|shoots?|shot|stab\w*|blows?|wound\w*|injur\w*|pain\w*|cough\w*|heart|cpr|compress\w*|burst\w*|falls?|fell|lands?|puts? .* on|holds? .* to|against|pound\w*|beam|blood\w*"
                       r"|surger\w*|arrows?|swords?|kni(?:fe|ves)|spears?|stands?|rides?)\b")
# What somebody young has on, pulled at or taken off.
_CLOTHES = re.compile(r"\b(?:pull|yank|tear|rip|tak|remov|lift)\w* (?:[\w']+ ){1,3}?(?:shirts?|tops?|blouses?|pants|trousers|shorts|skirts?|dress(?:es)?|clothes)\b(?! pockets?)|\bdown (?:[\w']+ ){1,3}?(?:shirts?|pants|trousers|dress|blouse)\b")
_FALLING = re.compile(r"\b(?:objects?|things?|buckets?|cranes?|balls?|devices?|branch(?:es)?|doors?|vehicles?|cars?|trucks?|bus|trees?|logs?|axes?|rocks?|snowballs?|pillows?|boxe?s?|waves?|water|wind|pipes?|swings?|drowning|falling)\W*$")
_GROWN = re.compile(levels._GROWN.pattern + r"|\bmonsters?\b")
# A grown one and a child, however the sentence puts it.
_CHILD_HURT = tuple(re.compile(x) for x in (
    r"%s[^.;]{0,60}?\b(?:under ?water|under(?:neath)? the water|choke ?hold|by (?:the|his|her) (?:throat|neck|ears?|hair)|(?:wrapped |tied )?(?:around|round) (?:his|her|their) (?:neck|throat)|(?:bites?|cuts?|stabs?) (?:his|her|their) \w+"
    r"|(?:gun|pistol|rifle|shotgun|knife|sword|weapon|blade) (?:at|to|against) (?:his|her|their) (?:head|face|neck|throat|chest|back)|(?:set )?on fire)\b" % _SMALL,
    r"\b(?:throws?|threw|shov(?:es?|ing)|push(?:es|ing)?|drops?|toss(?:es)?|knocks?) %s?%s(?:\w+ )?%s[^.;]{0,20}?\b(?:off|out(?: of)?|over|from|through) (?:of )?(?:an?|the) (?:\w+ )?(?:ledge|window|roof|cliff|building|bridge|balcony|height"
    r"|stair\w*|boat|train|car|vehicle)\b" % (_LISTED, _A, _SMALL),
    r"\b(?:slams?|slamming|smash\w*|throws?|throwing|hurls?|knocks?|bangs?) %s(?:\w+ )?%s (?:hard )?(?:in|into|against|onto|on|at) (?:an?|the|some) (?:\w+ )?(?:walls?|doors?|trees?|floor|ground|table|windows?|rocks?|cars?|desks?|glass|mirror"
    r"|pillar|fence)\b" % (_A, _SMALL),
    r"\b(?:grab|hold|squeez|clutch|seiz)\w*(?: and \w+)? %s(?:\w+ )?%s's? (?:neck|throat)\b" % (_A, _SMALL),
    r"\b(?:push|press|hold|point|aim|put)\w* (?:an?|the|his|her) (?:\w+ )?(?:gun|pistol|rifle|shotgun|knife|sword|weapon|blade) (?:at|to|against|on|toward|towards|in) %s(?:\w+ )?%s\b" % (_A, _SMALL),
    r"\b(?:hits?|slaps?|beats?|punch(?:es)?|kicks?|whips?|spanks?) and (?:throws?|drags?|kicks?|punch(?:es)?|slaps?|hits?|beats?|shoves?|push(?:es)?) %s(?:\w+ )?%s\b" % (_A, _SMALL)))
# A blade in a child is one, whether somebody meant it or not.
_CUTS_A_CHILD = re.compile(r"\b(?:m[ae]n|wom[ae]n|adults?|creatures?|people|person|soldiers?)\b[^.;]{0,40}?\b(?:cuts?|stabs?|slash(?:es)?|slices?) %s(?:\w+ )?%s(?:'s? (?:head|face|back|neck|stomach|arm|leg|hand|chest|body|throat|cheek|finger"
                           r"|foot|skin))?\b[^.;]{0,20}?\bwith (?:an?|the|his|her) (?:\w+ )?(?:knife|blade|axe?|sword|hammer|hatchet|razor|scalpel|machete|saw|scissors|glass)\b" % (_A, _SMALL))


def _a_child_is_hurt(seen):
    for rx in _CHILD_HURT:
        m = rx.search(seen)
        before = seen[:m.start()] if m else ""
        if m and _GROWN.search(before + " " + re.split(r"\b%s\b" % _CHILD, m.group(0))[0]) and not levels._YOUNG_ONE.search(before) and not _FALLING.search(before) and not levels._BY_MISTAKE.search(seen):
            return True
    return bool(_CHILD_ABUSE.search(seen) or _CUTS_A_CHILD.search(seen))


def floor(tag):
    """PURE. The kinds of levels.FLOOR a moment has by the words above, in FLOOR's order: () for none."""
    root, found = str(tag.get("root") or "") if isinstance(tag, dict) else "", set()
    said = levels.sentences(tag.get("description") if isinstance(tag, dict) else "")
    for seen in [levels.parts(s)[0] for s in said]:
        art = levels._ART.search(seen)
        if not art and (not levels._MACHINE.search(seen) and not _ODD_FLESH.search(seen) and _GORE.search(seen)
                        or _RUNS.search(seen) and not _RUNS_LITTLE.search(seen) or root.startswith("Medical") and _OPERATED.search(seen)):
            found.add(GORE)
        if _CRUEL.search(seen):
            found.add(TORTURE)
        if _ASSAULT.search(seen):
            found.add(ASSAULT)
        if _DRUGS.search(seen) and not levels._MEDICAL.search(seen) and not (levels._ANIMAL.search(seen) and not levels._PERSON.search(seen)):
            found.add(DRUGS)
        if _a_child_is_hurt(seen):
            found.add(CHILD)
        if levels._YOUNG_ONE.search(seen) and (_CLOTHES.search(seen) or _GIRL.search(seen) and not _GIRL_HIT.search(seen)):
            found.add(YOUNG)
    return tuple(k for k in FLOOR if k in found)
