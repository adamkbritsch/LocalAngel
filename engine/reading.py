#!/usr/bin/python3
"""What the middle position of a switch ("trust" in the code, "Censored PG-13" on the page) goes by: the film itself (decided 2026-12-30).

A sentence by itself (judge.py) gets the same answer in every film, before anybody has opened the file. It gives the page its
estimate, and nothing is decided by it alone where the film can be looked at. What is decided is decided while the film is
processed: `read` looks at the film's own pictures all through the place the list means and asks how much blood there is to be
seen. "A man is shot" may stay where nobody bleeds and not where he is covered in it.

`read` IS THE CALL: the whole list in, for every violent scene, every wound, drug, operation and body in it (plan.READ) the mildest
level it may stay at there and one sentence why. One reading serves every level. It is kept for this file, entry by entry (`film`,
`kept`), and goes with each entry as `read`, which is all that plan.judged looks at. The sentence by itself (plan.alone) is a
limit for it (`limited`), and what stands under a hard rule (plan.hard) is filtered whatever is seen.

WHAT A PICTURE CAN SAY AND WHAT NOT. How much blood there is, and whether somebody takes a drug: measured on pictures of real films. So a
sentence that is too much for another reason (somebody tortured, hanged or strangled, a part cut off, "covered in blood") stands
as it is: a picture without blood makes a strangling no milder. And a sentence that names blood where the picture shows none stands as
well: it was seen by whoever wrote it.

NUDITY, SEX SCENES AND SEXUAL CONTENT (bodies.py) go the other way round. A sentence that names something naked or an act was seen by whoever
wrote it, and stands. Every picture of the rest is looked at, one with a naked body or sex in it keeps the entry out, and nothing stays that
nobody looked at. Of somebody who may be under 18, and of sexual violence, no picture is taken, nor within six seconds of it.

WHAT IS NOT IN IT YET: the scenes in their order, what stands before and after a thing and what it leads to. That goes into `read`, too.
MARK names who reads, and what is kept is named by it: another MARK, and every film is looked at anew."""
import hashlib
import json
import math
import os
import re
import threading

import acts
import bodies
import cancel
import edges
import levels
import plan
import vidangel

MARK = "the film's pictures, 2"  # None: nobody, and each sentence is judged by itself
STAYS = levels.LEVELS[:3]       # an answer is one of these, or None: at no level
_ONE = threading.Lock()         # one film at a time, whoever asks: the page's or the scan's


# One question, and three answers. "A lot" was said of a man drenched in it and not of a cut on a forehead; asked for "a lot of blood, an
# open wound or somebody badly hurt" the model said yes to both, and those are in every PG-13 film (measured 2026-12-30).
AMOUNT = "This is a still from a film. How much blood is plainly seen in it: none, a little, or a lot? Answer only with none, a little or a lot."
LOT, LITTLE = "a lot", "a little"
# Of a body's entry (bodies.py): what keeps it out at every level, and what keeps it out at PG.
NAKED = "This is a still from a film. Does it plainly show any of this: a naked person, bare breasts, bare buttocks, genitals, or people having sex? Answer only yes or no."
UNDRESSED = "This is a still from a film. Does it plainly show any of this: somebody in underwear or swimwear, somebody undressed or half undressed, or somebody lying on top of another person? Answer only yes or no."
# Why a sentence is too much by itself (judge.rule's own words), where the picture may say that it is less: what somebody does,
# as far as its blood goes, and what is seen of it. Not here: "a lot of blood", an open wound, a cut throat, torture and the like.
_BY_ITS_BLOOD = re.compile(r"^(?:shot|shots|stabbed|killed|dead|a blow|pushed or thrown|an explosion|a crash|a fall|a little blood|a (?:bloody )?wound)(?:,|$)")
ROUNDS = (4, 2, 1)              # every fourth half second first, then every second, then every one: what is settled is asked no more
TWICE = 2                       # so many pictures make an entry stricter than its sentence: one alone is a slip as often as not


