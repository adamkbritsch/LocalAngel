#!/usr/bin/python3
"""The decisions, made BEFORE anything is processed.

User-dictated 2026-12-27: "the deciding happens before everything, then all the processing
happens until it spits out the final file." Until now a film was downloaded, decoded, scanned
and photographed, and only THEN stopped for a person to decide card by card — an hour of
machine time before the first question, and a second stop in the middle of every film.

What makes deciding first possible is VidAngel's list. It needs only a title and a year, never
the file, and it already says what is in the film: which words, how many times, and which
scenes. So the choice is made once, per KIND of thing ("the f-word: mute", "Graphic Violence:
cut", "Non-graphic Violence: keep"), when the film is queued. The scan then proves the file is
the cut the list was made for (slotfit), pins each entry to its word or scene, and this module
turns the choices into a decision on every card — no review stop.

A film VidAngel does not carry, or whose list cannot be confirmed against the file, has nothing
to decide on up front. Those keep the review stop: `decide` is only called on a confirmed fit.

Everything here is PURE and total: garbage in gives an empty answer, never a raise."""
import lexicon
import slotfit
import starred
import vidalign
import vidangel

WORD_ACTIONS = ("mute", "keep")
# A scene is filtered or kept. HOW it is filtered is not a choice: the screen goes black, and
# whether the sound goes too follows from what the scene is (a sex scene: always; violence at
# PG-13 level or below: never) and otherwise from whether somebody speaks (dialogue.py,
# user-dictated 2026-12-27). No partial cover, and nothing is skipped: the edition keeps the
# source's frame count.
SCENE_ACTIONS = ("filter", "keep")
ACTIONS = ("mute", "filter", "keep")
_STRENGTH = {"keep": 0, "mute": 1, "filter": 1}
SCENE_DECISIONS = ("blackout", "blackout+mute")
_CAT_ORDER = {"language": 0, "nudity": 1, "violence": 2}

# VidAngel's own filter screen has three shelves, and its category names sit under them. The
# screen here is laid out the same way (user-dictated 2026-12-27: "the experience of expurgate
# should mirror the experience in vidangel").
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
# draws (dialogue.MILD_VIOLENCE_LABELS, user-dictated 2026-12-27: "graphic violence that's
# pg-13 level violence and below"). MEASURED on the two films here, by reading every line
# their 18 such scenes show: a gun pointed, a car chase and crash, men held or tied, a blow
# without its wound. It is one switch on the page for whoever wants them gone. Graphic
# violence, nudity, sex, drugs and medical scenes are filtered at every tier: nothing in the
# free list tells a PG-13 one from an R one.
SCENES_OFF_BY_DEFAULT = {"Kissing": ("PG", "PG-13"), "Non-graphic Violence": ("PG-13",)}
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


def default_for(group, lx, tier):
    """PURE. Where a filter's switch starts for this film's tier: a word the tier mutes is on,
    a marked scene is on unless its heading is in SCENES_OFF_BY_DEFAULT, or its own row in
    ROWS_OFF_BY_DEFAULT, at this tier."""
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


