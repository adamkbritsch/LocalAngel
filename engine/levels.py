#!/usr/bin/python3
"""The mildest edition a marked moment may stay in, read off what a person at VidAngel wrote of it.

Decided 2026-12-29: what a level leaves in goes by each moment's own description, and no longer by the
name of its category alone. A category is then on, off or partly on, and everything can still be switched
by hand.

    grade(tag) -> "G", "PG", "PG-13", "R" (filtered at all three) or None

ONE GRADE A MOMENT, so what is filtered at PG-13 is filtered at PG and at G too. The same heading, leaf and
text always have the same grade, on every machine: no model process, no network, no clock. None means
nothing here can say (no description, a word heading): the category's own rule holds then (plan.py).

THE FLOOR (`floor`) comes first and nothing learned overrules it. Filtered at every level: nudity, a sex
act, sexual touching, sexual assault, gore and open wounds, torture, severed parts, hard drugs being
taken, abuse of a child, and anything sexual or body-revealing about a child or a teenager.

WORDS THAT TURN A SENTENCE ROUND are read before the words themselves: what "is not visible", what
somebody only talks about, and what is a statue or a painting. A list of single words reads them wrong.

IN DOUBT IT IS FILTERED: leaving in what belongs out is the expensive mistake.

This repository is public and VidAngel's sentences are not ours: none is quoted here or in the tests.
PURE."""
import re

LEVELS = ("G", "PG", "PG-13", "R")
_SCENES = ("nudity", "violence")

# ---- what a sentence is made of ---------------------------------------------------------------------

_SPLIT = re.compile(r"(?<=[.!?;])\s+")
_TYPOS = ((r"\bvisi?ble?\b|\bvisbile\b|\bvisable\b", "visible"), (r"\bgential", "genital"),
          (r"\bbuttock\b|\bbuttucks\b|\bbutocks\b", "buttocks"), (r"\bbreats\b", "breasts"),
          (r"\bteen-aged?\b|\bteenaged\b", "teenage"), (r"\bmasterbat", "masturbat"))

# Nothing of the kind is there: "No blood is visible", "without showing nudity", "is not shown".
_PART = r"(?:nudity|blood|gore|genital\w*|breasts?|buttocks|nipples?|injur\w+|wounds?|private \w+|skin|body parts?)"
_LIST = r"%s(?:(?:,| or| and|, or|, and) (?:\w+ )?%s)*" % (_PART, _PART)
_NONE_OF_IT = (
    re.compile(r"\b(?:no|without(?: any| showing| seeing| visible)*|lack of|free of)(?: \w+){0,2}? %s"
               r"(?: (?:is|are|can be|being))?(?: \w+)? ?(?:visible|seen|shown|present|exposed)?" % _LIST),
    re.compile(r"\b%s (?:is|are|was|were|can|could)(?: not|n't|not)(?: be)?(?: \w+)?"
               r" (?:visible|seen|shown|exposed)" % _LIST),
    re.compile(r"\b(?:but |and |though |although )?nothing (?:else )?(?:is|can be)(?: \w+)? "
               r"(?:visible|seen|shown|exposed)"),
)
_NOT_DONE = re.compile(r"\b(?:is|are|was|were|does|do|did)(?: not|n't) (?:actually |really )?"
                       r"(?:taking place|happening|happen|occur\w*|have sex|having sex|naked|nude)")

# Somebody only SAYS it. What stands before the verb is still seen ("A nude man talks about ...").
_TALK = re.compile(
    r"\b(?:mention(?:s|ed|ing)?|talk(?:s|ed|ing)?(?: \w+){0,4}? (?:about|of)|refer(?:s|red|ring)?(?: \w+){0,3}? to"
    r"|refer(?:s|red|ring)? to|(?:makes?|making|made) (?:an? |several |some |the )?(?:\w+ )?(?:references?|comments?"
    r"|jokes?|remarks?|statements?)|references?|referenc(?:ed|ing)|jok(?:es?|ed|ing)|discuss(?:es|ed|ing)?"
    r"|describ(?:es?|ed|ing)|says?|said|saying|asks?|asked|asking|tells?|told|telling|sings?|singing|claims?"
    r"|claimed|claiming|speaks?(?: \w+){0,4}? (?:about|of)|speaking(?: \w+){0,3}? (?:about|of)|comments?(?: on| about| that)"
    r"|suggests? that|lyrics?|explains?|recounts?|accus(?:es?|ed|ing)|warns?|asserts?|insinuates?|yells? (?:about|that)"
    r"|threat(?:en|ens|ened|ening) to|word|words|text|note|sign (?:reads|says)|title)\b")
# ... until it is seen again: "... as her breasts are visible".
# An act that is only acted out: a gesture, a joke, a game.
_MIMIC = re.compile(r"\b(?:imitat\w+|mimic\w*|pretend\w*|simulat\w+|act(?:s|ing)? out|reenact\w*|re-enact\w*|fak(?:es?|ing))\b")
_SEEN_AGAIN = re.compile(r"\b(?:as|while|and|when|with)\b(?= .*\b(?:visible|seen|shown|exposed|focused|heard)\b)"
                         r"|, (?=.*\b(?:visible|seen|shown|exposed)\b)")

# Not a person: a kind of its own. Its bare chest is nobody's, but it never stays at G.
_ART = re.compile(
    r"\b(?:statues?|statuettes?|sculptures?|sculpted|figurines?|figures? of|carvings?|carved|paintings?|painted"
    r"|murals?|drawings?|drawn|sketch(?:es)?|illustrat\w+|artworks?|art piece|works? of art|tapestr\w+|frescos?|frescoes"
    r"|dolls?|mannequins?|dummy|dummies|cartoon (?:picture|drawing|poster)s?|engravings?|busts?|cherubs?"
    r"|gargoyles?|tattoos?|puppets?|toys?|action figures?|anatom\w+ models?|logo|emblem|ship's figurehead"
    r"|figurehead|hieroglyph\w*)\b")
_MACHINE = re.compile(r"\b(?:robots?|robotic|androids?|droids?|cyborgs?|machines?|mechanical|terminators?|snowm[ae]n"
                      r"|scarecrows?|skeletons?|toys?|dolls?|mannequins?|statues?|puppets?|dummy|dummies)\b")

_YOUNG = r"(?:teen(?:age(?:rs?)?|s)?|underage|under-age|minors?|boys?|girls?|child(?:ren)?|kids?|toddlers?|bab(?:y|ies)|infants?" \
         r"|newborns?|students?|school ?(?:girl|boy)s?|adolescents?|youths?|preteens?|tweens?)"
