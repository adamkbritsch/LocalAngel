"""Bulk selection, a preview, and a real undo for the review screen.

THE MEASUREMENT THAT FORCES THIS. One episode's Pass 1 produced 318 FEMALE_BREAST_EXPOSED moments
(measured 2026-09-23) — largely the same subject, in the same handful of shots, over and over.
Deciding those one card at a time is twenty minutes of identical keystrokes, and the honest
prediction is not a careful review: it is the key held down, which decides the six moments that were
different along with the 312 that were not. A queue that cannot be addressed in groups does not get
reviewed carefully; it gets rushed, and rushing is the failure this whole application exists to
prevent. So the queue has to be addressable by predicate.

AND A BULK ACTION IS THE CHEAPEST WAY TO DESTROY AN EVENING OF WORK, because one keystroke can now
touch every moment in the film. Undo is therefore not a courtesy feature here; it is the precondition
for the feature existing at all, and it has to be EXACT. `undo` restores the prior `decision` AND
`decision_source` for every moment its record covers, including the moments that were `pending`.
Restoring everything to `pending` instead would look like a fix in the UI and would be data loss
wearing the costume of one: the moments Adam had already decided before the bulk would come back
undecided, and nothing on screen would say so.

PASSING NO PREDICATE SELECTS NOTHING, not everything. An empty predicate is what a UI produces when
a filter field has not been filled in yet, and the convenient reading of it — "all moments" — is a
footgun pointed at the whole film. For the same reason the predicates are spelled out as named
parameters instead of being collected from **kwargs: `select(moments, labl="X")` is a TypeError
rather than a silent whole-film selection.

PREVIEW IS A SEPARATE, PURE CALL, so the UI can show what would change before anything does — split
into the moments that would move, the ones already at that decision, the ones the decision does not
fit, and the hand-decided ones a default apply refuses to touch. `segmap.decision_fits` is the only
authority on fit, and this module never second-guesses it: a `mute` written onto a nudity moment
silenced 16.7 seconds of dialogue and left the nudity fully visible while every gate reported the
film ready (live-caught 2026-09-23). A bulk apply is the fastest possible way to reproduce that 318
times, so an ill-fitting decision is refused and reported, never written.

THE DEFAULT PROTECTS A HAND DECISION. `decision_source == "me"` means a person looked at that one
moment and chose; a later bulk rule is a coarser instrument and does not get to overwrite it unless
the caller passes `force=True` and says so in the UI. `bulk_rule` and `profile` carry no such
protection — they were applied by a rule and another rule may supersede them.

WHAT THIS MODULE DOES NOT DO, stated plainly: it writes nothing to disk. The caller persists the map
with `segmap.save`, and the undo stack lives in memory and dies with the process, so undo covers a
review session and not the history of the film. A durable undo log would be a second file that can
disagree with the segment map, and the map is the record.

The segment-map parameter is named `sm` throughout rather than `segmap`, because this module imports
`segmap` and a shadowed module is a landmine for the next edit.
"""

import time

import segmap

# The `decision_source` values in play. segmap names them only in a comment beside the field; they
# are spelled out here because the protection rule below turns on the exact string, and a typo'd
# source ("human", "adam") would silently opt a decision OUT of being protected.
# "ai" was added 2026-09-24 with the adjudication MCP: an AI can now work the queue so Adam does not
# have to look at explicit material himself. It is a SEPARATE source rather than "me" because the whole
# value of the field is that a later reader can tell who decided — and the two are not
# interchangeable evidence. A verdict from a vision model that saw one 640 px crop is not a person
# watching the film.
SOURCES = ("me", "bulk_rule", "profile", "ai")

# The sources that mean "a person judged this one moment". Everything else was applied by a rule.
#
# "ai" IS DELIBERATELY NOT HERE. Protection exists so a coarse rule cannot overwrite a careful
# per-moment human judgement; an AI verdict is per-moment but it is not a human's, and if Adam then
# sweeps the film with a bulk rule his rule should win — he can see the count before it applies, and he
# is the one accountable for what ships. Adding "ai" here would make an AI's verdict harder to
# override than a rule Adam typed, which is the wrong way round.
HUMAN_SOURCES = ("me",)

