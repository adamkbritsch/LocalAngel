#!/usr/bin/python3
"""The decisions, made BEFORE anything is processed.

Decided 2026-12-27: every choice is made first, and then the processing runs to the finished file
without a question. Until then a film was downloaded, decoded, scanned
and photographed, and only THEN stopped for a person to decide card by card — an hour of
machine time before the first question, and a second stop in the middle of every film.

What makes deciding first possible is VidAngel's list. It needs only a title and a year, never
the file, and it already says what is in the film: which words, how many times, and which
scenes. So the choice is made once, per KIND of thing ("the f-word: mute", "Graphic Violence:
cut", "Non-graphic Violence: keep"), when the film is queued. The scan then proves the file is
the cut the list was made for (slotfit), pins each entry to its word or scene, and this module
turns the choices into a decision on every card. Nothing stops for a person in the middle.

A film VidAngel does not carry has nothing to decide on and is not made, and neither is a file its
list cannot be confirmed against: `decide` is only called on a confirmed fit.

Everything here is PURE and total: garbage in gives an empty answer, never a raise."""
import functools
import re

import judge
import levels
import lexicon
import slotfit
import bodies
import starred
import vidalign
import dialogue
import vidangel
import written

WORD_ACTIONS = ("mute", "keep")
# A scene is filtered or kept. HOW it is filtered is not a choice: the screen goes black, and
# whether the sound goes too follows from what the scene is (a sex scene: always; violence at
# PG-13 level or below: never) and otherwise from whether somebody speaks (dialogue.py,
# user-dictated 2026-12-27). No partial cover, and nothing is skipped: the edition keeps the
# source's frame count. The one cover that is not the whole screen is the box that goes with a
# word WRITTEN in the picture (2026-12-29); its card asks for it only where wordbox.py proved it.
SCENE_ACTIONS = ("filter", "keep")
ACTIONS = ("mute", "filter", "keep")
_STRENGTH = {"keep": 0, "mute": 1, "filter": 1}
SCENE_DECISIONS = ("blackout", "blackout+mute", "box")
_CAT_ORDER = {"language": 0, "nudity": 1, "violence": 2}

# VidAngel's own filter screen has three shelves, and its category names sit under them. The
# screen here is laid out the same way (decided 2026-12-27: whoever knows VidAngel knows this).
SECTIONS = ("Language", "Sex & Nudity", "Violence", "Other")
_SECTION_OF = {"language": "Language", "nudity": "Sex & Nudity", "violence": "Violence"}
# What VidAngel offers that is none of the three: a drug scene and a medical one ride in the
# engine's violence bucket (vidangel.NOT_VIOLENCE) and sat on the Violence shelf for it. They
# have a shelf of their own, which the page shows only for a film that has such a row.
OTHER_SECTION = "Other"
# One row of a heading that starts off where the rest of the heading starts on. Immodesty
# (vidangel.IMMODESTY_LEAVES) is what a PG-13 film shows; nudity is not.
IMMODESTY_KEY_PREFIX = "immodesty:"
ROWS_OFF_BY_DEFAULT = {IMMODESTY_KEY_PREFIX + "Nudity & Immodesty": ("PG-13",)}
# The row for scenes VidAngel marks under a category it does not name (vidangel.UNNAMED_LEAVES).
UNNAMED_KEY = "scene:unnamed"
UNNAMED_TITLE = "Other marked scenes"


# Scenes VidAngel lists that are NOT filtered unless switched on, and the tiers that holds at.
# A kiss is offered because VidAngel offers it; it is on at G and off above, where filtering
# every kiss would black out half a romance nobody asked to lose.
#
# A PG-13 EDITION IS HELD TO PG-13 (2026-12-28). Until then the three tiers differed by words
# alone: every marked scene but a kiss was black at PG-13 exactly as at G. Violence VidAngel
# itself files below graphic is the violence a PG-13 film has: the same line the sound rule
# draws (dialogue.MILD_VIOLENCE_LABELS, decided 2026-12-27). MEASURED on the two films here, by reading every line
# their 18 such scenes show: a gun pointed, a car chase and crash, men held or tied, a blow
# without its wound. It is one switch on the page for whoever wants them gone. Graphic
# violence, nudity, sex, drugs and medical scenes are filtered at every tier: nothing in the
# free list tells a PG-13 one from an R one.
# What is only heard or talked about under no heading (vidangel.HEARD) is on at G alone where nobody wrote what it
# is. Where they did, levels.heard decides (starts).
SCENES_OFF_BY_DEFAULT = {"Kissing": ("PG", "PG-13"), "Non-graphic Violence": ("PG-13",),
                         vidangel.HEARD_VIOLENCE: ("PG", "PG-13"), vidangel.HEARD_TALK: ("PG", "PG-13")}
# The same for a WORD heading whose tags name no listed word. "A word VidAngel marked and nobody
# can name is muted" is right for a slur; for Childish Language ("butt", "poop") it would mute
# six seconds at a time in an edition whose tier keeps "hell". On at G, where everything goes.
WORDS_OFF_BY_DEFAULT = {"Childish Language": ("PG", "PG-13")}


def section_of(group):
    """PURE. The shelf a filter sits on: its heading's own when the heading is none of the
    three (vidangel.NOT_VIOLENCE), else its category's."""
    if str(group.get("root") or "") in vidangel.NOT_VIOLENCE or group.get("key") == UNNAMED_KEY:
        return OTHER_SECTION
    return _SECTION_OF.get(group.get("category"), OTHER_SECTION)


# WHERE A SWITCH STARTS IS DECIDED FOR EACH ENTRY (2026-12-29), by what VidAngel's people wrote of it:
# levels.grade for a scene or a remark, the word they spelled for a word. The row's own rule
# (default_for, the tables above) is what is left where they wrote nothing, or nothing anybody can read.
# So a row is on, off or partly on, and `starts` is the one place that is asked: the page, the scan and
# the edition's name would disagree if any of them went by the row.
RULE = 3


# WHO JUDGES A SENTENCE ON TRUST for the kinds of READ (grade and floor, as levels has them). Its grade is what the page counts
# by until the film is read, and the limit of the reading: one step milder at most. Everything else, and everything with
# Trust off, asks `levels` itself, so another judge here moves nothing but those kinds on Trust (decided 2026-12-30).
JUDGE = judge


def _judge(root):
    return JUDGE if _WEIGHED.get(root) in READ else levels


@functools.lru_cache(maxsize=65536)
def _graded(mapped_to, root, leaf, kind, assault, description):
    return _judge(root).grade({"mapped_to": mapped_to, "root": root, "leaf_id": leaf, "type": kind,
                               "assault": assault, "description": description})


@functools.lru_cache(maxsize=65536)
def _too_much(mapped_to, root, leaf, kind, assault, description):
    """PURE. The hard rules of a scene on Trust: those of whoever judges it there, else the floor's."""
    if JUDGE is levels or _judge(root) is not JUDGE:
        return _on_the_floor(mapped_to, root, leaf, kind, assault, description)
    return JUDGE.hard({"mapped_to": mapped_to, "root": root, "leaf_id": leaf, "type": kind, "assault": assault, "description": description})


