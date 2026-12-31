#!/usr/bin/python3
"""engine/vidangel.py — VidAngel's free timeline, fetched, cached, matched to a local film.

The chain (all plain GETs, no auth anywhere, verified 2026-12-25 — docs/VIDANGEL.md research):

  1. https://www.vidangel.com/sitemap.xml          -> movie slugs (the works search index is
                                                      INCOMPLETE: Drive 2011 and Nomadland are
                                                      absent from it entirely)
  2. content/v2/movies/?slug=<slug>                 -> the work record (id, title, year, runtime)
  3. filtering/filter-summary/?catalog_item_id=<id> -> tag_set_id (+ counts; note the param is
                                                      catalog_item_id, work_id is a 400)
  4. bff/filter-preview/<tag_set_id>/               -> THE timeline: runtime + every tag

The bff/ endpoints are undocumented internal API: they can change or start requiring auth
without notice, which is why everything fetched lands in the on-disk cache
(~/.expurgate/vidangel/, .part + os.replace like the rest of the repo). A film whose chain
fails is not made: without VidAngel's list there is nothing to filter by.

The preview's tags carry only category and timing; what a person wrote of each comes from a second
address (url_tag_set). The match is by title+year+runtime and nothing stronger exists (the search
index has no IMDB/TMDB ids), so the scan holds the list against the file's own words (slotfit).
"""
import difflib
import functools
import json
import os
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

import levels
import written

BASE = "https://api.vidangel.com/api/"
SITEMAP_URL = "https://www.vidangel.com/sitemap.xml"
UA = "python-urllib"              # says what asks, never whose it is
TIMEOUT = 30
DEFAULT_CACHE = os.path.expanduser("~/.expurgate/vidangel")

# A "NO" STANDS FOR A DAY (2026-12-28). A title's own data never changes, so a "yes" is cached
# for good; but VidAngel adds titles, and a film looked up the week before its title arrived
# stayed "no filters" for ever, Remove and add included: the same cached answers were read again.
NO_STANDS_S = 86400.0

# How every reason starts when nothing ANSWERED (unreachable() below). A film's page must never
# say "no filters for this title" because the network was down for a second.
UNREACHABLE = "The filter list could not be reached"

# Matcher floor. Below this, VidAngel does not have the film.
MIN_SCORE = 0.60

# Shows get a lower floor, and only as a second pass (2026-12-26): a show's year on VidAngel is
# the SERIES' year (BB 2008), while most local libraries are yearless at the show level, so a
# title-exact match scores 0.50 — below the movie floor, where "title exact" alone is already a
# confident match. Retrying with min_score=SHOW_MIN_SCORE and year=None lets ONLY the exact
# title through (title partial 0.30 < 0.50 still fails), so a same-name movie or wrong year can
# never steal a show.
SHOW_MIN_SCORE = 0.50

# V0's measured correspondence (docs/VIDANGEL.md "V0 results"): VidAngel top-level titles ->
# Expurgate categories. Keyed by the ROOT title string, so VidAngel renaming a leaf is
# survivable; only a renamed ROOT costs a mapping.
ROOT_MAP = {
    "Language": "language",
    "Nudity": "nudity",
    "Violence": "violence",
    # 2026-12-26: LIVE previews list second-tier titles, not the fixture names above. Saw
    # (preview 40714) and Gladiator both return Profanity, Blasphemy, Sexual Reference, Sex,
    # Nudity & Immodesty, Gore, Graphic/Non-graphic Violence and Medical & Body Process, with
    # no "Language"/"Nudity"/"Violence" node anywhere — every tag fell through to unmapped
    # (257/257 on Saw), so the step showed "matched" with zero seeds for every film. The old
    # keys stay: test fixtures and older caches use them. Credits & Extras is deliberately
    # left unmapped: credits are not the film. Kissing was unmapped too until 2026-12-27; it is
    # a filter VidAngel offers, so it is offered here (plan.SCENES_OFF_BY_DEFAULT keeps it off
    # above G unless switched on), and it is a picture filter like the rest of its shelf.
    "Profanity": "language",
    "Blasphemy": "language",
    "Racial & Bigoted Slurs": "language",
    "Sexual Reference": "language",
    # 2026-12-27: a heading VidAngel offers that was falling through to unmapped (three tags on
    # Pulp Fiction), so it had no switch. plan.WORDS_OFF_BY_DEFAULT keeps it off above G.
    "Childish Language": "language",
    "Sex": "nudity",
    "Nudity & Immodesty": "nudity",
    "Kissing": "nudity",
    "Graphic Violence": "violence",
    "Non-graphic Violence": "violence",
    "Gore": "violence",
    "Medical & Body Process": "violence",
    # 2026-12-28: a heading VidAngel offers that mapped to nothing, so it had no switch and
    # every tag under it stayed in at every tier, G included. MEASURED on Pulp Fiction by
    # looking at the frames of all 7 of its tags (120 s): a needle going into an arm, powder
    # snorted off a mirror and in a restroom, an overdose, a pipe. The bucket is the engine's
    # name for "a scene that is not sex or nudity", as for Medical & Body Process above; the
    # moment carries the heading as its label and NOT_VIOLENCE keeps it from being read as
    # violence.
    "Drugs & Alcohol": "violence",
}
# Headings that ride in the "violence" bucket and are not violence. The caption, the summary's
# question and the page's shelf read the heading; the one rule that reads the bucket alone
# ("violence at PG-13 level keeps its sound", dialogue.mild_violence) asks this first.
#
# AND SCENES MARKED UNDER A CATEGORY THE FREE LIST NEVER NAMES (2026-12-28). Every heading in
# a list names its leaves (child_ids); leaves 13, 17 and 26 are tagged in films and are the
# child of no heading in any of the four lists cached that day (Drive, Pulp Fiction, Saw and
# one more), nor in Babe's (docs/VIDANGEL.md). Their tags mapped to nothing: 9 tags, 96 s,
# left in at every tier, and nothing on the film's page said so. LOOKED AT on the two films
# here, every tag that takes the picture:
#   13  Drive 1:27:52  a man is drowned in the sea at night, from far off
#       Drive 1:32:34  two men stab each other, seen as shadows on a car park
#   17  Pulp Fiction 1:00:35  a woman revived from an overdose: blood on her face, a needle
#                             standing in her chest
#       Pulp Fiction 1:42:59, 1:49:05  two bloodied men in a basement
#   26  Pulp Fiction 0:30:47  a needle going into an arm, close
# Scenes, all of them, and none that belongs in a G or a PG edition. VidAngel's own word for
# the categories is behind its login, so the label is OURS and says only that the scene is
# marked: a caption never says more than the filing proves.
# A leaf nobody has looked at is never guessed at.
UNNAMED_LEAVES = (13, 17, 26)
UNNAMED_LABEL = "Marked scene"
# WHERE TWO OF THEM TAKE ONLY THE SOUND (2026-12-29). What VidAngel's people wrote of these, on 986 films:
# 13 (208 marks on 85) is violence nobody sees, a threat or a gunshot off screen; 26 (87 on 67) is talk of
# suicide, abortion and what is crude. 17 has none. The headings are OURS: each is a row and a mute of its
# own (`root` on the tag, so nothing merges the two and the sound that is muted has a name).
HEARD_VIOLENCE, HEARD_TALK = "Violence, sound only", "Other marked talk"
HEARD = {13: HEARD_VIOLENCE, 26: HEARD_TALK}
NOT_VIOLENCE = ("Medical & Body Process", "Drugs & Alcohol", UNNAMED_LABEL, HEARD_TALK)
# A SWEAR WORD THAT IS SEEN (2026-12-29): on a wallet, on a wall, a hand that says it. Leaves 65 to 77 are
# under no heading either, each the same word as the said leaf thirteen before it (written.TWIN): MEASURED on
# 986 films, 1,059 marks. Three of them take only the sound, a word that is said. written.of says it of every
# mark of a word, by the sentence that was written of it.
UNMAPPED = "unmapped"  # leaves under no root at all that none of the tables above names, and the credits.


