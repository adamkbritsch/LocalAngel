#!/usr/bin/python3
"""What may still be said of a talk that is silenced for what it SAYS.

VidAngel takes some stretches for a remark (somebody describes an act, or a people) or under a mark that
names no word. Until 2026-12-29 no line of one was shown or said: any of its words may be the one, and a
clean word for each act leaves the talk what it is, since most of it has no listed word at all. So a man
talked into a phone for a minute and nothing was heard, not even that the line was breaking up.

HERE IT IS TURNED ROUND, as levelwords.py does it for the lines of a black screen: a clause is said when
every word of it is known to be harmless IN SUCH A TALK, and is left out otherwise.
  - HARMLESS are everyday words, read one by one. No part of a body but feet and eyes, nothing that is
    eaten, sucked, pumped or hard, no people or colour of skin. A name is known by its capital.
  - _DOUBLE is what harmless words mean together ("she did him", "I'm almost there").
  - THE ACT BECOMES ONE HARMLESS THING, THE SAME ONE THROUGH THE WHOLE TALK, so it can still be followed:
    a foot rub, in a talk that is about feet already a kiss. lineword.py finds the act and words it.
  - What only hangs on something left out goes too ("I'd like that too.").
  - UNDER A MARK WHERE NOTHING WAS FOUND THAT IT MAY BE ABOUT, NOTHING IS SAID. Harmless words mean what
    they like in such a talk, and no list has it all: of 70 lines made up for a trial 16 passed the words
    and what they mean together. Then the marked line is one of those that look harmless, so none is said.
lineword.fit asks this for spoken.py, muteword.py and texttracks.py alike, so a black screen, a voice and
the subtitles say the same. PURE."""
import re

import sillyword

OPEN, CLOSE = sillyword.OPEN, sillyword.CLOSE
HANGS_ON_S = 5.0                # what is said this soon after a line left out may hang on it
RUNS_ON_S = 1.5                 # a sentence runs on into the next caption only if that one follows this soon
APART_S = 20.0                  # a silence this long ends a talk, and the next has its own harmless thing