def _seen(tag):
    """PURE. What of an entry a judge is asked about."""
    return (tag.get("mapped_to"), tag.get("root"), tag.get("leaf_id"), tag.get("type"), bool(tag.get("assault")), str(tag.get("description") or ""))


@functools.lru_cache(maxsize=65536)
def _on_the_floor(mapped_to, root, leaf, kind, assault, description):
    return levels.floor({"mapped_to": mapped_to, "root": root, "leaf_id": leaf, "type": kind,
                         "assault": assault, "description": description}) if mapped_to in vidalign.VISUAL_CATS else ()


@functools.lru_cache(maxsize=4096)
def _spelled(description):
    """PURE. (the words with a level that a description spells, whether each of its words is one)."""
    what, said = slotfit.meaning(description)
    if what != "word":
        return (), False
    found, whole = slotfit.spelled(said)
    return tuple(sorted(found)), whole


def starts(tag, group, lx, tier, trusting=True, guess=False):
    """PURE. What this film's level does with ONE entry: "filter", "mute" or "keep". A word that is
    seen starts where the same word starts when it is said; its "mute" is a cover in the picture.
    `trusting`: the toggle beside the level (trusts). Off, no entry is judged. `guess`: see `judged`."""
    on = "filter" if group["kind"] == "scene" else "mute"
    if group["kind"] == "word":
        if tag.get("symbol"):                 # a flag of its time is no swear word (written.symbol)
            return "keep"
        if tag.get("goddamn"):
            return "mute" if vidalign._would_mute(("goddamn",), lx, tier) else "keep"
        words, whole = _spelled(str(tag.get("description") or ""))
        if words and vidalign._would_mute(words, lx, tier):
            return "mute"
        # A word the level keeps, beside one no list has ("*h m* g*d"): the leaf says whether it is one
        # of its own family. Where the row names no word either, the row's own rule holds. So it does for a
        # slur that is read as a milder word.
        if words and (whole or group.get("kinds") is not None) \
                and not vidalign.misread(words, slotfit.FAMILIES.get(group.get("root")), lx):
            return "keep"
        if slotfit.meaning(tag.get("description"))[0] == "word":
            return default_for(group, lx, tier)
    if group.get("root") in vidangel.HEARD.values():
        # levels.grade judges what is SEEN. Nothing is, here.
        least = levels.heard(tag.get("description"), group["root"] == vidangel.HEARD_VIOLENCE)
        if least is None or tier not in levels.LEVELS:
            return default_for(group, lx, tier)
        return on if levels.LEVELS.index(least) > levels.LEVELS.index(tier) else "keep"
    if trusting and _weighed(group) and _start(_weighed(group), tier) in RATED:
        return on if judged(tag, group, lx, tier, guess) else "keep"
    return on if unjudged(tag, group, lx, tier) else "keep"


def read_as(group):
    """PURE. Which of the kinds of READ an entry of this heading is, or None."""
    kind = _weighed(group)
    return kind if kind in READ else None


def read_for(group):
    """PURE. Does a reading of the film answer for an entry of this heading (reading.py)? For the kinds of READ. Nudity, sex, a
    kiss, words and what is only heard go by their own sentence on Trust, and tell the reader what is going on."""
    return read_as(group) is not None


_LOCKED = frozenset((levels.YOUNG, levels.CHILD, levels.ASSAULT))


def locked(tag, group):
    """PURE. Does a scene stay black whatever anybody sets (decided 2026-12-30)? By the letter of its sentence alone (levels.floor): a
    doubt (bodies.hard) keeps it out until somebody lets it in, and locks nothing. A word or a sound is never locked."""
    return group["kind"] == "scene" and not _LOCKED.isdisjoint(levels.floor(tag) or ())


def hard(tag, group):
    """PURE. The hard rules an entry stands under on Trust, () for none. No word has one, and nothing that is only heard."""
    if _weighed(group) in bodies.KINDS:
        return bodies.hard(tag)
    return () if group["kind"] == "word" or group.get("root") in vidangel.HEARD.values() else _too_much(*_seen(tag))


def alone(tag, group, lx):
    """PURE. The mildest level an entry may stay at by its own sentence, None: at none, or nobody can say. A word, and what is
    only heard, goes by the levels' own table."""
    if group["kind"] == "word" or group.get("root") in vidangel.HEARD.values():
        return next((l for l in _THREE if starts(tag, group, lx or _word_list(), l, False) == "keep"), None)
    if _weighed(group) in bodies.KINDS:
        return bodies.grade(tag)
    said = None if hard(tag, group) else _graded(*_seen(tag))
    return said if said in _THREE else None


def because(tag, group):
    """PURE. One sentence why `alone` says so, "" for what the judge is not asked about."""
    if _weighed(group) in bodies.KINDS:
        return bodies.because(tag)
    kinds = hard(tag, group)
    if kinds:
        return "Never left in: %s." % kinds[0]
    return judge.stays(_as_judged(tag))[1] if read_for(group) else ""


def _as_judged(tag):
    return dict(zip(("mapped_to", "root", "leaf_id", "type", "assault", "description"), _seen(tag)))


def cause(tag, group):
    """PURE. The same in a word or two, as the judge has it ("shot, and blood")."""
    got = judge.rule(_as_judged(tag)) if read_for(group) and _weighed(group) not in bodies.KINDS else None
    return got[1] if got else ""


def judged(tag, group, lx, tier, guess=False):
    """PURE. THE ONE CALL TO THE JUDGE: does Trust filter this entry at this level, by how bad it is? The film's reading says
    it where there is one (reading.py: the entry's `read`), else the sentence by itself. In doubt it is filtered: without an
    answer, and at a level nobody knows. What stands on the floor always is, whatever a reading says of it: anybody who may
    be under 18 in a scene of a body, sexual violence, abuse and the rest of levels.FLOOR. Of a body (bodies.py) nothing
    stays that nobody looked at: what its sentence lets stay is a guess, for the page (`guess`)."""
    own = tag.get("read")
    stays = own.get("stays") if isinstance(own, dict) else alone(tag, group, lx) if guess or _weighed(group) not in bodies.KINDS else None
    return stays not in _THREE or tier not in _THREE or _THREE.index(stays) > _THREE.index(tier) or bool(hard(tag, group))


def weighs(plan, tags, lx, tier):
    """PURE. Does anything in this list stand on Trust that a reading answers for? Then the film is read before it is
    decided (pass1)."""
    plan = by_hand(plan, lx, tier) or {}
    for t in tags or []:
        g = group_of(t)
        if g is None or not read_for(g):
            continue
        own = chosen(plan, g, t.get("tag_id"))
        if own in RATED or own is None and setting(plan, tier, _weighed(g)) in RATED:
            return True
    return False


def rating(plan, tag, lx, tier):
    """PURE. The rating by which ONE entry is weighed (RATED): its row's, else its setting's. None where all or nothing of it goes."""
    g = group_of(tag)
    if g is None:
        return None
    plan = by_hand(plan, lx, tier) or {}
    own, key = chosen(plan, g, tag.get("tag_id")), setting_of(tag, lx)
    own = setting(plan, tier, key) if own is None and key else own
    return own if own in RATED else None


