#!/usr/bin/python3
"""engine/slotfit.py — is this file the cut VidAngel's timestamps were made for, and which local
word does each timestamp belong to?

MEASURED 2026-12-27 on Pulp Fiction, Drive and Saw (none of this is VidAngel documentation):

  * Every start/end in the free timeline is a multiple of 6 s. It is the true time FLOORED to a
    6-second slot: a word tagged 606 starts somewhere in [606, 612). The first join treated the
    number as the moment itself and padded it half a second, so it muted the wrong second of
    dialogue for almost every tag.
  * The same cut is the same film: local = vidangel + ONE constant offset, at scale 1.0 (Pulp
    Fiction -1.0 s, Drive +9.5 s). The runtime ratio is NOT a speed factor — work.runtime is
    rounded to the minute and the preview's runtime differs again — and fitting on it put 96 of
    586 Pulp Fiction tags near a heard word where the constant offset puts 431 of 554.
  * A DIFFERENT cut does not have one offset. Saw (a director's cut against VidAngel's theatrical
    timeline) drifts from +1 s to +17 s to +30 s as added footage accumulates.
  * Leaf category ids are words: 61 is the f-word, 63 "shit", and so on (LEAF_WORDS).

THE RULE (decided 2026-12-27): Expurgate finds out by itself whether a file is the version VidAngel's
timestamps were made for, and rejects one that is not. So this module does not chase a drifting offset in sections. It fits one offset, checks that it
holds in every stretch of the film, and returns a VERDICT the scan acts on:

  fits            one offset explains the tags everywhere; every timestamp can be pinned
  different_cut   some stretch lines up convincingly at ANOTHER offset — reject the file
  no_match        nothing lines up better than chance, or hardly any of it does — reject the file
  unverified      too few spoken-word tags to tell (a clean film); the caller proceeds, visibly
                  unconfirmed ("unknown is not a no")

And the list can only be relied on with the right word on every timestamp: assign() pins each word
tag to ONE heard word of its own kind inside its slot, one to one.

Everything here is PURE and total: garbage in, an 'unverified' fit or an empty assignment out.
"""
import bisect
import functools
import math
import re

# VidAngel's timeline quantum, seconds (measured: every value in three films is a multiple).
SLOT_S = 6.0
# Slack on each side of a slot for the ASR's own word timing.
TOL_S = 0.5

# The offset search. +-300 s covers a studio logo reel and a recap; a real same-cut offset
# measured so far is within 10 s.
OFFSET_RANGE = 300.0
OFFSET_STEP = 0.25

# Speeds a same-cut master can differ by: none, NTSC pulldown either way, PAL speed-up either
# way. 1.0 is tried first and wins ties — every film measured so far is 1.0.
SCALES = (1.0, 1001.0 / 1000.0, 1000.0 / 1001.0, 25.0 / 24.0, 24.0 / 25.0)

# Fewer word tags than this cannot confirm a version either way.
MIN_TAGS = 5
# A fit must be this unlikely to be luck AFTER allowing for every offset and speed that was tried
# (review 2026-12-27: "four standard deviations" let a timeline for a different film pass, because
# the best of twelve thousand tries is four deviations out by itself), and must pin at least this
# many tags more than chance does.
FIT_ODDS = 1e-3
MIN_LIFT = 4
# ...and it must place this share of the marked words. The odds take the heard words as spread evenly, and
# swearing comes in rows: one film's row on another's beat them in 8 of 1,800 wrong pairs. Measured
# 2026-12-29: those eight placed 7% to 25%, and one refused as another cut 32%; the three right ones
# 84% and more, and 56% with half of their swear words taken out of the transcript.
MIN_SHARE = 0.4
# A FEW MARKS (few). The odds cannot be beaten by two to four words, however well they lie: 201 of the 3,463 films
# have fewer than five. All of them in place at one offset within a minute, and a file as long as VidAngel's copy
# (vidalign.few_marks), are proof enough together (decided 2026-12-29). MEASURED, 1,500 draws of so many marks
# from Drive's own list: a wrong offset for 0.2 in a hundred of two marks, 0.1 of three, none of four or five; from
# other films' lists 0.1 of two, none of more. In Pulp Fiction, with a listed word every 15 s, up to 3.
FEW_RANGE_S = 60.0
FEW_LEAST = 2
FEW_WIDEST_S = 2 * SLOT_S     # one word leaves 7 s of offsets, and every scene is black for as much longer
# From four marks on, one may be unheard: 96 in a hundred of Drive's fours are placed then, not 84, and none wrong.
# One of three would let 7 in a hundred of other films' lists into Pulp Fiction.
FEW_MISS = 4
FEW_LUCK = 0.02               # how often words said as often as these would line up like this by luck
# HOW WELL THE OFFSET IS KNOWN (live-caught 2026-12-27 on Drive). The count above is the same
# across about a second of offsets, and one tag more or less moved its top by 0.9 s: this Mac
# fitted +9.25 s and the Ally +10.375 s for the same file, so every black screen sat 27 frames
# apart on the two machines and one of them could show the last half second of a scene. After
# the count has found the neighbourhood, the offset is worked out from the words with an exact
# time, and the fit says how far out it could still be (offset_lo, offset_hi); a scene is
# covered at every offset in that span (slot_window).
#
# A heard word starts in its slot, give or take the ASR's timing: the slot is six seconds with
# soft edges WORD_SIGMA_S wide (the same word heard twice, Mac and Ally: within 0.2 s for 23
# of 29). A tag whose word was not heard, or was heard as another utterance, must not drag the
# offset to itself: STRAY is the share of tags allowed to sit anywhere.
REFINE_RANGE_S = 2.0
REFINE_STEP_S = 0.05
WORD_SIGMA_S = 0.25
STRAY = 0.1
# The span is every offset whose score is within this much (natural log) of the best one.
REFINE_DROP = 2.0
# whisper stretches a word across the silence beside it (Drive: 18 of 50 listed words ran over a
# second, one "fuck" 3.3 s). Such a word says the file is the right cut; it cannot say where to
# the tenth of a second.
EXACT_WORD_S = 1.0
# Never claimed tighter than this either side (VidAngel's own marking is a person's), and this
# wide when there are too few exact words to work it out.
MIN_SLACK_S = 0.25
UNREFINED_SLACK_S = 0.75
# The edge pass of assign(): how far outside its window a tag with no word may take a FREE
# word of its kind. MEASURED 2026-12-28 on Pulp Fiction: the two it was written for began
# 0.13 s and 0.28 s outside; a quarter of a slot is as far as "the same word" is believed.
EDGE_S = 1.5
# Two entries this close, one heard and one read, are one spoken word (MEASURED the same day
# at 2:10:19: "damn" heard and "goddamn" read 0.03 s apart).
SHADOW_S = 0.75
# Sections for the same-offset-everywhere check: at least this many tags each.
SECTION_TAGS = 10
# A section "has its own offset" when it lines up at an offset at least this far from the fit.
SECTION_SHIFT_S = 2.0