def filtered_tags(tags, plan, lx, tier):
    """PURE. `tags` without the SCENE tags the plan keeps. Word tags all stay: a kept word still
    has to be pinned, so its card can be marked kept instead of left undecided."""
    out = []
    for t in tags or []:
        g = group_of(t)
        if g is not None and g["kind"] != "word" and action_for(plan, t, lx, tier) == "keep":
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
    (VidAngel's list not confirmed for the file), which stops for review under its tier like any
    other, and must not open with cards for words the tier allows."""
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


def group_of(tag):
    """PURE. {key, kind, category, title, kinds} for one VidAngel tag — the choice it falls
    under — or None for a tag Expurgate has no filter for (Kissing, Credits)."""
    if not isinstance(tag, dict):
        return None
    cat = tag.get("mapped_to")
    root = str(tag.get("root") or "").strip()
    # WHAT VIDANGEL TAKES AWAY IS PART OF THE CHOICE (2026-12-27) FOR A SCENE HEADING: a tag
    # under one that takes only the SOUND is a mute, not a black screen. It is filed under its
    # heading, on its heading's shelf, as its own switch: it does something different to the
    # film from the rest of the heading, and the count beside a switch has to be the count of
    # that thing.
    # A WORD heading's tag is a word whatever VidAngel takes there (user-dictated 2026-12-28:
    # "the picture should never black out when the only trigger is a swear word"). For a day
    # one that takes the picture had a row of its own, "Profanity, black screen"; it is
    # counted with its word now and its row is gone.
    takes_picture = vidangel.picture(tag)
    if cat in vidalign.VISUAL_CATS and not takes_picture:
        root = root or cat.capitalize()
        return {"key": "sound:" + root, "kind": "sound", "category": cat,
                "title": "%s, sound only" % root, "kinds": None, "root": root}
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


def summary(tags, tier, lx):
    """PURE. What VidAngel marks in a film, as the filters to switch: [{key, kind, category,
    section, root, title, count, seconds, actions, default, locked, tags}], language first,
    most frequent first.

    `default` is where a switch starts: a word the film's tier mutes is on, a word it keeps is
    off, and a marked scene is on. `tags` is every single entry under the row, in film order,
    as {id, start, end, description} (VidAngel's seconds: each is the start of a 6-second slot;
    `description` is what a person there wrote of it, "" when nothing) so one of them
    can be switched on its own. `locked` is always False now and is kept only so an older app
    still reads the row: every filter has a switch (user-dictated 2026-12-27), and the scan cards
    every listed word when the filters are chosen up front (card_tier)."""
    groups, order = {}, []
    for t in tags or []:
        g = group_of(t)
        if g is None:
            continue
        row = groups.get(g["key"])
        if row is None:
            row = dict(g, count=0, seconds=0.0, tags=[])
            groups[g["key"]] = row
            order.append(g["key"])
        row["count"] += 1
        try:
            a, b = float(t.get("start", 0)), float(t.get("end", 0))
        except (TypeError, ValueError):
            a = b = 0.0
        if g["kind"] == "scene":
            row["seconds"] += abs(b - a) + slotfit.SLOT_S
        if t.get("tag_id") is not None:
            row["tags"].append({"id": str(t["tag_id"]), "start": min(a, b), "end": max(a, b),
                                "description": t.get("description") or ""})
    out = []
    for key in order:
        g = groups[key]
        g["actions"] = list(SCENE_ACTIONS if g["kind"] == "scene" else WORD_ACTIONS)
        g["default"] = default_for(g, lx, tier)
        g["locked"] = False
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


def custom(tags, plan, lx, tier):
    """PURE. The CUSTOM filters: how the chosen switches differ from where this film's tier
    starts them, as {"also": [name], "keeps": [name]} in the filter screen's order. `also` is
    filtered although the tier would leave it; `keeps` is left in although the tier would
    filter it. A single entry switched against its own row is counted under that row
    ("2 of Kissing").

    User-dictated 2026-12-27, on the first edition to reach Plex: the edition's name "should
    say {edition - PG, followed by any custom filters}". The tier alone told two editions of
    one film apart only when their tiers differed; two PG copies, one with every kiss blacked
    out, were the same name and the second replaced the first.

    Total: no plan, or one that is not a plan, is "every default" and gives two empty lists."""
    p = normalize(plan) or {"groups": {}, "tags": {}}
    out = {"also": [], "keeps": []}
    for g in summary(tags, tier, lx):
        chosen = p["groups"].get(g["key"])
        choice = chosen if chosen in g["actions"] else g["default"]
        name = _name_in_a_title(g)
        if choice != g["default"]:
            out["keeps" if choice == "keep" else "also"].append(name)
        on = off = 0
        for t in g["tags"]:
            own = p["tags"].get(t["id"])
            if own in g["actions"] and own != choice:
                if own == "keep":
                    off += 1
                else:
                    on += 1
        if on:
            out["also"].append("%d of %s" % (on, name))
        if off:
            out["keeps"].append("%d of %s" % (off, name))
    return out


def normalize(raw):
    """PURE. A plan as stored: {"groups": {key: action}, "tags": {tag_id: action}}, with
    anything that is not a known action dropped. None when `raw` is not a plan at all — "no
    plan" and "an empty plan" are different: the first keeps the review stop, the second means
    "every default". NOTHING IS LEFT OUT FOR BEING TOO MUCH: only the first 400 switches were kept
    until 2026-12-29, without a word, and Pulp Fiction's list alone has 721 entries."""
    if not isinstance(raw, dict):
        return None
    out = {"groups": {}, "tags": {}}
    for field in ("groups", "tags"):
        src = raw.get(field)
        if not isinstance(src, dict):
            continue
        for k, v in src.items():
            if isinstance(k, (str, int)) and v in ACTIONS:
                out[field][str(k)[:120]] = v
    return out


def _allowed(group, action):
    if action is None:
        return None
    ok = SCENE_ACTIONS if group["kind"] == "scene" else WORD_ACTIONS
    return action if action in ok else None


def action_for(plan, tag, lx, tier):
    """PURE. What the plan does with ONE VidAngel tag: its own override, else its group's
    choice, else the group's default. None for a tag with no filter."""
    g = group_of(tag)
    if g is None:
        return None
    plan = plan or {}
    a = _allowed(g, (plan.get("tags") or {}).get(str(tag.get("tag_id"))))
    if a is None:
        a = _allowed(g, (plan.get("groups") or {}).get(g["key"]))
    if a is None:
        a = default_for(g, lx, tier)
    return a


def _heard_only_action(m, plan, lx, tier):
    """A word the scan heard that VidAngel has no tag for. It follows the choice made for ITS
    word ("shit: keep" keeps every one of them, tagged or not); a word with no choice follows
    the film's tier, exactly as a tagged one does (the scan cards every listed word now, so
    "it is a card" no longer means "the tier mutes it")."""
    groups = (plan or {}).get("groups") or {}
    best = None
    words = str(m.get("text") or "").replace("/", " ").split()
    for w in words:
        hit = lx.match(w) if lx is not None else None
        if not hit:
            continue
        a = "mute" if vidalign._would_mute((hit[2],), lx, tier) else "keep"
        for _leaf, (key, _title, kinds) in FAMILIES.items():
            if hit[2] in kinds and groups.get(key) in WORD_ACTIONS:
                a = groups[key]
                break
        if best is None or _STRENGTH[a] > _STRENGTH[best]:
            best = a
    if best is not None:
        return best
    # Nothing in the card's text is a listed word (a slot-wide card, an older map): the card's
    # own category and severity against the tier, and muted when even that cannot be read.
    floor = (lexicon.TIERS.get(tier) or lexicon.TIERS["PG"]).get(m.get("label"))
    try:
        sev = int(m.get("severity") or 0)
    except (TypeError, ValueError):
        sev = 0
    return "keep" if (floor is not None and sev and sev < floor) else "mute"


def decide(moments, tags, plan, lx, tier):
    """Mutates `moments`: every card the plan can speak for gets its `decision` and
    `decision_source: "plan"`. Returns {"decided", "mute", "blackout", "blackout+mute", "keep",
    "left"}.

      a word VidAngel's tags sit on       -> muted or kept, the strongest choice among its tags
      a heard word with no tag            -> the choice for that word, else muted
      a "God bless you" (reverent)        -> kept, unless a VidAngel tag is on it
      a scene VidAngel marks, filtered    -> a black screen, with or without its sound: what
                                             the card already opens with (dialogue.annotate:
                                             a sex scene is muted, violence at PG-13 level or
                                             below is not, anything else keeps its sound
                                             while somebody speaks)
      a picture moment with no tag        -> LEFT pending: nobody chose anything for it, so the
                                             film stops at review rather than guess"""
    stats = {"decided": 0, "mute": 0, "blackout": 0, "blackout+mute": 0, "keep": 0, "left": 0}
    plan = plan if isinstance(plan, dict) else {}
    by_id = {}
    for t in tags or []:
        if isinstance(t, dict) and t.get("tag_id") is not None:
            by_id[str(t["tag_id"])] = t
    for m in moments or []:
        if not isinstance(m, dict):
            continue
        va = m.get("vidangel") if isinstance(m.get("vidangel"), dict) else {}
        acts = []
        for tid in va.get("tags") or []:
            t = by_id.get(str(tid))
            a = action_for(plan, t, lx, tier) if t else None
            if a is not None:
                acts.append(a)
        language = m.get("category") == "language"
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
            decision = opens if opens in SCENE_DECISIONS else "blackout+mute"
        m["decision"] = decision
        m["decision_source"] = "plan"
        stats["decided"] += 1
        stats["keep" if decision == "doesnt_count" else decision] += 1
    return stats


def describe(stats):
    """PURE. One plain line for the step list: "412 muted, 30 blacked out, 25 blacked out and
    muted, 61 kept"."""
    if not isinstance(stats, dict):
        return ""
    parts = []
    for key, word in (("mute", "muted"), ("blackout", "blacked out"),
                      ("blackout+mute", "blacked out and muted"), ("keep", "kept")):
        n = int(stats.get(key) or 0)
        if n:
            parts.append("%d %s" % (n, word))
    if int(stats.get("left") or 0):
        parts.append("%d left for review" % int(stats["left"]))
    return ", ".join(parts) or "nothing to filter"