def level_of(plan, tags, lx, tier):
    """PURE. The level a black screen of these entries is made at: the strictest rating among them, the film's own level for what is
    not weighed. What is still in sight beside it is measured by that (edges.py)."""
    own = [rating(plan, t, lx, tier) or tier for t in tags or []]
    return min(own, key=_THREE.index) if own and all(o in _THREE for o in own) else tier


def measure(moments, tags, plan, lx, tier):
    """Gives each of these black screens its `level` (level_of) where that is not the film's."""
    by_id = {str(t["tag_id"]): t for t in tags or [] if isinstance(t, dict) and t.get("tag_id") is not None}
    for m in moments or []:
        own = level_of(plan, [by_id[i] for i in map(str, (m.get("vidangel") or {}).get("tags") or []) if i in by_id], lx, tier)
        if own != tier:
            m["level"] = own


def unjudged(tag, group, lx, tier):
    """PURE. The same without any judge: what stands on the floor (levels.floor: too much for every level) is filtered,
    the rest goes by its heading's own rule. Every scene that is not on Trust goes by this where nobody moved it."""
    return bool(_on_the_floor(*_seen(tag))) or default_for(group, lx, tier) != "keep"


def default_for(group, lx, tier):
    """PURE. Where every entry of a row started until 2026-12-29, and still does where nothing readable
    was written of it (starts): a word the tier mutes is on, a marked scene is on unless its heading is
    in SCENES_OFF_BY_DEFAULT, or its own row in ROWS_OFF_BY_DEFAULT, at this tier."""
    if group["kind"] == "word":
        if group.get("kinds") is None \
                and tier in WORDS_OFF_BY_DEFAULT.get(group.get("root") or "", ()):
            return "keep"
        return "mute" if vidalign._would_mute(group.get("kinds"), lx, tier) else "keep"
    if tier in SCENES_OFF_BY_DEFAULT.get(group.get("root") or "", ()):
        return "keep"
    if tier in ROWS_OFF_BY_DEFAULT.get(group.get("key") or "", ()):
        return "keep"
    return "mute" if group["kind"] == "sound" else "filter"


# WHAT A LEVEL CHANGES IS A SETTING (user-dictated 2026-12-29): each stands under the level on the film's page, a level
# moves them all, and each can be moved alone. {key: (where G, PG and PG-13 start it, name)}. For others: silly, no_shots,
# wording, setting, setting_of; which words are muted is asked of plan.decide.
#
# FOUR POSITIONS (user-dictated 2026-12-31; until then one stood for both ratings). On (True) filters everything under the setting,
# off (False) nothing, and a RATING, "PG-13" or "PG", leaves it to the app: `judged` decides for each entry by how bad it is for THAT
# rating, whatever the film's level is, and in doubt it is filtered. Every setting and every row can be put on one by hand, a single
# entry has on and off alone. In the table below TRUST is the level's own rating: what starts there stands on PG at PG and on PG-13
# at PG-13.
# THE TOGGLE BESIDE THE LEVEL (`trusts`; plan["set"]["trust"] False where it was turned off) takes everything off Trust: the
# five stand where the level had them before there was any (_WITHOUT), to the last entry.
# Six settings are a whole heading (_WEIGHED). Of the other headings every entry the three levels do not treat alike falls
# under one setting, by the levels it is on at (_SETTING_OF; counted over 4,220 lists). One that gets a new step
# (levels.py) needs a line in both; until then its entries follow the level alone and `unnamed` finds them.
RATED = ("PG-13", "PG")
TRUST = "trust"                           # in a saved plan: the toggle (False), and until 2026-12-31 a position (_rated)
SETTINGS = {
    "strong": ((True, True, False), "Strong swear words"),
    "mild": ((True, False, False), "Mild swear words"),
    "god": ((True, True, False), "God's name"),
    "childish": ((True, False, False), "Childish words"),
    "kissing": ((True, False, False), "Kissing"),
    "clothes": ((True, True, False), "Revealing clothes"),
    "nudity": ((True, TRUST, TRUST), "Nudity"),        # these three are rows of their headings, not the whole of them (bodies.ROWS)
    "sex": ((True, TRUST, TRUST), "Sex scenes"),
    "suggestive": ((True, TRUST, TRUST), "Sexual content"),
    "violence": ((True, TRUST, TRUST), "Non-graphic violence"),
    "graphic": ((True, TRUST, TRUST), "Graphic violence"),
    "gore": ((True, True, True), "Gore"),
    "drugs": ((True, TRUST, TRUST), "Drugs and alcohol"),
    "medical": ((True, TRUST, TRUST), "Medical and body"),
    "marked": ((True, True, True), UNNAMED_TITLE),
    "heard_violence": ((True, False, False), "Violence only heard or talked about"),
    "crude_talk": ((True, True, False), "Crude talk"),
    "talk": ((True, False, False), "Talk about hard subjects"),
    "silly": ((True, False, False), "Silly words"),
    "shots": ((True, TRUST, TRUST), "Gunshots"),       # on: never a shot, another sound; off: a shot, soft and far off
}
_WEIGHED = {"Non-graphic Violence": "violence", "Graphic Violence": "graphic", "Gore": "gore", "Drugs & Alcohol": "drugs",
            "Medical & Body Process": "medical", UNNAMED_TITLE: "marked"}
TRUSTED = tuple(k for k in SETTINGS if k != "silly")    # the settings that have the ratings: which word stands in is no filter
# Where a level has the ones that start on Trust while the toggle is off: on, but for these. None: off, except for what is
# too much for every level. Off by hand is off for all of them.
_WITHOUT = {"violence": {"PG-13": None}, "shots": {"PG": False, "PG-13": False}}
WORDING = "wording"                       # the last: a level instead of on and off
# These reach the words that are heard and that nobody marked, too: they mean something in a film whose list has none.
OF_WORDS_HEARD = ("strong", "mild", "god")
OF_WORDS = OF_WORDS_HEARD + ("childish",)
_THREE = levels.LEVELS[:3]
READ = ("violence", "graphic", "gore", "drugs", "medical") + bodies.KINDS      # the settings a reading of the film answers for (read_for)
_SETTING_OF = {("Kissing", ("G",)): "kissing", ("Nudity & Immodesty", ("G", "PG")): "clothes",
               (vidangel.HEARD_VIOLENCE, ("G",)): "heard_violence",
               (vidangel.HEARD_TALK, ("G", "PG")): "crude_talk", (vidangel.HEARD_TALK, ("G",)): "talk"}
_TOLD_AS = {"G": "gentle wording", "PG": "plain wording", "PG-13": "exact wording"}


def _moved(plan):
    """PURE. What he moved among the settings himself, by key."""
    own = plan.get("set") if isinstance(plan, dict) else None
    return own if isinstance(own, dict) else {}


def _position(key, own):
    """PURE. Is `own` a position this setting has?"""
    return isinstance(own, bool) or own in RATED and key in TRUSTED


