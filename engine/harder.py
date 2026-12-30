#!/usr/bin/python3
"""What Trust never leaves in, beyond the floor (levels.floor): cruelty, blood, needles and a child that is hurt, in the words the floor misses.

Decided 2026-12-30: THE FLOOR IS THE FLOOR OF EVERY SWITCH, and it stays as it is, to the letter. A film without Trust comes out
as it did. Where Trust decides (judge.hard, asked by plan.hard, for violence, gore, drugs and what is medical) `on_trust` holds: what the floor or `floor`
here names is filtered at every level, whatever a judge or a reading of the film says of it, less what films rated PG-13 are full of (a bloody
nose, a wound that bleeds, somebody on fire): how bad that is, the judge says. Three kinds it adds: somebody young as the victim, something stuck
in a head or an eye, people who melt. `past_pg` names what no PG film shows (an execution, a whipping, somebody held under water, an axe used on a person).

A scene by its heading of nudity, a kiss or sex is not asked here: those go by the floor alone, in every position.

Everything here is PURE: the same sentence, the same answer."""
import re

import acts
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

# ---- what of the floor holds on Trust ----
# Decided 2026-12-30: films rated PG-13 are full of a bloody nose, a wound that bleeds and somebody on fire, so those are for the judge to say. What
# stays out whatever it says: a body that is opened, torn or cut up, blood that sprays, lies in pools or covers somebody, torture, and all the floor
# has on sex, on hard drugs and on anybody who may be under 18.
_JUDGED = re.compile(
    r"^(?:gash(?:es)?|autops\w+|decompos\w+|decay\w*|rotting|rotted|maggots?|charred|burn(?:ed|t) (?:corpse|body|bodies|flesh)|corpse is cut|impal\w+|flesh|(?:drink|vomit|lick)\w*\b[^.;]*\bblood\w*"
    r"|blood\w* (?:\w+ )?(?:splash\w*|flow\w*|shoots?|bursts?)|(?:covered|soaked|drenched|bathed|caked|smeared) (?:\w+ )?(?:in|with) (?:\w+ )?blood|blood-?(?:soaked|drenched|covered|splattered|spattered)"
    r"|blood\w*\b[^.;]*\b(?:dead|corpses?|cadavers?|lifeless)|(?:dead|corpses?|cadavers?|lifeless)\b[^.;]*\bblood\w*|blood\w* (?:bod(?:y|ies)|limbs?|remains|bones?|organs?)|blood and [^.;]*|blood wounds?|clouds? of blood"
    r"|blood (?:clouds?|fills?|erupts?|sprinkles?|rains?|floods?)|(?:tooth|teeth)\b[^.;]*)$")
_SOMEBODY = r"(?:m[ae]n|wom[ae]n|person|people|soldiers?|somebody|bod(?:y|ies)|corpses?|he|she|they|him|her)"
_ALL_OVER = re.compile(r"\b%s (?:(?:is|are|lies|lie|lying|sits|sitting|stands|standing|seen|shown|visible|completely|entirely|heavily|almost|who|that|can|be|on|the|ground|floor) )*(?:covered|soaked|drenched|bathed) (?:\w+ )?(?:in|with) (?:\w+ )?blood\b"
                       r"|\bblood-?(?:soaked|drenched|covered) (?:\w+ )?%s\b|\b%s(?:'s)? (?:\w+ ){0,3}?(?:in|by) (?:a |his |her |their )?(?:own |large |growing )?(?:pools?|puddles?)" % ((_SOMEBODY,) * 3))
