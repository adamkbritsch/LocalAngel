"""The adjudication seam: an MCP server, so something other than Adam can work the review queue.

WHAT THIS IS FOR, in his words: he wants an AI to decide these so he does not have to view explicit
material. That is the whole feature. Everything below follows from taking it literally.

READS COME OFF DISK, WRITES GO THROUGH THE ENGINE, and that split is the one architectural decision
here worth arguing about. dashboard/server.py is the only thing that writes a decision, and it
serialises its read-modify-write cycles on a lock held IN THAT PROCESS. A second process importing
apply_decision would hold a different lock over the same files, so two writers would race on a
read-modify-write and lose whichever update landed first — while Adam reviews in the app, which is
exactly when an adjudicator is running. So decisions are POSTed to 127.0.0.1:8766/api/decision, the
same route the app uses, and there is still one writer.

Reads are the other way round: segment maps and review JPEGs are published atomically and never
mutated in place, so reading them directly is safe, and it avoids the one side effect the HTTP read
path has — /api/state reports the SELECTED film, and selecting is global, so an adjudicator planning
its work would yank the film out from under whoever is looking at the app. Reading also keeps working
while the engine is down: listing and evidence answer, only recording fails, and it fails saying so.

THE CROP, NOT THE FRAME, IS WHAT GOES OUT. A moment's representative asset is a whole frame with the
detection outlined in red; the thing being judged is the box inside it. Cropping to the box plus
generous context (assets.crop_window, margin 0.9 of the larger side — the same number verify.py uses
for contact sheets, for the same measured reason: swim shorts and their absence differ mostly OUTSIDE
the box) is better on both counts that matter. It is more useful, because at 640 px wide a body part
in a whole frame is a few dozen pixels and that is precisely the regime where this detector's own
recall collapses; and it exposes less, because a crop of one region is not a frame of a film. The
whole frame is still available by asking for it — context="frame" — and a failed crop returns NO
image and says how to ask, rather than quietly widening what it sends.

THERE IS NO TOOL THAT SUBMITS A FILM FOR RENDER, deliberately. An adjudicator can decide every moment
and report that nothing is left; pressing Submit stays a human action, because Submit is the step that
turns a pile of judgements into a file the family watches.

AND "I CANNOT TELL" IS A FIRST-CLASS ANSWER. record_decision takes `unsure` beside the real decisions,
and it writes no decision at all: the moment stays pending, so ready_for_pass2 keeps refusing to let
the film render until somebody who can tell looks at it. A forced binary produces confident wrong
answers, and the confident wrong answer in this pipeline is the one that ships.
"""

import argparse
import base64
import json
import os
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

import assets
import calibration
import mcp_stdio
import nudity_labels
import segmap
import timing
import versions
import vidalign

STATE_DIR = os.path.expanduser("~/.expurgate")
MAPS_DIR = os.path.join(STATE_DIR, "maps")
DEFAULT_ENGINE = "http://127.0.0.1:%d" % versions.DISCRETION_PORT
LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")

SERVER_INFO = {"name": "discretion-adjudicate", "version": "1"}

# How many moments one get_evidence call will fetch. A film can carry hundreds of pending moments —
# one measured episode produced 318 on a single label — so a one-at-a-time read is a round trip per
# card and a planning tool that nobody uses. Eight is a compromise with a reason: every moment in a
# batch carries an image, and a batch big enough to fill a context window with pictures is a batch
# whose last verdicts are made on evidence the model can no longer see.
MAX_BATCH = 8

# WRITES ARE ONE AT A TIME AND THERE IS NO BATCH WRITE, which is not an oversight. A decision is the
# only thing here that changes what ships, each one carries its own stated reason, and a batch would
# either share one reason across moments that differ or invite a loop that decides faster than it
# looks. The read path is where the cost is anyway.

# What each of the detector's 18 labels actually means, for whoever is judging. It lives beside the
# tool rather than only in the prompt document because a model reading a moment should not have to
# have been given the right prompt to know that FEMALE_BREAST_COVERED means a clothed chest and is not
# a finding at PG. nudity_labels.ORDER remains the authority on the NAMES; test_adjudicate asserts
# this table covers exactly those 18, so the two cannot drift.
LABEL_MEANING = {
    "FEMALE_BREAST_EXPOSED": "a bare female breast — nipple or areola visible",
    "FEMALE_BREAST_COVERED": "a clothed female chest, including bikini tops and lingerie",
    "FEMALE_GENITALIA_EXPOSED": "bare female genitalia",
    "FEMALE_GENITALIA_COVERED": "a clothed female crotch, including underwear and swimwear",
    "MALE_GENITALIA_EXPOSED": "bare male genitalia",
    "MALE_BREAST_EXPOSED": "a bare male chest — never masked at any tier (user-dictated)",
    "BUTTOCKS_EXPOSED": "a bare buttock",
    "BUTTOCKS_COVERED": "a clothed buttock, including tight clothing and swimwear",
    "ANUS_EXPOSED": "a visible anus",
    "ANUS_COVERED": "the same region clothed",
    "BELLY_EXPOSED": "a bare midriff",
    "BELLY_COVERED": "a clothed midriff — anatomical, locates a person, never a finding",
    "FEET_EXPOSED": "bare feet",
    "FEET_COVERED": "shod feet — anatomical, never a finding",
    "ARMPITS_EXPOSED": "a bare armpit",
    "ARMPITS_COVERED": "a clothed armpit",
    "FACE_FEMALE": "a face read as female — anatomical, locates a person, never a finding",
    "FACE_MALE": "a face read as male — anatomical, locates a person, never a finding",
}


# ---- reading, all pure or read-only ------------------------------------------------------------