# ---- PURE --------------------------------------------------------------------------------------------

def rating_of(work):
    """PURE. The film's own rating as VidAngel's record gives it ("R", "PG-13"), or None. The
    record names it two ways: a search result has `mpaa_rating`, a title fetched by its
    address has `rating` (Drive: rating "R", mpaa_rating null)."""
    if not isinstance(work, dict):
        return None
    for k in ("mpaa_rating", "rating"):
        v = work.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return None


def spelled(name):
    """PURE. A name off the NAS as it is written: its bytes come one letter each, so "Les Mis\u00e9rables" arrives with two
    letters for the one, and was no title VidAngel has. A name that is right already stays."""
    try:
        return str(name or "").encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return str(name or "")


def normalize_title(title):
    """PURE. Lowercase, drop a leading "the", a year in brackets, accents and all punctuation.
    'The Drive (2011)' and 'drive' are the same film as far as matching is concerned.

    A YEAR IN THE TITLE STAYS (2026-12-28). Every four-digit year used to be cut: "1917" and
    "2012" had no title left ("no title", so no filters), and "Blade Runner 2049" was looked up
    and matched as "Blade Runner". The year a film came out is written in brackets."""
    t = unicodedata.normalize("NFKD", spelled(title)).lower()
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = re.sub(r"[(\[]\s*(19|20)\d{2}\s*[)\]]", " ", t).strip()
    t = re.sub(r"['\u2018\u2019`]", "", t)             # Ocean's = Oceans, as VidAngel's slugs have it
    t = re.sub(r"^the\s+(?=\S)", "", t)
    t = re.sub(r"[^a-z0-9\s]", " ", t)
    return " ".join(t.split())


def match_key(title):
    """PURE. One spelling for a title however it is written: 'The Magnificent Seven' and VidAngel's
    'the-magnificent-seven', 'Fast & Furious' and 'fast-furious', 'Spider-Man' and 'Spiderman'.
    Only ever compared with another match_key; the year and the runtime tell namesakes apart."""
    words = [w for w in normalize_title(title).split() if w != "and"]
    if len(words) > 1 and words[0] == "the":
        words = words[1:]
    return "".join(words)


def heads(title):
    """PURE. The match_keys a title has up to each colon or dash in it: {"glassonion"} for "Glass Onion:
    A Knives Out Mystery". A folder's name often leaves the rest away, or has a "- The Movie" too many."""
    t = str(title or "")
    return {match_key(t[:m.start()]) for m in re.finditer(r":|\s[-\u2013\u2014]\s", t)} - {""}


def holds(a, b):
    """PURE. Do all the words of one normalized title stand in the other, side by side? By words: "It" is
    in "City" by its letters."""
    return bool(a and b) and (" %s " % a in " %s " % b or " %s " % b in " %s " % a)


def same_year(a, b):
    """PURE. A year apart is a release date, further apart a remake (catalog._find). Not known is not a no."""
    try:
        return a is None or b is None or abs(int(a) - int(b)) <= 1
    except (TypeError, ValueError):
        return True


def slugify(title):
    """PURE. Normalized title -> the slug head VidAngel uses (space -> dash, alnum only)."""
    return re.sub(r"[^a-z0-9]+", "-", normalize_title(title)).strip("-")


def score_work(local_title, local_year, local_runtime_s, work):
    """PURE. (score 0..1, reasons). Is `work` the film described locally?

    Weights: title exact 0.50 / partial 0.30, year exact 0.25 / +-1 0.10, runtime within 2%
    0.25 / within 10% 0.10, runtime outside 10% SUBTRACTS 0.30 (docs/VIDANGEL.md Risks 3:
    theatrical-vs-extended mismatch is minutes off and no affine map fixes it).

    ANOTHER YEAR IS ANOTHER FILM, AND PART OF A NAME IS NEXT TO NOTHING (2026-12-29). MEASURED on 786 film
    folders against 3,463 films: "It" would have been taken for another film of 2017 with "City" in its name, "Home" for
    "Daddy's Home", and three cartoons for films with actors that share their name and nearly their
    length. The scan refuses such a file, an hour later, and its page shows the wrong film until then.
    So a year known to be further off than one takes the title's points away, and a partial title counts
    where one is the other up to a colon or a dash (heads), else only with the same year AND length."""
    reasons = []
    if not isinstance(work, dict):
        return 0.0, ["no work record"]
    lt = normalize_title(local_title)
    wt = normalize_title(work.get("title"))
    if not lt or not wt:
        return 0.0, ["missing title"]
    score = 0.0
    lk, wk = match_key(local_title), match_key(work.get("title"))
    partly = False
    if lk == wk:
        score += 0.50
        reasons.append("title exact")
    elif lk in heads(work.get("title")) or wk in heads(local_title):
        score += 0.30
        reasons.append("title partial (%r vs %r)" % (lt, wt))
    elif holds(lt, wt):
        partly = True                 # worth its points only with the year and the length, below
        reasons.append("title partial (%r vs %r)" % (lt, wt))
    else:
        reasons.append("title mismatch (%r vs %r)" % (lt, wt))
    try:
        ly = int(local_year)
    except (TypeError, ValueError):
        ly = None
    wy = work.get("year")
    if ly is not None and wy is not None:
        try:
            wy = int(wy)
        except (TypeError, ValueError):
            wy = None
    if ly is not None and wy is not None:
        if wy == ly:
            score += 0.25
            reasons.append("year exact")
        elif abs(wy - ly) <= 1:
            score += 0.10
            reasons.append("year off by one")
        else:
            score -= 0.50
            reasons.append("year mismatch (%s vs %s)" % (wy, ly))
    try:
        lr = float(local_runtime_s)
        wr = float(work.get("runtime"))
        if lr > 0 and wr > 0:
            rel = abs(wr - lr) / lr
            if rel <= 0.02:
                score += 0.25
                if partly and "year exact" in reasons:
                    score += 0.30
                reasons.append("runtime within 2%")
            elif rel <= 0.10:
                score += 0.10
                reasons.append("runtime within 10% (%.1f%%)" % (rel * 100))
            else:
                score -= 0.30
                reasons.append("runtime mismatch (%.1f%% off)" % (rel * 100))
    except (TypeError, ValueError):
        reasons.append("runtime unknown")
    return score, reasons


def pick_work(works, local_title, local_year, local_runtime_s, min_score=MIN_SCORE):
    """PURE. (work, score, reason). The best-scoring candidate above the floor, or (None,
    score, reason) with the best attempt's score so the caller can log a near-miss."""
    best, best_score, best_reason = None, None, "no candidates"
    for w in works or []:
        score, reasons = score_work(local_title, local_year, local_runtime_s, w)
        if best_score is None or score > best_score:
            # track even negative scores: a near-miss candidate is worth reporting
            best, best_score, best_reason = w, score, "; ".join(reasons)
    if best is None:
        return None, 0.0, "no candidates"
    if best_score < min_score:
        return None, best_score, best_reason
    return best, best_score, best_reason