# How many bulk actions the stack keeps. Bounded on purpose: an unbounded list of records pinning
# every prior decision of a 318-moment film is memory that grows for the length of a session. The
# stack counts what it drops rather than pretending the history is infinite.
UNDO_DEPTH = 50

RECORD_KIND = "bulk_apply"


def is_deliberate(moment):
    """PURE. Did a person decide THIS moment, one at a time?

    Both halves are required. A moment carrying `decision_source == "me"` but still `pending` has no
    decision to protect, and treating it as protected would make a stale source field able to veto a
    bulk action for the rest of the film's life."""
    decision = moment.get("decision") or "pending"
    return decision != "pending" and moment.get("decision_source") in HUMAN_SOURCES


def _matches_one(value, spec):
    """PURE. One moment field against a predicate that is either a single value or a collection.

    Collections are accepted because the useful review-screen filters are naturally plural — "every
    exposure label", "review and high_confidence" — and making the caller loop and union the results
    is how a caller ends up unioning them with OR where the rest of this module means AND."""
    if isinstance(spec, (list, tuple, set, frozenset)):
        return value in spec
    return value == spec


def _overlaps(moment, frames):
    """PURE. Does the moment intersect the half-open frame span [frames[0], frames[1])?

    OVERLAP, not containment. A long moment that straddles the edge of the chosen span is visible
    inside it, and containment would quietly exclude exactly the long moments — the ones most worth
    bulk-deciding — from a selection made by dragging over a stretch of the film.

    The degenerate case is handled rather than ignored: a moment whose end equals its start would
    fail every interval test and so be unselectable by frame range forever, which is the kind of
    silent hole this codebase keeps finding after it has shipped.

    A SPAN whose end is not after its start is the empty set and matches nothing. It did not, and the
    two degenerate paths disagreed with each other (found 2026-09-23): `select(ms, frames=(500, 500))`
    answered ['long'] for a moment covering frames 0-1000, because the straddle test is true on both
    sides of a zero-width span, while the same call against a zero-length moment AT 500 answered [].
    A reversed span was worse than useless: on a 318-moment episode plus one film-length moment
    [0, 13000), `frames=(9000, 1000)` returned that film-length moment alone and none of the other
    201 that the forward span (1000, 9000) matches — 202 against 1 — and `describe` then told the
    reviewer "1 moment(s) would become blackout" about a drag that had covered two hundred of them.
    Nothing shipped passes `frames` yet — the dashboard whitelists
    label/category/bucket/decision/shot_id — so this was caught as a broken contract rather than as
    a wrong bulk.

    A reversed span is NOT normalised here. A UI that hands the engine (900, 300) for a backwards
    drag has a bug of its own, and silently reading it as (300, 900) is how that bug ships; a caller
    that means "the stretch the user dragged over" sorts the pair before calling."""
    a, b = int(frames[0]), int(frames[1])
    if b <= a:
        return False
    start = int(moment.get("start_frame") or 0)
    end = int(moment.get("end_frame") or 0)
    if end <= start:
        return a <= start < b
    return start < b and end > a