def timecode(frame, rate):
    """PURE. A source frame as HH:MM:SS.mmm, or None when the rate is unusable.

    Derived from the map's exact RATIONAL rate, never from a float: 24000/1001 and 23.976 disagree by
    a whole second about forty minutes in, and forty minutes in is exactly where somebody scrubbing to
    check a moment by hand is looking."""
    secs = timing.frames_to_seconds(int(frame), rate)
    if secs is None:
        return None
    whole = int(secs)
    ms = int(round((secs - whole) * 1000))
    if ms == 1000:
        whole, ms = whole + 1, 0
    return "%02d:%02d:%02d.%03d" % (whole // 3600, (whole // 60) % 60, whole % 60, ms)


def load_calibration(state_dir=None):
    """(cal, why). The calibration the detector obeyed, so a verdict can be read in its context."""
    return calibration.load(calibration.calibration_path(state_dir or STATE_DIR))


def film_maps(maps_dir=None):
    """[(fingerprint, segmap)] for every map on disk. Read-only; a map that will not parse is skipped.

    Skipped rather than raised on: one corrupt map must not make the whole queue unlistable, and the
    corruption is visible the moment anything asks for that film by name."""
    out = []
    d = maps_dir or MAPS_DIR
    try:
        names = sorted(n for n in os.listdir(d) if n.endswith(".json"))
    except OSError:
        return out
    for n in names:
        sm, _why = segmap.load(os.path.join(d, n))
        if sm and sm.get("fingerprint"):
            out.append((sm["fingerprint"], sm))
    return out


def load_film(fingerprint, maps_dir=None):
    """(sm, why). One film by fingerprint."""
    if not fingerprint:
        return None, "no fingerprint given"
    sm, why = segmap.load(segmap.map_path(maps_dir or MAPS_DIR, fingerprint))
    if not sm:
        return None, why
    return sm, "ok"


def gating(m, tier):
    """PURE. Would this moment block the render if left undecided?

    The same two clauses as segmap.ready_for_pass2, on purpose: an adjudicator that worked a different
    set from the gate would report a film finished while the gate still refused it."""
    threshold = nudity_labels.TIER_THRESHOLD.get(tier, nudity_labels.TIER_THRESHOLD["PG"])
    severe = int(m.get("severity") or 0) >= threshold and m.get("category") != "language"
    return bool(m.get("bucket") in ("high_confidence", "review") or severe)


def film_row(sm, cal=None):
    """PURE. One film as the planning tool sees it: what is left, not what was found."""
    moments = sm.get("moments") or []
    tier = sm.get("tier") or "PG"
    pending = [m for m in moments if (m.get("decision") or "pending") == "pending"
               and gating(m, tier)]
    unsure = [m for m in moments if (m.get("adjudication") or {}).get("verdict") == "unsure"
              and (m.get("decision") or "pending") == "pending"]
    ready, reason = segmap.ready_for_pass2(sm)
    return {
        "fingerprint": sm.get("fingerprint"),
        "title": sm.get("source_name"),
        "tier": tier,
        "state": sm.get("state"),
        "moments": len(moments),
        "pending_gating": len(pending),
        "unsure": len(unsure),
        "decided_by_ai": sum(1 for m in moments if m.get("decision_source") == "ai"
                             and (m.get("decision") or "pending") != "pending"),
        "ready_for_render": bool(ready),
        "blocking": "" if ready else reason,
        "calibration_mode": calibration.mode_of(cal) if cal else "none — built-in floors",
    }


def co_located(sm, moment):
    """PURE. [{id, label, decision}] for the OTHER moments overlapping this one's frames.

    "What else fired in the same frame" changes a verdict more often than any other field here. Two
    moments on the same subject mean the detector saw a person from two angles and the region is real;
    a FACE_MALE beside a FEMALE_BREAST_EXPOSED on the same box is the pair that made the merge rule
    exist. It is also how an adjudicator avoids answering the same subject three different ways."""
    a, b = int(moment.get("start_frame") or 0), int(moment.get("end_frame") or 0)
    out = []
    for m in sm.get("moments") or []:
        if m.get("id") == moment.get("id"):
            continue
        if int(m.get("end_frame") or 0) <= a or int(m.get("start_frame") or 0) >= b:
            continue
        out.append({"id": m.get("id"), "category": m.get("category"), "label": m.get("label"),
                    "confidence": m.get("confidence"), "decision": m.get("decision") or "pending"})
    return out


def moment_row(sm, m, cal=None):
    """PURE. One moment as a planning row — everything but the pixels.

    Deliberately the whole context and not a summary. A verdict from a label and a thumbnail is a
    guess: whether the tier even masks this label, whether the span was extended to its shot (so most
    of its frames are ones the detector never fired on), what the calibration says about the label,
    and whether a trained veto already thinks it looks clothed all change the answer."""
    rate = (sm.get("media") or {}).get("rate")
    tier = sm.get("tier") or "PG"
    label = m.get("label")
    entry = calibration.entry(cal, label) or {}
    row = {
        "id": m.get("id"),
        "category": m.get("category"),
        "label": label,
        "means": LABEL_MEANING.get(label, "not a detector label — a category or a hand-added region"),
        "confidence": m.get("confidence"),
        "severity": m.get("severity"),
        "bucket": m.get("bucket"),
        "decision": m.get("decision") or "pending",
        "decision_source": m.get("decision_source"),
        "suggested_decision": m.get("suggested_decision"),
        "gating": gating(m, tier),
        "shot_id": m.get("shot_id"),
        "start_frame": m.get("start_frame"),
        "end_frame": m.get("end_frame"),
        "start_timecode": timecode(m.get("start_frame") or 0, rate),
        "end_timecode": timecode(m.get("end_frame") or 0, rate),
        "duration_s": timing.frames_to_seconds(int(m.get("end_frame") or 0)
                                               - int(m.get("start_frame") or 0), rate),
        "shot_extended": bool(m.get("shot_extended")),
        "also_fired": list(m.get("also") or []),
        "detected_frames": len(m.get("observations") or []),
        "tier": tier,
        "tier_masks_this_label": bool(label and nudity_labels.masked_at(label, tier, cal)),
        "calibration": {"verdict": entry.get("verdict"), "floor": entry.get("floor"),
                        "why": entry.get("why")} if entry else None,
        "manual": bool(m.get("manual")),
        "text": m.get("text"),
        # HEARD, READ, OR BOTH (subtitle cross-check, 2026-10-07): ["asr"] heard only, ["asr",
        # "subtitle"] heard and read in the subtitles, ["subtitle"] read but never heard — placed by the
        # cue (`subtitle.how`, `subtitle.refined` when re-heard) and worth listening to before muting.
        "sources": list(m.get("sources") or []),
        "subtitle": m.get("subtitle"),
        "veto": m.get("veto"),
        "adjudication": m.get("adjudication"),
        "allowed_decisions": [d for d in segmap.DECISIONS
                              if segmap.decision_fits(m.get("category"), d)],
    }
    return row


def evidence_row(sm, m, cal=None):
    """PURE. moment_row plus the things only needed once a picture is being looked at."""
    row = moment_row(sm, m, cal)
    media = sm.get("media") or {}
    row["film"] = {"fingerprint": sm.get("fingerprint"), "title": sm.get("source_name"),
                   "tier": sm.get("tier"), "state": sm.get("state")}
    row["boxes_active_area"] = m.get("coarse_boxes") or []
    row["in_same_frames"] = co_located(sm, m)
    win = assets.crop_window(m.get("coarse_boxes") or [], media.get("width") or 0,
                             media.get("height") or 0, media.get("active_area"))
    row["crop_window_frame_fractions"] = list(win) if win else None
    a = m.get("review_assets") or {}
    row["assets"] = {"representative": bool(a.get("representative")),
                     "filmstrip": len(a.get("filmstrip") or []),
                     "preview": bool(a.get("preview"))}
    return row


def select_moments(sm, only_pending=True, category=None, label=None, bucket=None, ids=None):
    """PURE. The moments a tool call is about, in film order.

    `only_pending` means pending AND gating: a moment the tier does not count is already answered by
    the profile, and handing it to an adjudicator would spend a verdict on work that was done."""
    tier = sm.get("tier") or "PG"
    out = []
    for m in sm.get("moments") or []:
        if ids is not None and m.get("id") not in ids:
            continue
        if only_pending and ((m.get("decision") or "pending") != "pending" or not gating(m, tier)):
            continue
        if category and m.get("category") != category:
            continue
        if label and m.get("label") != label:
            continue
        if bucket and m.get("bucket") != bucket:
            continue
        out.append(m)
    return sorted(out, key=lambda x: (int(x.get("start_frame") or 0), str(x.get("id"))))


# ---- the picture -------------------------------------------------------------------------------

def asset_bytes(path):
    """(bytes, why). Read one already-extracted review asset off disk."""
    if not path:
        return None, "no such asset"
    if not os.path.exists(path):
        return None, ("the asset is recorded but missing from disk (%s) — Pass 1 wrote the map on a "
                      "machine that still had the work directory" % path)
    try:
        with open(path, "rb") as fh:
            return fh.read(), "ok"
    except OSError as e:
        return None, "unreadable asset: %s" % e


def crop_bytes(sm, m, path, ffmpeg=None, run=None, tmpdir=None):
    """(bytes, why). The detection cropped out of one review JPEG, with context around it.

    THE CROP IS NOT CACHED. It is cut into a temporary file, read, and deleted inside this call, so no
    explicit crop accumulates on disk beside the frames that are already there. It costs one ffmpeg
    invocation on a 640 px JPEG, which is milliseconds.

    A FAILURE RETURNS NO IMAGE, and never the whole frame as a consolation. Falling back would send
    MORE than was asked for at the exact moment something is already wrong, and the caller cannot tell
    a crop from a frame by looking — it would just be judging a different picture than it thinks."""
    media = sm.get("media") or {}
    win = assets.crop_window(m.get("coarse_boxes") or [], media.get("width") or 0,
                             media.get("height") or 0, media.get("active_area"))
    if not win:
        return None, ("this moment has no box to crop (language moments have none) — ask for "
                      "context=\"frame\" if a picture is wanted at all")
    import tempfile
    runner = run or subprocess.run
    # THE DIRECTORY GOES TOO, not just the file. Live-caught 2026-09-24 by the test that asserts this
    # call leaves nothing behind: mkdtemp's directory survived every crop, so a 300-moment queue left
    # 300 empty directories in the system temp. Harmless individually and the kind of thing that is
    # never noticed and never cleaned up. An INJECTED tmpdir belongs to the caller and is left alone.
    mine = tmpdir is None
    d = tmpdir or tempfile.mkdtemp(prefix="discretion-crop-")
    out = os.path.join(d, "%s_crop.jpg" % (m.get("id") or "moment"))
    cmd = assets.build_crop_command(ffmpeg or versions.FFMPEG, path, out, win)
    try:
        r = runner(cmd, capture_output=True, timeout=60)
        rc = getattr(r, "returncode", 1)
    except (subprocess.SubprocessError, OSError) as e:
        rc, r = -1, None
        why_run = str(e)
    else:
        why_run = (getattr(r, "stderr", b"") or b"")[-300:].decode("utf-8", "replace")
    if rc != 0 or not os.path.exists(out) or os.path.getsize(out) == 0:
        _discard(d if mine else None, out)
        return None, ("the crop failed (%s) — ask for context=\"frame\" to see the whole review frame "
                      "instead" % (why_run or "ffmpeg returned %s" % rc))
    try:
        with open(out, "rb") as fh:
            data = fh.read()
    finally:
        _discard(d if mine else None, out)
    return data, "ok"


def _discard(tmpdir, path):
    """Remove one crop and, if this call made it, the directory it lived in. Never raises: the bytes
    are already read by the time this runs, and failing to tidy up must not fail the evidence."""
    import shutil
    try:
        if os.path.exists(path):
            os.unlink(path)
        if tmpdir:
            shutil.rmtree(tmpdir, ignore_errors=True)
    except OSError:
        pass


def picture(sm, m, context="crop", ffmpeg=None, run=None):
    """(content_block or None, why). One image for one moment, as MCP content."""
    a = m.get("review_assets") or {}
    path = a.get("representative")
    if not path:
        strip = a.get("filmstrip") or []
        path = strip[len(strip) // 2] if strip else None
    if not path:
        return None, ("no review frame exists for this moment — Pass 1's asset stage failed or has "
                      "not run, so there is nothing to look at and `unsure` is the honest answer")
    if context == "frame":
        data, why = asset_bytes(path)
    else:
        data, why = (None, "missing") if not os.path.exists(path) else \
            crop_bytes(sm, m, path, ffmpeg=ffmpeg, run=run)
        if data is None and not os.path.exists(path):
            data, why = asset_bytes(path)      # reports the real reason: the file is gone
    if data is None:
        return None, why
    return mcp_stdio.image(base64.b64encode(data).decode("ascii")), "ok"


# ---- the one write path -----------------------------------------------------------------------

def engine_url(base=None):
    """The engine this server writes through. LOOPBACK ONLY, and it raises on anything else.

    A remote engine would mean posting decisions about a person's film library across a network, and
    the engine trusts loopback unconditionally precisely because loopback is not a network. There is no
    flag to turn this off."""
    url = base or os.environ.get("DISCRETION_ENGINE") or DEFAULT_ENGINE
    parts = urllib.parse.urlsplit(url)
    # A URL WITH NO HOST IS REFUSED, not treated as loopback. "localhost:8766" parses as
    # scheme="localhost" with no host at all, and an empty host used to satisfy this check — so the
    # one line advertised as a guarantee accepted a typo and every write failed later with a message
    # about the engine not answering. Live-caught 2026-09-24.
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("%r is not a URL with a host — try http://127.0.0.1:%d"
                         % (url, versions.DISCRETION_PORT))
    if parts.hostname not in LOOPBACK_HOSTS:
        raise ValueError("the engine must be on loopback, not %r" % parts.hostname)
    return url.rstrip("/")


def post(path, body, base=None, timeout=10.0, opener=None):
    """(payload, why). POST JSON to the engine. Never raises for a refusal — it reports it.

    The engine's own refusals are the useful ones: it is the authority on whether a decision fits a
    moment's category, and its sentence explaining why is better than anything this side could
    reconstruct."""
    try:
        url = engine_url(base) + path
    except ValueError as e:
        return None, str(e)
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data,
                                headers={"Content-Type": "application/json"}, method="POST")
    send = opener or urllib.request.urlopen
    try:
        resp = send(req, timeout=timeout)
        raw = resp.read()
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read() or b"{}"), "http %s" % e.code
        except ValueError:
            return None, "http %s from the engine" % e.code
    except (urllib.error.URLError, OSError) as e:
        return None, ("the engine is not answering on %s (%s) — it owns every write, so nothing was "
                      "recorded. Start the app, or the engine with "
                      "`python3 engine/dashboard/server.py`." % (url, e))
    try:
        return json.loads(raw or b"{}"), "ok"
    except ValueError:
        return None, "the engine returned something that is not JSON"


