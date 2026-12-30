#!/usr/bin/python3
"""shotlevel.py: may a gunshot of this scene be heard as it is? One answer for PG-13, one for PG, by the sentence of the list.

Behind a black screen a shot is the film's own ("own"), a soft one far off ("soft") or another sound ("other"). What the
switch "Gunshots" does on Trust. At PG-13 a scene keeps its own shot unless it is ultra violent; PG asks for itself what it
may let one hear. G never asks: always another sound. A blast goes with the shots.

ULTRA VIOLENT is more than graphic: a head, face or throat that is hit, a body that comes apart, somebody killed who cannot
defend himself, one person shot again and again, blood that sprays or covers, somebody burning, a child that is hurt,
somebody who shoots himself. A man who is shot and bleeds is not.

Rules, no learning: the measure is a short list, and what it names stands in the sentence. The heading helps where the
sentence says little: a hit in the head under "non-graphic" is shown from far off. In doubt PG-13 keeps the shot, unless the
heading is gore, and PG makes it soft."""
import re

OWN, SOFT, OTHER = "own", "soft", "other"
LEVELS = ("PG", "PG-13")

_FOLK = r"(?:m[ae]n|wom[ae]n|persons?|people|guards?|soldiers?|officers?|policem[ae]n|cops?|civilians?|victims?|crowds?|somebody|someone|driver|pilot|cowboys?|guys?|corpses?|bod(?:y|ies)|zombies?|undead|figures?|passengers?|gunm[ae]n|robbers?|assassins?|hostages?|prisoners?|fighters?|warriors?|agents?|bystanders?|him|them|each other|one another)"
_YOUNG = r"(?:(?:teen\w*|young|little|small) )?(?:boys?|girls?|child(?:ren)?|kids?|toddlers?|bab(?:y|ies)|infants?|teen(?:ager)?s?|students?)"
_BEAST = r"(?:creatures?|monsters?|aliens?|animals?|robots?|cyborgs?|androids?|demons?|dinosaurs?|dogs?|horses?|bears?|vampires?|werewol(?:f|ves)|wolf|wolves|cows?|cattle|deer|pigs?|birds?)"
_HEAD = r"(?:heads?|faces?|throats?|necks?|eyes?|mouths?|foreheads?|skulls?|temples?|cheeks?|jaws?|chins?|brains?)"
_PLACE = r"(?:%s|ears?|chests?|torsos?|stomachs?|abdomens?|bell(?:y|ies)|shoulders?|backs?|arms?|hands?|legs?|knees?|thighs?|foot|feet|sides?|ribs?|hips?|butt|buttocks|behinds?|groins?|crotch|wrists?|fingers?|limbs?|bod(?:y|ies)|guts?|hearts?|waists?)" % _HEAD
_A = r"(?:(?:an?|the|another|other|one|two|three|four|five|six|several|multiple|many|some|both|more|numerous|most|few|his|her|their|its|dead|dying|injured|wounded|bloody|masked|armed|naked|old|elderly|group|groups|of|different|unarmed|fellow|male|female|adult|innocent|nude|and|a) )*"
_SHOT = r"(?:shoots?|shooting|guns? down|gunning down|fires? (?:an? |his |her |their )?(?:\w+ ){0,2}(?:into|through))"


def _rx(words):
    return re.compile(words, re.I)


_IS_SHOT = _rx(r"\b(?:(?:is|are|gets?|getting|being|been|was|were) (?:\w+,? ){0,4}?(?:shot|gunned down)|as (?:he|she|they) (?:is|are) shot|shown shot)\b(?! (?:at|down (?:from|out))\b)")
_PLAY = _rx(r"\b(?:toy|(?<!point.)blanks?|paint ?balls?|water guns?|squirt guns?|bb guns?|nerf|lasers?|energy|blasters?|ray guns?|phasers?|beams?|video ?game|puppets?|silhouettes?|mannequins?|dumm(?:y|ies)|dolls?|fake|pretend\w*|drawing|cartoon|"
            r"tranquili[sz]\w*|stun|ooze|slime|confetti|animated|commercial|rehears\w*|target practice)\b")