HARMLESS = frozenset("""
monday tuesday wednesday thursday friday saturday sunday january february march april june july august september october november december
a able about above absolutely accept accident according account across act actor actress actual actually add
address advice afraid after afternoon again against age agent ago agree ahead air airport alive all allow almost
alone along already also although always am an and angry another answer any anybody anymore anyone anything
anyway anywhere apart apartment apologize appear appointment appreciate approve are area aren't argue around arrange
arrest arrive article as ashamed ask asleep at attack attacker attempt attention aunt away awful awhile
baby back background bad badly bag ballpark bank bar basically bathroom battery be beach bear beat beautiful became
because become been beer before beg began begin behave believe belong besides best bet better between beyond bible
bill bird birth birthday birthright bit blame bless blind block blue board boat book bore boring borrow boss both
bother bought bowl boy boyfriend brain brave bread break breakfast bridge bright bring broke broken brother
brought buddy build building built burger burn bus business busy but buy by bye
cab cake call calm camera camp can can't cancel cannot captain car card care careful carry case cash catch
caught cause celebrate center certain certainly chair champagne chance change character charge charming chase cheap
check cheer chief child children choice choose chore christmas church cigarette circle city class clean clear clerk
clever clock close clothes club coat coffee cold collect college color comfort comfortable comment commit common
commute company complain complete computer concern confess confuse congratulations connect consider contact continue
contract control conversation cook cool cop copy corner correct cost could couldn't count country couple courage
course court cousin cover crash crazy crime cross crowd cry cup curious
dad damage dance danger dangerous dare dark date daughter day dead deal dear death debt decide decision definitely
deny department depend describe deserve desk detail detective diamond did didn't die differ difference different
dinner director disappear disappoint discover discuss disgust divorce do doctor document does doesn't dog dollar
don't done door doubt down downstairs downtown dozen drank draw dream dress drink drive driver driveway drop drove
drunk due dying dumb during duty
each ear early earn easier easily easy edge education effect effort egg eight either elevator eleven else embarrass
emergency empty end enemy engage engine enough entire envelope equal escape especially establish even evening event
ever every everybody everyday everyone everything everywhere evidence evil exact exactly example excellent except
excuse excited exist expect expensive experience expert explain extra eye
fact fair fall false familiar family famous fan fancy far farm fashion father fault favor favorite fear feel
feet fell felt few field fifteen fifth fifty fight figure file film final finally find fine finish fire first fish
five fix flat flew floor flower fly follow food fool foot football for force forever forget forgive forgot forgotten
form former forty forward found four fourth fox free freeze fresh fridge friend friendly frighten from front fruit
full fun funeral funny furniture further future
game garage garbage garden gas gate gather gave general gentleman gentlemen get gift girl girlfriend give given glad
glass glove go god goes gone gonna good goodbye goodness gosh got gotta gotten government grab grand grandfather
grandma grandmother grandpa great green grew ground group grow guard guess guest guilty gun guy
had hadn't half hall hallway hang happen happy hardly has hasn't hat hate have haven't having he headset health hear
heard heart heat heaven heavy hell hello help hers here hero herself hesitate hey hi hid hide high highway hill
him himself hire his history hit hold holiday home homework honest honestly honey honor hope horrible horse hospital
hotel hour house how however hundred hungry hurry hurt husband
i ice idea idiot if ignore imagine immediately important impossible impress include incredible indeed inform
information innocent insist instead insult insurance interest interview into introduce invent invest invite involve
is island isn't it item its itself
jacket jail job join joke judge jump junk just
keep kept key kick kid kill kind kindness king kiss kitchen knew knife knock know known
ladder lady lake lamp land language large last late later laugh laundry law lawn lawyer lazy lead leader league learn
least leave left legal lend less lying lesson let let's letter library license lie life lift light like limit line list
listen little live local lock lonely look lord lose loss lost lot loud love loyal luck lucky lunch
ma'am machine mad made magazine mail main make man manage manager many map mark market marriage marry massage
match matter may maybe me meal mean meant measure medicine meet member memory men mention mercy mess message met
method middle midnight might mile million mind mine minute mirror miss mister mistake mobile model modern mom moment
money month mood moon moral more morning most mother motorcycle mountain move movie much murder music must my myself
name narrow nasty natural near nearly necessary need neighbor neighborhood neither nerve nervous never new news
newspaper next nice night nine no nobody noise none nope nor normal north nose not note nothing notice now nowhere
number nurse
obvious obviously occasion ocean of off offer office officer official often oh ok okay old on once one only onto
open operate opinion opportunity or orange order ordinary original other otherwise ought our ours ourselves out
outfit outside over own owner
pack page paid pain painful paint pair paper pardon parent park part particular partner party pass passenger past
path patient pay peace pen people per perfect perfectly perhaps period permission person personal personality persuade
phase phone photo photograph pick picture piece pilot pink pity place plan plane plate play please plenty pocket
poem point police polite pool poor popular position possible possibly post pound power practice pray prefer prepare
present president press pretend pretty prevent price prince print printer prison private probably problem produce
professional program project promise proof protect proud prove public pull punch punish pure purpose purse
quarter queen question quick quickly quiet quit quite
radio railroad rain raise ran rather reach reaction read ready real reality realize really reason reasonable receive
recent recognize record red refer refuse regret regular relationship relax remain remark remember remind rent repair
repeat reply report reporter reputation request rescue respect responsible rest restaurant result retire return
reward ribs rice rich ridiculous right ring rise risk river road rob rock roll roof room round rude ruin rule run rush
sad safe said sail salad sale same sandwich sat save saw say scare school science score scream sea search season seat
second secret secretary section security see seem seen sell send sense sent sentence separate serious seriously serve
service set settle seven several shake shall shame share she shelf ship shirt shock shoe shop short should shoulder
shouldn't shout show shut shy sick side sign signal silence silent silly silver similar simple since sincerely sing
single sir sister sit situation six skill sky slow small smart smell smile smoke snow so soap sofa soft software sold
soldier some somebody someday somehow someone something sometime sometimes somewhere son song soon sorry sort soul
sound soup south space speak speakerphone special speech speed spell spend spent spoke sport spring square stage
stairs stand star start state station stay steal step still stole stomach stood stop storage store storm story
straight strange stranger street strike string strong student study stuff stupid style subject succeed success such
suddenly suffer sugar suggest suit summer sun supper support suppose sure surely surprise suspect swear sweater
swim system
table take taken talent talk tall tax taxi tea teach teacher team tear technology telephone television tell ten
tennis terrible terrific test than thank that the theater their theirs them themselves then there these they thief
thing think third thirsty thirteen thirty this those though thought thousand threaten three threw through throughout
throw thrown ticket tie till time tip tire tired to today toe together told tomorrow tonight too took top total tour
toward towel town track trade traffic train training travel treasure treat tree trial trip trouble truck true
truly trust truth try turn twelve twenty twice two type
uh um umbrella uncle under understand understood unfortunately unless until unusual up upon upset upstairs us
use used useful usual usually
valley value various very vest victim video view village visit voice vote
wage wait waiter waitress wake walk wall wallet want war warm warn was wash wasn't watch water wave way we wear
weather wedding week weekend weigh weird welcome well went were weren't west what whatever wheel when whenever
where whether which while whisper whistle who whoever whole whom whose why wife will win wind window wine winter
wise wish with within without witness woke woman women won won't wonder wonderful wood word wore work world worry
worse worst worth would wouldn't wow wrap write written wrong wrote
yard yeah year yell yes yesterday yet you young your yours yourself yourselves
ain't y'all ma ya yep yup nah hmm huh ah aw ooh er mm uh-huh hm em
ability acknowledge action advise aim amaze anger approximate assistant assume awake aware balcony become begun being bet boxer buck bullet
bunch capture carpet closet cloud comedian contest cowboy cried customer darkness data daylight deliver destroy diner direct discussion
distance doc doin doing dough dude efficient employee exercise factor fantastic fare fireplace forgiven fortune funnier funniest gang
gangster ghost glance going gold granddad guarantee handsome having her hop humor illegal illusion importance in incident injury
injure intention intercom jury kangaroo location louder loyalty magic medical melt memorize merit miracle mistaken museum neighbour
occurrence odds offend ones oneself online opera operation owe pal pawn pawnshop performer pizza poison possess preservation principle
product progress projection proposal purchase put putting qualify raid rare react realistic reserve response responsibility risky robbery
route scene seldom selfish sensible separation shadow shoot shot shotgun sight significant solve someplace specific sponsor statement
stolen strength successful sudden sweetheart target tariff taught tech textbook theological toast tomato tragedy tragic transport tried
tries trophy tunnel unclear unfortunate unit unrealistic update using vegetarian vehicle vengeance version victorious visitor visual
weight wiseguy wristwatch yo zillion 'em 'cause cause gimme lemme gotcha dunno kinda sorta
outta wanna ought'a signore senor monsieur
""".split())
# Never said there, whatever they are a form of or whose name they are.
_OUT = frozenset("""
face faces animal animals
hung hanging loaded loads tipped topping tops bottoms bumped banging blows blowing sucks sucker laid lay lays laying
feeling feelings feeler stroke rubbed rubs mounting mounted playing played player lover lovers loving kisser
dick dicky willy willie johnson peter roger woody randy fanny beaver kitty pussycat virginia regina rod cherry
chinese japanese korean vietnamese asian oriental african mexican italian irish polish german french russian spanish
american indian arab arabic muslim jew jewish jews catholic christian hindu gay lesbian queer black blacks white whites
yellow brown colored negro negroes gypsy greek turk turkish cuban latino latina hispanic puerto rican swede dutch
english british scottish welsh turks greeks arabs asians mexicans italians germans russians africans indians
""".split())
# What such a talk is about. A word here says it was found; one that is only unknown says nothing.
_ABOUT = frozenset("""
porn porno pornography penis vagina breast breasts boob boobs tit tits nipple nipples butt butts bottom ass arse anus crotch groin testicle testicles
ball balls nut nuts scrotum clit clitoris orgasm orgasms climax climaxed erection erect hard-on boner horny aroused arouse naked nude topless
strip stripper stripped undress undressed underwear panties bra lingerie thong condom condoms rubber lube lubrication lubricate dildo vibrator toy toys
masturbate masturbating masturbation sex sexy sexual sexually intercourse foreplay blowjob oral anal fellatio rape raped rapist molest molested
virgin whore whores hooker hookers prostitute prostitutes escort pimp slut sluts brothel affair threesome orgy kinky fetish spank spanked
semen sperm cum cumming jizz load throat gag swallow swallowed suck sucked sucking lick licked licking tongue pump pumped pumping drain unzip unzipped
unzipping zipper tight wet moist thrust thrusting penetrate penetration pregnant tease seduce seduced lap grind grinding hump humping
testosterone hormones viagra genitals genital privates pubic pubes hips thighs thigh legs buttocks booty cleavage bust busty chest curves pee piss
gay lesbian homo homosexual queer fag dyke tranny retard retarded cripple crippled midget savage savages race racist racial colored slave slaves
come comes coming came hard harder hardest huge big bigger biggest head bed
immigrant immigrants foreigner foreigners illegals terrorist terrorists ghetto cotton chink spic gook slope slopes jap wetback cracker honky redneck hillbilly
fat fatty fatso ugly mongoloid imbecile
""".split())
# What words that are harmless one by one mean together, or by who it is said to.
_DOUBLE = re.compile("|".join((
    r"(?<!who )\b(?:do|did|does|done|doing) (?:her|him|them|it|us|me|you|this|'em)(?=\W*(?:$|[.!?,\u2026\u2014-])| (?:here|there|now|tonight|again|all|in|on|"
    r"from|with|right|every|for|too|together|last|once|twice|like|until|and|or|then|at|by|back|over|up|so|really|harder|better)\b)",
    r"\b(?:have|had|having|has|want|wants|wanted|need|needs|needed|take|took|get|got) (?:her|him|you|me|them)"
    r"(?: (?:now|so bad|so much|bad|badly|tonight|again|all night|right (?:here|now)))?(?=\W*(?:$|[.!?,\u2026\u2014-]))",
    r"\b(?:want|wants|wanted|need|needs|needed) (?:it|this|that)"
    r"(?: (?:now|so bad|so much|bad|badly|tonight|again|all night|right (?:here|now)))?(?=\W*(?:$|[.!?,\u2026\u2014-]))",
    r"\b(?:get|gets|got|getting|give|gives|gave|giving) (?:some|any|it (?:on|up|off|to|in)|off|with|her (?:some|any)|him (?:some|any))\b",
    r"\b(?:put|puts|putting|stick|shove|slip|slide|take|takes|taking|took|want|wants|like|likes|love|loves) (?:it|that|this|them|him) (?:in|up|out|off|down|all|on|from)\b",
    r"\b(?:in|inside|into|on|on top of|all over|(?<!mess )(?<!messes )(?<!messed )(?<!messing )with|behind|under) (?:me|you|her|him|us|them|each other)(?=\W*(?:$|[.!?,\u2026\u2014-]))(?!, (?:\w+,? ){1,2}(?:and|or)\b)",
    r"\b(?:go|goes|going|gone|went) (?:down|at it|all the way|for it|again)\b", r"\ball the way\b", r"\b(?:go|goes|going|went|be|been|were|was|are|hard|still|'re) at it\b", r"\blov(?:e|es|ed) an?\b",
    r"(?<!stop )(?<!sit )(?<!stay )(?<!wait )(?<!stand )\b(?:almost|nearly|right|just) there\b", r"\bso close\b", r"\bdon't stop\b", r"\blike (?:that|this)(?=\W*$)", r"\bfrom (?:behind|the back)\b",
    r"\bfeel(?:s|ing)?\b[^.?!]* (?:good|nice|great|amazing|so|right|better|you|it|me)\b",
    r"\b(?:i|you|he|she|they|we|who|to|and|really|do|does|did|would|will|'d|'ll|n't) (?:like|likes|liked|love|loves|loved|want|wants) (?:it|that|this|them|to watch)\b(?!')",
    r"\b(?:good|big|bad|naughty|dirty|pretty|little|young) (?:boy|girl)s?\b", r"\b(?:boy|girl)s? (?:who|that|like)\b",
    r"\b(?:big|small|little|short) (?:one|ones|guy|thing|man)\b", r"\bone (?:big|small)\b", r"\bso (?:big|small|good)\b",
    r"\b(?:make|makes|made|making) (?:love|her|him|me|you|it) ?(?:last|scream|beg|happy|feel)?(?=\W*(?:$|[.!?,\u2026\u2014-]))",
    r"(?<!none of )(?<!not )\b(?:her|his|my|your|their) (?:thing|stuff|junk|bottom|back|behind|friend down|little friend|package|business|state|part|parts|piece)\b",
    r"\b(?:play|plays) with\b", r"\bwith (?:men|women|boys|girls|a man|a woman|a boy|a girl|other|another)\b", r"\bup (?:her|his|my|your|their)\b",
    r"\b(?:a|the|any|every|for|of) (?:those|these|you|your|their|them) (?:people|kind)\b", r"\b(?:you|those|these|them) people\b",
    r"\b(?:his|her|their|your) (?:kind|sort)\b", r"\bpiece of (?!(?:%s)?(?:paper|cake|junk|furniture|advice|%s))" % (OPEN, OPEN),
    # Read off 220 lines made up for it, 2026-12-29: half of them passed a list of words alone. No list has them
    # all, which is why a mark nothing was found under keeps all of its lines to itself (clear).
    r"\bknows? how to use\b", r"\bwhat i mean(?=\W*$)", r"\bany way (?:you|he|she|i)\b", r"\breal m[ae]n\b", r"\blike (?:a girl|girls|us|a lady)\b", r"\b(?:all|for) the (?:girls|boys|ladies)\b",
    r"\bwear(?:s|ing)?(?=\W*$)", r"\b(?:my|your|her|his|the) first(?: time)?(?=\W*$)", r"\bround (?:two|three|one)\b", r"\bready for (?:me|you|him|her|us|it|this|more)\b",
    r"\blast(?:s|ed)? (?:a|one|two|three|five|ten|\d+|all|that) (?:minutes?|seconds?|night|long)\b", r"\bup all night\b", r"\bkept (?:me|her|him) up\b", r"\b(?:clothes|shirt|dress|pants|robe)\b",
    r"\bown country\b", r"\bhow (?:they|you people) are\b", r"\bthey(?:'re)? all\b", r"\bmoved in\b", r"\bmarry one\b", r"\bserve (?:them|you|your)\b", r"\bour jobs\b", r"\bman up\b",
    r"\bhad (?:a|his|her|their|my) turn\b", r"\b(?:who's|you're|i'm) next\b", r"\bin line\b", r"\bgood price\b", r"\bget for (?:\w+ )?(?:ten|twenty|fifty|a hundred|\d+)\b", r"\b(?:that|those|the|made) (?:sounds?|noises?)\b",
    r"\bthrough the wall\b", r"\bunder the (?:covers|sheets|table)\b", r"\bhappy to see me\b", r"\bcan't do what\b", r"\bwe'll all\b", r"\bmove(?=\W*$)", r"\bat night(?=\W*$)",
    r"\b(?:do|does|did|doing|done) (?:any|every)thing\b", r"\b(?:do|does|did|done|doing|happens?|happened) to (?:me|you|her|him|them|us|it)\b",
    r"\bfinish(?:es|ed|ing)? (?:me|her|him|you|it|off)\b", r"\b(?:did|didn't|you|he|she|almost|gonna|to) finish(?=\W*$)",
    r"\b(?:had|have|has|having|need|needs|want|wants) (?:any|some|enough|more|none)(?=\W*$| (?:in|since|for|tonight|now|right|so)\b)",
    r"\bget(?:s|ting)? lucky\b", r"\bgot(?:ten)? lucky\b", r"\bscor(?:e|es|ed|ing)\b", r"\b(?:have|has|had|'ve|'s|ever|never|he|she) been with\b",
    r"\b(?:is|was|were|are|be) with (?:half|every|all|a lot|other|so many|somebody|someone|two|three)", r"\bback ?(?:seat|door)\b", r"\bshowers?\b",
    r"\bbedrooms?\b", r"\b(?:keep|keeps|kept|get|gets|got|stay|stays|stayed) (?:it |them )?up(?=\W*(?:$|[.!?,]))", r"\bwhat (?:she|he) said(?=\W*$)",
    r"\bboth ways\b", r"\bother team\b", r"\bon top\b", r"\b(?:put|puts|putting|stick|keep) (?:it|that|this|them) (?:any|some|every)?(?:where|there|here|inside|right)\b",
    r"\bpull(?:s|ed|ing)? (?:out|it|them|that|on)\b", r"\blet(?:s|ting)? (?:him|her|me|you|them|us) in\b", r"\ba sure thing\b",
    r"\b(?:paid|pay|pays|paying) (?:her|him|them|me|you) (?:for|to)\b", r"\bhow much (?:for|is she|is he|are you|do you charge|does she|an hour)\b",
    r"\b(?:by the|for an|for one) hour\b", r"\bmuch an hour\b", r"\bfor (?:the|a|one) night\b", r"\blet me \w+ me\b", r"\bgetting happy\b", r"\b(?:hit|hits|tap|tapped|nail|nailed) (?:that|it|her|him)\b",
    r"\bgo(?:es|ing)? back (?:to )?where\b", r"\bwhere (?:they|you|he|she) (?:came|come|comes|belong|belongs) ?(?:from)?\b", r"\ball (?:look |are |looks )?(?:the same|alike)\b",
    r"\bone of (?:them|those|you|his|theirs)\b", r"\byour (?:mother|mom|momma|mama|mommy|sister|old lady)\b",
    r"\bhad (?:her|him|your|his|my|a|two|three|every) (?:sister|mother|wife|girl|girls|woman|women|men|man|last|right|first|twice|once|there|here|on|in|all)\b",
    r"\b(?:giv(?:e|es|en|ing)|gave) it away\b", r"\bworking (?:girl|woman|boy)s?\b", r"\bworks? (?:the|that|this) (?:street|corner|room)", r"\blight in the\b",
    r"\bhav(?:e|ing) (?:your|my|his|her|our) (?:baby|babies|child|children|kids?)\b", r"\bpleas(?:e|es|ed|ing) (?:a|an|her|him|my|me|your|his|you|every)\b",
    r"\blike a (?:real )?(?:wo)?man\b", r"\b(?:won't|wouldn't|would|will|'d|'ll|never|ever|let me|let you) do that\b", r"\b(?:fell|falls?|slip(?:s|ped)?|came|comes?|popped) (?:right )?out\b",
    r"\b(?:only|barely|just|almost|turned|not even) (?:\w+teen|twelve|twenty|\d+)\b", r"\bold enough\b", r"\bso young\b", r"\bwear(?:s|ing)? (?:any|no|nothing|only|just|it|that|them)\b",
    r"\bsee (?:right )?through\b", r"\ball of (?:you|her|him|me|it|that)\b", r"\b(?:see|sees|saw|seen|show|shows|showed|showing|look at|looked at|looking at) "
    r"(?:me |him |her |us |you )?(?:them|those|it all|everything|yours|mine|his|hers)\b", r"\b(?:those|they|these|they're|are) real(?=\W*$)", r"\bshow (?:me|him|her|us) (?:what|how|your|some)\b",
    r"\bwhat (?:you've|you|she's|he's|she|he|i've) got(?=\W*$)", r"\byour place or\b", r"\bminute man\b", r"\bin (?:my|your|his|her) (?:eyes?|lap|bed|mouth|hands?)\b",
    r"\bclean(?:s|ed|ing)? (?:me|you|her|him|yourself|myself) (?:up|off)\b", r"\bma(?:de|ke|kes|king) (?:a|such a|quite a) mess\b", r"\bwalk(?:ing|ed)? (?:straight|funny|right|again)\b",
    r"\bopen(?:s|ed|ing)? (?:up|wide|them|her|his|your|my)\b", r"\bpacking\b", r"\bsixty[- ]nine\b", r"\b69\b", r"\bshe'?s a (?:good|easy)\b", r"\beasy (?:woman|girl|lady)\b",
)), re.I)
# Harmless with this behind them, and not alone.
_WITH = [(re.compile(p, re.I), to) for p, to in (
    (r"\btouch(?:es|ed|ing)?(?= (?:(?:my|your|his|her|their|another|a|\w+'s) (?:\w+'s |\w+ )?(?:foot|feet|toes?|shoulders?)\b))", "hold"),
    (r"\bcom(?:e|es|ing)(?= (?:home|here|back|over|along|with|to|from|in(?:to)? (?:the|my|your|this) (?:house|room|office|kitchen|car)|"
     r"tomorrow|tonight|today)\b)", "go"),
    (r"\bcame(?= (?:home|here|back|over|along|with|to|from|down from)\b)", "went"),
    (r"\bheads?(?= (?:home|out|over|back|office|start|of the (?:company|department))\b)", "go"),
    (r"\bhands?(?=(?:-| )?(?:me|you|him|her|us|them|over)?(?: (?:that|the|it|this|over|in))\b)", "give"),
    (r"\b(?:hand(?=cannon)|hand(?= cannon))", "big"), (r"\bdouble up\b", "do more"), (r"\bbig (?:city|day|deal|brother|sister|mistake|boss|news|problem|difference)\b", "new day"),
    (r"\b(?:they're|they are|somebody's|someone's|people are|police are|cops are) coming(?=\W*$)", "they go"), (r"\bhow long(?= (?:have|has|had|will|until|ago|did|do|does|is it|before)\b)", "when"),
    (r"\bbad feeling about\b", "bad idea about"), (r"-ass\b", ""),
    (r"\bsleep(?: well| tight)?(?=\W*$)", "rest"), (r"\bpull(?:s|ed|ing)? (?:into|up|over)\b", "drive to"),
    (r"\blong (?:time|day|way|story|ago|trip|drive|night)\b", "good time"), (r"\bhard (?:day|work|time|worker|to (?:believe|say|tell|find|explain))\b", "bad day"),
)]
_SWEARS = frozenset("""retard retarded dickless dickhead fuckhead dumbass jackass smartass shithead dumb-ass fuckin fucking motherfuckin motherfucking goddamn goddamned goddammit god-damn damn damned dammit damnit hell shit
shitty bullshit crap crappy god jesus christ bitch bastard motherfucker asshole""".split())
_ALONE = re.compile(r"(?:the|a|give a|what the|the) $", re.I)      # "what the ...", "shut the ... up"
_WORD = re.compile(r"[A-Za-z][A-Za-z'\u2019]*|\d+")
_MARKED = re.compile("%s([^%s]*)%s" % (OPEN, CLOSE, CLOSE))
_ENDS = re.compile(r"(?:[.!?](?!\.)|--|\u2014)[\"'\u201d\u2019)\]]*\s*$")
_GOES_ON = re.compile(r"^\W*(?:\.\.\.|\u2026|--|[a-z])")
_SENTENCE = re.compile(r"(?<=[.!?])(?<!Mr\.)(?<!Ms\.)(?<!Mrs\.)(?<!Dr\.)(?<!St\.)\s+(?=\S)")
# Where a clause of its own begins inside a sentence: "..., so he hid it", "...; you know".
_WHO = (r"(?:(?:i|you|he|she|it|we|they|there|nobody|somebody|everybody|let's)(?:'(?:m|s|re|ll|ve|d))?|that's|"
        r"(?:that|this)(?= (?:is|was|will|would|can|could|has|had|makes?|means?)\b))")
