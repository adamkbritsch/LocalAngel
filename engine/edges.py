"""Where a black screen begins and ends (decided 2026-12-29).

VidAngel's times are slots of six seconds. A black screen covers the whole slot of its start and of its
end, and still what was marked could be seen right beside it: a scrap of its shot, or the four seconds of
film between two slots of one fight. So:

  beyond   the describing model looks at what is still there right outside each edge, yes or no: in the same shot, and in
           the one that is seen first behind its cut. While it is there the black goes on, over the next cuts too, past six
           seconds for blood alone. Without the model the rest holds alone. Nobody looks where `unlooked` says so.
  scraps   less than SCRAP_S of a shot is not shown beside a black screen. It begins at the cut where the
           shot had just begun and ends at the cut where the shot is nearly over; of several cuts that
           near, at the furthest, and a flash behind that goes too. At the scan, before anybody asks what
           is said in a scene. An end on a cut goes to the first picture that is the new shot's.
  joined   two black screens of scenes less than a slot apart are one. After plan.decide, because which
           scenes are black hangs on the level.

A written word (category "seen") is exact and is in neither. Nothing here takes a sound away that was
heard, except where it is off on both sides.
"""

import itertools
import math
import re

import dialogue
import segmap
import shots as shots_mod
import slotfit
import timing
import told
import vidangel

SCENES = ("nudity", "violence", "sexual")
BLACK = (dialogue.SOUND_ON, dialogue.SOUND_OFF)
SCRAP_S = 1.5
FLASH_S = 0.5                   # a whole shot shorter than this is no shot...
FLASHES_S = 2.5                 # ...and goes too, whole, where it begins no further than this from where the edge was

LOOK_S = 0.5                    # a still every half second...
FURTHEST_S = 6.0                # ...for a slot at most, whatever is there
BLOOD_S = 12.0                  # ...and where it was there to the last of them, for blood alone as far as this
ROUNDS = (0, 8, 99)             # as many of them have been asked for after each round, first what it takes to know that nothing is
BLOOD_ROUNDS = (3, 99)          # there: a round loads the model once; and of those for blood
QUIET = 2                       # so many "no" in a row end the look on a side...
OWN_QUIET = 4                   # ...and so many in the shot the edge lies in, and wherever it was seen before: somebody bends over him
                                # for a second, or he turns into the shadow, and he is there again
BLOOD_QUIET = 3                 # ...and so many the look for blood: one that flickers must not decide

_BODY = "a naked or half naked person, or people having sex"
_HURT = ("blood, an open wound, a dead or badly hurt person, or somebody being hit, choked, held down or threatened "
         "with a weapon")
# Behind a cut nobody asks for what somebody does: that the list marks itself. What is left of it is asked for, by what the level hides
# (2026-12-30: a bloody face for seven seconds at G). Of 47 such shots in five films the first says yes to 8, 4 of them rightly, the
# second to the 2 with much blood. Behind a second cut it is much at every level: small cuts on a face must not carry the black on
# through a talk. At PG any of it counts as at G (2026-12-31): blood on a door and on a carpet stood for three seconds right behind the
# cut a black screen ended at, and the second question had said no to it.
LEFT = "blood, an open wound, or a dead or badly hurt person"
MUCH_LEFT = "a lot of blood, an open wound, or somebody dead or badly hurt"
MILDER = ("PG-13",)             # where only much of it counts right behind the first cut
DRUG = "a needle or a syringe, or somebody taking a drug"
_QUESTION = "This is a still from a film. Does it plainly show any of this: %s? Answer only yes or no."
BLOOD = _QUESTION % "blood or an open wound"
MUCH_BLOOD = _QUESTION % "a lot of blood or an open wound"
_YES = re.compile(r"\W*yes\b", re.I)


def _fps(rate):
    r = timing.parse_rate(rate)
    return float(r) if r else 0.0


def _span(m):
    try:
        a, b = int(m["start_frame"]), int(m["end_frame"])
    except (KeyError, TypeError, ValueError):
        return None
    return (a, b) if b > a >= 0 else None


def _begins(a, shots, fps):
    """PURE. The furthest cut before it that is less than SCRAP_S away, or where it is; and over the flashes before that."""
    to = min([a] + [cut for cut, _end in shots if a - SCRAP_S * fps < cut <= a])
    for start, end in reversed(shots):
        if end == to and end - start < FLASH_S * fps and a - end <= round(FLASHES_S * fps):
            to = start
    return to