_NOT_REAL = _rx(r"\b(?:fake|pretend\w*|toys?|puppets?|mannequins?|dumm(?:y|ies)|dolls?|video ?game|drawing|cartoon|props?|movie|blanks|paint ?balls?|bb guns?|nerf|tranquili[sz]\w*)\b")
_SELF = _rx(r"\bshoots? (?:himself|herself|themselves|itself)\b|\bshot (?:himself|herself|themselves)\b|\bshooting (?:himself|herself|themselves)\b|\b(?:commits?|committing) suicide\b|\bblows? (?:himself|herself|themselves) up\b")
_AGAIN = _rx(r"\b(?:several|multiple|many|numerous|three|four|five|six|countless|a number of) times\b|\brepeatedly\b|\bover and over\b|\bagain and again\b|\ball over (?:his|her|their|the) bod(?:y|ies)\b|\bminiguns?\b|\briddled?\b|\bin (?:several|multiple|many) places\b")
_BLOODY = r"(?:blood|gore|brain matter|brains)"
_SPRAY = _rx(r"\b%s\b[^.;]*\b(?:spr[ae]y\w*|splat\w*|spat\w*|spurt\w*|squirt\w*|gush\w*|pour\w*|burst\w*|fl(?:y|ies|ying)|shoots? out|splash\w*|explod\w*|walls?|windows?|windshields?|mirrors?|everywhere|pools?)\b|"
             r"\b(?:spr[ae]y\w*|splat\w*|spat\w*|spurt\w*|pools?|puddles?|gush\w*|bursts?|mist|clouds?|splash\w*) (?:of |with |in )?(?:\w+ ){0,2}%s\b|\bcovered (?:in|with) (?:\w+ ){0,2}%s\b|\bsoaked (?:in|with) blood\b|\bblood (?:mixes|covers)\b"
             r"|\bbloodbath\b" % (_BLOODY, _BLOODY, _BLOODY))
_APART = _rx(r"\b(?:flesh|brains?|brain matter|intestines|entrails|innards|guts|organs?|body parts?|severed|dismember\w*|decapitat\w*|beheads?|beheaded|headless|disembowel\w*|torn apart|to pieces|into pieces|in half|limbs? (?:is|are|fly|flies|flying))\b|"
             r"\b(?:head|face|skull|arms?|legs?|hand|eyeball|body|bodies|chest|torso)\b(?: is| are)? (?:explod\w*|burst\w*|blown (?:off|apart|up)|blows? (?:off|up)|shot off|comes? off)|\b(?:blow|shoot|cut|chop|slic|rip|tear)\w* (?:off )?(?:his|her|an?|the|another|\w+'s) (?:[\w']+ )?"
             r"(?:head|face|arm|leg|hand|foot|limb|fingers?) off\b|\bpart of (?:his|her) \w+ (?:to fall|falls) off\b|\bhalf of (?:his|her) (?:head|face)\b")
_BURNS = _rx(r"\b(?:on fire|engulfed (?:in|by) (?:\w+ )?(?:flames?|fire)|in flames|burning|burn(?:s|ed|t)? (?:alive|to death)|flame ?throwers?|with fire|(?:catch|catches|caught) (?:on )?fire|burned (?:faces?|bod(?:y|ies)|by)|set(?:s|ting)? (?:fire to|(?:\w+ ){1,4}on fire))\b")
_THING_BURNS = _rx(r"\b(?:burning|flaming) (?:\w+ )?(?:car|vehicle|building|house|truck|plane|aircraft|ship|tank|helicopter|wreck\w*|debris|city|village|bus|train)\b|"
                   r"\b(?:car|vehicle|building|house|truck|plane|aircraft|ship|tank|helicopter|city|village|bus|train|boat|room|tree|trees|object|clothes)s? (?:is|are|that is|which is|bursts?|explodes?|crashes) (?:and )?(?:\w+ )?(?:on fire|burning|in(?:to)? flames|engulfed in (?:flames|fire))\b")
