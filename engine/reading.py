#!/usr/bin/python3
"""What Trust goes by: a film's whole list, read in the order it is on the screen (decided 2026-12-30).

A sentence by itself (judge.py) gets the same answer in every film. Trust asks how bad a thing is AT THAT PLACE: what stands before and after it, who can defend himself, how it builds
up, how often, what it leads to, whether it is a game. "A man shoots another man" may stay in an exchange of fire and not
in an execution.

`read` IS THE CALL: the whole list in, for every violent scene, every wound, drug and operation in it (plan.READ) the mildest
level it may stay at there and one sentence why. The rest is read for what is going on and goes by its own sentence. One reading
serves every level. It is kept beside the film's list (`film`, `kept`) and goes with each entry as `read`, which is all
that plan.judged looks at. Until there is one, a sentence by itself answers (plan.alone), and it is a limit for the reading,
too (`limited`). What stands on the floor (levels.floor) is filtered whatever a reading says (plan.hard).

NOBODY READS YET: `read` is a stand-in that gives back what a sentence by itself says, and with no MARK nobody calls it: the
page and the scan go by the sentences. Whoever writes the real one replaces its body and gives it a MARK; another MARK, and
every film is read anew. To try everything without it, set MARK to any word (test_reading)."""
import hashlib
import json
import os
import threading

import cancel
import levels
import plan
import vidangel

MARK = None                     # who reads, and what is kept is named by it. None: nobody
STAYS = levels.LEVELS[:3]       # an answer is one of these, or None: at no level
_ONE = threading.Lock()         # one film at a time, whoever asks: the page's or the scan's


def read(parts, abort=None, on_progress=None):
    """THE CALL. `parts` is one film's whole list in its order (`parts_of`). Returns ({id: {"stays": one of STAYS or None,
    "why": one sentence}}, "") or (None, why there is no reading). Answers are wanted for the parts that are `asked`; one of
    them it leaves out is filtered on Trust.

    It may take minutes and waits for the machine itself (card.take: a session of the local AI goes first). `abort` stops it
    (cancel.stopped), `on_progress(done, of)` is told how far it is."""
    return {p["id"]: {"stays": p["alone"], "why": p["because"]} for p in parts if p["asked"]}, ""


def parts_of(tags, lx=None):
    """PURE. What `read` is given of a list, first to last: {id, start, end (seconds), heading, kind ("scene", "sound", "word"),
    asked: is an answer wanted, said: the sentence or the word as it was written, hard: the kinds of levels.FLOOR it has, alone: what its sentence by
    itself says (judge.py), because: why it says so}. Words and talk are in it: they tell what is going on."""
    out = []
    for t in tags or []:
        g = plan.group_of(t)
        if g is None or t.get("tag_id") is None:
            continue
        out.append({"id": str(t["tag_id"]), "start": t.get("start"), "end": t.get("end"), "heading": g.get("root") or "", "kind": g["kind"], "asked": plan.read_for(g),
                    "said": str(t.get("description") or "").strip() or ("" if g["kind"] == "scene" else str(g.get("title") or "")),
                    "hard": list(plan.hard(t, g)), "alone": plan.alone(t, g, lx), "because": plan.because(t, g)})
    return sorted(out, key=lambda p: (p["start"] or 0, p["end"] or 0, p["id"]))


def limited(stays, alone, hard=()):
    """PURE. An answer inside its limit: as strict as it likes, and one step milder than the sentence by itself at most, no
    step where a hard rule stands. Anything that is no answer is None."""
    order = STAYS + (None,)
    return order[max(order.index(stays if stays in STAYS else None), order.index(alone if alone in STAYS else None) - (0 if hard else 1))]


def attached(tags, answers, lx=None):
    """PURE. The list with a reading on it. Every entry it was asked about has its `read` then, one without an answer an
    empty one."""
    out = []
    for t in tags or []:
        g = plan.group_of(t)
        if g is None or not plan.read_for(g):
            out.append(t)
            continue
        said = answers.get(str(t.get("tag_id")))
        said = said if isinstance(said, dict) else {}
        out.append(dict(t, read={"stays": limited(said.get("stays"), plan.alone(t, g, lx), plan.hard(t, g)), "why": str(said.get("why") or "")}))
    return out


def _path(parts, folder):
    """Named by what was read and who read it: another list, or another reader, is another reading. Not by `alone` and
    `because`: the limit, which is asked again each time."""
    what = json.dumps([MARK, [{k: v for k, v in p.items() if k not in ("alone", "because")} for p in parts]], sort_keys=True)
    return os.path.join(folder or os.path.join(vidangel.DEFAULT_CACHE, "readings"), hashlib.sha256(what.encode()).hexdigest()[:24] + ".json")


def _load(path):
    try:
        with open(path, encoding="utf-8") as f:
            got = json.load(f)
        return got["answers"] if isinstance(got["answers"], dict) else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def kept(tags, lx=None, folder=None):
    """The list with its reading on it, None where it was not read yet. Asks nobody."""
    if not MARK:
        return None
    answers = _load(_path(parts_of(tags, lx), folder))
    return None if answers is None else attached(tags, answers, lx)


def film(tags, lx=None, folder=None, abort=None, on_progress=None):
    """(the list with its reading on it, "") or (None, why not). Reads it where nobody did before."""
    parts = parts_of(tags, lx)
    while not _ONE.acquire(timeout=0.5):
        if cancel.stopped(abort):
            return None, cancel.REASON
    try:
        path = _path(parts, folder)
        answers = _load(path)
        if answers is None:
            try:
                answers, why = read(parts, abort=abort, on_progress=on_progress)
            except Exception as exc:  # noqa: BLE001 - total: whoever asks says it
                answers, why = None, str(exc)[:200] or type(exc).__name__
            if cancel.stopped(abort):
                return None, cancel.REASON
            if not isinstance(answers, dict):
                return None, why or "no answer"
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path + ".part", "w", encoding="utf-8") as f:
                json.dump({"mark": MARK, "answers": answers}, f)
            os.replace(path + ".part", path)
        return attached(tags, answers, lx), ""
    finally:
        _ONE.release()