def _rated(own, tier):
    """PURE. A position as it is called today. One saved as TRUST went by the film's level; None where that is no rating."""
    return own if own != TRUST else tier if tier in RATED else None


def _today(plan, tier):
    """PURE. The same for a whole plan. At G, which is no rating, what was saved as TRUST goes back to where the level has it."""
    rows, own = plan.get("groups") or {}, _moved(plan)
    if TRUST not in rows.values() and TRUST not in own.values():
        return plan
    out = dict(plan, groups={k: _rated(v, tier) for k, v in rows.items() if _rated(v, tier) is not None})
    if own:
        out["set"] = {k: _rated(v, tier) for k, v in own.items() if _rated(v, tier) is not None}
    return out


def trusts(plan):
    """PURE. Does the toggle beside the level stand on? It does until he turns it off."""
    return _moved(plan).get(TRUST) is not False


def _start(key, tier, trusting=True):
    """PURE. Where a level starts a setting. At a level nobody knows a scene is filtered and nothing else is on."""
    at = dict(zip(_THREE, SETTINGS[key][0])).get(tier, key in _WEIGHED.values() or key in bodies.KINDS)
    return at if at != TRUST else tier if trusting else _WITHOUT.get(key, {}).get(tier, True)


def started(key, trusting=True):
    """PURE. {level: where it starts this setting}, for the page."""
    return {l: _start(key, l, trusting) for l in _THREE}


def _filters(plan, tier, key):
    """PURE. Is a kind of words (OF_WORDS) muted where nobody marked one? On a rating that level's own table says it."""
    own = setting(plan, tier, key)
    return bool(_start(key, own) if own in RATED else own)


def _weighed(group):
    """PURE. The setting that is a scene's whole heading, or its whole row (bodies.ROWS), else None."""
    return None if group["kind"] == "word" else _WEIGHED.get(group.get("root")) or bodies.ROWS.get(group.get("key"))


def _older(plan):
    """PURE. Was it saved before there were three positions (rule 3), with its non-graphic violence switched off? That left
    filtered what was too much for every level."""
    rule = plan.get("rule") if isinstance(plan, dict) else None
    return isinstance(rule, int) and 0 < rule < 3 and _moved(plan).get("violence") is False


def setting(plan, tier, key):
    """PURE. Where one setting stands: where he moved it (plan["set"]), else where the level has it. THE ONE PLACE THAT
    KNOWS. True, False (or None, _WITHOUT) or, for one of TRUSTED, one of RATED; for WORDING the level whose wording counts."""
    own = _moved(plan).get(key)
    if key == WORDING:
        return own if own in _THREE else tier
    own = _rated(own, tier)
    return own if _position(key, own) else _start(key, tier, trusts(plan))


def silly(plan, tier):
    """PURE. Does a silly word stand in a muted word's place (True), or a plain one? Which word it is, never how mild a
    line is worded: that is `wording`."""
    return setting(plan, tier, "silly")


def no_shots(plan, tier):
    """PURE. Is no gunshot heard behind a black screen, not even a soft one, but another sound that tells what happened
    (shotsound.py)? On says so for the whole film. Off is a shot, soft and far off, and so is a rating until each scene has
    an answer of its own."""
    return setting(plan, tier, "shots") is True


def has_violent_scene(tags):
    """PURE. Is there a black screen in this list whose shots `no_shots` decides about (dialogue.remade)? Where there is
    none the setting changes nothing, and the page does not show it."""
    for t in tags or []:
        g = group_of(t)
        if g is not None and g["kind"] == "scene" and dialogue.remade({
                "category": g["category"], "label": vidangel.UNNAMED_LABEL if g["key"] == UNNAMED_KEY else g["root"],
                "vidangel": {"descriptions": [t.get("description")]}}) == "violent":
            return True
    return False


def wording(plan, tier):
    """PURE. The level whose wording a line gets: how plainly it says what happened. It opens no filter."""
    return setting(plan, tier, WORDING)


def _named(kind, root, on):
    """PURE. The setting of what is `on` at these levels, under this heading; None where nobody named one."""
    if kind != "word":
        return _SETTING_OF.get((root, on))
    if on == ("G", "PG"):
        return "god" if root == "Blasphemy" else "strong"
    return ("childish" if root == "Childish Language" else "mild") if on == ("G",) else None


@functools.lru_cache(maxsize=1)
def _word_list():
    return lexicon.Lexicon()


def _on_at(tag, group, lx):
    return tuple(l for l in _THREE if starts(tag, group, lx, l) != "keep")


def setting_of(tag, lx=None):
    """PURE. The key of the setting an entry stands under: its heading's where that has Trust. Elsewhere None where the
    three levels treat it alike."""
    group = group_of(tag)
    if group is None:
        return None
    return _weighed(group) or _named(group["kind"], group.get("root"), _on_at(tag, group, lx or _word_list()))


def unnamed(tag, lx=None):
    """PURE. (heading, levels it is on at) of an entry the levels treat differently and no setting stands for, else
    None. There must be none: test_plan asks it, and it was asked of all 4,220 lists."""
    group = group_of(tag)
    on = () if group is None or _weighed(group) else _on_at(tag, group, lx or _word_list())
    return (group["root"], on) if 0 < len(on) < 3 and _named(group["kind"], group.get("root"), on) is None else None


def stands(plan, tag, group, lx, tier):
    """PURE. What is done with ONE entry he did not switch himself: what its setting says where he moved that, else
    what the level does."""
    moved = _moved(plan)
    if moved:
        key = setting_of(tag, lx)
        own = _rated(moved.get(key), tier)
        if key and _position(key, own):
            if own in RATED:
                own = judged(tag, group, lx, own)
            elif key == "violence" and _older(plan):
                own = unjudged(tag, group, lx, "PG-13")
            return _does(group, own)
    return starts(tag, group, lx, tier, trusts(plan))


def renewed(plan, tags, lx, tier):
    """PURE. An older plan (_older) in today's positions, for a list of entries: each stands as it stood, and one that its
    setting would move now has a switch of its own."""
    if not _older(plan):
        return plan
    out = dict(plan, groups=dict(plan.get("groups") or {}), tags=dict(plan.get("tags") or {}), rule=RULE)
    for t in tags or []:
        a = action_for(plan, t, lx, tier)
        if a is not None and t.get("tag_id") is not None and a != action_for(out, t, lx, tier):
            out["tags"][str(t["tag_id"])] = a
    return out


def saved(plan, lx, tier):
    """PURE. A plan as it is kept: by_hand, under today's rule. An older one keeps its number, for it takes the film's list
    to say it anew (renewed)."""
    plan = by_hand(plan, lx, tier)
    return plan if _older(plan) else dict(plan, rule=RULE)


