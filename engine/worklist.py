"""The hand-picked work list, and the rule for what gets worked on next.

NOT `queue.py`. That name would shadow the standard library's `queue` module for every module in
this directory, and the failure would be at import time in something unrelated.

WHAT MAKES THIS DIFFERENT FROM VISIONARY. Visionary is an appliance: it picks its own work and runs
until told to stop. Here at most five films are picked by hand, and each waits for its filters to be
chosen and Start pressed. MAX_QUEUE is therefore a CONSTANT and not a setting, the same call Visionary
made for WARMUP_VIDEOS: the architecture does not need to scale past five and does not try to.

THE ORDERING RULE (decided 2026-12-27): a film goes straight through, from its download to its
edition, before the next one is begun. Its download is still on the disk, which holds one film at a
time. Until then every film was scanned first and waited for a person in the middle.

ONE UNIT OF WORK AT A TIME, enforced structurally rather than by a lock: `next_work` returns a single
item and the supervisor that calls it has one thread. Pass 1 and Pass 2 each want the whole machine —
extraction is IO-and-decode bound and the render is eight cores of x265 — so two of them running
together is slower than either alone, on a machine nobody else can use meanwhile.

RESUME IS DERIVED, NOT RECORDED. A film's state lives in its segment map, which is the same file the
page reads and Pass 2 renders from, so there is no second source of truth to fall out of step.
The work list holds only the ordering and the per-film tier.
"""

import json
import os
import threading

import segmap

MAX_QUEUE = 5

# THE QUEUE FILE'S ONE LOCK. Every read-change-write of queue.json in this process holds it: the
# server's handlers (its _LOCK is this object), the runner's two writes, and the rename reader.
# Until 2026-12-27 the runner wrote the file with no lock at all, which could only lose something
# that would be redone; a followed rename is applied exactly once, so that one must not be lost.
# Re-entrant, because a handler that holds it calls helpers that take it again.
LOCK = threading.RLock()

# What a film in the list can be doing, in the order work is taken.
PASS1_READY = ("unscanned", "pass1_queued")
PASS2_READY = ("ready_for_pass_2", "pass2_queued")
TERMINAL = ("done", "failed")

SCHEMA_VERSION = 1


def new_list():
    """PURE."""
    return {"schema": SCHEMA_VERSION, "items": []}


def new_item(path, tier="PG", fingerprint=None):
    """PURE. One hand-picked film.

    `path` is the film's location on the NAS, not locally: the laptop holds one film at a time and
    the work list outlives every local copy."""
    return {"remote_path": path, "tier": tier if tier in segmap.TIERS else "PG",
            "fingerprint": fingerprint, "added": None, "note": "",
            # THE DECISIONS, made before anything is processed (plan.py, user-dictated 2026-12-27).
            # `plan` None = not decided; `decide` says whether there is anything to decide FROM:
            # "checking" (VidAngel is being asked), "needed" (it has a list: the film waits for the
            # choices), "none" (VidAngel has no list for it: the film is not made).
            "plan": None, "decide": None,
            # ACTIVATED IN ITS OWN PANE (decided 2026-12-29): the pipeline works on the films that say
            # so and on no other. Kept here, so a film goes on by itself after a restart of the engine.
            "active": False}


def nas_path(item):
    """PURE. Where the film's file is on the NAS NOW.

    `remote_path` is the path the film was queued under, and it stays the film's NAME for good:
    the scan folder, the local copy, the plan and the app's page are all found by it. When Magnet
    renames or moves the file afterwards (renames.py), where it went is kept beside the name as
    `nas_path`, and everything that reaches the NAS for the film reads this."""
    return (item or {}).get("nas_path") or (item or {}).get("remote_path")


