"""The engine's HTTP surface. ThreadingHTTPServer on 8766: LocalAngel's web page (engine/web, handed
out by webfront.py) and the API under /api that the page polls and posts to.

Port 8766, not 8765: Visionary owns 8765 and both are expected to run at once.

It listens on this machine alone. Its own programs are trusted; the owner comes in through Tailscale's relay
(webfront.py); anything else needs the token in ~/.expurgate/remote_token. Everything here must be POLL-SAFE — no NAS or FTP I/O on the
/api/state path, because a cold cache during an outage would hang every poll for the duration of
the outage (Visionary live-caught exactly that).
"""

import hmac
import json
import os
import re
import secrets
import signal
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import deps  # noqa: E402
deps.activate()   # the isolated engine's own numpy (deps.py): live-caught 2026-10-07

import calibration  # noqa: E402
import cancel  # noqa: E402
import catalog  # noqa: E402
import concepts  # noqa: E402
import diskroom  # noqa: E402
import folders  # noqa: E402
import lexicon  # noqa: E402
import nudity_labels  # noqa: E402
import plan as plan_mod  # noqa: E402
import posters  # noqa: E402
import progress  # noqa: E402
import reading  # noqa: E402
import renames  # noqa: E402
import runners  # noqa: E402
import scanmade  # noqa: E402
import segmap
import settings as settings_mod  # noqa: E402
import streamgate  # noqa: E402
import versions  # noqa: E402
import vabackup  # noqa: E402
import vidalign  # noqa: E402
import vidangel  # noqa: E402
import webfront  # noqa: E402
import worklist  # noqa: E402

# THE APP IS CALLED LOCALANGEL (2026-12-30; before that Expurgate, and Discretion first). Everything a person reads says
# so. What only machines read keeps its old name on purpose, because something would no longer be found under a new one:
# this folder (queue, maps, settings, sign-ins), ~/discretion, ~/expurgate-scratch, the unit expurgate.service, the
# EXPURGATE_ variables, the X-Expurgate-Token header, the mark a wait for the graphics card leaves (card.WANTED_NAME),
# folders on the NAS, and above all the name Visionary's lease is asked for with (visionary.HOLDER): it yields to no other.
STATE_DIR = os.path.expanduser("~/.expurgate")
MAPS_DIR = os.path.join(STATE_DIR, "maps")
TOKEN_PATH = os.path.join(STATE_DIR, "remote_token")
_LOOPBACK = ("127.0.0.1", "::1", "localhost")


def read_remote_token(path=None):
    """The token a non-loopback caller must present, or "" when there is none."""
    try:
        with open(path or TOKEN_PATH) as f:
            return f.read().strip()
    except OSError:
        return ""


def ensure_remote_token(path=None):
    """Write the remote token on first run and NEVER overwrite it (2026-12-26, remote connections):
    _why_not() gates every non-loopback request on this file, but until now nothing wrote it, so
    a remote app got 403 forever. A restart must not mint a new one either — a phone that already
    saved the old token would be locked out by a rotation it never asked for.

    PRIVATE TO THE USER (review 2026-12-27): it was written with a bare open(), so it landed 0644 —
    the one password for every route, readable by any account on the machine. Created 0600 now, and
    an existing loose file is tightened in place rather than rotated."""
    path = path or TOKEN_PATH
    if read_remote_token(path):
        try:
            if os.stat(path).st_mode & 0o077:
                os.chmod(path, 0o600)
        except OSError:
            pass
        return None
    token = secrets.token_hex(16)
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(token + "\n")
    os.chmod(path, 0o600)          # O_CREAT's mode is masked by umask and ignored for an old file
    return token


def authorized(client_ip, header_token, want):
    """PURE. May this request proceed? Loopback is trusted outright; anything else must present the
    remote token in the X-Expurgate-Token header, never in an address, where a log or a history
    would keep it. No token on disk means no remote access at all. Compared in constant time."""
    if client_ip in _LOOPBACK:
        return True
    return bool(want and header_token) and hmac.compare_digest(str(header_token), str(want))


def why_not(client_ip, headers, method, path, want, owner=webfront.owner, system=webfront.system):
    """None for a request that may proceed, else the sentence that says why not. Never one that another
    site's page made. Then: a program of this machine's own, the machine's owner through Tailscale's
    relay on a device a person sits at, or whoever holds the token. A relayed request also comes from
    127.0.0.1 and is NOT this machine (webfront.py), and one that changes something has to say that it
    is from our page: a browser always does."""
    if not webfront.same_site(headers):
        return webfront.NOT_HERE
    if webfront.here(client_ip, headers) \
            or authorized("elsewhere", headers.get("X-Expurgate-Token"), want):
        return None
    if webfront.relayed(headers) and (method in ("GET", "HEAD") or headers.get("Origin")) \
            and webfront.as_owner(client_ip, headers, owner()):
        return webfront.turned_away(system(headers))
    return webfront.NOT_HERE


# Segment maps and the queue file are read-modify-written by several handlers. It IS the queue's
# own lock (worklist.LOCK, re-entrant), so the runner's writes of queue.json and the rename
# reader's (renames.py) wait their turn behind a handler's instead of racing it (2026-12-27).
_LOCK = worklist.LOCK

# The supervisor is created here and started when a film is activated, never at import: importing this
# module must not begin downloading a 33 GB film. Visionary learned the same lesson — a module that
# does work on import cannot be tested, and cannot be imported by a tool that only wants to read.
_SUP = {"supervisor": None, "events": []}
MAX_EVENTS = 200


def supervisor():
    """The one supervisor, created lazily."""
    with _LOCK:
        if _SUP["supervisor"] is None:
            import transfer
            dl, scan, render_fn, up = runners.default_work_functions(state_dir=STATE_DIR)
            _SUP["supervisor"] = runners.Supervisor(state_dir=STATE_DIR, on_event=_record_event,
                                                    download=dl, scan=scan, render=render_fn,
                                                    upload=up, refresh=_refresh_renames,
                                                    disk_free=diskroom.free_gb,
                                                    disk_settle=diskroom.settle,
                                                    outdated=scanmade.older,
                                                    remote_size=transfer.size, remote_picture=transfer.picture,
                                                    remote_look=transfer.unusable)
        return _SUP["supervisor"]


def _refresh_renames(queued_path):
    """A download found no file: read Magnet's rename record now (renames.refresh)."""
    return renames.refresh(queued_path, state_dir=STATE_DIR)


def _films_renamed(move, paths):
    """renames.FOLLOWED: queued films whose file Magnet just moved. One parked as "not found" under its
    old location is active again while the pipeline is on; with it off, its button is back."""
    sup = _SUP["supervisor"]
    if sup is not None and sup.armed():
        sup.unpark(paths)
    with _LOCK:
        wl, _why = worklist.load(worklist.list_path(STATE_DIR))
        held = [i for i in wl["items"] if i.get("remote_path") in paths and i.get("lacks")]
        for i in held:
            i.pop("lacks")
        if held:
            worklist.save(wl, worklist.list_path(STATE_DIR))


def _renames_loop():
    """Follow Magnet's rename record every renames.POLL_SECONDS, pipeline on or off (Visionary's
    rule: a file renamed while the run is off must reach the queue before the run starts
    again). The first pass is at once, so a film renamed since the app last ran is already
    followed by the time Start can be pressed."""
    while True:
        try:
            renames.poll(renames.fetch_record, STATE_DIR)
        except Exception as e:  # noqa: BLE001 — poll never raises; this is the last guard
            _record_event("rename_record_failed", {"why": "%s: %s" % (e.__class__.__name__, e)})
        time.sleep(renames.POLL_SECONDS)


def start_following_renames():
    """Wire the rename reader to this server and start it. Only the real server does (main):
    imported for a test, nothing here reaches the NAS."""
    if _record_event not in renames.SAY:
        renames.SAY.append(_record_event)
    if _films_renamed not in renames.FOLLOWED:
        renames.FOLLOWED.append(_films_renamed)
    t = threading.Thread(target=_renames_loop, daemon=True, name="renames")
    t.start()
    return t


def _ratings_path():
    return os.path.join(STATE_DIR, "plex-ratings.json")


def _ratings_loop():
    while True:
        time.sleep(catalog.read_plex(_ratings_path()))


def start_reading_ratings():
    """What Plex has, read once an hour on a thread of their own: no page asks for them. Only the real server does it."""
    threading.Thread(target=_ratings_loop, daemon=True, name="plex-ratings").start()


# The app's log, in the app's words: "Prepare" and "Make the edition" are what the film's page calls
# the two halves. %(film)s is the film's short name, %(with)s " with" it or nothing where no film is meant,
# %(why)s whatever reason the event carries, %(freed)s how much room was made.
EVENT_WORDS = {
    "pass1_start": "Started preparing %(film)s",
    "pass1_done": "%(film)s is prepared",
    "pass1_failed": "Preparing %(film)s failed%(why)s",
    "pass1_cancelled": "Stopped preparing %(film)s",
    "pass2_start": "Started making the edition of %(film)s",
    "pass2_done": "Made %(output)s",
    "pass2_failed": "Making the edition of %(film)s failed%(why)s",
    "pass2_cancelled": "Stopped making the edition of %(film)s",
    "paused": "Stopped %(film)s. Activate carries on from there",
    "download_parked": "%(film)s is set aside%(why)s",
    "download_unparked": "%(film)s is tried again%(why)s",
    "scanned_again": "%(film)s is scanned again%(why)s",
    "sent_back_to_review": "%(film)s cannot be made yet%(why)s",
    "map_unusable": "The scan of %(film)s cannot be read%(why)s",
    "error": "Something went wrong%(with)s%(why)s",
    "disk_full": "The engine's disk is full%(why)s",
    "cleanup": "Freed %(freed)s on the engine's disk",
    "swept": "Freed %(freed)s on the engine's disk",
    "cleanup_failed": "A file could not be deleted from the engine's disk%(why)s",
    "sweep_failed": "A file could not be deleted from the engine's disk%(why)s",
    "reconciled": "Picked up what a restart had cut off",
    "stage_discarded": "Took a half-sent edition off the NAS: %(film)s",
    "stage_discard_failed": "A half-sent edition could not be taken off the NAS%(why)s",
    "film_renamed": "%(film)s was renamed or moved on the NAS: %(now)s",
    "rename_refresh_failed": "Could not find out where %(film)s was moved to%(why)s",
    "rename_record_failed": "Magnet's record of renamed files could not be read%(why)s",
    "rename_record_stuck": "Magnet's record of renamed files could not be read%(why)s",
    "ask_again_failed": "Could not ask again about films there were no filters for%(why)s",
    "activated": "Activated%(why)s",
    "auto_deactivated": "Switched itself off: nothing left that it can do on its own",
    "ai_paused": "Paused for a local AI chat",
    "ai_resumed": "The local AI chat ended; carrying on",
    "backup_adopted": "Took in the filter lists from another archive",
    "backup_failed": "Saving the filter lists failed%(why)s",
    "backup_refused": "Refused when asking for filter lists, so nothing asks any more%(why)s",
}