def _pictures(place, fps):
    """PURE. [(which half second of the film's clock, its frame)] in (from, to) seconds: entries that lie over each other share them."""
    lo, hi = place
    return [(k, int(round(k * edges.LOOK_S * fps))) for k in range(int(math.ceil(lo / edges.LOOK_S)), int(math.ceil(hi / edges.LOOK_S)))]


def _to_look_at(parts, places, fps, never):
    """PURE. {id: [its pictures of each round]} of the parts whose pictures can say something. Not where a hard rule stands, where the film
    holds nothing of it, where nobody may look, or where the sentence is too much for another reason than blood. An entry whose
    sentence lets it stay is looked at once a second, and one that would have to go every half second: letting it stay takes more."""
    out = {}
    for p in parts:
        place, drug, out_by_itself = (places or {}).get(p["id"]), p["of"] == "drugs", p["alone"] is None
        body = p["of"] in bodies.KINDS
        if not p["asked"] or p["hard"] or place is None or None in place or fps <= 0 or (
                out_by_itself if body else not out_by_itself if drug else out_by_itself and (p["of"] == "violence" or not _BY_ITS_BLOOD.match(p["cause"]))):
            continue
        frames = _pictures(place, fps)
        if not frames or any(edges.no_look(never, f) for _k, f in frames):
            continue
        if not out_by_itself and not body:
            frames = [(k, f) for k, f in frames if k % 2 == 0] or frames
        out[p["id"]], left = [], frames
        for step in ROUNDS:
            out[p["id"]].append([f for k, f in left if k % step == 0])
            left = [(k, f) for k, f in left if k % step]
    return out


def _closed(parts, places, fps):
    """PURE. Spans of frames nobody looks at beside edges.unlooked: a body's entry under a hard rule (sexual violence, somebody who may be under
    18), and six seconds on either side."""
    out, far = [], edges.FURTHEST_S
    for p in parts:
        place = (places or {}).get(p["id"])
        if p["of"] in bodies.KINDS and p["hard"] and place and None not in place:
            out.append((int(max(0.0, place[0] - far) * fps), int(math.ceil((place[1] + far) * fps))))
    return out


def _asks(part):
    """PURE. What is asked of each picture of it, the one that keeps it out first."""
    if part["of"] in bodies.KINDS:
        return (NAKED, UNDRESSED) if part["alone"] in ("G", "PG") else (NAKED,)
    return (edges.asks(edges.DRUG) if part["of"] == "drugs" else AMOUNT,)


def _left(part, said):
    """PURE. Which of its questions another picture could still answer otherwise. `said`: {question: what was answered so far}."""
    asks = _asks(part)
    if part["of"] == "drugs" or part["of"] in bodies.KINDS:
        return () if any(edges.yes(a) for a in said[asks[0]]) else tuple(q for q in asks if not any(edges.yes(a) for a in said[q]))
    return () if sum(1 for a in said[AMOUNT] if _amount(a) == LOT) >= (1 if part["alone"] is None else TWICE) else asks


def _amount(answer):
    """PURE. LOT, LITTLE or "": what the model said of the blood."""
    said = str(answer or "").strip().lower()
    return LOT if said.startswith(("a lot", "lot")) else LITTLE if said.startswith(("a little", "little")) else ""


def _own(part):
    """PURE. {"stays", "why"} of a part nobody looked at: what its sentence says. A sentence without a naked body in it is no
    proof that none is seen, so of a body nothing stays unseen."""
    if part["of"] in bodies.KINDS and part["alone"] is not None:
        return {"stays": None, "why": "Its pictures were not looked at."}
    return {"stays": part["alone"], "why": part["because"]}