def _by_frame(scores):
    """PURE. The map's "cuts" ([[frame, score]], how much each picture differs from the one before) as a dict."""
    try:
        return dict((int(f), float(s)) for f, s in scores or [])
    except (TypeError, ValueError):
        return {}


def _new_picture(at, shots, scores):
    """PURE. Where a black screen that ends at a cut has to end for no picture of the old shot to be seen: at the
    strongest score of the cut. shots.dedupe_cuts keeps the first of the pictures a cut scores over, which is right for a
    black screen that begins there."""
    for cut, _end in shots:
        if 0 < cut <= at < cut + shots_mod.MIN_SHOT_FRAMES:
            at = max(at, max(range(cut, cut + shots_mod.MIN_SHOT_FRAMES), key=lambda f: (scores.get(f, 0.0), -f)))
    return at


def _ends(b, shots, fps, scores):
    to = max([b] + [cut for _start, cut in shots if b <= cut < b + SCRAP_S * fps])
    for start, end in shots:
        if start == to and end - start < FLASH_S * fps and start - b <= round(FLASHES_S * fps):
            to = end
    return _new_picture(to, shots, scores)


def no_look(never, frame):
    """PURE. Is this one of the frames of `unlooked`?"""
    return any(a <= frame < b for a, b in never or ())


def _between(m, moments):
    """PURE. Is it a piece of `joined` whose two scenes are both among these? They are asked, and it has no entry to be asked by."""
    two = (m.get("vidangel") or {}).get("between") or []
    return len(two) == 2 and None not in two and set(two) <= set(x.get("id") for x in moments)


def _somebody_young(moments, rows):
    """PURE. Is somebody young in these scenes, which are one black screen? Where that cannot be said, a scene of a body counts."""
    try:
        return told.child_hurt(moments, rows) or told.young(moments, rows) \
            or any(told._of_a_body(m) and not told._told_of(m, rows) and not _between(m, moments) for m in moments)
    except Exception:                           # noqa: BLE001 - never a reason to look
        try:
            return any(told._of_a_body(m) for m in moments)
        except Exception:                       # noqa: BLE001
            return True


def unlooked(moments, rows, rate):
    """PURE. [(first frame, one after the last)] of which no still is taken, written down or shown to a model, by anybody: a scene
    of a body with somebody young in it, the abuse of a child, whatever is one black screen with it (`joined`), and six
    seconds on either side (`beyond` begins no look there, and one for blood that comes from another scene stops asking).
    `rows`: the map's timeline. All of its entries are asked, for a scene that is switched off is no black screen and is
    still not looked at. (Decided 2026-12-30.)"""
    # beyond and scraps move two edges towards each other before `joined` asks how far they are apart.
    fps, spans = _fps(rate), []
    near = (slotfit.SLOT_S + 2 * (BLOOD_S + FLASHES_S + FLASH_S)) * fps
    scenes = sorted((_span(m), n, m) for n, m in enumerate(moments or []) if isinstance(m, dict) and m.get("category") in SCENES and _span(m))
    one = []
    for span, _n, m in scenes:
        if one and span[0] - one[-1][1] < near:
            one[-1][1] = max(one[-1][1], span[1])
            one[-1][2].append(m)
        else:
            one.append([span[0], span[1], [m]])
    rows = rows if isinstance(rows, list) else None
    for r in rows or []:
        if r.get("category") in SCENES and r.get("local_start") is not None and r.get("local_end") is not None:
            one.append([int(r["local_start"] * fps), int(math.ceil(r["local_end"] * fps)),
                        [{"category": r["category"], "label": r.get("leaf"), "vidangel": {"tags": [r.get("tag_id")]}}]])
    far = int(math.ceil(FURTHEST_S * fps))
    for a, b, some in sorted(one, key=lambda row: row[:2]):
        if _somebody_young(some, rows):
            a, b = max(0, a - far), b + far
            if spans and a <= spans[-1][1]:
                spans[-1] = (spans[-1][0], max(spans[-1][1], b))
            else:
                spans.append((a, b))
    return spans


def asks(what):
    """PURE. The question whether a picture shows any of this. (reading.py asks the same way.)"""
    return _QUESTION % what


def yes(text):
    """PURE. Is that a yes? No answer is none."""
    return bool(_YES.match(text or ""))