def follow_rename(wl, move):
    """Mutates. The queued paths (`remote_path`) of the films one line of Magnet's rename record
    moved. `move` is a renames.Move; a film it does not touch is left exactly as it was, and a
    move that puts a file back where it was queued leaves no trace."""
    changed = []
    for i in wl.get("items") or []:
        name = i.get("remote_path")
        now = move.path(nas_path(i))
        if not name or now is None:
            continue
        before = i.get("nas_path")
        if now == name:
            i.pop("nas_path", None)
        else:
            i["nas_path"] = now
        if i.get("nas_path") != before:
            changed.append(name)
    return changed


def made_here(name):
    """PURE. Is this file an edition LocalAngel made (render.edition_name), or a reel cut from one? It
    lies beside its original and is never one: nothing lists it, and nothing filters it again."""
    return "{edition-filtered" in str(name or "").rsplit("/", 1)[-1].lower()


def _stem(path):
    return os.path.splitext(os.path.basename(path))[0].lower()


def add(wl, path, tier="PG"):
    """Mutates. (ok, reason). Refuses a sixth film and a duplicate, including the same file under
    the name Magnet has since given it, and an edition made here."""
    items = wl.setdefault("items", [])
    if made_here(path):
        return False, "that is an edition LocalAngel made; add the original"
    if any(path in (i.get("remote_path"), nas_path(i)) for i in items):
        return False, "already in the queue"
    # EVERYTHING ON THE DISK IS FOUND BY THE FILE'S NAME (runners.film_dir, the download), so two films
    # may not share one while both are in line: "S01E01.mkv" of two shows would have been one film.
    for i in items:
        there = i.get("remote_path") or ""
        if _stem(there) == _stem(path):
            return False, ('a film with the same file name is in the queue already (in "%s"); finish or '
                           "remove that one first" % os.path.basename(os.path.dirname(there)))
    if len(items) >= MAX_QUEUE:
        return False, ("the queue holds %d films and that is a constant, not a setting — finish or "
                       "remove one first" % MAX_QUEUE)
    items.append(new_item(path, tier))
    return True, "added"


def remove(wl, path):
    """Mutates. (ok, reason)."""
    items = wl.setdefault("items", [])
    before = len(items)
    wl["items"] = [i for i in items if i.get("remote_path") != path]
    return (len(wl["items"]) < before), ("removed" if len(wl["items"]) < before else "not queued")


def retry(wl, path):
    """Mutates. (ok, reason). Clear a scan failure that happened BEFORE a map existed, so the film is
    picked up again. Only that case: the failure is the item's own record, and nothing else would
    ever clear it (a pre-map failure stops being re-picked by design, see state_of). Live need
    2026-10-06: Drive (2011) failed on a filtergraph escaping bug, and after the fix the only way
    back was to remove and re-add it."""
    for i in wl.get("items") or []:
        if i.get("remote_path") == path:
            if not i.get("failed"):
                return False, "not failed"
            i.pop("failed", None)
            i.pop("note", None)
            return True, "will scan again"
    return False, "not queued"


def set_tier(wl, path, tier):
    """Mutates. (ok, reason). The tier is per film, because a film is filtered TO a target tier —
    which is also how the same source can yield both a G and a PG-13 copy."""
    if tier not in segmap.TIERS:
        return False, "unknown tier %r" % tier
    for i in wl.get("items") or []:
        if i.get("remote_path") == path:
            i["tier"] = tier
            return True, "tier set to %s" % tier
    return False, "not queued"


def needs_decision(item):
    """PURE. Is this film waiting for a PERSON before any processing? True while VidAngel is
    still being asked, and while it has a list nobody has chosen from yet."""
    return item.get("plan") is None and item.get("decide") in ("checking", "needed")


def unavailable(item):
    """PURE. A film VidAngel has no filters for. The app is VidAngel's experience now (filters,
    then Start; user-dictated 2026-12-27), so a title with no list has nothing to switch and
    nothing to start: it is not scanned, and it says why. Before this it was scanned in full and
    left at a review stop the app no longer has."""
    return item.get("plan") is None and item.get("decide") == "none"


def held(item):
    """PURE. Is this film NOT the pipeline's to start: waiting for its filters, or without any?"""
    return needs_decision(item) or unavailable(item)