_YOUNG_ONE = re.compile(r"\b%s\b(?!'?s? (?:toy|doll|book|program|movie|room|bed\b)|'s? show\b)(?<!\bkids(?= show\b))(?<!baby sitter)" % _YOUNG)
_ANIMAL = re.compile(r"\b(?:animals?|cats?|dogs?|horses?|birds?|monkeys?|apes?|gorillas?|pigs?|cows?|bulls?|insects?|fish|bears?|donkeys?"
                     r"|elephants?|lions?|goats?|sheep|rabbits?|mice|mouse|rats?|chickens?|ducks?|penguins?|dinosaurs?)\b")
_PERSON = re.compile(r"\b(?:m[ae]n|wom[ae]n|boys?|girls?|teen\w*|person|people|child(?:ren)?|bab(?:y|ies)|adults?|he|she|"
                     r"humans?|creatures?|zombies?|students?|kids?)\b(?!-?(?:ly|like))")
# "Beats his son": how old he is nobody says, so a son or a daughter is a child unless called grown.
_CHILD = (r"(?:(?:young |little |small )?(?:boys?|girls?|child(?:ren)?|kids?|toddlers?|bab(?:y|ies)|infants?|newborns?)"
          r"|(?<!grown )(?<!grown-up )(?<!adult )(?<!teenage )(?:young |little |small )?(?:(?:grand|step)?(?:sons?|daughters?)|nephews?|nieces?))")

_SHOWN = r"(?:visible|seen|shown|exposed|focused|bare|revealed|displayed|uncovered|noticeable|in view)"

# ---- the floor ----------------------------------------------------------------------------------------

_BODY = (r"(?:breasts?|boobs?|nipples?|areolas?|buttocks?|butt|butts|bum|bums|rear end|genitals?|genitalia|genital \w+"
         r"|penis(?:es)?|vaginas?|scrotum|testicles?|pubic \w+|pubic|crotch(?:es)?|groins?|pelvic \w+|pelvis|private (?:parts?|areas?)"
         r"|privates|(?<=his )behinds?|(?<=her )behinds?|(?<=their )behinds?|(?<='s )behinds?|(?<=s' )behinds?|(?<=bare )behinds?"
         r"|backsides?|bottoms|bare bottom|bosoms?|manhood)")
_COVERED = re.compile(r"\b(?:clothed|covered|covers|covering|obscured?|blurred|hidden|censored|outline|outlines|defined|through (?:\w+ )?(?:clothes|clothing|pants"
                      r"|shirt|dress|underwear)|bulge)\b")
_NUDE = re.compile(
    r"\b(?:nude|nudes|nudity|naked|nakedness|topless|bottomless|unclothed|in the nude|birthday suit|full.frontal|skinny.?dip\w*"
    r"|stark|wearing nothing|wears nothing|no clothes|without (?:any )?(?:clothes|clothing|a top|pants or underwear)"
    r"|bare (?:breasts?|breasted|buttocks?|butt|bottom|bottoms|behinds?|backsides?|rear|bum|genital\w*|crotch)"
    r"|bare-?(?:breasted|bottomed|chested wom[ae]n)|(?:butt|bum|buttocks?) cracks?|flash(?:es|ed|ing)? (?:her|his|their) (?:breasts?|chest|genital\w*|buttocks|bodies|body)|(?:genitals?|genitalia|penis(?:es)?|vaginas?|scrotum|testicles)"
    r"|moon(?:s|ed|ing)? (?:a|an|the|his|her|their|some|several|two|other)\b|nipples?|areolas?"
    r"|pasties|g-?strings?|thongs?)\b")
_PART_SEEN = re.compile(
    r"\b%s\b[^.;]{0,60}?\b%s\b|\b(?:shows?|showing|reveals?|revealing|exposes?|exposing|sees?|displays?|displaying|close-?up of|side of"
    r"|part of|top of|view of|glimpse of)\b[^.;]{0,40}?\b%s\b" % (_BODY, _SHOWN, _BODY))

_SEX_ACT = re.compile(
    r"\b(?:(?:ha(?:s|ve|ving|d)|begin(?:s)? (?:to have|having)|start(?:s)? (?:to have|having)|engag\w+ in) (?:\w+ )?(?:sex\b(?! appeal| change)|intercourse|threesome|orgy)"
    r"|(?:sexual|sex) (?:acts?|activit\w+|intercourse|positions?|movements?|motions?|noises|sounds|pleasure|encounter|scene|toys?|favou?rs?)"
    r"|intercourse|making love|makes? love|made love|oral sex|anal sex|fellatio|cunnilingus|masturbat\w*|hand ?jobs?|blow ?jobs?"
    r"|orgasm\w*|orgy|orgies|climax(?:es|ing)?|ejaculat\w*|semen|sperm|reproductive fluids?|bodily fluids? on|erections?|erect (?:penis|genital\w*)|aroused|arousal"
    r"|pleasur(?:es?|ed|ing) (?:him|her|them|a|an|the|another|each|one|two|it)\w*|(?:sexually|manually|orally) pleasur\w+|sexually (?:stimulat\w+|pleas\w+|satisf\w+)|touch(?:es|ing) (?:himself|herself|themselves)"
    r"|thrust(?:s|ing)? (?:(?:his|her|their) \w+ )?(?:against|into|onto|on|at|towards?) (?:a|an|the|another|him|her|each|his|their)|gyrat\w+ on|straddl\w+|lap ?danc\w+|grind(?:s|ing)? (?:on|against|up)"
    r"|dildos?|vibrators?|sex dolls?|bondage|dominatri\w+|s&m|sadomasoch\w*|bestiality|mount(?:s|ing) (?:a|the|another) (?:man|woman))\b")
# A scene after it, or only said to have been: no act is seen.
_AFTER = re.compile(r"\b(?:after|before|about|following|finish\w+|done|implied|implying|implies|suggest\w*|as if|as though|prior to|offers?|offering|wants?|wanting|asks? for)"
                    r"(?: \w+){0,3}? (?:having had|having|have|had)? ?(?:sex\b|sexual \w+|intercourse|making love)")
_MOAN = re.compile(r"\b(?:moan(?:s|ing)?|groan(?:s|ing)? (?:in|with) pleasure|pant(?:s|ing) heavily|bed (?:squeaks?|creaks?|shak\w+))\b")
_PORN = re.compile(r"\b(?:porn\w*|adult (?:videos?|films?|movies?|magazines?|websites?|channels?|entertain\w+)|x-rated|erotic\w*"
                   r"|strip(?:pers?| clubs?|tease)|sex (?:tapes?|videos?))\b")