def looked_for(m, hurt=_HURT):
    """PURE. What the model is asked about this scene, by what it is marked for, or None. A kiss, a gesture and a
    written word are not looked for: what is right beside one of them is no worse than the rest of the film.
    `hurt`: the words for somebody hurt."""
    label, category = m.get("label"), m.get("category")
    if category not in SCENES or label in ("Kissing", vidangel.GESTURE_LABEL):
        return None
    if label == vidangel.ASSAULT_LABEL:
        what = _BODY + "; " + hurt
    elif category in dialogue.SEX_CATEGORIES:
        what = _BODY
    elif label == "Drugs & Alcohol":
        what = DRUG
    elif label in vidangel.NOT_VIOLENCE:                # a medical scene, or one VidAngel does not name
        what = hurt + "; " + DRUG
    else:
        what = hurt
    return asks(what)


def _looks(edge, at, shots, fps, scores):
    """PURE. [(frame, the far cut of its shot, how many cuts away that shot is)]: the pictures outside an edge, one every half second
    outwards, up to BLOOD_S. First those of its own shot, unless only a scrap of it is left, which `scraps` takes. Then those of
    the shots that would be seen behind the cuts, one after the other."""
    end, step, parts, out = edge == "end", LOOK_S * fps, [], []

    def shot(place):
        i = shots_mod.shot_index_for_frame(shots, place if end else place - 1)
        return None if i is None else shots[i]
    here, place = shot(at), at
    if here is not None and here[0] < at < here[1] and (here[1] - at if end else at - here[0]) >= SCRAP_S * fps:
        parts.append((at, here, 0))
        place = here[1] if end else here[0]
    while _away(edge, at, place if end else place - 1) <= BLOOD_S * fps:
        place = _ends(place, shots, fps, scores) if end else _begins(place, shots, fps)
        there = shot(place)
        if there is None:
            break
        parts.append((place, there, parts[-1][2] + 1 if parts else 1))
        place = there[1] if end else there[0]
    for first, (lo, hi), cuts in parts:
        for k in itertools.count():
            f = first + int(round(k * step)) if end else first - 1 - int(round(k * step))
            if not lo <= f < hi or _away(edge, at, f) > (BLOOD_S - LOOK_S) * fps + 1:
                break
            out.append((f, hi if end else lo, cuts))
    return out


def _away(edge, at, frame):
    """PURE. How many frames outside the edge the picture is; 0 is the first one."""
    return frame - at if edge == "end" else at - 1 - frame


def _sides(moments, shots, fps, scores=None, never=(), tier=None):
    """PURE. One row an edge: what is looked at outside it, nearest first, as (frame, question, the far cut of its shot, how many
    cuts away that shot is), six seconds far ("further": the looks after that, for blood alone). "unlooked": one of the frames of its own
    shot is in `never`, so none is looked at. A shot behind a cut with such a frame is left as it is, and what lies behind it.
    "first": how many looks it takes to know that nothing is there."""
    out = []
    for m in moments:
        question, span = looked_for(m), _span(m)
        if span is None or m.get("category") not in SCENES or question is None and not never:
            continue
        much = looked_for(m, MUCH_LEFT)
        by_cuts = question, much if (m.get("level") or tier) in MILDER else looked_for(m, LEFT), much
        for edge, at in zip(("start", "end"), span):
            looks = [(f, by_cuts[min(cuts, 2)], cut, cuts) for f, cut, cuts in _looks(edge, at, shots, fps, scores)]
            near = [x for x in looks if _away(edge, at, x[0]) <= (FURTHEST_S - LOOK_S) * fps + 1]
            own = [x for x in near if not x[3]]
            # Blood is not what a naked body or a needle is marked for.
            further = [(f, BLOOD if q in by_cuts[:1] or cuts == 1 and q != much else MUCH_BLOOD, cut, cuts)
                       for f, q, cut, cuts in looks[len(near):]] if _HURT in (question or "") else []
            unlooked = any(no_look(never, x[0]) for x in own)
            if question is None or unlooked:
                near, further = own, [x for x in further if not x[3]]
            shut = next((x[2] for x in near if x[3] and no_look(never, x[0])), None)
            if shut is not None:
                near, further = near[:[x[2] for x in near].index(shut)], []
            if near and (unlooked or question is not None):
                out.append({"m": m, "edge": edge, "frames": near, "further": further, "unlooked": unlooked,
                            "first": OWN_QUIET if len(own) >= OWN_QUIET else len(own) + QUIET})
    return out