def select(moments, label=None, category=None, bucket=None, decision=None,
           severity_min=None, severity_max=None, confidence_min=None, confidence_max=None,
           shot_id=None, frames=None):
    """PURE. The ids of the moments matching EVERY predicate given. [] when none is given.

    Predicates combine with AND. `label`, `category`, `bucket`, `decision` and `shot_id` take a
    single value or a collection of them; the severity and confidence bounds are inclusive; `frames`
    is a half-open (start, end) span matched by overlap, and a span whose end is not after its start
    is the empty set and matches nothing rather than being normalised.

    Returning IDS, not moment dicts, is deliberate. Everything downstream — preview, apply, the
    undo record — addresses a moment by id, and handing back dicts invites a caller to mutate the
    list it got and believe it has decided something. A moment with no id is skipped: it cannot be
    addressed by a bulk action at all, and pretending otherwise would put an unreachable id in a
    record that later reports it as missing.

    An empty predicate returns [] rather than every id. See the module docstring: a UI with an
    unfilled filter field is the common case, and "all moments in the film" is the one selection
    nobody asks for on purpose."""
    given = (label, category, bucket, decision, severity_min, severity_max,
             confidence_min, confidence_max, shot_id, frames)
    if all(p is None for p in given):
        return []

    out = []
    for m in moments or []:
        mid = m.get("id")
        if not mid:
            continue
        if label is not None and not _matches_one(m.get("label"), label):
            continue
        if category is not None and not _matches_one(m.get("category"), category):
            continue
        if bucket is not None and not _matches_one(m.get("bucket"), bucket):
            continue
        if decision is not None and not _matches_one(m.get("decision") or "pending", decision):
            continue
        sev = int(m.get("severity") or 0)
        if severity_min is not None and sev < int(severity_min):
            continue
        if severity_max is not None and sev > int(severity_max):
            continue
        conf = float(m.get("confidence") or 0.0)
        if confidence_min is not None and conf < float(confidence_min):
            continue
        if confidence_max is not None and conf > float(confidence_max):
            continue
        if shot_id is not None and not _matches_one(m.get("shot_id"), shot_id):
            continue
        if frames is not None and not _overlaps(m, frames):
            continue
        out.append(mid)
    return out


def groups(moments):
    """PURE. (label, category) groups, most numerous first — what the bulk screen offers.

    This is the 318 case made visible: one row saying "FEMALE_BREAST_EXPOSED — 318, 318 undecided"
    is the affordance that turns an unusable queue into one keystroke. `decided` is counted
    separately from `total` so a group that is half-reviewed by hand is not offered as if it were
    untouched, and `manual` counts the ones a default bulk would refuse to overwrite — the number
    that makes the difference between "this changes 318 moments" and "this changes 300 and skips 18
    you decided yourself"."""
    index = {}
    order = []
    for m in moments or []:
        key = (m.get("label"), m.get("category"))
        if key not in index:
            index[key] = {"label": key[0], "category": key[1], "total": 0,
                          "decided": 0, "pending": 0, "manual": 0}
            order.append(key)
        row = index[key]
        row["total"] += 1
        if (m.get("decision") or "pending") == "pending":
            row["pending"] += 1
        else:
            row["decided"] += 1
        if is_deliberate(m):
            row["manual"] += 1
    rows = [index[k] for k in order]
    # Most numerous first, then alphabetically — a stable order, because a bulk screen whose rows
    # reshuffle between polls is a bulk screen on which the wrong row gets clicked.
    rows.sort(key=lambda r: (-r["total"], str(r["label"]), str(r["category"])))
    return rows


def _index_by_id(moments):
    """PURE. {id: moment}. Later duplicates lose, which matches how the UI reads the list."""
    out = {}
    for m in moments or []:
        mid = m.get("id")
        if mid and mid not in out:
            out[mid] = m
    return out


def _dedupe(ids):
    """PURE. `ids` in first-seen order with duplicates collapsed.

    A duplicate is not an error — a UI that unions two selections produces them — but it must not
    count twice in a preview, and it must not appear twice in an undo record, where a second entry
    would carry the value the first pass had already overwritten."""
    seen, out = set(), []
    for mid in ids or []:
        if mid in seen:
            continue
        seen.add(mid)
        out.append(mid)
    return out


def preview(moments, ids, decision, force=False):
    """PURE. What an apply WOULD do, without doing any of it. Returns a report dict.

    The buckets are disjoint and every id lands in exactly one of them:

      change     — apply(force=force) would rewrite these
      already    — the decision is already exactly this one, so applying is a genuine no-op
      inert      — `segmap.decision_fits` says the decision renders nothing for that category
      protected  — a hand decision (`decision_source` in HUMAN_SOURCES); with force=True these ARE
                   in `change` as well, so the UI can say how many of your own decisions it
                   overwrites while still showing the true total
      missing    — no moment with that id is in this map

    `already` is tested before `protected` on purpose: a hand-decided moment that already carries the
    decision being applied is a no-op, not a conflict, and reporting it as a conflict would train the
    user to force a bulk that never needed forcing.

    A matching decision is left ENTIRELY alone, including its `decision_source`. Rewriting the source
    of a moment whose decision already matches would change whether a later bulk may overwrite it
    while changing nothing visible on the card — an invisible edit to the one field that protects
    Adam's own work.

    Raises ValueError on a decision outside segmap.DECISIONS. That is a caller bug, and returning a
    report full of zeroes would present it as a legitimate "nothing to do"."""
    if decision not in segmap.DECISIONS:
        raise ValueError("unknown decision %r; expected one of %s"
                         % (decision, ", ".join(segmap.DECISIONS)))
    index = _index_by_id(moments)
    report = {"decision": decision, "force": bool(force), "change": [], "already": [],
              "inert": [], "protected": [], "missing": []}
    for mid in _dedupe(ids):
        m = index.get(mid)
        if m is None:
            report["missing"].append(mid)
            continue
        if not segmap.decision_fits(m.get("category"), decision):
            report["inert"].append(mid)
            continue
        if (m.get("decision") or "pending") == decision:
            report["already"].append(mid)
            continue
        if is_deliberate(m):
            report["protected"].append(mid)
            if not force:
                continue
        report["change"].append(mid)
    return report