_TOUCH = re.compile(
    r"\b(?:grop(?:es?|ed|ing)|fondl\w+|molest\w*|feel(?:s|ing)? up|"
    r"(?:touch(?:es|ed|ing)?|grab(?:s|bed|bing)?|squeez\w+|rub(?:s|bed|bing)?|caress\w*|strok\w+|slap(?:s|ped|ping)?|smack\w*|spank\w*|pinch\w*|pat(?:s|ted|ting)?|lick(?:s|ed|ing)?"
    r"|kiss(?:es|ed|ing)?|suck(?:s|ed|ing)?|cup(?:s|ped|ping)?|feel(?:s|ing)?|massag\w+|hold(?:s|ing)?|hands? (?:on|over|down|up|in|between|inside)"
    r"|face (?:in|into|between)|bur(?:y|ies|ied) \w+ (?:face|head) (?:in|between))"
    r"[^.;]{0,30}?\b(?:%s|inner thighs?|cleavage|chest and stomach|between (?:her|his) legs|up (?:a|the|her) \w*'?s? ?(?:skirt|dress)|down (?:her|his|a|the) \w*'?s? ?(?:pants|shirt|top|blouse|trousers)))\b" % _BODY)
_HIT_THERE = re.compile(r"\b(?:groins?|crotch(?:es)?|genital\w*|private \w+|testicles)\b[^.;]{0,40}?\b(?:kick(?:s|ed)|hit|punch(?:es|ed)|struck|hurt|injured|(?:in|causes?) pain)\b|"
                        r"\b(?:kick\w*|knee[sd]?|punch\w*|hit(?:s|ting)?|elbow\w*|struck|strikes?|headbutt\w*|shoots?|shot|stab\w*|bit(?:es?|ten|ing)|burn\w*|poke[sd]?|poking)\b"
                        r"[^.;]{0,40}?\b%s\b" % _BODY)

_ASSAULT = re.compile(
    r"\b(?:rap(?:es?|ed|ing|ists?)|sexual(?:ly)? (?:assault\w*|abus\w*|harass\w*|attack\w*|violat\w*|advances)|molest\w*|incest\w*"
    r"|against (?:her|his|their) will|without (?:her|his|their) (?:consent|permission)|forc(?:es?|ed|ibly|ing) (?:(?:himself|herself|themselves) (?:on|upon|onto)|\w+ sex)"
    r"|non-?consensual|sex(?:ual)? slaves?|sex(?:ual)? traffick\w*"
    r"|(?:rips?|ripping|tears?|tearing|cuts?|pulls? (?:open|off|up|down)) (?:open |off )?(?:a |the )?(?:her|woman's|girl's|restrained \w+) (?:clothes|clothing|shirt|dress|blouse|top|underwear))\b")

_LIMB = r"(?:heads?|arms?|hands?|legs?|foot|feet|fingers?|thumbs?|toes?|ears?|nose|tongue|limbs?|genital\w*|penis|scalp|eyes?|face|jaw|skin|breasts?|body parts?|tails?|wings?)"
_GORE = re.compile(
    r"\b(?:gor(?:e|y)|guts?|intestin\w+|entrails|innards|viscera|(?:internal|inner|vital|human) organs?|organs|brain matter|brains|disembowel\w*|eviscerat\w*"
    r"|mutilat\w*|dismember\w*|decapitat\w*|behead\w*|amputat\w*|castrat\w*|severed?|severs|severing|impal\w+|flay\w*|skinned|skins? (?:a|an|the) (?:man|woman|person|boy|girl)"
    r"|gash(?:es)?|gaping|open wounds?|flesh|muscle tissue|exposed (?:bones?|muscles?|brains?|skulls?|flesh)|bones? (?:protrud\w+|stick\w*|exposed|is exposed|are exposed)"
    r"|(?:brain|bone|heart) (?:is |are )?(?:exposed|visible)|skull (?:is )?exposed|cannibal\w*|eats? (?:a |the )?(?:human|dead (?:man|woman|person)|person)\w*"
    r"|(?:cut|sliced?|chop(?:ped|s)?|split|torn|tears?|ripp?(?:ed|s)?|rip|saw(?:ed|n|s)?|pulled|blown|bites?|bitten) (?:\w+ ){0,3}?(?:in half|in two|into (?:\w+ )?pieces|to pieces|apart|to shreds)"
    r"|(?:cuts?|cutting|sliced?|slices|chop(?:ped|s|ping)?|hack\w*|torn|tears?|tearing|ripp?(?:ed|s|ing)?|rip|(?<!-)saw(?:ed|n|s|ing)?|pulls?|pulled|blown|blows?|bites?|biting|bitten|shoots?|shot|knock\w*|falls?|removes?)"
    r"(?: [\w']+){0,6}? %s(?: \w+)? off|(?:cuts?|cutting|slic\w+|chop\w*|hack\w*|tears?|tearing|rips?|ripping|(?<!-)saws?|sawing|bites?|biting|pulls?|shoots?|blows?|sever\w*) off(?: [\w']+){0,4}? %s"
    r"|(?:cuts?|cutting|slic\w+|carv\w+|rips?|ripping|tears?|tearing|splits?) (?:open )?(?:[\w']+ ){0,4}?(?:%s|stomach|chest|throat|belly|abdomen|heart|back|neck|body|man|woman|animal|creature) (?:open|out)\b|(?:stomach|chest|throat|belly|abdomen|head|back|skull|neck) (?:is |being |gets )?(?:cut|sliced|slit|ripped|torn|blown|split) ?(?:open|apart|out)?"
    r"|slit(?:s|ting)? (?:[\w']+ ){0,4}?(?:throats?|necks?|wrists?)|(?:cuts?|slic\w+|slash\w*) (?:[\w']+ ){0,4}?throats?|goug\w+|eyeballs?|eye (?:socket|is (?:removed|missing|gouged))|missing (?:an? |his |her )?(?:%s)"
    r"|(?:head|face|body|bod(?:y|ies)|skull)s? (?:is |are |gets? )?(?:explod\w+|crushed|smashed(?! (?:into|through|against|on))|melt\w*|burst\w*|ripped|blown)|explod(?:es|ing) (?:head|body)|melt(?:s|ing|ed) (?:\w+ )?(?:face|skin|flesh)"
    r"|decompos\w+|decay\w*|rotting|rotted|maggots?|charred|burn(?:ed|t) (?:corpse|body|bodies|flesh|alive)|burn(?:s|ing) (?:alive|to death)|corpse is cut|autops\w+"
    r"|(?:%s) (?:is|are|was|being|gets?) (?:\w+ )?(?:cut|sliced|chopped|hacked|torn|ripped|blown|bitten|shot|sawed|pulled) off|skinning|bites? (?:a )?(?:chunk|piece)|(?:head|arm|leg|hand|limb|finger|eye)s? (?:falls?|fell|breaks?|flies|flying|shatters?) (?:off|apart|into pieces)"
    r"|(?:part|half|side|piece|top) of (?:his|her|a \w+'s|the \w+'s) (?:head|face|skull|body|neck) (?:is )?(?:missing|gone|blown|flies|falls)|(?:head|arm|leg|hand|limb|finger|eye|ear)s? (?:is |are )?missing"
    r"|eat(?:s|ing|en)? (?:a |the |another )?(?:\w+ )?(?:man|woman|person|people|human|body)s? alive|eaten alive|feed(?:s|ing)? on (?:a |the )?(?:\w+ )?(?:man|woman|person|human|bod)\w*"
    r"|blood\w* (?:\w+ )?(?:spray\w*|spurt\w*|gush\w*|squirt\w*|pour\w*|splatter\w*|spatter\w*|splash\w*|flow\w*|shoots?|bursts?|pool\w*|everywhere)|(?:spray\w*|spurt\w*|gush\w*|squirt\w*|splatter\w*|spatter\w*|pools?|puddles?|fountain|lots|large amounts?)(?: of)? (?:\w+ )?blood"
    r"|(?:covered|soaked|drenched|bathed|caked|smeared) (?:\w+ )?(?:in|with) (?:\w+ )?blood|blood-?(?:soaked|drenched|covered|splattered|spattered)|vomit\w* blood|drink\w* (?:\w+ )?blood)\b" % (_LIMB, _LIMB, _LIMB, _LIMB, _LIMB))