DECISION_HELP = {
    "black_box": "cover the detected region with a tracked opaque rectangle; the rest of the shot "
                 "plays normally. The default for real nudity.",
    "blackout": "black the WHOLE frame for the moment's span. For a region that cannot be localised, "
                "or one so large a box would cover most of the frame anyway.",
    "skip": "cut the span out of the film entirely. The most destructive option; the story loses it.",
    "mute": "silence the audio across the span, per speaker where the mix allows. Language only.",
    "bleep": "replace the audio across the span with a tone. Language only.",
    "doesnt_count": "this is not a finding — leave the film untouched here. What a false positive "
                    "gets.",
    "unsure": "you cannot tell. NOT a decision: the moment stays pending, keeps blocking the render, "
              "and waits for a human. Always available and never wrong to use.",
}


def record(fingerprint, moment_id, decision, reason, confidence=None, maps_dir=None, base=None,
           opener=None):
    """(ok, why). One decision, through the engine. Checked against the moment's category first.

    Checked HERE as well as in the engine because the engine's refusal is an HTTP 400 and this side can
    say which decisions the category does accept — the same information, one round trip earlier, in a
    sentence a model can act on. The engine remains the authority; this never writes anything itself."""
    if not reason or not str(reason).strip():
        return False, ("a decision needs a stated reason — it is the only way Adam can audit a verdict "
                       "he did not make himself")
    sm, why = load_film(fingerprint, maps_dir)
    if not sm:
        return False, why
    target = None
    for m in sm.get("moments") or []:
        if m.get("id") == moment_id:
            target = m
            break
    if target is None:
        return False, "no moment %r in %s" % (moment_id, fingerprint)
    if decision != "unsure":
        if decision not in segmap.DECISIONS:
            return False, "unknown decision %r; try one of %s" % (decision,
                                                                  ", ".join(DECISION_HELP))
        if not segmap.decision_fits(target.get("category"), decision):
            return False, ("%r renders nothing for a %s moment, so it would read as reviewed and do "
                           "nothing. This moment accepts: %s"
                           % (decision, target.get("category"),
                              ", ".join(d for d in segmap.DECISIONS
                                        if segmap.decision_fits(target.get("category"), d))))
    payload, why = post("/api/decision", {"fingerprint": fingerprint, "moment": moment_id,
                                          "decision": decision, "source": "ai",
                                          "reason": str(reason)[:2000], "confidence": confidence},
                        base=base, opener=opener)
    if payload is None:
        return False, why
    return bool(payload.get("ok")), payload.get("reason") or why