def event_text(kind, detail):
    """PURE. One readable line for the app's log (EVENT_WORDS). A kind nobody has worded is its name
    and its fields, film paths cut to the file name: the app cannot decode an arbitrary dict."""
    detail = detail or {}
    if kind in EVENT_WORDS:
        why = str(detail.get("why") or detail.get("error") or "").strip().rstrip(".")
        film, freed = short_name(os.path.basename(detail.get("path") or "")), detail.get("freed_bytes") or 0
        text = EVENT_WORDS[kind] % {
            "film": film or "a film", "with": " with " + film if film else "",
            "freed": "%.0f GB" % (freed / 1e9) if freed >= 1e9 else "%.0f MB" % (freed / 1e6),
            "output": vidangel.spelled(os.path.basename(detail.get("output") or "")) or "the edition",
            "now": vidangel.spelled(os.path.basename(detail.get("now") or "")) or "its new place is not known",
            "why": ": " + why if why else ""}
        return text[:239] + "."
    bits = []
    for k, v in sorted(detail.items()):
        if isinstance(v, str) and "/" in v:
            v = os.path.basename(v)
        elif isinstance(v, (dict, list)):
            v = json.dumps(v, sort_keys=True)
        bits.append("%s %s" % (k, v))
    text = kind.replace("_", " ") + (": " + ", ".join(bits) if bits else "")
    return text[:240]


def _record_event(kind, detail):
    """A bounded ring of what the runner did, so the UI can show a reason rather than a spinner."""
    import time
    _SUP["events"].append({"kind": kind, "detail": detail, "at": time.time(),
                           "text": event_text(kind, detail)})
    if len(_SUP["events"]) > MAX_EVENTS:
        del _SUP["events"][:-MAX_EVENTS]


# The maps as last read, by path: (what the file was then, the map). See _maps.
_MAP_CACHE = {}
_MAP_LOCK = threading.Lock()


def _maps():
    """Every segment map on disk, in name order. READ-ONLY to its callers: the same object is
    handed out again until the file changes.

    A MAP IS READ FROM DISK ONCE, and again only when its file changes (2026-12-28). This used
    to parse every map on every call ("a handful of small JSONs"), and one poll calls it
    twice. MEASURED on the Ally with two films: 11 MB of JSON parsed twice a request, 0.2 s
    of the engine's processor forty times a minute for as long as a front was open, on the
    machine that is rendering, and more with every film. Every writer REPLACES the file
    (segmap.save writes x.part, then os.replace), so its inode, size and time tell a new map
    from the one already held. The lock makes a second poll wait for a parse, not repeat it.
    What it costs instead is memory: MEASURED, 77 MB held for those two films (five is the
    most the queue holds), where each poll used to build and drop the same."""
    try:
        names = os.listdir(MAPS_DIR)
    except OSError:
        return []
    out, kept = [], {}
    with _MAP_LOCK:
        for n in sorted(names):
            if not n.endswith(".json"):
                continue
            path = os.path.join(MAPS_DIR, n)
            try:
                st = os.stat(path)
            except OSError:
                continue
            was = (st.st_ino, st.st_size, st.st_mtime_ns)
            held = _MAP_CACHE.get(path)
            if held is not None and held[0] == was:
                doc = held[1]
            else:
                doc, _why = segmap.load(path)
            kept[path] = (was, doc)
            if doc:
                out.append(doc)
        # Only what is on disk now is kept: a removed film's map does not stay in memory.
        _MAP_CACHE.clear()
        _MAP_CACHE.update(kept)
    return out


def _film_row(sm):
    """PURE-ish. The queue-card shape: enough to draw a row, never the whole map."""
    media = sm.get("media") or {}
    return {
        "fingerprint": sm.get("fingerprint"),
        "source_name": sm.get("source_name"),
        "title": vidangel.spelled(sm.get("source_name")) or None,
        "state": sm.get("state"),
        "state_detail": sm.get("state_detail"),
        "tier": sm.get("tier"),
        "duration_s": media.get("duration_s"),
        "total_frames": media.get("total_frames"),
        "rate": media.get("rate"),
        "dv_profile": media.get("dv_profile"),
        "counts": segmap.counts_by_bucket(sm),
        # The whole-transcript innuendo read the submit gate waits for (segmap.ready_for_pass2).
        "transcript_pending": bool(sm.get("needs_transcript_review") and not sm.get("transcript_review")),
    }


def _suggested_under_tier(m, tier, cal):
    """PURE. What this moment's card should open showing under `tier`, or None when the tier does
    not speak to this moment at all (leave its suggestion alone).

    Added 2026-12-27 for the review editor's tier PRESETS (Adam: the tiers belong inside the
    editor, live). Before this, a tier change moved only the work-list item — the segment map's
    own tier, which everything downstream reads, stayed at scan time and no
    card re-opened under the new policy. The three tables ARE the policy: lexicon.TIERS for
    language (a word is muted at or above its category's floor, reverent use never mutes),
    nudity_labels for body-part labels, concepts for probe concepts. Violence detector labels
    sit in none of the three, which is the engine's tier-blindness for violence, kept honest
    here rather than papered over."""
    cat, label = m.get("category"), m.get("label")
    if cat == "language":
        floor = (lexicon.TIERS.get(tier) or {}).get(label)
        if floor is None:
            return None
        if m.get("reverent"):
            return "doesnt_count"
        return "mute" if int(m.get("severity") or 0) >= floor else "doesnt_count"
    if cat == "nudity" and nudity_labels.severity(label) > 0:
        return nudity_labels.suggested_decision(label, tier, cal)
    if concepts.CONCEPTS.get(label):
        return concepts.suggested_decision(label, tier)
    return None


def _retier_map(fingerprint, tier, plan=None):
    """Mutates the film's segment map in place: set its tier and re-derive every PENDING moment's
    suggestion under it. (ok, reason). Decided moments keep their decisions — a preset changes
    what the cards open showing, not what Adam already answered.

    ONE KNOWN LIMIT, by construction: pass 1 only emitted words at or above the scan-time floor,
    so a LOOSER tier cannot add moments — it can only downgrade suggestions to "doesnt_count".
    A TIGHTER tier (toward G) can upgrade nothing either, because a word below the old floor was
    never scanned into a moment at all; the scan would have to rerun for that (the queue's retry
    action does exactly that)."""
    if not fingerprint:
        return False, "not scanned yet"
    path = segmap.map_path(MAPS_DIR, fingerprint)
    sm, why = segmap.load(path)
    if not sm:
        return False, why or "no map"
    cal, _cwhy = calibration.load(calibration.calibration_path(STATE_DIR))
    if sm.get("tier") != tier:
        # What the scan was made at, for save_plan: a finished scan at another level is not one
        # a render can carry on from.
        sm["scanned_tier"] = sm.get("scanned_tier") or sm.get("tier")
    sm["tier"], sm["silly"], sm["wording"] = tier, plan_mod.silly(plan, tier), plan_mod.wording(plan, tier)
    sm["no_shots"] = plan_mod.no_shots(plan, tier)
    sm.pop("mutes", None)                      # the old level's; the scan that follows works it out again (plan.mutes)
    changed = 0
    for m in sm.get("moments") or []:
        if (m.get("decision") or "pending") != "pending":
            continue
        sug = _suggested_under_tier(m, tier, cal)
        if sug == "blackout":
            # Sound on or off is read from what is said during the moment (dialogue.py), not
            # from the tier: the tier only says whether the moment counts.
            sug = ((m.get("dialogue") or {}).get("method")) or sug
        if sug is not None and sug != m.get("suggested_decision"):
            m["suggested_decision"] = sug
            changed += 1
    segmap.save(sm, path)
    return True, "map retiered to %s; %d suggestion(s) re-derived" % (tier, changed)


ARCHIVE_DIRNAME = "archived"


def archive_map(fingerprint):
    """Move a film's segment map out of the listing WITHOUT destroying it. (ok, reason).

    Removal has to act on the thing the queue is actually SHOWING, and build_state shows two kinds
    of row: worklist items, and segment maps that have no worklist entry at all. The second kind is
    deliberate — a film can leave the queue while its map survives, and hiding the map would hide a
    review somebody has already done — but it meant the x could never remove them. `worklist.remove`
    searched a list they were not in and reported "not queued", which the UI showed as nothing
    happening. On this machine there is no queue.json at all, so EVERY row was of the second kind
    and removal could not work for any film.

    Archived, not deleted, because that is exactly what the confirmation promises: "its scan and
    decisions stay on disk". `_maps()` lists *.json in MAPS_DIR and skips directories, so a
    subdirectory drops out of every listing for free and the file can be moved back by hand."""
    if not fingerprint:
        return False, "no fingerprint"
    src = segmap.map_path(MAPS_DIR, fingerprint)
    if not os.path.exists(src):
        return False, "no map for %s" % fingerprint
    dst_dir = os.path.join(MAPS_DIR, ARCHIVE_DIRNAME)
    try:
        os.makedirs(dst_dir, exist_ok=True)
        os.replace(src, os.path.join(dst_dir, os.path.basename(src)))
    except OSError as e:
        return False, "could not archive the map: %s" % e
    return True, "map archived to %s/" % ARCHIVE_DIRNAME


def remove_film(wl, fingerprint, remote_path):
    """Mutates `wl`. (ok, reason, worklist_changed). Take a film off the queue, whichever kind it is.

    Identified by FINGERPRINT first and the remote path only as a fallback: the app always has the
    fingerprint for a scanned film and it is the stable identity, while `remote_path` is null on
    every map-derived row and the app was sending `source_name` — a bare filename — against a field
    holding a full NAS path, so the match could not succeed even when a worklist entry existed."""
    changed = False
    if fingerprint:
        before = len(wl.get("items") or [])
        wl["items"] = [i for i in (wl.get("items") or []) if i.get("fingerprint") != fingerprint]
        changed = len(wl["items"]) < before
    if not changed and remote_path:
        changed, _why = worklist.remove(wl, remote_path)
    archived, awhy = (False, "")
    if fingerprint:
        archived, awhy = archive_map(fingerprint)
    if changed and archived:
        return True, "removed from the queue; %s" % awhy, True
    if changed:
        return True, "removed from the queue", True
    if archived:
        return True, awhy, False
    return False, "not queued, and no map to archive", False


def cancel_in_flight(remote_path, source_name=None, supervisor=None):
    """Stop a pass running on this film. (cancelled, reason).

    REMOVING A FILM HAS TO STOP THE WORK ON IT (user-dictated 2026-09-24). Taking the row out of the
    queue used to leave the pass running to completion: the download finished, the scan spent forty
    minutes on a film nobody wanted, and then wrote a segment map that reappeared in the queue as a
    row with no work list entry — which is where the orphan rows came from.

    IDENTIFIED BY PATH, AND BY BASENAME AS A FALLBACK. The token is keyed on the remote path, which
    is what the supervisor is holding; a map-derived row has no remote path at all, so its file name
    is matched against the path the supervisor says it is working on. Nothing is guessed — if neither
    matches, nothing is cancelled and the reason says so."""
    ok, why = cancel.cancel(remote_path)
    if ok:
        return True, why
    current = getattr(supervisor, "current", None) if supervisor else None
    if current and source_name:
        running = current[1] if len(current) > 1 else None
        if running and os.path.basename(running) == source_name:
            return cancel.cancel(running)
    return False, why