_ORGANS = re.compile(r"\b(?:organs?|kidneys?|livers?|lungs?|brains?|intestin\w+|entrails|guts)\b")
_BEAST = re.compile(r"\b(?:animals?|creatures?|monsters?|aliens?|insects?|fish|sharks?|dinosaurs?|zombies?|robots?|cyborgs?)\b")
_HUMAN = re.compile(r"\b(?:m[ae]n|wom[ae]n|person|people|soldiers?|humans?|boys?|girls?|teen\w*|child\w*)\b")
_FIRE = re.compile(r"\b(?:on fire|ablaze|flames|in fire)\b")
_OPEN = re.compile(r"\b(?:open|gaping|gruesome|infected) (?:\w+ )?(?:wounds?|lacerations?|cuts?)\b")
_IN_PARTS = re.compile(r"\b(?:body parts|headless|brains?|mangled|flesh (?:flies|flying|wounds?)|blood (?:\w+ )?spray\w*|(?:lies?|lying|lays?) in (?:\w+ )?blood|(?:heads?|arms?|legs?|hands?) of (?:\w+ ){1,4}off"
                       r"|(?:part|piece)s? of (?:his |her |a |the )?(?:\w+ )?skull)\b(?! (?:scan|surgeon|tumor|damage|waves|activity|cancer))")
# What the floor has no word for: a stump, somebody eaten, an arm through a body.
_ALSO = re.compile(r"\b(?:(?:bloody|leg|arm|wrist|neck) stumps?|(?:portion|side|half) of (?:his |her |its |a |the )?(?:[\w']+ ){0,2}skull|half of (?:his|her|its) (?:face|head)|(?<!not )eats? (?:a |another |the )(?:man|woman|person)(?:'s (?:face|head|body|flesh|hand|arm|leg))?(?!'s| \w)"
                   r"|(?:arm|hand|fist|tentacle|claws?|horns?) through (?:a |the )?(?:his|her|(?:man|woman|person)'s) (?:chest|torso|stomach|body|back|head))\b")
# Somebody who is tied up and burns: that is torture, not an accident.
_TIED = re.compile(r"\b(?:tied|bound|chained|restrained|handcuffed|strapped|held down|at the stake|on a stake)\b")
_BURNS = re.compile(r"\b(?:on fire|ablaze|flames|burn(?:s|ed|t|ing)?)\b")
_BLOODY_MOUTH = re.compile(r"^mouths?\b")


def _opened(seen):
    """PURE. Is a body opened, torn or cut up in this sentence, or is there blood that sprays, pools or covers somebody?"""
    if _ALL_OVER.search(seen) or _OPEN.search(seen) or _IN_PARTS.search(seen) and _HUMAN.search(seen + " people" * ("body parts" in seen)):
        return True
    found = [m.group(0) for rx in (levels._GORE, _GORE) for m in rx.finditer(seen)]
    # An animal, a creature or a machine that bleeds, with no person in the sentence, is for the judge.
    return any(not _JUDGED.search(x) or _ORGANS.search(x) for x in found) and not (_BEAST.search(seen) and not _HUMAN.search(seen))