def describe(report):
    """PURE. One plain sentence for the confirm step, naming every refusal.

    The counts that are zero are left out, because a confirm dialog listing four zeroes is a dialog
    nobody reads — and this one has to be read."""
    decision = report.get("decision")
    bits = ["%d moment(s) would become %s" % (len(report.get("change") or []), decision)]
    already = report.get("already") or []
    if already:
        bits.append("%d already %s" % (len(already), decision))
    inert = report.get("inert") or []
    if inert:
        bits.append("%d refused because %s does nothing for their category" % (len(inert), decision))
    protected = report.get("protected") or []
    if protected:
        if report.get("force"):
            bits.append("%d overwrite a decision you made by hand" % len(protected))
        else:
            bits.append("%d skipped because you decided them by hand" % len(protected))
    missing = report.get("missing") or []
    if missing:
        bits.append("%d not in this film's map" % len(missing))
    return "; ".join(bits)


def apply(sm, ids, decision, source="bulk_rule", force=False, now=None):
    """MUTATES `sm` in place. Returns (sm, undo_record).

    The returned map is the SAME OBJECT that was passed in, not a copy — the caller holds the map the
    review UI is reading and a copy would silently diverge from it. The caller persists it with
    `segmap.save`.

    `source` defaults to `bulk_rule`, which is the honest label: this is a rule Adam invoked over a
    group, not a judgement he made about each moment. Recording it as `me` would be a small lie with
    a real consequence — the next bulk action would then refuse to touch any of it.

    A record is returned even when nothing changed, because a caller that only sometimes receives a
    record is a caller that sometimes forgets to push one, and the missing push is invisible until
    the undo is needed.

    Raises ValueError on an unknown decision or an unknown source. An unrecognised source is worth
    refusing rather than storing: it would read as "not a human decision" forever after, so the next
    bulk would overwrite work this one was told to attribute to a person."""
    if source not in SOURCES:
        raise ValueError("unknown decision_source %r; expected one of %s"
                         % (source, ", ".join(SOURCES)))
    moments = sm.get("moments") or []
    report = preview(moments, ids, decision, force=force)
    index = _index_by_id(moments)

    before = []
    for mid in report["change"]:
        m = index[mid]
        before.append({"id": mid,
                       "decision": m.get("decision") or "pending",
                       "decision_source": m.get("decision_source")})
        m["decision"] = decision
        m["decision_source"] = source

    record = {
        "kind": RECORD_KIND,
        "decision": decision,
        "source": source,
        "force": bool(force),
        "at": time.time() if now is None else now,
        "applied": len(before),
        # The prior value of every moment this action touched. Plain JSON-shaped data, so a caller
        # that wants to log what a bulk pass did can write the record out as it stands. `undo` stamps
        # an entry with `undo_state` once it has dealt with it, which is how a second undo knows not
        # to count a moment it has already put back as drift.
        "before": before,
        "skipped": {"already": list(report["already"]),
                    "inert": list(report["inert"]),
                    "protected": [] if force else list(report["protected"]),
                    "missing": list(report["missing"])},
        # Named separately from `skipped` because forcing over a hand decision is the one thing in
        # here worth being able to find again afterwards.
        "overwrote_manual": list(report["protected"]) if force else [],
        "undone": False,
        "undone_at": None,
    }
    return sm, record