def slug_candidates(index, title):
    """PURE. Sitemap slugs whose title head matches the local title. VidAngel slugs end in a
    disambiguating hash segment (drive-6bfce); strip it and compare the two titles.

    BY match_key, NOT BY SPELLING (2026-12-28). "The" was dropped from the local title only, so
    not one of the 654 slugs that start "the-" (of 3,455) could ever be found, and neither could
    "breakfast-at-tiffanys" or "1917". For a title the works search does not know this index is
    the only way in, so each of them read "VidAngel has no filters for this title"."""
    want = match_key(title)
    if not want:
        return []
    return [s for s in index or []
            if match_key(re.sub(r"-[0-9a-f]{4,7}$", "", s).replace("-", " ")) == want]


def root_of(category_id, categories):
    """PURE. Leaf -> top-level category id (the 9 roots), or the id itself if it is already a
    root. Cycle-safe: an anonymous-tree leaf can point nowhere (Drive leaves 74, 13).
    2026-12-26: walk UP via child_ids membership even when the leaf's own id is not listed as
    a category — live previews carry root nodes whose child_ids name leaves that have no entry
    of their own (Saw: 255 of 257 tag leaf ids absent from the categories list). The old entry
    guard returned the leaf id itself for those, so root_of never resolved them and every tag
    fell to unmapped."""
    by_id = {c.get("id"): c for c in categories or []}
    cid = category_id
    seen = set()
    while cid not in seen:
        seen.add(cid)
        parent = None
        for c in by_id.values():
            if cid in (c.get("child_ids") or []):
                parent = c.get("id")
                break
        if parent is None:
            return cid
        cid = parent
    return cid


# WHAT VIDANGEL TAKES AWAY AT A TAG. "audio": it mutes. "audiovisual": it removes the picture
# as well. Every tag says which, and every heading has a default (Profanity "audio", Sex
# "audiovisual") that most of its tags follow — but not all: on Pulp Fiction 3 tags under Sex
# are sound only, and 13 tags under the language headings take the picture (a word written on
# a wall, a gesture, a line cut with its shot).
TAG_TYPES = ("audio", "audiovisual")
_PICTURE_BY_HEADING = ("nudity", "violence")


def picture(tag):
    """PURE. Does VidAngel take the PICTURE at this tag (True), or only the sound (False)?

    The tag's own `type` decides. A tag without one (a join stored before 2026-12-27, a test
    fixture) is read off its heading — scenes are pictures, words are sounds — which is what
    every tag was treated as before the field was kept."""
    if not isinstance(tag, dict):
        return False
    kind = tag.get("type")
    if kind in TAG_TYPES:
        return kind == "audiovisual"
    return tag.get("mapped_to") in _PICTURE_BY_HEADING


# A LEAF CAN BE A DIFFERENT THING FROM ITS HEADING (live-caught 2026-12-27 on Drive's
# debug reel: two men talking in a restaurant were captioned as a sex scene). The free
# timeline names headings only, so every tag under Sex was a sex scene: captioned as one,
# described to the summary model as one, and muted whoever spoke (dialogue.sex_scene). VidAngel's
# Sex heading has six leaves (39, 38, 40, 37, 36, 25) and one of them is not a scene at all.
# MEASURED on the two films that carry leaf 25, by looking at the frames:
#   Drive 21:06         a man answers "$430,000" with a raised middle finger, one second of a
#                       restaurant conversation between two men;
#   Pulp Fiction 53:36  a man alone at a mirror, talking, on the words "go home, jerk off".
# One slot each, nobody undressed, nobody touching, somebody speaking throughout. Of the other
# leaves, 37, 38 and 40 are scenes, 36 is not one either (below, apart()), and 39 has not
# been seen. VidAngel's own name for the leaf is behind its login (docs/VIDANGEL.md), so the
# label below is OURS, for what was seen there, and is not a heading: nothing reads it back.
GESTURE_LEAVES = (25,)
GESTURE_LABEL = "Crude gesture"


def gesture(tag):
    """PURE. Is this tag a gesture SHOWN on screen (GESTURE_LEAVES), not the scene its heading
    names? Only a tag that takes the picture: one VidAngel merely mutes stays a mute."""
    if not isinstance(tag, dict) or not picture(tag):
        return False
    try:
        return int(tag.get("leaf_id")) in GESTURE_LEAVES
    except (TypeError, ValueError):
        return False


# AND LEAF 36 IS NOT A SEX SCENE EITHER. MEASURED 2026-12-28 on Pulp Fiction, the second film
# and the only one here that carries the leaf, by looking at the frames of all 8 of its tags:
#   24:29    two men walk into a bar and talk to the barman ("What's up with them clothes?");
#            the bar is a strip club by day, nobody dancing
#   25:59    two men hug under its "Exotic Dancers" neon
#   41:35    a woman licks a cigarette paper ("Don't you hate that?" "Uncomfortable silences.")
#   42:41    a waitress's skirt is blown up over an air vent in a diner
#   1:37:35  two men tied to chairs with ball gags in a basement (96 s, then 18 s)
#   1:39:41  the same basement up to and over the assault itself (210 s; leaf 40 marks the
#            assault inside it, from 1:42:17)
#   1:49:05  a man in a leather hood hangs unconscious
# Nobody is undressed and nobody touches anybody in six of the eight. Every one was a black
# screen reading "A sex scene" with its sound off (a sex scene's sound always goes), so the
# bar conversation and Mia's line were silent, as Drive's restaurant had been. Leaves 37 (a
# couple in bed), 38 (the same couple, close on their faces) and 40 (the assault, heard from
# upstairs) were looked at the same day and ARE scenes. ONE film, not the two this file asks
# for: Drive has no tag of the leaf.
# The label is OURS and says no more than the heading does ("Sex"): sexual content, of a
# kind nobody here can name without VidAngel's own word for the leaf.
CONTENT_LEAVES = (36,)
CONTENT_LABEL = "Sexual content"

# AND ONE LEAF OF "NUDITY & IMMODESTY" IS THE IMMODESTY. LOOKED AT 2026-12-28, every tag of
# the heading in both films:
#   46  Pulp Fiction, 10 tags, 42 frames: waitresses in costume in a diner (0:35:37, 0:35:54,
#       0:42:43, the skirt over the air vent), a shirtless man waking in bed (1:23:12), a
#       woman in a long T-shirt, bare legs (1:24:01 to 1:28:03). Nobody undressed in any.
#   42  nudity: Drive's dressing room (4 tags, 1:04:24 to 1:06:42); Pulp Fiction 1:22:43
#   43  a naked man from the side, a towel held in front (Pulp Fiction 1:21:01)
#   41  nudity without detail: a shower behind frosted glass, two men stripped and hosed
#       down, seen from the waist up (Pulp Fiction 1:20:25, 2:09:55)
#   45  a man in a leather hood and harness (Pulp Fiction's basement, 1:41:43)
#   47  underwear (Pulp Fiction 1:23:48, one tag); 44 and 151 are unseen
# Read off the heading, leaf 46's black screens said "Nudity" for a T-shirt, and 138 s of
# the film were black at every level, the scene where the watch is found missing among
# them. It has its own label now (OURS, and the second half of the heading's own name), its
# own row, and is left in at PG-13 (plan.ROWS_OFF_BY_DEFAULT): a PG-13 film shows this much.
# ONE film: Drive has no tag of the leaf. Look again when a second film carries it.
IMMODESTY_LEAVES = (46,)
IMMODESTY_LABEL = "Immodesty"