def _seen_until(row, said):
    """PURE. (how many of its looks have it up to the last yes, is the look over) from the answers so far."""
    last, quiet, own = 0, 0, True
    for n, (f, question, _cut, cuts) in enumerate(row["frames"], 1):
        if cuts and own:                        # another picture begins: it is looked at by itself
            quiet, own = 0, False
        if (f, question) not in said:
            return last, False
        text = said[(f, question)]
        if text is None:                        # no answer is no yes, and nothing further out counts without it
            return last, True
        last, quiet = (n, 0) if _YES.match(text) else (last, quiet + 1)
        if quiet >= (OWN_QUIET if own or last else QUIET):
            break
    return last, True


def _still_there(row, said):
    """PURE. Was what is marked there up to the last look, six seconds out?"""
    return not row["unlooked"] and len(row["frames"]) == _seen_until(row, said)[0]


def _blood_until(row, said, never):
    """PURE. (how many looks further out there are up to the last with blood, is the look over). A frame nobody may look at counts
    as one with blood where the look before it had it: in doubt it is black."""
    last, quiet = 0, 0
    for n, (f, question, _cut, _cuts) in enumerate(row["further"], 1):
        if no_look(never, f):
            last = last if quiet else n
            continue
        if (f, question) not in said:
            return last, False
        text = said[(f, question)]
        if text is None:
            return last, True
        last, quiet = (n, 0) if _YES.match(text) else (last, quiet + 1)
        if quiet >= BLOOD_QUIET:
            break
    return last, True


def _ask_for(wanted, rounds, said, ask, record):
    """Asks round after round what `wanted(how many a side)` still wants to know, into `said`."""
    for many in rounds:
        asks = sorted(set(wanted(many)) - set(said))
        if not asks:                            # nobody answered: every side is over
            break
        got, why = ask(asks)
        record["why"] = record["why"] or why
        said.update((a, got.get(a)) for a in asks)
        record["looks"] += sum(1 for a in asks if got.get(a) is not None)


def beyond(moments, shots, rate, ask, scores=None, never=(), tier=None):
    """Mutates the scenes whose mark is still seen right outside them, in the same shot or behind its cuts. `ask([(frame, question)])`
    gives ({(frame, question): what the model says, or None}, what stood in the way). Returns {"rows": [a row an
    edge that moved: "edge", "was", "now", "label", "still": it was there to the last look of the first six seconds and the shot goes on,
    "blood": how many looks further it went on for blood, "behind": it ends in the shot behind a cut], "looks", "why"}.
    `scores`: the map's "cuts". `tier`: the level, for what is asked behind a cut (a moment's own `level` where it has one). `never` (unlooked): a side that would look at one of
    these frames in its own shot is asked nothing, and the black goes on to the cut, six seconds at most ("unlooked"), with the model or without it.
    Never raises: a look that fails leaves the edge where it is."""
    fps, record = _fps(rate), {"rows": [], "looks": 0, "why": ""}
    if not shots or fps <= 0:
        return record
    said, rows, scores = {}, [], _by_frame(scores)
    try:
        rows = _sides([m for m in moments or [] if isinstance(m, dict)], shots, fps, scores, never, tier)
        _ask_for(lambda many: (x[:2] for r in rows if not r["unlooked"] and not _seen_until(r, said)[1]
                               for x in r["frames"][:many or r["first"]]), ROUNDS, said, ask, record)
    except Exception as e:                      # noqa: BLE001 - never what stops a film
        record["why"] = "it could not be looked at: %s" % e
        rows = [r for r in rows if r["unlooked"]]
    on = [r for r in rows if _still_there(r, said)]
    try:
        _ask_for(lambda many: (x[:2] for r in on if not _blood_until(r, said, never)[1]
                               for x in r["further"][:many] if not no_look(never, x[0])), BLOOD_ROUNDS, said, ask, record)
    except Exception as e:                      # noqa: BLE001 - what the first looks said still holds
        record["why"] = record["why"] or "it could not be looked at: %s" % e
    half = int(round(LOOK_S * fps))
    for r in rows:
        last = len(r["frames"]) if r["unlooked"] else _seen_until(r, said)[0]
        if not last:
            continue
        blood = _blood_until(r, said, never)[0] if _still_there(r, said) else 0
        m, at_end = r["m"], r["edge"] == "end"
        at, _question, cut, cuts = (r["frames"] + r["further"])[last + blood - 1]
        key, was = ("end_frame" if at_end else "start_frame"), _span(m)
        to = _new_picture(min(cut, at + half), shots, scores) if at_end else max(cut, at + 1 - half)
        if isinstance(m.get("vidangel"), dict):
            m["vidangel"].setdefault("marked", list(was))
        record["rows"].append({"edge": r["edge"], "was": m[key], "now": to, "label": m.get("label"), "unlooked": r["unlooked"], "blood": blood, "behind": bool(cuts),
                               "still": not r["unlooked"] and last * LOOK_S >= FURTHEST_S and abs(cut - to) >= SCRAP_S * fps})
        m[key] = to
    return record


