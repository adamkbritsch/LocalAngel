"""The engine's HTTP surface. ThreadingHTTPServer on 8766: Expurgate's web page (engine/web, handed
out by webfront.py) and the API under /api that the page polls and posts to.

Port 8766, not 8765: Visionary owns 8765 and both are expected to run at once.

This machine's own programs are trusted; the owner comes in through Tailscale's relay (webfront.py);
anything else needs the token in ~/.expurgate/remote_token. Everything here must be POLL-SAFE — no NAS or FTP I/O on the
/api/state path, because a cold cache during an outage would hang every poll for the duration of
the outage (Visionary live-caught exactly that).
"""

import hmac
import json
import os
import secrets
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import deps  # noqa: E402
deps.activate()   # the isolated engine's own numpy (deps.py): live-caught 2026-10-07

import bulk  # noqa: E402
import calibration  # noqa: E402
import cancel  # noqa: E402
import catalog  # noqa: E402
import concepts  # noqa: E402
import coverage  # noqa: E402
import diskroom  # noqa: E402
import lexicon  # noqa: E402
import nudity_labels  # noqa: E402
import plan as plan_mod  # noqa: E402
import transcript as transcript_mod  # noqa: E402
import progress  # noqa: E402
import propagate  # noqa: E402
import renames  # noqa: E402
import runners  # noqa: E402
import timing  # noqa: E402
import segmap
import settings as settings_mod  # noqa: E402
import streamgate  # noqa: E402
import versions  # noqa: E402
import vabackup  # noqa: E402
import vidalign  # noqa: E402
import vidangel  # noqa: E402
import webfront  # noqa: E402
import worklist  # noqa: E402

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


# The only routes a token in the URL may open: the two a media player fetches by itself. AVPlayer
# makes its own requests and the app cannot put a header on them, so those two take `?token=`;
# everywhere else the token is a header and never appears in a URL, a log line or a history list.
_QUERY_TOKEN_ROUTES = ("/api/movie", "/api/asset")


def authorized(client_ip, header_token, method, path, want):
    """PURE. May this request proceed? Loopback is trusted outright; anything else must present the
    remote token — in the X-Expurgate-Token header, or for a GET of the two media routes in the
    query string (review 2026-12-27: `?token=` used to open EVERY route, contrary to its own
    comment). No token on disk means no remote access at all. Compared in constant time."""
    if client_ip in _LOOPBACK:
        return True
    if not want:
        return False
    if header_token and hmac.compare_digest(str(header_token), str(want)):
        return True
    if method != "GET":
        return False
    from urllib.parse import parse_qs, urlparse
    try:
        u = urlparse(path or "")
        if u.path.rstrip("/") not in _QUERY_TOKEN_ROUTES:
            return False
        got = (parse_qs(u.query).get("token") or [""])[0]
    except Exception:  # noqa: BLE001
        return False
    return bool(got) and hmac.compare_digest(got, str(want))


def why_not(client_ip, headers, method, path, want, owner=webfront.owner, system=webfront.system):
    """None for a request that may proceed, else the sentence that says why not. Never one that another
    site's page made. Then: a program of this machine's own, the machine's owner through Tailscale's
    relay on a device a person sits at, or whoever holds the token. A relayed request also comes from
    127.0.0.1 and is NOT this machine (webfront.py), and one that changes something has to say that it
    is from our page: a browser always does."""
    if not webfront.same_site(headers):
        return webfront.NOT_HERE
    if webfront.here(client_ip, headers) \
            or authorized("elsewhere", headers.get("X-Expurgate-Token"), method, path, want):
        return None
    if webfront.relayed(headers) and (method in ("GET", "HEAD") or headers.get("Origin")) \
            and webfront.as_owner(client_ip, headers, owner()):
        return webfront.turned_away(system(headers))
    return webfront.NOT_HERE


def parse_range(header, size):
    """PURE. (start, end, status) for a Range header against a file of `size` bytes: 200 with the
    whole file when there is no usable header, 206 with an inclusive clamped range, 416 when the
    range starts past the end. One parser for /api/movie and /api/asset — a media player seeks by
    byte offset and will not play from a server that ignores it."""
    size = int(size or 0)
    whole = (0, size - 1, 200)
    h = (header or "").strip()
    if not h.startswith("bytes="):
        return whole
    spec = h[6:].split(",")[0].strip()
    try:
        if spec.startswith("-"):
            n = int(spec[1:])
            if n <= 0:
                return (0, 0, 416)
            start, end = max(size - n, 0), size - 1
        elif "-" in spec:
            a, b = spec.split("-", 1)
            start = int(a)
            end = int(b) if b.strip() else size - 1
        else:
            return whole
    except ValueError:
        return whole
    end = min(end, size - 1)
    if size <= 0 or start < 0 or start > end:
        return (0, 0, 416)
    return (start, end, 206)


# Segment maps and the queue file are read-modify-written by several handlers. It IS the queue's
# own lock (worklist.LOCK, re-entrant), so the runner's writes of queue.json and the rename
# reader's (renames.py) wait their turn behind a handler's instead of racing it (2026-12-27).
_LOCK = worklist.LOCK
_SELECTED = {"fingerprint": None}

# STRIP_BINS is far below coverage.DEFAULT_BINS on purpose. The strip ships inside every 1.5-second
# poll, so a bin count chosen for analysis would put a thousand dictionaries on the wire forty times
# a minute to draw a bar a few pixels wide. 200 is finer than the strip is ever rendered.
STRIP_BINS = 200

# One undo stack per film, in memory. Deliberately NOT persisted: an undo offered after a restart
# would be offering to reverse a decision against a segment map that may have been re-derived since,
# and an undo that restores the wrong thing is worse than no undo at all. The stack is emptied by
# a restart and the UI simply shows nothing to undo, which is honest.
_UNDO = {}

# The supervisor is created here and started by /api/automation, never at import: importing this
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
                                                    remote_size=transfer.size)
        return _SUP["supervisor"]


def _refresh_renames(queued_path):
    """A download found no file: read Magnet's rename record now (renames.refresh)."""
    return renames.refresh(queued_path, state_dir=STATE_DIR)


def _films_renamed(move, paths):
    """renames.FOLLOWED: queued films whose file Magnet just moved. One parked as "not found"
    under its old location gets its turn again without waiting for Activate."""
    sup = _SUP["supervisor"]
    if sup is not None:
        sup.unpark(paths)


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


# The app's log, in the app's words: "Prepare" and "Make the edition" are what the film's page calls
# the two halves. %(film)s is the film's short name, %(why)s whatever reason the event carries.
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
    "activated": "Activated%(why)s",
    "auto_deactivated": "Switched itself off: nothing left that it can do on its own",
    "ai_paused": "Paused for a local AI chat",
    "ai_resumed": "The local AI chat ended; carrying on",
    "backup_adopted": "Took in VidAngel's lists from another archive",
    "backup_failed": "Saving VidAngel's lists failed%(why)s",
    "backup_refused": "VidAngel refused to be asked for its lists, so nothing asks any more%(why)s",
}