_CLAUSE = re.compile(r"(?:(?<=[,;:\u2026])|(?<=--)|(?<=\u2014))\s+(?=(?:(?:and|but|so|or|because|then|while|when|if|now) )?%s\s+(?!and\b|or\b)\w)" % _WHO, re.I)
_SEGMENT = re.compile(r"(?<=[,;:])\s+")
_JOINS = frozenset("""and but so or because then while when if a an the of to in on at for with from by as than that which who whose my your his
her their our its is are was were am be not very just like about into any some every no this these those""".split())
_FINITE = re.compile(r"\b(?:%s)\b|(?:n't|'m|'re|'ll|'ve|'d|'s)\b" % "|".join("""am is are was were do does did have has had can could will would
shall should may might must know knew think thought say said see saw want wanted need needed go went get got make made take took give gave
tell told let look looked mean meant believe guess hope love like hate work live hear heard feel felt keep kept leave left call called ask asked
find found put run ran read stop wait sit stay turn try tried hold held bring brought begin lose lost pay paid meet met pick talk talked
walk walked drive drove excuse thank please welcome come came forget remember promise swear listen watch open close hid hide cracked wear
started seems turns happens moves makes gives takes wants needs knows says built wrote spoke sold bought taught caught fought sent spent
stood sat fell grew knew drew flew threw broke woke chose won began drank rang lies stands sits lives works comes goes looks gets""".split()) + r"|\b\w{3,}ed\b", re.I)
_LITTLE = frozenset("""in on at with to for from by of and or but like into over under after before until about as than every all just only not
even maybe probably""".split())
_SAYS_NOTHING = frozenset(("i mean", "you know", "you see", "i guess", "i think", "i said", "he said", "she said", "i know", "let's say"))
_THING = re.compile(r"\b(?:kiss|foot rub|mess(?:es|ed|ing)? with)", re.I)
# It points back: "I like it too", "That's what I want"; not "this technology", which names its thing.
_BACK = re.compile(r"\bit\b(?!['\u2019]s)|\b(?:them|too|either|neither|which|same|there)\b|\b(?:that|this|those|these)(?:'s|'ll|'d)?(?=\W*$|[,.!?]| (?:is|was|are|were|will|"
                   r"would|can|could|does|did|has|had|makes?|feels?|isn't|wasn't|and|or|but|to|for|with|in|on|at|one|ones)\b)|\bthat's\b", re.I)