def scraps(moments, shots, rate, scores=None):
    """Mutates the scenes among `moments`; returns [{"edge", "was", "now", "label"}], a row an edge that moved.
    What VidAngel's slots allow stays beside it (`vidangel.marked`). An edge moves once, to the furthest cut
    that near, and on over whole shots under FLASH_S: a shot of a few pictures left beside a black screen is a
    flash. Without an end to that a black screen would eat its way through a fight that is cut fast.
    `scores`: the map's "cuts"; without them an end stays at the first picture of its cut."""
    fps, moved, scores = _fps(rate), [], _by_frame(scores)
    if not shots or fps <= 0:
        return moved
    for m in moments or []:
        span = _span(m) if isinstance(m, dict) and m.get("category") in SCENES else None
        if span is None:
            continue
        now = _begins(span[0], shots, fps), _ends(span[1], shots, fps, scores)
        if now == span:
            continue
        m["start_frame"], m["end_frame"] = now
        if isinstance(m.get("vidangel"), dict):
            m["vidangel"].setdefault("marked", list(span))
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
    is made into would go into the hole with it, and there the film is heard as it is, or as a violent scene is
    where one is less than a slot away (`violent`; dialogue.remade). It is called what the more delicate of them is
    called, and answers no tag of VidAngel's."""
    near = slotfit.SLOT_S * _fps(rate)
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
        if lo is not None and 0 < hi - lo < near:
            before = max((x for span, x in black if span[1] == lo), key=_careful)
            after = max((x for span, x in black if span[0] == hi), key=_careful)
            violent = any(span[1] > lo - near and span[0] < hi + near and dialogue.remade(x) == "violent" for span, x in black)
            like = max((before, after), key=_careful)
            how = dialogue.SOUND_OFF if _silent(moments, lo - 1) and _silent(moments, hi) else dialogue.SOUND_ON
            card = segmap.shape_moment(None, {
                "category": like.get("category"), "label": like.get("label"), "start_frame": lo, "end_frame": hi,
                "confidence": like.get("confidence") or 0.0, "sources": ["edges"], "suggested_decision": how,
                "vidangel": {"tags": [], "confirmed": True, "between": [before.get("id"), after.get("id")],
                             "violent": violent}})
            card["decision"], card["decision_source"] = how, "plan"
            out.append(card)
        until = end if until is None else max(until, end)
    return out


def line(moved, holes, rate, beside=None):
    """PURE. What the scan says of it, or "". `beside`: what `beyond` returned."""
    fps = _fps(rate) or 1.0
    said = []
    if moved:
        said.append("%d edge(s) of a black screen put on a cut (%.1f s)"
                    % (len(moved), sum(abs(r["now"] - r["was"]) for r in moved) / fps))
    if beside and beside["looks"]:
        on = [r for r in beside["rows"] if not r.get("unlooked")]
        still, blood, behind = (sum(1 for r in on if r.get(k)) for k in ("still", "blood", "behind"))
        said.append("%d still(s) beside them looked at: %d went on" % (beside["looks"], len(on))
                    + (" (%.1f s)" % (sum(abs(r["now"] - r["was"]) for r in on) / fps) if on else "")
                    + (", %d of them still after %d s" % (still, FURTHEST_S) if still else "")
                    + (", %d of them on for blood" % blood if blood else "")
                    + (", %d of them behind a cut" % behind if behind else ""))
    alone = [r for r in beside["rows"] if r.get("unlooked")] if beside else []
    if alone:
        said.append("%d edge(s) went on without a look (%.1f s)" % (len(alone), sum(abs(r["now"] - r["was"]) for r in alone) / fps))
    if beside and beside["why"]:
        said.append("not looked at beside them: %s" % beside["why"])
    if holes:
        said.append("%d hole(s) between two of them closed (%.1f s)"
                    % (len(holes), sum(c["end_frame"] - c["start_frame"] for c in holes) / fps))
    return ", ".join(said)