# ---- three kinds the weights let stay too often (2026-12-30) ----
# SOMEBODY YOUNG AS THE VICTIM is out at every level on Trust, under any heading of READ: shot, stabbed, hanged, burnt, killed or dead; strangled,
# choked, whipped, beaten or spanked by a grown-up; held under water; tied or strapped down, locked in, hanging by the wrists. Young people who
# scuffle, fall, hang from a ledge or do something to a grown-up are for the weights.
_BOY = r"(?:boys?|girls?|child(?:ren)?|kids?|teen(?:ager)?s?|toddlers?|bab(?:y|ies)|infants?|newborns?|minors?|adolescents?|students?)\b(?! (?:\w+ )?(?:animals?|creatures?|dolls?|monsters?|robots?|goats?|birds?|dinosaurs?)\b)"
_ADULT = r"(?:(?<!teenage )(?:m[ae]n|wom[ae]n|adults?|fathers?|mothers?|teachers?|guards?|officers?|soldiers?|persons?|people|creatures?|monsters?))\b"
_FOLK = r"(?:%s|%s)" % (_BOY, _ADULT)
_WHO = r"(?:(?:an?|the|his|her|their|two|three|four|several|some|many|multiple|another|other|one|both|numerous|a group of) )?(?:(?!(?:m[ae]n|wom[ae]n|and|or|with|in|at|to|for|from|by|of|on|as|while|gun|guns)\b)[\w-]+ ){0,2}?"
_THEM = r"(?:%s%s,? (?:and |or )?)*" % (_WHO, _FOLK)
_IS = r"(?:,? (?:who|that))?(?: (?:lying|sitting|standing|kneeling)(?: (?:on|in|at|by|against) (?:the |an? )?\w+)?)?(?: and %s%s)*(?: (?:is|are|was|were|gets?|being|been|has|have|can|be|seen|shown|visible|lies|lying|then|also|sits|sitting|as (?:they|he|she)|\w+ly))*" % (_WHO, _FOLK)
_LIMBS = r"(?:head|face|neck|throat|chest|stomach|back|arm|hand|leg|foot|shoulder|side|abdomen|finger|thigh|eye|body)s?\b"
_KILLS = r"(?:shoots|shooting|shot|stabs|stabbing|stabbed|hangs|hanged|burns|burning|burned|kills|killing|killed|murders|murdering|murdered|executes|executing|executed|impales|impaling|impaled)"
_BEATS = r"(?:(?:strangl|chok)(?:es|ing)|(?:whipp|beat|spank)ing|whips|beats|spanks|(?:begins|starts|continues|proceeds|tries|attempts) to (?:strangle|choke|whip|beat|spank))(?: up)?"
_BINDS = r"(?:ties|tying|binds|binding|chains|chaining|straps|strapping|shackles|shackling|cages|caging|gags|gagging|locks|locking)(?: up| down)?"
_SEAT = r"(?! (?:\w+ )?(?:in|into|to|onto) (?:[\w'-]+ ){0,3}?(?:seats?|harness|car|plane|ride|carrier|stroller|swing|parachute|chest|back|sled|saddle)\b)"
_YOUNG_KILLED = re.compile(r"\b%s %s%s%s(?!'s?(?! %s))|\b%s%s (?:shot|stabbed|hanged|burn(?:ed|t)|killed|murdered|executed|impaled|dead)\b(?! (?:at|his|her|their|an?|the|animal|bod(?:y|ies) of)\b)"
                           r"|\b(?:dead|lifeless|murdered|slain|deceased) (?:(?!m[ae]n|wom[ae]n|and)[\w-]+ )?%s|\b(?:bod(?:y|ies)|corpses?) of %s%s|\b%s(?:'s?)? (?:\w+ )?(?:corpses?|(?:dead|lifeless) bod(?:y|ies))\b|\b%s (?:dies|die|(?:is|are) dying)\b"
                           r"|\bdead bod(?:y|ies)\b[^.;]*\bincluding (?:that of |those of )?%s%s|\b(?:stabs|stabbing|stabbed) (?:[\w'-]+ ){1,4}?(?:in|into|through) %s%s"
                           % (_KILLS, _THEM, _WHO, _BOY, _LIMBS, _BOY, _IS, _BOY, _WHO, _BOY, _BOY, _BOY, _WHO, _BOY, _WHO, _BOY))