_ANSWERS = re.compile(r"^(?:what|what's (?:that|this)|who|who's that|why|where|when|how|huh|hey|hello|hi|ok|okay|all right|right|no|nope|sorry|"
                      r"i'm sorry|excuse me|thanks|thank you|wow|sure|listen|look|wait|wait a (?:minute|second)|you know what|good|fine|well|uh|um|i see|"
                      r"never mind|really|please)(?: (?:sir|man|ma'am|no|what|who))*$")

# ---- the act: one harmless thing ------------------------------------------------------------------------
_JOB = re.compile(r"\b(?P<a>(?:an?|some|the|any|another|good|no|my|your|his|their|our|its|every|each|one|free|first|last|next|quick|little|great|best) )?(?P<w>(?:%s)?(?:blow|hand|rim|foot)(?:%s)?[ -]?jobs?|oral(?: sex| pleasure)?|sloppy (?:top|head)|"
                  r"deep throat|lap dances?)\b" % (OPEN, CLOSE), re.I)
_HEAD = re.compile(r"\b(give|gives|giving|gave|given|get|gets|getting|got) (?:(me|you|him|her|us|them|\w+) )?(?:(?:some|good|great) )?head\b(?! (?:start|of|to|on)\b)", re.I)
_FEET = re.compile(r"\b(?:foot|feet|toes?)\b", re.I)
_DONE = re.compile(r"\b(?P<v>kiss(?:es|ed|ing)?|mess(?:es|ed|ing)? with)\b(?: (?P<o>(?:me|you|him|her|us|them|somebody|someone|each other|everybody|anybody)\b|"
                   r"(?:an?|the|my|your|his|her|their|our|some|every|another) (?:(?!%s)\w+ )?(?!%s)\w+(?: of (?:mine|yours|his|hers|ours|theirs))?))?"
                   % (("(?:of|and|or|on|in|at|to|for|with|like|from|by|when|while|if|but|so)\\b",) * 2), re.I)