_PIPES = {"mtime": None, "data": {}}


def _persisted_pipelines():
    """POLL-SAFE. The supervisor's last saved records, for when no supervisor is in memory (the app
    just launched and nothing is armed). Re-read only when the file changes."""
    path = os.path.join(STATE_DIR, "pipelines.json")
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return {}
    if mtime != _PIPES["mtime"]:
        try:
            with open(path) as f:
                _PIPES["data"] = json.load(f)
        except (OSError, ValueError):
            _PIPES["data"] = {}
        _PIPES["mtime"] = mtime
    return _PIPES["data"]


def _queue_item(wl, remote_path):
    return next((i for i in (wl.get("items") or []) if i.get("remote_path") == remote_path), None)


def forget_pipeline(remote_path):
    """Drop a film's saved step record: it has left the queue, or is starting a new life on it.
    Through the supervisor when one is in memory (it holds the records), else straight on the
    file. A display record must never fail a queue action, so every error here is swallowed."""
    if not remote_path:
        return
    try:
        sup = _SUP.get("supervisor")
        if sup is not None:
            sup.forget_pipeline(remote_path)
        else:
            path = os.path.join(STATE_DIR, "pipelines.json")
            with open(path) as f:
                data = json.load(f)
            if isinstance(data, dict) and data.pop(remote_path, None) is not None:
                with open(path + ".part", "w") as f:
                    json.dump(data, f)
                os.replace(path + ".part", path)
    except (OSError, ValueError):
        pass
    _PIPES["mtime"] = None          # the poll's cached copy of the file is stale now


# What the film's page shows about the title, straight from VidAngel's own record of it. Only
# these fields, and only as text: the record is a page of marketing data, and the app has no use
# for the rest.
_WORK_FACTS = ("title", "year", "rating", "mpaa_rating", "runtime", "description", "tagline",
               "poster_url", "backdrop_url")


def _work_view(timeline):
    work = (timeline or {}).get("work")
    if not isinstance(work, dict):
        return None
    out = {}
    for k in _WORK_FACTS:
        v = work.get(k)
        if isinstance(v, (str, int, float)) and not isinstance(v, bool):
            out[k] = v
    for k in ("poster_url", "backdrop_url"):
        # A picture address the app will fetch: https or nothing.
        if not str(out.get(k) or "").startswith("https://"):
            out.pop(k, None)
    out["rating"] = out.pop("mpaa_rating", None) or out.get("rating")
    return out


def plan_view(remote_path, fetch=None, tier=None):
    """NOT poll-safe (it may ask VidAngel; the answer is cached on disk). The filters for one
    film BEFORE anything is processed (user-dictated 2026-12-27): VidAngel's list for the title
    needs only the title and year in the path, so this works on a film that has not been
    downloaded. {ok, matched, unreachable, title, year, tier, work, groups: [...], plan,
    reason}. `unreachable`: VidAngel did not answer, so not matched says nothing about whether it
    carries the title. `plan` is what he switched himself (plan.by_hand). Each entry in a group's `tags`
    has its `default`, where the level starts it, and its `choice`, how it stands now; a group's own two
    say "on" where any entry of it is, or "trust" where he put it on Trust.

    `tier` asks a different question, and changes nothing: where would THAT level start every
    switch? It is what a finished film's page shows when its level menu is moved, before Start
    makes another edition (save_plan). What he switched himself stays switched (2026-12-29); a level
    nobody offers is answered as the film's own.

    `settings` is what a level changes (plan.SETTINGS), in the page's order: {key, name, starts: where each level has it
    (true, false or "trust"), without: the same with the Trust toggle off, trust: it can be put on Trust, read: on Trust
    the film's reading answers for it (reading.py), heard: it means something in a film whose list has no entry
    under it; at: the levels it is on at, for a page still open from before}. A tag says in `set` which one it is under,
    and in `trust` and `plain` what is done with it with Trust and without, where that is not its default.

    `rule` goes back with the switches at Start. `as_made` False: the levels have changed since these
    choices were saved, so the edition made of them is not what the switches show."""
    wl, _why = worklist.load(worklist.list_path(STATE_DIR))
    item = _queue_item(wl, remote_path) or {}
    asked = tier if tier in segmap.TIERS else None
    own_tier = item.get("tier") or "PG"
    tier = asked or own_tier
    lx, _lwhy = lexicon.load(os.path.join(STATE_DIR, "lexicon.json"))
    saved = plan_mod.normalize(item.get("plan"))
    stored = plan_mod.by_hand(saved, lx, own_tier)
    timeline, info = (fetch or vidalign.fetch_timeline)(remote_path, None)
    if timeline is not None:
        read = reading.kept(timeline.get("tags"), lx)        # what Trust does is counted by it, else sentence by sentence
        if read is None:
            read_soon(remote_path, timeline.get("tags"), lx)
        else:
            timeline = dict(timeline, tags=read)
    out = {"ok": True, "matched": timeline is not None, "remote_path": remote_path,
           "title": info.get("title"), "year": info.get("year"), "tier": tier,
           "queued": bool(item), "plan": plan_mod.renewed(stored, (timeline or {}).get("tags"), lx, own_tier), "groups": [], "reason": info.get("reason"),
           "rule": plan_mod.RULE, "as_made": saved is None or saved.get("rule") == plan_mod.RULE,
           "refused": info.get("refused"),
           "settings": [{"key": k, "name": name, "starts": plan_mod.started(k), "without": plan_mod.started(k, False),
                         "trust": k in plan_mod.TRUSTED, "read": k in plan_mod.READ, "at": [l for l, on in plan_mod.started(k, False).items() if on], "heard": k in plan_mod.OF_WORDS_HEARD
                         or (k == "shots" and timeline is not None and plan_mod.has_violent_scene(timeline.get("tags")))}
                        for k, (_at, name) in plan_mod.SETTINGS.items()],
           "unreachable": timeline is None and vidangel.unreachable(info.get("reason")),
           "work": _work_view(timeline)}
    if timeline is None:
        return out
    for g in plan_mod.summary(timeline.get("tags"), tier, lx):
        for t in g["tags"]:
            own = plan_mod.chosen(stored or {}, g, t["id"])
            t["choice"] = t.get("trust") or t["default"] if own == plan_mod.TRUST else own or t["default"]
        g["choice"] = plan_mod.chosen(stored or {}, g) or next(
            (t["choice"] for t in g["tags"] if t["choice"] != "keep"), "keep" if g["tags"] else g["default"])
        out["groups"].append(g)
    return out


# The films whose scenes are being read for Trust or wait for it, in their order: {remote_path: (tags, lx)}, and when one
# could not be read.
_READING, _UNREAD = {}, {}
READ_AGAIN_S = 900.0


def read_soon(remote_path, tags, lx=None):
    """Read a film's scenes in the background (reading.film), one film after the other, so that its page has the counts
    before anybody presses Activate. Nothing waits for it: the scan reads what is not read yet. The thread, or None where
    none was started: nobody reads yet, the film is not on the list, one is at work and comes to it, or this film could not
    be read a moment ago."""
    if not DECIDE_LOOKUPS["on"] or not reading.MARK:
        return None
    with _LOCK:
        wl, _why = worklist.load(worklist.list_path(STATE_DIR))
        if _queue_item(wl, remote_path) is None or remote_path in _READING \
                or time.time() - _UNREAD.get(remote_path, 0) < READ_AGAIN_S:
            return None
        _READING[remote_path] = (tags, lx)
        if len(_READING) > 1:
            return None
    t = threading.Thread(target=_read_on, daemon=True, name="reading")
    t.start()
    return t


def _read_on():
    while True:
        with _LOCK:
            path, (tags, lx) = next(iter(_READING.items()))
        try:
            got, _why = reading.film(tags, lx)
        except Exception:  # noqa: BLE001 - total: the scan reads it again and says what is wrong
            got = None
        with _LOCK:
            del _READING[path]
            _UNREAD.pop(path, None)
            if got is None:
                _UNREAD[path] = time.time()
            if not _READING:
                return


def read_the_list():
    """At start: every film on the list that nobody has read, or that another reader has."""
    if not DECIDE_LOOKUPS["on"] or not reading.MARK:
        return None

    def ask():
        with _LOCK:
            wl, _why = worklist.load(worklist.list_path(STATE_DIR))
        for i in wl.get("items") or []:
            if i.get("remote_path") and i.get("decide") == "needed" and _choices_open(i):
                try:
                    plan_view(i["remote_path"])
                except Exception:  # noqa: BLE001 - total: its page asks again
                    pass

    t = threading.Thread(target=ask, daemon=True, name="read-the-list")
    t.start()
    return t


def resolve_decide(remote_path, fetch=None):
    """Ask VidAngel whether there is anything to DECIDE for a queued film, and record what it
    said (record_decide). Returns what the film's record says afterwards, or None when the film
    is not queued."""
    try:
        view = plan_view(remote_path, fetch=fetch)
    except Exception as exc:  # noqa: BLE001 — total: an answer nobody could read is no answer
        view = {"unreachable": True, "reason": str(exc)[:200]}
    return record_decide(remote_path, view)


def record_decide(remote_path, view):
    """Record one lookup (a plan_view) on the queued film: "needed" (VidAngel has a list, and
    the film waits for its filters and Start) or "none" (it has none, and the page says so).

    NO ANSWER IS NOT "NO" (2026-12-28). A lookup that failed was recorded as "none", so a film
    added while the network was down read "there are no filters for this title" and could not
    be started. It is recorded as `unreached` now: a film still being asked about stays so, the
    page says why, and ask_until_answered asks again. An answer already given stands."""
    path = worklist.list_path(STATE_DIR)
    with _LOCK:
        wl, _why = worklist.load(path)
        item = _queue_item(wl, remote_path)
        if item is None:
            return None
        had = (item.get("decide"), bool(item.get("unreached")), item.get("refused"))
        if view.get("unreachable"):
            if item.get("decide") is None and item.get("plan") is None and _choices_open(item):
                item["decide"] = "checking"
            if item.get("decide") == "checking":
                item["unreached"] = True
        else:
            item.pop("unreached", None)
            worklist.set_decide(wl, remote_path, "needed" if view.get("groups") else "none")
            item.pop("refused", None)
            if view.get("refused"):                      # VidAngel has the title, and not for this file
                item["refused"] = view["refused"]
        if (item.get("decide"), bool(item.get("unreached")), item.get("refused")) != had:
            worklist.save(wl, path)
        return item.get("decide")


# Only the real server asks VidAngel when a film is queued (main() switches this on). Imported —
# by a test, by a tool — the module never starts a network lookup or holds a film at "checking".
DECIDE_LOOKUPS = {"on": False}