def event_text(kind, detail):
    """PURE. One readable line for the app's log (EVENT_WORDS). A kind nobody has worded is its name
    and its fields, film paths cut to the file name: the app cannot decode an arbitrary dict."""
    detail = detail or {}
    if kind in EVENT_WORDS:
        why = str(detail.get("why") or detail.get("error") or "").strip().rstrip(".")
        text = EVENT_WORDS[kind] % {
            "film": short_name(os.path.basename(detail.get("path") or "")) or "a film",
            "output": os.path.basename(detail.get("output") or "") or "the edition",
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


def _worklist_view():
    """POLL-SAFE. The queue card's data: local files only, never the NAS."""
    wl, _why = worklist.load(worklist.list_path(STATE_DIR))
    maps = {}
    for row in _maps():
        fp = row.get("fingerprint")
        if fp:
            maps[fp] = row
    items = []
    for i in wl.get("items") or []:
        fp = i.get("fingerprint")
        sm = maps.get(fp) or {}
        items.append({"remote_path": i.get("remote_path"),
                      "name": os.path.basename(i.get("remote_path") or ""),
                      "tier": i.get("tier"), "fingerprint": fp,
                      "note": i.get("note") or "",
                      "state": sm.get("state", "unscanned"),
                      "state_detail": sm.get("state_detail", ""),
                      "counts": sm.get("counts")})
    sup = _SUP["supervisor"]
    return {"max": worklist.MAX_QUEUE, "items": items,
            "running": bool(sup and sup.running()),
            "current": list(sup.current) if (sup and sup.current) else None,
            "last_error": sup.last_error if sup else None}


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
        "title": sm.get("source_name"),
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
    own tier, which adjudicate.py and everything downstream reads, stayed at scan time and no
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


def _retier_map(fingerprint, tier):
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
    sm["tier"] = tier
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


def _mask_boxes(moment, sm):
    """WHERE THE RENDER WOULD PUT BLACK, as fractions of the whole frame.

    The whole picture, for a moment decided "black screen" (with or without the mute), and nothing
    for any other. There is no partial cover (user-dictated 2026-12-27), so there is no box to
    preview: an undecided card shows its still as it is, and a decided one shows what the render
    paints — everything.

    ACTIVE AREA, NOT FRAME: the review asset is the WHOLE frame, and on a letterboxed film the
    picture is only part of it, so the rectangle is the picture's own."""
    media = sm.get("media") or {}
    width = float(media.get("width") or 0)
    height = float(media.get("height") or 0)
    if width <= 0 or height <= 0:
        return []
    if (moment.get("decision") or "pending") not in ("blackout", "blackout+mute"):
        return []
    aw, ah, ax, ay = (media.get("active_area") or [width, height, 0, 0])[:4]
    aw, ah, ax, ay = float(aw), float(ah), float(ax), float(ay)
    return [[ax / width, ay / height, aw / width, ah / height]]


def _with_mask_boxes(moment, sm):
    """The moment as the app receives it, plus where the render would put black."""
    m = dict(moment)
    m["mask_boxes"] = _mask_boxes(moment, sm)
    return m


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
    say "on" where any entry of it is.

    `tier` asks a different question, and changes nothing: where would THAT level start every
    switch? It is what a finished film's page shows when its level menu is moved, before Start
    makes another edition (save_plan). What he switched himself stays switched (2026-12-29); a level
    nobody offers is answered as the film's own.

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
    out = {"ok": True, "matched": timeline is not None, "remote_path": remote_path,
           "title": info.get("title"), "year": info.get("year"), "tier": tier,
           "queued": bool(item), "plan": stored, "groups": [], "reason": info.get("reason"),
           "rule": plan_mod.RULE, "as_made": saved is None or saved.get("rule") == plan_mod.RULE,
           "refused": info.get("refused"),
           "unreachable": timeline is None and vidangel.unreachable(info.get("reason")),
           "work": _work_view(timeline)}
    if timeline is None:
        return out
    for g in plan_mod.summary(timeline.get("tags"), tier, lx):
        for t in g["tags"]:
            t["choice"] = plan_mod.chosen(stored or {}, g, t["id"]) or t["default"]
        g["choice"] = plan_mod.chosen(stored or {}, g) or next(
            (t["choice"] for t in g["tags"] if t["choice"] != "keep"), "keep" if g["tags"] else g["default"])
        out["groups"].append(g)
    return out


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
    added while the network was down read "VidAngel has no filters for this title" and could not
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
        return False, "this film is already done; another level is another edition, made by Start"
    ok, why = worklist.set_tier(wl, remote_path, tier)
    if ok:
        # 2026-12-27: the map follows the queue item (_retier_map). A film not scanned yet has none,
        # which is no error: the work-list tier is what the scan reads when it runs.
        why = "%s; %s" % (why, _retier_map(fp, tier)[1])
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
    level. Its scan folder is kept, so the scan costs seconds. `tier` means nothing for any
    other film: before the first Start the level is the queue's own, set from the page's menu.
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
        plan = dict(plan_mod.by_hand(plan, lx, tier if tier in segmap.TIERS else item.get("tier") or "PG"),
                    rule=plan_mod.RULE)
        if restart and item.get("plan") is None and item.get("decide") in ("none", "checking"):
            return False, ("still looking this title up on VidAngel"
                           if item.get("decide") == "checking"
                           else item.get("refused") or "VidAngel has no filters for this title")
        fp = item.get("fingerprint")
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
                        and (sm.get("scanned_tier") or sm.get("tier")) == item.get("tier"))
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
        if ok:
            if restart:
                again = again or _stopped_on_an_error(remote_path)
                # A failure from before a map existed is the queue record's own (worklist.retry).
                item.pop("failed", None)
                item.pop("note", None)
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
    """(ok, reason). START: the page works like VidAngel's, and where VidAngel would play the film
    this starts the processing (decided 2026-12-27). One press does all of it: the filters as they stand
    are saved, a film that failed is put back in line, a film that is finished is put in line for
    another edition (at `tier` when one is sent: save_plan), and the pipeline is switched on.
    Nothing is switched on for a press that was refused.

    A film SET ASIDE (no room, a download that kept failing) gets its turn back here: switching
    the pipeline on does that only when it was off, so Start pressed while another film was
    being made said "started" and changed nothing."""
    ok, why = save_plan(remote_path, raw, restart=True, tier=tier)
    if not ok:
        return False, why
    sup = _SUP.get("supervisor")
    if sup is not None:
        sup.unpark([remote_path], "Start was pressed")
    (arm or (lambda: supervisor().start()))()
    return True, "started"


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
    v["summary"] = progress.summary(v)
    return v


def short_name(name):
    """PURE. A film's name without its release tags or extension, as the app's sidebar shows it:
    'Drive (2011) {edition-Theatrical} [2160p ...].mkv' -> 'Drive (2011) {edition-Theatrical}'."""
    name = name or ""
    if " [" in name:
        name = name[:name.index(" [")]
    base, ext = os.path.splitext(name)
    return base if ext and len(ext) <= 5 else name


_VISIONARY = {"at": 0.0, "value": None}
VISIONARY_CACHE_SECONDS = 60