_BY = r"\b(be|been|being|get|gets|got|getting|is|was|were|are) %s(?:fucked|screwed)%s(?=%s)"
_FORMS = {"": "give", "es": "gives", "ed": "gave", "ing": "giving"}


def job(text, thing):
    """PURE. An act that has a name, as the harmless thing of this talk."""
    def named(m):
        many = m.group("w").lower().endswith("s")
        a = m.group("a") or ""
        if thing == "kiss":
            new = "kisses" if many else "kiss"
        else:
            new = "foot rubs" if many else "foot rub"
        if many:
            a = "" if a.lower() in ("a ", "an ") else a
        elif not a or a.lower() in ("some ", "an "):
            a = "A " if a[:1].isupper() else "a "
        return a + new
    text = _HEAD.sub(lambda m: " ".join(x for x in (m.group(1), m.group(2), "a " + ("kiss" if thing == "kiss" else "foot rub")) if x), text)
    return one_article(_JOB.sub(named, text))


_TWO = re.compile(r"\b(no|my|your|his|their|our|its|every|each|another|some|any|the|an?|[\w']+['\u2019]s|her) an? (?=[a-z])", re.I)
_IS = re.compile(r"(?:it|that|this|he|she|what|there|here|who|where|how|let|everything|nothing|something|everybody|somebody|one)['\u2019]s$", re.I)
_GIVES_HER = re.compile(r"\b(?:giv\w*|gave|get\w*|got|buy\w*|bought|bring\w*|brought|offer\w*|ow\w+|promis\w*|show\w*|want\w*|ask\w*|wish\w*|sen[dt]\w*|call\w*|mak\w+|made|tell\w*|told|was|is|on|for|with|to|of|at) $", re.I)