# Leaf category id -> the lexicon BASE words it marks. Measured on Pulp Fiction by asking which
# word sits in each leaf's slots at the fitted offset (61: the f-word in 224 of 238 slots; 63:
# "shit" 64 of 78; 53: 29 of 40; 60/81 split damn / goddamn / god; 55: 11 of 12; 97: 15 of 21),
# then checked against Saw's counts. A leaf not listed is matched against ANY listed word.
LEAF_WORDS = {
    61: ("fuck",),
    63: ("shit",),
    53: ("ass",),
    # VidAngel tags "goddamn" TWICE — once as profanity (60) and once as blasphemy (81) — so the
    # two leaves share a word, and the ASR often hears only the "damn" of it.
    60: ("damn", "goddamn"),
    81: ("goddamn", "god", "damn"),
    55: ("bitch",),
    62: ("hell",),
    97: ("nigger", "negro"),
    79: ("jesus", "christ"),
    80: ("jesus", "christ"),
    152: ("piss",),
    135: ("prick", "dick"),
}


# A TAG THAT NAMES NO WORD STILL NAMES ITS FAMILY (Pulp Fiction, 2026-12-28: 33 of 589 tags). The
# lexicon categories a word must be of to be what such a tag marks; a root not here ("Profanity",
# an unknown one) may be any listed word. Without this "damned" answered for a slur nobody had
# found, and "retard" for "oral pleasure", which then stayed audible.
FAMILIES = {
    "Racial & Bigoted Slurs": ("slur",),
    "Sexual Reference": ("sexual",),
    "Childish Language": ("crude", "sexual"),
    "Blasphemy": ("deity",),
}

# WORDS THAT ARE THE MARKED WORD ONLY WHERE VIDANGEL MARKS ONE. "slope" is a ski slope in every
# other line, "spook" a ghost, and a doctor says "penis": on the word list each would silence
# innocent films. In the slot of an unnamed tag of its family it is what the tag marks. Only words
# that need nothing beside them to be it: "Jew" is not here (a plain word, and the slur may be the
# next one), nor "breast". {category: words and two-word phrases, in lexicon.normalize's form}.
ONLY_WHERE_MARKED = {
    "slur": frozenset((
        "slope", "slopes", "mongoloid", "mongoloids", "mongol", "spook", "spooks", "spade", "spades",
        "guinea", "guineas", "wop", "wops", "mick", "micks", "kraut", "krauts", "polack", "polacks",
        "homo", "homos", "queer", "queers", "fairy", "fairies", "pansy", "pansies", "lesbo", "lesbos",
        "gimp", "spaz", "yid", "yids", "heeb", "heebs", "hymie", "coolie", "coolies", "zipperhead",
        "zipperheads", "redneck", "rednecks", "hillbilly", "hillbillies", "whitey", "negroid",
        "jungle bunny", "jungle bunnies", "camel jockey", "camel jockeys", "porch monkey",
        "porch monkeys", "white trash")),
    "sexual": frozenset((
        "penis", "penises", "vagina", "vaginas", "clit", "clitoris", "nipple", "nipples", "testicle",
        "testicles", "boob", "boobs", "boobies", "boner", "erection", "dildo", "dildos", "orgasm",
        "orgasms", "masturbate", "masturbates", "masturbated", "masturbating", "masturbation",
        "jerk off", "jerks off", "jerked off", "jerking off", "jack off", "jacked off",
        "jacking off", "fellatio", "cunnilingus", "oral pleasure", "oral sex", "hard on", "hand job", "blow job")),
    "crude": frozenset((
        "butt", "butts", "buttocks", "fart", "farts", "farted", "farting", "poop", "pooped",
        "pooping", "pee", "peed", "peeing", "turd", "turds")),
}


# The same for words that are what a tag marks only where its DESCRIPTION spells them (meaning()):
# plain words, so a heading alone never lets one answer.
ONLY_WHERE_WRITTEN = frozenset((
    "jew", "jews", "yellow", "gyp", "gyps", "gypped", "nip", "nips", "lesbian", "lesbians", "balls",
    "ballsack", "nutsack", "lord", "lords", "screw", "screws", "screwed", "screwing", "skank",
    "skanks", "skanky", "douche", "douches", "douchebag", "douchebags", "tit", "hooker", "hookers",
    "ho", "hos", "hoe", "hoes", "breast", "breasts", "bastard", "bastards", "tramp", "tramps",
    "skinny", "skinnies", "colored", "coloreds", "oriental", "orientals", "savage", "savages",
    "sucks", "sucked", "sucking", "bloody", "bugger", "frigging", "freaking", "effing", "wank", "wanker",
    "pecker", "peckers", "scumbag", "scumbags", "tosser", "tossers"))

# HOW STRONG A WORD IS THAT NO LIST HAS AND A DESCRIPTION SPELLS (2026-12-29): {base word or phrase:
# (category, severity)}, on lexicon.DEFAULT_ENTRIES' scale, so lexicon.TIERS weighs it like a listed
# one. For `spelled` and nothing else: no word is looked for in a film because it stands here. MEASURED on
# the lists of 5,455 films and episodes: 31,822 of 241,413 marked words are on no list of ours. A word
# that is not here is muted wherever VidAngel marks it, at every level, as before.
def _levels(*rows):
    return {w.replace("_", " "): (cat, sev) for cat, sev, words in rows for w in words.split()}