# AN ASSAULT IS NOT KNOWN BY ITS LEAF ALONE. Pulp Fiction's is three tags of leaf 40 (1:42:18 to
# 1:45:24), and its black screen read "A sex scene", "A kissing scene" at G. LOOKED AT
# 2026-12-28 in the two other films cached here that carry the leaf: Saw's one tag (0:43:30)
# is two men talking in a car; Gladiator's (1:49:42) was not placed (the file here is longer than
# VidAngel's film). What tells Pulp Fiction's three apart is that VidAngel marks VIOLENCE inside
# each of them, and none over the other two. So: the leaf, with a violence heading's scene
# overlapping it (_mark_assaults). A couple's scene somebody bursts into (37, 38) is not one.
# The label is ours. The tag stays on the heading's own switch (plan.group_of).
ASSAULT_LEAVES = (40,)
ASSAULT_LABEL = "Sexual assault"
_VIOLENT_ROOTS = tuple(r for r, c in ROOT_MAP.items() if c == "violence" and r not in NOT_VIOLENCE)


def _mark_assaults(tags):
    """Sets "assault": True on the tags of one film that are an assault (above)."""
    hurt = [t for t in tags if t["root"] in _VIOLENT_ROOTS and picture(t)]
    for t in tags:
        if t["root"] == "Sex" and t["leaf_id"] in ASSAULT_LEAVES and picture(t) \
                and any(h["start"] < t["end"] and h["end"] > t["start"] for h in hurt):
            t["assault"] = True


# WHAT A PERSON WROTE OF IT TELLS MORE (2026-12-31). In 459 of 3,011 films' lists a scene was headed "A sex scene", "A kissing
# scene" at G, whose sentence tells of an attack: nearly all of them under leaf 40, the list's drawer for attacks and for talk of
# them. Only what a black screen is CALLED goes by this. What a level does with the entry the judge says, who reads the sentence
# himself and gets "assault" as before.
_FORCED = re.compile(
    r"\b(?:forc(?:es?|ed|ing) (?:[\w']+ ){0,4}?(?:down|onto|against|to (?:kiss|undress|strip|touch))"
    r"|while (?:she|he|they) (?:cr(?:y|ies)|screams?|struggles?|resists?)|(?:struggl|fight)(?:s|es?|ing) (?:[\w']+ ){0,3}?(?:free|off|away)"
    r"|(?:attempts?|tr(?:y|ies)|trying) to rape)\b")


# Outside that drawer only what can mean nothing else: a dress that is pulled down is an attack in one scene and none in the next.
_ATTACKS = re.compile(r"\b(?:rap(?:es?|ed|ing)|sexual(?:ly)? (?:assault\w*|abus\w*|attack\w*|violat\w*)|molest\w*|against (?:her|his|their) will)\b")
_READ_OUT = re.compile(r"\bread(?:s|ing)?\b")


@functools.lru_cache(maxsize=4096)
def _tells_of_attack(sentence, drawer):
    """PURE. Is an attack SEEN in the scene this sentence is of? `drawer`: it is filed under ASSAULT_LEAVES, where everything is one
    that is not only talked about or read out."""
    seen, told = levels.parts(sentence.lower())
    if not seen.strip() or _READ_OUT.search(seen):
        return False
    return bool(_FORCED.search(seen) or _ATTACKS.search(seen) or drawer and (not told.strip() or levels._ASSAULT.search(seen)))


# Each leaf only under the heading it was SEEN under.
_APART = {"Sex": dict([(n, GESTURE_LABEL) for n in GESTURE_LEAVES]
                      + [(n, CONTENT_LABEL) for n in CONTENT_LEAVES]),
          "Nudity & Immodesty": dict((n, IMMODESTY_LABEL) for n in IMMODESTY_LEAVES)}


def unnamed(tag):
    """PURE. Is this a scene VidAngel marks under a category its free list never names
    (UNNAMED_LEAVES)? Only a tag that takes the picture and has no heading."""
    if not isinstance(tag, dict) or str(tag.get("root") or "").strip():
        return False
    if tag.get("type") != "audiovisual":
        return False
    try:
        return int(tag.get("leaf_id")) in UNNAMED_LEAVES
    except (TypeError, ValueError):
        return False


def apart(tag):
    """PURE. What this tag is called when it is NOT the scene its heading names
    (GESTURE_LABEL, CONTENT_LABEL, IMMODESTY_LABEL), or is the worst of it (ASSAULT_LABEL),
    or has no heading to be named by (UNNAMED_LABEL), else None. A black screen made of such tags carries this as its label:
    the caption, the summary's question and the sound rule all read it. Only a tag that
    takes the picture, like gesture()."""
    if not isinstance(tag, dict) or not picture(tag):
        return None
    if unnamed(tag):
        return UNNAMED_LABEL
    if tag.get("assault"):
        return ASSAULT_LABEL
    root = str(tag.get("root") or "").strip()
    try:
        leaf = int(tag.get("leaf_id"))
    except (TypeError, ValueError):
        leaf = None
    called = _APART.get(root, {}).get(leaf)
    if called or root != "Sex":
        return called
    return ASSAULT_LABEL if _tells_of_attack(str(tag.get("description") or ""), leaf in ASSAULT_LEAVES) else None


DESCRIPTION_MAX = 300


def descriptions(answer):
    """PURE. A tag set (url_tag_set) -> {tag id: what a person wrote of it}, on one line and at
    most DESCRIPTION_MAX characters. {} for anything that is not one."""
    tags = answer.get("tags") if isinstance(answer, dict) else None
    out = {}
    for t in tags if isinstance(tags, list) else []:
        said = t.get("description") if isinstance(t, dict) else None
        said = " ".join(said.split())[:DESCRIPTION_MAX] if isinstance(said, str) else ""
        if said and t.get("id") is not None:
            out[t["id"]] = said
    return out


def entries_of(answer):
    """PURE. A tag set (url_tag_set) -> {tag id: ref_id}. A title's lists number their tags each for
    itself; `ref_id` is the ENTRY, the same in all of them (MEASURED 2026-12-28: Terminator 2's two
    lists 209 of 209, Pulp Fiction's 721 of 721)."""
    tags = answer.get("tags") if isinstance(answer, dict) else None
    return {t["id"]: t["ref_id"] for t in (tags if isinstance(tags, list) else [])
            if isinstance(t, dict) and t.get("id") is not None and t.get("ref_id") is not None}


def renumbered(tags, theirs, own):
    """PURE. Another list's tags under the numbers `own` (the list the filters were chosen from) has
    for the same entries, so a single entry he switched is the same entry here. `theirs` and `own`
    are entries_of. An entry the other list alone has keeps its number."""
    number = {ref: tid for tid, ref in own.items()}
    return [dict(t, tag_id=number.get(theirs.get(t["tag_id"]), t["tag_id"])) for t in tags]