def visionary_presence(now=None, probe=None):
    """POLL-SAFE. Is Visionary on this Mac — cached for a minute, and only a bare TCP connect plus two
    directory checks when it is refreshed. Expurgate works completely without it (user-dictated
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


def _films_by_need(rows):
    """PURE. {need: how many films}: what each film on the screen is waiting for, one bucket each,
    in the words of the page (web/words.js phaseOf): a film the review era left "awaiting review" has
    a Start button there, so it waits for Start here too."""
    out = {"start": 0, "lookup": 0, "none": 0, "failed": 0, "line": 0, "done": 0}
    for r in rows:
        if not r.get("remote_path"):
            continue            # a map whose film left the queue: nothing on its page starts it
        state = r.get("state") or "unscanned"
        if state == "failed" or (r.get("pipeline") or {}).get("error"):
            key = "failed"
        elif state == "done":
            key = "done"
        elif r.get("unavailable"):
            key = "none"
        elif r.get("needs_decision"):
            key = "lookup" if r.get("decide") == "checking" else "start"
        elif state.startswith("awaiting_"):
            key = "start"
        else:
            key = "line"
        out[key] += 1
    return out


def _need_words(need):
    """PURE. What is left for a person, as one phrase; "" when nothing is."""
    bits = []
    for key, one, many in (
            ("start", "1 film is waiting for you to press Start", "%d films are waiting for you to press Start"),
            ("lookup", "1 film is being looked up on VidAngel", "%d films are being looked up on VidAngel"),
            ("failed", "1 film failed", "%d films failed"),
            ("none", "VidAngel has no filters for 1 film", "VidAngel has no filters for %d films")):
        n = need[key]
        if n:
            bits.append(one if n == 1 else many % n)
    return ", ".join(bits)


def status_line(automation, rows):
    """PURE. The one sentence under the title: is it on, what is it doing, and if nothing — why.

    Decided 2026-10-06: the header says what is being done at this moment. The old one said Running or
    Stopped, which is true of a film downloading at 80 MB/s and of one sitting behind a Plex stream
    for an hour alike."""
    current = automation.get("current")
    if automation.get("running") and not automation.get("enabled"):
        return "Deactivated. Stopping the work in progress; Activate continues from where it stopped."
    if not automation.get("running"):
        need = _films_by_need(rows)
        if need["line"]:
            return ("Off. 1 film is in line; Activate carries on with it." if need["line"] == 1
                    else "Off. %d films are in line; Activate carries on with them." % need["line"])
        # An error from earlier in the run is on its film, and the failed film is counted: leading
        # with it read as "it stopped because of an error". On no film, it is all there is to say.
        if (automation.get("last_error") and not need["failed"]
                and not (automation.get("stopped") or {}).get("auto")):
            return "Off: %s" % automation["last_error"]
        return "Off. %s." % _at_rest(need)
    if automation.get("ai_paused"):
        # Said INSTEAD of "Preparing ...": the work is frozen, and a sentence that names a film
        # beside a bar that does not move reads as a hang (review 2026-12-27).
        return ("Paused while a local AI chat is open on this machine. "
                "It carries on by itself when the chat ends.")
    if current:
        kind, path = current[0], current[1]
        row = next((r for r in rows if r.get("remote_path") == path), None) or {}
        name = short_name(row.get("title") or os.path.basename(path or ""))
        doing = "Preparing" if kind == "pass1" else "Making the edition of"
        pipe = row.get("pipeline") or {}
        tail = pipe.get("summary") or ""
        return "%s %s%s" % (doing, name, (". " + tail[0].upper() + tail[1:]) if tail else "")
    need = _films_by_need(rows)
    if automation.get("waiting") or need["line"]:
        return "Starting the next film."
    return "Idle. %s." % _at_rest(need)


def _at_rest(need):
    """PURE. Why nothing is being worked on."""
    return _need_words(need) or ("Every film is finished" if need["done"] else "No films yet")


# What only the review screens read (a film's every moment with its boxes, VidAngel's whole
# list, coverage, calibration). The app has had no review since 2026-12-27 and decodes none of
# it, yet it was built and sent on every poll: MEASURED 2026-12-28, 600 KB of a 606 KB answer.
REVIEW_KEYS = ("moments", "coverage", "labels_present", "calibration", "adjudication",
               "undo_depth", "vidangel", "proxy")


def state_answer(path):
    """What GET /api/state answers. The routine answer is the queue, the runner and the
    settings: what the app draws, a few KB. `?full=1` adds REVIEW_KEYS for the selected film,
    for a tool that still wants them."""
    query = path.split("?", 1)[1] if "?" in path else ""
    state = build_state(full="full=1" in query.split("&"))
    # `worklist`, NOT `queue`. build_state already publishes `queue` as the array of films
    # that have a segment map, and the app decodes it as an array — overwriting it with the
    # work list's object broke the decode outright rather than degrading, which is the one
    # mercy here (caught before it shipped, 2026-09-23). The two are genuinely different
    # things: `queue` is what has been scanned, `worklist` is what Adam picked.
    state["worklist"] = _worklist_view()
    state["events"] = _SUP["events"][-25:]
    return state


def build_state(selected=None, full=True):
    """PURE-ish. The whole /api/state payload (`full=False`: without REVIEW_KEYS, which is
    what the poll gets; see state_answer).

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
    for item in (wl.get("items") or []):
        fp = item.get("fingerprint")
        sm = by_fp.get(fp)
        if sm:
            claimed.add(fp)
            row = _film_row(sm)
        else:
            row = {"fingerprint": fp, "source_name": os.path.basename(item.get("remote_path") or ""),
                   "title": os.path.basename(item.get("remote_path") or ""),
                   "state": "unscanned", "state_detail": "", "tier": item.get("tier") or "PG",
                   "counts": {}}
        row["remote_path"] = item.get("remote_path")
        # The choices made before the scan (plan.py), and whether the film is waiting for them.
        row["plan"] = item.get("plan")
        row["decide"] = item.get("decide")
        # Still being asked about because VidAngel has not answered (record_decide).
        row["unreached"] = bool(item.get("unreached")) and item.get("decide") == "checking"
        row["needs_decision"] = bool(worklist.needs_decision(item)
                                     and row.get("state") in worklist.PASS1_READY)
        # VidAngel has no filters for it: not scanned, and the film's page says so.
        row["unavailable"] = bool(worklist.unavailable(item)
                                  and row.get("state") in worklist.PASS1_READY)
        row["refused"] = item.get("refused") if row["unavailable"] else None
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

    sel = selected or _SELECTED.get("fingerprint")
    if sel is None and rows:
        sel = rows[0].get("fingerprint")
    moments = []
    for f in films:
        if full and f.get("fingerprint") == sel:
            moments = [_with_mask_boxes(m, f) for m in (f.get("moments") or [])]
            break
    sm = None
    for f in films:
        if f.get("fingerprint") == sel:
            sm = f
            break
    # THE RUNNER, so the app can both start it and see what it is doing. The supervisor is read
    # from _SUP directly rather than through supervisor(), because that accessor CREATES one and a
    # poll must never do that — creating is cheap but it is still a side effect on a read path.
    sup = _SUP["supervisor"]
    for r in rows:
        r["pipeline"] = _pipeline_view(r.get("remote_path"), by_fp.get(r.get("fingerprint")),
                                       bool(r.get("transcript_pending")), sup,
                                       r.get("plan"), r.get("decide"))
    wl_items = wl.get("items") or []
    # Set aside until Start is pressed on it, or the pipeline is switched off and on: not what
    # Activate, or the runner, is about to start.
    aside = sup.parked() if sup else {}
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
        # What the runner would actually find to do. The queue it drains is the WORKLIST, and a
        # film shown here can be a map with no worklist entry — real work to review, nothing to
        # scan. Without this the button would arm an empty runner and look broken.
        "queued": len(wl_items),
        "waiting": sum(1 for i in wl_items
                       if not (i.get("failed") and not by_fp.get(i.get("fingerprint")))
                       and not worklist.held(i) and i.get("remote_path") not in aside
                       and (by_fp.get(i.get("fingerprint")) or {}).get("state")
                       in (None, "unscanned", "pass1_queued")),
        # Films waiting for a PERSON before anything is processed: not "queued" in the sense the
        # Activate button means, or the header would say "1 film queued; activate" over a film
        # that Activate will not start.
        "undecided": sum(1 for i in wl_items
                         if not (i.get("failed") and not by_fp.get(i.get("fingerprint")))
                         and worklist.needs_decision(i)
                         and (by_fp.get(i.get("fingerprint")) or {}).get("state")
                         in (None, "unscanned", "pass1_queued")),
    }
    state = {
        "status": "idle" if not rows else "ready",
        "status_line": status_line(automation, rows),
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
        "selected": sel,
    }
    if not full:
        return state
    state.update({
        "moments": moments,
        "coverage": _coverage_view(sm),
        "labels_present": sorted({m.get("label") for m in moments if m.get("label")}),
        "calibration": _calibration_view(),
        "adjudication": _adjudication_view(moments),
        "undo_depth": len(bulk.undoable(_UNDO[sel])) if sel in _UNDO else 0,
        # V4 (docs/VIDANGEL.md): the VidAngel match + fit record for the SELECTED film, so the
        # review UI can show alignment confidence and unreliable zones. Absent for unscanned
        # films and films scanned with --no-vidangel — the UI must treat missing as "not joined".
        "vidangel": (sm or {}).get("vidangel"),
        "proxy": _proxy_view(sm),
    })
    return state


def _adjudication_view(moments):
    """POLL-SAFE. How much of this film something other than Adam decided, and what it could not tell.

    ON THE STATE PAYLOAD RATHER THAN IN A LOG, because the number that matters to a person is "how many
    of these did a machine answer, and how many did it hand back to me". `unsure` counts only the
    moments still pending: once somebody decides one, the record stays for the audit trail but the
    moment is no longer waiting for anybody."""
    ai, unsure = 0, 0
    for m in moments or []:
        rec = m.get("adjudication") or {}
        decided = (m.get("decision") or "pending") != "pending"
        if decided and m.get("decision_source") == "ai":
            ai += 1
        if rec.get("verdict") == UNSURE and not decided:
            unsure += 1
    return {"decided_by_ai": ai, "unsure": unsure}


def _calibration_view():
    """POLL-SAFE. What the measurements decided, so the UI can say it out loud.

    A calibration that silently disables two labels is indistinguishable from a detector that found
    nothing, and the difference matters enormously: one means the film is clean, the other means the
    tool declined to look. MALE_GENITALIA_EXPOSED and FEMALE_GENITALIA_EXPOSED are both off on this
    machine, on 0 true positives out of 28 judged by eye, and nothing on screen said so.

    Read on every poll rather than cached: the file is small, it changes when a calibration is
    re-derived, and a stale panel claiming a label is live when it is not is the exact failure this
    panel exists to prevent.

    THE POSTURE GOES OUT WITH THE VERDICTS, because "review" means two different things depending on
    it. Under budget-first a review label opens dismissed; under recall-first nothing is off at all
    and a review label opens covered, with the human or an adjudicating AI deciding. A panel that
    lists verdicts without saying which posture produced them cannot be acted on."""
    cal, why = calibration.load(calibration.calibration_path(STATE_DIR))
    if not cal:
        return {"applied": False, "detail": why, "labels": []}
    rows = []
    for label, e in sorted((cal.get("labels") or {}).items()):
        rows.append({"label": label, "verdict": e.get("verdict"), "floor": e.get("floor"),
                     "why": e.get("why") or "", "judged": e.get("judged") or ""})
    order = {"off": 0, "unmeasured": 1, "review": 2, "mask": 3}
    rows.sort(key=lambda r: (order.get(r["verdict"], 9), r["label"]))
    return {"applied": True, "detail": cal.get("source") or "",
            "mode": calibration.mode_of(cal),
            "judged_total": cal.get("judged_total"), "labels": rows,
            "evidence": _calibration_evidence(cal)}