# How long to wait before asking VidAngel again when nothing answered: soon at first (a network
# that is just coming back), then rarely. The last one repeats.
ASK_AGAIN_S = (5, 15, 60, 300, 900, 1800)
_ASKING = set()                 # the films a thread is asking about now


def ask_until_answered(remote_path, fetch=None, sleep=time.sleep):
    """NOT pure (network, waits). Ask about one queued film until VidAngel answers, the film
    leaves the queue, or something else recorded an answer meanwhile (its page was opened)."""
    tries = 0
    value = resolve_decide(remote_path, fetch=fetch)
    while value == "checking":
        sleep(ASK_AGAIN_S[min(tries, len(ASK_AGAIN_S) - 1)])
        tries += 1
        with _LOCK:
            wl, _why = worklist.load(worklist.list_path(STATE_DIR))
            item = _queue_item(wl, remote_path)
        if item is None or item.get("decide") != "checking":
            return (item or {}).get("decide")
        value = resolve_decide(remote_path, fetch=fetch)
    return value


def resolve_decide_async(remote_path):
    """Ask in the background, one thread per film. None when nothing was started."""
    if not DECIDE_LOOKUPS["on"]:
        return None
    with _LOCK:
        if remote_path in _ASKING:
            return None
        _ASKING.add(remote_path)

    def ask():
        try:
            ask_until_answered(remote_path)
        finally:
            with _LOCK:
                _ASKING.discard(remote_path)

    t = threading.Thread(target=ask, daemon=True, name="decide-lookup")
    t.start()
    return t


def recheck_decides():
    """At start: ask VidAngel about every queued film that has no answer yet. A lookup that was
    in flight when the engine last stopped left its film at "checking", which nothing else
    would ever move; and a film queued before the choices existed has never been asked at all
    (live 2026-12-27: Pulp Fiction, scanned on the Ally the day before, had a list and no way
    to reach it). A film already rendering or finished is left alone: its choices are closed.

    AND EVERY FILM IT SAID NO TO (2026-12-28). VidAngel adds titles, and until that day a lookup
    that failed was recorded as a no. It stays "none" while it is asked: held either way."""
    if not DECIDE_LOOKUPS["on"]:
        return []
    path = worklist.list_path(STATE_DIR)
    asked = []
    with _LOCK:
        wl, _why = worklist.load(path)
        for i in wl.get("items") or []:
            if not i.get("remote_path") or i.get("plan") is not None:
                continue
            if i.get("decide") in ("checking", "none"):
                asked.append(i["remote_path"])
            elif i.get("decide") is None and _choices_open(i):
                # HELD while it is asked, exactly as a film just added is: the runner must not
                # start a film in the seconds before the answer says it has choices to make.
                worklist.set_decide(wl, i["remote_path"], "checking")
                asked.append(i["remote_path"])
        if asked:
            worklist.save(wl, path)
    for rpath in asked:
        resolve_decide_async(rpath)
    return asked


# How often the films VidAngel said no to are gone through while the engine runs. Each is really
# asked about once a day: a kept "no" is read off the disk until it is a day old
# (vidangel.NO_STANDS_S), so the round only has to come well inside that day.
ASK_NOES_EVERY_S = 3600.0


def ask_the_noes(fetch=None):
    """NOT pure (network). One round: ask about every queued film VidAngel has no filters for,
    one after another. Returns {remote_path: what the film's record says now}. A film it has
    since got filters for waits for them and for Start like any other (record_decide)."""
    with _LOCK:
        wl, _why = worklist.load(worklist.list_path(STATE_DIR))
        noes = [i["remote_path"] for i in wl.get("items") or []
                if i.get("remote_path") and worklist.unavailable(i)]
    return {rpath: resolve_decide(rpath, fetch=fetch) for rpath in noes}


def _noes_loop():
    """Until 2026-12-28 only the engine's start asked again (recheck_decides), and the engine on
    the Ally runs for weeks: a title VidAngel had got filters for since stayed refused."""
    while True:
        time.sleep(ASK_NOES_EVERY_S)
        try:
            ask_the_noes()
        except Exception as e:  # noqa: BLE001 — the next round comes whatever this one met
            _record_event("ask_again_failed", {"why": "%s: %s" % (e.__class__.__name__, e)})


def start_asking_the_noes():
    """Only the real server does (main), like every lookup nobody pressed for."""
    t = threading.Thread(target=_noes_loop, daemon=True, name="ask-the-noes")
    t.start()
    return t


def _choices_open(item):
    """May this film's choices still be made? Not once it is rendering or finished."""
    fp = item.get("fingerprint")
    if not fp:
        return True
    sm, _why = segmap.load(segmap.map_path(MAPS_DIR, fp))
    return (sm or {}).get("state", "unscanned") in ("unscanned", "pass1_queued", "awaiting_review",
                                                    "ready_for_pass_2", "failed")


def _working_on(remote_path):
    """Is a pass on this film going on right now?"""
    current = getattr(_SUP.get("supervisor"), "current", None)
    return bool(current and len(current) > 1 and current[1] == remote_path)


def set_level(wl, remote_path, tier):
    """Mutates. (ok, reason). The level a queued film starts from, until it is being made. The page is
    open on a phone and a computer at once: a level sent from the one that had not heard of the
    other's Start would leave a film, or its finished edition, under a level it was not made at."""
    item = _queue_item(wl, remote_path) or {}
    fp = item.get("fingerprint")
    if _working_on(remote_path):
        return False, "this film is already being made"
    if fp and (segmap.load(segmap.map_path(MAPS_DIR, fp))[0] or {}).get("state") == "done":
        return False, "this film is already done; another level is another edition, made by Activate"
    ok, why = worklist.set_tier(wl, remote_path, tier)
    if ok:
        # 2026-12-27: the map follows the queue item (_retier_map). A film not scanned yet has none,
        # which is no error: the work-list tier is what the scan reads when it runs.
        if item.get("plan") is not None:
            item["plan"] = plan_mod.leveled(item["plan"])
        why = "%s; %s" % (why, _retier_map(fp, tier, item.get("plan"))[1])
    return ok, why


def save_plan(remote_path, raw, restart=False, tier=None):
    """(ok, reason). Store the choices for a queued film. A film already scanned is scanned
    again with them — cheap, because every finished step is reused (resume.py) and only the
    join and the decisions are redone. A film already rendering or finished is refused.

    `restart` is Start pressed on the film's page (start_film): a film that failed is put back
    in line as well, and a title VidAngel has no filters for is refused, because there is
    nothing to start it with. A film that was PAUSED in its render (2026-12-28) carries on where
    it was when nothing about it was changed; with other switches, or at another level, it is
    scanned again as any other. Only a pass that is really going on is "already rendering".

    ANOTHER EDITION (2026-12-28; user: "the experience of expurgate should mirror the experience
    in vidangel"). On VidAngel a title's filters can be changed and the film played again as
    often as you like. Here a FINISHED film refused Start, so a second level of the same film
    (G after PG) took Remove, add, wait for the lookup, Start: four steps nothing on the page
    led to. Start on a finished film now does what those four did, and nothing they did not:
    the finished edition's map is put away whole (archive_map, as Remove does), the film is in
    line again as one never scanned, with these choices and, when `tier` is given, at that
    level. Its scan folder is kept, so the scan costs seconds. A film that was started and is not
    finished takes a new level with these choices too, and is scanned again (2026-12-29: moved
    before Start, a scan already made would be rendered under a name it was not made for). Before
    the first Start `tier` means nothing: the level is the queue's own, set from the page's menu.
    The edition already on the NAS is not touched unless the new one has the very same name."""
    plan = plan_mod.normalize(raw)
    if plan is None:
        return False, "not a set of choices"
    path = worklist.list_path(STATE_DIR)
    lx, _lwhy = lexicon.load(os.path.join(STATE_DIR, "lexicon.json"))
    again = False
    with _LOCK:
        wl, _why = worklist.load(path)
        item = _queue_item(wl, remote_path)
        if item is None:
            return False, "not queued"
        # A page from before 2026-12-29 sends every row it shows; ours only what he moved.
        plan = plan_mod.saved(plan, lx, tier if tier in segmap.TIERS else item.get("tier") or "PG")
        if restart and _working_on(remote_path) and not worklist.active(item):
            return False, "it is still being stopped; try again in a moment"
        if restart and item.get("plan") is None and item.get("decide") in ("none", "checking"):
            return False, ("still looking this title up"
                           if item.get("decide") == "checking"
                           else item.get("refused") or "there are no filters for this title")
        fp = item.get("fingerprint")
        moved = item.get("plan") is not None and tier in segmap.TIERS and tier != item.get("tier")
        if moved and _working_on(remote_path):
            return False, "this film is already being made"
        if fp:
            mpath = segmap.map_path(MAPS_DIR, fp)
            sm, _mwhy = segmap.load(mpath)
            state = (sm or {}).get("state")
            working = _working_on(remote_path)
            stopped = bool(sm) and not working and state in runners.RUNNING_TO_QUEUED
            if stopped:
                state = sm["state"] = runners.RUNNING_TO_QUEUED[state]
            # The level a scan was made at is the map's own unless the menu has moved it since.
            carry_on = (restart and state in worklist.PASS2_READY and plan == item.get("plan")
                        and (sm.get("scanned_tier") or sm.get("tier")) == (tier if moved else item.get("tier")))
            if sm and state == "done" and restart:
                if tier is not None and tier not in segmap.TIERS:
                    return False, "unknown tier %r" % tier
                again = True
            elif sm and (state not in ("unscanned", "pass1_queued", "awaiting_review",
                                       "ready_for_pass_2", "pass2_queued", "failed")
                         or (working and state in worklist.PASS2_READY)):
                # Its map says "ready" while the film is fetched for the render, and the pass
                # holds its own copy of that map: choices saved now would be written over.
                return False, "this film is already %s" % (
                    "being made" if working else state.replace("_", " "))
            if carry_on:
                segmap.save(sm, mpath)
            elif sm and state in ("awaiting_review", "ready_for_pass_2", "pass2_queued"):
                for st in ("ready_for_pass_2", "awaiting_review"):
                    segmap.set_state(sm, st, "choices changed")
                ok, why = segmap.set_state(sm, "pass1_queued", "choices changed")
                if not ok:
                    return False, why
                segmap.save(sm, mpath)
            elif sm and state == "failed" and restart:
                ok, why = segmap.set_state(sm, "pass1_queued", "started again")
                if not ok:
                    return False, why
                segmap.save(sm, mpath)
            elif stopped:
                segmap.save(sm, mpath)
        ok, why = worklist.set_plan(wl, remote_path, plan)
        if ok and again:
            # The map first: with it put away and the queue not yet saved, the film is simply
            # in line with the choices it had. The other order could leave new choices on a
            # film whose finished map still refuses them.
            ok, why = archive_map(fp)
            if ok and tier is not None:
                ok, why = worklist.set_tier(wl, remote_path, tier)
            if ok:
                why = "making another edition"
        elif ok and moved:
            ok, why = worklist.set_tier(wl, remote_path, tier)
            if ok and fp:
                _retier_map(fp, tier, plan)
        if ok:
            if restart:
                again = again or _stopped_on_an_error(remote_path)
                # A failure from before a map existed is the queue record's own (worklist.retry).
                item.pop("failed", None)
                item.pop("note", None)
                worklist.switch(wl, remote_path, True)
            worklist.save(wl, path)
    if ok and again:
        # A NEW LIFE on the queue, as for a film that is added: the steps the page shows are
        # this run's, not the finished edition's, nor those of the run that failed. That record
        # was kept until the film's own turn came, so a film started again behind another one
        # went on reading "failed", with a Start button (2026-12-28).
        forget_pipeline(remote_path)
    return ok, why