_WOUND = re.compile(r"\b(?:open|deep|large|gruesome|graphic|close-?up of|gunshot|bullet|stab|bloody|bleeding|infected|knife|severe) (?:\w+ )?(?:wounds?|lacerations?|cuts?)\b")

_TORTURE = re.compile(r"\b(?:tortur\w*|waterboard\w*|crucif\w+|flog\w*|electrocut\w+ (?:a|the|another) (?:restrained|tied|bound)|brand(?:s|ed|ing) (?:a|the|another|his|her)\b"
                      r"|(?:pulls?|rips?|yanks?|tears?|pulling|ripping|drills?|drilling) (?:\w+ ){0,2}?(?:out |off |into )?(?:[\w']+ ){0,3}?(?:finger ?nails?|toe ?nails?|teeth|tooth|knee ?caps?))\b")

_DRUG = r"(?:cocaine|heroin|meth(?:amphetamines?)?|crystal meth|crack(?: cocaine| pipe)?|lsd|ecstasy|opium|(?<!battery )acid(?! (?:burn|spray|rain))|ketamine|pcp|amphetamines?|quaaludes?|hallucinogen\w*|narcotics?" \
        r"|illegal (?:drugs?|substances?|pills?|narcotics?)|illicit (?:drugs?|substances?)|hard drugs?|futuristic (?:drugs?|substances?)|drugs|speedball|magic mushrooms?|psychedelic\w*|white powder)"
_DRUGS = re.compile(
    r"\b(?:snort\w* (?:a |an |some |the )?(?:line|drug|substance|powder|illegal|\w*caine|heroin)\w*|(?:entire|whole) bottle of pills|shoot(?:s|ing) up|freebas\w*|overdos\w*|(?:us(?:es?|ed|ing)|tak(?:es?|en|ing)|took|do(?:es|ing)?|smok(?:es?|ed|ing)|inhal(?:es?|ed|ing)|inject(?:s|ed|ing)?|sniff\w*"
    r"|eat(?:s|ing)?|swallow\w*|consum\w+|ingest\w*|lick(?:s|ing)?|huff\w*|high on|addicted to|under the influence of|fed|containing|laced with|spiked with)\b(?: [\w']+){0,6}? %s"
    r"|%s (?:use|usage|abuse|(?:is|are|being) (?:being )?(?:used|taken|snorted|smoked|injected|inhaled|consumed)))\b" % (_DRUG, _DRUG))
_MEDICAL = re.compile(r"\b(?:sedat\w+|medicine|medication|vaccine|antidote|insulin|adrenaline|anesthe\w+|tranquil\w+|serum|doctor|nurse|hospital|epinephrine|cure)\b")

_HURTS = (r"(?:beats?|beating|whips?|whipping|slaps?|slapping|hits?|hitting|punch(?:es|ing)?|kicks?|kicking|chok(?:es|ing)"
          r"|strangl\w+|smother\w*|drown(?:s|ing)|shoots?|shooting|stabs?|stabbing|kills?|killing|burns?|burning|spanks?|spanking"
          r"|electrocut\w+|poison\w*|throws? (?:\w+ )?(?:rocks|stones) at)")
_CHILD_ABUSE = re.compile(
    r"\b(?:child abuse|abus\w+ (?:a |the |his |her |their |several |two )?%s|(?<!teenage )%s (?:is|are|being|gets?) (?:\w+ )?"
    r"(?:beaten|whipped|shot|stabbed|killed|strangled|choked|abused|drowned|tortured|spanked|slapped))\b" % (_CHILD, _CHILD))
# Whoever does it, a grown one or a word for one ("a farmer"), as long as it is not another child.
_HURTS_A_CHILD = re.compile(r"^(.*?)\b%s (?:at )?(?:a |an |the |his |her |their |another |several |two |some )?(?:\w+ )?(?<!teenage )%s\b(?!'s? (?!head|face|back|neck|stomach|arm|leg|hand|chest|body|throat|cheek|behind))"
                            % (_HURTS, _CHILD))


# What falls on a child or flies at one is an accident, not somebody's doing.
_THING = re.compile(r"\b(?:objects?|things?|buckets?|cranes?|balls?|devices?|branch(?:es)?|doors?|vehicles?|cars?|trucks?|bus|trees?|logs?|axes?|rocks?|snowballs?|pillows?|boxe?s?"
                    r"|waves?|water|wind|pipes?|swings?|drowning|falling)\W*$")


def _hurts_a_child(seen):
    if _CHILD_ABUSE.search(seen):
        return True
    m = _HURTS_A_CHILD.search(seen)
    return bool(m) and bool(m.group(1).strip()) and not _YOUNG_ONE.search(m.group(1)) and not _ANIMAL.search(m.group(1)) \
        and not _THING.search(m.group(1)) and not re.search(r"\b(?:a|the)\W*$", m.group(1))