SPELLED = _levels(
    ("profanity", 1, "bloody blimey crikey gosh geez jeez gee dang darn heck golly"),
    ("deity", 1, "lord allah"),
    ("crude", 1, "stupid idiot idiotic crazy dumb dummy fool jerk loser moron nut freak punk liar insane fat "
                 "maniac weird weirdo brat coward pathetic monster ugly mad creep creepy nerd nerdy twit twerp "
                 "maggot dork bozo lunatic wimp useless knucklehead chump sicko psycho wacko ridiculous "
                 "disgusting scum dirtbag runt nasty fatty dimwit nimrod dipstick lame hate butt buttocks "
                 "butthead booty bum fart poop pee shut_up shut_it shut_your_mouth zip_it nut_job whack_job "
                 "wuss junk tush"),
    ("crude", 2, "screw balls bugger suck douche do-che sod knob tosser git frigging friggin freaking freakin "
                 "frickin frick frack effing scumbag pissy "
                 "butthole wiener weiner weenie crotch gonad poof slag shag"),
    ("sexual", 2, "penis vagina anus anal testicle scrotum nipple breast bosom boob genital genitals pubes "
                  "pecker hooker prostitute pimp porn porno orgasm erection horny hump labia nutsack nut_sack "
                  "ballsack tramp condom sphincter snatch"),
    ("sexual", 3, "tit clit clitoris masturbate masturbation fellatio cunnilingus skank skanky ho hoe jerk_off "
                  "jerks_off jerked_off jerking_off jack_off jacked_off jacking_off oral_sex oral_pleasure "
                  "hand_job blow_job hard_on suck_it"),
    ("slur", 4, "jew yellow gyps nip lesbian lesbo colored oriental skinny skinnies slope mongoloid mongol "
                "spook spade guinea wop mick kraut homo queer fairy fairies pansy pansies gimp spaz hymie coolie "
                "zipperhead redneck hillbilly hillbillies whitey negroid peckerwood gay pikey kaffir limey hajji "
                "jungle_bunny jungle_bunnies camel_jockey porch_monkey white_trash"))
# Words that say nothing of how strong the ones beside them are: "the h*ll", "scr*w you".
_BESIDE = frozenset("a an the and or in on of to for up off it you him her me us them this that these my your his "
                    "our oh what well good swear thank".split())
# What a letter stands for in "f-word".
_LETTER_WORDS = {"f": "fuck", "n": "nigger", "c": "cunt"}
# How a sentence about a remark begins, and never a word: "Somebody talks about sex."
_WHO_SPEAKS = frozenset(("a", "an", "two", "three", "four", "several", "some", "many", "people", "men",
                         "women", "man", "woman", "boys", "girls", "someone", "somebody"))
_WRITTEN_WORDS_MAX = 4
_ENDINGS = "(?:s|es|'s|ed|d|er|ers|ing|in)?"
_ENDS_IN_Y = re.compile("[^aeiou]y$")


def meaning(description):
    """PURE and TOTAL. What a person at VidAngel wrote of a word tag (vidangel.extract_tags):
      ("word", (each word in small letters, "*" for a letter left out))    "sh*t", "j*ngl* b*nn**s"
      ("remark", the sentence)    "Somebody talks about sex.": what is SAID is marked, not one word of it
      (None, None)    nothing, or nothing that can be read"""
    text = " ".join(description.replace("\u2019", "'").split()) if isinstance(description, str) else ""
    m = re.match(r"(?:the )?([a-z])[- ]word$", text.lower())
    if m:
        word = _LETTER_WORDS.get(m.group(1))
        return ("word", (word,)) if word else (None, None)
    said = [t for t in (re.sub(r"^[^a-z*]+|[^a-z*]+$", "", t) for t in text.lower().split()) if t]
    if not re.search("[a-z]", "".join(said)):
        return None, None
    if len(said) == 1 or (len(said) <= _WRITTEN_WORDS_MAX and not text.endswith(".")
                          and said[0] not in _WHO_SPEAKS):
        return "word", tuple(said)
    return "remark", text


def _fits(written, said, ending=_ENDINGS):
    """PURE. Can `said` (lexicon.normalize's form) be the word written like that? With endings a word
    in -y is also its -ies: "fairy" marked over "fairies" stayed unfound, and an unfound tag keeps its
    whole slot (The Trial of the Chicago 7, 2026-12-30: seven and a half seconds of a quiet talk)."""
    def one(word, end):
        return re.match(re.escape(word).replace(re.escape("*"), "[a-z']") + end + "$", said) is not None
    return one(written, ending) or bool(ending and _ENDS_IN_Y.search(written)) and one(written[:-1], "ie[sd]")


_listed = []


def _listed_forms():
    if not _listed:
        import lexicon
        _listed.append(lexicon.Lexicon().index)
    return _listed[0]


def _written_kinds(written):
    """PURE. The base words of our own list a written word can be, as a frozenset, or None."""
    if len(written) != 1:
        return None
    return frozenset(hit[2] for form, hit in _listed_forms().items() if _fits(written[0], form)) or None


_spelled_forms = {}


# Cries have no endings ("g**d" was "geed").
_ONE_FORM = frozenset("crikey blimey gosh geez jeez gee heck golly".split())


def _forms():
    """{form: the words of SPELLED it can be}, endings and all."""
    if not _spelled_forms:
        for base in SPELLED:
            for end in ("",) if base in _ONE_FORM else ("", "s", "es", "'s", "ed", "er", "ers", "ing", "in"):
                _spelled_forms.setdefault(base + end, set()).add(base)
                if base.endswith("e") and end[:1] in ("e", "i"):
                    _spelled_forms.setdefault(base[:-1] + end, set()).add(base)
    return _spelled_forms


@functools.lru_cache(maxsize=4096)
def _bases_spelled(phrase):
    """PURE. The words of SPELLED that a written word or phrase can be."""
    if "*" not in phrase:
        return frozenset(_forms().get(phrase) or ())
    return frozenset(b for form, bases in _forms().items() if _fits(phrase, form, "") for b in bases)


def spelled(written):
    """PURE. (base words, whole): the words our lists can weigh (lexicon's own, else SPELLED's) in what a
    description spells (meaning()), and whether every word of it is one. A word nobody knows ("***" is
    one) may be the very one that is marked, so what is not `whole` is not weighed."""
    written = tuple(written or ())
    phrase = _bases_spelled(" ".join(written))
    if phrase:
        return (_written_kinds(written) or phrase), True
    found, whole = set(), bool(written)
    for w in written:
        if not w.strip("*"):
            whole = False
            continue
        bases = _written_kinds((w,)) or _bases_spelled(w)
        found |= bases
        if not bases and not any(_fits(w, b, "") for b in _BESIDE):
            whole = False
    if {"god", "damn"} <= found:
        found = found - {"god", "damn"} | {"goddamn"}
    return frozenset(found), whole and bool(found)