def undo(sm, record, force=False, now=None, stack=None):
    """MUTATES `sm`. (ok, reason). Restores the exact prior decision AND decision_source.

    Exact, not approximate. Every entry goes back to the pair it held before the bulk, `pending`
    included — a moment that was `pending` returns to `pending` with its source back to None, and a
    moment that carried `blackout` from a profile returns to `blackout`/`profile`. An undo that put
    everything back to `pending` would be indistinguishable in the UI from a correct one and would
    quietly discard every decision that predated the bulk.

    A moment whose decision has CHANGED SINCE the bulk is left alone and reported, not reverted.
    Drift means somebody decided that moment again afterwards — by hand, or by a later bulk — and the
    earlier action's undo has no business resurrecting a stale value over a newer choice. Both halves
    of the pair count: a moment whose decision is unchanged but whose source became `me` was
    re-affirmed by a person on that card, and reverting it discards that. `force=True` overrides, for
    the caller who has shown the count and been told to go ahead.

    EVERY ENTRY IS STAMPED WITH WHAT HAPPENED TO IT — `undo_state` of "restored", "drifted", "blocked"
    or "gone" — AND A LATER PASS SKIPS THE ONES IT ALREADY RESTORED. "restored" and "gone" are the only
    two stamps a later pass believes; "drifted" and "blocked" are both re-tested, because the reviewer
    can put a drifted moment back and stepping the newer record back lifts a block. It stamped nothing at
    all once, and that was
    the most expensive bug this file has had (found 2026-09-23). A record covering 318 bulk-decided
    moments, one of which the reviewer then re-decided by hand, undid the other 317 correctly; the
    second press re-examined all 318, found 317 of them at `pending` rather than at the value the
    bulk had written, and called every one of them drift: "restored 0 moment(s); 318 left alone
    because they were decided again after the bulk — pass force=True to override". Three separate
    costs. The count is a false statement about 317 moments, and it is the number the reviewer is
    asked to consent to forcing over — a force granted on it overwrites the one hand decision the
    drift rule exists to protect. `record["restored"]` was overwritten 317 -> 0, destroying the
    record's own log of what it put back. And `undone` could never be set, so the record stayed at the
    head of `undoable()` answering "restored 0" for the rest of the session — which is a refusal the
    reviewer can act on, and is why the answer was to stop the false drift rather than to drop the
    record out of the stack (see the regression note in `undoable`).

    The trigger is ordinary, not exotic: dashboard/server.py writes `decision_source = "me"` when the
    reviewer re-affirms the SAME decision on a card, and a changed source alone reads as drift.

    `record["restored"]` is therefore a RUNNING TOTAL of what this record has put back across every
    pass, while the returned sentence counts what THIS call did.

    Undoing twice is a no-op that says so. The record is marked `undone` once nothing is left that it
    could still legitimately restore, and a second call refuses instead of writing the same prior
    values over whatever is there now.

    THE ORDERING GUARANTEE LIVES IN THE STACK, AND `stack=` IS HOW THIS CALL SEES IT. Apply blackout,
    then skip, then blackout again, then undo the FIRST record: it sees exactly the pair it wrote,
    finds no drift, restores its stale prior value over the third action's result and marks itself
    undone — a bulk that was never undone, silently discarded (found 2026-09-23, still reproducing
    2026-09-24). The drift rule cannot catch it and never will: drift compares VALUES, and both
    actions wrote the same value. What catches it is the stack. When `stack` is passed, an entry whose
    moment is still held by a NEWER un-undone record is refused, stamped `blocked`, named in
    `record["blocked"]` and counted in the sentence — a report, not a silent skip.

    `force` does NOT override a block, and that is the difference between the two refusals. Drift is a
    newer DECISION the reviewer can be shown and asked about; a block is a newer RECORD, whose own
    `before` still says the moment held what this record wrote. Forcing past it would make that
    record's log a lie about a moment nobody was asked about. The way past a block is to step the
    newer action back first, which is the order this module has always claimed to work in.

    WITHOUT `stack` THIS CALL CANNOT SEE ORDERING AT ALL. A previous version of this docstring said
    the hazard was mitigated because one should "step back out of order only through `undo_last`,
    which always takes the newest undoable record" — and at the moment it was written `undoable` was
    skipping a drift-held record to hand back an OLDER one, so the stated mitigation was false and the
    hazard was reachable from the HTTP API (see the regression note in `undoable`). `undo_last` passes
    the stack. A caller holding a record directly should pass it too; a caller that cannot is
    undoing on values alone and gets only the drift rule."""
    if not isinstance(record, dict) or record.get("kind") != RECORD_KIND:
        return False, "not a bulk undo record"
    if record.get("undone"):
        return False, ("already undone — nothing to restore (undoing twice steps back once, not "
                       "twice)")

    index = _index_by_id(sm.get("moments") or [])
    written = (record.get("decision"), record.get("source"))
    stamp = time.time() if now is None else now
    # Recomputed every pass rather than stamped once: a block lifts the moment the newer record is
    # stepped back, and a stamp that outlived the record it named would make an older bulk
    # permanently un-undoable for a reason that had already gone away.
    shadowed = _shadowed_ids(stack, record) if stack is not None else frozenset()
    restored, drifted, gone, blocked = 0, [], [], []
    for entry in record.get("before") or []:
        # Put back by an earlier pass of this same record: skipped, not re-examined. Re-examining it
        # is what turned 317 correctly restored moments into 317 reported drifts, and what let a
        # forced retry write a stale prior value over a decision made after the first undo.
        if entry.get("undo_state") == "restored":
            continue
        mid = entry.get("id")
        m = index.get(mid)
        if m is None:
            entry["undo_state"] = "gone"
            gone.append(mid)
            continue
        # Tested before drift and NOT overridden by force: a newer record holding this moment is the
        # one refusal the reviewer was never shown a count for, because it is about the stack rather
        # than about the film.
        if mid in shadowed:
            entry["undo_state"] = "blocked"
            blocked.append(mid)
            continue
        current = (m.get("decision") or "pending", m.get("decision_source"))
        if current != written and not force:
            entry["undo_state"] = "drifted"
            drifted.append(mid)
            continue
        m["decision"] = entry.get("decision") or "pending"
        m["decision_source"] = entry.get("decision_source")
        entry["undo_state"] = "restored"
        restored += 1

    # Marked undone only when nothing was refused, so a caller that has shown the count can still
    # reach this record with force=True, and a record a newer bulk blocked stays reachable after that
    # newer bulk is stepped back. Marking it undone on a blocked pass would drop it out of the stack
    # having restored nothing.
    if not drifted and not blocked:
        record["undone"] = True
        record["undone_at"] = stamp
    record["restored"] = int(record.get("restored") or 0) + restored
    record["drifted"] = list(drifted)
    record["gone"] = list(gone)
    record["blocked"] = list(blocked)

    bits = ["restored %d moment(s)" % restored]
    if drifted:
        bits.append("%d left alone because they were decided again after the bulk — pass force=True "
                    "to override" % len(drifted))
    if blocked:
        bits.append("%d left alone because a later bulk that has not been undone also decided them — "
                    "step that one back first" % len(blocked))
    if gone:
        bits.append("%d no longer in this map" % len(gone))
    return True, "; ".join(bits)