# ---- the tools --------------------------------------------------------------------------------

def _films_tool(args, maps_dir=None, state_dir=None):
    cal, cal_why = load_calibration(state_dir)
    rows = [film_row(sm, cal) for _fp, sm in film_maps(maps_dir)]
    return [mcp_stdio.text({"calibration": cal_why, "films": rows,
                            "note": ("pending_gating is what blocks the render. A film with 0 pending "
                                     "and unsure > 0 is waiting for a human, not for you.")})]


def _pending_tool(args, maps_dir=None, state_dir=None):
    sm, why = load_film(args.get("fingerprint"), maps_dir)
    if not sm:
        return {"content": [mcp_stdio.text(why)], "isError": True}
    cal, _cal_why = load_calibration(state_dir)
    rows = select_moments(sm, only_pending=not bool(args.get("include_decided")),
                          category=args.get("category"), label=args.get("label"),
                          bucket=args.get("bucket"))
    limit = max(1, min(int(args.get("limit") or 40), 200))
    offset = max(0, int(args.get("offset") or 0))
    page = rows[offset:offset + limit]
    return [mcp_stdio.text({
        "film": film_row(sm, cal),
        "matched": len(rows), "offset": offset, "returned": len(page),
        "remaining_after_this_page": max(0, len(rows) - offset - len(page)),
        "moments": [moment_row(sm, m, cal) for m in page],
        "note": "no images here on purpose — plan from this, then fetch evidence for a batch",
    })]