def _calibration_evidence(cal, store_path=None):
    """POLL-SAFE. Where this calibration and the judged store now disagree, for the panel to say.

    ON THE STATE PAYLOAD AS WELL AS IN PREFLIGHT, and the two are not redundant. Preflight fires once,
    at the arm gate, with a person reading a terminal; this is read while he is actually working the
    review queue, which is when a verdict he cannot trust is doing its damage. The panel above already
    exists to say out loud what the calibration decided — a verdict its own evidence no longer supports
    belongs in exactly that sentence.

    Local file, arithmetic over a few hundred rows, no NAS: the poll rule is about network I/O and a
    cold cache during an outage (see the module docstring), and this touches neither. Measured
    2026-09-24: 0.5 ms for the store read and 0.07 ms for the audit, per poll.

    THE ROWS ARE NEVER SILENTLY EMPTY. floors.audit_verdicts returns one of floors.AUDIT_KINDS per
    finding; the two kinds added here — `no_store` and `unavailable` — exist because this panel's
    entire purpose is that an absence and a clean result must not look the same. Answering "no
    findings" when there was nothing to audit against, or when the audit raised, would be that defect
    reimplemented inside its own fix."""
    try:
        import floors
        import verify
        store = verify.load_labels(store_path or verify.DEFAULT_STORE)
        if not store:
            # verify.load_labels reads an absent AND an unparseable store as empty, by design, so this
            # cannot tell them apart and does not pretend to.
            return [{"label": "", "kind": "no_store", "contradicts": False,
                     "detail": "no judged detections are readable on this machine, so these verdicts "
                               "are checked against nothing"}]
        by, titles, _n = floors.judged_store_rows(store)
        return [{"label": f["label"], "kind": f["kind"], "contradicts": bool(f["contradicts"]),
                 "detail": f["detail"]}
                for f in floors.audit_verdicts(cal.get("labels") or {}, by, titles,
                                               mode=calibration.mode_of(cal))]
    except Exception as exc:
        # A malformed store must not take down the poll: /api/state returning 500 forty times a minute
        # is a bigger failure than an audit that could not run.
        return [{"label": "", "kind": "unavailable", "contradicts": False,
                 "detail": "the judged store could not be audited against this calibration (%s: %s)"
                           % (type(exc).__name__, exc)}]


def _proxy_view(sm):
    """POLL-SAFE (one stat). The selected film's review proxy as a path /api/asset will serve, or
    None while there is none. The app's player plays THIS — 480p H.264 with stereo sound, written
    by the scan's own decode — because AVFoundation cannot open the MKV the film is (review
    2026-12-27: the player was pointed at the source on the NAS and showed a black box for every
    film). Found by the same rule the scan names its folder with, so the two cannot disagree."""
    name = (sm or {}).get("source_name")
    if not name:
        return None
    path = os.path.join(runners.film_dir(runners.SCRATCH, name), "proxy.mp4")
    return path if os.path.isfile(path) else None


def _coverage_view(sm):
    """POLL-SAFE. The coverage strip, the gaps and the density summary for one film.

    Pure and in-memory: it reads the segment map already loaded for the poll and touches no disk.
    The rate goes out as a RATIONAL pair rather than a float because the app renders a timecode from
    it, and 24000/1001 is not 23.976 — the two disagree by a whole second about forty minutes in,
    which is exactly where somebody scrubbing for a missed region is looking."""
    if not sm:
        return None
    # The map stores the rate as the exact rational STRING ("24000/1001"), which is the whole point
    # of storing it that way, so it is parsed rather than assumed into a shape.
    fr = timing.parse_rate((sm.get("media") or {}).get("rate"))
    num, den = (fr.numerator, fr.denominator) if fr else (24000, 1001)
    fps = float(num) / float(den)
    try:
        rows = coverage.strip(sm, STRIP_BINS)
        holes = coverage.gaps(sm, fps)
        dens = coverage.density(sm, fps)
    except Exception as e:                  # a malformed map must not take the whole poll down
        return {"error": str(e)}
    return {
        "bins": rows,
        "gaps": holes[:8],
        "total_frames": coverage.total_frames_of(sm),
        "rate_num": num,
        "rate_den": den,
        "covered_fraction": dens.get("covered_fraction"),
        "moments_per_hour": dens.get("moments_per_hour"),
        "undecided": dens.get("undecided"),
    }


def add_manual_moment(fingerprint, category, start_frame, end_frame, label=None, box=None,
                      decision=None, note="", source="me"):
    """Write a moment Adam found himself. Returns (ok, reason, moment_id).

    THIS MATTERS MORE THAN EDITING A BOX, and the reason is asymmetric: a box that is too loose is
    visible on its own review card and can be fixed there, while a region the detector never saw does
    not produce a card at all. Scrubbing the coverage strip and adding a moment is the only thing
    that catches a miss, which is why it exists before box editing does.

    A manual moment is born DECIDED — Adam just told us what it is by creating it — and its source is
    recorded as `me` so the accuracy harness can tell hand-found regions from detected ones. It goes
    in the `review` bucket rather than high_confidence so it still gates: created is not the same as
    confirmed, and a typo in a frame number should be catchable. `source` is "me" from the app or
    "ai" from the adjudication tools (Task B, 2026-12-26): a span an AI reasoned onto the timeline
    from VidAngel's timestamps must stay tellable apart from a span Adam scrubbed to himself, same
    reason the accuracy harness exists."""
    if source not in ("me", "ai"):
        return False, "source must be 'me' or 'ai'", None
    path = segmap.map_path(MAPS_DIR, fingerprint)
    with _LOCK:
        sm, why = segmap.load(path)
        if not sm:
            return False, why, None
        try:
            a, b = int(start_frame), int(end_frame)
        except (TypeError, ValueError):
            return False, "start and end must be frame numbers", None
        if b <= a:
            return False, "end frame must be after start frame", None
        total = int((sm.get("media") or {}).get("total_frames") or 0)
        if total and (a < 0 or b > total):
            return False, ("frames %d-%d are outside the film's %d" % (a, b, total)), None
        if category not in segmap.CATEGORIES:
            return False, "unknown category %r" % category, None
        decision = decision or ("mute" if category == "language" else "blackout")
        if not segmap.decision_fits(category, decision):
            return False, "%r does nothing for a %s moment" % (decision, category), None
        shots = sm.get("shots") or []
        shot = None
        for i, (lo, hi) in enumerate(shots):
            if lo <= a < hi:
                shot = i
                break
        existing = [m.get("id") or "" for m in sm.get("moments") or []]
        n = 1 + len([i for i in existing if i.startswith("man")])
        mid = "man%04d" % n
        m = segmap.new_moment(mid, category, label or "manual", a, b, shot,
                              severity=5, confidence=1.0, bucket="review",
                              sources=[source], coarse_boxes=[list(box)] if box else [],
                              suggested=decision)
        m["decision"] = decision
        m["decision_source"] = source
        m["note"] = note or ("added by hand from the coverage strip" if source == "me"
                             else "added by the AI from VidAngel's timeline")
        m["manual"] = True
        if box:
            # A hand-drawn box is an observation like any other, so the renderer's track builder can
            # use it without a special case.
            m["observations"] = [[a] + [round(float(v), 5) for v in list(box)[:4]]]
        sm.setdefault("moments", []).append(m)
        sm["moments"].sort(key=lambda x: (int(x.get("start_frame") or 0), str(x.get("id"))))
        segmap.save(sm, path)
    return True, "added %s" % mid, mid


def delete_manual_moment(fingerprint, moment_id):
    """Remove a moment Adam added. Returns (ok, reason).

    Only a MANUAL one. A detected moment is evidence — dismissing it is what `doesnt_count` is for,
    and deleting it would lose the fact that the detector saw something there, which is exactly what
    the accuracy harness needs in order to measure a false positive."""
    path = segmap.map_path(MAPS_DIR, fingerprint)
    with _LOCK:
        sm, why = segmap.load(path)
        if not sm:
            return False, why
        keep, removed = [], 0
        for m in sm.get("moments") or []:
            if m.get("id") == moment_id and m.get("manual"):
                removed += 1
                continue
            keep.append(m)
        if not removed:
            return False, "no manual moment %r (a detected one is dismissed, not deleted)" % moment_id
        sm["moments"] = keep
        segmap.save(sm, path)
    return True, "removed %s" % moment_id


# ---- the whole transcript, for muting what no word list can catch --------------------------------
#
# Decided 2026-10-06: the reviewer, a person or an AI, also sees everything that is said in the film and
# can take out an innuendo no list has. The words are the scan's own (transcript.SCRATCH),
# and a muted phrase becomes one decided language moment through the same map lock as every edit.

def transcript_get(fingerprint):
    """(payload, code). The film's dialogue as lines of timed words, with what is already flagged
    or muted marked on them."""
    sm, why = segmap.load(segmap.map_path(MAPS_DIR, fingerprint or ""))
    if not sm:
        return {"error": why}, 404
    words, wwhy = transcript_mod.load_words(transcript_mod.work_dir_for(sm))
    if words is None:
        return {"error": wwhy}, 404
    payload = transcript_mod.view(sm, words)
    payload["required"] = bool(sm.get("needs_transcript_review"))
    payload["reviewed"] = sm.get("transcript_review")
    return payload, 200


_ASSET_CTYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
                 ".webp": "image/webp", ".mp4": "video/mp4"}


def asset_get(path):
    """(path, content_type, code) for /api/asset (2026-12-26, the Ally move). ONLY the two roots the
    engine itself writes — scratch assets and the state directory — are served, so the token gate is
    not turned into a hole in the filesystem: a remote caller cannot read /etc/passwd by walking up
    with ../ (realpath kills the walk) or by naming an absolute path outside the roots.

    AND ONLY WHAT THE APP FETCHES (review 2026-12-27): pictures and the review proxy. The state
    directory is a served root because cast headshots live in it, and it also holds config.json
    (the NAS and Plex credentials) and remote_token (the password for this very route) — which the
    first version handed to any caller as octet-stream. The extension is read off the REAL path, so
    a link named .jpg that points at a secret is refused as the secret it is."""
    if not path:
        return {"error": "no path"}, "application/json", 400
    real = os.path.realpath(os.path.expanduser(path))
    roots = (os.path.realpath(runners.SCRATCH), os.path.realpath(runners.STATE_DIR))
    if not any(real == root or real.startswith(root + os.sep) for root in roots):
        return {"error": "path outside the served roots"}, "application/json", 403
    ctype = _ASSET_CTYPES.get(os.path.splitext(real)[1].lower())
    if ctype is None:
        return {"error": "not a picture or a review video"}, "application/json", 403
    if not os.path.isfile(real):
        return {"error": "no such file"}, "application/json", 404
    return real, ctype, 200


