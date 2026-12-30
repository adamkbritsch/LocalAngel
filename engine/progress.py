"""Each film's live pipeline record: which step it is on, how far along, why it is waiting, what broke.

User-dictated 2026-10-06: "I want to see what's happening". Until this module the only live signal
was a 25-line event log and the film's coarse state; every stage of a scan printed its progress to a
log nobody sees, and a film waiting on a Plex stream or a dead NAS looked exactly like a film that
had stalled. This is the record the app draws its timeline from.

Two halves:
  - PURE functions over a pipeline dict (`new`, `begin`, `tick`, `finish`, `fail`, `wait`, ...), so
    the shape is tested without a supervisor or a clock;
  - an ACTIVE handle (`activate` / `step` / `progress` / `done` / `waiting` / `failed`) that the
    supervisor points at the film it is working on, so pass1, pass2, the downloader and the stream
    gate can report without a new argument threaded through every signature. One supervisor works
    one film at a time, so one active pipeline is the whole truth.
"""

import re
import threading
import time

import eta

# (key, title, pass). The order is the order a film goes through them.
STEPS = (
    # FIRST, and a person's (user-dictated 2026-12-27: "the deciding happens before everything,
    # then all the processing happens until it spits out the final file"). Like Review it is not
    # reported by the engine but read off the film's record (decide_step).
    ("decide", "Decide what to filter", 0),
    ("download", "Download", 1),
    # THE ORDER CHANGED 2026-12-27 (Adam: "reject it if it can't match to the vidangel version",
    # and "I don't think we need to do as much processing ... now that we have the map vidangel
    # has"). Sound first: the transcript is what proves a file is the cut VidAngel's timestamps
    # were made for, and it costs a minute of audio instead of a forty-minute picture decode. So
    # a wrong version fails HERE, at the fourth step, and a right one tells every picture step
    # after it where to look.
    ("transcribe", "Transcribe", 1),
    ("subtitles", "Subtitles and word check", 1),
    # What Trust goes by (reading.py), before anything is decided. It begins inside the version check, once the list
    # is known to be this file's, and ends before it: so it stands in front, and neither closes the other (begin).
    ("read", "Read the scenes", 1),
    ("vidangel", "Version check", 1),
    ("extract", "Extract frames", 1),
    ("structure", "Shots and framing", 1),
    ("detect", "Detect nudity", 1),
    ("checks", "Gore and audio checks", 1),
    # Not "Review previews": there has been no review since 2026-12-27, and what the step does
    # is settle every moment by the filters ("decided before the scan: 481 muted, ...").
    ("previews", "Apply the filters", 1),
    ("review", "Review", 0),
    ("fetch", "Fetch for render", 2),
    ("render", "Render", 2),
    ("qc", "Quality check", 2),
    ("upload", "Upload", 2),
)
KEYS = tuple(k for k, _t, _p in STEPS)
STATUSES = ("pending", "running", "done", "failed", "skipped")


# The longest line a step keeps. It was 200 and cut wherever that fell: live-caught 2026-12-28,
# Pulp Fiction's VidAngel step read "...muted where only the sound is marked; 57 marked word("
# and the number that mattered (how many words nobody heard) was the part that went. The app
# draws one line and gives the whole of it on hover, so the cap is only against a runaway.
# 720 since the Quality check step keeps its verdict (pass2.run): Pulp Fiction's is 427
# characters, and at 360 it lost the last gate, the one that listens to the mutes.
DETAIL_MAX = 720


def brief(text, limit=DETAIL_MAX):
    """PURE. `text` in at most `limit` characters, cut between words and marked with an
    ellipsis when it had to be cut."""
    text = str(text)
    if len(text) <= limit:
        return text
    cut = text[:limit - 1]
    space = cut.rfind(" ")
    if space >= limit // 2:
        cut = cut[:space]
    return cut.rstrip(" ,;:(") + "\u2026"


def new():
    """PURE. A pipeline with every step pending."""
    return {"steps": [{"key": k, "title": t, "pass": p, "status": "pending"} for k, t, p in STEPS],
            "waiting": None, "error": None, "updated": None}