_BELT = r"(?:hits|hitting|strikes|striking|lashes|lashing)"
_WITH_BELT = r"(?: [\w']+){0,6}? with (?:an? |the |his |her )?(?:\w+ )?(?:belt|cane|paddle|whip|switch)\b"
_YOUNG_BEATEN = re.compile(r"\b%s %s%s%s|\b%s %s%s%s(?!'s)(?! (?:in|at|to) (?:an? |the )?(?:\w+ )?(?:race|game|match|contest|chess|cards|sports?)\b)" % (_BELT, _WHO, _BOY, _WITH_BELT, _BEATS, _THEM, _WHO, _BOY))
_IS_BEATEN = re.compile(r"\b%s%s (?:strangled|choked|whipped|beaten|spanked)\b(?! (?:up )?by %s%s)(?! (?:in|at) (?:an? |the )?(?:\w+ )?(?:race|game|match|contest|chess)\b)" % (_BOY, _IS, _WHO, _BOY))
_UNDER = r"(?:under ?water|(?:under|beneath|below) (?:the |a )?(?:\w+ )?(?:water|surface))"
_HOLDS = r"(?:hold|push|forc|shov|dunk|keep)(?:s|es|ing)?"
_POOL = r"(?:in|into) (?:the |a )?(?:\w+ (?:of )?)?(?:water|toilet|sink|bathtub|tub|pool|bucket|barrel)"
_YOUNG_UNDER = re.compile(r"\b%s %s%s(?:'s?)? ?(?:(?:heads?|faces?) (?:down )?(?:%s|%s)|(?:down )?%s)\b|\b(?:drowns|drowned) %s%s|\b%s%s (?:held|pushed|forced) (?:down )?%s\b|\b%s%s drowned by\b" % (_HOLDS, _WHO, _BOY, _UNDER, _POOL, _UNDER, _WHO, _BOY, _BOY, _IS, _UNDER, _BOY, _IS))
_YOUNG_BOUND = re.compile(r"\b%s %s%s(?:'s? (?:hands?|wrists?|arms?|feet|legs?|ankles?)|(?!'s)%s)(?! shoe)|\b%s%s (?:tied(?! (?:for|with|around|his|her|a|the|in (?:first|second))\b)|bound(?! for)|chained|strapped|shackled|gagged|caged|locked (?:in|inside|up)(?! (?:an? )?(?:embrace|hug|kiss|battle|combat)))\b%s"
                          r"|\b(?:bound|tied[ -]up|chained|shackled|caged|captive|restrained|imprisoned) (?:and \w+ )?(?:\w+ )?%s|\b%s'?s? (?:hands?|wrists?|arms?|feet|legs?|ankles?) (?:is|are|being) (?:\w+ )?(?:tied|bound|chained|strapped)\b"
                          r"|\b%s%s (?:hangs?|hanging|hung|suspended|strung up) (?:[\w'-]+ ){0,7}?(?:by|from) (?:(?:his|her|their|the) (?:wrists?|ankles?|feet|necks?)(?! of)|an? noose)\b" % (_BINDS, _WHO, _BOY, _SEAT, _BOY, _IS, _SEAT, _BOY, _BOY, _BOY, _IS))
_TO_HIM = re.compile(r"\b(?:%s (?:him|her|them)%s|(?:%s|%s|%s) (?:him|her|them)(?= (?:to|with|in|on|and|by|from|as|while|until|repeatedly|again|several|multiple|down|up|under|underwater|unconscious)\b|\W*$))" % (_BELT, _WITH_BELT, _KILLS, _BEATS, _BINDS))
_ONE = re.compile(r"\b(?:teenage )?(?:(%s)|%s)" % (_BOY, _ADULT))
_NOT_SO = re.compile(r"\b(?:pretend\w*|fake\w*|play(?:s|ing)? dead|dolls?|toys?|mannequins?|costumes?|scarecrows?|puppets?|dumm(?:y|ies)|robots?|robotic|water guns?|imaginary)\b")


def _sufferer(before):
    """PURE. Is "him" at the end of these words somebody young? The one spoken of last who does not do it."""
    ones = list(_ONE.finditer(before))
    if not ones:
        return False
    gap = before[ones[-1].end():].strip(" ,.")
    who = ones[-1] if re.match(r"(?:.* )?and\b", gap) or len(gap.split()) > 3 else ones[-2] if len(ones) > 1 else None      # "grabs a boy and chokes him" / "hits a man who chokes him"
    return bool(who and who.group(1))


def young_victim(said):
    """PURE. Is somebody who may be under 18 killed, dead, beaten by a grown-up, drowned or tied up in these sentences (what is seen, lower case)?"""
    past = ""
    for s in said:
        if not (levels._ART.search(s) or _NOT_SO.search(s)):
            if levels._YOUNG_ONE.search(s):
                if _YOUNG_KILLED.search(s) and not (acts._NO_BULLET.search(s) and not re.search(r"\b(?:stab\w*|hanged|kill\w*|dead|burn\w*)\b", s)) or _YOUNG_UNDER.search(s) or _YOUNG_BOUND.search(s) or _IS_BEATEN.search(s):
                    return True
                for m in _YOUNG_BEATEN.finditer(s):
                    ones = list(_ONE.finditer(s[:m.start()]))
                    gap = s[ones[-1].end():m.start()].strip(" ,") if ones else ""
                    doer = ones[0] if ones and re.search(r"\band\b", gap) else ones[-1] if ones else None      # "a man grabs a boy and beats a girl": the man
                    if not (doer and doer.group(1)):
                        return True
            for m in _TO_HIM.finditer(s):
                if _sufferer(past + s[:m.start()]) and _HUMAN.search(s) and re.search(r"\b%s" % _ADULT, past + s[:m.start()]):
                    return True
        past += s + " . "
    return False