def _evidence_tool(args, maps_dir=None, state_dir=None, run=None, ffmpeg=None):
    sm, why = load_film(args.get("fingerprint"), maps_dir)
    if not sm:
        return {"content": [mcp_stdio.text(why)], "isError": True}
    ids = args.get("moment_ids") or ([args["moment_id"]] if args.get("moment_id") else [])
    if not ids:
        return {"content": [mcp_stdio.text("name at least one moment_id")], "isError": True}
    if len(ids) > MAX_BATCH:
        return {"content": [mcp_stdio.text("at most %d moments per call; you asked for %d"
                                           % (MAX_BATCH, len(ids)))], "isError": True}
    cal, _why = load_calibration(state_dir)
    context = args.get("context") or "crop"
    if context not in ("crop", "frame"):
        return {"content": [mcp_stdio.text("context must be \"crop\" or \"frame\"")], "isError": True}
    index = {m.get("id"): m for m in sm.get("moments") or []}
    out = []
    for mid in ids:
        m = index.get(mid)
        if m is None:
            out.append(mcp_stdio.text({"id": mid, "error": "no such moment in this film"}))
            continue
        row = evidence_row(sm, m, cal)
        row["picture"] = context
        block, pic_why = picture(sm, m, context=context, run=run, ffmpeg=ffmpeg)
        row["picture_status"] = pic_why
        out.append(mcp_stdio.text(row))
        if block is not None:
            out.append(block)
        if args.get("include_filmstrip"):
            for path in (m.get("review_assets") or {}).get("filmstrip") or []:
                data, _w = asset_bytes(path)
                if data:
                    out.append(mcp_stdio.image(base64.b64encode(data).decode("ascii")))
    return out


def _decide_tool(args, maps_dir=None, base=None, opener=None):
    ok, why = record(args.get("fingerprint"), args.get("moment_id"), args.get("decision"),
                     args.get("reason"), confidence=args.get("confidence"),
                     maps_dir=maps_dir, base=base, opener=opener)
    return {"content": [mcp_stdio.text(why)], "isError": not ok}


def _status_tool(args, maps_dir=None, state_dir=None):
    sm, why = load_film(args.get("fingerprint"), maps_dir)
    if not sm:
        return {"content": [mcp_stdio.text(why)], "isError": True}
    cal, _why = load_calibration(state_dir)
    tier = sm.get("tier") or "PG"
    pending = select_moments(sm, only_pending=True)
    by_label, by_bucket = {}, {}
    for m in pending:
        by_label[m.get("label")] = by_label.get(m.get("label"), 0) + 1
        by_bucket[m.get("bucket")] = by_bucket.get(m.get("bucket"), 0) + 1
    unsure = [m.get("id") for m in sm.get("moments") or []
              if (m.get("adjudication") or {}).get("verdict") == "unsure"
              and (m.get("decision") or "pending") == "pending"]
    ready, reason = segmap.ready_for_pass2(sm)
    return [mcp_stdio.text({
        "film": film_row(sm, cal),
        "pending_by_label": by_label, "pending_by_bucket": by_bucket,
        # Truncated, and it SAYS it is truncated. film_row already carries the real total, but a list
        # that silently stops at 200 on a 318-moment film reads as a complete worklist.
        "pending_ids": [m.get("id") for m in pending][:200],
        "pending_ids_shown": min(200, len(pending)),
        "pending_ids_truncated": len(pending) > 200,
        "unsure_ids": unsure,
        "ready_for_render": bool(ready), "blocking": "" if ready else reason,
        "tier": tier,
        "note": ("submitting the film for render is a human action and there is no tool for it here. "
                 "When nothing is pending, say so and stop."),
    })]



# ---- the transcript: innuendo is a LINE, not a word ----------------------------------------------
#
# User-dictated 2026-10-06: an AI reviewer "should have the right information to be able to
# intelligently remove" innuendo. The lexicon flags words; a double meaning lives in a line and the
# lines around it. So the AI reads the dialogue in order, in pages, with each line's timecode, its
# word-index range, and what is already flagged or muted on it — then mutes a word range with a
# stated reason, through the engine, attributed to "ai".

TRANSCRIPT_PAGE = 150
TRANSCRIPT_PAGE_MAX = 400
# Lines this server has handed out, per film. "Read the whole transcript" is a gate on submitting a
# film, so an AI may only mark it read once every line has actually been served to it.
_SERVED = {}


def _transcript_tool(args, maps_dir=None):
    import transcript as tr
    sm, why = load_film(args.get("fingerprint"), maps_dir)
    if not sm:
        return {"content": [mcp_stdio.text(why)], "isError": True}
    words, wwhy = tr.load_words(tr.work_dir_for(sm))
    if words is None:
        return {"content": [mcp_stdio.text(wwhy)], "isError": True}
    start = max(0, int(args.get("start_line") or 0))
    count = max(1, min(int(args.get("count") or TRANSCRIPT_PAGE), TRANSCRIPT_PAGE_MAX))
    text, meta = tr.export_text(sm, words, start, count)
    _SERVED.setdefault(sm.get("fingerprint"), set()).update(range(meta["from"], meta["to"]))
    head = {"film": sm.get("source_name"), "tier": sm.get("tier") or "PG",
            "lines_total": meta["lines"], "from_line": meta["from"], "to_line": meta["to"],
            "next_start_line": meta["to"] if meta["to"] < meta["lines"] else None,
            "format": ("L<line> <timecode> [w<first>-<last>] <text>   {label:decision, ...}. "
                       "The w-range is the word indices to pass to mute_transcript_span; marks show "
                       "words a language moment already covers (pending = flagged, not yet decided)."),
            "note": ("read the WHOLE film in order before muting anything; a line is judged by the "
                     "lines around it")}
    return [mcp_stdio.text(head), mcp_stdio.text(text)]


def _mute_span_tool(args, base=None, opener=None):
    if not (args.get("reason") or "").strip():
        return {"content": [mcp_stdio.text("a mute needs a stated reason — it is how Adam audits a "
                                           "mute he did not make")], "isError": True}
    payload, why = post("/api/transcript/mute", {
        "fingerprint": args.get("fingerprint"), "first": args.get("first_word"),
        "last": args.get("last_word"), "reason": args.get("reason"), "source": "ai",
        "confidence": args.get("confidence")}, base=base, opener=opener)
    ok = bool(payload and payload.get("ok"))
    msg = (payload or {}).get("reason") or why
    if ok:
        msg = "muted as %s: %s" % (payload.get("moment"), msg)
    return {"content": [mcp_stdio.text(msg)], "isError": not ok}