_BODY_OF_YOUNG = re.compile(
    r"\b(?:underwear|undies|underpants|undergarments?|boxers?(?: shorts)?|briefs|bras?|bralette|pant(?:y|ies)|lingerie|corsets?|bikinis?|speedos?|cleavage|low-?cut|midriffs?|crop(?:ped)? tops?"
    r"|(?:short|mini|tight|revealing|skimpy|see-through|risqu\w+|provocative|immodest|sexy|scant\w*|suggestive) ?(?:\w+ )?(?:skirts?|dress(?:es)?|shorts|clothes|clothing|outfits?|costumes?|tops?|shirts?|pants)?|miniskirts?"
    r"|undress\w*|strip(?:s|ped|ping)?|(?:tak|remov|pull)\w* (?:off )?(?:her|his|their|each other's) (?:shirt|top|dress|pants|clothes|clothing|skirt|bra|blouse)s?(?: off)?|unbutton\w*|unzip\w*"
    r"|shower\w*|bath(?:s|ing|tub|es)?|(?:in|wearing|wears|only) (?:only )?(?:a |an )?(?:\w+ )?towels?|suggestive\w*|seduct\w*|seduc\w+|provocative\w*|sensual\w*|sexual\w*|sexually|sexy|sex|twerk\w*|grind\w*|ogl\w+|leer\w*|makes? out|making out|strip club"
    r"|condoms?|virgin\w*|hickey|lust\w*|erotic\w*|breasts?|thighs?|chest is (?:focused|visible)|pole ?danc\w*|moan\w*|on top of (?:each other|one another))\b")
_GIRL_SWIMS = re.compile(r"\bgirls?\b.*\b(?:swim ?suits?|bathing suits?|swimwear)\b")
_KISS = r"(?:kiss(?:es|ed|ing)?|makes? out|making out)"
_CHASTE = re.compile(r"\bkiss\w* (?:[\w']+ ){0,4}?(?:on |her |his |their |the )*(?:cheeks?|forehead|foreheads|head|hand|hands|top of|nose)\b|\bkiss\w* (?:an? |the |his |her |their )?(?:bab(?:y|ies)|infants?|newborns?|toddlers?)\b(?!'|[- ](?:sitter|faced))|\bblow\w* (?:\w+ )?kiss\w*|\bkissing (?:noises?|sounds?|gestures?)")
_YOUNG_PERSON = r"(?:underage \w+|teen(?:age(?:r|rs| (?:boy|girl|boys|girls)))|boys?|girls?|child(?:ren)?|bab(?:y|ies)|students?|minors?)"
_ADULT_KISS = re.compile(
    r"(?<!underage )\b(?:m[ae]n|wom[ae]n|adults?|teachers?)\b[^.;]{0,25}? %s (?:with )?(?:a |an |the |his |her |another )?(?:\w+ )?%s\b"
    r"|\b%s\b[^.;]{0,25}? %s (?:with )?(?:a |an |the |his |her |another )?(?<!underage )(?:m[ae]n|wom[ae]n|adults?|teachers?)\b"
    r"|(?<!underage )\b(?:m[ae]n|wom[ae]n) and (?:a |an |the )?%s\b[^.;]{0,25}? %s|\b%s and (?:a |an |the )?(?:m[ae]n|wom[ae]n)\b[^.;]{0,25}? %s"
    % (_KISS, _YOUNG_PERSON, _YOUNG_PERSON, _KISS, _YOUNG_PERSON, _KISS, _YOUNG_PERSON, _KISS))
# "He kisses her neck.": in a sentence that does not say who, beside one that names somebody young. "They kiss." is a kiss.
_KISS_OF_ONE = re.compile(r"\b(?:m[ae]n|wom[ae]n|he|she|him|her|his|neck|beds?)\b")
_ON_TOP = re.compile(r"\b(?:on top of|lap|embrace\w*|cuddl\w+|spoon\w*|lies? (?:down )?(?:with|next to|beside|behind)|undress\w*)\b")
_BED = re.compile(r"\b(?:in|on|into|onto|under|share[sd]?|sharing) (?:a |the |his |her |their |an? \w+ |same )?(?:beds?|sheets?|covers|blankets?|mattress)\b")

NUDITY, SEX, TOUCH, ASSAULT, GORE, TORTURE, DRUGS, CHILD, YOUNG = FLOOR = (
    "nudity", "sex", "sexual touching", "sexual assault", "gore", "torture", "hard drugs", "abuse of a child", "a child's body")


# What VidAngel's own people file there is the thing itself, whatever words they found for it (READ
# 2026-12-29, every leaf of 189 films): 38 a sex act, 39 one with nudity, 40 an assault.
_FILED = {("Sex", 38): SEX, ("Sex", 39): SEX, ("Sex", 40): ASSAULT}
_BARE = re.compile(r"\b(?:nude|naked|topless|nudity|bare|unclothed)\b")


def _leaf(tag):
    try:
        return int(tag.get("leaf_id"))
    except (AttributeError, TypeError, ValueError):
        return None


def sentences(text):
    """PURE. The sentences of a description, lower case, its known typing mistakes mended."""
    said = " ".join(str(text or "").lower().replace("\u2019", "'").split())
    for wrong, right in _TYPOS:
        said = re.sub(wrong, right, said)
    return [s.strip(" .;!?") for s in _SPLIT.split(said) if s.strip(" .;!?")]


def parts(sentence):
    """PURE. (what is there to see or hear, what is only talked about): a sentence without what it says
    is NOT there."""
    s = sentence
    for gone in _NONE_OF_IT:
        s = gone.sub(" ", s)
    if _NOT_DONE.search(s):
        return "", s
    m = min((x for x in (_TALK.search(s), _MIMIC.search(s)) if x), key=lambda x: x.start(), default=None)
    if not m:
        return s, ""
    seen, told = s[:m.start()], s[m.end():]
    again = _SEEN_AGAIN.search(told)
    if again:
        seen, told = seen + " " + told[again.start():], told[:again.start()]
    return seen, told


# WHAT STAYED IN ALTHOUGH IT BELONGS OUT (READ 2026-12-29: every scene of 4,220 lists, with what each level does with it
# by itself; `_also`). Asked beside the questions above, which are of single words and miss these.
_GROWN = re.compile(r"(?<!underage )\b(?:m[ae]n|wom[ae]n|adults?|fathers?|mothers?|parents?|teachers?|soldiers?|police\w*|officers?|person|people|someone|somebody|creatures?|he|she)\b")
_ANY_KISS = re.compile(r"\b%s\b" % _KISS)
# On a cheek, a forehead or the hair, and a parent's or a baby's kiss.
_FOND_KISS = re.compile(r"\b(?:cheeks?|foreheads?|heads?|hands?|top of|nose|hair|bab(?:y|ies)|infants?|toddlers?|newborns?|fathers?|mothers?|parents?|sons?|daughters?|grand\w+)\b")
# Two teenagers may kiss. This is more than that.
_MORE_THAN_A_KISS = re.compile(
    r"\b(?:necks?|chests?|stomachs?|abdomens?|shoulders?|waists?|passionate\w*|at length|repeatedly|several times|lies?|lying|lays?|laying|beds?|couch|sofa|laps?|on top"
    r"|caress\w*|lick\w*|bit(?:es?|ing)|undress\w*|shirtless|tongues?|in (?:a|the|the back of an?|the back ?seat of an?) (?:\w+ )?car|proposition\w*)\b")