def _stopped_on_an_error(remote_path):
    """Does this film's step record end in a failure? Never true of a film being worked on."""
    sup = _SUP.get("supervisor")
    rec = sup.pipeline_for(remote_path) if sup is not None else None
    return bool((rec or _persisted_pipelines().get(remote_path) or {}).get("error"))


def start_film(remote_path, raw, arm=None, tier=None):
    """(ok, reason). ACTIVATE, in the film's own pane (decided 2026-12-29; it was Start there, beside one
    switch for the whole line at the top of the page). The page works like VidAngel's, and where VidAngel
    would play the film this starts the processing. One press does all of it: the filters as they stand
    are saved, a film that failed is put back in line, a film that is finished is put in line for
    another edition (at `tier` when one is sent: save_plan), the film is active, and the engine is on.
    Behind another film it waits for its turn. Nothing is switched on for a press that was refused.

    A film SET ASIDE (no room, a download that kept failing) gets its turn back here: switching
    the pipeline on does that only when it was off, so Start pressed while another film was
    being made said "started" and changed nothing."""
    ok, why = save_plan(remote_path, raw, restart=True, tier=tier)
    if not ok:
        return False, why
    sup = _SUP.get("supervisor")
    if sup is not None:
        sup.unpark([remote_path], "it was activated")
    why = (arm or _switch_on)()
    if why:
        _switch_film(remote_path, False)
        return False, why
    return True, "activated"


def _switch_on():
    """The engine works from here on. Why it does not, or None."""
    sup = supervisor()
    if not sup.start() and not sup.running():
        return sup.last_error or "the engine did not start"
    return None


def _switch_film(remote_path, on):
    """(was it on the list, is any film active now)."""
    path = worklist.list_path(STATE_DIR)
    with _LOCK:
        wl, _why = worklist.load(path)
        there = worklist.switch(wl, remote_path, on)
        if there:
            worklist.save(wl, path)
        return there, bool(worklist.lined_up(wl))


def stop_film(remote_path):
    """(ok, reason). DEACTIVATE, in the film's own pane: this film alone stops, at once, and goes on
    from where it was when it is activated again (resume.py). The others stay active and the next in line
    begins; when none is left the engine is off, and what it holds of Visionary is given back now."""
    there, others = _switch_film(remote_path, False)
    if not there:
        return False, "not queued"
    sup = _SUP.get("supervisor")
    if sup is None:
        return True, "deactivated"
    if others:
        cancel.cancel(remote_path)
        return True, "deactivated"
    sup.disarm()
    with _LOCK:
        others = worklist.lined_up(worklist.load(worklist.list_path(STATE_DIR))[0])
    if others:
        sup.start()             # activated in the moment this one was the last: it was switched off with it
    return True, "deactivated"


def switch_all(on):
    """The one switch for every film, which the page had until 2026-12-29 (/api/automation) and scripts
    still use. On: every film that was started once and is not finished. Off: none is active."""
    path = worklist.list_path(STATE_DIR)
    with _LOCK:
        wl, _why = worklist.load(path)
        maps = {f.get("fingerprint"): f for f in _maps() if f.get("fingerprint")}
        for i in wl["items"]:
            if not on or (not worklist.active(i) and worklist.next_work({"items": [i]}, maps)[0]):
                worklist.switch(wl, i.get("remote_path"), on)
        worklist.save(wl, path)


def carry_on(sup):
    """The engine has come up: the films that were active are active again, and work goes on with the one
    it was cut off in (decided 2026-12-29). With none, it stays off."""
    path = worklist.list_path(STATE_DIR)
    with _LOCK:
        wl, _why = worklist.load(path)
        if worklist.settle(wl, sup.load_maps()):
            worklist.save(wl, path)
        if not worklist.lined_up(wl):
            return False
    arm_pipeline("the engine was restarted", get=lambda: sup)
    return True


def _pipeline_view(remote_path, sm, transcript_pending, sup, plan=None, decide=None):
    """POLL-SAFE. One film's timeline as the app draws it: the live record while the supervisor holds
    it, the saved one otherwise, with the Decide step filled in from the queue record and the
    Review step from the map."""
    p = None
    if remote_path:
        p = sup.pipeline_for(remote_path) if sup else None
        if p is None:
            p = _persisted_pipelines().get(remote_path)
    v = progress.view(p, sm, transcript_pending, plan=plan, decide=decide)
    if not reading.MARK:            # nobody reads yet: a step the app does not do is in no list, not to come and not left out
        for s in v["steps"]:
            if s["key"] == "read":
                s["moot"] = True
    v["summary"] = progress.summary(v)
    return v


def short_name(name):
    """PURE. A film's name without its release tags or extension, as the page's list shows it
    (words.js shortTitle): 'Drive (2011) {edition-Theatrical} [2160p ...].mkv' -> 'Drive (2011), Theatrical'."""
    name = vidangel.spelled(name)
    if " [" in name:
        name = name[:name.index(" [")]          # and the extension with it
    else:
        base, ext = os.path.splitext(name)
        name = base if ext and len(ext) <= 5 else name
    return re.sub(r" *\{edition-([^}]*)\}", r", \1", name)


_VISIONARY = {"at": 0.0, "value": None}
VISIONARY_CACHE_SECONDS = 60


def visionary_presence(now=None, probe=None):
    """POLL-SAFE. Is Visionary on this Mac — cached for a minute, and only a bare TCP connect plus two
    directory checks when it is refreshed. LocalAngel works completely without it (user-dictated
    2026-10-07); the app uses this only to hide what would mean nothing (Pause Visionary)."""
    import time as _t
    import visionary
    now = _t.time() if now is None else now
    if _VISIONARY["value"] is None or now - _VISIONARY["at"] >= VISIONARY_CACHE_SECONDS:
        _VISIONARY["value"] = (probe or visionary.presence)()
        _VISIONARY["at"] = now
    return dict(_VISIONARY["value"])


def settings_path():
    """The settings file under THIS module's STATE_DIR, read at call time so tests redirect it."""
    return settings_mod.path_for(STATE_DIR)


def apply_settings(body, sup):
    """Write the known keys of `body`, then act on what changed. (status, payload).

    "Pause Visionary while working" acts at once on a pass in flight: off gives the lease back now,
    on takes it now — otherwise the switch would only bite at the next renewal, up to 450 s later."""
    if not isinstance(body, dict):
        return 400, {"ok": False, "reason": "expected a JSON object"}
    if "movie_folders" in body or "show_folders" in body:
        return 400, {"ok": False, "reason": "the library's folders are changed one at a time, through /api/folders"}
    before = settings_mod.get_settings(settings_path())
    new = settings_mod.set_settings(body, settings_path())
    if sup is not None and before["yield_to_visionary"] != new["yield_to_visionary"]:
        if new["yield_to_visionary"]:
            sup.lease_now()
        else:
            sup.release_now("Pause Visionary switched off in Settings")
    return 200, {"ok": True, "settings": new}


def preflight_view():
    """NOT POLL-SAFE (about a second: it runs the tools). The Setup section's checks, on request."""
    import preflight
    checks = preflight.run_all()
    hard_ok, n_fail, n_warn = preflight.summarize(checks)
    return {"hard_ok": hard_ok, "failed": n_fail, "warned": n_warn, "checks": checks}


def arm_pipeline(why, get=None):
    """Activate the pipeline for work Adam just asked for. True when it is armed afterwards.

    THE PIPELINE NOW SWITCHES ITSELF OFF once nothing mechanical is left (runners.auto_stop,
    user-dictated 2026-10-07), so the moment a review is sent to render, the runner is usually off.
    "Send to render" that then did nothing until Activate was pressed would be the decorative button
    this codebase keeps warning about — so sending to render (and retrying a failed scan) arms it."""
    sup = (get or supervisor)()
    # ALWAYS start(), never "already armed? done": start() takes the supervisor's lock, the same one
    # its switch-off decision holds, so it is ordered against it — an unlocked armed() read could say
    # yes a moment before the runner switched off over the film just sent (review 2026-10-07).
    # start() is idempotent and returns False for a runner that is already working.
    if sup.start():
        _record_event("activated", {"why": why})
    return sup.armed()


# AT WHICH LEVELS A FILM WAS MADE (2026-12-29). Its map knows the last edition alone, and one can come
# from beside the queue or be taken away by hand, so the film's own folder on the NAS says it. A poll never waits
# for that: it is told what is held, and a look that is due starts behind it.
_BESIDE = {}                    # {remote_path: {"made": the map's note then, "tried": when, "levels": [...]}}
_BESIDE_LOCK = threading.Lock()


def _look_beside(due):
    """{remote_path: where the file is today}: one listing of their folders, and of the one finished films go to when
    one is chosen. What did not answer keeps what it had."""
    also = folders.chosen("finished", settings_path())
    try:
        got = _list_folders(sorted({os.path.dirname(p) for p in due.values()} | set(also)))
    except Exception:  # noqa: BLE001 — no NAS now; the next look is due as always
        return
    with _BESIDE_LOCK:
        for name, path in due.items():
            seen = [got.get(f) for f in dict.fromkeys([os.path.dirname(path)] + also)]
            if None not in seen and name in _BESIDE:
                _BESIDE[name]["levels"] = catalog.editions([n for rows in seen for n, is_dir in rows if not is_dir], os.path.basename(path))


def _name_editions(rows, items):
    """Mutates: "editions" on every film's row that is not being made, the levels it was made at, mildest first. One that
    waits to be made has them too: it was put up again, or its map is a new one (2026-12-30)."""
    now, due, where = time.time(), {}, {i.get("remote_path"): worklist.nas_path(i) for i in items}
    with _BESIDE_LOCK:
        for r in rows:
            done = r.get("state") == "done"
            if not done and (r.get("active") or str(r.get("state")).endswith("_running")):
                continue
            made, path = (r.get("state_detail") or "") if done else "", where.get(r.get("remote_path"))
            held = _BESIDE.get(r.get("remote_path"))
            if path and DECIDE_LOOKUPS["on"]:
                if held is None or held["made"] != made:         # another edition since: what was seen is older
                    held = _BESIDE[r["remote_path"]] = {"made": made, "tried": None, "levels": []}
                if held["tried"] is None or not 0 <= now - held["tried"] <= catalog.LIBRARY_S:
                    held["tried"] = now
                    due[r["remote_path"]] = path
            last = made[len("rendered "):] if made.startswith("rendered ") else ""
            r["editions"] = list((held or {}).get("levels") or catalog.level_of(last))
        for gone in set(_BESIDE) - set(where):
            del _BESIDE[gone]
    if due:
        threading.Thread(target=_look_beside, args=(due,), daemon=True, name="editions").start()