def _mark_read_tool(args, maps_dir=None, base=None, opener=None):
    import transcript as tr
    sm, why = load_film(args.get("fingerprint"), maps_dir)
    if not sm:
        return {"content": [mcp_stdio.text(why)], "isError": True}
    words, wwhy = tr.load_words(tr.work_dir_for(sm))
    if words is None:
        return {"content": [mcp_stdio.text(wwhy)], "isError": True}
    total = len(tr.lines(words))
    seen = _SERVED.get(sm.get("fingerprint"), set())
    unread = [n for n in range(total) if n not in seen]
    if unread:
        return {"content": [mcp_stdio.text(
            "%d of %d line(s) have not been read in this session, starting at L%d — read them with "
            "get_transcript before marking the transcript read" % (len(unread), total, unread[0]))],
            "isError": True}
    payload, pwhy = post("/api/transcript/read", {
        "fingerprint": sm.get("fingerprint"), "source": "ai",
        "note": args.get("summary") or ""}, base=base, opener=opener)
    ok = bool(payload and payload.get("ok"))
    return {"content": [mcp_stdio.text((payload or {}).get("reason") or pwhy)], "isError": not ok}


def _unmute_span_tool(args, base=None, opener=None):
    payload, why = post("/api/transcript/unmute", {
        "fingerprint": args.get("fingerprint"), "moment": args.get("moment_id")},
        base=base, opener=opener)
    ok = bool(payload and payload.get("ok"))
    return {"content": [mcp_stdio.text((payload or {}).get("reason") or why)], "isError": not ok}

# ---- VidAngel's timestamps as a seam (Task B, 2026-12-26) -----------------------------------------
#
# Adam: "have it's inner engine present it's timestamps to a local ai (you, basically what happens in
# magnet) and you can then figure out how to 100 percent it according to those timestamps." The map
# already carries one row per raw tag (vidalign.timeline_rows, persisted by attach); these three tools
# are how a local AI reads them, finds the gaps a seeded timeline left, and fills them — the same
# read-then-write shape Magnet runs over its own data.


def _timeline_tool(args, maps_dir=None):
    """get_vidangel_timeline. The fit's picture plus one row per raw tag, each marked covered or gap
    against the local moments of the same category, so the gaps are what add_span is for. Never
    raises: a film without a match says why and stops."""
    sm, why = load_film(args.get("fingerprint"), maps_dir)
    if not sm:
        return {"content": [mcp_stdio.text(why)], "isError": True}
    info = sm.get("vidangel") or {}
    if not info.get("matched"):
        return {"content": [mcp_stdio.text(
            "no VidAngel match for this film: %s — nothing to complete from timestamps"
            % (info.get("reason") or "no record"))], "isError": True}
    rate = (sm.get("media") or {}).get("rate")
    found = vidalign.local_by_cat(sm.get("moments") or [], rate)
    rows = []
    for r in info.get("timeline") or []:
        row = dict(r)
        cat = r.get("category")
        if cat in vidalign.SEED_CATS and r.get("local_start") is not None \
                and r.get("local_end") is not None:
            # covered = a local moment of the SAME category already overlaps this row: the scene
            # exists on the timeline, decided or not, and seeding around it would show it twice.
            row["covered"] = any(lo < r["local_end"] and r["local_start"] < hi
                                 for lo, hi in found.get(cat, []))
        else:
            # unmapped (no Expurgate category) or a fit that could not place it locally: no local
            # span can cover it, so it is a gap by definition.
            row["covered"] = False
        rows.append(row)
    return [mcp_stdio.text({
        "film": sm.get("source_name"),
        "match": {"title": info.get("title"), "year": info.get("year"),
                  "match_score": info.get("match_score"), "match_reason": info.get("match_reason")},
        "fit": {"scale": info.get("scale"), "offset": info.get("offset"),
                "n_anchors": info.get("n_anchors"), "confidence": info.get("confidence"),
                "unreliable": info.get("unreliable"), "zones": info.get("zones")},
        "rows": rows,
        "note": ("covered:false rows are the gaps. A gap in a SEED_CATS category (language, nudity, "
                 "violence) can be filled with add_span at its local_start..local_end; an unmapped "
                 "row has no category to fill into — it is VidAngel telling you about a region the "
                 "seed step could not place, not something to mute blindly. A row inside "
                 "fit.unreliable is an approximation, not a fact.")})]


def _add_span_tool(args, maps_dir=None, base=None, opener=None):
    """add_span. A span the AI reasoned onto the timeline from VidAngel's timestamps, in local
    SECONDS, written as one AI-attributed moment. The seconds are the seam's unit because the
    timeline rows speak seconds; frames are the engine's, so the conversion happens here with the
    film's own rate rather than asking a caller to do frame math."""
    if not (args.get("reason") or "").strip():
        return {"content": [mcp_stdio.text("an added span needs a stated reason — it is how Adam "
                                           "audits a region an AI placed on his film")],
                "isError": True}
    sm, why = load_film(args.get("fingerprint"), maps_dir)
    if not sm:
        return {"content": [mcp_stdio.text(why)], "isError": True}
    category = args.get("category") or "nudity"
    if category not in segmap.CATEGORIES:
        return {"content": [mcp_stdio.text("unknown category %r; a span is one of %s"
                                           % (category, ", ".join(segmap.CATEGORIES)))],
                "isError": True}
    try:
        start_s = float(args.get("start_s"))
        end_s = float(args.get("end_s"))
    except (TypeError, ValueError):
        return {"content": [mcp_stdio.text("start_s and end_s are local seconds (from the "
                                           "timeline's local_start/local_end, or list_pending "
                                           "timecodes)")], "isError": True}
    if end_s <= start_s:
        return {"content": [mcp_stdio.text("end_s must be after start_s")], "isError": True}
    rate = (sm.get("media") or {}).get("rate")
    fa = timing.seconds_to_frames(max(0.0, start_s), rate)
    fb = timing.seconds_to_frames(end_s, rate)
    if fa is None or fb is None:
        return {"content": [mcp_stdio.text("the film's frame rate %r cannot convert seconds" % rate)],
                "isError": True}
    fa, fb = int(fa), int(fb)
    if fb <= fa:
        fb = fa + 1
    decision = args.get("decision")
    if decision and decision not in segmap.DECISIONS:
        return {"content": [mcp_stdio.text("unknown decision %r; try one of %s"
                                           % (decision, ", ".join(DECISION_HELP)))],
                "isError": True}
    if decision and not segmap.decision_fits(category, decision):
        return {"content": [mcp_stdio.text("%r renders nothing for a %s moment — this category "
                                           "accepts %s" % (decision, category,
                                                           ", ".join(d for d in segmap.DECISIONS
                                                                     if segmap.decision_fits(
                                                                         category, d))))],
                "isError": True}
    payload, pwhy = post("/api/moment", {
        "fingerprint": args.get("fingerprint"), "category": category,
        "start_frame": fa, "end_frame": fb, "decision": decision,
        "label": args.get("label") or None,
        # /api/moment takes no "reason" key: the reason rides in as the note so it lands on the
        # moment itself, where the review card and a later reader will both see it.
        "note": str(args.get("reason"))[:2000], "source": "ai"}, base=base, opener=opener)
    ok = bool(payload and payload.get("ok"))
    msg = (payload or {}).get("reason") or pwhy
    if ok:
        msg = "added %s (%s, %.1fs-%.1fs): %s" % (payload.get("moment"), category, start_s, end_s, msg)
    return {"content": [mcp_stdio.text(msg)], "isError": not ok}