_MOVIE_CTYPES = {".mkv": "video/x-matroska", ".mp4": "video/mp4", ".m4v": "video/x-m4v",
                 ".ts": "video/mp2t", ".mov": "video/quicktime"}

# The NAS as FTP sees it (2026-12-26, in-editor playback). The engine reaches the NAS only by FTP,
# so /api/movie streams a film by relaying RETR bytes; the whitelist keeps that relay from becoming
# a read-anywhere hole the way an open proxy would — only the media roots, only video files.
_MOVIE_ROOTS = ("/Media", "/MediaVolume2", "/MediaVolume3")


def movie_path_ok(path):
    """PURE. A whitelisted FTP-side movie path: under one of the media roots, no parent-directory
    walks, and a video extension the app's player can be asked to play."""
    if not path or ".." in path.split("/"):
        return False
    if not any(path == root or path.startswith(root + "/") for root in _MOVIE_ROOTS):
        return False
    return path.lower().endswith(VIDEO_EXT)


def transcript_mark_read(fingerprint, source="me", note=""):
    """(ok, reason). Record that the whole transcript has been read for innuendo — the step the submit
    gate waits for. `source` is "me" from the app (shown only once the last line has been on screen)
    or "ai" from the adjudication tools (refused there until every line has been served)."""
    import time as _time
    if source not in transcript_mod.SOURCES:
        return False, "source must be one of %s" % (transcript_mod.SOURCES,)
    path = segmap.map_path(MAPS_DIR, fingerprint or "")
    with _LOCK:
        sm, why = segmap.load(path)
        if not sm:
            return False, why
        sm["transcript_review"] = {"by": source, "at": _time.time(), "note": str(note or "")[:500]}
        segmap.save(sm, path)
    return True, "transcript marked read by %s" % source


def transcript_mute(fingerprint, first, last, reason, source="me", confidence=None):
    """(ok, reason, moment_id). Words first..last become one `innuendo` language moment, decided
    `mute` by `source`."""
    path = segmap.map_path(MAPS_DIR, fingerprint or "")
    with _LOCK:
        sm, why = segmap.load(path)
        if not sm:
            return False, why, None
        words, wwhy = transcript_mod.load_words(transcript_mod.work_dir_for(sm))
        if words is None:
            return False, wwhy, None
        try:
            first, last = int(first), int(last)
        except (TypeError, ValueError):
            return False, "first and last must be word indices", None
        m, mwhy = transcript_mod.innuendo_moment(sm, words, first, last, reason, source, confidence)
        if m is None:
            return False, mwhy, None
        existing = set(x.get("id") or "" for x in sm.get("moments") or [])
        n = 1 + len([i for i in existing if i.startswith("inn")])
        while "inn%04d" % n in existing:
            n += 1
        mid = "inn%04d" % n
        # THROUGH shape_moment, so it has the shape every other moment has — then the reviewer's
        # decision put back on, because shape_moment deliberately carries none but a profile's.
        mm = segmap.shape_moment(mid, m)
        for k in ("decision", "decision_source", "text", "words", "note", "manual"):
            mm[k] = m[k]
        sm.setdefault("moments", []).append(mm)
        sm["moments"].sort(key=lambda x: (int(x.get("start_frame") or 0), str(x.get("id"))))
        segmap.save(sm, path)
    return True, mwhy, mid


UNSURE = "unsure"


def record_unsure(fingerprint, moment_id, reason="", source="ai", confidence=None):
    """Record that the adjudicator could not tell, and change NO decision. Returns (ok, why, changed).

    "I CANNOT TELL" IS A FIRST-CLASS OUTCOME, and this is what it does to the film: nothing. A forced
    binary produces confident wrong answers, so the adjudication protocol has to offer a third answer —
    and of the two ways to record one, only this way is safe. Writing a decision that means "probably
    fine" clears the gate and the moment is gone. Writing NO decision leaves it `pending`, and
    segmap.ready_for_pass2 refuses to let the film render while any gating moment is pending. So the
    AI's uncertainty inherits the strongest guarantee in the pipeline instead of becoming a note nobody
    reads: an unsure moment BLOCKS the render until somebody who can tell looks at it.

    It is recorded rather than merely left alone, because "nobody has looked at this yet" and "something
    looked and could not tell" are different facts and the second one is a request for a human. A
    moment somebody already decided keeps that decision; the record sits beside it."""
    path = segmap.map_path(MAPS_DIR, fingerprint)
    if source not in bulk.SOURCES:
        return False, "unknown decision source %r" % source, 0
    with _LOCK:
        sm, why = segmap.load(path)
        if not sm:
            return False, why, 0
        for m in sm.get("moments") or []:
            if m.get("id") != moment_id:
                continue
            standing = m.get("decision") or "pending"
            if standing != "pending":
                # REFUSED, because the only thing this could do is destroy the record of why the
                # standing decision was made — `adjudication` is one field, last writer wins — and buy
                # nothing: a moment that is already answered is not waiting for anybody, so "unsure"
                # about it changes no state and blocks no render. Disagreement has a better move, and
                # the sentence names both of them. Live-caught 2026-09-24 in an end-to-end run: an
                # unsure written after a black_box left the map reading decision=black_box with
                # verdict=unsure beside it and the reason for the box gone.
                return False, ("%s already carries %r (%s) — record a different decision if you "
                               "disagree, or clear it with decision=\"pending\" first to reopen it"
                               % (moment_id, standing, m.get("decision_source") or "unknown")), 0
            m["adjudication"] = _adjudication_record(UNSURE, source, reason, confidence)
            segmap.save(sm, path)
            return True, ("recorded as unsure — the moment stays undecided and still blocks the "
                          "render"), 1
    return False, "no moment %r in this film" % moment_id, 0


def _adjudication_record(verdict, source, reason, confidence=None):
    """PURE-ish. The audit trail for a verdict that did not come from Adam's own keyboard.

    Kept as its own field rather than folded into `note`: `note` already carries the provenance of a
    hand-added moment ("added by hand from the coverage strip"), and overwriting that with a machine's
    reasoning would destroy the one line saying where the moment came from."""
    import time as _time
    rec = {"verdict": verdict, "by": source, "reason": (reason or "")[:2000], "at": _time.time()}
    if confidence is not None:
        try:
            rec["confidence"] = round(float(confidence), 4)
        except (TypeError, ValueError):
            pass
    return rec