def _as_seen(part, said):
    """PURE. {"stays", "why"} of a part whose pictures were looked at: `said`, {question: an answer to each of them, or None}."""
    own, alone = _own(part), part["alone"]
    if part["of"] in bodies.KINDS:
        bare = said[NAKED]
        if any(edges.yes(a) for a in bare):
            return {"stays": None, "why": "In the picture: a naked body or sex."}
        if not bare or not all(bare):
            return own
        less = said.get(UNDRESSED)
        if alone == "PG-13" or not less or not all(less) or any(edges.yes(a) for a in less):
            return {"stays": "PG-13", "why": "Nobody naked and no sex is seen in the picture."}
        return {"stays": alone, "why": "Everybody in the picture is dressed."}
    said = said[_asks(part)[0]]
    if part["of"] == "drugs":
        return own if not all(said) or any(edges.yes(a) for a in said) else {"stays": "PG-13", "why": "Nobody is seen taking a drug."}
    lot, little = (sum(1 for a in said if _amount(a) == what) for what in (LOT, LITTLE))
    if lot >= min(1 if alone is None else TWICE, len(said)):
        return {"stays": None, "why": "In the picture: a lot of blood."}
    if alone is None:
        # A picture without an answer is no picture without blood, and nor is one that shows none of the blood somebody saw there.
        if not all(said) or not little and acts.bloody(part["said"]):
            return own
        return {"stays": "PG-13", "why": "In the picture: a little blood." if little else "No blood is seen in the picture."}
    if alone != "PG-13" and lot + little >= min(TWICE, len(said)):
        return {"stays": "PG-13", "why": "In the picture: a little blood."}
    return own


def read(parts, places=None, fps=0.0, look=None, never=()):
    """THE CALL. `parts` is one film's whole list in its order (`parts_of`), `places` {id: (from, to) in seconds of this file}.
    `look([(frame, question)])` gives ({(frame, question): what the model says, or None}, what stood in the way) (seen.answers); it
    waits for the machine itself and may take minutes. `never`: frames nobody looks at (edges.unlooked).
    Returns ({id: {"stays": one of STAYS or None, "why": one sentence}}, what stood in the way): an answer for every part that is
    `asked`, by its own sentence where nobody could look."""
    answers = {p["id"]: _own(p) for p in parts if p["asked"]}
    todo, of = _to_look_at(parts, places, fps, list(never or ()) + _closed(parts, places, fps)), {p["id"]: p for p in parts}
    if not todo or look is None:
        return answers, "nobody looked" if todo else ""
    said, why = {i: {q: [] for q in _asks(of[i])} for i in todo}, ""
    for step in range(len(ROUNDS)):
        now = [(i, q, rounds[step]) for i, rounds in todo.items() for q in _left(of[i], said[i])]
        wanted = sorted(set((f, q) for _i, q, frames in now for f in frames))
        got, stood = look(wanted) if wanted and not why else ({}, "")
        why = why or stood
        for i, q, frames in now:
            said[i][q] += [got.get((f, q)) for f in frames]
    for i in todo:
        answers[i] = _as_seen(of[i], said[i])
    return answers, why


def parts_of(tags, lx=None):
    """PURE. What `read` is given of a list, first to last: {id, start, end (seconds), heading, kind ("scene", "sound", "word"),
    asked: is an answer wanted, said: the sentence or the word as it was written, hard: the kinds of levels.FLOOR it has, alone: what its sentence by
    itself says (judge.py), because: why it says so, cause: the same in a word or two, of: which of plan.READ it is, or None}. Words and talk are in it: they tell what is going on."""
    out = []
    for t in tags or []:
        g = plan.group_of(t)
        if g is None or t.get("tag_id") is None:
            continue
        out.append({"id": str(t["tag_id"]), "start": t.get("start"), "end": t.get("end"), "heading": g.get("root") or "", "kind": g["kind"], "asked": plan.read_for(g),
                    "said": str(t.get("description") or "").strip() or ("" if g["kind"] == "scene" else str(g.get("title") or "")),
                    "hard": list(plan.hard(t, g)), "alone": plan.alone(t, g, lx), "because": plan.because(t, g), "cause": plan.cause(t, g), "of": plan.read_as(g)})
    return sorted(out, key=lambda p: (p["start"] or 0, p["end"] or 0, p["id"]))