_THERE = {}                     # {remote_path: {"tried": when, "here": was the file seen since}}


def _look_for(due):
    """Is the file that was not found on the NAS there now? One listing of each one's folder."""
    try:
        got = _list_folders(sorted({os.path.dirname(p) for p in due.values()}))
    except Exception:  # noqa: BLE001 — no NAS now; the next look is due as always
        return
    with _BESIDE_LOCK:
        for name, path in due.items():
            rows = got.get(os.path.dirname(path))
            if rows is not None and name in _THERE:
                _THERE[name]["here"] = any(n == os.path.basename(path) for n, is_dir in rows if not is_dir)


def _cannot_start(items, now=None, free=None):
    """{remote_path: why}: the films that activating would only set aside again, for what they lacked the
    last time ("lacks", runners._set_aside): the page has this in the button's place, and the button again
    once there is room, or the file is back. The disk is asked each time. The NAS never by a poll: a look
    that is due starts behind it."""
    now, out, due = time.time() if now is None else now, {}, {}
    with _BESIDE_LOCK:
        for i in items:
            name, lacks = i.get("remote_path"), i.get("lacks") or {}
            if lacks.get("room"):
                free = diskroom.free_gb(getattr(_SUP["supervisor"], "scratch", runners.SCRATCH)) if free is None else free
                ok, why = diskroom.verdict(free, lacks["room"].get("size"), lacks["room"].get("held") or 0.0,
                                            lacks["room"].get("picture"))
                if not ok:
                    out[name] = why
            if not lacks.get("file"):
                _THERE.pop(name, None)
                continue
            seen = _THERE.setdefault(name, {"tried": None, "here": False})
            if not seen["here"]:
                out[name] = "its file is not on the NAS"
            if DECIDE_LOOKUPS["on"] and (seen["tried"] is None or not 0 <= now - seen["tried"] <= catalog.LIBRARY_S):
                seen["tried"] = now
                due[name] = worklist.nas_path(i)
        for gone in set(_THERE) - {i.get("remote_path") for i in items}:
            del _THERE[gone]
    if due:
        threading.Thread(target=_look_for, args=(due,), daemon=True, name="files").start()
    return out


def at_work(automation, rows):
    """PURE. What the engine is doing at this moment in four pieces, {"film", "step", "count", "path"}, or
    None while nothing is: the page's header keeps the count in sight where the line is too long for it,
    and leads to the film's pane. Between two films it is the one whose turn comes."""
    if not (automation.get("running") and automation.get("enabled")) or automation.get("ai_paused"):
        return None
    active, current = [r for r in rows if r.get("active")], automation.get("current") or (None, None)
    row = next((r for r in active if r.get("remote_path") == current[1]), None)
    step, count = "starting", None
    if row:
        pipe = row.get("pipeline") or {}
        step, count = progress.how_far(pipe) if pipe.get("steps") else (pipe.get("summary") or step, None)
    row = row or next((r for r in active if not r.get("after")), None)
    if row is None:
        return None
    return {"film": short_name(row.get("title") or os.path.basename(row.get("remote_path") or "")),
            "step": step if step[1:2].isupper() else step[:1].lower() + step[1:],
            "count": count, "path": row.get("remote_path")}


def status_line(automation, rows):
    """PURE. The one line of the page's header: what is being done at this moment, and "" while no film is
    active (decided 2026-12-29: each film's own pane says why it is not being made, and has the button)."""
    if not any(r.get("active") for r in rows):
        return ""
    if automation.get("ai_paused"):
        # Said INSTEAD of "Drive: ...": the work is frozen, and a sentence that names a film
        # beside a bar that does not move reads as a hang (review 2026-12-27).
        return ("Paused while a local AI chat is open on this machine. "
                "It carries on by itself when the chat ends.")
    now = at_work(automation, rows)
    if now:
        return "%s: %s%s" % (now["film"], now["step"], ", %s" % now["count"] if now["count"] else "")
    if not automation.get("running") and automation.get("last_error"):
        return "The engine is off: %s" % automation["last_error"]
    return ""


def state_answer():
    """What GET /api/state answers: the queue, the runner and the settings, a few KB. Until
    2026-12-28 it carried the selected film's every moment for review screens that were gone:
    MEASURED, 600 KB of a 606 KB answer, on every poll."""
    state = build_state()
    state["events"] = _SUP["events"][-25:]
    return state


def build_state():
    """PURE-ish. What the page draws (state_answer adds the work list and the log).

    THE QUEUE IS THE WORKLIST, not the set of segment maps, and getting that backwards made the
    "add a film" control appear to do nothing. A film has no map until Pass 1 has scanned it, so a
    queue built from maps shows an added film only after the very step the user was queueing it
    for — and in the meantime the row they just created is simply absent, which reads as a failed
    click rather than as work waiting to start.

    Maps are joined on where they exist, because that is where the progress lives. A map with no
    worklist entry is still listed: a film can be removed from the queue while its map survives,
    and dropping it here would hide a review somebody has already done."""
    films = _maps()
    by_fp = {f.get("fingerprint"): f for f in films if f.get("fingerprint")}
    wl, _why = worklist.load(worklist.list_path(STATE_DIR))

    rows, claimed = [], set()
    cannot = _cannot_start(wl.get("items") or [])
    for item in (wl.get("items") or []):
        fp = item.get("fingerprint")
        sm = by_fp.get(fp)
        if sm:
            claimed.add(fp)
            row = _film_row(sm)
        else:
            row = {"fingerprint": fp, "source_name": os.path.basename(item.get("remote_path") or ""),
                   "title": vidangel.spelled(os.path.basename(item.get("remote_path") or "")),
                   "state": "unscanned", "state_detail": "", "tier": item.get("tier") or "PG",
                   "counts": {}}
        row["remote_path"] = item.get("remote_path")
        # The choices made before the scan (plan.py), and whether the film is waiting for them.
        row["plan"] = item.get("plan")
        row["decide"] = item.get("decide")
        # Still being asked about because VidAngel has not answered (record_decide).
        row["unreached"] = bool(item.get("unreached")) and item.get("decide") == "checking"
        row["reading"] = item.get("remote_path") in _READING      # the page asks for the counts again when it is over
        row["needs_decision"] = bool(worklist.needs_decision(item)
                                     and row.get("state") in worklist.PASS1_READY)
        # VidAngel has no filters for it: not scanned, and the film's page says so.
        row["unavailable"] = bool(worklist.unavailable(item)
                                  and row.get("state") in worklist.PASS1_READY)
        row["refused"] = item.get("refused") if row["unavailable"] else None
        row["active"] = worklist.active(item)
        row["cannot"] = cannot.get(item.get("remote_path"))
        # A SCAN THAT FAILED BEFORE A MAP EXISTED keeps its failure on the work-list item
        # (worklist.state_of). Drawn as `unscanned` it read as queued — and counted as waiting, so
        # the header said "Starting the next film." over a film that would never start (2026-10-06).
        if not sm and item.get("failed"):
            row["state"] = "failed"
            row.setdefault("note", item["failed"])
        # The scan's own error text. It lives on the worklist item because a film that failed
        # before producing a map has nowhere else to keep it, and "failed" with no reason is a
        # dead end for anyone trying to fix it.
        if item.get("note"):
            row["note"] = item["note"]
        rows.append(row)
    for f in films:
        if f.get("fingerprint") not in claimed:
            rows.append(_film_row(f))

    _name_editions(rows, wl.get("items") or [])
    # "Starts after Drive": the film before each one in the order the runner takes them.
    before, by_path = None, {r.get("remote_path"): r for r in rows}
    for item in worklist.lined_up(wl):
        row = by_path[item.get("remote_path")]
        row["after"], before = before, short_name(row.get("title") or "")

    # THE RUNNER, so the app can both start it and see what it is doing. The supervisor is read
    # from _SUP directly rather than through supervisor(), because that accessor CREATES one and a
    # poll must never do that — creating is cheap but it is still a side effect on a read path.
    sup = _SUP["supervisor"]
    for r in rows:
        r["pipeline"] = _pipeline_view(r.get("remote_path"), by_fp.get(r.get("fingerprint")),
                                       bool(r.get("transcript_pending")), sup,
                                       r.get("plan"), r.get("decide"))
    wl_items = wl.get("items") or []
    automation = {
        "running": bool(sup and sup.running()),
        # ARMED: running and not asked to stop. Visionary prefers this over `running` when deciding
        # whether to keep yielding (2026-10-06), because `running` stays true after Deactivate
        # until the current pass ends.
        "enabled": bool(sup and sup.armed()),
        "lease": sup.lease_state if sup else None,
        # Why it is off, when it switched itself off (runners auto_stop) — with what is left for a
        # person counted NOW, not when it stopped: films get reviewed and removed while it is off.
        "stopped": (dict(sup.stopped_because,
                         left=runners.waiting_on_people(wl, by_fp, sup.parked()))
                    if (sup and sup.stopped_because) else None),
        "current": list(sup.current) if (sup and sup.current) else None,
        "last_error": sup.last_error if sup else None,
        # Frozen for a local AI session (runners.AiSessionPause, 2026-12-26) — the app shows it in
        # the header so "why is nothing moving" has an answer while a chat holds the GPU.
        "ai_paused": bool(sup and sup.ai_paused),
        # What the runner would actually find to do: the active films it has not scanned yet.
        "queued": len(wl_items),
        "waiting": sum(1 for i in worklist.lined_up(wl)
                       if worklist.next_work({"items": [i]}, by_fp)[0] == "pass1"),
        # Films waiting for a PERSON before anything is processed.
        "undecided": sum(1 for i in wl_items
                         if not (i.get("failed") and not by_fp.get(i.get("fingerprint")))
                         and worklist.needs_decision(i)
                         and (by_fp.get(i.get("fingerprint")) or {}).get("state")
                         in (None, "unscanned", "pass1_queued")),
    }
    return {
        "status": "idle" if not rows else "ready",
        "status_line": status_line(automation, rows),
        "at_work": at_work(automation, rows),
        # Settings, validated (a hand-edited wrong type must never reach the app's decoder), and what
        # the stream gate last saw — cached by the gate itself, because the poll never touches the NAS.
        "settings": settings_mod.get_settings(settings_path()),
        "plex": streamgate.last(),
        "visionary": visionary_presence(),
        # How far Magnet's rename record has been followed, and what (if anything) stops the
        # reader. Read from its own small file: the poll never touches the NAS.
        "renames": renames.view(STATE_DIR),
        # VidAngel's lists kept here: how many, and when it was last asked. None where nothing keeps.
        "backup": _BACKUP["it"].status() if _BACKUP["it"] else None,
        "automation": automation,
        "queue": rows,
        "max_queue": versions.MAX_QUEUE,
    }