def one_article(text):
    """PURE. "no a kiss", "my a good time" -> "no kiss", "my good time": what a rule put in brought its own article. "Give her a
    kiss" and "it's a kiss" are right as they are."""
    def put(m):
        word = m.group(1)
        if _IS.match(word) or word.lower() == "her" and _GIVES_HER.search(text[:m.start()]):
            return m.group(0)
        return word + " "
    return _TWO.sub(put, text)


def act(text, raw, thing):
    """PURE. (text, thing): what lineword made of an act done to somebody, said the way this talk says it.
    `raw` is the line as the film has it: a kiss that is the film's own stays."""
    if re.search(r"\bkiss|\bmess(?:es|ed|ing)? with", raw, re.I):
        return text, thing
    got = []

    def put(m):
        said = "kiss" if m.group("v").lower().startswith("kiss") else "mess"
        now = thing or said
        got.append(now)
        end = re.match(r"(?:kiss|mess)(es|ed|ing)?", m.group("v"), re.I).group(1) or ""
        who = m.group("o")
        if now == "rub" and who:
            return "%s %s a foot rub" % (_FORMS[end], who)
        if now == "rub":
            return "%s foot rubs" % _FORMS[end]
        return " ".join(x for x in ("kiss" + end if now == "kiss" else "mess%s with" % end, who) if x)
    text = _DONE.sub(put, text)
    return text, thing or (got[0] if got else None)