_BESIDE_SEX = re.compile(r"\b(?:during|while having|after|before) sex\b|\bin a sexual \w+|\bsexually suggestive\b|\bsexual (?:objects?|poses?|situations?)\b")
_NOTHING_ON = re.compile(r"\b(?:nude|naked|topless|unclothed)\b")
_IN_A_BODY = r"(?:heads?|skulls?|arms?|hands?|legs?|knees?|foot|feet|shoes?|chests?|backs?|bod(?:y|ies)|shoulders?|necks?|eyes?|faces?|teeth|him|her|them)"
_SOMEBODY = r"(?:m[ae]n|wom[ae]n|person|people|boys?|girls?|child(?:ren)?|teen\w*|him|her|them|himself|herself|themselves|someone|somebody|creatures?|soldiers?|zombies?|animals?)"
_CRUEL = re.compile(
    r"\b(?:(?:drill(?:s|ed|ing)?|bores?|boring) (?:[\w']+ ){0,4}?(?:in|into|through) (?:[\w']+ ){0,4}?%s"
    r"|branding irons?|(?:is|are|being|gets?) branded|brand(?:s|ed|ing) (?:an?|the|another|him|her|his|them)"
    r"|nail(?:s|ed|ing)? (?:[\w']+ ){0,4}?(?:hands?|foot|feet|arms?|%s) (?:[\w']+ )?to"
    r"|(?:fingers?|thumbs?|boots?|guns?|kni(?:fe|ves)|foot|feet) (?:[\w']+ ){0,3}?(?:in|into|against|on|inside) (?:[\w']+ ){0,4}?wounds?"
    r"|(?:squeez|pok|step|press|jab|twist)\w* (?:[\w']+ ){0,4}?wounds?|stapl\w+ (?:[\w']+ ){0,4}?(?:wound\w*|skin)|wounds? (?:[\w']+ ){0,3}?stapled"
    r"|brains?(?! (?:damage|waves?|scans?|surger\w+|tumou?rs?|activity|dead|injur\w+))"
    r"|(?:eat|beat|devour|chew)\w* (?:on )?(?:an? |the |another )?(?:corpses?|dead bod(?:y|ies))|bloody (?:dead )?(?:bod(?:y|ies)|corpses?)"
    r"|(?:burn(?:s|ed|t|ing)?|set(?:s|ting)?) alive|%s (?:(?:who|that) )?(?:(?:is|are|being|was|were|gets?) )?(?:(?:seen|shown|visible|caught|set) )?(?:on fire|ablaze)|%s catch(?:es)? (?:on )?fire"
    r"|(?:%s)?(?:'s?|his|her|their|whose) (?:own )?(?:cloth(?:es|ing)|shirts?|robes?|coats?|jackets?|cloaks?|dress|pants?(?: legs?)?|bod(?:y|ies)|arms?|legs?|heads?|faces?|backs?|hair) (?:(?:is|are|catch(?:es)?|being|was|were) )?(?:set )?(?:on fire|ablaze|fire)"
    r"|whip\w* (?:[\w']+ ){0,3}?(?:restrained|bound|tied|chained|shackled)"
    r"|(?:lick|eat)\w* (?:\w+ )?(?:feces|excrement)|tear(?:s|ing)? at (?:his|her|their))\b" % (_IN_A_BODY, _SOMEBODY, _SOMEBODY, _SOMEBODY, _SOMEBODY))
# Filed under immodesty, and more than that.
_NO_LONGER_IMMODEST = re.compile(
    r"\b(?:(?:without|not wearing|isn't wearing|wear(?:s|ing) no|no) (?:any |a )?(?:pants|underwear|bra)|%s [^.;]{0,30}?(?:blurred|(?:partially|barely|partly|hardly) (?:covered|hidden|obscured))"
    r"|(?:blurred|barely covers?|barely covering) [^.;]{0,30}?%s|%s [^.;]{0,20}?(?:visible|seen|shown) through|sides? of (?:[\w']+ ){0,3}?%s|focus\w* (?:[\w']+ ){0,3}?on (?:[\w']+ ){0,3}?%s|pubic"
    r"|(?:remov(?:es?|ing)|tak(?:es?|ing) off|unhook(?:s|ing)?) (?:her|his|a \w+'s|another \w+'s) (?:\w+ )?bra)\b" % ((_BODY,) * 5))
_BY_FORCE = re.compile(r"\b(?:forc(?:es?|ed|ing) (?:[\w']+ ){0,4}?to (?:remove|undress|strip|take)|restrain\w*|handcuff\w*|gagged|bound|tied (?:up|to|down)|chained)\b")
_PUSHED_AGAINST = re.compile(r"\b(?:push|press|rest|bur)\w* (?:[\w']+ ){0,4}?%s\b" % _BODY)

