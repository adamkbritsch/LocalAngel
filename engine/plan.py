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
import slotfit
import vidalign

WORD_ACTIONS = ("mute", "keep")
# A scene is filtered or kept. HOW it is filtered is not a choice: the screen goes black, and
# the sound stays where somebody speaks and goes where nobody does or where the sound is itself
# the content (dialogue.py, user-dictated 2026-12-27). No partial cover, and nothing is skipped:
# the edition keeps the source's frame count.
SCENE_ACTIONS = ("filter", "keep")
ACTIONS = ("mute", "filter", "keep")
_STRENGTH = {"keep": 0, "mute": 1, "filter": 1}
SCENE_DECISIONS = ("blackout", "blackout+mute")
_CAT_ORDER = {"language": 0, "nudity": 1, "violence": 2}
MAX_KEYS = 400            # a plan is a few dozen choices; anything past this is not a plan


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
    if cat == "language":
        try:
            fam = FAMILIES.get(int(tag.get("leaf_id")))
        except (TypeError, ValueError):
            fam = None
        if fam:
            return {"key": fam[0], "kind": "word", "category": cat, "title": fam[1],
                    "kinds": fam[2]}
        root = root or "Language"
        return {"key": "words:" + root, "kind": "word", "category": cat,
                "title": "%s, other words" % root, "kinds": None}
    if cat in vidalign.VISUAL_CATS:
        root = root or cat.capitalize()
        return {"key": "scene:" + root, "kind": "scene", "category": cat, "title": root,
                "kinds": None}
    return None


def summary(tags, tier, lx):
    """PURE. What VidAngel marks in a film, as the choices to make: [{key, kind, category,
    title, count, seconds, actions, default, locked}], language first, most frequent first.

    `default` is what happens if the row is left alone: a word the film's tier mutes is muted,
    a marked scene is cut. `locked` is a word the TIER keeps ("hell" at PG): the scan never
    cards those, so there is nothing for a choice to act on — the row says so instead of
    offering a switch that would do nothing."""
    groups, order = {}, []
    for t in tags or []:
        g = group_of(t)
        if g is None:
            continue
        row = groups.get(g["key"])
        if row is None:
            row = dict(g, count=0, seconds=0.0)
            groups[g["key"]] = row
            order.append(g["key"])
        row["count"] += 1
        if g["kind"] == "scene":
            try:
                a, b = float(t.get("start", 0)), float(t.get("end", 0))
            except (TypeError, ValueError):
                a = b = 0.0
            row["seconds"] += abs(b - a) + slotfit.SLOT_S
    out = []
    for key in order:
        g = groups[key]
        if g["kind"] == "word":
            muted = vidalign._would_mute(g["kinds"], lx, tier)
            g["actions"] = list(WORD_ACTIONS)
            g["default"] = "mute" if muted else "keep"
            g["locked"] = not muted
        else:
            g["actions"] = list(SCENE_ACTIONS)
            g["default"] = "filter"
            g["locked"] = False
        g["seconds"] = round(g["seconds"], 1)
        g.pop("kinds", None)
        out.append(g)
    out.sort(key=lambda g: (_CAT_ORDER.get(g["category"], 9), -g["count"], g["title"]))
    return out


def normalize(raw):
    """PURE. A plan as stored: {"groups": {key: action}, "tags": {tag_id: action}}, with
    anything that is not a known action dropped. None when `raw` is not a plan at all — "no
    plan" and "an empty plan" are different: the first keeps the review stop, the second means
    "every default"."""
    if not isinstance(raw, dict):
        return None
    out = {"groups": {}, "tags": {}}
    for field in ("groups", "tags"):
        src = raw.get(field)
        if not isinstance(src, dict):
            continue
        for k, v in list(src.items())[:MAX_KEYS]:
            if isinstance(k, (str, int)) and v in ACTIONS:
                out[field][str(k)[:120]] = v
    return out


def _allowed(group, action):
    if action is None:
        return None
    ok = WORD_ACTIONS if group["kind"] == "word" else SCENE_ACTIONS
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
        if g["kind"] == "word":
            a = "mute" if vidalign._would_mute(g["kinds"], lx, tier) else "keep"
        else:
            a = "filter"
    return a


def _heard_only_action(m, plan, lx):
    """A word the scan heard that VidAngel has no tag for. It follows the choice made for ITS
    word ("shit: keep" keeps every one of them, tagged or not); a word with no choice is muted,
    because the scan only cards words the tier mutes."""
    groups = (plan or {}).get("groups") or {}
    best = None
    words = str(m.get("text") or "").replace("/", " ").split()
    for w in words:
        hit = lx.match(w) if lx is not None else None
        if not hit:
            continue
        a = "mute"
        for _leaf, (key, _title, kinds) in FAMILIES.items():
            if hit[2] in kinds and groups.get(key) in WORD_ACTIONS:
                a = groups[key]
                break
        if best is None or _STRENGTH[a] > _STRENGTH[best]:
            best = a
    return best or "mute"


def decide(moments, tags, plan, lx, tier):
    """Mutates `moments`: every card the plan can speak for gets its `decision` and
    `decision_source: "plan"`. Returns {"decided", "mute", "blackout", "blackout+mute", "keep",
    "left"}.

      a word VidAngel's tags sit on       -> muted or kept, the strongest choice among its tags
      a heard word with no tag            -> the choice for that word, else muted
      a "God bless you" (reverent)        -> kept, unless a VidAngel tag is on it
      a scene VidAngel marks, filtered    -> a black screen; the sound stays if somebody speaks
                                             during it and goes if nobody does or the sound is
                                             the content — what the card already opens with
                                             (dialogue.annotate)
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
                action = _heard_only_action(m, plan, lx)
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