def extract_tags(preview, described=None):
    """PURE. Preview JSON -> normalized tag list, each
    {start, end, tag_id, leaf_id, leaf, root, mapped_to, type, description}. `description` is
    what a person at VidAngel wrote of that one entry (`described`, from descriptions()): "A man
    drowns another man.", "sh*t"; "" when there is none. `mapped_to` is the Expurgate
    category via ROOT_MAP on the ROOT title, or 'unmapped' when the leaf resolves to no
    known root — V0 measured exactly that gap (Drive leaf 13). `type` is what VidAngel
    takes away there (TAG_TYPES): the tag's own, else its heading's default, else None.
    "symbol": True is on one that is a flag or a costume and no word (written.symbol).
    "seen": True is on a word that is in the picture (written.of), "said": True beside it where it is
    in the sound as well; a word with neither is said, as nearly all are.
    "assault": True is on the tags of a sexual assault and on no other (_mark_assaults)."""
    if not isinstance(preview, dict):
        return []
    cats = preview.get("categories") or []
    titles = {c.get("id"): c.get("display_title") for c in cats if isinstance(c, dict)}
    defaults = {c.get("id"): c.get("default_type") for c in cats if isinstance(c, dict)}
    out = []
    for t in preview.get("tags") or []:
        if not isinstance(t, dict):
            continue
        root_id = root_of(t.get("category_id"), cats)
        root_title = titles.get(root_id) or ""
        kind = t.get("type")
        if kind not in TAG_TYPES:
            kind = defaults.get(t.get("category_id"))
        if kind not in TAG_TYPES:
            kind = defaults.get(root_id)
        row = {
            "type": kind if kind in TAG_TYPES else None,
            "start": float(t.get("start_approx", 0) or 0),
            "end": float(t.get("end_approx", 0) or 0),
            "tag_id": t.get("id"),
            "leaf_id": t.get("category_id"),
            "leaf": titles.get(t.get("category_id")) or "",
            "root": root_title,
            "mapped_to": ROOT_MAP.get(root_title, UNMAPPED),
            "description": (described or {}).get(t.get("id")) or "",
        }
        # An end before its start is one VidAngel cut off at the end of the film (2026-12-29: 45 of 68,500
        # marks, 6 of 357 films). Only the start is known; read as a stretch, the two ends the wrong way
        # round were up to twenty minutes of black screen or silence.
        row["end"] = max(row["start"], row["end"])
        if unnamed(row):
            # The engine's bucket for a scene that is not sex or nudity (NOT_VIOLENCE).
            row["mapped_to"] = "violence"
        elif not root_title and kind == "audio" and row["leaf_id"] in HEARD:
            row["mapped_to"], row["root"] = "violence", HEARD[row["leaf_id"]]
        elif row["mapped_to"] == UNMAPPED and row["leaf_id"] in written.TWIN:
            row["mapped_to"] = "language"
        seen, said = written.of(row)
        if seen:
            row["seen"] = True
            if said:
                row["said"] = True
            elif written.symbol(row):
                row["symbol"] = True
        out.append(row)
    out.sort(key=lambda x: x["start"])
    _mark_assaults(out)
    _mark_goddamns(out)
    return out


DAMN_LEAF, GOD_LEAF = 60, 81


def _mark_goddamns(tags):
    """Mutates: "goddamn": True on both tags of a "goddamn". VidAngel files the one word twice, "G*d" as
    blasphemy and "d*mn" as profanity, in the same six seconds: MEASURED 2026-12-29 on 276 films, 642 of
    1,428 "d*mn" have a "G*d" in their own slot, 34 in the next one. Each of the two alone is a milder
    word than the one that is said, and a level that keeps both would let it through."""
    def slots(leaf):
        return {t["start"] for t in tags if t["leaf_id"] == leaf}
    both = slots(DAMN_LEAF) & slots(GOD_LEAF)
    for t in tags:
        if t["start"] in both and t["leaf_id"] in (DAMN_LEAF, GOD_LEAF):
            t["goddamn"] = True


_PARTS = {"one": 1, "two": 2, "three": 3, "four": 4, "i": 1, "ii": 2, "iii": 3, "iv": 4}


def _episode_key(title):
    """PURE. (an episode's title for comparing, which part of it or None): letters and digits alone, "&" as "and", without
    "the", "a", "(1)" and "Part 1". A star stays: VidAngel writes one for a letter. ("", None) for a title that says nothing."""
    t = unicodedata.normalize("NFKD", spelled(title)).lower().replace("&", " and ")
    t = "".join(c for c in t if not unicodedata.combining(c) and c not in "'\u2018\u2019`")
    t = " ".join(re.sub(r"[^a-z0-9*]+", " ", re.sub(r"\(\s*(\d|i{1,3}|iv)\s*\)", r" part \1 ", t)).split())
    part = re.search(r"\bpart (\d{1,2}|one|two|three|four|i{1,3}|iv)\b", t) or re.search(r"\bparts (\d)( and)? \d\b", t)
    if part:
        t = t[:part.start()] + t[part.end():]
    key = "".join(w for w in t.split() if w not in ("the", "a"))
    if re.match(r"^(episode\d*)?$", key):
        return "", None
    return key, (_PARTS.get(part.group(1)) or int(part.group(1))) if part else None


def _titled(episodes, said):
    """PURE. The one of a season's episodes whose title a file's name says, or None: it says none, or there is no or more
    than one of that title. Where no title is the same, one that is off by a letter or two is it (VidAngel
    misspells some), unless a number or its last letter is another, as in a second part."""
    key, part = _episode_key(said)
    if not key:
        return None
    keys = [(ep,) + _episode_key(ep.get("title")) for ep in episodes]
    keys = [(ep, theirs, p) for ep, theirs, p in keys if theirs and (part is None or p in (None, part))]
    same = [(p == part, ep) for ep, theirs, p in keys if re.match("^%s$" % re.escape(theirs).replace(r"\*", "[a-z0-9]"), key)]
    if not same:
        same = [(p == part, ep) for ep, theirs, p in keys
                if theirs[-1] == key[-1] and re.sub(r"\D", "", theirs) == re.sub(r"\D", "", key)
                and difflib.SequenceMatcher(None, theirs, key).ratio() >= 0.9]
    best = [ep for exact, ep in same if exact] or [ep for _exact, ep in same]
    return best[0] if len(best) == 1 else None


def find_episode(detail, season, episode, said=None, titled=False):
    """PURE. A show record (content/v2/shows/<id>/) + (season, episode) -> the matching episode
    dict, or None.

    `said` is the title in the file's name (series.title_in), and in its season it goes before the number: VidAngel counts
    a special as an episode or two as one, and every later one is one off (MEASURED 2026-12-29: 106 of the library's episodes
    in nine shows got a neighbour's list). `titled` = by the title alone.

    `episode` may be "S03E07" (the parsed local key) or a bare number; its
    season wins over the `season` argument when both are given. An episode dict's OWN
    season_number is absent on some records, so the PARENT season's `number` is the fallback.
    Returns (episode_dict, None) when found, else None — the caller turns it into a reason."""
    if not isinstance(detail, dict):
        return None
    want_season = want_ep = None
    m = re.search(r"[sS](\d{1,3})[eE](\d{1,3})|(?:^|\s|-)(\d{1,2})x(\d{1,3})(?:\s|$)",
                  str(episode or ""))
    if m:
        want_season, want_ep = m.groups()[:2]
        if want_ep is None:
            # '9x01' convention: its numbers land in groups 3-4, and [:2] alone would drop
            # them — the episode number would go unfiltered (caught writing these tests,
            # 2026-12-26).
            want_season, want_ep = m.groups()[2:4]
    else:
        want_ep = str(episode) if episode not in (None, "") else None
    if want_ep is not None:
        try:
            want_ep = int(want_ep)
        except (TypeError, ValueError):
            want_ep = None
    if want_season is not None:
        try:
            want_season = int(want_season)
        except (TypeError, ValueError):
            want_season = None
    elif season not in (None, ""):
        try:
            want_season = int(season)
        except (TypeError, ValueError):
            want_season = None
    of_season = []
    for s in detail.get("seasons") or []:
        if not isinstance(s, dict):
            continue
        try:
            snum = int(s.get("number"))
        except (TypeError, ValueError):
            snum = None
        if want_season is not None and snum is not None and snum != want_season:
            continue
        for ep in s.get("episodes") or []:
            if not isinstance(ep, dict):
                continue
            ep_season = ep.get("season_number", snum)
            try:
                ep_num = int(ep.get("episode_number"))
            except (TypeError, ValueError):
                ep_num = None
            try:
                es = int(ep_season) if ep_season is not None else None
            except (TypeError, ValueError):
                es = None
            if want_season is not None and es is not None and es != want_season:
                continue
            of_season.append((ep_num, ep))
    ep = _titled([ep for _n, ep in of_season], said) if said and want_season is not None else None
    if ep is not None or titled:
        return ep
    for ep_num, ep in of_season:
        if want_ep is None or ep_num == want_ep:
            # The title of one that was found by itself (vabackup.adopt) is all that is known of it: against it, no number.
            other = ep.get("from") == "found" and _episode_key(said)[0] and _episode_key(ep.get("title"))[0]
            return None if other else ep
    return None