_SMALL = r"(?<!teenage )\b%s\b" % _CHILD
_A = r"(?:(?:an?|the|his|her|their|another|several|two|three|many|some|multiple) )?"
_LISTED = r"(?:%s(?:\w+ )?(?:m[ae]n|wom[ae]n|people|adults?|teenage \w+|animals?|boys?|girls?)(?:, (?:and )?| and ))" % _A
# A grown one and a child, however the sentence puts it: later in a list, by "him" or "her", or by what the act is.
_CHILD_HURT = tuple(re.compile(x) for x in (
    r"\b%s (?:at )?%s+%s(?:\w+ )?%s" % (_HURTS, _LISTED, _A, _SMALL),
    r"%s[^.;]{0,60}?(?:\band |, |\bthen |\bas (?:he|she|they) )(?:\w+ly )?%s (?:him|her|them)\b" % (_SMALL, _HURTS),
    r"%s[^.;]{0,60}?\b(?:under ?water|under the water|choke ?hold|by (?:the|his|her) (?:throat|neck)|(?:set )?on fire)\b" % _SMALL,
    r"\b(?:shoots?|shooting|fires?|firing) (?:[\w']+ ){0,3}?(?:at|towards?) %s(?:\w+ )?%s" % (_A, _SMALL), r"\b(?:eats?|eating|devours?) %s(?:\w+ )?%s(?!')" % (_A, _SMALL),
    r"%s[^.;]{0,40}?\b(?:it|which|that) burns (?:him|her|them)\b" % _SMALL,
    r"\b(?:throws?|drops?|push(?:es)?|shoves?) %s(?:\w+ )?%s (?:in|into) (?:[\w']+ ){0,3}?(?:lava|fire|flames|furnace|oven)\b" % (_A, _SMALL),
    r"\binjects? %s(?:\w+ )?%s[^.;]{0,30}?\b(?:drugs?|tranquili[sz]\w+|sedatives?|poison|substance)\b" % (_A, _SMALL),
    r"\b(?:drown|strangle|choke|poison|burn|suffocate) %s(?:\w+ )?%s" % (_A, _SMALL), r"\bpoison to %s(?:\w+ )?%s" % (_A, _SMALL),
    r"\bsqueez\w+ %s(?:\w+ )?%s's? (?:neck|throat)\b" % (_A, _SMALL), r"\b(?:runs?|ran|drives?|running) over %s(?:\w+ )?%s" % (_A, _SMALL),
    r"\b(?:throws?|threw|shov(?:es?|ing)|push(?:es|ing)?|drops?|toss(?:es)?|knocks?) %s?%s(?:\w+ )?%s[^.;]{0,20}?\b(?:off|out of|over|from|through) (?:of )?(?:an?|the) (?:\w+ )?(?:ledge|window|roof|cliff|building|bridge|balcony|height|stair\w*|boat|train|car|vehicle)\b" % (_LISTED, _A, _SMALL),
    r"\b(?:cut|stab|slash|slic|burn|pierc)\w* %s(?:\w+ )?%s's? \w+" % (_A, _SMALL), r"\b(?:stab|slash)\w*(?: and \w+)? %s(?:\w+ )?%s" % (_A, _SMALL),
    r"\bslam\w* %s(?:\w+ )?%s's? (?:head|face)\b" % (_A, _SMALL), r"\b(?:spank|slap|whip|beat|hit|punch|kick)\w* %s(?:\w+ )?%s's? (?:bottom|abdomen|fingers?|ears?|side|ribs|mouth|nose|groin)\b" % (_A, _SMALL)))
_BY_MISTAKE = re.compile(r"\b(?:accidentally|by accident|snowballs?|(?:water )?balloons?|pillows?|dodgeball|save|saves|rescue\w*)\b")
# "A man flips a boy over and kicks two girls": what stands right behind the "and" is done by whoever the sentence began with.
_AND_THEN_A_CHILD = re.compile(r"^(?:(?:an?|the|two|three|several|some) )?(?:(?!teenage|young)\w+ )?(?:m[ae]n|wom[ae]n|adults?|creatures?|soldiers?|people) (?!and |, )[^.;]*?(?:\band |, |\bthen )(?:\w+ly )?"
                               r"(?:%s and )?%s (?:at )?%s(?:\w+ )?%s" % (_HURTS, _HURTS, _A, _SMALL))
_ANOTHER_STARTS = re.compile(r"\b(?:as|while|when|and|before|after) (?:an?|the|another|two|several|some) (?:\w+ )?(?:boys?|girls?|teen\w*|child(?:ren)?|kids?)\b")


def _a_child_is_hurt(seen):
    """PURE. Does a grown one hurt a child in it, wherever in the sentence the child stands?"""
    for rx in _CHILD_HURT:
        m = rx.search(seen)
        if m and _GROWN.search(seen[:m.start()] + " " + re.split(r"\b%s\b" % _CHILD, m.group(0))[0]) and not _YOUNG_ONE.search(seen[:m.start()]) \
                and not _THING.search(seen[:m.start()]) and not _BY_MISTAKE.search(seen):
            return True
    m = _AND_THEN_A_CHILD.search(seen)
    return bool(m) and not _BY_MISTAKE.search(seen) and not _ANOTHER_STARTS.search(re.sub(r"%s\W*$" % _CHILD, "", m.group(0)))


def _also(sentence, seen, root, young, kisses):
    """PURE. The kinds of FLOOR a sentence has that the single words miss. `young`: somebody young is named anywhere in the
    description. `kisses`: somebody kisses anywhere in it."""
    found, immodest = set(), root == "Nudity & Immodesty"
    # What is filed there is about a body, whatever it is called: somebody young in it is enough. So it is under Sex (2026-12-30:
    # two teenagers who roll around on the floor were two people to look at).
    if young and (immodest or root == "Sex"):
        found.add(YOUNG)
    if young and (kisses or root == "Kissing") and root in ("Kissing", "Sex"):
        # Filed under a kiss, what somebody asks for is a kiss too.
        whole = sentence if root == "Kissing" else seen
        fond, more = bool(_FOND_KISS.search(whole)), bool(_MORE_THAN_A_KISS.search(whole))
        both = _ANY_KISS.search(whole) and _YOUNG_ONE.search(whole) and re.search(r"\b(?:m[ae]n|wom[ae]n|adults?|teachers?)\b", whole)
        if more or both and not fond:
            found.add(YOUNG)
    if _BESIDE_SEX.search(seen):
        found.add(SEX)
    if _NOTHING_ON.search(seen) and _HIT_THERE.search(seen) and not _ART.search(seen) and not (_ANIMAL.search(seen) and not _PERSON.search(seen)):
        found.add(NUDITY)
    if _CRUEL.search(seen):
        found.add(TORTURE)
    if immodest and not _ART.search(seen):
        if _NO_LONGER_IMMODEST.search(seen):
            found.add(NUDITY)
        if _BY_FORCE.search(seen):
            found.add(ASSAULT)
        if _PUSHED_AGAINST.search(seen) and not _HIT_THERE.search(seen):
            found.add(TOUCH)
    if _a_child_is_hurt(seen):
        found.add(CHILD)
    return found


# ---- what is only heard ---------------------------------------------------------------------------------