def active(item):
    """PURE. Is this film activated: worked on, or waiting for its turn?"""
    return bool((item or {}).get("active"))


def switch(wl, path, on):
    """Mutates. Was the film on the list: Activate, or Deactivate, on this film alone. What kept it from
    being started ("lacks") is tried again with the first, and its turn goes with the second: stopped
    and activated later it is in line like any other. What went down with it ("begun") is forgotten."""
    for i in wl.get("items") or []:
        if i.get("remote_path") == path:
            i["active"] = bool(on)
            i.pop("lacks" if on else "turn", None)
            i.pop("begun", None)
            return True
    return False


def lined_up(wl):
    """PURE. The active films in the order they are worked on: the list's, behind the one that was
    taken up already ("turn"). A film that is being made is not interrupted, neither between its scan
    and its render nor by a restart, because one that stands before it in the list was activated."""
    return sorted((i for i in (wl.get("items") or []) if active(i)), key=lambda i: not i.get("turn"))


def on_turn(wl, maps, aside=()):
    """PURE. The active film to work on now, or None."""
    return next((i for i in lined_up(wl) if i.get("remote_path") not in aside
                 and next_work({"items": [i]}, maps)[0]), None)


def take_up(wl, path):
    """Mutates. Is the film still active? Then the turn is its own from here on, and one more pass of it
    has begun (went_down)."""
    item = next((i for i in lined_up(wl) if i.get("remote_path") == path), None)
    if item is None:
        return False
    for i in wl["items"]:
        i.pop("turn", None)
    item["turn"] = True
    item["begun"] = int(item.get("begun") or 0) + 1
    return True


def ended(wl, path):
    """Mutates. The film's pass came to an end of its own, whichever. Was there one to end?"""
    return any([i.pop("begun", None) is not None for i in wl.get("items") or [] if i.get("remote_path") == path])


def went_down(item):
    """PURE. How often in a row the engine went down in the middle of this film: the passes that were begun and
    came to no end, but for the one that runs now. Nothing of the engine's is left then to write it down."""
    return max(0, int((item or {}).get("begun") or 0) - 1)


def settle(wl, maps):
    """Mutates. The films switched off here: active, with nothing left that is done without a person.
    A finished film and a failed one switch themselves off (decided 2026-12-29). One that says
    "running" is left alone: its pass was cut off, and it is put back in line (runners.reconcile)."""
    off = [i for i in lined_up(wl) if not next_work({"items": [i]}, maps)[0]
           and not state_of(i, maps).endswith("_running")]
    for i in off:
        switch(wl, i.get("remote_path"), False)
    return [i.get("remote_path") for i in off]


def set_plan(wl, path, plan):
    """Mutates. (ok, reason). Store the choices for a queued film. `plan` must already be
    normalised (plan.normalize); None clears it."""
    if plan is not None and not isinstance(plan, dict):
        return False, "not a plan"
    for i in wl.get("items") or []:
        if i.get("remote_path") == path:
            i["plan"] = plan
            return True, "choices saved" if plan is not None else "choices cleared"
    return False, "not queued"


def set_decide(wl, path, value):
    """Mutates. (ok, reason). Record what the VidAngel lookup found for a queued film."""
    if value not in ("checking", "needed", "none", None):
        return False, "unknown value %r" % (value,)
    for i in wl.get("items") or []:
        if i.get("remote_path") == path:
            i["decide"] = value
            return True, "recorded"
    return False, "not queued"


def state_of(item, maps):
    """PURE. The film's state, read from its segment map, or `unscanned` when it has none.

    Read rather than stored. A second copy of this would be a second thing that can disagree with
    the file the page shows and Pass 2 renders from."""
    fp = item.get("fingerprint")
    sm = maps.get(fp) if fp else None
    if sm:
        return sm.get("state", "unscanned")
    # NO MAP YET. A film whose Pass 1 failed before a fingerprint existed has nowhere else to carry
    # that, and `unscanned` is in PASS1_READY — so without this the supervisor re-downloaded and
    # re-scanned it on every tick and no other film in the queue ever got a turn.
    if item.get("failed"):
        return "failed"
    return "unscanned"