def usual_runtime(detail, season):
    """PURE. How long an episode of this season usually is, in VidAngel's seconds: the middle one.
    None when it does not say."""
    try:
        seasons = [s for s in (detail or {}).get("seasons") or [] if int(s.get("number")) == int(season)]
        long = sorted(float(e["runtime"]) for e in seasons[0].get("episodes") or [] if e.get("runtime"))
        return long[len(long) // 2]
    except (IndexError, TypeError, ValueError, AttributeError):
        return None


def is_double(runtime, usual):
    """PURE. Is VidAngel's own episode a double one? It lists Monk's and Star Trek's pilots as one
    episode of 79 and 91 minutes, and Mad Men's "A Little Kiss" as two of 48. Not known is a no."""
    try:
        return float(runtime) >= 1.5 * float(usual) > 0
    except (TypeError, ValueError):
        return False


def cache_path(cache_dir, key):
    """PURE. Where a fetched response is cached. Key-named so the same tag_set is fetched
    once however it was requested."""
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in str(key))
    return os.path.join(cache_dir, safe + ".json")


def url_movie_by_slug(slug):
    """PURE. Step 2 of the chain."""
    return BASE + "content/v2/movies/?slug=" + urllib.parse.quote(str(slug))


def url_search(query):
    """PURE. Step 1's weak sibling: works search (index is incomplete, tried first anyway —
    it is one GET and resolves most titles)."""
    return BASE + "content/v2/works/?query=" + urllib.parse.quote(str(query)) + "&limit=20"


def url_summary(catalog_item_id):
    """PURE. Step 3 of the chain."""
    return BASE + "filtering/filter-summary/?catalog_item_id=%s" % urllib.parse.quote(str(catalog_item_id))


def url_preview(tag_set_id):
    """PURE. Step 4 of the chain."""
    return BASE + "bff/filter-preview/%s/" % urllib.parse.quote(str(tag_set_id))


def url_tag_set(tag_set_id):
    """PURE. The same tags as the preview's, by the same ids and at the same times, each with a
    `description` a person wrote (found 2026-12-29; Drive 85 of 85, Pulp Fiction 721 of 721). It
    names no category, so it comes beside the preview and never in its place."""
    return BASE + "tag-sets/%s/" % urllib.parse.quote(str(tag_set_id))


def url_show(show_id):
    """PURE. The show record: seasons[] with their episodes[] (verified live 2026-12-26 — BB
    655396 carries 11 season objects). The works SEARCH index returns show rows too (with
    season_count), so this is step 2 of the SHOW chain, not its entry point."""
    return BASE + "content/v2/shows/%s/" % urllib.parse.quote(str(show_id))


def parse_sitemap(xml_text):
    """PURE. sitemap.xml -> sorted movie slugs. 3454 slugs as of 2026-12-25."""
    slugs = set()
    for loc in re.findall(r"<loc>([^<]+)</loc>", xml_text or ""):
        m = re.search(r"/movie/([^/]+)/?", loc)
        if m:
            slugs.add(m.group(1))
    return sorted(slugs)


def unreachable(reason):
    """PURE. Does this reason (timeline_for's, vidalign's info) say that VidAngel did not ANSWER,
    rather than that it does not carry the title? An answer that broke the reader ("vidangel
    fetch failed", vidalign.fetch_timeline) is not a no either."""
    return isinstance(reason, str) and reason.startswith((UNREACHABLE, "VidAngel could not be reached", "vidangel fetch failed"))    # the second: as films kept it before 2026-12-29


def _no_answer(exc):
    """PURE. Was this exception a lookup that got no answer? VidAngel saying "there is no such
    thing" (404, 410, or 400 for an id it does not know) IS an answer. Everything else is not:
    no network, a timeout, its server failing or refusing (5xx, 429, 401, 403), a page that is
    not JSON."""
    return not (isinstance(exc, urllib.error.HTTPError) and exc.code in (400, 404, 410))


def _missed(trouble, exc):
    if trouble is not None and _no_answer(exc):
        trouble.append(("%s: %s" % (type(exc).__name__, exc))[:200])


def _verdict(trouble, reason):
    """PURE. Why there is no timeline: `reason`, unless part of the chain never answered, when
    nothing here can say VidAngel does not have it."""
    return "%s (%s)" % (UNREACHABLE, trouble[0]) if trouble else reason


# ---- network (thin; everything cached) ----------------------------------------------------------------

def _from_cache(path, refresh):
    """NOT pure (disk). May this cached answer be read? `refresh` is False (yes), True (no, ask
    again), or a number of seconds: ask again only what is older than that."""
    if not path or refresh is True or not os.path.exists(path):
        return False
    if not refresh:
        return True
    try:
        return time.time() - os.path.getmtime(path) <= float(refresh)
    except OSError:
        return False


def get_json(url, cache_dir=None, key=None, refresh=False, timeout=TIMEOUT):
    """Fetched once, cached indefinitely — VidAngel's data is static. A corrupt cache file is
    deleted and refetched, never blessed. Cache failures (disk, perms) degrade to no cache.
    `refresh`: see _from_cache."""
    path = cache_path(cache_dir, key) if (cache_dir and key) else None
    if _from_cache(path, refresh):
        try:
            with open(path) as f:
                return json.load(f)
        except (ValueError, OSError):
            try:
                os.remove(path)
            except OSError:
                pass
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read().decode("utf-8", "replace"))
    if path:
        try:
            os.makedirs(cache_dir, exist_ok=True)
            tmp = path + ".part"
            with open(tmp, "w") as f:
                json.dump(data, f)
            os.replace(tmp, path)
        except OSError:
            pass
    return data


def _get_text(url, cache_dir=None, key=None, refresh=False, timeout=TIMEOUT):
    path = cache_path(cache_dir, key) if (cache_dir and key) else None
    if _from_cache(path, refresh):
        try:
            with open(path) as f:
                return json.load(f)
        except (ValueError, OSError):
            try:
                os.remove(path)
            except OSError:
                pass
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        text = r.read().decode("utf-8", "replace")
    if path:
        try:
            os.makedirs(cache_dir, exist_ok=True)
            tmp = path + ".part"
            with open(tmp, "w") as f:
                json.dump({"xml": text}, f)
            os.replace(tmp, path)
        except OSError:
            pass
    return text