def _known_only_there(family=()):
    """PURE. The words a starred one may be. Under the heading of the slurs no milder word is one."""
    out = set(ONLY_WHERE_WRITTEN).union(_forms(), *ONLY_WHERE_MARKED.values())
    if "slur" in (family or ()):
        out -= {form for form, bases in _forms().items() if all(SPELLED[b][0] != "slur" for b in bases)}
        out |= ONLY_WHERE_MARKED["slur"]
    return out


def family_for(root):
    """PURE. The lexicon categories an unnamed tag's word can be of, or None for any."""
    return FAMILIES.get(root.strip()) if isinstance(root, str) else None


def marked_phrases(texts, family, written=None):
    """PURE. [(first, last)] positions in `texts` of what an unnamed tag of `family` marks and no
    list has (ONLY_WHERE_MARKED): single words and two-word phrases, in order. With the word
    `written` (meaning()) only that word. STARS STAND FOR NO ORDINARY WORD: "d*ck" fits "duck", and
    the real one would stay audible, so a starred word is one our lists know, or not found. Beside
    another one it may be a small one of _BESIDE ("scr*w th*s")."""
    if written:
        import lexicon
        said = [lexicon.normalize(t) for t in texts]
        written = tuple(w for w in written if w.strip("*"))         # "scr*w ***": a word left out
        n, stars = len(written), "*" in "".join(written)
        known = _known_only_there(family) if stars else ()

        def fits(there):
            if not all(_fits(w, s) for w, s in zip(written, there)):
                return False
            if not stars or " ".join(there) in known:
                return True
            tell = [s for w, s in zip(written, there) if s not in _BESIDE]
            return n > 1 and bool(tell) and all("*" not in w or s in known or s in _BESIDE or s in _listed_forms()
                                                for w, s in zip(written, there))
        return [(i, i + n - 1) for i in range(len(said) - n + 1) if n and fits(said[i:i + n])]
    known = set()
    for cat in family or ():
        known |= ONLY_WHERE_MARKED.get(cat) or frozenset()
    if not known:
        return []
    import lexicon
    said = [lexicon.normalize(t) for t in texts]
    out, i = [], 0
    while i < len(said):
        if i + 1 < len(said) and said[i] + " " + said[i + 1] in known:
            out.append((i, i + 1))
            i += 1
        elif said[i] in known:
            out.append((i, i))
        i += 1
    return out


def kinds_for(leaf_id):
    """PURE. The base words a leaf marks, as a frozenset, or None for "any listed word"."""
    try:
        words = LEAF_WORDS.get(int(leaf_id))
    except (TypeError, ValueError):
        words = None
    return frozenset(words) if words else None


def word_events(words, lx):
    """PURE. Every word of the transcript the lexicon knows, AT ANY TIER, as dicts
    {start, end, base, category, severity, index, text, heard}, sorted by start. Any tier on
    purpose: a VidAngel tag for "hell" must find the "hell" the PG tier keeps, or it would look
    unheard and become a six-second mute of a word Adam's own tier allows.

    `heard` is False for a word that was only READ (its `sources` name no "asr"): it has its
    subtitle line's time, not its own, so it counts for the version check and never steers the
    offset (_refine)."""
    out = []
    for i, w in enumerate(words or []):
        if not isinstance(w, dict):
            continue
        try:
            hit = lx.match(w.get("text"))
            a = float(w.get("start_cs")) / 100.0
            b = float(w.get("end_cs")) / 100.0
        except (TypeError, ValueError, AttributeError):
            continue
        if not hit:
            continue
        sources = w.get("sources")
        out.append({"start": a, "end": max(a, b), "base": hit[2], "category": hit[0],
                    "severity": int(hit[1]), "index": i, "text": w.get("text") or "",
                    "heard": not isinstance(sources, (list, tuple)) or not sources
                             or "asr" in sources})
    out.sort(key=lambda e: e["start"])
    return out


def word_tags(tags):
    """PURE. The LANGUAGE tags of a timeline as dicts {a, b, kinds, family, written, remark, leaf_id,
    tag_id}, sorted by start. Garbage entries are skipped, never raised. Where the leaf names no
    word, the description may (meaning())."""
    out = []
    for t in tags or []:
        if not isinstance(t, dict) or t.get("mapped_to") != "language":
            continue
        if t.get("seen") and not t.get("said"):
            continue                    # a word on a sign or a shirt: nobody says it (written.py)
        try:
            a, b = float(t.get("start", 0)), float(t.get("end", 0))
        except (TypeError, ValueError):
            continue
        if b < a:
            a, b = b, a
        kinds = kinds_for(t.get("leaf_id"))
        what, says = meaning(t.get("description"))
        written = says if what == "word" else None
        named = kinds is not None
        if not named and written:
            kinds = _written_kinds(written)
        out.append({"a": a, "b": b, "kinds": kinds,
                    "family": family_for(t.get("root")) if not named else None,
                    "written": written, "remark": says if what == "remark" and not named else None,
                    "leaf_id": t.get("leaf_id"), "tag_id": t.get("tag_id")})
    out.sort(key=lambda t: (t["a"], t["b"]))
    return out


def _index(events):
    """{base: sorted start times} plus None -> every start time."""
    by = {}
    for e in events or []:
        by.setdefault(e["base"], []).append(e["start"])
        by.setdefault(None, []).append(e["start"])
    for k in by:
        by[k].sort()
    return by


def _written_times(wtags, words):
    """Mutates `wtags`: what a tag whose word is on no list can be checked by, the times that very word is
    said (`times`) and those of them with a word's own timing (`exact`). Until 2026-12-29 such a tag looked
    for any listed word, and a film with hardly another mark was refused as the wrong version: 121 of the
    3,463 films VidAngel has a list of."""
    import lexicon
    forms, texts = {}, []
    for w in words or []:
        try:
            a, b = float(w["start_cs"]) / 100.0, float(w["end_cs"]) / 100.0
        except (TypeError, ValueError, KeyError):
            continue
        said, sources = lexicon.normalize(w.get("text")), w.get("sources")
        row = (a, b - a <= EXACT_WORD_S and (not isinstance(sources, (list, tuple)) or not sources or "asr" in sources))
        forms.setdefault(said, []).append(row)
        texts.append((said, row))
    texts.sort(key=lambda t: t[1][0])
    known = {}
    for t in wtags:
        if t["kinds"] is not None or not t["written"]:
            continue
        key = (t["written"], t["family"])
        if key not in known:
            if len(t["written"]) == 1:
                each = sorted(forms)
                got = [r for a, _b in marked_phrases(each, t["family"], t["written"]) for r in forms[each[a]]]
            else:
                got = [texts[a][1] for a, _b in marked_phrases([s for s, _r in texts], t["family"], t["written"])]
            known[key] = sorted(a for a, _e in got), sorted(a for a, e in got if e)
        t["times"], t["exact"] = known[key]