# OUT AT PG-13 AND BELOW under any heading: something stuck in a head, a neck or an eye, a tool on a tongue, a tooth, a nail or in a back, people who melt.
_IN_HEAD = r"(?:[\w'-]+ ){0,3}?(?:heads?|faces?|necks?|throats?|eyes?|eye sockets?|skulls?|foreheads?)\b"
_OBJECT = r"(?:kni(?:fe|ves)|blades?|swords?|axe?s?|machetes?|arrows?|spears?|shards?|scissors|nails?|spikes?|pencils?|pens?|forks?|screwdrivers?|hooks?|poles?|rods?|stakes?|hatchets?|darts?|pipes?|bolts?|bullets?|metal|glass)"
_STUCK = re.compile(r"\b(?:embedded|lodged|stuck|buried|protrud\w*|sticking out|sticks out|impal\w*|skewer\w*) (?:[\w'-]+ ){0,3}?(?:in|into|through|from|of|inside|by) %s|\b%s(?: of (?:an? |the )?\w+)? (?:(?:is|are|seen|shown|visible|still) ){0,3}(?:in|through) (?!the )%s" % (_IN_HEAD, _OBJECT, _IN_HEAD))
_ONLY_NEAR = re.compile(r"\b(?:wav|hold|point|brandish|threaten|swing|throw|splash|blow|shin|look|spray|cough|chok|swallow|food|tube|catheter)\w*\b")
_TOOL = r"(?:pliers|pincers|tongs|clamps?|vise|wrench(?:es)?|drills?|bolt cutters?|wire cutters?)"
_TOOLED = re.compile(r"\b%s\b[^.;]*\b(?:tongues?|tooth|teeth|(?:finger|toe) ?nails?|'s nails?|(?:in|into|on) (?:his|her|[a-z]+'s) back)\b|\b(?:tongues?|tooth|teeth|(?:finger|toe) ?nails?|(?:his|her|[a-z]+'s) (?:back|nails?))\b[^.;]* (?:with|using) (?:an? |the |some )?(?:\w+ )?(?:pair of )?%s\b" % (_TOOL, _TOOL))
_DENTIST = re.compile(r"\b(?:dentists?|dental|orthodont\w*|doctors?|horse\w*|animals?)\b")
_MELTS = re.compile(r"\b%s(?:'s? (?:\w+ )?(?:face|bod(?:y|ies)|skin|heads?|flesh|hands?|arms?|legs?))? (?:(?:is|are|begins?|starts?|seen|shown|to|and|\w+ly) )*melt(?:s|ed|ing)?\b(?= (?:away|into|down|off|on|onto|as|and|in|from|after|when|to)\b|\W*$)|\bmelt(?:s|ing) (?:an? |the |two |another )?(?:m[ae]n|wom[ae]n|person|people)\b" % _FOLK)