# ---- the stack ------------------------------------------------------------------------------

def new_stack(limit=UNDO_DEPTH):
    """PURE. An empty undo stack for one review session."""
    return {"records": [], "limit": int(limit), "dropped": 0}


def _restorable(record):
    """PURE. The `before` entries this record STILL HOLDS — the ones no pass has put back.

    Empty means the record is SPENT: stepping it back again would write nothing at all. `undone` alone
    does not answer that question, which is why this exists. A record is deliberately left un-undone
    while a moment drifted or a newer bulk blocked it, and an apply that changed nothing returns a
    record whose `before` was empty from the start and never had anything to restore.

    A DRIFTED OR BLOCKED ENTRY IS STILL HELD, and judging it on the stamp the last pass left was a
    regression (found 2026-09-24). `drifted` was sticky: the reviewer re-applied the bulk's own
    decision to the one moment that had drifted, so the moment carried exactly what the bulk wrote and
    was restorable again, but `depth` read 0 and the UI answered "nothing to undo" while the bulk's
    decision stood on the film. Only `undo` can judge drift, because only `undo` has the map; this
    function reports what is OUTSTANDING and lets the undo re-test it against the moment.

    `gone` is the one stamp that is not re-tested, because no amount of retrying or forcing brings a
    moment back into a map it has left, and a record whose remaining moments are all gone would
    otherwise sit at the head of the stack forever answering "restored 0"."""
    if record.get("undone"):
        return []
    out = []
    for entry in record.get("before") or []:
        state = entry.get("undo_state")
        if state in ("restored", "gone"):
            continue
        out.append(entry)
    return out