_HELPLESS = _rx(r"\b(?:kneel\w*|on (?:his|her|their) knees|begs?|begging|tied|bound|handcuffed|chained|restrained|gagged|blindfolded|execut\w*|unarmed|helpless|sleeping|asleep|in bed|while (?:they|he|she) sleeps?|drag\w* (?:[\w']+ ){1,4}?behind|in (?:his|her|their|a) (?:sleep|bed)|firing squad|massacre\w*|hostages?|prisoners?|surrender\w*|"
                r"torture\w*|hands (?:up|raised|in the air|behind)|wounded m[ae]n|injured m[ae]n|(?:try|tries|trying|attempt\w*) to (?:run|flee|escape|crawl)|r[ua]n(?:s|ning)? away|fle(?:e|es|eing)|crawl\w*|(?:lying|lies|laying|lays) (?:on|in) (?:the|a|his|her) (?:ground|floor|bed|street)|"
                r"held (?:down|captive|hostage))\b")
_CUT = _rx(r"\b(?:slits?|slic\w+|cuts?|slash\w*|stab\w*|impal\w*)\b[^.;]*\b(?:throats?|necks?|faces?|heads?|eyes?)\b")
_BLAST = _rx(r"\b(?:explo(?:d|si)\w*|bombs?|blown? up|blows? up|detonat\w*|grenades?|artillery|missiles?|rockets?)\b")
_IN_IT = _rx(r"\b(?:%s%s|%s%s)\b[^.;]*\b(?:explod\w*|blown? up|blows? up|(?:inside|in) (?:it|an?|the) (?:\w+ ){0,3}?(?:as|when) (?:it|the))\b|\bexplod\w* (?:\w+ ){0,3}?with (?:an? |the )?(?:\w+ )?(?:%s|%s) (?:in|inside|on)\b|"
             r"\b(?:on|near|under|next to|beside|kill\w*|injur\w*|hurt\w*|wound\w*) (?:%s)(?:%s|%s)\b[^.;]*\bexplod\w*|\bexplo\w*[^.;]*\b(?:kill|injur|wound|burn|maim)\w*\b" % (_A, _FOLK, _A, _YOUNG, _FOLK, _YOUNG, _A, _FOLK, _YOUNG))
_YOUNG_IN_IT = _rx(r"\b(?:in|inside|with|on|near|engulf\w*|kill\w*|injur\w*|hurt\w*|wound\w*|burn\w*) (?:[\w']+,? ){0,6}?%s\b|\b%s\b[^.;]*\b(?:explodes?|inside|killed|injured|hurt|wounded|burned|caught|engulfed|(?:in|on) (?:it|an?|the) (?:\w+ ){1,3}?(?:as|when|that|which))\b" % (_YOUNG, _YOUNG))
_THROWN = _rx(r"\b(?:knock|throw|thrown|send|sent|blast|propel|push|launch|fling|flung|toss|blown? (?:back|through|away|off|into|over)|fall|fell|caus|hit|shower|duck|run|jump|roll|caught)\w*\b")
_MILD_HEADS = ("Non-graphic Violence", "Violence, sound only", "Other marked talk", "", None)


def _sentences(text):
    return [s for s in re.split(r"(?<=[.!?])\s+", str(text or "").replace("\u200b", "").strip()) if s]


def _who(kind):
    """The one who is hit: "shoots <kind> ...", "<kind> is shot", "bullets hit <kind>". Not who is only shot at."""
    if kind == _FOLK:               # "shoots her in the leg", "shoots one in the head and two in the chest"
        kind = r"(?:%s|(?:her|another|others|one|two|three|the (?:other|first|second))(?=[.,;]| (?:in|with|as|and|dead|down|again|twice|repeatedly|several|multiple|while|when|from|through|to)\b|$))" % _FOLK
    return _rx(r"\b%s (?!at\b)(?:down |and \w+ )?%s%s\b(?!'s? (?:car|motorcycle|bike|jet|plane|vehicle|gun|hat|phone|tank|truck|armor|shield|weapon|house|window|door|helicopter|boat|ship))|\b%s\b(?:(?! who\b)[^.;,]){0,60}?%s|"
               r"\bshoot(?:s|ing)? (?:[\w ]+ and )%s%s (?:in|through)\b" % (_SHOT, _A, kind, kind, _IS_SHOT.pattern, _A, kind))