def sitemap_movie_slugs(cache_dir=DEFAULT_CACHE, refresh=False, timeout=TIMEOUT,
                        trouble=None):
    """The full movie slug index. Cached like everything else; the sitemap changes slowly."""
    try:
        blob = _get_text(SITEMAP_URL, cache_dir, "sitemap", refresh, timeout)
        xml = blob.get("xml", "") if isinstance(blob, dict) else blob
        return parse_sitemap(xml)
    except Exception as exc:  # noqa: BLE001 — total; `trouble` hears about it
        _missed(trouble, exc)
        return []


def search_works(query, cache_dir=DEFAULT_CACHE, refresh=False, timeout=TIMEOUT,
                 trouble=None):
    try:
        d = get_json(url_search(query), cache_dir, "search-%s" % normalize_title(query),
                     refresh, timeout)
        return d.get("results") or []
    except Exception as exc:  # noqa: BLE001 — total; `trouble` hears about it
        _missed(trouble, exc)
        return []


def work_by_slug(slug, cache_dir=DEFAULT_CACHE, refresh=False, timeout=TIMEOUT,
                 trouble=None):
    try:
        d = get_json(url_movie_by_slug(slug), cache_dir, "movie-%s" % slug, refresh, timeout)
        results = d.get("results") or []
        return results[0] if results else None
    except Exception as exc:  # noqa: BLE001 — total; `trouble` hears about it
        _missed(trouble, exc)
        return None


def filter_summary(catalog_item_id, cache_dir=DEFAULT_CACHE, refresh=False, timeout=TIMEOUT,
                   trouble=None):
    try:
        d = get_json(url_summary(catalog_item_id), cache_dir, "summary-%s" % catalog_item_id,
                     refresh, timeout)
        return d if isinstance(d, dict) else None
    except Exception as exc:  # noqa: BLE001 — total; `trouble` hears about it
        _missed(trouble, exc)
        return None


def url_movie(work_id):
    """PURE. A movie's own record, by the number that never changes. The only place that names all of
    its lists: a search result has no `offerings`."""
    return BASE + "content/v2/movies/%s/" % urllib.parse.quote(str(work_id))


def filter_preview(tag_set_id, cache_dir=DEFAULT_CACHE, refresh=False, timeout=TIMEOUT,
                   trouble=None):
    try:
        d = get_json(url_preview(tag_set_id), cache_dir, "preview-%s" % tag_set_id,
                     refresh, timeout)
        return d if isinstance(d, dict) else None
    except Exception as exc:  # noqa: BLE001 — total; `trouble` hears about it
        _missed(trouble, exc)
        return None


# A tag set nobody answered for is left alone this long: the list is whole without it, and every
# look at the film's page would wait for the same silence again.
DESCRIBE_AGAIN_S = 600.0
DESCRIBE_TIMEOUT = 10
_undescribed = {}


def tag_descriptions(tag_set_id, cache_dir=DEFAULT_CACHE, refresh=False, timeout=TIMEOUT):
    """{tag id: description} for one list. TOTAL: one that cannot be had costs the description,
    never the list."""
    return descriptions(tag_set(tag_set_id, cache_dir, refresh, timeout))


def tag_set(tag_set_id, cache_dir=DEFAULT_CACHE, refresh=False, timeout=TIMEOUT):
    """One list's entries as people wrote them (url_tag_set), cached beside its preview. {} when it
    cannot be had, and nothing is reported."""
    key, at = "tagset-%s" % tag_set_id, (cache_dir, tag_set_id)
    kept = _from_cache(cache_path(cache_dir, key), refresh) if cache_dir else False
    if not kept and time.time() - _undescribed.get(at, -DESCRIBE_AGAIN_S) < DESCRIBE_AGAIN_S:
        refresh = False
        if not (cache_dir and os.path.exists(cache_path(cache_dir, key))):
            return {}
    for again in ((refresh, False) if refresh else (False,)):
        try:
            got = get_json(url_tag_set(tag_set_id), cache_dir, key, again,
                           min(timeout, DESCRIBE_TIMEOUT))
            _undescribed.pop(at, None)
            return got
        except Exception:  # noqa: BLE001 — total
            _undescribed[at] = time.time()
            if not (cache_dir and os.path.exists(cache_path(cache_dir, key))):
                break
    return {}


def show_detail(show_id, cache_dir=DEFAULT_CACHE, refresh=False, timeout=TIMEOUT,
                trouble=None):
    """The show record (seasons[] -> episodes[]), cached like everything else. None when the
    show cannot be read."""
    try:
        d = get_json(url_show(show_id), cache_dir, "show-%s" % show_id, refresh, timeout)
        return d if isinstance(d, dict) else None
    except Exception as exc:  # noqa: BLE001 — total; `trouble` hears about it
        _missed(trouble, exc)
        return None


def _asked_again(chain, refresh):
    """(timeline, None) or (None, reason) from `chain(refresh)`, asked a second time when the
    cached answers add up to a "no": whatever is older than NO_STANDS_S is fetched again. A no
    from today costs no request; one that cannot be asked again now stands as it was."""
    timeline, why = chain(refresh)
    if timeline is None and not refresh and not unreachable(why):
        later, late_why = chain(NO_STANDS_S)
        if later is not None or not unreachable(late_why):
            return later, late_why
    return timeline, why


def _copy_first(kept, chain, cache_dir, refresh):
    """(timeline, None) or (None, reason): `kept(vabackup, its folder, sure)`, then VidAngel's `chain`,
    then the copy once more, less strictly."""
    if not cache_dir:
        return _asked_again(chain, refresh)
    import vabackup                    # it asks through this module
    root = vabackup.beside(cache_dir)
    timeline = None if refresh else kept(vabackup, root, True)
    if timeline is None:
        timeline, why = _asked_again(chain, refresh)
    if timeline is None:
        timeline = kept(vabackup, root, False)
    return timeline, None if timeline else why


def timeline_for(local_title, local_year, local_runtime_s, cache_dir=DEFAULT_CACHE,
                 refresh=False, timeout=TIMEOUT):
    """(timeline, None) or (None, reason). NEVER raises: a dead chain is a reason. timeline = {work, work_id, tag_set_id, summary, preview, tags} with tags
    from extract_tags (normalized, mapped_to per ROOT_MAP). A reason that VidAngel did not
    ANSWER is told apart from its not carrying the title: unreachable().

    The copy kept here answers first (vabackup, since 2026-12-29) and the timeline says so: "kept".
    VidAngel is asked for what the copy does not have for certain, and when it has no answer either,
    the likeliest the copy has will do. `refresh` asks VidAngel whatever is kept.

    Lookup order: works search first (one GET, resolves most titles), then the sitemap slug
    index for the titles the incomplete search index does not have (Drive, Nomadland)."""
    if not normalize_title(local_title):
        return None, "no title"
    return _copy_first(
        lambda copy, root, sure: copy.film(local_title, local_year, local_runtime_s, root, sure),
        lambda again: _movie_chain(local_title, local_year, local_runtime_s, cache_dir, again, timeout),
        cache_dir, refresh)