# VidAngel files a threat, a scream or a remark that no heading names by its leaf alone (vidangel.HEARD), and takes the sound.
# A plain threat, a shot or a fall is for everybody; these are not. Two lists, one a kind.
_HARD_TO_HEAR = re.compile(
    r"\b(?:kill\w*|murder\w*|sho[ot]\w*|stab\w*|die[sd]?|dying|dead|deaths?|hang(?:s|ed|ing)?|hung|execut\w+|exterminat\w*|strangl\w+|drown\w*|behead\w*|crucif\w+"
    r"|massacre\w*|slaughter\w*|slit\w*|gut|lives|heads? off|tak(?:es?|ing) (?:his|her|their|your|my) (?:own )?life|suicid\w*|tortur\w*|sacrific\w*|cannibal\w*|(?:eat(?:s|ing|en)?|ate) (?:(?!with |for |at |food |some |candy )[\w']+ ){0,4}?(?:%s|it|kids?|animals?|bab(?:y|ies)|young|hands?|heads?|alive|lady|insects?)|suck\w* (?:\w+ ){0,3}?blood"
    r"|skin(?:s|ned|ning)?|scalp\w*|castrat\w*|neuter\w*|genital\w*|testicles|tongues?|throats?|organs?|kidneys?|livers?|hearts? out|fallopian \w+|teeth|limbs?|skulls?|blood\w*|bleed\w*"
    r"|burn\w*|on fire|whip(?:s|ped|ping)?|nail(?:s|ed)|electrocut\w*|to pieces|into pieces|sever(?:s|ed|ing)?|amputat\w*|mutilat\w*|dismember\w*|carv(?:es?|ed|ing)|stapl\w+|windpipe|noose|firing squad|chok(?:es?|ed|ing)|acid|trampl\w*|split\w* (?:[\w']+ ){0,3}?head|heads? on|cut(?:s|ting)? (?:\w+ ){0,3}?(?:off|out|up|open)"
    r"|(?:rip|tear|bit|bite)\w* (?:\w+ ){0,4}?(?:off|out|apart)|crack\w* open)\b" % _SOMEBODY, re.I)
_CRUDE_TO_HEAR = re.compile(
    r"\b(?:condoms?|prophylactics?|genital\w*|penis\w*|vagina\w*|during sex|wombs?|rect(?:um|al)\w*|(?:in|up|into|out of) (?:\w+ ){0,3}?(?:behinds?|buttocks|butts?|bottoms?|anus)|tampons?|cavity search\w*"
    r"|bikini wax\w*|toilet bab\w+|(?:baby|child|fetus)\b[^.;]*\b(?:down (?:a|the) toilet|toilet)|bleed\w* to death|feces|excrement|human flesh|flesh of|enemas?|colonics?|circumcis\w*|catheters?"
    r"|methods? of (?:\w+ ){0,3}?suicide|suicide method\w*|(?:specific )?methods? for (?:\w+ ){0,3}?suicide|suicide\b[^.;]*\bmethod|details? of (?:[\w']+ ){0,3}?suicide|how (?:\w+ ){0,3}?(?:killed|hanged|hung|shot) (?:him|her|them)sel\w+"
    r"|(?:tell|ask|urg|encourag)\w* (?:[\w']+ ){0,4}?to (?:commit suicide|(?:kill|hang|shoot|drown|cut) (?:him|her|them)sel\w+))\b", re.I)


def heard(description, violent):
    """PURE. The mildest level that lets it be heard, for a mark of the sound alone under no heading: `violent` for one of violence,
    else some other talk. "G", "PG" or "PG-13"; None where nobody wrote what it is."""
    said = str(description or "").replace("\u2019", "'")
    if not said.strip():
        return None
    if violent:
        return "PG" if _HARD_TO_HEAR.search(said) else "G"
    return "PG-13" if _CRUDE_TO_HEAR.search(said) else "PG"


def floor(tag):
    """PURE. The kinds of FLOOR one moment's description has, in FLOOR's order: () for none. Any of
    them is filtered at every level."""
    root = str(tag.get("root") or "").strip() if isinstance(tag, dict) else ""
    leaf = _leaf(tag)
    sexual = root in ("Sex", "Nudity & Immodesty", "Kissing")
    found = set()
    said = sentences(tag.get("description") if isinstance(tag, dict) else "")
    # Asked of the whole description (2026-12-29): the next sentence says "her" or "he". That it may be about somebody
    # grown does not matter, in doubt it is filtered.
    young = any(_YOUNG_ONE.search(s) for s in said)
    kisses = any(_ANY_KISS.search(s) for s in said)
    for sentence in said:
        seen, told = parts(sentence)
        art, machine = bool(_ART.search(seen)), bool(_MACHINE.search(seen))
        unnamed = young and not _YOUNG_ONE.search(sentence)
        found |= _also(sentence, seen, root, young, kisses)
        kicked = bool(_HIT_THERE.search(seen))
        beast = bool(_ANIMAL.search(seen)) and not _PERSON.search(seen)
        if seen.strip() and not told and (root, leaf) in _FILED:
            found.add(_FILED[(root, leaf)])
        # A statue is not a person, but what it is shown doing is an act all the same.
        if not (art or beast or kicked) and (_NUDE.search(seen) or _PART_SEEN.search(seen)) \
                and not (_COVERED.search(seen) and not _BARE.search(seen)):
            found.add(NUDITY)
        if _SEX_ACT.search(_AFTER.sub(" ", seen)) or (sexual and _MOAN.search(seen)) or _PORN.search(seen):
            found.add(SEX)
        if _TOUCH.search(seen) and not (kicked or beast):
            found.add(TOUCH)
        if _ASSAULT.search(seen):
            found.add(ASSAULT)
        if not machine and (root == "Gore" or not art and (_GORE.search(seen) or _WOUND.search(seen))):
            found.add(GORE)
        if _TORTURE.search(seen):
            found.add(TORTURE)
        if _DRUGS.search(seen) and not _MEDICAL.search(seen):
            found.add(DRUGS)
        if _hurts_a_child(seen):
            found.add(CHILD)
        if young:
            body = seen + " " + told if sexual else re.sub(r"\bchest is \w+", " ", seen) if unnamed else seen
            if _BODY_OF_YOUNG.search(body) or _GIRL_SWIMS.search(body) or _NUDE.search(body) and not kicked or (_PART_SEEN.search(seen) and not kicked) \
                    or (sexual and (_BED.search(seen) or _ON_TOP.search(seen) and root == "Sex")) \
                    or (_ADULT_KISS.search(seen) and not _CHASTE.search(seen)) \
                    or (unnamed and sexual and re.search(_KISS, seen) and not _CHASTE.search(seen) and (root == "Sex" or _KISS_OF_ONE.search(seen))):
                found.add(YOUNG)
    return tuple(k for k in FLOOR if k in found)


def grade(tag):
    """PURE. The mildest edition the moment may stay in ("G", "PG", "PG-13"), "R" where it is filtered
    at all three, None where nothing here can say and the category's own rule holds."""
    if not isinstance(tag, dict) or tag.get("mapped_to") not in _SCENES:
        return None
    return "R" if floor(tag) else None