def mutes(tags, plan, lx, tier):
    """PURE. The kinds of words (OF_WORDS) of which this edition mutes ANY: the setting is on, or one row or entry under
    it was switched on by hand. None where that is just what the level mutes. For whoever writes a line for the black
    screen (describe.words_muted): a kind too many only makes a line milder, one too few prints a muted word."""
    plan = by_hand(plan, lx, tier) or {}
    out = set(k for k in OF_WORDS if _filters(plan, tier, k))
    for t in tags or []:
        g = group_of(t)
        if g is not None and g["kind"] == "word" and action_for(plan, t, lx, tier) != "keep":
            out.add(setting_of(t, lx))
    return None if out & set(OF_WORDS) == set(k for k in OF_WORDS if _filters(None, tier, k)) else [k for k in OF_WORDS if k in out]


def filtered_tags(tags, plan, lx, tier):
    """PURE. `tags` without the tags of the PICTURE the plan keeps: scenes, and words that are seen. The
    tags of words that are said all stay: a kept word still has to be pinned, so its card can be marked
    kept instead of left undecided."""
    out = []
    for t in tags or []:
        g = group_of(t)
        if g is not None and (g["kind"] != "word" or t.get("seen")) and action_for(plan, t, lx, tier) == "keep":
            continue
        out.append(t)
    return out


def unheard_wanted(rows, unheard, tags, plan, lx, tier):
    """PURE. `unheard` (indices into `rows`, vidalign.unheard_rows) without the marked words the
    chosen filters KEEP: a word nobody heard is listened for again and then muted as a whole
    slot, and neither is worth doing for a filter that is switched off. A tag the plan cannot
    speak for stays in (it is muted, the cautious side), and with no plan every index stays."""
    if not isinstance(plan, dict):
        return list(unheard or [])
    by_id = {}
    for t in tags or []:
        if isinstance(t, dict) and t.get("tag_id") is not None:
            by_id[str(t["tag_id"])] = t
    out = []
    for i in unheard or []:
        try:
            t = by_id.get(str(rows[i]["tag_id"]))
        except (IndexError, KeyError, TypeError):
            continue
        if t is not None and action_for(plan, t, lx, tier) == "keep":
            continue
        out.append(i)
    return out


def card_tier(plan, tier):
    """PURE. The tier the scan cards WORDS at. With the filters chosen up front that is every
    listed word (lexicon.EVERY): the choices say what is muted, and a word the film's tier
    keeps can only be switched on if the scan made a card for it. Without a plan the tier is
    the only rule there is, so it stays the tier."""
    return lexicon.EVERY if isinstance(plan, dict) else tier


def prune_to_tier(moments, tier):
    """PURE. `moments` without the word cards that exist only because the scan carded at
    lexicon.EVERY: the ones this tier keeps. For a film whose choices could NOT be applied
    (VidAngel's list not confirmed for the file): it is not made, and its map must not say that
    words the tier allows were waiting for an answer."""
    floors = lexicon.TIERS.get(tier) or lexicon.TIERS["PG"]
    out = []
    for m in moments or []:
        if isinstance(m, dict) and m.get("category") == "language":
            floor = floors.get(m.get("label"))
            try:
                sev = int(m.get("severity") or 0)
            except (TypeError, ValueError):
                sev = 0
            if floor is not None and sev < floor:
                continue
        out.append(m)
    return out


def _families():
    """{leaf_id: (key, title, kinds)}. Leaves that share a word are ONE choice: VidAngel files
    "goddamn" under two leaves (60 and 81), and offering "damn / goddamn" twice with two switches
    that could disagree would be a question with no answer."""
    leaves = sorted(slotfit.LEAF_WORDS)
    parent = {l: l for l in leaves}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i, a in enumerate(leaves):
        for b in leaves[i + 1:]:
            if set(slotfit.LEAF_WORDS[a]) & set(slotfit.LEAF_WORDS[b]):
                parent[find(b)] = find(a)
    fam = {}
    for l in leaves:
        fam.setdefault(find(l), []).append(l)
    out = {}
    for _root, members in fam.items():
        kinds = []
        for l in members:
            for k in slotfit.LEAF_WORDS[l]:
                if k not in kinds:
                    kinds.append(k)
        row = ("word:" + sorted(kinds)[0], ", ".join(kinds), tuple(kinds))
        for l in members:
            out[l] = row
    return out


FAMILIES = _families()

# WHERE A WORD OF NO HEADING GOES (written.TWIN: nearly all of them are seen, not said): to the row of the
# same word under its heading, so that one switch is the word. Its leaf says which word; the last one, 77, is
# any other, and goes where VidAngel files the said one (MEASURED on 929 films: "dick" 897 of 897 under Sexual
# Reference, though the leaf of "prick" has it too). What is on no row of its own is Profanity, as "bastard",
# "bugger" and "screw" are.
_SEEN_UNDER = {"Sexual Reference": ("cock", "cunt", "dick", "pussy", "douche"),
               "Childish Language": ("balls", "penis"),
               "Racial & Bigoted Slurs": ("kraut",)}


def _row_of_the_word(tag):
    """PURE. (key, title, kinds, root) of the row a word of no heading belongs to."""
    row = FAMILIES.get(written.TWIN[tag["leaf_id"]])
    if row:
        return row + ("Profanity",)
    what, said = slotfit.meaning(tag.get("description"))
    if what == "word" and len(said) == 1:
        for root, words in _SEEN_UNDER.items():
            if any(slotfit._fits(said[0], w) for w in words):
                return "words:" + root, "%s, other words" % root, None, root
        is_one = slotfit._written_kinds(said) or ()
        for key, title, kinds in FAMILIES.values():
            if any(k in kinds for k in is_one):
                return key, title, kinds, {"word:damn": "Blasphemy", "word:dick": "Sexual Reference"}.get(key, "Profanity")
    return "words:Profanity", "Profanity, other words", None, "Profanity"