def apply_decision(fingerprint, decision, moment_id=None, label=None, scope=None,
                   source=None, reason="", confidence=None):
    """Write a decision into a segment map. Returns (ok, reason, changed).

    `scope='label'` applies to every moment sharing the label in that film — the bulk action that
    makes a long queue tractable. Guarded by a lock because the UI can fire these faster than a
    read-modify-write cycle completes, and a lost update would silently drop a decision Adam made.

    `source` says WHO decided and defaults to the behaviour that existed before there was anything but
    Adam: `me` for one moment, `bulk_rule` for a label sweep. An unknown source is refused rather than
    stored, for the reason bulk.apply refuses one — a typo'd source reads as "not a human decision"
    for the rest of the film's life, and the next bulk would overwrite work that was meant to be
    attributed to a person.

    THIS IS THE ONLY FUNCTION THAT WRITES A DECISION, and that is why the MCP goes through it over HTTP
    instead of importing it: `_LOCK` only serialises writers inside THIS process, so a second process
    doing its own read-modify-write of the same map would lose whichever update landed first — while
    Adam reviews in the app, which is exactly when an adjudicator would be running."""
    if decision == UNSURE:
        return record_unsure(fingerprint, moment_id, reason=reason, source=source or "ai",
                             confidence=confidence)
    if decision not in segmap.DECISIONS:
        return False, "unknown decision %r" % decision, 0
    if source is not None and source not in bulk.SOURCES:
        return False, "unknown decision source %r" % source, 0
    path = segmap.map_path(MAPS_DIR, fingerprint)
    with _LOCK:
        sm, why = segmap.load(path)
        if not sm:
            return False, why, 0
        changed, rejected = 0, []
        for m in sm.get("moments") or []:
            hit = (m.get("id") == moment_id) if scope != "label" else (m.get("label") == label)
            if not hit:
                continue
            # REFUSED AT THE SEAM, so no client can create the state at all. The schema alone
            # accepted `mute` on a nudity moment, and a UI bug made exactly that reachable: the
            # Language tab's keys indexed the visual list, so silencing a word wrote a mute onto a
            # nudity moment instead (found 2026-09-23). Validating the decision against the
            # MOMENT's category, here, means the fix does not depend on every client being correct.
            # `pending` CLEARS. It is not an action the category has to support — it is the
            # absence of one — and running it through decision_fits refused it for every category,
            # so the review screen's U key (DecisionKind.pending) had never once worked and a
            # misplaced keystroke on one moment could only be undone by the bulk undo, which does
            # not cover single decisions (found 2026-09-24 while reverting exactly such a
            # keystroke). Clearing a profile pre-decision is allowed too: "I want to look at this
            # one myself" is the whole point of having a review.
            if decision == "pending":
                if (m.get("decision") or "pending") != "pending":
                    m["decision"] = "pending"
                    m["decision_source"] = None
                    changed += 1
                continue
            if not segmap.decision_fits(m.get("category"), decision):
                rejected.append(m.get("id"))
                continue
            m["decision"] = decision
            m["decision_source"] = source or ("bulk_rule" if scope == "label" else "me")
            # A REASON IS RECORDED WHENEVER ONE IS GIVEN, and always for a machine verdict. A decision
            # with no stated reason is only auditable while the person who made it remembers it, and
            # the point of letting something other than Adam decide is that he can check the work
            # later without re-watching the film.
            if reason or (source and source != "me"):
                m["adjudication"] = _adjudication_record(decision, m["decision_source"], reason,
                                                         confidence)
            changed += 1
        if changed:
            segmap.save(sm, path)
    if decision == "pending" and not changed:
        return False, "nothing to clear — those moment(s) are already undecided", 0
    if rejected and not changed:
        return False, ("%r does nothing for those moment(s) — refused rather than written, because "
                       "a decision that renders nothing reads in review as one that was made"
                       % decision), 0
    return (changed > 0), ("%d moment(s) updated%s"
                           % (changed, (", %d refused as inert" % len(rejected)) if rejected
                              else "")), changed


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

    def _send_file(self, real, ctype):
        """A local file with Range honoured (review 2026-12-27): the review proxy plays through
        this, and a player seeks by byte offset. A reader that goes away mid-body is normal for a
        player and is not an error worth a traceback."""
        try:
            size = os.path.getsize(real)
        except OSError:
            self._json({"error": "no such file"}, 404)
            return
        start, end, status = parse_range(self.headers.get("Range"), size)
        if status == 416:
            self.send_response(416)
            self.send_header("Content-Range", "bytes */%d" % size)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        if status == 206:
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
        self.send_header("Content-Length", str(max(0, end - start + 1)))
        self.send_header("Cache-Control", "max-age=3600")
        self.end_headers()
        remaining = end - start + 1
        try:
            with open(real, "rb") as fh:
                fh.seek(start)
                while remaining > 0:
                    chunk = fh.read(min(256 * 1024, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass
        if remaining > 0:
            # The promised length was not sent, so this connection cannot carry another request.
            self.close_connection = True

    def _json(self, payload, code=200):
        self.send_response(code)
        self.send_header("Cache-Control", "no-store")
        self._body(json.dumps(payload).encode(), "application/json")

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
            self._json(state_answer(self.path))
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
        elif self.path.startswith("/api/preflight"):
            self._json(preflight_view())
        elif self.path.startswith("/api/transcript"):
            from urllib.parse import parse_qs, urlparse
            q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            payload, code = transcript_get(q.get("fingerprint"))
            self._json(payload, code)
        elif self.path.startswith("/api/asset"):
            # Review images over HTTP (2026-12-26, the Ally move): the app reads frame assets off
            # local disk while the engine and the scratch live on the same machine, but a remote
            # app has no disk in common. Same token gate as every other route (loopback trusted).
            from urllib.parse import parse_qs, urlparse
            q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            payload, ctype, code = asset_get(q.get("path"))
            if code != 200:
                self._json(payload, code)
                return
            self._send_file(payload, ctype)
        elif self.path.startswith("/api/movie"):
            # In-editor playback (2026-12-26): the engine's only reach to the film files is FTP, so
            # the route relays RETR bytes. Range is honoured because AVPlayer seeks by byte offset —
            # without 206 it would either download the whole 60 GB or refuse to seek.
            from urllib.parse import parse_qs, urlparse
            q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            mpath = q.get("path") or ""
            if not movie_path_ok(mpath):
                self._json({"error": "not a playable movie path", "path": mpath}, 400)
                return
            import transfer
            try:
                ftp = transfer.connect(timeout=15)
            except Exception as e:  # noqa: BLE001
                self._json({"error": "NAS unreachable: %s" % transfer.describe(e)}, 502)
                return
            try:
                try:
                    size = transfer._size_strict(ftp, mpath)
                except Exception as e:  # noqa: BLE001
                    self._json({"error": transfer.describe(e)}, 502)
                    return
                if size is None:
                    self._json({"error": "no such file", "path": mpath}, 404)
                    return
                start, end, status = parse_range(self.headers.get("Range"), size)
                if status == 416:
                    self.send_response(416)
                    self.send_header("Content-Range", "bytes */%d" % size)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                ctype = _MOVIE_CTYPES.get(os.path.splitext(mpath)[1].lower(),
                                          "application/octet-stream")
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Accept-Ranges", "bytes")
                if status == 206:
                    self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
                self.send_header("Content-Length", str(end - start + 1))
                self.end_headers()
                # rest=<start> is the range itself; a truncated transfer means the client went
                # away mid-stream, and the control connection must be closed HARD or the server
                # may still have RETR bytes in flight (transfer._read_range's lesson).
                conn = ftp.transfercmd("RETR " + mpath, rest=start)
                remaining = end - start + 1
                complete = True
                try:
                    while remaining > 0:
                        chunk = conn.recv(min(256 * 1024, remaining))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        remaining -= len(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    complete = False
                finally:
                    conn.close()
                    if remaining > 0:
                        # Short body (the NAS or the player went away): the promised length was
                        # not sent, so this HTTP connection cannot carry another request.
                        complete = False
                        self.close_connection = True
                    if end < size - 1:
                        # A range that stops before the file does leaves RETR bytes in flight on
                        # the data socket just closed; a polite QUIT would wait on a 226 that is
                        # an error reply (review 2026-12-27 — every seek is this case).
                        complete = False
                    if not complete:
                        transfer._close(ftp, hard=True)
                        ftp = None
            finally:
                if ftp is not None:
                    transfer._close(ftp)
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

        if self.path.startswith("/api/decision"):
            # `source`, `reason` and `confidence` are what the adjudication MCP adds. The app sends
            # none of them and gets exactly what it always got: source `me`, or `bulk_rule` for a
            # label scope.
            ok, why, changed = apply_decision(
                body.get("fingerprint"), body.get("decision"),
                moment_id=body.get("moment"), label=body.get("label"),
                scope=body.get("scope"), source=body.get("source"),
                reason=body.get("reason") or "", confidence=body.get("confidence"))
            self._json({"ok": ok, "reason": why, "changed": changed},
                       200 if ok else 400)
        elif self.path.startswith("/api/transcript/mute"):
            # `source` is "ai" only from the adjudication tools; the app sends nothing and is "me".
            src = body.get("source") if body.get("source") in transcript_mod.SOURCES else "me"
            ok, why, mid = transcript_mute(body.get("fingerprint"), body.get("first"),
                                           body.get("last"), body.get("reason") or "", src,
                                           body.get("confidence"))
            self._json({"ok": ok, "reason": why, "moment": mid}, 200 if ok else 400)
        elif self.path.startswith("/api/transcript/read"):
            src = body.get("source") if body.get("source") in transcript_mod.SOURCES else "me"
            ok, why = transcript_mark_read(body.get("fingerprint"), src, body.get("note") or "")
            self._json({"ok": ok, "reason": why}, 200 if ok else 400)
        elif self.path.startswith("/api/transcript/unmute"):
            ok, why = delete_manual_moment(body.get("fingerprint"), body.get("moment"))
            self._json({"ok": ok, "reason": why}, 200 if ok else 400)
        elif self.path.startswith("/api/select"):
            _SELECTED["fingerprint"] = body.get("fingerprint")
            self._json(build_state())
        elif self.path.startswith("/api/submit"):
            path = segmap.map_path(MAPS_DIR, body.get("fingerprint"))
            with _LOCK:
                sm, why = segmap.load(path)
                if not sm:
                    self._json({"error": why}, 400)
                    return
                ready, reason = segmap.ready_for_pass2(sm)
                if not ready:
                    self._json({"ok": False, "reason": reason}, 409)
                    return
                ok, moved = segmap.set_state(sm, "ready_for_pass_2")
                if ok:
                    segmap.save(sm, path)
            armed = arm_pipeline("film sent to render") if ok else False
            self._json({"ok": ok, "reason": moved, "armed": armed})
        elif self.path.startswith("/api/moment"):
            if body.get("delete"):
                ok, why = delete_manual_moment(body.get("fingerprint"), body.get("moment"))
                self._json({"ok": ok, "reason": why}, 200 if ok else 400)
            else:
                ok, why, mid = add_manual_moment(
                    body.get("fingerprint"), body.get("category") or "nudity",
                    body.get("start_frame"), body.get("end_frame"),
                    label=body.get("label"), box=body.get("box"),
                    decision=body.get("decision"), note=body.get("note") or "",
                    source=body.get("source") if body.get("source") in ("me", "ai") else "me")
                self._json({"ok": ok, "reason": why, "moment": mid}, 200 if ok else 400)
        elif self.path.startswith("/api/plan"):
            rpath = (body.get("remote_path") or "").strip()
            ok, why = save_plan(rpath, body.get("plan"))
            self._json({"ok": ok, "reason": why, "plan": plan_view(rpath) if ok else None},
                       200 if ok else 400)
        elif self.path.startswith("/api/start"):
            rpath = (body.get("remote_path") or "").strip()
            ok, why = start_film(rpath, body.get("plan"),
                                 tier=(body.get("tier") or "").strip() or None)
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
                        # HELD until VidAngel has been asked (resolve_decide_async below): a film
                        # with a list waits for its choices, and Activate pressed in the second
                        # the lookup takes must not start it without them.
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
                else:
                    ok, why = False, "unknown action %r" % action
                if ok:
                    worklist.save(wl, path)
            if ok and action == "retry":
                arm_pipeline("failed scan retried")
            if ok and action == "add":
                resolve_decide_async((body.get("remote_path") or "").strip())
            self._json({"ok": ok, "reason": why, "worklist": _worklist_view()},
                       200 if ok else 400)
        elif self.path.startswith("/api/settings"):
            code, payload = apply_settings(body, _SUP["supervisor"])
            self._json(payload, code)
        elif self.path.startswith("/api/automation"):
            # Arming STARTS the supervisor; disarming STOPS THE WORK NOW (2026-10-07) — the pass is
            # cancelled and continues from where it stopped on the next Activate (resume.py).
            want = bool(body.get("enabled"))
            sup = supervisor()
            if want:
                started = sup.start()
                self._json({"ok": True, "running": sup.running(), "started": started})
            else:
                # The worker finishes its current item, but the Visionary lease goes back NOW
                # (user-dictated 2026-10-06: Visionary pauses only while Expurgate is activated).
                sup.disarm()
                self._json({"ok": True, "running": sup.running(), "enabled": sup.armed(),
                            "reason": "stopping the work in progress; Activate continues it"})
        elif self.path.startswith("/api/library"):
            self._json(*_library_action(body))
        elif self.path.startswith("/api/bulk"):
            self._json(*_bulk_action(body))
        elif self.path.startswith("/api/box"):
            self._json(*_box_action(body))
        elif self.path.startswith("/api/trim"):
            self._json(*_trim_action(body))
        else:
            self._json({"error": "not found"}, 404)


# The browsed listing, kept in memory between calls. NOT on the poll path and never rebuilt by one:
# /api/state must never touch the NAS, because a cold cache during an outage would hang every poll
# for the duration of the outage — which Visionary live-caught and this server's own module
# docstring warns about. The browse is an explicit user action, so it is allowed to be slow and
# allowed to fail.
_LIBRARY = {"path": None, "rows": [], "error": None}

VIDEO_EXT = (".mkv", ".mp4", ".m4v", ".ts", ".mov")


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
    path = (body.get("path") or "").strip()
    if not path:
        return {"error": "need a remote path to browse"}, 400
    try:
        out = _folder_rows(path)
    except Exception as e:
        _LIBRARY.update({"path": path, "rows": [], "error": str(e)[:300]})
        return {"path": path, "rows": [], "error": str(e)[:300]}, 200
    _LIBRARY.update({"path": path, "rows": out, "error": None})
    return {"path": path, "rows": out, "error": None}, 200


def _folder_rows(path):
    """The folders and films in one NAS folder, folders first. Raises when it cannot be read."""
    import transfer
    # A QUICK PROBE (under transfer.LOGIN_TRIP_MIN): while the NAS is overloaded the browse is
    # refused at once with the reason, instead of holding this request for a three-minute login.
    ftp = transfer.connect(timeout=10)
    try:
        rows = transfer.ftp_listdir_typed(ftp, path)
    finally:
        try:
            ftp.quit()
        except Exception:
            pass
    out = []
    for name, size, is_dir in rows:
        if name.startswith("."):
            continue                       # ._ resource forks and dotfiles are never media
        if is_dir and name == transfer.STAGE_DIR:
            continue                       # uploads in flight, never a library
        if not is_dir and (not name.lower().endswith(VIDEO_EXT) or worklist.made_here(name)):
            continue
        out.append({"name": name, "size": int(size or 0), "dir": bool(is_dir),
                    "path": path.rstrip("/") + "/" + name})
    out.sort(key=lambda r: (not r["dir"], r["name"].lower()))
    return out


# VIDANGEL'S PAGES (2026-12-28; engine/catalog.py says what they are for and what each mark means).
_FILM_FOLDERS = tuple(r + "/Movies" for r in _MOVIE_ROOTS)
_CATALOG_LOCK = threading.Lock()


def _list_folders(roots):
    """{folder: [(name, is_dir)], or None where that one did not answer}. Raises with no NAS."""
    import transfer
    ftp = transfer.connect(timeout=10)
    try:
        out = {}
        for root in roots:
            try:
                out[root] = [(name, is_dir) for name, _size, is_dir in transfer.ftp_listdir_typed(ftp, root)]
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
    """The names of his film and show folders (catalog.library)."""
    import series
    with _CATALOG_LOCK:         # two at once must not list the NAS twice
        return catalog.library(os.path.join(STATE_DIR, "library.json"), _list_folders,
                               _FILM_FOLDERS, series.tv_roots())


def _owned():
    lib = _library()
    return lib["movies"], lib["shows"]


def catalog_get(q):
    """(payload, status) for GET /api/catalog. `page` is one of these."""
    import series
    page = q.get("page")
    if page not in ("home", "titles", "search", "title", "these", "related", "filters"):
        return {"ok": False, "reason": "no such page"}, 400
    if page == "filters":       # nothing in it is marked: the NAS is not asked
        return catalog.filters(q.get("id")), 200
    lib = _library()
    wl, _why = worklist.load(worklist.list_path(STATE_DIR))
    queue = [i["remote_path"] for i in wl.get("items") or [] if i.get("remote_path")]
    kind = q.get("kind") or None
    if page == "home":
        catalog.gather_soon()
        out = catalog.home(kind, lib, queue)
    elif page == "titles":
        out = catalog.titles(lib, queue, kind=kind, genre=q.get("genre"), order=q.get("order"),
                             ratings=q.get("ratings"), offset=q.get("offset") or 0)
    elif page == "search":
        out = catalog.search(q.get("q"), lib, queue)
    elif page == "these":
        out = catalog.these(q.get("ids"), lib, queue)
    elif page == "related":
        out = catalog.related(q.get("id"), lib, queue)
    else:
        out = catalog.title(kind, q.get("slug"), lib, queue, episodes=series.list_episodes, files=_files_in)
    # Why the marks may be old or missing, for the page to say.
    return dict(out, library_error=lib.get("error")), 200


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

    Rows keep the movie shape (name/size/dir/path) so the app's row DTO decodes unchanged; the
    extra "ep" key is optional on the Swift side. Poll-safety is untouched: this whole branch
    runs only on an explicit browse, never from /api/state."""
    path = (body.get("path") or "").strip()
    try:
        import series
        import transfer
        if not path:
            ftp = transfer.connect(timeout=10)
            try:
                ftp.quit()
            except Exception:
                pass
            names = series.list_series()
            roots = series.tv_roots()
            rows = [{"name": n, "size": 0, "dir": True,
                     "path": series.show_path(n)} for n in names]
            out_path = roots[0] if roots else None
        else:
            show = path.rstrip("/").rsplit("/", 1)[-1]
            eps = series.list_episodes(show)
            if eps is None:
                err = "the NAS could not be read (asleep?); try again"
                _LIBRARY.update({"path": path, "rows": [], "error": err})
                return {"path": path, "rows": [], "error": err}, 200
            rows = [{"name": e["name"], "size": 0, "dir": False,
                     "path": e["path"], "ep": e["ep"]} for e in eps]
            out_path = path
    except Exception as e:
        _LIBRARY.update({"path": path or None, "rows": [], "error": str(e)[:300]})
        return {"path": path, "rows": [], "error": str(e)[:300]}, 200
    _LIBRARY.update({"path": out_path, "rows": rows, "error": None})
    return {"path": out_path, "rows": rows, "error": None}, 200


def _bulk_action(body):
    """count | preview | apply | undo, over one film. Returns (payload, http status).

    COUNT AND PREVIEW ARE SEPARATE STEPS FROM APPLY, and only apply writes. Collapsing them would
    put a whole film one click away, and the preview is where the engine gets to say what it
    REFUSES — a mute on a nudity moment renders nothing, and saying so before the keystroke is the
    difference between a tool that is trusted and one that quietly does less than it claimed."""
    fp = body.get("fingerprint")
    action = (body.get("action") or "").strip()
    if not fp:
        return {"error": "no film selected"}, 400
    path = segmap.map_path(MAPS_DIR, fp)
    with _LOCK:
        sm, why = segmap.load(path)
        if not sm:
            return {"error": why}, 404
        moments = sm.get("moments") or []

        if action == "undo":
            stack = _UNDO.get(fp)
            rows = bulk.undoable(stack) if stack else []
            if not rows:
                return {"undone": 0, "message": "nothing to undo"}, 200
            # bulk.undo MUTATES sm and returns (ok, reason). It also marks the record undone in
            # place rather than popping it, because the stack doubles as the log of what the pass
            # did to the film -- so nothing is removed here either.
            record = rows[0]
            # The record's OWN running total, not a count of decided moments. Diffing decided
            # counts reported 0 restored when three moments went back to `blackout`: restoring a
            # decision to a non-pending value does not change how many moments are decided, so the
            # only case the count could see was a restore to `pending`. The UI showed "undone 0"
            # for an undo that had just put three decisions back.
            before = int(record.get("restored") or 0)
            # THE STACK GOES IN. Without it bulk's shadow check has nothing to consult and is inert
            # on every path in this repo — an undo out of order then writes a record's `before` over
            # moments a NEWER, un-undone bulk decided, which is a lie about moments nobody was asked
            # about. undoable() already guarantees rows[0] is the newest outstanding record, so this
            # is belt as well as braces; it is passed because the day somebody adds an "undo this
            # specific action" affordance, the stack-free path corrupts silently.
            #
            # AND FORCE IS REACHABLE. bulk refuses a moment that was decided again after the bulk
            # and names force=True as the way past — and the API had no way to say it, so one
            # re-decided moment pinned every earlier bulk out of reach for good. The app asks first:
            # the refusal carries the count, so the confirm can say how many of his own decisions it
            # is about to overwrite.
            ok, reason = bulk.undo(sm, record, force=bool(body.get("force")),
                                   stack=_UNDO.get(fp))
            restored = max(0, int(record.get("restored") or 0) - before)
            # `needs_force` is computed from the reason whether or not the call reported ok, because
            # a PARTIAL undo — some entries restored, one held back by drift — comes back ok with a
            # sentence naming force=True. That is exactly the case the app must be able to offer to
            # push through, and the one that pinned every earlier bulk out of reach when it could
            # not. A BLOCK is different and deliberately has no escape: force does not override it,
            # so the reason names the newer action to step back first instead.
            payload = {"undone": restored, "message": reason or "",
                       "needs_force": "force=True" in (reason or "")}
            if not ok:
                return payload, 200
            segmap.save(sm, path)
            return payload, 200

        pred = body.get("predicate") or {}
        # An EMPTY predicate selects nothing rather than everything. bulk.select enforces this too;
        # repeating the guard here means a malformed body cannot reach the film either.
        allowed = ("label", "category", "bucket", "decision", "shot_id")
        kw = {k: v for k, v in pred.items() if k in allowed}
        ids = bulk.select(moments, **kw) if kw else []
        if action == "count":
            return {"would_change": len(ids)}, 200

        decision = (body.get("decision") or "").strip()
        if decision not in segmap.DECISIONS:
            return {"error": "unknown decision %r" % decision}, 400
        force = bool(body.get("force"))
        rep = bulk.preview(moments, ids, decision, force=force)
        inert = len(rep.get("inert") or [])
        protected = len(rep.get("protected") or [])
        payload = {
            "would_change": len(rep.get("change") or []),
            "already": len(rep.get("already") or []),
            "refused": inert + (0 if force else protected),
            "refused_reason": _refusal_text(inert, protected, force, decision),
        }
        if action == "preview":
            return payload, 200
        if action != "apply":
            return {"error": "unknown action %r" % action}, 400

        sm, record = bulk.apply(sm, rep.get("change") or [], decision, force=force)
        segmap.save(sm, path)
        _UNDO[fp] = bulk.push(_UNDO.get(fp) or bulk.new_stack(), record)
        payload["changed"] = len(rep.get("change") or [])
        return payload, 200


def _decided_count(sm):
    """PURE. How many moments currently carry a real decision.

    Used only to report how many an undo put back. bulk.undo returns (ok, reason) and deliberately
    does not count for us -- it reports drift in words -- so the count is taken here rather than
    invented inside the engine."""
    return sum(1 for m in (sm.get("moments") or [])
               if (m.get("decision") or "pending") != "pending")


def _refusal_text(inert, protected, force, decision):
    """PURE. Why part of the selection was left alone, in words rather than as a bare count."""
    bits = []
    if inert:
        bits.append("%d where %r renders nothing for that category" % (inert, decision))
    if protected and not force:
        bits.append("%d already decided by hand" % protected)
    return "; ".join(bits)


def _box_action(body):
    """A hand-placed box, optionally carried across the shot. Returns (payload, http status).

    The two invariants live in the ENGINE, not in the app: propagation stops at an existing manual
    keyframe and never crosses the shot bounds. The app draws a rectangle and states what it expects
    to happen; if the two ever disagreed, this is the side that is right."""
    fp, mid = body.get("fingerprint"), body.get("moment")
    box = body.get("box")
    if not fp or not mid:
        return {"error": "need a film and a moment"}, 400
    if not isinstance(box, list) or len(box) != 4:
        return {"error": "box must be [x, y, w, h] normalised against the active area"}, 400
    mode = body.get("mode") or propagate.TRANSLATE
    scope = body.get("scope") or "none"
    if mode not in propagate.MODES:
        return {"error": "unknown mode %r" % mode}, 400
    if scope != "none" and scope not in propagate.SCOPES:
        return {"error": "unknown scope %r" % scope}, 400
    path = segmap.map_path(MAPS_DIR, fp)
    with _LOCK:
        sm, why = segmap.load(path)
        if not sm:
            return {"error": why}, 404
        target = None
        for m in sm.get("moments") or []:
            if m.get("id") == mid:
                target = m
                break
        if target is None:
            return {"error": "no moment %r in this film" % mid}, 404
        frame = body.get("frame")
        frame = int(target.get("start_frame") or 0) if frame is None else int(frame)
        shots = sm.get("shots") or []
        sid = target.get("shot_id")
        shot = tuple(shots[sid]) if isinstance(sid, int) and 0 <= sid < len(shots) else None
        track = target.get("tracks") or {}
        try:
            if scope == "none":
                track, report = propagate.edit(track, frame, box, mode=mode, shot=shot)
            else:
                track, report = propagate.propagate(track, frame, box, mode=mode, scope=scope,
                                                    shot=shot)
        except Exception as e:
            return {"error": str(e)}, 400
        target["tracks"] = track
        target["manual_box"] = True
        segmap.save(sm, path)
    return {"ok": True, "report": report}, 200


def _trim_action(body):
    """Move a moment's start or end frame. Returns (payload, http status).

    THE DECIDER'S TRIM HANDLES ARE THE FIRST WAY TO CHANGE A MOMENT'S BOUNDS AT ALL (2026-12-26).
    Boxes and decisions could be edited on the card, but a moment that started or ended the wrong
    frame had nowhere to be fixed. Same validation posture as add_manual_moment — frames inside the
    film, end after start — because a trim that pushed a moment past the end of the media would
    produce a card whose review assets could never be built.

    peak_frame follows the trim: the card opens on it and the filmstrip is spread over
    start..end, so a peak left outside the new bounds would point the reviewer at a frame the
    moment no longer covers. observations and track keys are NOT rewritten — they are evidence of
    what the detector saw at those frames, and the renderer samples within the bounds anyway."""
    fp, mid = body.get("fingerprint"), body.get("moment")
    if not fp or not mid:
        return {"error": "need a film and a moment"}, 400
    try:
        a, b = int(body.get("start_frame")), int(body.get("end_frame"))
    except (TypeError, ValueError):
        return {"error": "start and end must be frame numbers"}, 400
    if b <= a:
        return {"error": "end frame must be after start frame"}, 400
    path = segmap.map_path(MAPS_DIR, fp)
    with _LOCK:
        sm, why = segmap.load(path)
        if not sm:
            return {"error": why}, 404
        target = None
        for m in sm.get("moments") or []:
            if m.get("id") == mid:
                target = m
                break
        if target is None:
            return {"error": "no moment %r in this film" % mid}, 404
        total = int((sm.get("media") or {}).get("total_frames") or 0)
        if total and (a < 0 or b > total):
            return {"error": "frames %d-%d are outside the film's %d" % (a, b, total)}, 400
        target["start_frame"] = a
        target["end_frame"] = b
        peak = target.get("peak_frame")
        if isinstance(peak, int):
            target["peak_frame"] = min(max(a, peak), b - 1)
        segmap.save(sm, path)
    return {"ok": True, "moment": mid, "start_frame": a, "end_frame": b}, 200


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
    start_asking_the_noes()
    start_following_renames()
    start_backup()
    supervisor().reset_running()   # no pass can be going on yet: what says so was cut off
    srv = Listener(("0.0.0.0", versions.DISCRETION_PORT), Handler)
    srv.serve_forever()


if __name__ == "__main__":
    main()