def _times(by, kinds):
    if kinds is None:
        return by.get(None) or []
    if len(kinds) == 1:
        return by.get(next(iter(kinds))) or []
    out = []
    for k in kinds:
        out.extend(by.get(k) or [])
    out.sort()
    return out


def _nbins():
    return int(round(2 * OFFSET_RANGE / OFFSET_STEP)) + 1


def _bin_offset(i):
    return -OFFSET_RANGE + i * OFFSET_STEP


def _histogram(wtags, by, scale):
    """Per offset bin: how many tags have a word of their own kind starting inside their slot.
    A tag counts at most once per offset (its candidate intervals are merged first)."""
    n = _nbins()
    diff = [0] * (n + 1)
    for t in wtags:
        times = t["times"] if "times" in t else _times(by, t["kinds"])
        if not times:
            continue
        a = t["a"] * scale
        lo_t = a - OFFSET_RANGE - TOL_S
        hi_t = a + OFFSET_RANGE + SLOT_S + TOL_S
        i = bisect.bisect_left(times, lo_t)
        last_hi = None
        while i < len(times) and times[i] <= hi_t:
            e = times[i]
            i += 1
            # e in [a + d - TOL, a + d + SLOT + TOL]  <=>  d in [e - a - SLOT - TOL, e - a + TOL]
            lo = int(math.ceil((e - a - SLOT_S - TOL_S + OFFSET_RANGE) / OFFSET_STEP - 1e-9))
            hi = int(math.floor((e - a + TOL_S + OFFSET_RANGE) / OFFSET_STEP + 1e-9))
            lo, hi = max(lo, 0), min(hi, n - 1)
            if hi < lo:
                continue
            if last_hi is not None and lo <= last_hi:
                if hi <= last_hi:
                    continue
                lo = last_hi + 1          # merged with the previous interval: count once
            diff[lo] += 1
            diff[hi + 1] -= 1
            last_hi = hi
    out, run = [0] * n, 0
    for j in range(n):
        run += diff[j]
        out[j] = run
    return out


def _peak(hist, near=None, within=None):
    """(count, offset) of the best bin: the MIDDLE of the WIDEST plateau of the maximum, because a
    floored slot makes every offset across about a second equally good and its edge is not the
    estimate. Widest, not first (live-caught 2026-12-27 on Drive: the counts ran 47, 46, 47, 47,
    47, 47 from +9.25 s, and the lone first bin was taken over the real plateau 0.9 s later);
    the first of two equally wide ones. `near`/`within` restrict the search to offsets within
    `within` seconds of `near`, and there the plateau is the one nearest `near`."""
    if not hist:
        return 0, 0.0
    lo, hi = 0, len(hist) - 1
    if near is not None and within is not None:
        lo = max(0, int(math.ceil((near - within + OFFSET_RANGE) / OFFSET_STEP - 1e-9)))
        hi = min(len(hist) - 1, int(math.floor((near + within + OFFSET_RANGE) / OFFSET_STEP + 1e-9)))
        if hi < lo:
            return 0, float(near)
    best = max(hist[lo:hi + 1])
    if near is None:
        a, b = lo, lo - 1                 # no plateau yet: narrower than any real one
        j = lo
        while j <= hi:
            if hist[j] != best:
                j += 1
                continue
            k = j
            while k + 1 <= hi and hist[k + 1] == best:
                k += 1
            if k - j > b - a:
                a, b = j, k
            j = k + 1
        return best, _bin_offset((a + b) / 2.0)
    # the maximum bin closest to `near`
    c = int(round((near + OFFSET_RANGE) / OFFSET_STEP))
    i = min((j for j in range(lo, hi + 1) if hist[j] == best), key=lambda j: abs(j - c))
    a = b = i
    while a - 1 >= lo and hist[a - 1] == best:
        a -= 1
    while b + 1 <= hi and hist[b + 1] == best:
        b += 1
    return best, _bin_offset((a + b) / 2.0)


def _phi(x):
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _refine(wtags, events, scale, coarse):
    """PURE. (offset, lo, hi, exact): the offset near `coarse` that the EXACT words agree on, the
    span of offsets they allow, and how many tags had such a word to vote with.

    Who votes: a tag for ONE slot that names its word, with a heard word of that kind no longer
    than EXACT_WORD_S near its slot. Each scores an offset by how far inside the slot it puts
    the best of its candidates (soft edges, never below STRAY); the scores multiply. The answer
    is the MIDDLE of the offsets scoring within REFINE_DROP of the best, for the reason _peak
    takes a plateau's middle: a floored slot leaves a stretch of offsets equally good. With too
    few voters the count's own answer stands, UNREFINED_SLACK_S either side."""
    by = {}
    for e in events or []:
        try:
            a, b = float(e["start"]), float(e.get("end", e["start"]))
        except (TypeError, ValueError, KeyError):
            continue
        if e.get("heard") is False or b - a > EXACT_WORD_S:
            continue
        by.setdefault(e.get("base"), []).append(a)
    for k in by:
        by[k].sort()
    reach = REFINE_RANGE_S + 4.0 * WORD_SIGMA_S
    voters = []
    for t in wtags:
        if (t["kinds"] is None and "exact" not in t) or (t["b"] - t["a"]) > SLOT_S:
            continue
        a = t["a"] * scale
        ds = []
        for times in [t["exact"]] if "exact" in t else [by.get(kind) or [] for kind in t["kinds"]]:
            i = bisect.bisect_left(times, a + coarse - reach)
            while i < len(times) and times[i] <= a + coarse + SLOT_S + reach:
                ds.append(times[i] - a)
                i += 1
        if ds:
            voters.append(ds)
    if len(voters) < MIN_TAGS:
        return coarse, coarse - UNREFINED_SLACK_S, coarse + UNREFINED_SLACK_S, len(voters)
    steps = int(round(2.0 * REFINE_RANGE_S / REFINE_STEP_S))
    grid = [coarse - REFINE_RANGE_S + i * REFINE_STEP_S for i in range(steps + 1)]
    scores = []
    for d0 in grid:
        total = 0.0
        for ds in voters:
            inside = max(_phi((d - d0) / WORD_SIGMA_S) - _phi((d - d0 - SLOT_S) / WORD_SIGMA_S)
                         for d in ds)
            total += math.log(STRAY + (1.0 - STRAY) * inside)
        scores.append(total)
    top = max(scores)
    a = b = scores.index(top)
    while a - 1 >= 0 and scores[a - 1] >= top - REFINE_DROP:
        a -= 1
    while b + 1 < len(scores) and scores[b + 1] >= top - REFINE_DROP:
        b += 1
    offset = (grid[a] + grid[b]) / 2.0
    return (offset, min(grid[a], offset - MIN_SLACK_S), max(grid[b], offset + MIN_SLACK_S),
            len(voters))