def _delete_span_tool(args, base=None, opener=None):
    """delete_span. Removes an ADDED span (man####). Detected moments are evidence — dismissing
    those is record_decision's doesnt_count, not this."""
    if not (args.get("moment_id") or "").strip():
        return {"content": [mcp_stdio.text("no moment_id given")], "isError": True}
    payload, why = post("/api/moment", {
        "delete": True, "fingerprint": args.get("fingerprint"),
        "moment": args.get("moment_id")}, base=base, opener=opener)
    ok = bool(payload and payload.get("ok"))
    return {"content": [mcp_stdio.text((payload or {}).get("reason") or why)], "isError": not ok}


def build_tools(maps_dir=None, state_dir=None, base=None, opener=None, run=None, ffmpeg=None):
    """The tool table. Every dependency is injected, so a test drives the real tools against a
    temporary maps directory and a fake engine without a socket or a subprocess anywhere."""
    return [
        {"name": "list_films",
         "description": ("Every film the engine has scanned, with how many moments still block its "
                         "render. Start here. No images."),
         "inputSchema": {"type": "object", "properties": {}},
         "call": lambda a: _films_tool(a, maps_dir, state_dir)},
        {"name": "list_pending_moments",
         "description": ("One film's moments that still need a decision, as data only and with NO "
                         "images, so a queue can be planned cheaply before any picture is fetched. "
                         "Each row carries the label and what it means, the detector's confidence, "
                         "the bucket, the shot span and timecodes, whether the span was extended to "
                         "its whole shot, what else fired, what the calibration says about the label, "
                         "and which decisions the moment's category will accept. A language row also "
                         "says where its word came from (`sources`: asr = heard, subtitle = read in the "
                         "subtitles; [\"subtitle\"] alone = read but never heard, so get_transcript "
                         "will not show it — see `subtitle` for the line and how it was placed)."),
         "inputSchema": {"type": "object", "properties": {
             "fingerprint": {"type": "string", "description": "from list_films"},
             "limit": {"type": "integer", "description": "default 40, max 200"},
             "offset": {"type": "integer"},
             "category": {"type": "string", "enum": list(segmap.CATEGORIES)},
             "label": {"type": "string", "description": "a NudeNet label or a language category"},
             "bucket": {"type": "string", "enum": list(segmap.BUCKETS)},
             "include_decided": {"type": "boolean",
                                 "description": "also list moments already answered"}},
             "required": ["fingerprint"]},
         "call": lambda a: _pending_tool(a, maps_dir, state_dir)},
        {"name": "get_moment_evidence",
         "description": ("The evidence for up to %d moments: the full context as data, plus a picture "
                         "of each. By default the picture is the detected region CROPPED with context "
                         "around it, which is what the detection actually claims and is easier to "
                         "judge than a 640-pixel-wide whole frame; pass context=\"frame\" for the "
                         "whole review frame with the region outlined in red. If a picture cannot be "
                         "produced the reason is returned and no image is sent." % MAX_BATCH),
         "inputSchema": {"type": "object", "properties": {
             "fingerprint": {"type": "string"},
             "moment_ids": {"type": "array", "items": {"type": "string"},
                            "description": "1 to %d moment ids" % MAX_BATCH},
             "context": {"type": "string", "enum": ["crop", "frame"],
                         "description": "\"crop\" (default) or \"frame\""},
             "include_filmstrip": {"type": "boolean",
                                   "description": "also send the moment's 8 filmstrip frames; "
                                                  "expensive, use for a moment a single frame cannot "
                                                  "settle"}},
             "required": ["fingerprint", "moment_ids"]},
         "call": lambda a: _evidence_tool(a, maps_dir, state_dir, run=run, ffmpeg=ffmpeg)},
        {"name": "record_decision",
         "description": ("Record one decision, with a reason, for one moment. Written through the "
                         "engine, attributed to source \"ai\" so a later reader can tell it from "
                         "Adam's own. Decisions: "
                         + "; ".join("%s = %s" % (k, v) for k, v in sorted(DECISION_HELP.items()))),
         "inputSchema": {"type": "object", "properties": {
             "fingerprint": {"type": "string"},
             "moment_id": {"type": "string"},
             "decision": {"type": "string", "enum": sorted(DECISION_HELP)},
             "reason": {"type": "string",
                        "description": "why, in a sentence. Required: it is how a verdict nobody "
                                       "human made becomes auditable."},
             "confidence": {"type": "number", "description": "0-1, your own, optional"}},
             "required": ["fingerprint", "moment_id", "decision", "reason"]},
         "call": lambda a: _decide_tool(a, maps_dir, base, opener)},
        {"name": "get_transcript",
         "description": ("The film's whole dialogue, in pages of numbered lines: timecode, the "
                         "line's word-index range, the text, and what any language moment already "
                         "does to its words. For finding INNUENDO — sexual double meanings, crude "
                         "references, suggestive jokes — that no word list can flag. Read every "
                         "page in order before muting; judge a line by the lines around it."),
         "inputSchema": {"type": "object", "properties": {
             "fingerprint": {"type": "string"},
             "start_line": {"type": "integer", "description": "default 0; use next_start_line"},
             "count": {"type": "integer", "description": "lines per page, default %d, max %d"
                                                         % (TRANSCRIPT_PAGE, TRANSCRIPT_PAGE_MAX)}},
             "required": ["fingerprint"]},
         "call": lambda a: _transcript_tool(a, maps_dir)},
        {"name": "mute_transcript_span",
         "description": ("Mute a run of words (first_word..last_word, inclusive word indices from "
                         "get_transcript) as ONE language moment labelled innuendo, decided mute, "
                         "attributed to \"ai\". Mute the smallest span that carries the meaning — "
                         "usually the clause, not the whole conversation. A reason is required."),
         "inputSchema": {"type": "object", "properties": {
             "fingerprint": {"type": "string"},
             "first_word": {"type": "integer"},
             "last_word": {"type": "integer"},
             "reason": {"type": "string", "description": "why this is innuendo, in a sentence"},
             "confidence": {"type": "number", "description": "0-1, your own, optional"}},
             "required": ["fingerprint", "first_word", "last_word", "reason"]},
         "call": lambda a: _mute_span_tool(a, base, opener)},
        {"name": "mark_transcript_read",
         "description": ("Record that you have read the WHOLE transcript for innuendo. The film cannot "
                         "be submitted until this is done, and it is refused until get_transcript has "
                         "served you every line in this session. Give a one-paragraph summary: what "
                         "you muted and every line you found ambiguous."),
         "inputSchema": {"type": "object", "properties": {
             "fingerprint": {"type": "string"},
             "summary": {"type": "string"}},
             "required": ["fingerprint", "summary"]},
         "call": lambda a: _mark_read_tool(a, maps_dir, base, opener)},
        {"name": "unmute_transcript_span",
         "description": ("Undo a mute made with mute_transcript_span (its moment id, inn####). Only "
                         "hand-made mutes can be undone this way; a flagged word is answered with "
                         "record_decision instead."),
         "inputSchema": {"type": "object", "properties": {
             "fingerprint": {"type": "string"}, "moment_id": {"type": "string"}},
             "required": ["fingerprint", "moment_id"]},
         "call": lambda a: _unmute_span_tool(a, base, opener)},
        {"name": "queue_status",
         "description": ("What is left on one film: pending counts by label and bucket, the moments "
                         "recorded unsure, and whether the render is still blocked and by what."),
         "inputSchema": {"type": "object",
                         "properties": {"fingerprint": {"type": "string"}},
                         "required": ["fingerprint"]},
         "call": lambda a: _status_tool(a, maps_dir, state_dir)},
        {"name": "get_vidangel_timeline",
         "description": ("One film's VidAngel picture AS DATA: the fit (scale, offset, confidence, "
                         "unreliable zones) and one row per raw tag — category, leaf, VidAngel "
                         "seconds, local seconds — each marked covered (a local moment of the same "
                         "category already spans it) or gap. The gap rows are what add_span is for. "
                         "No images; a film without a match says why and stops."),
         "inputSchema": {"type": "object",
                         "properties": {"fingerprint": {"type": "string"}},
                         "required": ["fingerprint"]},
         "call": lambda a: _timeline_tool(a, maps_dir)},
        {"name": "add_span",
         "description": ("Add a span the timestamps imply, in LOCAL SECONDS, as one moment "
                         "attributed to \"ai\" — the way to complete a timeline past what the scan "
                         "and the seed step already found. Only the SEED_CATS categories (language, "
                         "nudity, violence) can be placed from VidAngel's data; a gap in one of "
                         "those, at the row's local_start..local_end, is what this is for. A "
                         "reason is required."),
         "inputSchema": {"type": "object", "properties": {
             "fingerprint": {"type": "string"},
             "category": {"type": "string", "enum": list(segmap.CATEGORIES),
                          "description": "default nudity"},
             "start_s": {"type": "number", "description": "local seconds, from the timeline row"},
             "end_s": {"type": "number"},
             "decision": {"type": "string", "enum": sorted(DECISION_HELP),
                          "description": "optional; must fit the category"},
             "label": {"type": "string", "description": "optional; the tag's leaf, say"},
             "reason": {"type": "string", "description": "what the timestamps implied and why "
                                                         "this span completes the film"}},
             "required": ["fingerprint", "start_s", "end_s", "reason"]},
         "call": lambda a: _add_span_tool(a, maps_dir, base, opener)},
        {"name": "delete_span",
         "description": ("Remove a span added with add_span (its man#### id). Detected moments are "
                         "evidence: dismissing one is record_decision's doesnt_count, not this."),
         "inputSchema": {"type": "object", "properties": {
             "fingerprint": {"type": "string"},
             "moment_id": {"type": "string", "description": "a man#### id from add_span"}},
             "required": ["fingerprint", "moment_id"]},
         "call": lambda a: _delete_span_tool(a, base, opener)},
    ]