def group_of(tag):
    """PURE. {key, kind, category, title, kinds} for one VidAngel tag — the choice it falls
    under — or None for a tag Expurgate has no filter for (Credits)."""
    if not isinstance(tag, dict):
        return None
    cat = tag.get("mapped_to")
    root = str(tag.get("root") or "").strip()
    # WHAT VIDANGEL TAKES AWAY IS PART OF THE CHOICE (2026-12-27) FOR A SCENE HEADING: a tag
    # under one that takes only the SOUND is a mute, not a black screen. It is filed under its
    # heading, on its heading's shelf, as its own switch: it does something different to the
    # film from the rest of the heading, and the count beside a switch has to be the count of
    # that thing.
    # A WORD heading's tag is a word whatever VidAngel takes there (decided 2026-12-28: a
    # swear word alone never takes the picture). For a day
    # one that takes the picture had a row of its own, "Profanity, black screen"; it is
    # counted with its word now and its row is gone.
    takes_picture = vidangel.picture(tag)
    if cat in vidalign.VISUAL_CATS and not takes_picture:
        root = root or cat.capitalize()
        return {"key": "sound:" + root, "kind": "sound", "category": cat, "kinds": None, "root": root,
                "title": root if root in vidangel.HEARD.values() else "%s, sound only" % root}
    if cat == "language" and tag.get("leaf_id") in written.TWIN:
        key, title, kinds, root = _row_of_the_word(tag)
        return {"key": key, "kind": "word", "category": cat, "title": title, "kinds": kinds, "root": root}
    if cat == "language":
        try:
            fam = FAMILIES.get(int(tag.get("leaf_id")))
        except (TypeError, ValueError):
            fam = None
        if fam:
            return {"key": fam[0], "kind": "word", "category": cat, "title": fam[1],
                    "kinds": fam[2], "root": root or "Language"}
        root = root or "Language"
        return {"key": "words:" + root, "kind": "word", "category": cat,
                "title": "%s, other words" % root, "kinds": None, "root": root}
    if cat in vidalign.VISUAL_CATS:
        if vidangel.unnamed(tag):
            # A scene VidAngel marks under a category its free list never names. One row,
            # called no more than that; its "root" is its own title so the page draws it as
            # a row, not under an empty heading.
            return {"key": UNNAMED_KEY, "kind": "scene", "category": cat,
                    "title": UNNAMED_TITLE, "kinds": None, "root": UNNAMED_TITLE}
        root = root or cat.capitalize()
        if vidangel.gesture(tag):
            # A gesture filed under a scene heading (live-caught 2026-12-27: Drive's only
            # entry under Sex is a raised middle finger). Its own row for the same reason as
            # the two above: it is a different thing, the screen says so ("a crude gesture")
            # and it keeps its sound while somebody speaks, which a sex scene never does.
            return {"key": "gesture:" + root, "kind": "scene", "category": cat,
                    "title": "%s, crude gesture" % root, "kinds": None, "root": root}
        if vidangel.apart(tag) == vidangel.CONTENT_LABEL:
            # Sexual content that is no scene (MEASURED 2026-12-28: Pulp Fiction's leaf 36 is
            # a bar, a blown skirt, two men tied to chairs). Its own row for the gesture's
            # reasons: the screen says what it is and its sound follows what is said.
            return {"key": "content:" + root, "kind": "scene", "category": cat,
                    "title": "%s, sexual content" % root, "kinds": None, "root": root}
        if vidangel.apart(tag) == vidangel.IMMODESTY_LABEL:
            # The immodesty in "Nudity & Immodesty" (LOOKED AT 2026-12-28: a T-shirt, a
            # shirtless man, diner costumes). Its own row because it is the one part of
            # the heading a PG-13 edition leaves in (ROWS_OFF_BY_DEFAULT).
            return {"key": IMMODESTY_KEY_PREFIX + root, "kind": "scene", "category": cat,
                    "title": "%s, immodesty" % root, "kinds": None, "root": root}
        return {"key": "scene:" + root, "kind": "scene", "category": cat, "title": root,
                "kinds": None, "root": root}
    return None


def _of_key(key):
    """PURE. The row a saved key belongs to, as far as default_for asks: None for one nobody knows."""
    kind, _, root = str(key).partition(":")
    if kind == "word":
        for name, _title, kinds in FAMILIES.values():
            if name == key:
                return {"key": key, "kind": "word", "kinds": kinds, "root": ""}
        return None
    if kind == "words":
        return {"key": key, "kind": "word", "kinds": None, "root": root}
    if kind in ("scene", "sound", "gesture", "content", "immodesty"):
        return {"key": key, "kind": "sound" if kind == "sound" else "scene", "kinds": None,
                "root": UNNAMED_TITLE if key == UNNAMED_KEY else root}
    return None


def by_hand(plan, lx, tier):
    """PURE. A plan holding only what he switched himself, as every plan saved since 2026-12-29 does
    ("rule"). One from before has every row of the page in it: a row that stands where the old rule put
    it was not touched, and follows the new one. A single entry in it was."""
    plan = _today(plan, tier) if isinstance(plan, dict) else plan
    if not isinstance(plan, dict) or plan.get("rule"):
        return plan
    rows = {}
    for key, action in (plan.get("groups") or {}).items():
        g = _of_key(key)
        if g is None or action != default_for(g, lx, tier):
            rows[key] = action
    out = {"groups": rows, "tags": dict(plan.get("tags") or {}), "rule": RULE}
    if _moved(plan):
        out["set"] = dict(plan["set"])
    return out


def leveled(plan):
    """PURE. `plan` once a level is picked for it: every setting stands where that level has it, moved by hand or not
    (decided 2026-12-29), the toggle too, and since 2026-12-31 every row: a level puts each switch where it has it. The single
    entries he switched stay switched."""
    return dict({k: v for k, v in plan.items() if k != "set"}, groups={}) if isinstance(plan, dict) else plan


def summary(tags, tier, lx):
    """PURE. What VidAngel marks in a film, as the filters to switch: [{key, kind, category,
    section, root, title, count, seconds, actions, default, locked, tags}], language first,
    most frequent first.

    `seen` is how many of a word row's `count` are in the picture.
    `tags` is every single entry under the row, in film order, as {id, start, end, description,
    default, "set": the setting it stands under (setting_of), "judged": the rating the level starts it on where it does, "PG-13",
    "PG" and "plain": what each rating does with it and what is done without, each only where it is not the default,
    and "seen": True on such an entry, "said": True where it is in the sound too, "symbol": True where it
    is a flag or a costume and no word, "locked": True where no switch moves it (`locked`), "open": True where a reading of the film has to decide it on Trust and there is none, "why": the
    reading's one sentence where there is one} (VidAngel's seconds: each is the start of a 6-second slot; `description` is what a person
    there wrote of it, "" when nothing; `default` is where this level starts it). The row's own
    `default` is on where any of its entries is. The row is `locked` where every entry of it is: else every filter has a
    switch (user-dictated 2026-12-27), and the scan cards every listed word when the filters are chosen up front (card_tier)."""
    groups, order = {}, []
    for t in tags or []:
        g = group_of(t)
        if g is None:
            continue
        row = groups.get(g["key"])
        if row is None:
            row = dict(g, count=0, seen=0, seconds=0.0, tags=[])
            groups[g["key"]] = row
            order.append(g["key"])
        row["count"] += 1
        row["seen"] += 1 if t.get("seen") else 0
        try:
            a, b = float(t.get("start", 0)), float(t.get("end", 0))
        except (TypeError, ValueError):
            a = b = 0.0
        if g["kind"] == "scene":
            row["seconds"] += abs(b - a) + slotfit.SLOT_S
        if t.get("tag_id") is not None:
            row["tags"].append({"id": str(t["tag_id"]), "start": min(a, b), "end": max(a, b),
                                "description": t.get("description") or "",
                                "default": starts(t, g, lx, tier, guess=True), "set": setting_of(t, lx)})
            entry = row["tags"][-1]
            if locked(t, g):
                entry.update(default=_does(g, True), locked=True)
                continue
            if _weighed(g) and _start(_weighed(g), tier) in RATED:
                entry["judged"] = tier
            if read_for(g):
                if isinstance(t.get("read"), dict):
                    entry["why"] = str(t["read"].get("why") or "")
                elif not hard(t, g):
                    entry["open"] = True
            for name, does in [(r, _does(g, judged(t, g, lx, r, True))) for r in RATED] + [("plain", starts(t, g, lx, tier, False))]:
                if does != entry["default"]:
                    entry[name] = does
            row["tags"][-1].update({k: True for k in ("seen", "said", "symbol") if t.get(k)})
    out = []
    for key in order:
        g = groups[key]
        g["actions"] = list(SCENE_ACTIONS if g["kind"] == "scene" else WORD_ACTIONS)
        g["default"] = next((t["default"] for t in g["tags"] if t["default"] != "keep"), "keep") \
            if g["tags"] else default_for(g, lx, tier)
        g["locked"] = bool(g["tags"]) and all(t.get("locked") for t in g["tags"])
        g["section"] = section_of(g)
        g["seconds"] = round(g["seconds"], 1)
        g["tags"].sort(key=lambda r: (r["start"], r["id"]))
        g.pop("kinds", None)
        out.append(g)
    out.sort(key=lambda g: (SECTIONS.index(g["section"]), _CAT_ORDER.get(g["category"], 9),
                            -g["count"], g["title"]))
    return out