def _chance(hist, n):
    """(mean, p): how many of `n` tags line up at an ARBITRARY offset, and that as a per-tag
    probability. The MEAN bin, not the median: where the listed words are sparse the median is 0,
    and a chance of exactly nothing makes any match at all look like proof. In Pulp Fiction a
    seventh of the tags find their word at any offset whatever."""
    if not hist or n <= 0:
        return 0.0, 0.0
    mean = sum(hist) / float(len(hist))
    return mean, min(max(mean / float(n), 1e-6), 1.0 - 1e-6)


def _tail(n, p, k):
    """PURE. P(at least k of n tags line up by chance), each with probability p. Summed in logs —
    C(586, 482) times a probability to the 482nd power is not a float."""
    k = int(k)
    if k <= 0:
        return 1.0
    if k > n:
        return 0.0
    lp, lq = math.log(p), math.log(1.0 - p)
    terms = [math.lgamma(n + 1) - math.lgamma(i + 1) - math.lgamma(n - i + 1) + i * lp + (n - i) * lq
             for i in range(k, n + 1)]
    top = max(terms)
    return min(1.0, math.exp(top) * sum(math.exp(t - top) for t in terms))


def _sections(wtags):
    size = max(SECTION_TAGS, int(math.ceil(len(wtags) / 12.0)))
    groups = [wtags[i:i + size] for i in range(0, len(wtags), size)]
    if len(groups) > 1 and len(groups[-1]) < size / 2.0:
        groups[-2].extend(groups.pop())
    return groups