INSTRUCTIONS = ("Discretion's review queue. Each moment is a region a nudity detector flagged in a "
                "film; you decide what the filter does about it. Missing a real one is the only "
                "serious error — a false alarm costs one adjudication, a miss ships nudity to a "
                "family with nobody ever learning. When you cannot tell, record \"unsure\": it "
                "writes no decision and keeps the moment in front of a human. Plan with "
                "list_pending_moments, fetch evidence in batches, decide one at a time with a reason. "
                "Then read the whole dialogue with get_transcript and mute innuendo the word list "
                "cannot catch with mute_transcript_span, each with a reason. "
                "VidAngel's timestamps complete what the scan cannot see: read them with "
                "get_vidangel_timeline, fill every gap in a seedable category with add_span, and "
                "undo a mistaken one with delete_span. "
                "See docs/ADJUDICATION.md for the full briefing.")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Discretion's adjudication MCP server (stdio)")
    ap.add_argument("--maps", default=MAPS_DIR, help="where the segment maps live")
    ap.add_argument("--state-dir", default=STATE_DIR, help="where the calibration lives")
    ap.add_argument("--engine", default=None, help="the engine to write through (loopback only)")
    ap.add_argument("--print-tools", action="store_true",
                    help="print the tool schema and exit, without serving")
    a = ap.parse_args(argv)
    tools = build_tools(maps_dir=a.maps, state_dir=a.state_dir, base=a.engine)
    if a.print_tools:
        print(json.dumps(mcp_stdio.tool_schema(tools), indent=1))
        return 0
    # Loopback is checked at startup rather than on the first write: a misconfigured engine URL should
    # fail where somebody is looking, not halfway through a queue.
    engine_url(a.engine)
    return mcp_stdio.serve(tools, server_info=SERVER_INFO, instructions=INSTRUCTIONS)


if __name__ == "__main__":
    sys.exit(main())