def limited(stays, alone, hard=()):
    """PURE. An answer inside its limit: as strict as it likes, and one step milder than the sentence by itself at most, no
    step where a hard rule stands. Anything that is no answer is None."""
    order = STAYS + (None,)
    return order[max(order.index(stays if stays in STAYS else None), order.index(alone if alone in STAYS else None) - (0 if hard else 1))]


def attached(tags, answers, lx=None, only=False):
    """PURE. The list with a reading on it. Every entry it was asked about has its `read` then, one without an answer an
    empty one; with `only`, one without an answer stays as it is."""
    out = []
    for t in tags or []:
        g = plan.group_of(t)
        said = answers.get(str(t.get("tag_id"))) if g is not None and plan.read_for(g) else None
        if g is None or not plan.read_for(g) or only and not _answers(said, t):
            out.append(t)
            continue
        said = said if isinstance(said, dict) else {}
        out.append(dict(t, read={"stays": limited(said.get("stays"), plan.alone(t, g, lx), plan.hard(t, g)), "why": str(said.get("why") or "")}))
    return out


def _answers(said, tag):
    """PURE. Is this what was said of this entry? Another sentence under the same number is another entry."""
    return isinstance(said, dict) and said.get("of") == str(tag.get("description") or "")


def _path(folder, of):
    """Named by the file that was read and by who read it: another file, or another reader, is another reading."""
    return os.path.join(folder or os.path.join(vidangel.DEFAULT_CACHE, "readings"), hashlib.sha256(json.dumps([MARK, of]).encode()).hexdigest()[:24] + ".json")


def _load(path):
    try:
        with open(path, encoding="utf-8") as f:
            got = json.load(f)
        return got["answers"] if isinstance(got["answers"], dict) else {}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def kept(tags, lx=None, folder=None, of=""):
    """The list with this film's reading on it, entry by entry: what the scan had in another list is without one. None where the film was not
    read yet. `of`: the file's fingerprint (its map's). Asks nobody."""
    if not MARK or not of:
        return None
    out = attached(tags, _load(_path(folder, of)), lx, only=True)
    return out if any("read" in t for t in out) else None


def film(tags, lx=None, folder=None, of="", rows=(), fps=0.0, look=None, never=(), abort=None):
    """(the list with its reading on it, what stood in the way of looking) or (None, why not). Reads it where nobody did before. `rows`: where
    the list lies in this file (vidalign.timeline_rows). What somebody could not look at is not kept: the next scan looks."""
    parts = parts_of(tags, lx)
    while not _ONE.acquire(timeout=0.5):
        if cancel.stopped(abort):
            return None, cancel.REASON
    try:
        path, why, asked = _path(folder, of), "", [t for t in tags or [] if plan.group_of(t) is not None and plan.read_for(plan.group_of(t))]
        before = _load(path) if of else {}
        answers = before
        if not of or not all(_answers(before.get(str(t.get("tag_id"))), t) for t in asked):
            places = {str(r.get("tag_id")): (r.get("local_start"), r.get("local_end")) for r in rows or ()}
            try:
                answers, why = read(parts, places, fps, look, never)
            except Exception as exc:  # noqa: BLE001 - total: whoever asks says it
                answers, why = {p["id"]: _own(p) for p in parts if p["asked"]}, str(exc)[:200] or type(exc).__name__
            if cancel.stopped(abort):
                return None, cancel.REASON
            if not isinstance(answers, dict):
                return None, why or "no answer"
            if of and not why:
                own = {str(t.get("tag_id")): str(t.get("description") or "") for t in asked}
                answers = dict(before, **{i: dict(answers[i] if isinstance(answers.get(i), dict) else {}, of=said) for i, said in own.items()})
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path + ".part", "w", encoding="utf-8") as f:
                    json.dump({"mark": MARK, "answers": answers}, f)
                os.replace(path + ".part", path)
        return attached(tags, answers, lx), why
    finally:
        _ONE.release()