def _clock(seconds):
    s = int(max(0, round(seconds)))
    return "%d:%02d:%02d" % (s // 3600, (s % 3600) // 60, s % 60)


def fit(tags, events, words=None):
    """PURE and TOTAL. Fit a VidAngel timeline's language tags onto the words heard locally: the listed ones
    (`events`), and in the film's `words` those a tag spells and no list has (_written_times).

    Returns {verdict, scale, offset, typed, matched, chance, confidence, sections, reasons}:
      verdict     'fits' | 'different_cut' | 'no_match' | 'unverified' (see the module docstring)
      scale       the speed factor that won (1.0 unless a pulldown/PAL master)
      offset      seconds: local = vidangel * scale + offset. 0.0 when nothing could be fitted.
      offset_lo, offset_hi   how far out it could be (_refine); a scene is covered across both
      exact       how many tags had an exactly timed word to work the offset out from
      typed       how many language tags took part
      matched     how many of them have a word of their own kind inside their slot at the fit
      chance      how many would at an arbitrary offset
      confidence  0..1, the share of tags pinned beyond chance
      sections    [{va_from, va_to, tags, matched, best, best_offset, own_offset}] in film order
      reasons     plain sentences for the review card and the failure message"""
    wtags = [t for t in word_tags(tags) if not t["remark"]]     # a sentence about what is said is no word
    by = _index(events)
    if words is not None:
        _written_times(wtags, words)
    n = len(wtags)
    named = sum(1 for t in wtags if t["kinds"] is not None or t["written"])
    out = {"verdict": "unverified", "scale": 1.0, "offset": 0.0, "offset_lo": 0.0, "offset_hi": 0.0,
           "exact": 0, "typed": n, "matched": 0, "chance": 0.0, "confidence": 0.0, "sections": [],
           "reasons": []}
    if n < MIN_TAGS:
        out["reasons"].append(
            "only %d spoken word%s of this title are marked, too few to check that this file "
            "is the same cut" % (n, "" if n == 1 else "s"))
        if n == 0 or not by:
            return out
    if not by and not any(t.get("times") for t in wtags):
        out["reasons"].append("no listed words were heard in this file, so the version could not "
                              "be checked")
        return out

    best = None
    for scale in SCALES:
        hist = _histogram(wtags, by, scale)
        count, offset = _peak(hist)
        # 1.0 comes first and a later scale must beat it outright by a real margin: on a
        # two-hour film a 0.1% speed change moves the last tag 7 s, which the slot half absorbs.
        if best is None or count > best[0] + max(2, 0.03 * n):
            best = (count, offset, scale, hist)
    count, offset, scale, hist = best
    mean, p = _chance(hist, n)
    tries = _nbins() * len(SCALES)
    out.update(scale=scale, offset=round(offset, 3), offset_lo=round(offset, 3),
               offset_hi=round(offset, 3), matched=int(count), chance=round(mean, 1),
               confidence=round(max(0.0, (count - mean)) / float(n), 3) if n else 0.0)

    secs, own = [], []
    for group in _sections(wtags):
        h = _histogram(group, by, scale)
        at_fit, _o = _peak(h, near=offset, within=1.0)
        top, top_offset = _peak(h)
        g_mean, g_p = _chance(h, len(group))
        # ITS OWN OFFSET: this stretch lines up somewhere ELSE too well to be the best of every
        # offset tried, while at the film's offset it does no better than luck. Both halves are
        # needed — a scene the ASR could not hear fails the second without passing the first
        # (Pulp Fiction 1:36-1:50, where whisper looped: 17 of 49 at the fit and nowhere better).
        elsewhere = _tail(len(group), g_p, top) * _nbins() < FIT_ODDS
        lost = at_fit <= 0.3 * len(group) or _tail(len(group), g_p, at_fit) > 0.01
        shifted = (abs(top_offset - offset) > SECTION_SHIFT_S and elsewhere and lost
                   and top >= at_fit + 3 and top >= 0.5 * len(group))
        row = {"va_from": group[0]["a"], "va_to": group[-1]["a"], "tags": len(group),
               "matched": int(at_fit), "best": int(top), "best_offset": round(top_offset, 2),
               "own_offset": bool(shifted)}
        secs.append(row)
        if shifted:
            own.append(row)
    out["sections"] = secs

    if n < MIN_TAGS:
        # Too few to check. The best offset is kept as a GUESS only when every tag agrees on it;
        # otherwise the guess is zero, and either way the caller places things with wide slack.
        if not (n >= 2 and count == n):
            out["offset"] = out["offset_lo"] = out["offset_hi"] = 0.0
        return out
    # The sections above were judged against the count's own offset; only now is it sharpened.
    fine, fine_lo, fine_hi, exact = _refine(wtags, events, scale, offset)
    out.update(offset=round(fine, 3), offset_lo=round(fine_lo, 3), offset_hi=round(fine_hi, 3),
               exact=int(exact))
    offset = fine
    significant = _tail(n, p, count) * tries < FIT_ODDS and count - mean >= MIN_LIFT
    if own:
        out["verdict"] = "different_cut"
        first = own[0]
        out["reasons"].append(
            "this file is a different cut from the one the filters were made for: "
            "most of the film lines up %+.1f s from the filters, but from about %s it lines up "
            "%+.1f s away (%d of %d words there), which is what added or removed footage does"
            % (offset, _clock(first["va_from"]), first["best_offset"], first["best"],
               first["tags"]))
        if len(own) > 1:
            out["reasons"].append("%d stretches of the film sit at their own offset"
                                  % len(own))
    elif not significant and named < MIN_TAGS:
        # What nobody named cannot be missing.
        out["reasons"].append("only %d word%s of this title are marked by name, too few to check that this "
                              "file is the same cut" % (named, "" if named == 1 else "s"))
    elif not significant and count >= MIN_SHARE * n:
        # Five of five is what the right list looks like, and a wrong one can come to it by luck.
        out["reasons"].append("%d of the %d words marked in this title line up, too few to be sure that "
                              "this file is the same cut" % (count, n))
    elif not significant or count < MIN_SHARE * n:
        out["verdict"] = "no_match"
        out["reasons"].append(
            "the filters' timestamps do not line up with this file at any offset: the best one "
            "places %d of %d marked words on a heard word, and %d would land by chance"
            % (count, n, int(round(mean))))
    else:
        out["verdict"] = "fits"
    return out


def _product(xs):
    out = 1.0
    for x in xs:
        out *= x
    return out


def few(tags, events, words=None):
    """PURE and TOTAL. {"offset_lo", "offset_hi", "placed", "marks"}: the ONE stretch of offsets within
    FEW_RANGE_S at which every word marked by name is in place, or from FEW_MISS marks on all but one. None
    where there is none, or they lie further apart than FEW_WIDEST_S. For a list fit() can say nothing about.

    The one that is missing has to be unheard. Heard at another offset before or behind all the others, it is
    what a scene added or taken out looks like; between two that are in place it is not.
    A word that was only read has its line's time, not its own, and places nothing."""
    wtags = [t for t in word_tags(tags) if not t["remark"]]
    by = _index([e for e in events or [] if e.get("heard") is not False])
    _written_times(wtags, words)
    marks = [dict(t, times=t["exact"]) if "exact" in t else t for t in wtags if t["kinds"] is not None or t["written"]]
    n, mid, reach = len(marks), _nbins() // 2, int(FEW_RANGE_S / OFFSET_STEP)
    if n < FEW_LEAST:
        return None
    whole = [_histogram([t], by, 1.0) for t in marks]
    own = [h[mid - reach:mid + reach + 1] for h in whole]
    count = [sum(h[i] for h in own) for i in range(2 * reach + 1)]
    placed = n if n in count else n - 1
    if placed < n and n < FEW_MISS:
        return None
    at = [i for i, c in enumerate(count) if c == placed]
    if not at or (at[-1] - at[0]) * OFFSET_STEP > FEW_WIDEST_S:
        return None
    # How often would it happen at any offset, from how much of the minutes round each mark has its word?
    often = sorted(sum(h) / float(len(h)) for h in whole)[n - placed:]
    if (1 if placed == n else n) * 2.0 * FEW_RANGE_S / SLOT_S * _product(often) > FEW_LUCK:
        return None
    for t, h in zip(marks, own):
        if any(h) and not all(h[i] for i in at):
            others = [m["a"] for m, k in zip(marks, own) if all(k[i] for i in at)]
            if not (others and min(others) < t["a"] < max(others)):
                return None
    return {"offset_lo": _bin_offset(mid - reach + at[0]) - UNREFINED_SLACK_S,
            "offset_hi": _bin_offset(mid - reach + at[-1]) + UNREFINED_SLACK_S, "placed": placed, "marks": n}


def usable(f):
    """PURE. May timestamps be mapped through this fit? Only a confirmed fit pins anything; an
    unverified one is used at offset 0 by callers that choose to, and says so."""
    return bool(f) and f.get("verdict") == "fits"


def rejects(f):
    """PURE. The verdicts that refuse the file outright (Adam's rule, 2026-12-27)."""
    return bool(f) and f.get("verdict") in ("different_cut", "no_match")


def to_local(f, va_seconds):
    """PURE. One VidAngel time on the local clock through a fit."""
    return float(va_seconds) * float((f or {}).get("scale") or 1.0) + float((f or {}).get("offset") or 0.0)


def offset_span(f):
    """PURE and TOTAL. (lo, hi): the offsets a fit allows. The offset itself, twice, for a fit
    recorded before the span existed or one whose span is not around its offset."""
    off = float((f or {}).get("offset") or 0.0)
    try:
        lo, hi = float(f.get("offset_lo")), float(f.get("offset_hi"))
    except (TypeError, ValueError, AttributeError):
        return off, off
    if not lo <= off <= hi:
        return off, off
    return lo, hi


def slot_window(f, a, b, pad=TOL_S):
    """PURE. The local span a tag [a, b] can occupy: its start is anywhere in a's slot and its end
    anywhere in b's, so the safe span runs from the start of the first slot to the END of the
    last — at the earliest offset the fit allows for the one and the latest for the other."""
    scale = float((f or {}).get("scale") or 1.0)
    lo, hi = offset_span(f)
    return float(a) * scale + lo - pad, float(b) * scale + hi + SLOT_S * max(scale, 1.0) + pad


def answers(row, event):
    """PURE. Is this word ({base, category}) what the tag marks: one of its own words, or, for a tag
    that names none, a word of its family. An unnamed tag over a STRETCH marks what is talked
    about there, and no single word is that (Pulp Fiction 0:26:52); neither is one a REMARK
    ("Somebody talks about sex."). A tag whose description spells the word is answered by that word."""
    if row.get("remark"):
        return False
    if row["kinds"] is not None:
        return event["base"] in row["kinds"]
    if row.get("written"):
        import lexicon
        return len(row["written"]) == 1 and _fits(row["written"][0], lexicon.normalize(event.get("text")))
    if row.get("stretch"):
        return False
    return not row.get("family") or event.get("category") in row["family"]


def _spelled(row, event):
    """PURE. Is this word the one the tag's description spells? True where it spells none. "G*d" is
    the "goddamn" that a "d*mn" beside it marks as well."""
    w = row.get("written")
    return not w or len(w) != 1 or re.search(
        re.escape(w[0]).replace(re.escape("*"), "[a-z']"), str(event.get("base") or "")) is not None


def assign(tags, events, f):
    """PURE. Pin each language tag to the local word it marks. Returns a list, one row per tag in
    word_tags() order: {tag_id, leaf_id, kinds, family, written, remark, stretch, window: (lo, hi),
    ends: the window of its first and of its last slot, one where they are the same, events: [event, ...]}.

    One to one WITHIN A LEAF: a heard word is given to at most one tag of each leaf, earliest
    window first, which is optimal for windows of equal length. Across leaves a word may be shared,
    because VidAngel itself tags one "goddamn" under two leaves (measured on Pulp Fiction: 20 such
    tags looked unheard while their word sat in the slot, claimed by its twin). Tags that name a
    word go before tags that could be any word, so a vague tag never takes the word a precise one
    needs. A tag longer than one slot is a STRETCH
    (a rant, a song) and takes every word of its kind inside it. `events` rows are returned as
    given, so a caller can carry its own keys (a moment's index) through.

    THEN THE EDGE PASS (live-caught 2026-12-28 on Pulp Fiction, the second film). A word tag
    that still has no word takes the nearest FREE word of its kind starting within EDGE_S
    outside its window, and its row is marked `edge`. At 22:04 "Motherfuckers" began 0.13 s
    before its tag's window and at 58:58 "fucking" 0.28 s before: whisper starts a word early
    across the silence in front of it. Nobody held either word, so each was muted on its own
    as an ordinary card AND its tag, "unheard", silenced the whole slot, 7.5 s of dialogue.
    VidAngel tags every such word, so a free word of the kind beside a tag with none are each
    other's. Never a word any tag holds: two tags and one word stays a whole-slot mute,
    because nothing here can say the second tag is a duplicate."""
    wtags = word_tags(tags)
    rows = [{"tag_id": t["tag_id"], "leaf_id": t["leaf_id"], "kinds": t["kinds"],
             "family": t["family"], "written": t["written"], "remark": t["remark"],
             "stretch": t["b"] - t["a"] > SLOT_S, "window": slot_window(f, t["a"], t["b"]),
             "ends": [slot_window(f, x, x) for x in sorted({t["a"], t["b"]})],
             "events": [], "a": t["a"], "b": t["b"]}
            for t in wtags]
    evs = sorted((e for e in events or [] if isinstance(e, dict)), key=lambda e: e["start"])
    starts = [e["start"] for e in evs]
    taken = set()                       # (leaf id, event position)
    claimed = set()                     # event positions any tag holds
    order = sorted(range(len(rows)), key=lambda i: (rows[i]["kinds"] is None, rows[i]["window"][1]))
    for i in order:
        r = rows[i]
        lo, hi = r["window"]
        stretch = (r["b"] - r["a"]) > SLOT_S
        if not stretch:
            # A word tag: the word STARTS in the first slot (a straddling word ends in the next).
            hi = slot_window(f, r["a"], r["a"])[1]
        j, other = bisect.bisect_left(starts, lo), None
        while j < len(evs) and starts[j] <= hi:
            e = evs[j]
            # A tag that cannot name its word takes only a word NOBODY holds: sharing the f-word
            # in its slot would mark an unheard slur as found.
            free = (j not in claimed) if r["kinds"] is None else ((r["leaf_id"], j) not in taken)
            if free and answers(r, e):
                if not stretch and not _spelled(r, e):
                    # Of the leaf's words, not the one that was written: only when that is not here.
                    other = j if other is None else other
                    j += 1
                    continue
                taken.add((r["leaf_id"], j))
                claimed.add(j)
                r["events"].append(e)
                if not stretch:
                    break
            j += 1
        if not r["events"] and other is not None:
            taken.add((r["leaf_id"], other))
            claimed.add(other)
            r["events"].append(evs[other])
    # THE EDGE PASS. A tag that names its word and found none takes the nearest word of its
    # kind that NO tag holds and that starts within EDGE_S outside its window.
    held = {}                           # leaf id -> [(start, heard)] its tags hold
    for leaf, j in taken:
        held.setdefault(leaf, []).append((starts[j], evs[j].get("heard", True)))
    for i in order:
        r = rows[i]
        if r["events"] or r["kinds"] is None or (r["b"] - r["a"]) > SLOT_S:
            continue
        lo, hi = r["window"][0], slot_window(f, r["a"], r["a"])[1]
        best = None
        j = bisect.bisect_left(starts, lo - EDGE_S)
        while j < len(evs) and starts[j] <= hi + EDGE_S:
            e, at = evs[j], starts[j]
            if j not in claimed and e["base"] in r["kinds"] and not lo <= at <= hi:
                # ONE WORD CAN BE IN THE LIST TWICE, heard and read, when the two spellings
                # differ ("damn" heard, "goddamn" read). The copy a tag of this leaf holds
                # makes the other one no word of its own.
                shadow = any(abs(s - at) <= SHADOW_S and h != e.get("heard", True)
                             for s, h in held.get(r["leaf_id"], ()))
                gap = (lo - at) if at < lo else (at - hi)
                if not shadow and (best is None or gap < best[0]):
                    best = (gap, j)
            j += 1
        if best is not None:
            j = best[1]
            taken.add((r["leaf_id"], j))
            claimed.add(j)
            held.setdefault(r["leaf_id"], []).append((starts[j], evs[j].get("heard", True)))
            r["events"].append(evs[j])
            r["edge"] = True
    for r in rows:
        r.pop("a", None)
        r.pop("b", None)
    return rows