# OUT AT PG: somebody is executed, whipped, suffocated or held under water; a chainsaw or an axe used on a person.
_MAN = _FOLK.replace("|creatures?|monsters?", "")
_HIM = r"(?:%s(?:%s|prisoners?\b)|him\b|her\b|them\b)" % (_WHO, _MAN)
_SAW = r"(?:chain ?saws?|axe?s?|hatchets?)(?! handle)"
_PAST_PG = re.compile(
    r"\bexecut(?:es|ing) %s|\b(?:%s|prisoners?)%s executed\b|\bexecutions?\b|\bfiring squad|\bguillotin\w*|\b(?:whip(?:s|ping)|flog(?:s|ging)) %s|\b%s%s (?:whipped|flogged|lashed)\b|\b(?:suffocat|asphyxiat)\w*|\bsmother(?:s|ed|ing)?\b(?![^.;]*\b(?:kiss\w*|love|sauce|butter|affection)\b)"
    r"|\b%s (?:%s(?:'s?)?|him|her|them|his|another man's) ?(?:(?:heads?|faces?) (?:down )?(?:%s|%s)|(?:down )?%s)\b|\b%s%s (?:held|pushed|forced) (?:down )?%s\b"
    r"|\b(?:cut|hit|chop|strik|struck|attack|slash|slic|hack|kill|saw|stab|murder|smash)\w* (?:into )?%s(?:'s? \w+)?(?: [\w']+){0,6}? with (?:an? |the |his |her )?(?:\w+ )?%s\b|\b%s (?:on|into|through|in) %s|\b%s%s (?:cut|hit|chopped|struck|attacked|slashed|sliced|hacked|killed|sawed|stabbed|murdered) (?:[\w']+ ){0,5}?(?:with|by) (?:an? |the )?(?:\w+ )?%s\b"
    % (_HIM, _MAN, _IS, _HIM, _MAN, _IS, _HOLDS, _WHO + _MAN, _UNDER, _POOL, _UNDER, _MAN, _IS, _UNDER, _HIM, _SAW, _SAW, _HIM, _MAN, _IS, _SAW))


# A BLADE INTO THE HEAD, the face, an eye, the throat or the neck of a person, and somebody of whom pieces are eaten: out at PG-13 under any heading.
# A syringe or a needle is for the weights, and so is what is done to a creature.
_THERE = r"(?:heads?|faces?|necks?|throats?|eyes?|eye sockets?|eyeballs?|skulls?|foreheads?|cheeks?)\b"
_ON = r"(?:(?!(?:and|then|while|as|who|before|but|when|after)\b(?! (?:his |her |the )?%s))[\w'-]+,? ){0,8}?" % _THERE
_POINTED = (r"(?:kni(?:fe|ves)|blades?|swords?|axe?s?|machetes?|arrows?|spears?|shards?|scissors|nails?|spikes?|pencils?|pens?|forks?|screwdrivers?|hooks?|poles?|rods?|stakes?|hatchets?|daggers?|sticks?|logs?|branch(?:es)?|pitchforks?"
            r"|cleavers?|razors?|sickles?|scythes?|harpoons?|horns?|tusks?|claws?|crowbars?|chisels?|corkscrews?|icicles?|antlers?|pieces? of (?:broken )?(?:glass|metal|wood)|broken (?:glass|bottles?))")