def _name_in_a_title(g):
    """PURE. A filter's name as it reads inside a LIST of filters. A row's own title can hold
    commas ("damn, goddamn, god"; "Profanity, black screen"), and in a comma-separated list
    that reads as three filters. A swear word is not written out: Plex shows the name."""
    title = str(g.get("title") or "")
    if str(g.get("key") or "").startswith("word:"):
        return starred.starred(title.replace(", ", "+"), starred.IN_A_FILE_NAME)
    return title.replace(", ", " ")


def _does(group, on):
    return ("filter" if group["kind"] == "scene" else "mute") if on else "keep"


def custom(tags, plan, lx, tier):
    """PURE. The CUSTOM filters: how the chosen switches differ from where this film's tier
    starts them, as {"also": [name], "keeps": [name]} in the filter screen's order. `also` is
    filtered although the tier would leave it; `keeps` is left in although the tier would
    filter it. A setting he moved is said once, by its own name, and only where the film has something under it; what
    he switched in the list differs from that, counted entry by entry (`stands`): the whole row by its name, fewer
    as "2 of Kissing". "told", there only where he moved one of them: which words, which wording, and what he put on Trust.

    Decided 2026-12-27, on the first edition to reach Plex: the edition's name says the level and then
    whatever was switched by hand. The tier alone told two editions of
    one film apart only when their tiers differed; two PG copies, one with every kiss blacked
    out, were the same name and the second replaced the first.

    Total: no plan, or one that is not a plan, is "every default" and gives two empty lists."""
    p = renewed(by_hand(normalize(plan), lx, tier), tags, lx, tier) or {"groups": {}, "tags": {}}
    out, rows = {"also": [], "keeps": []}, summary(tags, tier, lx)
    under = {t["set"] for g in rows for t in g["tags"]} | set(OF_WORDS_HEARD)
    told = [] if silly(p, tier) == silly(None, tier) else ["silly words" if silly(p, tier) else "plain words"]
    told += [] if wording(p, tier) == tier else [_TOLD_AS[wording(p, tier)]]
    # The toggle beside the level is said once: off where the level starts on it, on where it does not (at G it is PG's).
    five = [k for k, (at, _name) in SETTINGS.items() if TRUST in at]
    here = [k for k in five if k in under]
    toggled = bool(here) and _start(here[0], tier) not in RATED and all(setting(p, tier, k) == "PG" for k in here)
    if toggled or here and _start(here[0], tier) in RATED and not trusts(p):
        told.append("with trust" if toggled else "without trust")
    for key, (_starts, name) in SETTINGS.items():
        now, name = setting(p, tier, key), name if key == "god" else name[0].lower() + name[1:]
        if key == "silly" or key not in under and key != "shots" or now == _start(key, tier, trusts(p)) \
                or toggled and key in five and now == "PG":
            continue
        if now in RATED:
            told.append("%s at %s" % (name, now))
        elif key == "shots" and now:
            told.append("no gunshots")
        elif key == "shots":
            told.append("soft gunshots")
        else:
            out["also" if now else "keeps"].append(name)
    if told:
        out["told"] = told
    for g in rows:
        name, base, row = _name_in_a_title(g), {}, p["groups"].get(g["key"])
        if row in RATED and not all(t["set"] and setting(p, tier, t["set"]) == row for t in g["tags"]):
            out.setdefault("told", []).append("%s at %s" % (name, row))
        for t in g["tags"]:
            own = row if row in RATED else _moved(p).get(t["set"])
            base[t["id"]] = g["actions"][0 if own else 1] if isinstance(own, bool) else \
                t.get(own if own in RATED else "" if trusts(p) else "plain") or t["default"]
        moved = [a for a, was in ((_by_hand(p, g, t["id"]) or base[t["id"]], base[t["id"]]) for t in g["tags"]) if a != was]
        off = moved.count("keep")
        for n, where in ((len(moved) - off, "also"), (off, "keeps")):
            if n:
                out[where].append(name if n == len(g["tags"]) else "%d of %s" % (n, name))
    return out


def normalize(raw):
    """PURE. A plan as stored: {"groups": {key: action, or one of RATED}, "tags": {tag_id: action}}, "rule" where
    they are only what he switched himself (by_hand), "set" where he moved settings (setting), with anything that is not a known action dropped. None when `raw` is not a plan at all — "no
    plan" and "an empty plan" are different: the first is a film nobody has chosen for yet, the
    second means "every default". NOTHING IS LEFT OUT FOR BEING TOO MUCH: only the first 400 switches were kept
    until 2026-12-29, without a word, and Pulp Fiction's list alone has 721 entries."""
    if not isinstance(raw, dict):
        return None
    out = {"groups": {}, "tags": {}}
    for field in ("groups", "tags"):
        src = raw.get(field)
        if not isinstance(src, dict):
            continue
        for k, v in src.items():
            if isinstance(k, (str, int)) and (v in ACTIONS or field == "groups" and v in RATED + (TRUST,)):
                out[field][str(k)[:120]] = v
    if isinstance(raw.get("rule"), int) and raw["rule"] > 0:
        out["rule"] = raw["rule"]
    own = {k: v for k, v in _moved(raw).items() if (v in _THREE if k == WORDING else v is False if k == TRUST
                                                 else k in SETTINGS and (_position(k, v) or v == TRUST and k in TRUSTED))}
    if own:
        out["set"] = own
    return out


def _allowed(group, action):
    if action is None:
        return None
    ok = SCENE_ACTIONS if group["kind"] == "scene" else WORD_ACTIONS
    return action if action in ok else None


def chosen(plan, group, tag_id=None):
    """PURE. What he set for one entry himself: its own switch, else its row's, which can be one of RATED, else None."""
    a = _allowed(group, (plan.get("tags") or {}).get(str(tag_id)))
    row = (plan.get("groups") or {}).get(group["key"])
    return a if a is not None else row if row in RATED else _allowed(group, row)


def _by_hand(plan, group, tag_id):
    """PURE. The same where it is On or Off, else None."""
    a = chosen(plan, group, tag_id)
    return None if a in RATED else a


