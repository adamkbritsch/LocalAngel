"""Where a black screen begins and ends (decided 2026-12-29).

VidAngel's times are slots of six seconds. A black screen covers the whole slot of its start and of its
end, and still what was marked could be seen right beside it: a scrap of its shot, or the four seconds of
film between two slots of one fight. So:

  scraps   less than SCRAP_S of a shot is not shown beside a black screen. It begins at the cut where the
           shot had just begun and ends at the cut where the shot is nearly over. At the scan, before
           anybody asks what is said in a scene.
  joined   two black screens of scenes less than a slot apart are one. After plan.decide, because which
           scenes are black hangs on the level.

A written word (category "seen") is exact and is in neither. Nothing here takes a sound away that was
heard, except where it is off on both sides.
"""

import dialogue
import segmap
import shots as shots_mod
import slotfit
import timing
import vidangel

SCENES = ("nudity", "violence", "sexual")
BLACK = (dialogue.SOUND_ON, dialogue.SOUND_OFF)
SCRAP_S = 1.5


def _fps(rate):
    r = timing.parse_rate(rate)
    return float(r) if r else 0.0


def _span(m):
    try:
        a, b = int(m["start_frame"]), int(m["end_frame"])
    except (KeyError, TypeError, ValueError):
        return None
    return (a, b) if b > a >= 0 else None


def _begins(a, shots, scrap):
    i = shots_mod.shot_index_for_frame(shots, a)
    if i is None:
        return a
    if shots[i][0] == a:                    # on a cut: is the shot before it only a scrap?
        i = max(0, i - 1)
        return shots[i][0] if a - shots[i][0] < scrap else a
    return shots[i][0] if a - shots[i][0] < scrap else a


def _ends(b, shots, scrap):
    i = shots_mod.shot_index_for_frame(shots, b - 1)
    if i is None:
        return b
    if shots[i][1] == b:
        i = min(len(shots) - 1, i + 1)
    return shots[i][1] if shots[i][1] - b < scrap else b


def scraps(moments, shots, rate):
    """Mutates the scenes among `moments`; returns [{"edge", "was", "now", "label"}], a row an edge that moved.
    What VidAngel's slots allow stays beside it (`vidangel.marked`). An edge moves once, to the nearest
    cut: taken again and again, a black screen would eat its way through a fight that is cut fast."""
    fps, moved = _fps(rate), []
    if not shots or fps <= 0:
        return moved
    for m in moments or []:
        span = _span(m) if isinstance(m, dict) and m.get("category") in SCENES else None
        if span is None:
            continue
        now = _begins(span[0], shots, SCRAP_S * fps), _ends(span[1], shots, SCRAP_S * fps)
        if now == span:
            continue
        m["start_frame"], m["end_frame"] = now
        if isinstance(m.get("vidangel"), dict):
            m["vidangel"]["marked"] = list(span)
        moved += [{"edge": edge, "was": was, "now": to, "label": m.get("label")}
                  for edge, was, to in zip(("start", "end"), span, now) if was != to]
    return moved


def _careful(m):
    """PURE. The scene that asks for the most care in what is said and heard: an assault, a sex scene,
    another of a body, one that is no violence, violence."""
    return (m.get("label") == vidangel.ASSAULT_LABEL, dialogue.sex_scene(m), m.get("category") in dialogue.SEX_CATEGORIES,
            m.get("label") in vidangel.NOT_VIOLENCE)


def _silent(moments, frame):
    """PURE. Is the film's whole sound off at this frame: a muted scene, or a stretch whose sound alone goes?"""
    for m in moments:
        span = _span(m)
        if not span or not span[0] <= frame < span[1]:
            continue
        if m.get("category") in SCENES and m.get("decision") == dialogue.SOUND_OFF:
            return True
        if m.get("category") == "language" and m.get("decision") == "mute" \
                and isinstance(m.get("vidangel"), dict) and m["vidangel"].get("sound_only"):
            return True
    return False


def joined(moments, rate):
    """PURE. The holes under a slot long between two black screens of scenes, each as a decided moment of
    its own without an id (segmap.assign_ids). A moment of its own and not a longer scene: what a scene's sound
    is made into would go into the hole with it, and there the film is heard as it is (dialogue.remade).
    It is called what the more delicate of the two beside it is called, and answers no tag of VidAngel's."""
    fps = _fps(rate)
    moments = [m for m in moments or [] if isinstance(m, dict)]
    black = []
    for m in moments:
        span = _span(m) if m.get("category") in SCENES and m.get("decision") in BLACK else None
        if span:
            black.append((span, m))
    black.sort(key=lambda row: row[0])
    out, until = [], None
    for (hi, end), _m in black:
        lo = until
        if lo is not None and 0 < hi - lo < slotfit.SLOT_S * fps:
            before = max((x for span, x in black if span[1] == lo), key=_careful)
            after = max((x for span, x in black if span[0] == hi), key=_careful)
            like = max((before, after), key=_careful)
            how = dialogue.SOUND_OFF if _silent(moments, lo - 1) and _silent(moments, hi) else dialogue.SOUND_ON
            card = segmap.shape_moment(None, {
                "category": like.get("category"), "label": like.get("label"), "start_frame": lo, "end_frame": hi,
                "confidence": like.get("confidence") or 0.0, "sources": ["edges"], "suggested_decision": how,
                "vidangel": {"tags": [], "confirmed": True, "between": [before.get("id"), after.get("id")]}})
            card["decision"], card["decision_source"] = how, "plan"
            out.append(card)
        until = end if until is None else max(until, end)
    return out


def line(moved, holes, rate):
    """PURE. What the scan says of it, or ""."""
    fps = _fps(rate) or 1.0
    said = []
    if moved:
        said.append("%d edge(s) of a black screen put on a cut (%.1f s)"
                    % (len(moved), sum(abs(r["now"] - r["was"]) for r in moved) / fps))
    if holes:
        said.append("%d hole(s) between two of them closed (%.1f s)"
                    % (len(holes), sum(c["end_frame"] - c["start_frame"] for c in holes) / fps))
    return ", ".join(said)