# ---- is it harmless ---------------------------------------------------------------------------------------

def _known(word, names):
    """PURE. Is this one word harmless in such a talk? As it stands, or as an everyday form of one that is."""
    w = word.lower().replace("\u2019", "'").strip("'")
    if w in _OUT:
        return False
    if w in HARMLESS or word.isdigit() or word in names:
        return True
    bare = re.sub(r"'(?:s|re|ll|ve|d|m)$", "", w)
    if bare != w:
        return _known(word[:len(bare)], names)
    for end, puts in (("s", ("",)), ("es", ("",)), ("ies", ("y",)), ("ed", ("", "e")), ("ied", ("y",)), ("ing", ("", "e")),
                      ("in'", ("", "e")), ("ly", ("",)), ("er", ("", "e")), ("est", ("", "e"))):
        if w.endswith(end) and len(w) - len(end) >= 3:
            stem = w[:-len(end)]
            if any(stem + p in HARMLESS for p in puts) or len(stem) > 3 and stem[-1] == stem[-2] and stem[:-1] in HARMLESS:
                return True
    return False


def harmless(text, names=frozenset(), given=frozenset()):
    """PURE. Is every word of this text known to be harmless in a talk silenced for what it says, and is there
    no other meaning in how they stand together? A muted word stands between lineword's marks: one that is only
    strong language gets its clean word, one that is of a body or an act does not. `given`: words lineword put there."""
    for m in _MARKED.finditer(text):
        said = m.group(1).lower().split()
        alone = [w for w in said if w not in _SWEARS]
        if alone and not (alone == ["fuck"] and (_ALONE.search(text[:m.start()]) or not _WORD.search(text[:m.start()] + text[m.end():]))):
            return False
    plain = " ".join(_MARKED.sub(" ", text).split())
    if _DOUBLE.search(re.sub(r"\s+([,.!?])", r"\1", plain)):
        return False
    for pattern, to in _WITH:
        plain = pattern.sub(to, plain)
    return all(w.lower() in given or _known(w, names) for w in _WORD.findall(plain))


def _stands(text):
    """PURE. Is what is left of a sentence one by itself? It says something, and does not break off on a small word."""
    words = [w.lower() for w in _WORD.findall(text)]
    while words and words[0] in ("and", "but", "so", "or", "because", "then", "now", "look", "well", "oh", "okay", "no", "yes", "yeah"):
        del words[0]
    return len(words) > 1 and words[-1] not in _JOINS and bool(_FINITE.search(text)) and " ".join(words) not in _SAYS_NOTHING


def _hangs(text):
    """PURE. May this hang on the sentence before it: something in it points back, or it is a piece of one?"""
    words = [w.lower() for w in _WORD.findall(text)]
    return bool(_BACK.search(text)) or not _FINITE.search(text) and (len(words) < 4 or words[0] in _LITTLE or words[0].endswith("ing"))


def _cut(text, names, given=frozenset()):
    """PURE. The clauses of one sentence that may be said, in order ("" where none may). Of a question all or
    nothing: what it asks stands at its end."""
    if harmless(text, names, given):
        return text
    if text.rstrip().rstrip("\"\u201d'").endswith("?"):
        return ""
    kept, whole = [], True
    for clause in _CLAUSE.split(text):
        if not harmless(clause, names, given):
            head = ""
            parts = _SEGMENT.split(clause)
            for i, part in enumerate(parts[:-1]):           # "..., his bag": what is only added goes alone
                longer = (head + " " + part).strip()
                # "between me, you, and ...": a list is not cut.
                if not harmless(longer, names, given) or re.match(r"(?:\w+ ){0,2}\w+,? *(?:and|or)\b", " ".join(parts[i + 1:])):
                    break
                head = longer
            clause, whole = head if _stands(head) else "", False
        elif not _stands(clause) and not (whole and not kept):
            clause = ""
        if clause:
            kept.append(clause)
    kept = " ".join(kept).strip()
    if not _stands(kept):
        return ""
    if _ENDS.search(text):
        kept = re.sub(r"(?:[\s,;:\u2026-]+(?:um|uh|er|and|but|so)\b)*[\s,;:\u2026-]*$", "", kept, flags=re.I)
        kept += "" if _ENDS.search(kept) else "."
    return kept


# ---- a whole talk -------------------------------------------------------------------------------------------

def names_in(texts):
    """PURE. The names of a film: words with a capital in the middle of a sentence and never without one."""
    big, small = set(), set()
    for text in texts:
        for s in _SENTENCE.split(" ".join(str(text or "").replace("\n", " ").split())):
            for i, m in enumerate(_WORD.finditer(s)):
                w = re.sub(r"['\u2019]s$", "", m.group(0))
                if w[:1].islower():
                    small.add(w.lower())
                elif i and not re.search(r"[\"\u201c:-]\s*$", s[:m.start()]):
                    big.add(w)
    return frozenset(w for w in big if w.lower() not in small and w.lower() not in _OUT and len(w) > 1)