def _shadowed_ids(stack, record):
    """PURE. The moment ids a NEWER un-undone record on `stack` is still holding.

    These are the moments an undo of `record` must refuse. Apply blackout, then skip, then blackout
    again: the first record finds exactly the pair it wrote, so the drift rule sees nothing wrong, and
    restoring puts back a value from before all three while the third record — never undone — still
    claims the moment (found 2026-09-23, still reproducing 2026-09-24). Newer-record ids are the only
    witness this module has; the alternative is a per-moment "when was this decided" stamp, which
    belongs to segmap's schema and does not exist.

    A DRIFTED entry of a newer record shadows just as hard as an untouched one. That is the case that
    reached the reviewer: a later `skip` bulk drifted because the reviewer then re-decided those
    moments to `blackout` by hand, and the older `blackout` record therefore matched what was on the
    film exactly. The later record's `before` still records `blackout` as the value it will put back,
    so letting the older one restore `pending` there destroys the newer record's own undo as well as
    the reviewer's decision.

    A record that is not on this stack at all is treated as older than everything on it, which refuses
    rather than corrupts: passing a record and a stack that do not belong together is a caller bug,
    and the safe reading of a bug is the one that writes nothing."""
    records = list((stack or {}).get("records") or [])
    cut = -1
    for i, r in enumerate(records):
        if r is record:
            cut = i
            break
    out = set()
    for newer in records[cut + 1:]:
        if newer.get("undone"):
            continue
        for entry in _restorable(newer):
            mid = entry.get("id")
            if mid:
                out.add(mid)
    return out


def push(stack, record):
    """MUTATES. Adds a record to the stack and returns the stack.

    Records are KEPT once undone rather than popped, because the list doubles as the log of what a
    bulk pass actually did to the film, and a popped record cannot be shown in the UI as "undone".
    `undoable` is what "the stack" means for stepping back.

    WHEN THE STACK IS FULL, A SPENT RECORD IS DROPPED BEFORE A LIVE ONE. Dropping the oldest outright
    looked right and was not (measured 2026-09-23): on a 2-deep stack, one real 318-moment apply
    followed by two double-clicked no-op applies pushed the real record off the end, so all 318
    decisions became permanently un-undoable while the two records that could restore nothing stayed.
    A record that can still restore something outranks the log. Only a drop that costs an undo is
    counted in `dropped`, because the "fell off the end" message exists to say that an action can no
    longer be stepped back, and dropping a spent record takes no undo away.

    Raises ValueError on anything that is not an apply record: the bug belongs at the push, where it
    was introduced, not at the undo, where it would surface as a refusal in the middle of recovering
    from something else."""
    if not isinstance(record, dict) or record.get("kind") != RECORD_KIND:
        raise ValueError("only a bulk apply record can be pushed, got %r"
                         % (record.get("kind") if isinstance(record, dict) else type(record)))
    records = stack.setdefault("records", [])
    records.append(record)
    limit = int(stack.get("limit") or UNDO_DEPTH)
    while len(records) > limit:
        victim = 0
        for i, r in enumerate(records):
            if not _restorable(r):
                victim = i
                break
        lost = records.pop(victim)
        if _restorable(lost):
            stack["dropped"] = int(stack.get("dropped") or 0) + 1
    return stack