def migrate(p):
    """Mutates. A record saved before a step existed gains it, pending, in its place — otherwise a new
    step (Subtitles and word check, 2026-10-07) is silently invisible for every film already on disk:
    _step raises KeyError and the active handle swallows it."""
    have = {s["key"]: s for s in p.get("steps") or []}
    if all(k in have for k in KEYS):
        # Same steps, older ORDER (a record saved before 2026-12-27): put them in today's order
        # and take today's titles, or the list would show the picture steps above the version
        # check that now runs before them.
        order = [s["key"] for s in p["steps"] if s["key"] in KEYS]
        if order != list(KEYS):
            extra = [s for s in p["steps"] if s["key"] not in KEYS]
            p["steps"] = [have[k] for k in KEYS] + extra
        for k, t, _ps in STEPS:
            have[k]["title"] = t
        return p
    steps = []
    for n, (k, t, ps) in enumerate(STEPS):
        if k in have:
            steps.append(have[k])
            continue
        # A step that did not exist when this film's pass ran is SKIPPED, not pending, once a later step
        # of that pass has started — otherwise it sits "still to come" forever between done steps
        # (review 2026-10-07).
        later = [have[k2] for k2, _t2, ps2 in STEPS[n + 1:] if ps2 == ps and k2 in have]
        started = any(x.get("status") not in (None, "pending") for x in later)
        steps.append({"key": k, "title": t, "pass": ps, "status": "skipped",
                      "detail": "not part of this scan"} if started else
                     {"key": k, "title": t, "pass": ps, "status": "pending"})
    p["steps"] = steps + [s for s in p.get("steps") or [] if s["key"] not in KEYS]
    return p


def _step(p, key):
    for s in p["steps"]:
        if s["key"] == key:
            return s
    raise KeyError(key)


def reset_pass(p, which):
    """PURE-ish. Every step of pass `which`, and of the pass after it, back to pending — a retry
    or a re-render starts clean.

    A NEW SCAN MAKES THE LAST RENDER'S RECORD STALE TOO (live-caught 2026-12-27). Only the
    pass being started was reset, so a film refused at its quality check and started again
    showed "Scanning Drive (2011). Failed at quality check: ..." for the whole of the new scan,
    with Render ticked done beside it: last run's verdict on this run's page. What the person
    decided (pass 0) is never part of a run and is left alone."""
    migrate(p)
    for s in p["steps"]:
        if s["pass"] >= which:
            for k in list(s):
                if k not in ("key", "title", "pass"):
                    del s[k]
            s["status"] = "pending"
    p["waiting"] = None
    if p.get("error") and _step(p, p["error"]["step"])["pass"] >= which:
        p["error"] = None
    return p


def begin(p, key, now, total=None, unit=None):
    """Mutates. `key` is running; any EARLIER step of the same pass still running is done (a stage
    that never said it finished has, by definition, when the next one starts)."""
    target = _step(p, key)
    for s in p["steps"]:
        if s is target:
            break
        if s["pass"] == target["pass"] and s["status"] == "running":
            _close(s, now)
    target.update({"status": "running", "started": now, "done": 0})
    for k in ("finished", "seconds", "eta_seconds", "detail", "reused", "eta_bank"):
        target.pop(k, None)
    if total is not None:
        target["total"] = total
    if unit:
        target["unit"] = unit
    p["waiting"] = None
    p["updated"] = now
    return p


def tick(p, key, done, total, now, unit=None, work=None):
    """Mutates. Progress inside `key` (begun if it was not), with a remaining-time estimate from
    the step's own rate bank (eta.py, Visionary's model, ported 2026-12-26). Until the bank has
    two minutes of moving evidence the naive `elapsed * left / done` stands in, so every step
    shows an ETA from its first report and the model takes over when it means something.
    `work` is (made, seconds, left) from a step whose pieces are not alike: that decides alone."""
    s = _step(p, key)
    if s["status"] != "running":
        begin(p, key, now)
    s["done"], s["total"] = int(done), int(total) if total else None
    if unit:
        s["unit"] = unit
    bank = s.get("eta_bank")
    if bank is None:
        bank = eta.new_bank()
        s["eta_bank"] = bank
    eta.feed(bank, done, float(now))
    started = s["started"] if s.get("started") is not None else now
    if work is not None:
        left = eta.from_work(*work)
    else:
        left = eta.eta_seconds(bank, done, total)
        if left is None:
            left = eta.early(bank, done, total, now, started)
    if total and done >= total:
        # THE COUNT IS COMPLETE: nothing of it is left to time (live-caught 2026-12-28, Drive's
        # row said "about 20s left" for three and a half minutes after its last segment). The
        # step may still be running; what it is doing then is its note's to say.
        s.pop("eta_seconds", None)
    elif left is not None:
        s["eta_seconds"] = round(left, 1)
    elif work is not None:
        s.pop("eta_seconds", None)
    p["waiting"] = None
    p["updated"] = now
    return p