_HITS = dict((k, _who(v)) for k, v in (("folk", _FOLK), ("young", _YOUNG), ("beast", _BEAST)))
_AT_YOUNG = _rx(r"\b%s (?:is|are|being|gets?) (?:shot|fired) at\b|\b(?:shoot\w*|fir(?:es?|ing)|aims?|points?)\b[^.;]*\b(?:at|towards?) %s%s\b" % (_YOUNG, _A, _YOUNG))
_WHERE = _rx(r"\b(?:in|through|into|to|on|across) (?:both |all )?(?:the |his |her |their |its |an? |each other's |[\w]+'s? )?(?:\w+ (?:of (?:the|his|her) )?)?%s\b|'s %s\b" % (_PLACE, _PLACE))
_AT_THE_HEAD = _rx(r"\b(?:in|through|into|to|under|between) (?:(?:both|all|the|his|her|their|its|an?|each other's|[\w]+'s?|and|or|of|top|front|middle|left|right|upper|lower|%s),? ){0,8}?%s\b" % (_PLACE, _HEAD))
_PET = r"(?:animals?|dogs?|horses?|bears?|wolf|wolves|cows?|cattle|deer|pigs?|birds?)"
_MASS = _rx(r"\bmow\w* down\b|\bone (?:after another|by one)\b|\bdozens of\b|\bcrowds?\b|\bmass (?:shooting|murder|execution)\b")
_BY_IT = _rx(r"\b(?:kill|injur|wound|hurt|harm|maim)\w* (?:by|in|from|when|as) [^.;]*\bexplo\w*|\b(?:kill|injur|wound|hurt|harm|maim)\w*[^.;]*\bexplo\w*|\bexplo\w*[^.;]* (?:in|on|inside|against|near) (?:an? |the )?(?:%s|%s)('s \w+)?\b" % (_FOLK, _BEAST))
_SHOOTS_SOMEBODY = _rx(r"\b(?:shoot|shoots|shooting)\b(?! at\b)(?:(?! at\b| towards?\b)[^.;]){0,60}?\b(?:%s|%s)\b" % (_FOLK, _BEAST))
_A_THING = _rx(r"\b(?:guns?|cannons?|flares?|rockets?|missiles?|arrows?|vehicles?|cars?|trucks?|bus|jets?|planes?|airplanes?|aircraft|helicopters?|ships?|boats?|tanks?|spaceships?|drones?|windows?|doors?|tires?|"
                r"bottles?|cans?|targets?|locks?|walls?|lights?|cameras?|bullets?|darts?|beams?|motorcycles?|trains?|signs?|scenes?|video|film|movie|footage|shot (?:out of|from|into the air)) (?:[\w']+ ){0,3}?(?:is|are|being|gets?|was|were) (?:\w+ ){0,2}?shot\b|\bshot (?:out of|from|into the air)\b")
_HARMED = _rx(r"\b(?:kill|injur|wound|hurt|harm|maim|impal|pierc|dies|dead|die)\w*\b")
_FLESH = _BEAST.replace("robots?|cyborgs?|androids?|", "")
_BURSTS = _rx(r"\b(?:%s|%s|he|she|they) (?:(?:then|and|suddenly|also) )?(?:is shown |is seen |are shown |are seen )?(?:explod(?:es?|ing)|bursts?|blows? up|(?:is|are) (?:blown up|blown to))\b|\bexplod\w* in(?:side)? (?:his|her|the|a \w+'s) (?:hand|mouth|chest|stomach|lap|body)\b|"
              r"\b(?:%s|%s)\b[^.;]*\b(?:causing|making|and) (?:him|her|them)(?:self|selves)? (?:to )?(?:explod|burst|blow up)\w*" % (_FOLK, _FLESH, _FOLK, _FLESH))