def undoable(stack):
    """PURE. The actions still outstanding, MOST RECENT FIRST. POSITION 0 IS THE ONLY ONE A PLAIN
    UNDO MAY TAKE; the rest are the order the presses after it will follow.

    Most recent first is not a presentation choice. Each record restores the value a moment held
    before that action, so stepping back out of order restores a value that predates a later action
    which is still standing. Newest-first is the order in which undo actually works.

    A RECORD HELD BACK BY DRIFT STAYS AT THE HEAD OF THIS LIST AND THE OLDER ONES SIT BEHIND IT.
    Skipping it to hand back an older record was a regression that cost the reviewer work he could not
    see (reproduced through the real HTTP handlers 2026-09-24). Two bulks over the same label,
    `blackout` then `skip`; the reviewer then re-decides that label to `blackout` from a card, which
    `dashboard/server.py` writes as `bulk_rule` and pushes no record for. The newer `skip` record
    correctly refuses — the moments no longer carry what it wrote — but it was then dropped out of this
    list, so the SECOND undo press was handed the older `blackout` record, which found exactly the pair
    it had written, reported a clean "restored 3 moment(s)" with no warning of any kind, and put all
    three moments back to `pending`: the reviewer's own decision discarded, the newer bulk still not
    undone. On the measured episode that is 318 decisions on one keypress, against a module whose
    contract is that undo "has to be EXACT". A record that cannot be stepped back BLOCKS the ones
    beneath it; it does not get stepped over. `undo` says why, in words, and the way past it is
    `force=True` on that record — never an older one.

    ONLY A SPENT RECORD IS SKIPPED — one whose `before` was empty from the start, one every entry of
    which a pass has already put back, or one whose remaining moments have left the map. A spent record
    can write nothing, so skipping it cannot restore a stale value over anything. That is what the
    double-clicked apply needs: its record has an empty `before`, and while it was listed the first
    undo press was spent on it while the real bulk stayed applied and the pass-2 gate stayed green
    (measured 2026-09-23).

    `depth` is the length of this list, so the number the UI shows is the number of actions that have
    not been stepped back — not the number that would succeed on the next press. Over-counting is the
    safe direction: a press against a held record answers with the reason it is held, while
    under-counting it answers "nothing to undo" about a bulk whose decisions are still on the film."""
    return [r for r in reversed(stack.get("records") or [])
            if not r.get("undone") and _restorable(r)]


def depth(stack):
    """PURE. How many bulk actions have not been stepped back — the number the UI shows.

    Counts a record that is currently held back by drift, because it HAS not been stepped back and its
    decisions are still on the film. Reading 0 there is the answer that told the reviewer there was
    nothing to undo while 318 bulk-written decisions stood (regression found 2026-09-24)."""
    return len(undoable(stack))


def undo_last(sm, stack, force=False):
    """MUTATES. (ok, reason). Steps back the most recent bulk action that has not been undone.

    ALWAYS THE NEWEST OUTSTANDING RECORD, never an older one, and never a different one because the
    newest refused. It passes the stack to `undo`, so the ordering is enforced at the write and not
    merely by the order this function happens to pick in.

    ok=False WHEN THE PASS PUT NOTHING BACK, with the reason `undo` gave — which names `force=True` for
    a drifted moment and names the newer action for a blocked one. ok=True while restoring nothing was
    the old answer, and it made this function claim to step something back on every press forever;
    ok=False is also the only answer that lets a caller's
    `while depth(stack): ok, why = undo_last(...); if not ok: break` terminate. The refusal is reported
    against the record that refused; the loop does not walk past it to an older one, because that is
    what discarded the reviewer's decisions (see the regression note in `undoable`)."""
    pending = undoable(stack)
    if not pending:
        dropped = int(stack.get("dropped") or 0)
        if dropped:
            return False, ("nothing left to undo — %d older action(s) fell off the end of a %d-deep "
                           "stack" % (dropped, int(stack.get("limit") or UNDO_DEPTH)))
        return False, "nothing to undo"
    record = pending[0]
    # `restored` is the record's own running total, so comparing it across the call is how this knows
    # whether the press moved anything without re-deriving the count from the sentence.
    before = int(record.get("restored") or 0)
    ok, why = undo(sm, record, force=force, stack=stack)
    if ok and int(record.get("restored") or 0) == before:
        return False, why
    return ok, why