class Listener(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        # A phone that is put away drops its connection mid-question: not worth twenty lines in the log.
        if not isinstance(sys.exc_info()[1], ConnectionError):
            ThreadingHTTPServer.handle_error(self, request, client_address)


class Handler(BaseHTTPRequestHandler):
    # ONE REQUEST A CONNECTION (2026-12-29), which is what HTTP/1.0 means to the library. With 1.1 the
    # connection was kept, and what a refused request carried was still on it: read as the next request,
    # which then came from this machine and was let in. The relay hands everybody's requests over on the
    # connections it has, so one visitor's leftovers were answered before the next one's question. Never
    # back to 1.1; opening a connection from the relay to here costs nothing.
    protocol_version = "HTTP/1.0"
    # What a caller may stay silent for in the middle of a request, in seconds; without one a phone that
    # went out of reach there held its thread for as long as the engine ran.
    timeout = 60

    def log_message(self, fmt, *args):
        pass                                # the poll would otherwise write a line every 1.5 s

    def _why_not(self):
        return why_not((self.client_address or ("",))[0], self.headers, self.command, self.path,
                       read_remote_token())

    def _drop_the_rest(self):
        """Read and forget what a refused request carries, some of it and not for long: a connection closed
        with something unread on it is cut off, and the answer is lost with it."""
        try:
            left = min(int(self.headers.get("Content-Length") or 0), 1 << 20)
            self.connection.settimeout(2)
            while left > 0:
                piece = self.rfile.read1(min(left, 65536))
                if not piece:
                    break
                left -= len(piece)
        except (ValueError, OSError):
            pass

    def _page(self):
        """The web page and its files. A page kept by the browser is asked about each time and
        sent again only when it changed, so a deploy shows at the next look."""
        got = webfront.page_file(self.path)
        if not got:
            self._json({"error": "not found"}, 404)
            return
        body, ctype, tag = got
        known = self.headers.get("If-None-Match") == tag
        self.send_response(304 if known else 200)
        for name, value in webfront.PAGE_HEADERS:
            self.send_header(name, value)
        self.send_header("Cache-Control", "no-cache")
        self.send_header("ETag", tag)
        self._body(b"" if known else body, ctype)

    def _body(self, body, ctype):
        """The last headers and the answer itself, squeezed for a caller that takes that."""
        small = webfront.squeezed(body, self.headers.get("Accept-Encoding"))
        self.send_header("Content-Type", ctype)
        self.send_header("Vary", "Accept-Encoding")
        if small is not None:
            self.send_header("Content-Encoding", "gzip")
            body = small
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _poster(self):
        """A small poster of something in the library, out of Plex by way of the engine (posters.py)."""
        from urllib.parse import parse_qs, urlparse
        of = (parse_qs(urlparse(self.path).query).get("of") or [""])[0]
        got = posters.picture(of, os.path.join(STATE_DIR, "posters"), catalog.plex_rated(_ratings_path()))
        if got is None:
            self._json({"error": "no such picture"}, 404)
            return
        self.send_response(200)
        self.send_header("Cache-Control", "private, max-age=2592000, immutable")      # its address changes with it
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Type", got[1])
        self.send_header("Content-Length", str(len(got[0])))
        self.end_headers()
        self.wfile.write(got[0])

    def _json(self, payload, code=200):
        self.send_response(code)
        self.send_header("Cache-Control", "no-store")
        self._body(json.dumps(webfront.plainly(payload)).encode(), "application/json")

    def do_GET(self):
        why = self._why_not()
        if why:
            if self.path.startswith("/api/"):
                self._json({"error": why}, 403)
            else:
                self.send_response(403)
                self._body(webfront.refused_page(why), webfront.TYPES[".html"])
            return
        if self.path.startswith("/api/state"):
            self._json(state_answer())
        elif self.path.startswith("/api/poster"):
            self._poster()
        elif self.path.startswith("/api/settings"):
            self._json({"settings": settings_mod.get_settings(settings_path()),
                        "defaults": settings_mod.DEFAULT_SETTINGS})
        elif self.path.startswith("/api/plan"):
            # The choices for one film, before it is downloaded. Not part of the poll: it may ask
            # VidAngel (cached on disk afterwards).
            from urllib.parse import parse_qs, urlparse
            q = parse_qs(urlparse(self.path).query)
            rpath = (q.get("path") or [""])[0].strip()
            if not rpath:
                self._json({"ok": False, "reason": "no path"}, 400)
                return
            view = plan_view(rpath, tier=(q.get("tier") or [""])[0].strip() or None)
            if view.get("queued") and record_decide(rpath, view) == "checking":
                resolve_decide_async(rpath)
            self._json(view)
        elif self.path.startswith("/api/catalog"):
            # VidAngel's pages, each title marked. Not part of the poll: it asks VidAngel and the NAS.
            from urllib.parse import parse_qs, urlparse
            q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            self._json(*catalog_get(q))
        elif self.path.startswith("/api/folders"):
            self._json(folders_view())
        elif self.path.startswith("/api/preflight"):
            self._json(preflight_view())
        elif self.path.startswith("/healthz"):
            self._json({"ok": True, "service": "discretion", "web": webfront.version()})
        elif self.path.startswith("/api/"):
            self._json({"error": "not found"}, 404)
        else:
            self._page()

    def do_POST(self):
        why = self._why_not()
        if why:
            self._drop_the_rest()
            self._json({"error": why}, 403)
            return
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n < 0:
                raise ValueError("a length below nothing")
            body = json.loads(self.rfile.read(n) or b"{}")
        except (ValueError, TypeError):
            self._json({"error": "bad json"}, 400)
            return

        if self.path.startswith("/api/plan"):
            rpath = (body.get("remote_path") or "").strip()
            ok, why = save_plan(rpath, body.get("plan"))
            self._json({"ok": ok, "reason": why, "plan": plan_view(rpath) if ok else None},
                       200 if ok else 400)
        elif self.path.startswith("/api/start"):
            rpath = (body.get("remote_path") or "").strip()
            ok, why = start_film(rpath, body.get("plan"),
                                 tier=(body.get("tier") or "").strip() or None)
            self._json({"ok": ok, "reason": why}, 200 if ok else 400)
        elif self.path.startswith("/api/stop"):
            ok, why = stop_film((body.get("remote_path") or "").strip())
            self._json({"ok": ok, "reason": why}, 200 if ok else 400)
        elif self.path.startswith("/api/queue"):
            action = (body.get("action") or "").strip()
            path = worklist.list_path(STATE_DIR)
            with _LOCK:
                wl, _why = worklist.load(path)
                if action == "add":
                    ok, why = worklist.add(wl, (body.get("remote_path") or "").strip(),
                                           body.get("tier") or "PG")
                    if ok:
                        # A NEW LIFE on the queue: whatever an earlier run recorded for this
                        # path is not what this one has done.
                        forget_pipeline((body.get("remote_path") or "").strip())
                    if ok and DECIDE_LOOKUPS["on"]:
                        # HELD until VidAngel has been asked (resolve_decide_async below): Activate
                        # pressed in the second the lookup takes must not start it without a list.
                        worklist.set_decide(wl, (body.get("remote_path") or "").strip(), "checking")
                elif action == "remove":
                    rpath = (body.get("remote_path") or "").strip() or None
                    fp_gone = (body.get("fingerprint") or "").strip() or None
                    gone = [i.get("remote_path") for i in (wl.get("items") or [])
                            if (fp_gone and i.get("fingerprint") == fp_gone)
                            or (rpath and i.get("remote_path") == rpath)]
                    ok, why, _touched = remove_film(wl, fp_gone, rpath)
                    if ok:
                        for g in gone:
                            forget_pipeline(g)
                    if ok:
                        # OFF THE QUEUE ON DISK FIRST: a pass that is stopped asks the queue
                        # whether it was paused or removed, and must not be told "paused".
                        worklist.save(wl, path)
                        stopped, swhy = cancel_in_flight(
                            rpath, (body.get("source_name") or "").strip() or None,
                            _SUP.get("supervisor"))
                        if stopped:
                            why = "%s; %s" % (why, swhy)
                        else:
                            # Nothing is working on it to clear up what it had sent.
                            threading.Thread(target=supervisor().clear_stages, daemon=True).start()
                elif action == "tier":
                    ok, why = set_level(wl, (body.get("remote_path") or "").strip(), body.get("tier") or "PG")
                elif action == "retry":
                    ok, why = worklist.retry(wl, (body.get("remote_path") or "").strip())
                    if ok:
                        worklist.switch(wl, (body.get("remote_path") or "").strip(), True)
                else:
                    ok, why = False, "unknown action %r" % action
                if ok:
                    worklist.save(wl, path)
            if ok and action == "retry":
                arm_pipeline("failed scan retried")
            if ok and action == "add":
                resolve_decide_async((body.get("remote_path") or "").strip())
            self._json({"ok": ok, "reason": why}, 200 if ok else 400)
        elif self.path.startswith("/api/settings"):
            code, payload = apply_settings(body, _SUP["supervisor"])
            self._json(payload, code)
        elif self.path.startswith("/api/automation"):
            # Arming STARTS the supervisor; disarming STOPS THE WORK NOW (2026-10-07) — the pass is
            # cancelled and continues from where it stopped on the next Activate (resume.py).
            want = bool(body.get("enabled"))
            sup = supervisor()
            switch_all(want)
            if want:
                started = sup.start()
                self._json({"ok": True, "running": sup.running(), "started": started})
            else:
                # The worker finishes its current item, but the Visionary lease goes back NOW
                # (user-dictated 2026-10-06: Visionary pauses only while LocalAngel is activated).
                sup.disarm()
                self._json({"ok": True, "running": sup.running(), "enabled": sup.armed(),
                            "reason": "stopping the work in progress; Activate continues it"})
        elif self.path.startswith("/api/library"):
            self._json(*_library_action(body))
        elif self.path.startswith("/api/folders"):
            self._json(*folders_action(body))
        else:
            self._json({"error": "not found"}, 404)


# The browsed listing, kept in memory between calls. NOT on the poll path and never rebuilt by one:
# /api/state must never touch the NAS, because a cold cache during an outage would hang every poll
# for the duration of the outage — which Visionary live-caught and this server's own module
# docstring warns about. The browse is an explicit user action, so it is allowed to be slow and
# allowed to fail.
_LIBRARY = {"path": None, "rows": [], "error": None}

VIDEO_EXT = (".mkv", ".mp4", ".m4v", ".ts", ".mov")


def _none_chosen(kind):
    """The library browse where Settings has no folder of this kind."""
    _LIBRARY.update({"path": None, "rows": [], "error": folders.NONE[kind]})
    return dict(_LIBRARY), 200


def _library_action(body):
    """Browse a remote directory so a film can be added to the queue. (payload, status).

    THE APP COULD NOT ADD A FILM TO ITS OWN QUEUE before this existed. worklist enforced a five-slot
    limit, /api/queue accepted add/remove/tier, and nothing in the UI called any of it — so the
    queue card displayed a queue there was no way to populate, which is the whole tool.

    Directories are returned alongside files so the caller can walk down into a library rather than
    having to know the full path of a film in advance."""
    action = (body.get("action") or "browse").strip()
    if action == "cached":
        return {"path": _LIBRARY["path"], "rows": _LIBRARY["rows"],
                "error": _LIBRARY["error"]}, 200
    if (body.get("mode") or "movies").strip() == "tv":
        return _library_tv(body)
    path = (body.get("path") or "").strip() or "".join(folders.chosen("movies", settings_path())[:1])
    if not path:
        return _none_chosen("movies")
    try:
        out = _folder_rows(path)
        if catalog.entry(path)["year"] is None:         # a title's own folder shows its files
            out = _told_mild(out, "movie")
    except Exception as e:
        why = "That folder could not be read (%s). Try it again." % _nas_said(e)
        _LIBRARY.update({"path": path, "rows": [], "error": why})
        return {"path": path, "rows": [], "error": why}, 200
    _LIBRARY.update({"path": path, "rows": out, "error": None})
    return {"path": path, "rows": out, "error": None}, 200


def _nas_said(e):
    """What went wrong with the NAS, without what one signs in to it with. (Its addresses: webfront.plainly.)"""
    import transfer
    said, login = str(e)[:240] or type(e).__name__, transfer.ftp_settings()
    for secret in (login["passwd"], login["user"]):
        said = said.replace(secret, "...") if secret else said
    return said


def folders_view():
    """GET /api/folders: where the library is (engine/folders.py), each folder with what the last look at it said."""
    return dict(folders.view(_library(), settings_path()), ok=True)


def folders_action(body):
    """(payload, status) for POST /api/folders. "browse" lists the folders in one; "add" and "remove" change one list,
    and the answer is what stands afterwards, with a new folder read already."""
    kind, action, path = body.get("kind"), body.get("action"), body.get("path")
    if not isinstance(path, str) or not path.strip():
        return {"ok": False, "reason": "No folder was named."}, 400
    if action == "browse":
        return folders.browse(path), 200
    why = folders.change(kind, action, path, settings_path())
    return ({"ok": False, "reason": why}, 400) if why else (folders_view(), 200)


def _told_mild(rows, kind):
    """`rows` with "mild" on each title that is G or PG itself (catalog.shown): the panel leaves it out until somebody
    looks for it by name. The kept copy tells, and Plex's last answer for what VidAngel does not know, so nobody is
    asked; where neither can, nothing is left out."""
    try:
        gone = catalog.unshown(rows, vabackup.known(vabackup.beside(vidangel.DEFAULT_CACHE), kind), catalog.plex_rated(_ratings_path())[kind])
    except Exception:  # noqa: BLE001
        return rows
    return [dict(r, mild=True) if r["path"] in gone else r for r in rows]


def _folder_rows(path):
    """The folders and films in one NAS folder, folders first. Raises when it cannot be read."""
    import transfer
    # A QUICK PROBE (under transfer.LOGIN_TRIP_MIN): while the NAS is overloaded the browse is
    # refused at once with the reason, instead of holding this request for a three-minute login.
    ftp = transfer.connect(timeout=10)
    try:
        rows = folders.listed(ftp, path)
    finally:
        try:
            ftp.quit()
        except Exception:
            pass
    out = []
    for name, size, is_dir in rows:
        if folders.hidden(name):
            continue                       # ._ resource forks, dotfiles and the NAS's own are never media
        if is_dir and name == transfer.STAGE_DIR:
            continue                       # uploads in flight, never a library
        if not is_dir and (not name.lower().endswith(VIDEO_EXT) or worklist.made_here(name)):
            continue
        out.append({"name": transfer.display_name(name), "size": int(size or 0), "dir": bool(is_dir),
                    "path": path.rstrip("/") + "/" + name})
    out.sort(key=lambda r: (not r["dir"], r["name"].lower()))
    return out


# VIDANGEL'S PAGES (2026-12-28; engine/catalog.py says what they are for and what each mark means).
_CATALOG_LOCK = threading.Lock()


def _list_folders(roots):
    """{folder: [(name, is_dir)], or None where that one did not answer}. Raises with no NAS."""
    import transfer
    ftp = transfer.connect(timeout=10)
    try:
        out = {}
        for root in roots:
            try:
                out[root] = [(name, is_dir) for name, _size, is_dir in folders.listed(ftp, root)]
            except Exception:  # noqa: BLE001 — one volume away; the others still answer
                out[root] = None
        return out
    finally:
        try:
            ftp.quit()
        except Exception:
            pass


def _files_in(folder):
    try:
        return _folder_rows(folder)
    except Exception:  # noqa: BLE001 — None is "could not be read", and the page says so
        return None


def _library():
    """What is in his film and show folders (catalog.library)."""
    with _CATALOG_LOCK:         # two at once must not list the NAS twice
        return catalog.library(os.path.join(STATE_DIR, "library.json"), _list_folders,
                               *(folders.chosen(kind, settings_path()) for kind in ("movies", "shows")))


def _owned():
    lib = _library()
    return lib["movies"], lib["shows"]


def catalog_get(q):
    """(payload, status) for GET /api/catalog. `page` is one of these."""
    import series
    page = q.get("page")
    if page not in ("home", "titles", "search", "title", "related", "filters", "library"):
        return {"ok": False, "reason": "no such page"}, 400
    if page == "filters":       # nothing in it is marked: the NAS is not asked
        return catalog.filters(q.get("id")), 200
    lib = _library()
    wl, _why = worklist.load(worklist.list_path(STATE_DIR))
    queue = {worklist.nas_path(i): i["remote_path"] for i in wl.get("items") or [] if i.get("remote_path")}
    kind = q.get("kind") or None
    if page == "home":
        catalog.gather_soon()
        out = catalog.home(kind, lib, queue, ratings=q.get("ratings"))
    elif page == "titles":
        out = catalog.titles(lib, queue, kind=kind, genre=q.get("genre"), order=q.get("order"),
                             ratings=q.get("ratings"), offset=q.get("offset") or 0)
    elif page == "library":
        catalog.gather_soon()
        copy = vabackup.beside(vidangel.DEFAULT_CACHE)
        out = {"ok": True, "works": catalog.owned(lib, queue, {k: vabackup.known(copy, k) for k in catalog.KINDS},
                                                  catalog.plex_rated(_ratings_path()), catalog.looks())}
    elif page == "search":
        out = catalog.search(q.get("q"), lib, queue)
    elif page == "related":
        out = catalog.related(q.get("id"), lib, queue)
    else:
        out = catalog.title(kind, q.get("slug"), lib, queue, episodes=series.list_episodes, files=_files_in)
    if page != "library":
        works = [w for r in out.get("rows") or [] for w in r["works"]] + list(out.get("works") or []) + ([out["title"]] if out.get("title") else [])
        if any(w.get("path") and not w.get("poster") for w in works):
            catalog.lend(works, catalog.plex_rated(_ratings_path()))
    # Why the marks may be old or missing, for the page to say.
    return dict(out, library_error=lib.get("error"), no_folders=not lib.get("folders")), 200


def _library_tv(body):
    """TV browse (2026-12-26, Visionary parity): the same queue endpoint the movie browse uses,
    listing series instead of directories. No path -> the show list across every configured TV
    root; a path -> that show's episodes, each row carrying its FULL remote file path (the thing
    the worklist queues — the episode's exact path is its retrieval and its send-back location,
    so no learned dir map is involved) plus the "S03E07" key the row is drawn with.

    The outage distinction series.py keeps is preserved here, and it is load-bearing: its
    list_series() answers [] both for an unreachable NAS and for a genuinely empty root, so the
    show list probes the connection FIRST and reports the failure, while list_episodes() (which
    returns None for unreadable, [] for empty) needs no probe — an unreadable show says so
    instead of rendering an empty show during exactly the moments FTP is least likely to answer.

    Rows keep the movie shape (name/size/dir/path); "ep" is there besides. This whole branch runs only
    on an explicit browse, never from /api/state."""
    path, away = (body.get("path") or "").strip(), None
    try:
        import series
        import transfer
        if not path:
            if not series.tv_roots():
                return _none_chosen("shows")
            ftp = transfer.connect(timeout=10)
            try:
                ftp.quit()
            except Exception:
                pass
            names = series.list_series()
            roots = series.tv_roots()
            rows = _told_mild([{"name": transfer.display_name(n), "size": 0, "dir": True,
                                "path": series.show_path(n)} for n in names], "show")
            out_path = roots[0]
            if series.UNREAD:
                away = "%s did not answer, so shows may be missing here. Try it again." % " and ".join(series.UNREAD)
        else:
            show = path.rstrip("/").rsplit("/", 1)[-1]
            eps = series.list_episodes(show)
            if eps is None:
                err = "That show's folder could not be read. Try it again."
                _LIBRARY.update({"path": path, "rows": [], "error": err})
                return {"path": path, "rows": [], "error": err}, 200
            rows = [{"name": transfer.display_name(e["name"]), "size": 0, "dir": False,
                     "path": e["path"], "ep": e["ep"]} for e in eps]
            out_path = path
    except Exception as e:
        why = "The shows could not be read (%s). Try it again." % _nas_said(e)
        _LIBRARY.update({"path": path or None, "rows": [], "error": why})
        return {"path": path, "rows": [], "error": why}, 200
    _LIBRARY.update({"path": out_path, "rows": rows, "error": away})
    return {"path": out_path, "rows": rows, "error": away}, 200


_BACKUP = {"it": None}


def start_backup():
    """VidAngel's lists are kept here as well (vabackup). Only the real server does it, on a thread
    of its own: neither a film nor an AI session stops it, it waits for the network and little else."""
    it = _BACKUP["it"] = vabackup.Backup(vabackup.beside(vidangel.DEFAULT_CACHE), owned=_owned,
                                         tell=_record_event)
    threading.Thread(target=it.run, daemon=True, name="vidangel-backup").start()
    return it


def main():
    os.makedirs(MAPS_DIR, exist_ok=True)
    ensure_remote_token()          # 2026-12-26: nothing wrote the file _why_not() had always read
    DECIDE_LOOKUPS["on"] = True
    recheck_decides()
    read_the_list()
    start_asking_the_noes()
    start_following_renames()
    start_reading_ratings()
    start_backup()
    supervisor().reset_running()   # no pass can be going on yet: what says so was cut off
    carry_on(supervisor())
    # This machine alone (2026-12-29). The relay asks on 127.0.0.1 and nothing else calls from outside since the
    # Mac app went; on every address the home network reached the port, in plain http.
    srv = Listener(("127.0.0.1", versions.DISCRETION_PORT), Handler)
    signal.signal(signal.SIGTERM, lambda signum, _frame: runners.end_by(_SUP["supervisor"], signum))
    srv.serve_forever()


if __name__ == "__main__":
    main()