_EDGE = r"(?:kni(?:fe|ves)|blades?|swords?|axe?s?|machetes?|hatchets?|cleavers?|razors?|sickles?|scythes?|daggers?|spears?|shards?|broken glass|pieces? of (?:broken )?glass|scissors|pitchforks?|pens?|pencils?|forks?|screwdrivers?|arrows?|spikes?|ice picks?)\b(?! (?:handle|hilt))"
_BLADE_THERE = (
    re.compile(r"(?<!to )\b(?:stab(?:s|bed|bing)?(?! (?:wound|mark)s?)|pierc(?:es?|ed|ing)|impal(?:es?|ed|ing)|slash(?:es|ed|ing)?|gor(?:es|ed|ing)|spear(?:s|ed|ing)|skewer(?:s|ed|ing)|punctur(?:es|ed|ing)|slic(?:es?|ed|ing)|slits?|slitting) %s%s" % (_ON, _THERE)),
    re.compile(r"(?<!to )\b(?:driv(?:es|ing|en)|drove|plung(?:es|ed|ing)|thrusts?|thrusting|sticks|sticking|stuck|rams|ramming|rammed|jams|jamming|jammed|jabs|jabbing|jabbed|shov(?:es|ed|ing)|push(?:es|ed|ing)|throws|throwing|thrown|shoots|shooting|shot|kicks|hammers|sinks|slams|lodg\w+) (?:[\w'-]+ ){0,5}?%s (?:[\w'-]+ ){0,2}?(?:in|into|through) (?!the air)%s%s" % (_POINTED, _ON, _THERE)),
    re.compile(r"(?<!to )\b(?:cut|hit|strik|struck|chop|hack|slic|jab|shot|shoots)(?:s|es|ting|ing|ped|ed|bed|bing)? %s%s(?: (?:[\w'-]+ ){0,4}?)?(?:with|by|using) (?:an? |the |his |her |another |two |several )?(?:[\w'-]+ ){0,2}?%s" % (_ON, _THERE, _EDGE)),
    re.compile(r"\b%s (?:[\w'-]+ ){0,2}?(?:hits?|strikes?|goes|flies|lands?|enters?|slices?|cuts?|comes?) %s(?:in|into|through|across|out of) %s%s" % (_EDGE, _ON, _ON, _THERE)),
    re.compile(r"\b%s (?:is|are|being|gets?|get) (?:\w+ )?(?:stabbed|pierced|impaled|slashed|punctured|slit|sliced|speared|skewered)\b" % _THERE),
    re.compile(r"\b(?:pull|remov|yank|tak|draw)\w* (?:[\w'-]+ ){0,3}?%s (?:from|out of) %s%s" % (_POINTED, _ON, _THERE)),
    re.compile(r"\bus(?:es|ed|ing) (?:an? |the |his |her )?(?:\w+ )?%s to (?:cut|slash|slice|stab|pierce) %s%s" % (_EDGE, _ON, _THERE)),
    re.compile(r"\b(?:slam|push|shov|smash|fall|land|drop)\w* %s%s (?:on|onto|into) (?:an? |the |his |her )?(?:\w+ )?%s" % (_ON, _THERE, _EDGE)))
_NO_BLADE = re.compile(r"\b(?:needles?|syringes?|inject\w*|tattoo\w*|piercings?|stick figures?|skeletons?|figurines?|cartoon|shav\w*|hair|beard|mask|nearly|almost|narrowly|miss(?:es|ed)|threat\w*|lasers?|water|tasers?|stun|tranquili\w*|darts?|wooden|sheathed|blunt|fingers?|voice|sound|scream\w*)\b")
_PEOPLE = r"(?:%s|humans?|somebody|someone|victims?|prisoners?|himself|herself|themselves|him|her|them)" % _MAN
_WHOSE = re.compile(r"\b(?:(%s)|(?:%s|its?|itself|snakes?|dragons?|aliens?|dogs?|bulls?|wolf|wolves|beasts?|birds?|pigs?|horses?|bears?))\b" % (_PEOPLE, _BEAST.pattern.replace(r"\b", "")))
_EATS = r"(?:eat(?:s|ing|en)?|chew(?:s|ed|ing)?|gnaw(?:s|ed|ing)?|munch(?:es|ed|ing)?|devour(?:s|ed|ing)?|feast(?:s|ed|ing)?|feeds?|feeding|swallow(?:s|ed|ing)?)"
_BITS = r"(?:abdomens?|stomachs?|jaw ?bones?|bones?|pieces?|parts?|chunks?|bits?|limbs?|legs?|arms?|hands?|feet|foot|fingers?|flesh|remains|bod(?:y|ies)|corpses?|heads?|faces?|hearts?|livers?|organs?|brains?|intestines|meat|skin)"
_EATEN = re.compile(r"\b%s (?:on |up |at |from )?(?:(?:the |some |a |an |several |two )?(?:\w+ )?%s (?:of|from|off) )+%s%s\b|\b%s (?:on |up |from )?(?:an? |the |several |some )?(?:human|dead|(?:dead |severed |another )?(?:human|%s)'s?) (?:\w+ )?(?:flesh|remains|bod(?:y|ies)|corpse|meat)\b"
                    r"|\b(?:eat(?:s|ing)?|gnaw(?:s|ing)?|devour(?:s|ing)?)(?: on| up| from)? (?:an? |the |another |his |her )?(?:\w+ )?%s's? (?:\w+ )?%s\b|\b%s (?:on )?(?:an? |the |his |her )?(?:severed|dismembered|human) (?:\w+ )?%s\b|\bchew(?:s|ed|ing)? on (?:an? |the |another )?(?:dead )?%s's? (?:\w+ )?(?:arms?|legs?|limbs?|flesh|jaw ?bones?|bones?|face|neck|bod(?:y|ies)|corpse)\b|\bzombies?\b[^.;]*\beat(?:s|ing)? %s%s\b|\b%s%s eat(?:s|ing)? (?:another|other|two other) %s(?!'s)"
                    r"|\b(?:partially|partly|half)[ -]eaten (?:\w+ )?(?:%s|bod(?:y|ies)|corpses?)\b"
                    % (_EATS, _BITS, _WHO, _MAN, _EATS, _MAN, _MAN, _BITS, _EATS, _BITS, _MAN, _WHO, _MAN, _MAN, _IS, _MAN, _MAN))