def next_work(wl, maps):
    """PURE. (kind, item) for the single next unit of work, or (None, None).

    A film that is ready to render first, then the next scan."""
    items = wl.get("items") or []
    # A FILM GOES STRAIGHT THROUGH (decided 2026-12-27). Its scan left it ready to render with its
    # download still on disk, so its render comes before the next film's scan: the disk holds one film
    # at a time, and scanning another first would mean fetching this one twice. The last loop is for a
    # film from before that day, which has no plan of its own.
    for item in items:
        if item.get("plan") is not None and state_of(item, maps) in PASS2_READY:
            return "pass2", item
    for item in items:
        # A film waiting for its choices is a person's, not the pipeline's.
        if state_of(item, maps) in PASS1_READY and not held(item):
            return "pass1", item
    for item in items:
        if state_of(item, maps) in PASS2_READY:
            return "pass2", item
    return None, None


def awaiting_decision(wl, maps):
    """PURE. The films waiting for somebody to choose what to filter, in queue order."""
    return [i for i in (wl.get("items") or [])
            if needs_decision(i) and state_of(i, maps) in PASS1_READY]


def counts(wl, maps):
    """PURE. {state: n} across the list, for the queue card."""
    out = {}
    for item in wl.get("items") or []:
        s = state_of(item, maps)
        out[s] = out.get(s, 0) + 1
    return out


def awaiting_review(wl, maps):
    """PURE. The films whose map has a card without an answer, in queue order."""
    return [i for i in (wl.get("items") or []) if state_of(i, maps) == "awaiting_review"]


def is_idle(wl, maps):
    """PURE. Nothing left to do without a human."""
    return next_work(wl, maps) == (None, None)


def prune_finished(wl, maps):
    """Mutates. Drop films that are done, so the five slots mean five films still in flight.

    `failed` is NOT pruned: a film that failed is the one thing Adam most needs to still see, and
    silently freeing its slot would hide it."""
    keep, dropped = [], []
    for i in wl.get("items") or []:
        if state_of(i, maps) == "done":
            dropped.append(i)
        else:
            keep.append(i)
    wl["items"] = keep
    return dropped


# ---- persistence ----------------------------------------------------------------------------

def list_path(state_dir):
    """PURE."""
    return os.path.join(state_dir, "queue.json")


def save(wl, path, now=None):
    """Atomic. A truncated work list loses films Adam chose by hand."""
    wl["schema"] = SCHEMA_VERSION
    wl["updated"] = now or wl.get("updated")
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".part"
    with open(tmp, "w") as f:
        json.dump(wl, f, indent=1, sort_keys=True)
    os.replace(tmp, path)
    return path


def _keep(path):
    """Where the unreadable list is kept, for the reason. Once: its name is its own time."""
    try:
        aside = "%s.unreadable-%d" % (path, os.stat(path).st_mtime)
        if not os.path.exists(aside):
            os.link(path, aside)
        return ", kept as %s" % os.path.basename(aside)
    except OSError:
        return ""


def load(path):
    """(worklist, reason). An empty list on anything unreadable — never a partial one. What could not
    be read stays beside it under another name: the next save writes over the file, and the films and
    their switches were chosen by hand."""
    try:
        with open(path) as f:
            doc = json.load(f)
    except FileNotFoundError as e:
        return new_list(), "starting empty: %s" % e
    except (OSError, ValueError) as e:
        return new_list(), "starting empty: %s%s" % (e, _keep(path))
    if not isinstance(doc, dict) or not isinstance(doc.get("items"), list):
        return new_list(), "not a work list%s" % _keep(path)
    if doc.get("schema") != SCHEMA_VERSION:
        return new_list(), "schema %s (expected %s)%s" % (doc.get("schema"), SCHEMA_VERSION, _keep(path))
    return doc, "loaded"