def _close(s, now, detail=None):
    s["status"] = "done"
    s["finished"] = now
    started = s["started"] if s.get("started") is not None else now
    s["seconds"] = round(float(now) - float(started), 1)
    s.pop("eta_seconds", None)
    # A running step's note (annotate: "slowed to 25 MB/s for a Plex stream") is present tense and
    # ends with the step; only a detail given at finish survives it.
    if detail:
        s["detail"] = brief(detail)
    else:
        s.pop("detail", None)


def finish(p, key, now, detail=None):
    """Mutates. `key` is done, with how long it took."""
    s = _step(p, key)
    if s["status"] != "running" and s.get("started") is None:
        s["started"] = now
    _close(s, now, detail)
    p["updated"] = now
    return p


def mark_reused(p, key, now, detail=None):
    """Mutates. `key` did not run because a finished output from an earlier run was reused (resume.py).
    Its own mark, not a duration: a step "done in 0.7 s" read as a step that broke (Adam, 2026-10-07:
    "why was the nudity check zero seconds, that seems like a bug")."""
    finish(p, key, now, detail)
    s = _step(p, key)
    s["reused"] = True
    s.pop("seconds", None)
    return p


def skip(p, key, now, detail=None):
    """Mutates. A step that does not apply to this film (no audio track, no trained probe)."""
    s = _step(p, key)
    s.update({"status": "skipped", "finished": now})
    if detail:
        s["detail"] = brief(detail)
    p["updated"] = now
    return p


def fail(p, key, error, now):
    """Mutates. `key` failed; the engine's own words are kept on the film, not lost in a log."""
    s = _step(p, key)
    s["status"] = "failed"
    s["finished"] = now
    s["detail"] = str(error or "failed")[:400]
    p["error"] = {"step": key, "message": str(error or "failed")[:400], "at": now}
    p["waiting"] = None
    p["updated"] = now
    return p


def wait(p, reason, now):
    """Mutates. Why nothing is moving, and since when (kept while the reason stays the same)."""
    cur = p.get("waiting") or {}
    since = cur.get("since") if cur.get("reason") == reason else now
    p["waiting"] = {"reason": brief(reason), "since": since}
    p["updated"] = now
    return p


def annotate(p, text, now):
    """Mutates. A note on the RUNNING step (e.g. "slowed while someone is watching Plex"); None
    clears it. No running step, nothing to note."""
    s = running(p)
    if s is None:
        return p
    if text:
        s["detail"] = brief(text)
    else:
        s.pop("detail", None)
    p["updated"] = now
    return p


def running(p):
    """PURE. The step currently running, or None."""
    for s in p.get("steps") or []:
        if s.get("status") == "running":
            return s
    return None


def decide_step(plan, decide=None, started=False, scanned=False):
    """PURE. The Decide step, read off the film's queue record: `plan` is the stored choices (or
    None), `decide` what the queue knows about whether there is anything to choose from
    ("checking" | "needed" | "none" | None), `started` whether the film's processing has begun,
    `scanned` whether it already has a scan behind it (its map is past the queue)."""
    if isinstance(plan, dict):
        n = len(plan.get("groups") or {}) + len(plan.get("tags") or {})
        return {"status": "done",
                "detail": ("%d choice%s made" % (n, "" if n == 1 else "s")) if n
                else "every default kept"}
    if decide == "checking":
        return {"status": "running", "detail": "looking this title up"}
    if decide == "needed" and not scanned:
        # Whatever the rest of the record says. The rule that HOLDS the film (worklist.
        # needs_decision, for a film not yet scanned) looks only at these facts, and a step that
        # said anything else would contradict the reason nothing is happening (live-caught
        # 2026-12-27: a film added again after an old run read "stops for review" while it sat
        # waiting for choices).
        return {"status": "running", "detail": "waiting for you: set the filters and press Activate"}
    if decide == "needed":
        # Scanned before anything was chosen: it is in review, and nothing holds it. The list is
        # still there to choose from, which decides every card at once.
        return {"status": "skipped",
                "detail": "not used: this film stops for review (the choices can still be made)"}
    if decide == "none":
        return {"status": "skipped",
                "detail": "there are no filters for this title, so there is nothing to filter it with"}
    return {"status": "skipped" if started else "pending",
            "detail": "nothing was decided up front: this film stops for review" if started else None}