def _blade_there(s):
    """PURE. Is a blade, a spear or the like driven into the head, the face, an eye or the neck of a person in this sentence?"""
    if _NO_BLADE.search(s):
        return False
    for rx in _BLADE_THERE:
        for m in rx.finditer(s):
            # Whose it is: the first one named from there on, else the last one named before.
            after, before = list(_WHOSE.finditer(s, m.start(), min(len(s), m.end() + 25))), list(_WHOSE.finditer(s, 0, m.start()))
            whose = after[0] if after and after[0].start() < m.end() + (" of " in s[m.end():m.end() + 4]) * 25 else before[-1] if before else None
            if whose is None or whose.group(1):
                return True
    return False

def _seen(text):
    return [levels.parts(s)[0] for s in levels.sentences(text)]


def past_pg(text):
    """PURE. Is there something in the description that no PG film shows, whatever the weights say?"""
    return any(_PAST_PG.search(s) and _HUMAN.search(s) and not levels._ART.search(s) and not _NOT_SO.search(s) for s in _seen(text))


def _in_the_head(s):
    m = _STUCK.search(s)
    return bool(m) and not _ONLY_NEAR.search(s[:m.end()]) or bool(_TOOLED.search(s)) and not _DENTIST.search(s) or bool(_MELTS.search(s))


def _his(s, said):
    """PURE. Is "his" in this sentence a person's, named in another one? Not where a creature is about."""
    return bool(re.search(r"\b(?:his|her|him|their)\b", s)) and any(_HUMAN.search(x) for x in said) and not any(_BEAST.search(x) for x in said)


def on_trust(tag):
    """PURE. The hard rules a moment stands under where Trust decides, in FLOOR's order: levels.floor and `floor` in what they are for, and the
    judge's for the rest. levels.floor itself is what Off and On go by, to the letter."""
    found = set(levels.floor(tag)) | set(floor(tag))
    said = [levels.parts(s)[0] for s in levels.sentences(tag.get("description") if isinstance(tag, dict) else "")]
    if young_victim(said):
        found.add(CHILD)
    if any((_ALSO.search(s) or _EATEN.search(s) and not _NOT_SO.search(s) or (_in_the_head(s) or _blade_there(s)) and (_HUMAN.search(s) or _his(s, said)) and not _NOT_SO.search(s)) and not levels._ART.search(s) for s in said):
        found.add(GORE)
    elif GORE in found:
        medical = str(tag.get("root") or "").startswith("Medical")
        if not any(not levels._ART.search(s) and not levels._MACHINE.search(s) and (_opened(s) or medical and _OPERATED.search(s)) for s in said):
            found.discard(GORE)
    if any(_TIED.search(s) and _BURNS.search(s) and _HUMAN.search(s) and not levels._ART.search(s) for s in said):
        found.add(TORTURE)
    elif TORTURE in found:
        cruel = [m.group(0) for s in said for m in _CRUEL.finditer(s)]
        if not any(levels._TORTURE.search(s) for s in said) and all(_FIRE.search(x) or _BLOODY_MOUTH.search(x) for x in cruel):
            found.discard(TORTURE)
    return tuple(k for k in FLOOR if k in found)