def _tells(film, new):
    """PURE. Is this sentence of the film one a talk may have been marked for: the act, a body, a people, or what
    harmless words mean together? `new` is what lineword made of it (None: left out)."""
    if new is None or new != film:
        return True
    for m in _MARKED.finditer(film):
        if any(w not in _SWEARS for w in m.group(1).lower().split()) and not harmless(film):
            return True
    plain = film
    for pattern, to in _WITH:                    # "come home", "a hard day"
        plain = pattern.sub(to, plain)
    words = [w.lower().replace("\u2019", "'") for w in _WORD.findall(plain)]
    return any(w in _ABOUT or w in _OUT for w in words) or bool(_DOUBLE.search(" ".join(_MARKED.sub(" ", film).split())))


def clear(rows, word, fps, names=frozenset(), marks=()):
    """PURE. [[text] a turn] for each of `rows`, in film order: {"turns": the film's own words, a turn each, muted
    ones between lineword's marks, "under": is it silenced for what it says, "start_frame", "end_frame"}. Of
    one that is not, the turns come back as they are: they only tell what the others go on from. `word(sentence,
    row)` is lineword's wording of an act, or None for a sentence it leaves out. "" is a turn nothing is left of.

    `marks` is [(lo, hi)], the frames of each of VidAngel's marks there. UNDER A MARK WHERE NOTHING WAS FOUND THAT IT
    MAY BE ABOUT, NOTHING IS SAID: what it means is then one of the lines that look harmless."""
    told = set()
    units, open_, last = [], None, {}            # a unit: one sentence, over as many captions as it takes
    for i, r in enumerate(rows):
        for t, turn in enumerate(r["turns"]):
            for piece in _SENTENCE.split(" ".join(turn.split())):
                if not _WORD.search(_MARKED.sub("x", piece)):
                    continue
                goes_on = open_ is not None and (len(r["turns"]) == 1 or _GOES_ON.search(piece)) \
                    and r["start_frame"] - open_["end"] <= RUNS_ON_S * fps
                if goes_on:
                    unit = open_
                else:
                    unit = {"at": [], "end": 0}
                    units.append(unit)
                unit["at"].append((i, t, piece))
                unit["end"] = r["end_frame"]
                closed = _ENDS.search(piece)
                if closed:
                    open_ = None if unit is open_ or not goes_on and len(r["turns"]) == 1 else open_
                else:
                    open_ = unit
    out = [[[] for _t in r["turns"]] for r in rows]
    thing, before, gone = None, None, None
    about = {}
    for n, u in enumerate(units):                # which thing: the same for a talk, and a talk ends in a long silence
        first = rows[u["at"][0][0]]
        if before is None or first["start_frame"] - before > APART_S * fps:
            start = n
        about[n], before = start, rows[u["at"][-1][0]]["end_frame"]
    texts = {}
    for n, u in enumerate(units):
        texts.setdefault(about[n], []).append(" ".join(p for _i, _t, p in u["at"]))
    things = {}
    for n, u in enumerate(units):
        talk = about[n]
        said = " ".join(texts[talk])
        if talk not in things:
            named = _JOB.search(said) or _HEAD.search(said)
            things[talk] = "kiss" if _FEET.search(said) else "rub" if named else None
        under = [rows[i]["under"] for i, _t, _p in u["at"]]
        if not any(under):
            for i, t, piece in u["at"]:
                out[i][t].append(piece)
            continue
        worded, lost, was = [], False, " ".join(p for _i, _t, p in u["at"])
        for k, (i, _t, piece) in enumerate(u["at"]):
            then = u["at"][k + 1][2] if k + 1 < len(u["at"]) else ""       # "by" may begin the next caption
            by = _BY % (OPEN, CLOSE, r" by\b" if not then.lower().startswith("by ") else r"\s*$")
            new = re.sub(by, r"\1 messed with", job(piece, "kiss" if things[talk] == "kiss" else "rub"), flags=re.I)
            new = word(new, rows[i])
            if new is None:
                lost = True
                break
            new, things[talk] = act(new, piece, things[talk])
            if new and piece[:1].isupper():
                new = new[:1].upper() + new[1:]
            worded.append(new)
        whole = "" if lost else " ".join(worded)
        if _tells(was, None if lost else whole):
            told.update(i for i, _t, _p in u["at"])
        film = " ".join(p for _i, _t, p in u["at"])
        given = frozenset(w.lower() for w in _WORD.findall(_MARKED.sub(" ", whole))) - frozenset(w.lower() for w in _WORD.findall(film))
        kept = _cut(whole, names, given) if whole else ""
        begins = rows[u["at"][0][0]]["start_frame"]
        plain = " ".join(w.lower() for w in _WORD.findall(_MARKED.sub(" ", kept)))
        if kept and gone is not None and begins - gone <= HANGS_ON_S * fps and not _ANSWERS.match(plain) and not (
                given and _THING.search(kept)) and _hangs(plain):
            continue                             # it hangs on what was left out, and nothing hangs on it
        if kept != whole or not whole:
            gone = u["end"] if not kept or not whole.rstrip(" .!?,\u2026").endswith(kept.rstrip(" .!?,\u2026")) else gone
        else:
            gone = None
        if kept == whole:
            for (i, t, _p), new in zip(u["at"], worded):
                out[i][t].append(new)
            continue
        left = kept                              # which caption each word that is left belongs to
        for (i, t, _p), new in zip(u["at"], worded or [""] * len(u["at"])):
            piece = []
            for w in new.split():
                head = left.split(" ", 1)
                if left and head[0].rstrip(".,;:?!\u2026") == w.rstrip(".,;:?!\u2026"):
                    piece.append(head[0])
                    left = head[1] if len(head) > 1 else ""
            if piece:
                out[i][t].append(" ".join(piece))
    for lo, hi in marks:
        there = [i for i, r in enumerate(rows) if r["under"] and r["start_frame"] < hi and r["end_frame"] > lo]
        if not told.intersection(there):
            for i in there:
                out[i] = [[] for _t in out[i]]
    return [[" ".join(t) for t in r] for r in out]