def review_step(sm, transcript_pending=False):
    """PURE. The Review step, computed from the film's map rather than reported: it is a person's
    (or an AI's) work, done between passes, and the map is where its progress lives."""
    import segmap
    if not sm:
        return {"status": "pending"}
    state = sm.get("state") or ""
    if state in ("ready_for_pass_2", "pass2_queued", "pass2_running", "awaiting_mask_qc", "done"):
        res = sm.get("plan_result")
        if isinstance(res, dict) and "unused" not in res and not res.get("left"):
            # Nobody reviewed this film and nobody had to: say so, instead of a "done" that
            # reads as if a person had gone through it.
            return {"status": "skipped", "detail": "not needed: decided before the scan"}
        return {"status": "done"}
    if state != "awaiting_review":
        return {"status": "pending"}
    counts = segmap.counts_by_bucket(sm)
    total = sum(v.get("total", 0) for b, v in counts.items() if b in ("high_confidence", "review"))
    done = sum(v.get("decided", 0) for b, v in counts.items() if b in ("high_confidence", "review"))
    bits = []
    if total - done:
        bits.append("%d to decide" % (total - done))
    if transcript_pending:
        bits.append("transcript not read")
    return {"status": "running", "done": done, "total": total,
            "detail": ", ".join(bits) or "ready to send to render"}


# A step with nothing to do for this film says so in these words (pass1's reasons), and is
# marked for the app, which does not draw it: hide what is inert (universal, user-dictated).
# Looked at 2026-12-28 on both finished films: "Detect nudity" and "Gore and audio checks"
# stood as two rows of "not needed: ..." in the middle of the real work, on every film there
# will ever be (a film VidAngel does not carry is not processed at all). A step that COULD
# NOT run ("no English subtitles to read", "transcription failed: ...") is news and stays.
NOT_NEEDED = "not needed"


def moot(step):
    """PURE. True for a step that was skipped because this film has no use for it."""
    step = step or {}
    return (step.get("status") == "skipped"
            and str(step.get("detail") or "").startswith(NOT_NEEDED))


def view(p, sm=None, transcript_pending=False, plan=None, decide=None):
    """PURE. The record as the app draws it: the stored steps with the Decide step filled in from
    the queue record and the Review step from the map."""
    out = {"steps": [dict(s) for s in migrate(dict(p, steps=list((p or {}).get("steps") or [])) if p else new())["steps"]],
           "waiting": (p or {}).get("waiting"), "error": (p or {}).get("error"),
           "updated": (p or {}).get("updated")}
    for s in out["steps"]:
        # The rate bank is engine-side working state (eta.py): the app draws the ETA it produced,
        # not the samples it was produced from, so it never crosses into the app's record.
        s.pop("eta_bank", None)
        if s["key"] == "review":
            s.update(review_step(sm, transcript_pending))
    started = bool(sm) or any(s.get("status") != "pending" for s in out["steps"]
                              if s["key"] not in ("decide", "review"))
    if plan is None and isinstance((sm or {}).get("plan"), dict):
        plan = sm["plan"]
    for s in out["steps"]:
        if s["key"] == "decide":
            # "Scanned" is read from the MAP, never from the stored steps: those may be an
            # earlier run's, and the map is what the runner itself goes by.
            scanned = ((sm or {}).get("state") or "unscanned") not in ("unscanned", "pass1_queued")
            got = decide_step(plan, decide, started, scanned)
            s.update({k: v for k, v in got.items() if v is not None})
    for s in out["steps"]:
        if moot(s):
            s["moot"] = True
    return out


_OF = re.compile(r"\s*\((\d[\d,]* of \d[\d,]*|\d+%)\)$")


def how_far(p):
    """PURE. summary in two: (what is being done, how far it is). How far is the part that moves, None
    where nothing is counted: the page shows it whole where the rest has to be cut."""
    s = running(p)
    if p.get("error") or p.get("waiting") or not s:
        return summary(p), None
    detail, count = str(s.get("detail") or ""), None
    if s.get("total"):
        count = "%d%%" % int(100 * s.get("done", 0) / float(s["total"]))
    elif _OF.search(detail):
        count = _OF.search(detail).group(1)
        detail = _OF.sub("", detail)
    return "%s, %s" % (s["title"], detail) if detail else s["title"], count


def summary(p):
    """PURE. One line for a sidebar row: what it is doing, why it is waiting, or what broke."""
    if p.get("error"):
        return "failed at %s: %s" % (_step(p, p["error"]["step"])["title"].lower(), p["error"]["message"])
    if p.get("waiting"):
        return "waiting: %s" % p["waiting"]["reason"]
    s = running(p)
    if s:
        head = s["title"]
        if s.get("total"):
            head = "%s %d%%" % (s["title"], int(100 * s.get("done", 0) / float(s["total"])))
        # A note on the running step (the Plex throttle slowing a transfer) belongs in the one line
        # too: otherwise a throttled download just looks slow.
        return "%s, %s" % (head, s["detail"]) if s.get("detail") else head
    return ""