def _movie_chain(local_title, local_year, local_runtime_s, cache_dir, refresh, timeout):
    missed = []
    candidates = list(search_works(local_title, cache_dir, refresh, timeout, missed))
    work, score, reason = pick_work(candidates, local_title, local_year, local_runtime_s)
    if work is None:
        for slug in slug_candidates(sitemap_movie_slugs(cache_dir, refresh, timeout, missed),
                                    local_title)[:5]:
            w = work_by_slug(slug, cache_dir, refresh, timeout, missed)
            if w:
                candidates.append(w)
        work, score, reason = pick_work(candidates, local_title, local_year, local_runtime_s)
    if work is None:
        return None, _verdict(missed, "no title with filters matched %r (%s, best score %.2f)" % (
            local_title, reason, score))
    missed = []                    # the title is found: only what is asked from here on counts
    work_id = work.get("id")
    summary = filter_summary(work_id, cache_dir, refresh, timeout, missed)
    tag_set_id = (summary or {}).get("tag_set_id")
    if not tag_set_id:
        return None, _verdict(missed, "work %s matched but filter-summary returned no tag_set_id"
                              % work_id)
    preview = filter_preview(tag_set_id, cache_dir, refresh, timeout, missed)
    if not preview or not preview.get("tags"):
        return None, _verdict(missed, "tag_set %s returned no tags" % tag_set_id)
    return {
        "work": work,
        "work_id": work_id,
        "tag_set_id": tag_set_id,
        "match_score": score,
        "match_reason": reason,
        "summary": summary or {},
        "preview": preview,
        "tags": extract_tags(preview, tag_descriptions(tag_set_id, cache_dir, refresh, timeout)),
    }, None


def timeline_for_episode(local_title, local_year, season, episode, cache_dir=DEFAULT_CACHE,
                         refresh=False, timeout=TIMEOUT, said=None):
    """(timeline, None) or (None, reason). NEVER raises — the episode sibling of timeline_for
    (2026-12-26, the Visionary-port task: TV shows get the same timeline as movies).

    The chain differs from the movie's in three places, all from the live API (verified
    2026-12-26 on Breaking Bad, show 655396, S1E1 -> 300933):
      - works search FIRST, and only works with a truthy season_count are candidates — a
        movie sharing the show's name (there are several) would otherwise win on title alone;
      - the local runtime is NOT used for matching (shows carry runtime 0, and a season's
        episodes vary); the episode's OWN runtime comes back in the timeline instead, so the
        fit is per-episode;
      - the tag chain runs on the EPISODE's catalog id (filter-summary accepts it), not the
        show's, because tags are per episode.
    Matching: title exact + year exact 0.75 (year None -> title exact alone hits SHOW_MIN_SCORE
    on the second pass); the episode by `said`, the title in its file's name, before its number
    (find_episode). The timeline shape extends timeline_for's with show/season/episode/
    episode_id/episode_title/episode_runtime."""
    if not normalize_title(local_title):
        return None, "no title"
    return _copy_first(
        lambda copy, root, sure: copy.episode(local_title, local_year, season, episode, root, sure, said),
        lambda again: _episode_chain(local_title, local_year, season, episode, cache_dir, again, timeout, said),
        cache_dir, refresh)


def other_lists(timeline, cache_dir=DEFAULT_CACHE, timeout=TIMEOUT):
    """[timeline]: every OTHER list there is for the title `timeline` is of. A title has one a
    recording, and a file refused as another cut may be the cut of another list. The copy holds all of
    a title's lists: VidAngel is asked only for a title that is not in it.
    TOTAL: what cannot be had is not in it."""
    own, work = timeline.get("tag_set_id"), timeline.get("work") or {}
    episode, work_id = timeline.get("episode_id"), timeline.get("work_id")
    if not own or work_id is None:
        return []
    found = {}
    if cache_dir:
        import vabackup
        found = {tid: (preview, said) for tid, preview, said in
                 vabackup.lists(vabackup.beside(cache_dir), work_id, episode)}
    if own in found:
        numbers = entries_of(found.pop(own)[1])
    else:
        numbers = entries_of(tag_set(own, cache_dir, False, timeout))
        found.update(_offered_lists(timeline, own, found, cache_dir, timeout))
    return [dict(timeline, tag_set_id=tid, preview=preview,
                 tags=renumbered(extract_tags(preview, descriptions(said)), entries_of(said), numbers))
            for tid, (preview, said) in found.items()]


def _offered_lists(timeline, own, had, cache_dir, timeout):
    """{tag set id: (preview, tag set)}: the lists VidAngel names for a title today, less `own` and `had`."""
    work, episode, work_id = timeline.get("work") or {}, timeline.get("episode_id"), timeline.get("work_id")
    offered = timeline.get("offerings") if episode else work.get("offerings")
    if offered is None and not episode:
        try:
            offered = (get_json(url_movie(work_id), cache_dir, "work-%s" % work_id, NO_STANDS_S,
                                timeout) or {}).get("offerings")
        except Exception:  # noqa: BLE001 — total
            pass
    found = {}
    for o in offered if isinstance(offered, list) else []:
        tid = o.get("tag_set_id") if isinstance(o, dict) else None
        if not tid or tid == own or tid in found or tid in had:
            continue
        preview = filter_preview(tid, cache_dir, False, timeout)
        if preview and preview.get("tags"):
            found[tid] = (preview, tag_set(tid, cache_dir, False, timeout))
    return found


def _episode_chain(local_title, local_year, season, episode, cache_dir, refresh, timeout, said=None):
    missed = []
    candidates = [w for w in search_works(local_title, cache_dir, refresh, timeout, missed)
                  if isinstance(w, dict) and w.get("season_count")]
    if not candidates:
        return None, _verdict(missed, "no show with filters matched %r (search returned no show)"
                              % local_title)
    show, score, reason = pick_work(candidates, local_title, local_year, None)
    if show is None:
        # Yearless local show: only an exact title can clear the lower floor (a partial title
        # scores 0.30 < 0.50 even with year None). Never one whose year is known to be another: the
        # Doctor Who of 1963 is not the one of 2005.
        show, score, reason = pick_work([w for w in candidates if same_year(w.get("year"), local_year)],
                                        local_title, None, None, min_score=SHOW_MIN_SCORE)
    if show is None:
        return None, "no show with filters matched %r (%s, best score %.2f)" % (
            local_title, reason, score)
    show_id = show.get("id")
    detail = show_detail(show_id, cache_dir, refresh, timeout, missed)
    ep = find_episode(detail, season, episode, said)
    if not ep:
        return None, _verdict(missed, "show %s matched but season %s episode %s not found" % (
            show_id, season, episode))
    ep_id = ep.get("id")
    summary = filter_summary(ep_id, cache_dir, refresh, timeout, missed)
    tag_set_id = (summary or {}).get("tag_set_id")
    if not tag_set_id:
        return None, _verdict(missed, "episode %s matched but filter-summary returned no "
                              "tag_set_id" % ep_id)
    preview = filter_preview(tag_set_id, cache_dir, refresh, timeout, missed)
    if not preview or not preview.get("tags"):
        return None, _verdict(missed, "tag_set %s returned no tags" % tag_set_id)
    timeline = {
        "work": show,
        "work_id": show_id,
        "tag_set_id": tag_set_id,
        "match_score": score,
        "match_reason": reason,
        "summary": summary or {},
        "preview": preview,
        "tags": extract_tags(preview, tag_descriptions(tag_set_id, cache_dir, refresh, timeout)),
        "show": show.get("title"),
        "season": season,
        "episode": episode,
        "episode_id": ep_id,
        "episode_title": ep.get("title"),
        "episode_runtime": ep.get("runtime"),
        "offerings": ep.get("offerings"),
        "usual_runtime": usual_runtime(detail, season),
    }
    return timeline, None