_FROM_IT = _rx(r"\b(?:engulf\w*|incinerat\w*|vapori[sz]\w*|caught in|consumed|hit by|killed|on a grenade)\b")
_GUNFIRE = _rx(r"\b(?:gun ?fire|gunshots?|bullets?|shots?|rounds?) (?:\w+ )?(?:kill|hit|strike|pierc|wound|injur)\w* |\b(?:killed|hit|struck|wounded|injured|pierced|die|dies) (?:[\w-]+ ){0,4}?(?:by|from|with|in) (?:\w+ ){0,3}?(?:gun ?fire|gunshots?|bullets?|shots?|rounds?)\b")
_A_CROWD = _rx(r"\b(?:shoots?|shooting|down) (?:down )?(?:several|multiple|many|some|numerous|two|three|four|five|six|a group|groups?|men|women|people|them|soldiers|other)\b|\b(?:several|multiple|many|numerous|two|three|four|five|six|men|women|people|they|soldiers) (?:\w+ ){0,3}?are (?:\w+ ){0,2}?(?:shot|gunned)")


def read(text, heading=None):
    """PURE. (how strong, why) of one entry in which something is fired or explodes: "a" nobody is hurt by it, "b" somebody is
    hit and no more is told, "c" cruel for a child's film and not ultra violent, "d" ultra violent."""
    mild, gore = heading in _MILD_HEADS, heading == "Gore"
    if gore and not _NOT_REAL.search(str(text)):
        return ("d", "the heading is gore")
    hit = folk = head = False
    worst = []
    for s in _sentences(text):
        play = (_PLAY if mild else _NOT_REAL).search(s) and not re.search(r"\blaser[- ](?:controlled|guided|sight\w*)\b", s, re.I)
        fires = re.search(r"\bsho(?:o)?t\w*|\bfir(?:es?|ing)\b|\bgun", s, re.I)
        young, he, beast = (bool(_HITS[k].search(s)) and not play for k in ("young", "folk", "beast"))
        # Whoever the lists call by a trade: what is shot and is no thing and no animal is somebody.
        he = he or bool(_IS_SHOT.search(s)) and not (play or young or beast or _A_THING.search(s))
        if _SELF.search(s) and not play:
            worst.append(("c" if mild and re.search(r"\baccident\w*|\bunintention\w*", s, re.I) else "d", "somebody shoots himself"))
        if young:
            worst.append(("d", "a child is shot"))
        elif _AT_YOUNG.search(s) and not play:
            worst.append(("c", "a child is shot at"))
        if _BLAST.search(s) and _YOUNG_IN_IT.search(s) and not re.search(r"\bcaus\w+|\bknock\w*|\bthrow\w*|\bsends?\b|\bmakes?\b|\bpush\w*|\bshoots?\b", s, re.I):
            worst.append(("d", "a child in a blast"))
        if he:
            folk = True
            at_head, again = bool(_AT_THE_HEAD.search(s)), bool(_AGAIN.search(s))
            if at_head and not mild:
                worst.append(("d", "a head is hit"))
            if again and not mild:
                worst.append(("d", "shot again and again"))
            elif again and _A_CROWD.search(s):
                worst.append(("c", "many are shot again and again"))
            if not mild and _MASS.search(s):
                worst.append(("d", "many are shot down"))
            if _HELPLESS.search(s):
                worst.append(("c" if mild else "d", "somebody who cannot defend himself"))
            hit = hit or bool(_WHERE.search(s)) or not mild or not re.search(
                r"\b(?:shoots?|shooting|down) (?:down )?(?:(?:a group|groups?|several|multiple|many|some|numerous|three|four|five|six|other)\b|men\b|people\b)|(?:^|\band )(?:men|women|people|soldiers|guards|(?:\w+ )?men and women)\b[^.;]{0,30}?\b(?:is|are|get)\b|\b(?:several|multiple|many|numerous|three|four|five|six|group of|some) (?:\w+ ){0,3}?(?:is|are|get)\b", s, re.I)
        if beast:
            if not mild and re.search(r"\b%s\b" % _PET, s, re.I) and (_AGAIN.search(s) or re.search(r"\bblood", str(text), re.I)):
                worst.append(("c", "an animal bleeds"))
            hit = hit or not mild or bool(re.search(r"\b(?:animals?|dogs?|horses?|bears?)\b", s, re.I))
        if _BLAST.search(s) and not play:
            hurt = _IN_IT.search(s) or _BY_IT.search(s)
            if not mild and _FROM_IT.search(s) and re.search(r"\b(?:%s|%s)\b" % (_FOLK, _BEAST), s, re.I):
                hit = True
            if hurt and re.search(r"\b(?:%s|%s)\b" % (_FOLK, _BEAST), s, re.I) and (not _THROWN.search(s) or _HARMED.search(s)):
                hit = True
            if _BURSTS.search(s):
                worst.append(("c" if mild else "d", "a body comes apart"))
            if not mild and _HARMED.search(s) and re.search(r"\bimpal\w*|\bpierc\w*", s, re.I):
                worst.append(("d", "somebody is impaled"))
        if _BURNS.search(s) and re.search(r"\b(?:%s|%s|his|he|her|she%s)\b" % (_FOLK, _YOUNG, "|" + _BEAST if gore else ""), s, re.I) and not (_THING_BURNS.search(s) and not re.search(r"\bclothes\b", s, re.I)):
            worst.append(("c" if mild else "d", "somebody burns"))
        if _CUT.search(s) and not mild:
            worst.append(("d", "a head or a throat is cut"))
        elif re.search(r"\b(?:slits?|cuts?|slic\w+|slash\w*|stab\w*)\b[^.;]*\bthroats?\b", s, re.I):
            worst.append(("c", "a throat is cut"))
        if _GUNFIRE.search(s) and re.search(r"\b%s\b" % _FOLK, s, re.I) and not play:
            hit = True
        if not mild and not play and not hit and _SHOOTS_SOMEBODY.search(s):
            hit = True
        if _APART.search(s) and not play and (re.search(r"\b(?:%s|%s)\b" % (_FOLK, _YOUNG), s, re.I) or not re.search(r"\brobot\w*\b", s, re.I)):
            worst.append(("c" if mild else "d", "a body comes apart"))
        if _SPRAY.search(s):
            worst.append(("d" if not mild and (folk or gore or not re.search(r"\b%s\b" % _BEAST, str(text), re.I) or re.search(r"\b(?:%s|%s)\b" % (_FOLK, _YOUNG), re.sub(r"\b%s%s (?=shoot)" % (_A, _FOLK), "", s), re.I)) else "b", "blood sprays"))
        if fires and re.search(r"\bblood", s, re.I) and not mild:
            hit = True
    if worst:
        got = max(worst)
        if got[0] != "b":
            return got
        hit = True
    if hit:
        return ("b", "somebody is hit")
    beings = re.search(r"\b(?:%s|%s)\b" % (_FOLK, _BEAST), str(text), re.I) and not _NOT_REAL.search(str(text))
    if mild or not beings or (_BLAST.search(str(text)) and _THROWN.search(str(text)) and not re.search(r"\bblood|\bwound", str(text), re.I)):
        return ("a", "nobody is hurt by it")
    return ("b", "the heading is graphic")