# ---- the active film -----------------------------------------------------------------------------

_LOCK = threading.Lock()
_ACTIVE = {"film": None, "p": None, "on_change": None}


def activate(film, p, on_change=None):
    """The supervisor points reporting at `film`'s pipeline for the length of one unit of work."""
    with _LOCK:
        _ACTIVE.update({"film": film, "p": p, "on_change": on_change})


def deactivate():
    with _LOCK:
        _ACTIVE.update({"film": None, "p": None, "on_change": None})


def _apply(fn, *args, **kw):
    with _LOCK:
        p, cb = _ACTIVE["p"], _ACTIVE["on_change"]
        if p is None:
            return
        try:
            fn(p, *args, now=time.time(), **kw)
        except KeyError:
            return
    if cb:
        cb(p)


def step(key, total=None, unit=None):
    _apply(begin, key, total=total, unit=unit)


def progress(key, done, total, unit=None, work=None):
    _apply(tick, key, done, total, unit=unit, work=work)


def progress_running(done, total, unit=None):
    """Progress for whichever step is running — the downloader serves both Download (pass 1) and
    Fetch for render (pass 2) and does not know which."""
    with _LOCK:
        p = _ACTIVE["p"]
        s = running(p) if p else None
    if s:
        progress(s["key"], done, total, unit=unit)


def done(key, detail=None):
    _apply(finish, key, detail=detail)


def reused(key, detail=None):
    # `key` must be forwarded positionally (live-caught 2026-12-26: the relaunch resumed Saw's
    # extract from the orphaned run's frames, called this, and died with "missing 1 required
    # positional argument: 'key'" — latent since 65dbf40 because nothing called it until then).
    _apply(mark_reused, key, detail=detail)


def skipped(key, detail=None):
    _apply(skip, key, detail=detail)


def failed(key, error):
    _apply(fail, key, error)


def waiting(reason):
    _apply(wait, reason)


def _unwait(p, reason, now):
    """Mutates. Clear the waiting line, but only if it is still `reason` — a watcher thread that
    ends ITS wait must not wipe "waiting for a Plex stream" set by the pass itself."""
    if (p.get("waiting") or {}).get("reason") == brief(reason):
        p["waiting"] = None
        p["updated"] = now
    return p


def stop_waiting(reason):
    _apply(_unwait, reason)


def note(text):
    _apply(annotate, text)


class TransferReport(object):
    """What a running NAS transfer step says beside its bar: speed, route, and any cap on it —
    "148 MB/s · Ethernet · Living Room 5G LAN · 2.5 GbE · slowed to 25 MB/s for a Plex stream".

    User-dictated 2026-10-07 (the download is "by far the longest step"): Visionary's panel shows the
    rate and the link, and a bar alone cannot tell a slow NAS from a capped transfer from Wi-Fi.
    SPEED IS THE LAST ~10 SECONDS, starting from this step's first report, so bytes resumed from an
    earlier attempt never count as speed (Visionary's rule) and a pause shows as a pause. `link` is a
    zero-I/O callable (transfer.link_now) — this runs on every block. Clock injectable for tests."""

    WINDOW = 10.0
    SHOW_EVERY = 2.0

    def __init__(self, key=None, link=None, clock=None):
        import time as _t
        self.key, self.link, self.clock = key, link, clock or _t.monotonic
        self.samples, self.throttle, self.shown, self.rate = [], None, None, None

    def bytes(self, done, total):
        if self.key:
            progress(self.key, done, total, "bytes")
        else:
            progress_running(done, total, "bytes")
        now = self.clock()
        self.samples.append((now, done))
        while len(self.samples) > 2 and now - self.samples[1][0] >= self.WINDOW:
            self.samples.pop(0)
        t0, d0 = self.samples[0]
        if now - t0 >= 3.0:
            self.rate = max(0.0, (done - d0) / (now - t0))
        if self.shown is None or now - self.shown >= self.SHOW_EVERY:
            self.show()

    def throttled(self, capped, why):
        import streamgate
        self.throttle = streamgate.throttle_note(capped, why)
        self.show()

    def text(self):
        """PURE given its state. The line itself."""
        bits = []
        if self.rate is not None:
            bits.append("%.0f MB/s" % (self.rate / 1e6))
        try:
            import naslink
            route = naslink.describe(self.link() if self.link else None)
        except Exception:  # noqa: BLE001
            route = ""
        if route:
            bits.append(route)
        if self.throttle:
            bits.append(self.throttle)
        return " · ".join(bits) or None

    def show(self):
        self.shown = self.clock()
        note(self.text())