def action_for(plan, tag, lx, tier):
    """PURE. What the plan does with ONE VidAngel tag: what he set for it himself, else what its setting says, else
    where this film's level starts it. None for a tag with no filter. One that is `locked` is filtered whatever he set."""
    g = group_of(tag)
    if g is None:
        return None
    if locked(tag, g):
        return _does(g, True)
    plan = by_hand(plan, lx, tier) or {}
    own = chosen(plan, g, tag.get("tag_id"))
    return _does(g, judged(tag, g, lx, own)) if own in RATED else own or stands(plan, tag, g, lx, tier)


def _of_a_word(plan, base, category, lx, tier, under=()):
    """PURE. "mute" or "keep" for one listed word: his choice for its row, else its setting, else the level. `under`:
    the settings of the entries it stands on. The word VidAngel files as childish goes with that entry, though a word
    list knows no such heading."""
    groups = plan.get("groups") or {}
    for key, _title, kinds in FAMILIES.values():
        if base in kinds and groups.get(key) in WORD_ACTIONS:
            return groups[key]
        if base in kinds and groups.get(key) in RATED:
            return "mute" if vidalign._would_mute((base,), lx, groups[key]) else "keep"
    if _moved(plan):
        key = _named("word", "Blasphemy" if category == "deity" else "", tuple(l for l in _THREE if vidalign._would_mute((base,), lx, l)))
        if key:
            its = [k for k in under if k and SETTINGS[k][0] == SETTINGS[key][0]] or [key]
            return "mute" if any(_filters(plan, tier, k) for k in its) else "keep"
    return "mute" if vidalign._would_mute((base,), lx, tier) else "keep"


def _by_its_word(m, plan, lx, tier, under=()):
    """PURE. What becomes of the listed words in a card's own text, the strongest of them (_of_a_word). None when no
    word of it is listed."""
    best = None
    for w in str(m.get("text") or "").replace("/", " ").split():
        hit = lx.match(w) if lx is not None else None
        if not hit:
            continue
        a = _of_a_word(plan, hit[2], hit[0], lx, tier, under)
        if best is None or _STRENGTH[a] > _STRENGTH[best]:
            best = a
    return best


def _heard_only_action(m, plan, lx, tier):
    """A word the scan heard that VidAngel has no tag for. It follows the choice made for ITS
    word ("shit: keep" keeps every one of them, tagged or not); a word with no choice follows
    its setting, and where nobody moved that the film's tier, exactly as a tagged one does (the scan cards every listed word now, so
    "it is a card" no longer means "the tier mutes it")."""
    plan = by_hand(plan, lx, tier) or {}
    best = _by_its_word(m, plan, lx, tier)
    if best is not None:
        return best
    # Nothing in the card's text is a listed word (a slot-wide card, an older map): the card's
    # own category and severity against the tier, and muted when even that cannot be read.
    try:
        sev = int(m.get("severity") or 0)
    except (TypeError, ValueError):
        sev = 0

    def gone(at):
        floor = (lexicon.TIERS.get(at) or lexicon.TIERS["PG"]).get(m.get("label"))
        return not (floor is not None and sev and sev < floor)
    own = _moved(plan).get(_named("word", "Blasphemy" if m.get("label") == "deity" else "", tuple(l for l in _THREE if gone(l))))
    return "mute" if (own if isinstance(own, bool) else gone(own if own in RATED else tier)) else "keep"


def decide(moments, tags, plan, lx, tier):
    """Mutates `moments`: every card the plan can speak for gets its `decision` and
    `decision_source: "plan"`. Returns {"decided", "mute", "blackout", "blackout+mute", "keep",
    "left"}, and "seen" (words covered in the picture, not counted as black screens) where there are any.

      a word VidAngel's tags sit on       -> muted or kept, the strongest choice among its tags; where
                                             he set none of them himself, the word that is HEARD there
                                             has a say too ("goddamn" under a tag that reads "d*mn")
      a heard word with no tag            -> the choice for that word, else muted
      a "God bless you" (reverent)        -> kept, unless a VidAngel tag is on it
      a scene VidAngel marks, filtered    -> a black screen, with or without its sound: what
                                             the card already opens with (dialogue.annotate:
                                             a sex scene is muted, violence at PG-13 level or
                                             below is not, anything else keeps its sound
                                             while somebody speaks)
      a picture moment with no tag        -> LEFT pending: nobody chose anything for it, so the
                                             film ends there with that reason, never a guess"""
    stats = {"decided": 0, "mute": 0, "blackout": 0, "blackout+mute": 0, "keep": 0, "left": 0}
    plan = by_hand(plan if isinstance(plan, dict) else {}, lx, tier)
    by_id = {}
    for t in tags or []:
        if isinstance(t, dict) and t.get("tag_id") is not None:
            by_id[str(t["tag_id"])] = t
    for m in moments or []:
        if not isinstance(m, dict):
            continue
        va = m.get("vidangel") if isinstance(m.get("vidangel"), dict) else {}
        acts, his, under = [], False, []
        for tid in va.get("tags") or []:
            t = by_id.get(str(tid))
            a = action_for(plan, t, lx, tier) if t else None
            if a is not None:
                acts.append(a)
                his = his or _by_hand(plan, group_of(t), tid) is not None
                under += [setting_of(t, lx)] if _moved(plan) else []
        language = m.get("category") == "language"
        if language and acts and not his:
            acts.append(_by_its_word(m, plan, lx, tier, under) or "keep")
        action = None
        if acts:
            action = max(acts, key=lambda a: _STRENGTH[a])
        elif language:
            if m.get("reverent") or m.get("suggested_decision") == "doesnt_count":
                action = "keep"
            else:
                action = _heard_only_action(m, plan, lx, tier)
        elif va.get("edge"):
            # A detection that reaches OUTSIDE the scene VidAngel marks: VidAngel watched this
            # film and drew the scene's edge where it did, so the spill is kept, not guessed at.
            action = "keep"
        if action is None:
            stats["left"] += 1
            continue
        if action == "keep":
            decision = "doesnt_count"
        elif language:
            decision = "mute"
        else:
            opens = m.get("suggested_decision")
            # A word in the picture takes nothing from the sound: one that is also said has a card of its own.
            decision = opens if opens in SCENE_DECISIONS else "blackout" if m.get("category") == "seen" else "blackout+mute"
        m["decision"] = decision
        m["decision_source"] = "plan"
        stats["decided"] += 1
        what = "keep" if decision == "doesnt_count" else "seen" if m.get("category") == "seen" else decision
        stats[what] = stats.get(what, 0) + 1
    return stats


def describe(stats):
    """PURE. One plain line for the step list: "412 muted, 30 blacked out, 25 blacked out and
    muted, 61 kept"."""
    if not isinstance(stats, dict):
        return ""
    parts = []
    for key, word in (("mute", "muted"), ("blackout", "blacked out"),
                      ("blackout+mute", "blacked out and muted"), ("seen", "covered in the picture"),
                      ("keep", "kept")):
        n = int(stats.get(key) or 0)
        if n:
            parts.append("%d %s" % (n, word))
    if int(stats.get("left") or 0):
        parts.append("%d with no answer" % int(stats["left"]))
    return ", ".join(parts) or "nothing to filter"