_FIRES = _rx(r"\bshoot|\bshots?\b|gun|explo|\bbomb|\bblow|\bdetonat|\bfir(?:e|es|ed|ing)\b|\brifle|\bpistol|\bcannon|\bgrenade|\bmissile|\brocket")
_SAYS = {"a": {"PG-13": OWN, "PG": OWN}, "b": {"PG-13": OWN, "PG": SOFT}, "c": {"PG-13": OWN, "PG": OTHER}, "d": {"PG-13": SOFT, "PG": OTHER}}


def answers(text, heading=None):
    """PURE. {"PG-13": own|soft, "PG": own|soft|other} for one entry."""
    return dict(_SAYS[read(text, heading)[0]])


def of(moment):
    """PURE. The same for one moment of a film's map: each of its descriptions in which something goes off, and the strictest
    of them for each level. What tells of nothing: PG-13 keeps the shot unless the heading is gore, PG makes it soft."""
    label, tag = moment.get("label"), moment.get("vidangel")
    said = [t for t in (tag if isinstance(tag, dict) else {}).get("descriptions") or [] if isinstance(t, str) and _FIRES.search(t)]
    all_ = [answers(t, label) for t in said] or [{"PG-13": SOFT if label == "Gore" else OWN, "PG": OTHER if label == "Gore" else SOFT}]
    return dict((l, max((a[l] for a in all_), key=(OWN, SOFT, OTHER).index)) for l in LEVELS)
