"""The supervisor: one thread, one unit of work, and a resume that derives itself from the filesystem.

ONE THREAD IS THE MUTUAL EXCLUSION. Pass 1 and Pass 2 each want the whole machine — extraction is
decode-bound and the render is eight cores of x265 — so running both is slower than either alone and
leaves the laptop unusable. A single worker taking one item at a time makes that structural instead
of a lock somebody can forget.

RECONCILE ON START, and this is the part that is easy to get wrong. A film left in `pass1_running`
or `pass2_running` is not being run by anybody: the process that was is gone. If the supervisor
respected those states it would sit idle forever waiting for a runner that does not exist; if it
ignored them it would start a second render beside a first. So they are reset to their queued state
at startup, once, before any work is taken — and the resumable segment directory means the render
picks up where it stopped rather than starting over.

EVERY SIDE EFFECT IS INJECTED. `download`, `upload`, `scan`, `render`, `yield_lease` and `now` are
constructor arguments with real defaults, so the ordering and failure handling here are testable
without a NAS, a film, or forty minutes. That is the same seam Visionary's pure `build_*_command`
builders establish, one level up.

ONE FILM AT A TIME, STRAIGHT THROUGH: download, scan, render, checks, upload, with nobody asked anything
in between (the switches were set before Start). What a film leaves on the disk goes when it is done
or out of the queue.
"""

import json
import os
import shutil
import signal
import threading
import time
import traceback

import batch
import cancel
import card
import progress
import procs
import segmap
import stages
import versions
import worklist

STATE_DIR = os.path.expanduser("~/.expurgate")
SCRATCH = os.path.expanduser("~/expurgate-scratch")

# How long to sleep when there is nothing to do. Short enough that submitting a review starts the
# render promptly, long enough that an idle app is not spinning.
# A DOWNLOAD THAT KEEPS FAILING IS PARKED, not retried forever (review 2026-10-07): with the
# pipeline switching itself off once only people's work is left, a film whose source cannot be
# fetched kept it armed — and Visionary paused — indefinitely, taking and returning the lease every
# few seconds. Parked is in memory only: nothing durable is written about a network failure, and the
# next Activate (or Send to render, or Retry) tries again.
DOWNLOAD_ATTEMPTS = 3

IDLE_SECONDS = 5.0
# After a unit of work, not only when idle. A failing film used to be retried at the speed of the
# thread — measured ~60 ticks/second, re-parsing every segment map on each one.
BUSY_SECONDS = 1.0

# Where a film whose pass is over but not finished stands: in line again, and in a state its page
# still lets a person change, continue or remove it in (2026-12-28: "pass2_queued" was none of it).
RUNNING_TO_QUEUED = {"pass1_running": "pass1_queued", "pass2_running": "ready_for_pass_2"}

# HALF THE LEASE TTL. One missed renewal then still leaves a whole TTL of slack before Visionary
# resumes, and the TTL itself stays short — it is the only thing that stops a crashed LocalAngel
# wedging the upscaling queue, so it must not be lengthened to cover a long pass.
LEASE_RENEW_SECONDS = versions.YIELD_LEASE_SECONDS * 0.5


def _noop_lease(*_a, **_k):
    """A yield lease that does nothing, successfully. Used when coexistence is switched off.

    Visionary may not be installed, and Discretion must not refuse to work because its sibling is
    absent. A missing lease is a scheduling inefficiency, not an error."""
    return True, "no lease taken"


def waiting_on_people(wl, maps, parked=None):
    """PURE. What the queue still holds that only a person can move: {review, mask_qc, failed,
    stuck} counts, for the line the header shows when the pipeline switches itself off. `stuck` is a
    film parked after repeated download failures (see DOWNLOAD_ATTEMPTS)."""
    out = {"review": 0, "mask_qc": 0, "failed": 0, "stuck": 0, "decide": 0, "unavailable": 0}
    for item in wl.get("items") or []:
        if item.get("remote_path") in (parked or {}):
            out["stuck"] += 1
            continue
        st = worklist.state_of(item, maps)
        if st in worklist.PASS1_READY and worklist.needs_decision(item):
            out["decide"] += 1
        elif st in worklist.PASS1_READY and worklist.unavailable(item):
            out["unavailable"] += 1
        elif st == "awaiting_review":
            out["review"] += 1
        elif st == "awaiting_mask_qc":
            out["mask_qc"] += 1
        elif st == "failed":
            out["failed"] += 1
    return out


# "on this machine": the engine is as often the Ally as a Mac (user, 2026-12-27), and the
# Ally's log said "on this Mac".
NO_VISIONARY = "no Visionary running on this machine — nothing to yield to"

NOT_THERE = "not found on the NAS"      # transfer.download's own words for a file that is not where it was

# After a restart the active films go on by themselves. A film the whole engine goes down in (its memory, a
# library that takes the process with it) would begin again after each of them, all night, and no other film
# would get its turn (2026-12-30). A pass that fails leaves the engine standing and is no such thing.
WENT_DOWN = 2
BROUGHT_DOWN = "The engine went down twice in the middle of this film"
STOP_SECONDS = 2.0                      # how long an engine that was told to stop waits for the queue file


def end_by(sup, signum):
    """Told to stop: the machine is switched off or the service restarted. What has to be written first is, and
    then the signal does what it always did. `sup` None: no film was ever taken up."""
    try:
        if sup is not None:
            sup.put_down()
    finally:
        signal.signal(signum, signal.SIG_DFL)
        os.kill(os.getpid(), signum)


def settings_lease_pair():
    """(take, release) that ask the Settings switch "Pause Visionary while working" at CALL time.

    The constructor flag `yield_to_visionary` is read once, when the server builds the supervisor;
    a setting changed from the app has to reach the next take and every renewal without a relaunch
    (2026-10-06, Settings). Release is unconditional: giving back a lease nobody holds is benign, and
    a lease taken before the switch went off must still be returned."""
    import visionary

    def take(why):
        try:
            import settings
            on = settings.yield_to_visionary()
        except Exception:  # noqa: BLE001 — unreadable: keep the default, which is to yield
            on = True
        if not on:
            return True, "yielding disabled in Settings"
        # NOTHING TO ASK where Visionary is not running (2026-10-07: LocalAngel works completely
        # without it). Asking anyway POSTed to whatever held the port and logged a refusal every
        # renewal; checked at every take, so a Visionary started mid-pass is asked at the next one.
        if not visionary.running():
            return True, NO_VISIONARY
        return visionary.take(why)

    def release(why):
        if not visionary.running():
            return True, NO_VISIONARY
        return visionary.release(why)

    return take, release


def default_lease_pair(enabled=True):
    """The real (take, release) pair, talking to Visionary on loopback.

    Both directions fail benign: visionary.take returns ok even when Visionary is absent, refuses, or
    predates the endpoint, because the only thing worse than not getting the lease is not running."""
    import visionary
    return visionary.lease_pair(enabled=enabled)


# The sound a render encodes beside its edition, and the note saying the edition passed its gates.
RENDER_SOUND = "audio.eac3"
RENDER_VERIFIED = ".verified.json"


def render_leftovers(out, report):
    """PURE. The local files of a finished edition that nothing will read again: the edition, the
    note that it passed its gates, and its sound. [] unless THIS render's upload was verified
    (pass2 writes the upload stage only after size and sampled ranges matched on the NAS): a
    render that was not uploaded is the only copy there is.

    Live-caught 2026-12-27 on the Ally: Drive's 37.6 GB edition stayed in scratch after it was
    on the NAS, and with it there the next film was refused for room (diskroom) on a disk with
    142 GB free. "The laptop holds one film at a time" was true of the download and never of the
    render. The keyframe index, the Dolby Vision payload and the captions stay: they are small,
    and a second render of the same file starts from them. The fill's working files go too
    (2026-12-28): one of them is the film's own sound in its muted words, kept for the mute
    gate and for nothing after it."""
    up = ((report or {}).get("stages") or {}).get("upload") or {}
    if not out or not up.get("remote"):
        return []
    import soundfill
    return ([out, out + RENDER_VERIFIED, os.path.join(os.path.dirname(out), RENDER_SOUND)]
            + soundfill.leftovers(os.path.dirname(out)))


def render_pieces(folder):
    """The big things a render keeps in `folder` to carry on from: its stretches, the joined picture, the
    sound and what it was made from, and an edition put together. Not the small ones a second render
    of the same file starts from (render_leftovers)."""
    import pass2
    import soundfill
    names = [n for n in os.listdir(folder) if ".mkv" in n or n.startswith((pass2.JOINED_NAME, RENDER_SOUND))]
    return ([os.path.join(folder, n) for n in names] + soundfill.leftovers(folder)
            + [os.path.join(d, n) for top in (os.path.join(folder, "segments"),
                                              os.path.join(folder, soundfill.DIR_NAME, soundfill.KEPT))
               for d, _dirs, files in os.walk(top) for n in files])


def film_dir(scratch, source):
    """PURE. One film's own scan folder: scratch/pass1/<file name without its extension>. Module
    level because the server needs the same answer to find the film's review proxy, and a second
    spelling of the rule would point the player at a folder the scan never wrote."""
    stem = os.path.splitext(os.path.basename(source or ""))[0]
    return os.path.join(scratch, "pass1", stem or "film")


def default_work_functions(state_dir=STATE_DIR, scratch=SCRATCH):
    """(download, scan, render, upload) wired to the real engine.

    THE APP BUILT ITS ONE SUPERVISOR WITH NONE OF THESE. `_download` and `_upload` are guarded by
    `if self._...`, but `_scan` and `_render` are called unconditionally — so every unit of work
    raised TypeError: 'NoneType' object is not callable, tick() caught it, marked the film failed, and
    automation could not run a single film. The injection seam exists so the ordering and failure
    story are testable without a network; it was never given the other half.

    Two things the plain CLI entry points do not do on their own, and the supervisor needs:

      - THE MAP MUST LAND WHERE THE SUPERVISOR READS IT. pass1.run writes it under its own out_dir,
        which is scratch; load_maps reads state_dir/maps. A map left only in scratch means the film's
        state never changes, so it would be re-downloaded and re-scanned on every tick.
      - EACH FILM NEEDS ITS OWN SCRATCH. pass1's default out_dir is one shared directory and review
        asset names are per-moment ("m0000_rep.jpg"), so in a five-film batch each scan overwrote the
        previous film's review pictures. Keyed by source stem, which is known before the fingerprint
        is."""
    import segmap as segmap_mod

    def _still_listed(source):
        wl, _why = worklist.load(worklist.list_path(state_dir))
        name = os.path.basename(source)
        return any(os.path.basename(i.get("remote_path") or "") == name for i in (wl.get("items") or []))

    def _film_dir(source):
        return film_dir(scratch, source)

    def download(remote_path, local_dir, abort=None, local_name=None):
        # `remote_path` is where the file is on the NAS NOW; `local_name` is the name the film
        # was queued under when Magnet has renamed it since (worklist.nas_path, renames.py).
        import transfer
        import streamgate
        # NEVER WHILE PLEX IS STREAMING (Adam's rule; see streamgate). The queue simply waits here,
        # and removing the film still cancels it.
        import progress

        def quiet():
            return streamgate.wait_for_no_stream(
                abort=abort, on_wait=lambda why, waited: progress.waiting(why))
        if not quiet():
            return (False, os.path.join(local_dir, local_name or os.path.basename(remote_path)),
                    cancel.REASON)
        # A STREAM THAT STARTS MID-PULL slows it rather than stopping it (Plex throttle, Settings),
        # and the running step says so instead of just looking slow.
        # The step line says how fast and over which link (progress.TransferReport), and a wait
        # (Ethernet only with no cable, an overloaded NAS, another transfer) says why it waits.
        xfer = progress.TransferReport(link=transfer.link_now)
        limiter = streamgate.StreamLimiter(on_change=xfer.throttled)

        def ready(block):
            # ASKED AGAIN once the transfer gate is held (transfer._gated): a wait for the gate
            # behind another app's transfer can make the answer above stale (review 2026-10-07).
            if block:
                return quiet()
            return not (streamgate.throttle_enabled() and streamgate.streaming()[0])
        ok, local, why = transfer.download(remote_path, local_dir, abort=abort, limit=limiter,
                                           on_progress=xfer.bytes, on_wait=progress.waiting,
                                           ready=ready, local_name=local_name)
        if ok:
            ok, beside = _sidecars(remote_path, local, abort, quiet)
            why = "%s; %s" % (why, beside) if ok else beside
        return ok, local, why

    def _sidecars(remote_path, local, abort, quiet):
        """(ok, what became of it). Subtitle files beside the film on the NAS, for pass1's cross-check
        (subtitles.py) — into the film's own scratch folder, which the download sweep never touches.
        Only before a scan (a film that already has its subtitles.json is being rendered, and needs
        none), and never during a stream with the Plex throttle up: kilobytes, but the rule is every
        precaution. A look nobody could make is a failed try of the download, not "there are none": the
        film is on this disk by then, so the next try is this look alone (2026-12-29)."""
        import probe
        import progress
        import resume
        import subtitles
        import transfer
        film_dir = _film_dir(local)
        # THE FOLDER IS FOUND BY THE FILE'S NAME ALONE. What another file of that name left there is not
        # this film's: its subtitle files were read for it, and its pictures could be taken for its own.
        if resume.of_another_file(film_dir, probe.fingerprint(local)):
            shutil.rmtree(film_dir, ignore_errors=True)
        if os.path.exists(os.path.join(film_dir, subtitles.FILE_NAME)):
            return True, "sidecars: already read"
        if not quiet():
            return False, cancel.REASON
        got, why = transfer.fetch_sidecars(remote_path, os.path.join(film_dir, "subs", "sidecar"),
                                           subtitles.match_sidecars, abort=abort,
                                           on_wait=progress.waiting)
        if got is None:
            return False, ("the film is here, but the subtitle files beside it could not be looked "
                           "for: %s" % why)
        return True, "sidecars: %s" % why

    def scan(source, tier, abort=None, plan=None):
        import pass1
        sm, report = pass1.run(source, out_dir=_film_dir(source), tier=tier, abort=abort,
                               plan=plan)
        if (report or {}).get("cancelled"):
            # A REMOVED film's frames go with it — nothing else would ever take them (a cancelled
            # 48-minute episode leaves about a gigabyte). A film still QUEUED was paused by Deactivate
            # and keeps every byte: its next scan continues from them (resume.py, 2026-10-07).
            if not _still_listed(source):
                shutil.rmtree(_film_dir(source), ignore_errors=True)
            return None, report
        if sm is not None:
            segmap_mod.save(sm, segmap_mod.map_path(os.path.join(state_dir, "maps"),
                                                    sm["fingerprint"]))
        return sm, report

    def render(source, sm, remote_dir, abort=None):
        import pass2
        import settings as settings_mod
        mpath = segmap_mod.map_path(os.path.join(state_dir, "maps"), sm["fingerprint"])
        # Beside the original unless the "deliver_to" setting names another folder (read here, at
        # use time, so a change applies to the next film without a relaunch).
        dest = settings_mod.deliver_to(settings_mod.path_for(state_dir)) or remote_dir
        # The scan's small copy of the film: the lines that say what is going on behind a
        # black screen are made from it (describe.py).
        # The "AI summaries" switch, read here for the same reason: off, the model is not asked.
        # And the fill's: off, a muted word is plain silence and no model is loaded for it.
        return pass2.run(mpath, source, upload_to=dest, abort=abort,
                         proxy=os.path.join(_film_dir(source), "proxy.mp4"),
                         summaries=settings_mod.ai_summaries(settings_mod.path_for(state_dir)),
                         sound_fill=settings_mod.sound_fill(settings_mod.path_for(state_dir)),
                         stages_file=stages.path_for(state_dir))

    # No pass1 upload function. The review assets stay in scratch, which _cleanup_source does not
    # touch — it deletes the 33 GB source and nothing else — so review works from the local copy.
    # Uploading them to the NAS is what review-from-another-machine needs, and that is not built.
    return download, scan, render, None


def file_is_open(path, lsof="/usr/sbin/lsof"):
    """Is any process holding `path` open? Used by the sweep so it never unlinks a file in use.

    `lsof -t -- <path>` prints one pid per holder and exits 0, or prints nothing and exits 1.

    FAILS TOWARD OPEN. If lsof is missing, times out or says something unexpected, the answer is
    "yes, keep it". The two mistakes are not symmetric: keeping a stray file costs disk until the
    next sweep, while unlinking one a decode or a download is using loses a file someone meant to
    keep — and on a 30 GB source, an hour of downloading."""
    import subprocess
    try:
        r = subprocess.run([lsof, "-t", "--", path], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return True
    if r.returncode == 1 and not (r.stdout or "").strip():
        return False
    return True


# THE AI-SESSION PAUSE (Adam, 2026-12-26, the Ally move: "an ai session should automatically pause
# any processing in expurgate until the ai session is done"). local-ai's backend on 127.0.0.1:11435
# answers only while it is awake, and stays awake between a session's requests — the session IS the
# backend's lifetime, so a poll of /health says whether a chat is open. While it answers, LocalAngel
# starts no new work and SIGSTOPs its children (procs.freeze) so a chat does not fight a 33 GB scan
# for the GPU; when the backend idles out or is closed, the children are SIGCONTed back. Any HTTP
# answer counts as up — even a 400 from the gated proxy means something is listening.
AI_HEALTH_URL = "http://127.0.0.1:11435/health"
AI_POLL_SECONDS = 2.0
AI_PROBE_TIMEOUT = 1.5
# ONE answer pauses, TWO refusals in a row resume (see AiSessionPause for why it is this way round).
AI_FAILS_TO_RESUME = 2


def _http_probe(url=AI_HEALTH_URL):
    """True when something answers on the health port. Pure plumbing: HTTPError (a 4xx/5xx answer)
    is proof of life too; only refused/timeout/DNS failures mean the session is gone."""
    import urllib.error
    import urllib.request
    req = urllib.request.Request(url)
    try:
        with urllib.request.urlopen(req, timeout=AI_PROBE_TIMEOUT) as r:
            r.read()
        return True
    except urllib.error.HTTPError:
        return True
    except Exception:  # noqa: BLE001 — anything else is "no session"
        return False


def _session_probe():
    """True from the moment a session is on its way: its unit has a process (card.py), or its
    port answers. The port alone came too late (2026-12-28): it opens once the AI's model is on
    the graphics card, and the model could not get there while this engine held the card."""
    return card.session_in_use() or _http_probe()


class AiSessionPause(object):
    """The pause switch's other half: watches the AI session and freezes the engine's children.

    THE RULE (Adam, 2026-12-26): "an ai session should automatically pause any processing in
    expurgate until the ai session is done". The backend answers on 11435 only WHILE a session is
    awake, so an answer means freeze and silence means carry on.

    REVIEW 2026-12-27 — THE FIRST VERSION WAS INVERTED. It paused after two FAILED probes and
    resumed on a success: scans ran flat out against a live chat, then sat frozen for good the
    moment the chat ended (its "armed" latch existed only to keep a machine with no backend from
    freezing forever under that upside-down rule). The latch is gone because the right rule does
    not need it: a machine where nothing listens on 11435 simply never sees an answer.

    One answer pauses (a refused connection cannot be mistaken for an answer, so there is nothing
    to debounce). AI_FAILS_TO_RESUME refusals in a row resume, so one dropped probe in the middle
    of a chat does not thaw a scan for two seconds.

    `check()` is one polling cycle, synchronous, with everything injectable so the whole state
    machine is testable without a network."""

    REASON = card.SESSION

    def __init__(self, probe=None, on_pause=None, on_resume=None, sleep=None,
                 poll=AI_POLL_SECONDS, enabled=None, wanted=None, busy=None, now=None):
        self._probe = probe or _session_probe
        # While a film stands still it says so where the AI looks (card.WANTED_PATH; `wanted` None: nobody does).
        # An engine with nothing in hand (`busy`) waits for nothing, and the model may stay where it is.
        self._mark, self._busy, self._now = card.Wanted(wanted), busy or (lambda: True), now or time.monotonic
        self._on_pause = on_pause or (lambda n: None)
        self._on_resume = on_resume or (lambda n: None)
        self._sleep = sleep or time.sleep
        self._poll = poll
        self._enabled = enabled          # callable; None reads the Settings switch each cycle
        self._paused = False
        self._fails = 0

    @property
    def paused(self):
        return self._paused

    def _setting_on(self):
        if self._enabled is not None:
            return bool(self._enabled())
        try:
            import settings
            return settings.pause_for_ai_session()
        except Exception:  # noqa: BLE001 — unreadable: keep protecting the session
            return True

    def _resume(self):
        self._paused = False
        self._fails = 0
        self._mark.take_back()
        self._on_resume(procs.unfreeze())
        progress.stop_waiting(self.REASON)

    def check(self):
        """One poll. Returns the paused state after applying the transitions. Idempotent; safe to
        call at any cadence."""
        try:
            up = bool(self._probe())
        except Exception:  # noqa: BLE001 — a probe that raises is a probe that failed
            up = False
        self._fails = 0 if up else self._fails + 1
        on = self._setting_on()
        if self._paused:
            # Off resumes with the session still awake: the point of the toggle is to hand the
            # machine back at once.
            if not on or self._fails >= AI_FAILS_TO_RESUME:
                self._resume()
        elif on and up:
            self._paused = True
            self._on_pause(procs.freeze())
            progress.waiting(self.REASON)
        if self._paused and self._busy():
            self._mark.say(self._now())
        return self._paused

    def run(self, stop=None):
        """The watcher loop, until `stop` (an Event) sets. Runs on the supervisor's helper thread;
        any exception is a failed poll, never a dead watcher.

        IT THAWS ON THE WAY OUT. Deactivate ends this loop; children left SIGSTOPped would hold
        their files and the GPU with nobody left to wake them, and the SIGTERM that cancellation
        sends cannot land on a stopped process."""
        try:
            while stop is None or not stop.is_set():
                try:
                    self.check()
                except Exception:  # noqa: BLE001
                    pass
                self._sleep(self._poll)
        finally:
            if self._paused:
                try:
                    self._resume()
                except Exception:  # noqa: BLE001
                    self._paused = False


class Supervisor(object):
    """Drains the work list. Survives restart. Never runs two stages at once."""

    def __init__(self, state_dir=STATE_DIR, scratch=SCRATCH, download=None, upload=None,
                 batch_id=None,
                 scan=None, render=None, take_lease=None, release_lease=None, now=None,
                 on_event=None, sleep=None, yield_to_visionary=True,
                 lease_renew_seconds=LEASE_RENEW_SECONDS, is_open=None, auto_stop=True,
                 ai_probe=None, ai_sleep=None, ai_enabled=None, refresh=None,
                 disk_free=None, remote_size=None, disk_settle=None, outdated=None, remote_picture=None,
                 remote_look=None):
        self.state_dir = state_dir
        self.scratch = scratch
        # `refresh(queued path) -> bool`: read Magnet's rename record now and say whether this
        # film moved (renames.refresh). None in tests and wherever nothing follows renames.
        self._refresh = refresh
        # ROOM FOR THE FILM, asked before its first byte (diskroom.py): `disk_free(folder)` is the
        # GB free where THIS engine works and `remote_size(nas path)` the film's bytes on the NAS.
        # Either one None: nothing is asked, which is every test that does not hand both in.
        self._disk_free = disk_free
        self._remote_size = remote_size
        # `remote_picture(nas path, bytes)`: how many of them are its picture. None: nobody says, all of them.
        self._remote_picture = remote_picture
        # `remote_look(nas path, folder)`: why no edition can be made of the file there, or None (transfer.unusable).
        self._remote_look = remote_look
        # `disk_settle()`: have the disk write down what it has been told (diskroom.settle),
        # called before a "no room" is believed. None: the first reading is the answer.
        self._disk_settle = disk_settle
        # `outdated(map) -> why, or ""`: is a map that waits for its render still what a scan would make
        # (scanmade.older)? None: nobody asks.
        self._outdated = outdated
        self._download = download
        self._upload = upload
        self._scan = scan
        self._render = render
        if take_lease is None and release_lease is None:
            take_lease, release_lease = (settings_lease_pair() if yield_to_visionary
                                         else default_lease_pair(False))
        self._take_lease = take_lease or _noop_lease
        self._release_lease = release_lease or _noop_lease
        self._now = now or (lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        self._sleep = sleep or time.sleep
        self._on_event = on_event or (lambda kind, detail: None)
        self._lease_renew_seconds = lease_renew_seconds
        self._is_open = is_open or file_is_open
        self._thread = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        # One batch record per calendar day. Not per supervisor start: the runner is restarted
        # whenever the app is, and a batch that reset on restart would report a five-film night as
        # five separate one-film batches and lose every cross-film median.
        self._batch_id = batch_id or time.strftime("%Y-%m-%d", time.localtime())
        self._batch = None
        self.last_error = None
        self.current = None                 # (kind, remote_path) while working
        # LIVE PIPELINE RECORDS (progress.py), one per film, saved beside the work list. Only this
        # supervisor writes the file; the server reads live copies through pipeline_for().
        self._pipes = None
        self._pipe_lock = threading.Lock()
        self._pipe_saved = 0.0
        self.lease_state = None             # what Visionary last said about the lease, for the header
        self._lease_stop = None             # the running pass's renewer, so disarm() can end it early
        self._lease_why = None              # ...and what it was taken for, for lease_now()
        # ONE LOCK FOR EVERY LEASE CHANGE (review 2026-10-06). Settings and Deactivate act from the
        # HTTP thread while the pass takes and returns the lease on this one; unserialised, a switch
        # landing mid-take released nothing, and a take landing after the pass's release left
        # Visionary held for a full TTL with nothing running. `_lease_active` is "a pass wants the
        # lease" — from its first take to its final release.
        self._lease_lock = threading.Lock()
        self._lease_active = False
        # THE PASS IS ONLY WAITING (a Plex stream, another transfer, a retry): it is not using the
        # machine, so Visionary is not held off for it. Set by _pipe_changed from the live record.
        self._lease_idle = False
        # AUTO-DEACTIVATE (user-dictated 2026-10-07): "once everything is done being processed in the
        # pipeline that can be processed mechanically, the activate needs to deactivate
        # automatically". What is left then needs a person — a review, a failed film, a mask QC —
        # and an armed runner with nothing to do is the thing Visionary keys its yield on.
        self._auto_stop = auto_stop
        self.stopped_because = None         # {"auto", "why", "at"} for the header
        self._dl_fails = {}                 # remote path -> consecutive download failures
        self._ul_fails = {}                 # the same for its upload
        self._parked = {}                   # remote path -> why it is skipped until it is activated again
        self._short = {}                    # remote path -> the room it lacked, as numbers (_no_room)
        # AI-SESSION PAUSE: the watcher thread, started idempotently with start(). Probe, cadence and
        # the Settings read are injectable so tests drive the state machine without a backend.
        self._ai = AiSessionPause(probe=ai_probe, sleep=ai_sleep, enabled=ai_enabled,
                                  on_pause=self._ai_paused, on_resume=self._ai_resumed,
                                  wanted=None if ai_probe else card.wanted_path(),
                                  busy=lambda: self.current is not None)
        self._ai_thread = None
        self._reset_due = False             # re-armed: reconcile before the next film is taken

    def _setting(self, key):
        """A whole-number setting, read now from THIS supervisor's state folder (a test's is its
        own temp folder, so no test reads the real settings file)."""
        import settings
        return settings.whole(key, settings.path_for(self.state_dir))

    # ---- live pipeline records -----------------------------------------------------------------

    def _pipes_path(self):
        return os.path.join(self.state_dir, "pipelines.json")

    def _pipes_loaded(self):
        if self._pipes is None:
            try:
                with open(self._pipes_path()) as f:
                    self._pipes = json.load(f)
            except (OSError, ValueError):
                self._pipes = {}
        return self._pipes

    def _pipe(self, path):
        with self._pipe_lock:
            pipes = self._pipes_loaded()
            if path not in pipes:
                pipes[path] = progress.new()
            return progress.migrate(pipes[path])

    def pipeline_for(self, path):
        """A copy of `path`'s live record for the app, or None if this film has never run."""
        with self._pipe_lock:
            p = self._pipes_loaded().get(path)
            return json.loads(json.dumps(p)) if p else None

    def forget_pipeline(self, path):
        """Drop `path`'s step record, in memory and on disk. A film taken off the queue, or put
        on it afresh, starts a new life: the record of an earlier run would show steps as done
        that this run has not started (live-caught 2026-12-27: Drive, queued again two months
        after its last scan, opened with "download done" and its October review count)."""
        with self._pipe_lock:
            if self._pipes_loaded().pop(path, None) is None:
                return False
        self._save_pipes()
        return True

    def _pipe_changed(self, _p):
        self._follow_waiting(bool((_p or {}).get("waiting")))
        if time.time() - self._pipe_saved > 2.0:
            self._save_pipes()

    def _follow_waiting(self, waiting):
        """VISIONARY STEPS ASIDE ONLY WHILE EXPURGATE NEEDS THE MACHINE (user-dictated
        2026-12-27: "visionary is using it and should step aside gracefully if expurgate needs
        it"). Live-caught the same hour: a film held at the download because someone was
        streaming from Plex kept Visionary paused the whole time, for a wait that uses nothing.
        The live record says when a pass is only waiting (progress.wait) and when it moves again
        (any step or tick clears it): the lease goes back at the first, and is taken again at the
        second. The pass's renewer skips its takes in between."""
        if waiting == self._lease_idle:
            return
        self._lease_idle = waiting
        if not self._lease_active:
            return
        if waiting:
            self.release_now("waiting, not working")
        else:
            self.lease_now()

    def _save_pipes(self):
        with self._pipe_lock:
            pipes = self._pipes_loaded()
            try:
                os.makedirs(self.state_dir, exist_ok=True)
                tmp = self._pipes_path() + ".part"
                with open(tmp, "w") as f:
                    json.dump(pipes, f)
                os.replace(tmp, self._pipes_path())
                self._pipe_saved = time.time()
            except OSError:
                pass

    def _pipe_crashed(self, path, error):
        """An EXCEPTION out of a pass: by the time it reaches tick the pass's `finally` has already
        let go of the live record, so the step it died in is marked failed on the stored record here.
        Live-caught 2026-10-07: Drive's scan died on `import numpy` and its timeline went on showing
        "Detect nudity, running" with nothing saying anything had gone wrong."""
        if not path:
            return
        pipe = self._pipe(path)
        with self._pipe_lock:
            s = progress.running(pipe)
            progress.fail(pipe, s["key"] if s else "detect", error, time.time())
        self._save_pipes()

    def _pipe_failed(self, p, error):
        s = progress.running(p)
        progress.failed(s["key"] if s else "detect", error)

    # ---- state -------------------------------------------------------------------------------

    def _maps_dir(self):
        return os.path.join(self.state_dir, "maps")

    def load_maps(self):
        """{fingerprint: segmap} for every map on disk. The single source of truth for film state."""
        return self.load_maps_report()[0]

    def load_maps_report(self):
        """({fingerprint: segmap} usable, {fingerprint: why} present but NOT usable).

        The second half matters more than it looks. A map that parses but fails its schema check used
        to be dropped silently, and a film with no map in hand reads as `unscanned` — which is in
        PASS1_READY, so the supervisor would re-download and re-SCAN it, overwriting the review the
        unusable map was holding. Pass 2 refuses the same map outright. Two halves of the app
        disagreeing about one file is the thing to avoid, so an unusable map now blocks its film."""
        out, bad = {}, {}
        d = self._maps_dir()
        if not os.path.isdir(d):
            return out, bad
        for name in sorted(os.listdir(d)):
            if not name.endswith(".json"):
                continue
            sm, why = segmap.load(os.path.join(d, name))
            fp = (sm or {}).get("fingerprint") or os.path.splitext(name)[0].split("-")[-1]
            if sm and why == "loaded" and sm.get("fingerprint"):
                out[sm["fingerprint"]] = sm
            elif fp:
                bad[fp] = why or "unreadable"
        return out, bad

    def load_list(self):
        wl, _why = worklist.load(worklist.list_path(self.state_dir))
        return wl

    def save_list(self, wl):
        worklist.save(wl, worklist.list_path(self.state_dir), self._now())

    def reconcile(self):
        """Reset films whose runner is gone. Returns the fingerprints it reset.

        Called ONCE before any work is taken. `*_running` means a process that no longer exists was
        working on it — respecting that state would idle forever, ignoring it would double-render."""
        reset = self.reset_running()
        self.sweep_downloads()
        return reset

    def reset_running(self):
        """The first half of `reconcile`, which the engine also does as it comes up: a film it was
        working on when it went down is in line again, not "rendering" on a page that then
        refuses to continue it or let it go."""
        reset = []
        for fp, sm in self.load_maps().items():
            old = sm.get("state")
            new = RUNNING_TO_QUEUED.get(old)
            if not new:
                continue
            sm["state"] = new
            sm["state_detail"] = "reset on supervisor start: the runner that held it is gone"
            segmap.save(sm, segmap.map_path(self._maps_dir(), fp), self._now())
            reset.append(fp)
        if reset:
            self._on_event("reconciled", {"reset": reset})
        return reset

    def _back_in_line(self, fp):
        """A pass stopped by Deactivate leaves its film in line at once. Its map used to say
        "rendering" until the next Activate (2026-12-28), and nothing else could be done with
        the film meanwhile."""
        if not fp:
            return
        path = segmap.map_path(self._maps_dir(), fp)
        sm, _why = segmap.load(path)
        new = RUNNING_TO_QUEUED.get((sm or {}).get("state"))
        if new:
            sm["state"] = new
            sm["state_detail"] = "stopped by Deactivate; it carries on from there"
            segmap.save(sm, path, self._now())

    def clear_stages(self):
        """Take what was made of films that left the queue away: their part-sent editions off the NAS
        (stages.py), and their renders' pieces off this disk. Never raises, and never reads a queue
        it could not load as an empty one: that would take away what a queued film is going to
        continue from."""
        try:
            wl, why = worklist.load(worklist.list_path(self.state_dir))
            if why != "loaded":
                return
            where = stages.path_for(self.state_dir)
            films = set(i.get("fingerprint") for i in wl["items"])
            for final, ok, said in stages.discard(where, stages.left(stages.load(where), films)):
                self._on_event("stage_discarded" if ok else "stage_discard_failed",
                               {"path": final, "why": said})
            self._clear_renders([i.get("fingerprint") for i in wl["items"]])
        except Exception as e:  # noqa: BLE001 — housekeeping must not fail a pass
            self._on_event("stage_discard_failed", {"path": None, "why": str(e)[:200]})

    def _clear_renders(self, queued):
        """The pieces of a film removed in the middle of its render: up to three times the film, and
        nothing took them away (2026-12-29). `queued` is every queued film's fingerprint; one that
        has none yet, or a map that cannot be read, may be the very film's: then it waits."""
        root = os.path.join(self.scratch, "pass2")
        maps, unread = self.load_maps_report()
        if unread or not all(queued) or not os.path.isdir(root):
            return
        for fp in sorted(set(os.listdir(root)) - set(queued) - set(maps)):
            folder, freed = os.path.join(root, fp), 0
            for p in render_pieces(folder) if os.path.isdir(folder) else ():
                if os.path.isfile(p):
                    size = os.path.getsize(p)
                    os.unlink(p)
                    freed += size
            if freed:
                self._on_event("cleanup", {"path": folder, "freed_bytes": freed})

    # ---- one unit of work --------------------------------------------------------------------

    def tick(self):
        """(kind, detail). Do at most one unit of work. `kind` is None when there was nothing to do.

        Synchronous and side-effect-injected so the whole ordering and failure story is testable
        without a network."""
        # PAUSED FOR A CHAT: no new work starts while the AI session holds the GPU (2026-12-26).
        # Returned as (None, REASON), which is what _loop already handles as "no work this tick" —
        # and _finish_if_drained re-checks the REAL work list under its lock, so a paused tick can
        # never auto-stop a pipeline that has films left.
        if self._ai.paused:
            return None, AiSessionPause.REASON
        wl = self.load_list()
        maps, bad = self.load_maps_report()
        kind, item = worklist.next_work(self._workable(wl, maps), maps)
        if not kind:
            return None, "idle"
        ok, rwhy = self.ready(kind)
        if not ok:
            self.last_error = rwhy
            return None, rwhy
        fp = item.get("fingerprint")
        if fp and fp in bad:
            # Refused, not re-scanned. See load_maps_report.
            self._mark_item_failed(item, "segment map unusable: %s" % bad[fp])
            self._settle()
            self._on_event("map_unusable", {"path": item.get("remote_path"), "why": bad[fp]})
            return None, "map unusable: %s" % bad[fp]
        if not self._take_up(item.get("remote_path")):
            return None, "switched off"
        self.current = (kind, item.get("remote_path"))
        try:
            if kind == "pass1":
                return self._run_pass1(item)
            return self._run_pass2(item, maps)
        except Exception as e:                      # a runner thread that dies takes the app with it
            self.last_error = "%s: %s" % (type(e).__name__, e)
            self._on_event("error", {"kind": kind, "path": item.get("remote_path"),
                                     "error": self.last_error,
                                     "traceback": traceback.format_exc()[-2000:]})
            self.last_error = self._in_words(self.last_error)
            self._fail(item, maps, self.last_error)
            self._pipe_crashed(item.get("remote_path"), self.last_error)
            return kind, "failed: %s" % self.last_error
        finally:
            self.current = None
            self._settle(item.get("remote_path"))

    def _workable(self, wl, maps):
        """The work list as the runner may see it: the one film whose turn it is (worklist.on_turn), of
        those activated in their panes and not set aside; nobody else's film is touched."""
        one = worklist.on_turn(wl, maps, self._parked)
        return dict(wl, items=[one] if one else [])

    def _take_up(self, path):
        """The film's turn begins, unless it was deactivated since the list was read."""
        with worklist.LOCK:
            wl = self.load_list()
            if not worklist.take_up(wl, path):
                return False
            self.save_list(wl)
            return True

    def _settle(self, path=None):
        """The pass of `path` came to its end. A film that is finished or has failed switches itself off."""
        with worklist.LOCK:
            wl = self.load_list()
            ended = worklist.ended(wl, path)
            if worklist.settle(wl, self.load_maps()) or ended:
                self.save_list(wl)

    def put_down(self):
        """The engine was told to stop, and that is no crash: the pass that ends with it is not counted
        (WENT_DOWN), and the film goes on where it was. Was it written down?

        THE LOCK IS NOT GIVEN BACK: the process ends with it, and no other pass is begun until then. Its helpers
        are still at work meanwhile (KillMode=mixed in deploy/expurgate.service): had they been told to stop in the
        same moment, the pass would have found the time to call the film failed."""
        if not worklist.LOCK.acquire(timeout=STOP_SECONDS):
            return False
        wl = self.load_list()
        if any([worklist.ended(wl, i.get("remote_path")) for i in wl.get("items") or []]):
            self.save_list(wl)
        return True

    def _brings_it_down(self, path):
        """Why this film is not begun once more by itself, or None (WENT_DOWN)."""
        n = max([worklist.went_down(i) for i in self.load_list().get("items") or [] if i.get("remote_path") == path] or [0])
        return BROUGHT_DOWN if n >= WENT_DOWN else None

    def _still_active(self, path):
        return any(i.get("remote_path") == path for i in worklist.lined_up(self.load_list()))

    def parked(self):
        """A copy of the parked films, {remote path: why}, for the state payload."""
        return dict(self._parked)

    def _nas(self, item):
        """Where this film's file is on the NAS NOW, read from the queue file each time it is
        asked. The `item` a pass was started with is a copy from before it began, and Magnet can
        rename a file during an hour-long scan: the render must upload beside the file where it
        is by then (Visionary re-points its work items before every stage for the same reason)."""
        path = item.get("remote_path")
        for i in (self.load_list().get("items") or []):
            if i.get("remote_path") == path:
                return worklist.nas_path(i)
        return worklist.nas_path(item)

    def _fetch(self, item, abort):
        """Download the film from where it is now, under the name it was queued with.
        (ok, local path, reason, the NAS path that was asked for)."""
        path = item["remote_path"]
        src = self._nas(item)
        # Only a renamed film passes the name: every other call is exactly what it always was.
        named = {"local_name": os.path.basename(path)} if src != path else {}
        ok, local, why = self._download(src, os.path.join(self.scratch, "in"), abort=abort,
                                        **named)
        return ok, local, why, src

    def _fetched(self, step, why):
        """The film is on this disk, so `step` is finished. One that found it already here says
        that and carries no time: Pulp Fiction's finished page read "Download 0.4 s" and "Fetch
        for render 0.7 s" for a 46 GB film (live-caught 2026-12-28, the pipeline switched off
        and on again mid-scan), the reading Adam called a bug on 2026-10-07 ("why was the
        nudity check zero seconds"). The line does not say WHEN it got here: for the render's
        fetch in a film that runs straight through, that was this run's own Download step."""
        import transfer
        if transfer.already_here(why):
            progress.reused(step, "already on this disk; checked against the NAS")
        else:
            progress.done(step)

    def _moved_meanwhile(self, item, src):
        """A download failed asking for `src`. Read the rename record now; True when the film is
        somewhere else because of it, so the miss is the old name's and not the film's. Without
        this a rename written in the last minute costs the film one of its three attempts, and
        three of them park it (2026-12-27: Drive, parked as "not found on the NAS")."""
        if not self._refresh:
            return False
        try:
            self._refresh(item.get("remote_path"))
        except Exception as e:  # noqa: BLE001 — a failed re-read is just a failed download
            self._on_event("rename_refresh_failed", {"path": item.get("remote_path"),
                                                     "why": str(e)[:200]})
            return False
        return self._nas(item) != src

    def unpark(self, paths, why="its file was renamed on the NAS and has been followed"):
        """Films whose file Magnet has just moved (renames.FOLLOWED): a download parked under the
        old location is free to try the new one at the next tick, with a clean count, and is active
        again, as it was until it was set aside. Also a film that was activated in its pane
        (server.start_film). Returns the ones that were parked."""
        freed = [p for p in paths if p in self._parked]
        for p in paths:
            self._parked.pop(p, None)
            self._dl_fails.pop(p, None)
            self._ul_fails.pop(p, None)
        if freed:
            with worklist.LOCK:
                wl = self.load_list()
                for p in freed:
                    worklist.switch(wl, p, True)
                self.save_list(wl)
        for p in freed:
            self._on_event("download_unparked", {"path": p, "why": why})
        return freed

    def _download_failed(self, path, step, why):
        """Count a failed download; park the film after the "Tries before a film is set aside"
        setting in a row (DOWNLOAD_ATTEMPTS by default), saying so on the film's own step so the
        timeline shows what needs doing."""
        self._try_failed(self._dl_fails, path, step, "download failed", self._in_words(why))

    def _try_failed(self, fails, path, step, what, why):
        n = fails.get(path, 0) + 1
        fails[path] = n
        limit = self._setting("download_attempts")
        why = why[len(what):].lstrip(": ") if why.startswith(what) else why
        if n < limit:
            progress.waiting("%s (attempt %d of %d), will retry: %s" % (what, n, limit, why))
            return
        self._set_aside(path, step, "%s %s: %s"
                        % (what, "once" if n == 1 else "%d times" % n, why))

    def _set_aside(self, path, step, reason):
        """Park the film until it is activated again, with the reason on its own step. What it lacks is
        noted on the film (worklist "lacks"): while that is so its pane has the reason in the button's
        place (server._cannot_start), for pressing it would only end here once more."""
        self._parked[path] = reason
        short = self._short.pop(path, None)
        lacks = {"room": short} if short else {"file": True} if NOT_THERE in reason else None
        with worklist.LOCK:
            wl = self.load_list()
            worklist.switch(wl, path, False)
            for i in wl.get("items") or []:
                if i.get("remote_path") == path and lacks:
                    i["lacks"] = lacks
            self.save_list(wl)
        self._dl_fails.pop(path, None)
        self._ul_fails.pop(path, None)
        progress.failed(step, "%s. Activate to try again." % reason)
        self._on_event("download_parked", {"path": path, "why": reason})

    def _wrong_kind(self, item, abort=None):
        """Why the app cannot make an edition of this film's file, asked before its first byte, or None. A file that
        cannot be asked is not refused: the scan asks the whole of it."""
        try:
            return self._remote_look and self._remote_look(self._nas(item), self.scratch, abort=abort, on_wait=progress.waiting)
        except Exception:  # noqa: BLE001 — what cannot be asked is not a refusal
            return None

    def _no_room(self, item, abort=None):
        """Why this film may not start for lack of disk, or None when it may. The need is the
        film's own, from its size on the NAS, against the disk THIS engine works on, wherever
        that is; what the film already holds there (its download, a render to carry on from) is
        room it has paid for. A size or a disk that cannot be read is not a refusal."""
        if not (self._disk_free and self._remote_size):
            return None
        import diskroom
        path = item["remote_path"]
        try:
            size = self._remote_size(self._nas(item), abort=abort, on_wait=progress.waiting)
            free = self._disk_free(self.scratch)
        except Exception:  # noqa: BLE001 — what cannot be asked is not a refusal
            return None
        picture = None
        try:
            if self._remote_picture and size:
                picture = self._remote_picture(self._nas(item), size, abort=abort, on_wait=progress.waiting)
        except Exception:  # noqa: BLE001 — then the whole file is taken for picture
            pass
        mine = [os.path.join(self.scratch, "in", os.path.basename(path))]
        if item.get("fingerprint"):
            mine.append(os.path.join(self.scratch, "pass2", item["fingerprint"]))
        held = diskroom.held_gb(mine)
        ok, why = diskroom.verdict(free, size, held, picture)
        if not ok and self._disk_settle:
            # A "NO" IS ASKED TWICE (live-caught 2026-12-27 on the Ally): the film before this
            # one was deleted a moment ago, and its room is not free until the disk has
            # written that down (diskroom.settle). Drive was set aside for 35 GB that came
            # back by itself seconds later, and a batch would have stopped after one film.
            try:
                self._disk_settle()
                free = self._disk_free(self.scratch)
            except Exception:  # noqa: BLE001 — the first reading stands
                return why
            ok, why = diskroom.verdict(free, size, held, picture)
        if not ok:
            self._short[path] = {"size": size, "picture": picture, "held": held}
        return None if ok else why

    def _in_words(self, why):
        """A failure's reason for a person: the disk, when that was it (diskroom.full). Never of an
        upload: "no space left" is the NAS's there."""
        import diskroom
        try:
            free = self._disk_free(self.scratch) if self._disk_free else None
        except Exception:  # noqa: BLE001 — what cannot be asked is not known
            free = None
        said = diskroom.full(why, free)
        if said:
            self._on_event("disk_full", {"error": why, "free_gb": free})
        return said or why

    def _fail(self, item, maps, reason):
        """Record the failure ON THE FILM, so review shows it instead of the queue quietly stalling."""
        fp = item.get("fingerprint")
        sm = maps.get(fp) if fp else None
        if not sm:
            # NO MAP MEANS NO PLACE TO PUT THE STATE, and returning here was how a film the scanner
            # refuses became immortal: with no fingerprint its state reads `unscanned`, which is in
            # PASS1_READY, so it was re-downloaded and re-scanned on every tick and no other film in
            # the queue ever got a turn. The item is the only durable thing that exists at that point.
            self._mark_item_failed(item, reason)
            return
        ok, _why = segmap.set_state(sm, "failed", reason[:400])
        if ok:
            segmap.save(sm, segmap.map_path(self._maps_dir(), fp), self._now())

    def _mark_item_failed(self, item, reason):
        """Record a failure on the WORK LIST for a film that has no map to carry one."""
        path = item.get("remote_path")
        with worklist.LOCK:
            wl = self.load_list()
            for i in wl.get("items") or []:
                if i.get("remote_path") == path:
                    i["failed"] = (reason or "")[:400]
                    i["note"] = (reason or "")[:300]
            self.save_list(wl)

    def _still_queued(self, path):
        """Is `path` still on the work list?

        THE ONE WINDOW A TOKEN CANNOT COVER. `cancel.cancel` refuses to create a token for work that
        has not announced itself — a set event left lying in the table would abort a re-add of the
        same film weeks later — which leaves a removal that lands between `next_work` choosing a film
        and `_run_pass1` taking its token with nothing to set. So the durable record is asked
        directly, here and again after the download, which is the ten-minute gap where a person
        actually notices they queued the wrong thing."""
        if not path:
            return True
        wl = self.load_list()
        return any(i.get("remote_path") == path for i in (wl.get("items") or []))

    def _stopped_first(self, token, path):
        """Deactivate pressed before this pass had a token to cancel (2026-12-28). `disarm` raises
        the stop flag and THEN reaches for the token; a pass that had not taken one yet ran to its
        end, hours, with the pipeline switched off. So the flag is read here, once the token
        exists: whichever of the two came first, one of them sees the other. The same for one film
        deactivated while others go on: its own switch goes off, and then its token is reached for."""
        if self._stop.is_set() or not self._still_active(path):
            token.set()
        return cancel.stopped(token)

    @staticmethod
    def _work(token, stage, *args, **kw):
        """Run a pass's scan or render: (result, report). Deactivate kills the child a stage is
        waiting on, and not every stage calls that "cancelled": one that said "x265 exited -9", or
        raised, was marked as a failed film for a person to retry (2026-12-28). With the token set
        and nothing made, it was stopped, whatever it says; a fault of its own will be there again
        when the film carries on."""
        try:
            made, report = stage(*args, abort=token, **kw)
        except Exception as e:  # noqa: BLE001 — a real one goes on up to tick
            if not cancel.stopped(token):
                raise
            made, report = None, {"error": "%s: %s" % (type(e).__name__, e)}
        if not made and cancel.stopped(token):
            report = dict(report or {}, cancelled=True)
        return made, report

    def _cancelled(self, kind, path):
        """Report a pass that stopped because its film left the queue. NOT a failure.

        Nothing is marked and nothing is retried: there is no item left to carry a failure and no
        map to put a state on, because removal took both. The kind is returned truthy on purpose —
        real work happened and was stopped, so `_loop` takes its short breath instead of reading
        this as an idle tick."""
        self._on_event("%s_cancelled" % kind, {"path": path})
        return kind, "cancelled %s" % os.path.basename(path or "")

    def sweep_downloads(self):
        """Delete staged sources belonging to no queued film. Returns [(path, bytes)].

        THE RESIDUE OF EVERY INTERRUPTION COLLECTS HERE. `_cleanup_source` runs in the `finally` of
        a pass, so it covers a pass that ENDED — not a pass whose process ended. The app being
        relaunched mid-download is the ordinary case rather than the exotic one, and on 2026-09-24 it
        left 5.24 GB of a 31.65 GB episode in scratch/in with nothing in the system that would ever
        remove it.

        Matched by basename against the work list, and reconcile runs once before any work is taken,
        so a film that is still queued keeps its partial download and the file a pass is about to
        fetch can never be swept out from under it.

        AND NEVER A FILE SOMETHING HAS OPEN. "Not queued" is not "not in use": scratch/in is also
        where a scan run outside the supervisor reads its source, and the queue knows nothing about
        it. Live-caught in design 2026-10-05 — a production Pass 1 on Herogasm for ground-truth
        scoring was decoding `scratch/in/The Boys S03E06 Herogasm.mkv`, which no queue entry names,
        so pressing Activate would have reconciled and unlinked it mid-decode. An open file is kept
        and reported; the next sweep takes it once whatever held it has let go."""
        d = os.path.join(self.scratch, "in")
        if not os.path.isdir(d):
            return []
        keep = set()
        for i in (self.load_list().get("items") or []):
            p = i.get("remote_path")
            if p:
                keep.add(os.path.basename(p))
        freed, busy = [], []
        for name in sorted(os.listdir(d)):
            if name in keep:
                continue
            p = os.path.join(d, name)
            if not os.path.isfile(p):
                continue
            if self._is_open(p):
                busy.append(p)
                continue
            try:
                size = os.path.getsize(p)
                os.unlink(p)
                freed.append((p, size))
            except OSError as e:
                self._on_event("sweep_failed", {"path": p, "error": str(e)})
        if busy:
            self._on_event("sweep_kept_open", {"files": [os.path.basename(p) for p in busy]})
        if freed:
            self._on_event("swept", {"files": len(freed),
                                     "freed_bytes": sum(s for _p, s in freed)})
        return freed

    def _lease(self, why):
        """Take the lease and KEEP it while the pass runs. Returns stop(), for the pass's `finally`.

        TAKING IT ONCE WAS NEVER ENOUGH and the arithmetic said so from the start: the TTL is 900 s
        and a Pass 1 is forty to ninety minutes, so Visionary resumed at the quarter mark and spent
        the rest of the scan competing for the CPU the scan is bound by. Live-caught 2026-09-24 on
        Mad Men S01E01 — the lease lapsed fifteen minutes in, x265 came back at 290% with Topaz's
        ffmpeg at 165%, and the detection worker fell to 48% of one core with no sign in the app that
        anything had changed.

        A RENEWAL, NOT A LONGER TTL. The TTL is the only thing that keeps a crashed LocalAngel from
        wedging the upscaling queue, so it stays short and this keeps asking. The renewer is a daemon
        thread and it is joined before the release, so it can never re-take a lease the pass has just
        given back."""
        # A DISARMED SUPERVISOR TAKES NO LEASE. Deactivate can land between the loop's check and the
        # pass reaching here, and the finishing pass must not pause Visionary all over again.
        with self._lease_lock:
            # Record the pass even when disarmed: a re-Activate mid-pass (_rearm_lease) or Pause
            # Visionary switched back on (lease_now) must know a pass wants the lease (review
            # 2026-10-07: a Deactivate landing before this point left the re-armed pass unleased).
            self._lease_active, self._lease_why = True, why
            self._lease_idle = False
            if self._stop.is_set():
                return lambda: None
            ok, detail = self._take_lease(why)
            self._lease_event("lease", ok, detail, why)
            self._note_lease(ok, detail, why)
            if not ok or not self._lease_renew_seconds:
                return lambda: None
            return self._start_renewer(why)

    def _start_renewer(self, why):
        """The renewal thread for `why`. Called under the lease lock; its takes do not use the lock,
        and every path that stops it joins it before releasing."""
        done = threading.Event()

        def _renew():
            while not done.wait(self._lease_renew_seconds):
                if self._lease_idle:
                    continue                # only waiting: nothing to hold Visionary off for
                rok, rdetail = self._take_lease(why)
                self._lease_event("lease_renewed", rok, rdetail, why)
                self._note_lease(rok, rdetail, why)

        t = threading.Thread(target=_renew, name="expurgate-lease", daemon=True)
        t.start()

        def stop():
            done.set()
            t.join(5.0)

        self._lease_stop = stop
        return stop

    def _end_lease(self, why):
        """The pass's last word to Visionary: under the lock, so a Settings take that started before
        it is always followed by this release, and none can start after it."""
        with self._lease_lock:
            cur = self._lease_stop
            if cur:
                cur()                       # a renewer started by a re-arm, not the pass's own
            self._lease_active = False
            self._lease_stop = self._lease_why = None
            self._release_lease(why)
            self._note_lease(False, "released", why.lower())

    def _lease_event(self, kind, ok, detail, why):
        """Log a lease answer only when it CHANGES. The renewal repeats every 450 s, and a steady
        "held" or "no Visionary on this Mac" every few minutes buried the runner log's real events —
        a six-hour render left nothing but lease lines in the last 25 (review 2026-10-07)."""
        if (self.lease_state or {}).get("detail") == str(detail):
            return
        self._on_event(kind, {"ok": ok, "detail": detail, "why": why})

    def _note_lease(self, ok, detail, why):
        """What the header shows about Visionary. `ok` is true even for a refused lease (refusal is
        benign by design, visionary.take), so HELD is read from the grant's own wording."""
        self.lease_state = {"ok": ok, "held": bool(ok) and str(detail).startswith("held for"),
                            "detail": str(detail), "why": why, "at": time.time()}

    def _batch_run(self):
        """The batch record this supervisor is measuring into, created on first use.

        Phase 7's numbers have to come from the RUNS THAT HAPPENED, not from a run staged to be
        measured. A measurement harness that only fires when somebody remembers to switch it on
        measures the careful runs and misses every ordinary one, and the ordinary ones are the
        schedule. So it is always on, and the load flag is what distinguishes a figure taken on a
        quiet machine from one taken while Visionary had six cores."""
        if self._batch is None:
            path = batch.batch_path(self.state_dir, self._batch_id)
            run, _why = batch.load(path)
            self._batch = run or batch.new_run(self._batch_id)
        return self._batch

    def _measure(self, film, report, sm=None):
        """Fold a finished pass's report into the batch record and persist it.

        Wrapped so a failure here can never fail the film: the numbers are for a table, and losing
        the table is not a reason to lose a render that already succeeded."""
        try:
            minutes = None
            if sm:
                dur = (sm.get("media") or {}).get("duration_s")
                minutes = round(float(dur) / 60.0, 2) if dur else None
            run = self._batch_run()
            batch.absorb(run, film, report or {}, runtime_minutes=minutes)
            batch.save(run, batch.batch_path(self.state_dir, self._batch_id))
        except Exception as e:
            self._on_event("measure_failed", {"film": film, "error": str(e)[:200]})

    def _run_pass1(self, item):
        """Download and scan. The local copy stays for the render that follows."""
        path = item["remote_path"]
        self._on_event("pass1_start", {"path": path})
        # TAKEN BEFORE THE FIRST BYTE. The token is what a removal in the UI reaches; until it exists
        # there is nothing for `cancel.cancel` to set, which is why the work list is re-read on the
        # next line rather than trusted from `next_work`.
        token = cancel.token(path)
        pipe = self._pipe(path)
        progress.reset_pass(pipe, 1)
        progress.activate(path, pipe, self._pipe_changed)
        stop_lease = self._lease("Pass 1 on %s" % os.path.basename(path))
        # KEPT UNLESS THERE IS A REASON TO LET IT GO (2026-12-29). It was the other way round, each
        # failure saying "keep" for itself, and a scan that RAISED said nothing: 46 GB deleted.
        keep_source = True
        try:
            if self._stopped_first(token, path) or not self._still_queued(path):
                return self._cancelled("pass1", path)
            down = self._brings_it_down(path)
            if down:
                self._set_aside(path, "download", down)
                return None, down
            local = None
            if self._download:
                progress.step("download", unit="bytes")
                short = self._wrong_kind(item, token) or self._no_room(item, token)
                if short:
                    self._set_aside(path, "download", short)
                    return None, short
                ok, local, why, src = self._fetch(item, token)
                if ok:
                    self._fetched("download", why)
                    self._dl_fails.pop(path, None)
                if not ok:
                    if cancel.stopped(token) or not self._still_queued(path):
                        return self._cancelled("pass1", path)
                    if self._moved_meanwhile(item, src):
                        progress.waiting("the file was renamed on the NAS; following it")
                        return None, "download: the file was renamed on the NAS; following it"
                    # KEPT (review 2026-10-07): transfer.download deletes a copy that fails its
                    # byte check itself, so what is left is good bytes — a whole file whose read-back
                    # hit a blip, or a partial to continue from. Deleting it here undid the resume.
                    self._download_failed(path, "download", why)
                    # Not marked failed and not reported as work: a download can fail for a reason
                    # that is gone by the next tick, and _loop's sleep is what keeps the retry from
                    # being a spin. (A SCAN failure below used to be argued un-retryable and had its
                    # source deleted too; 2026-12-26 showed that wrong — it keeps the source now.)
                    return None, "download failed: %s" % why
            # ASKED AGAIN AFTER THE DOWNLOAD. Ten minutes passed; the abort event covers the transfer
            # itself, and this covers a removal that landed in the moment between it finishing and
            # the scan starting.
            if cancel.stopped(token) or not self._still_queued(path):
                return self._cancelled("pass1", path)
            # The choices made before the scan ride with it (plan.py). Passed only when there
            # ARE some, so a scan seam that predates them keeps its three-argument shape.
            extra = {"plan": item["plan"]} if item.get("plan") is not None else {}
            sm, report = self._work(token, self._scan, local or path, item.get("tier") or "PG",
                                    **extra)
            if (report or {}).get("cancelled"):
                # BEFORE _measure. A cancelled scan's report holds the stages that happened to
                # finish, and folding those into the batch record would put a fraction of a film into
                # the medians the schedule is built from.
                return self._cancelled("pass1", path)
            self._measure(os.path.basename(path), report, sm)
            if sm is None:
                # KEPT TOO (2026-12-26, the Ally move). This branch used to leave keep_source False,
                # so cleanup deleted a 46 GB download the moment a scan failed — and the retry that
                # follows a fixed worker re-downloaded all of it. A scan failure can be a bug in OUR
                # code (a Mac-only CoreML request killed the first Ally scan at its last step), which
                # retrying after a fix CAN change; the source is what makes that retry cheap, since
                # transfer.download verifies and skips a good local copy. It still goes on success,
                # and on removal, exactly as before.
                # EXCEPT A WRONG VERSION (2026-12-27). A file rejected because it is not the cut
                # VidAngel's timestamps were made for will be rejected again however often it is
                # retried: what fixes it is a DIFFERENT file, and 46 GB of this one helps nobody.
                keep_source = not report.get("rejected")
                self._on_event("pass1_failed", {"path": path, "error": report.get("error")})
                why = report.get("error") or "scan failed"
                if keep_source:
                    why = self._in_words(why)
                self._pipe_failed(pipe, why)
                # ON THE ITEM, because there is no map to carry it. This branch used to write only a
                # `note`, which state_of does not read — so the film still reported `unscanned`, which
                # is in PASS1_READY, and it was re-downloaded and re-scanned on every tick while the
                # rest of the queue never got a turn. A film that was scanned before HAS a map, and that is
                # what is read: noted on the item alone, its failed scan began again without end (2026-12-30).
                self._mark_item_failed(item, why)
                self._fail(item, self.load_maps(), why)
                return "pass1", "scan failed: %s" % why
            # The fingerprint is learned here, and it is what ties the film to its map from now on.
            with worklist.LOCK:
                wl = self.load_list()
                for i in wl.get("items") or []:
                    if i.get("remote_path") == path:
                        i["fingerprint"] = sm["fingerprint"]
                self.save_list(wl)
            if self._upload:
                self._upload("pass1", sm, report)
            # DECIDED UP FRONT: the render is next (worklist.next_work), so the download
            # stays — deleting it here only to fetch it again for the render was the whole
            # film over the network twice.
            keep_source = sm.get("state") == "ready_for_pass_2"
            self._on_event("pass1_done", {"path": path, "counts": segmap.counts_by_bucket(sm)})
            return "pass1", "scanned %s" % os.path.basename(path)
        finally:
            # The source goes NOW, not when the batch ends: the laptop holds one film at a time and a
            # 33 GB file cannot sit waiting for a human decision.
            progress.deactivate()
            self._save_pipes()
            stop_lease()
            # PAUSED, NOT FINISHED: Deactivate stopped this pass and the film is still queued — the
            # source stays so Activate continues instead of downloading it again (2026-10-07).
            paused = cancel.stopped(token) and self._still_queued(path)
            cancel.release(path)
            if paused:
                self._on_event("paused", {"path": path})
            elif not (keep_source and self._still_queued(path)):
                self._cleanup_source(item)
            self._end_lease("Pass 1 finished")

    def _run_pass2(self, item, maps):
        """Download again, render, upload the edition, delete the local source."""
        path = item["remote_path"]
        fp = item.get("fingerprint")
        sm = maps.get(fp)
        if not sm:
            return None, "no segment map for %s" % path
        ready, why = segmap.ready_for_pass2(sm)
        if not ready:
            # NOT WORK. Returning a truthy kind here told _loop that something had happened, and
            # _loop only sleeps when the kind is None — so a film sitting un-reviewed at the head of
            # the list spun the supervisor thread at about sixty ticks a second, re-reading every
            # segment map on disk each time.
            #
            # AND BACK TO REVIEW (review 2026-10-07): a film sent to render and then reopened — a
            # gating moment set back to undecided — sat in ready_for_pass_2 being refused every five
            # seconds, which kept the pipeline armed (and Visionary paused) forever and blocked every
            # film behind it. It is a person's work again, so it goes back where a person finds it.
            moved = False
            if sm.get("state") == "pass2_queued":
                segmap.set_state(sm, "ready_for_pass_2")
            if sm.get("state") == "ready_for_pass_2":
                moved, _mwhy = segmap.set_state(sm, "awaiting_review", "sent back: %s" % why)
            if moved:
                segmap.save(sm, segmap.map_path(self._maps_dir(), fp), self._now())
                self._on_event("sent_back_to_review", {"path": path, "why": why})
            return None, "not ready: %s" % why
        old = self._outdated(sm) if self._outdated else ""
        if old:
            # ITS SCAN IS MADE AGAIN (2026-12-29), and costs what has changed: every step that still holds is
            # taken as it is, and so is what the render had finished where the decisions come out the same.
            for st in ("ready_for_pass_2", "awaiting_review", "pass1_queued"):
                moved, mwhy = segmap.set_state(sm, st, "scanned again: %s" % old)
            if not moved:
                return None, "state machine refused pass1_queued: %s" % mwhy
            segmap.save(sm, segmap.map_path(self._maps_dir(), fp), self._now())
            self._on_event("scanned_again", {"path": path, "why": old})
            print("%s is scanned again: %s" % (os.path.basename(path), old), flush=True)
            return "pass1", "scanned again: %s" % old
        self._on_event("pass2_start", {"path": path})
        token = cancel.token(path)
        pipe = self._pipe(path)
        progress.reset_pass(pipe, 2)
        progress.activate(path, pipe, self._pipe_changed)
        stop_lease = self._lease("Pass 2 on %s" % os.path.basename(path))
        mpath = segmap.map_path(self._maps_dir(), fp)
        keep_source, report, beside = True, None, None           # see Pass 1
        try:
            if self._stopped_first(token, path) or not self._still_queued(path):
                return self._cancelled("pass2", path)
            down = self._brings_it_down(path)
            if down:
                self._set_aside(path, "fetch", down)
                return None, down
            local = None
            if self._download:
                progress.step("fetch", unit="bytes")
                short = self._no_room(item, token)
                if short:
                    self._set_aside(path, "fetch", short)
                    return None, short
                ok, local, dwhy, src = self._fetch(item, token)
                if ok:
                    self._fetched("fetch", dwhy)
                    self._dl_fails.pop(path, None)
                if not ok:
                    if cancel.stopped(token) or not self._still_queued(path):
                        return self._cancelled("pass2", path)
                    if self._moved_meanwhile(item, src):
                        progress.waiting("the file was renamed on the NAS; following it")
                        return None, "download: the file was renamed on the NAS; following it"
                    self._download_failed(path, "fetch", dwhy)
                    # Left in ready_for_pass_2 on purpose: a download can fail for a reason that is
                    # gone by the next tick, and the sleep in _loop is what keeps a retry from being
                    # a spin. (A RENDER failure below is recorded as failed but keeps its source too,
                    # 2026-12-26 — the same retry argument applies to it.)
                    return None, "download failed: %s" % dwhy
            # PERSIST pass2_running BEFORE the render. Nothing used to write it, which made
            # reconcile() unreachable: the states it resets could not exist on disk, so a killed
            # render left a film that nothing would ever pick up or reset.
            if cancel.stopped(token) or not self._still_queued(path):
                return self._cancelled("pass2", path)
            for st in ("pass2_queued", "pass2_running"):
                ok, swhy = segmap.set_state(sm, st)
                if not ok:
                    return None, "state machine refused %s: %s" % (st, swhy)
            # BESIDE THE ORIGINAL WHERE IT IS NOW (asked again here, after the download): the
            # edition goes into the folder the file is in today, not the one it was queued from,
            # and is named after the file as it is called today (pass2.edition_file_name).
            today = self._nas(item) or path
            sm["nas_name"] = os.path.basename(today)
            segmap.save(sm, mpath, self._now())
            beside = os.path.dirname(today)
            out, report = self._work(token, self._render, local or path, sm, beside)
            # The render adds to the map: a word its last listen still heard (listened.py).
            now, nwhy = segmap.load(mpath)
            if now and nwhy == "loaded":
                sm["moments"] = now.get("moments")
            if (report or {}).get("cancelled"):
                # The map is left in pass2_running deliberately. Removal archived it, and an archived
                # map is not listed; if it is ever restored, `reconcile` resets the running state on
                # the next start and the resumable segment directory picks the render up where it
                # stopped. Writing `failed` here would lose that.
                return self._cancelled("pass2", path)
            self._measure(os.path.basename(path), report, sm)
            if not out and report.get("upload_failed"):
                # NOT THE FILM'S FAULT, and not the edition's: it is made, checked and on this
                # disk, and what was sent of it is on the NAS to continue from. It gets the tries
                # a download gets (2026-12-28; it used to fail the film at once, and what had
                # been sent was deleted, so Start again sent all of it from the first byte).
                for st in ("pass2_queued", "ready_for_pass_2"):
                    segmap.set_state(sm, st, "its upload failed; it is tried again")
                segmap.save(sm, mpath, self._now())
                self._try_failed(self._ul_fails, path, "upload", "upload failed",
                                 report.get("error") or "")
                return None, report.get("error") or "upload failed"
            if not out:
                # KEPT FOR THE RETRY (2026-12-26, same reasoning as Pass 1): a render failure can be
                # a bug that a fix changes, and deleting the download here made every retry pay the
                # full transfer again. Still deleted on success and on removal.
                self._on_event("pass2_failed", {"path": path, "error": report.get("error")})
                why = self._in_words(report.get("error") or "render failed")
                self._pipe_failed(pipe, why)
                ok, _ = segmap.set_state(sm, "failed", why[:400])
                if ok:
                    segmap.save(sm, mpath, self._now())
                return "pass2", "render failed: %s" % why
            self._ul_fails.pop(path, None)
            keep_source = False
            # AND ADVANCE IT. A successful render used to leave the film in ready_for_pass_2, so the
            # supervisor picked the same film again on the very next tick and re-downloaded and
            # re-rendered it forever — no other queued film's Pass 2 ever ran.
            ok, swhy = segmap.set_state(sm, "done", "rendered %s" % os.path.basename(out))
            if not ok:
                return "pass2", "rendered %s but the state machine refused done: %s" % (out, swhy)
            sm["output"] = out
            segmap.save(sm, mpath, self._now())
            self._on_event("pass2_done", {"path": path, "output": out})
            self._cleanup_render(out, report)
            return "pass2", "rendered %s" % os.path.basename(out)
        finally:
            progress.deactivate()
            self._save_pipes()
            stop_lease()
            # PAUSED, NOT FINISHED: Deactivate stopped this pass and the film is still queued — the
            # source stays so Activate continues instead of downloading it again (2026-10-07).
            paused = cancel.stopped(token) and self._still_queued(path)
            still = self._still_queued(path)
            cancel.release(path)
            if not still:
                # REMOVED mid-pass: an upload it had begun leaves a stage on the NAS that nothing
                # else would ever delete (review 2026-10-07).
                self.clear_stages()
            if paused:
                self._back_in_line(fp)
                self._on_event("paused", {"path": path})
            elif not (keep_source and still):
                self._cleanup_source(item)
            self._end_lease("Pass 2 finished")

    def _cleanup_render(self, out, report):
        """Free what a finished, uploaded edition left in scratch (render_leftovers). Never fails
        the film: it is on the NAS, and a file that will not go is only reported."""
        freed, failed = 0, []
        for p in render_leftovers(out, report):
            try:
                if os.path.isfile(p):
                    size = os.path.getsize(p)
                    os.unlink(p)
                    freed += size
            except OSError as e:
                failed.append("%s: %s" % (os.path.basename(p), e))
        if freed:
            self._on_event("cleanup", {"path": out, "freed_bytes": freed})
        if failed:
            self._on_event("cleanup_failed", {"path": out, "error": "; ".join(failed)[:300]})

    def _cleanup_source(self, item):
        local = os.path.join(self.scratch, "in", os.path.basename(item.get("remote_path") or ""))
        try:
            if local and os.path.isfile(local):
                size = os.path.getsize(local)
                os.unlink(local)
                self._on_event("cleanup", {"path": local, "freed_bytes": size})
        except OSError as e:
            self._on_event("cleanup_failed", {"path": local, "error": str(e)})

    def ready(self, kind=None):
        """(ok, reason). Can this supervisor do work — of `kind`, or of either kind when None?

        ONE CLEAR ERROR INSTEAD OF EVERY FILM FAILING IN TURN. A missing scan or render used to
        surface as a TypeError per film, caught by tick, recorded as that film's own failure — so the
        queue looked like five broken films rather than one unwired runner.

        start() asks about both, because a supervisor that can scan and not render drains nothing: it
        would park every film at ready_for_pass_2 forever. tick() asks only about the work in hand, so
        a harness wired for one pass is not refused the other."""
        want = {"pass1": (("scan", self._scan),),
                "pass2": (("render", self._render),)}.get(
                    kind, (("scan", self._scan), ("render", self._render)))
        missing = [n for n, f in want if not callable(f)]
        if missing:
            return False, ("supervisor has no %s function — nothing was wired to the engine, so no "
                           "film can be processed" % " or ".join(missing))
        return True, "ready"

    # ---- the thread --------------------------------------------------------------------------

    def start(self):
        """Idempotent. Reconciles first, then drains until stopped — or, with auto_stop, until nothing
        is left that can run without a person.

        ACTIVATE WHILE STOPPING RE-ARMS. After Deactivate the thread finishes the step it is on; an
        Activate in that window used to find the thread alive, return False and change nothing, and
        the pipeline went off a moment later with the button having been pressed. The loop's exit
        check and this run under the same lock, so either the thread is kept or a new one starts."""
        with self._lock:
            if self._thread and self._thread.is_alive():
                if not self._stop.is_set():
                    return False
                self._stop.clear()
                self.stopped_because = None
                for tries in (self._parked, self._dl_fails, self._ul_fails):
                    tries.clear()           # as for a fresh start, below
                # THE PASS BEING STOPPED LEAVES ITS FILM "RUNNING", which nothing takes (it means
                # somebody else has it), and only a fresh thread used to reset that: a render
                # stopped and started again at once was stranded, and the pipeline switched itself
                # off with the film half made (2026-12-28).
                self._reset_due = True
                self._ensure_ai_watcher()
                rearm = True
            else:
                rearm = False
        if rearm:
            self._rearm_lease()
            self._on_event("rearmed", {})
            return True
        with self._lock:
            if self._thread and self._thread.is_alive():
                return False
            ok, why = self.ready()
            if not ok:
                self.last_error = why
                self._on_event("error", {"error": why})
                return False
            self._stop.clear()
            self.stopped_because = None
            self.last_error = None          # a fresh start: an old failure is on its film, not here
            self._parked.clear()            # Activate is how a parked download is retried
            self._dl_fails.clear()
            self._ul_fails.clear()
            self._reset_due = False
            self.reconcile()
            self._ensure_ai_watcher()
            self._thread = threading.Thread(target=self._loop, name="discretion-supervisor",
                                            daemon=True)
            self._thread.start()
            return True

    def _rearm_lease(self):
        """Re-activated mid-pass: Deactivate gave the lease back and stopped its renewer, so take it
        again for the pass in flight and keep it renewed."""
        with self._lease_lock:
            if not self._lease_active or self._stop.is_set() or self._lease_stop is not None:
                return
            why = self._lease_why or "LocalAngel pass"
            ok, detail = self._take_lease(why)
            self._on_event("lease", {"ok": ok, "detail": detail, "why": why})
            self._note_lease(ok, detail, why)
            if ok and self._lease_renew_seconds:
                self._start_renewer(why)

    def _finish_if_drained(self, me):
        """True (and stopped) when nothing is left that can run without a person.

        Re-checked under the lock rather than trusting the tick's "idle": a review sent to render
        between the tick and here is new mechanical work, and stopping over it would strand it. Once
        this returns True the thread is no longer this supervisor's, so an Activate after it starts
        a fresh one instead of finding a thread on its way out."""
        with self._lock:
            wl = self.load_list()
            maps = self.load_maps()
            kind, _item = worklist.next_work(self._workable(wl, maps), maps)
            if kind:
                return False
            self._stop.set()
            if self._thread is me:
                self._thread = None
            left = waiting_on_people(wl, maps, self._parked)
            # NO COUNTS KEPT HERE: what is left changes as films are reviewed or removed while the
            # pipeline is off, so the server counts it live (review 2026-10-07).
            self.stopped_because = {"auto": True, "at": time.time(),
                                    "why": "finished everything it can do on its own"}
        self._settle()                      # one that is active with nothing left to do goes off with it
        self._on_event("auto_deactivated", {"left": left})
        return True

    def stop(self, timeout=None):
        self._stop.set()
        t = self._thread
        if t and t.is_alive():
            t.join(timeout)
        return not (t and t.is_alive())

    def running(self):
        # ONE READ: the worker now clears self._thread itself on its way out, so reading it twice
        # could see a thread and then None (review 2026-10-07).
        t = self._thread
        return bool(t and t.is_alive())

    def armed(self):
        """Running AND not asked to stop. `running()` stays true after Deactivate until the current
        pass ends; Visionary reads THIS (as automation.enabled) to decide whether to keep yielding."""
        return self.running() and not self._stop.is_set()

    # ---- the AI-session pause watcher ------------------------------------------------------------

    def _ensure_ai_watcher(self):
        """The polling thread, started once and RESTARTED on re-arm: Deactivate and auto-deactivate
        set `_stop`, which ends the watcher with the loop. Idempotent — a watching thread is kept.

        CALLED UNDER THE LOCK, ONCE `_stop` IS DOWN (2026-12-28). It was called before the flag was
        lowered, so the new watcher saw the stop of the run before and ended at once: from the
        second Activate on, nothing in that run gave way to an AI session."""
        t = self._ai_thread
        if t and t.is_alive():
            return
        self._ai_thread = threading.Thread(target=self._watch_ai, name="ai-session-pause",
                                           daemon=True)
        self._ai_thread.start()

    def _watch_ai(self):
        """Watch until stopped, and decide to go under the lock start() holds, as `_loop` does:
        an Activate never finds a watcher that has already made up its mind to leave."""
        me = threading.current_thread()
        while True:
            self._ai.run(self._stop)
            with self._lock:
                if self._stop.is_set():
                    if self._ai_thread is me:
                        self._ai_thread = None
                    return

    def _ai_paused(self, frozen):
        self._on_event("ai_paused", {"frozen": frozen})

    def _ai_resumed(self, resumed):
        self._on_event("ai_resumed", {"resumed": resumed})

    @property
    def ai_paused(self):
        """True while the engine is frozen waiting out a local AI session, for the app's header."""
        return self._ai.paused

    def release_now(self, why):
        """Give the lease back NOW without ending the pass's renewer — for "Pause Visionary" being
        switched off in Settings. The renewer's takes read that switch, so it will not re-take; if the
        switch comes back on, lease_now() (or the next renewal) takes it again. No pass, no lease.
        Waits on the lease lock, so a switch flipped while the pass's first take is in flight
        releases that take rather than missing it."""
        with self._lease_lock:
            if not self._lease_active:
                return False
            ok, detail = self._release_lease(why)
            self._on_event("lease_released", {"ok": ok, "detail": detail, "why": why})
            self._note_lease(False, detail, why)
            return True

    def lease_now(self):
        """Take the lease NOW for the pass in flight — "Pause Visionary" switched back on mid-pass,
        rather than leaving Visionary running until the next renewal up to 450 s later. Under the
        lease lock, so it can never land after the pass's final release."""
        with self._lease_lock:
            if not self._lease_active or self._stop.is_set():
                return False
            why = self._lease_why or "LocalAngel pass"
            ok, detail = self._take_lease(why)
            self._on_event("lease", {"ok": ok, "detail": detail, "why": why})
            self._note_lease(ok, detail, why)
            return True

    def disarm(self):
        """Deactivate (user-dictated 2026-10-06: Visionary pauses only while LocalAngel is open AND
        activated). Signals the thread to stop after its current unit of work and gives the lease
        back NOW rather than when that unit ends — a pass that runs on after Deactivate runs without
        holding Visionary off. The renewer is joined before the release so it cannot re-take it."""
        self._stop.set()
        # DEACTIVATE STOPS THE WORK, NOW (user-dictated 2026-10-07: "the deactivate should ACTUALLY
        # deactivate the pipeline"). It used to let the current pass run to its end — hours, for a
        # scan. The pass is cancelled through its token (its child processes are killed by their
        # watchdogs); the film stays queued with its source and its finished work, and Activate
        # continues it from there (resume.py; the detector from its last frame).
        cur = self.current
        if cur and cur[1]:
            cancel.cancel(cur[1])
        with self._lease_lock:
            if not self._stop.is_set():
                # An Activate re-armed between the line above and this lock: it is the last word,
                # and releasing now would leave an armed pass unleased (review 2026-10-07).
                return self.running()
            stop, self._lease_stop = self._lease_stop, None
            if stop:
                stop()
            if self._lease_active:
                ok, detail = self._release_lease("LocalAngel deactivated")
                self._on_event("lease_released", {"ok": ok, "detail": detail, "why": "deactivated"})
                self._note_lease(False, detail, "deactivated")
        return self.running()

    def _loop(self):
        me = threading.current_thread()
        self.clear_stages()                 # one the NAS was not there for when its film left
        while True:
            # THE EXIT DECISION AND start()'s RE-ARM SHARE A LOCK, so an Activate never lands on a
            # thread that has already decided to go.
            with self._lock:
                if self._stop.is_set():
                    if self._thread is me:
                        self._thread = None
                    return
                if self._reset_due:
                    self._reset_due = False
                    try:
                        self.reconcile()
                    except Exception as e:  # noqa: BLE001 — this thread is the pipeline
                        self._on_event("error", {"error": "reconcile: %s" % e})
            try:
                kind, _detail = self.tick()
                # ANY TICK THAT DID NO WORK asks whether anything mechanical is left — not only an
                # "idle" one: a refused film that keeps being picked would otherwise keep the
                # pipeline armed forever. _finish_if_drained re-checks the real work list under the
                # lock, so asking is always safe.
                if kind is None and self._auto_stop and self._finish_if_drained(me):
                    return
            except Exception as e:  # noqa: BLE001 — this thread is the pipeline: said, and tried again
                kind = None                 # a queue or a map that could not be read just now
                self.last_error = "%s: %s" % (type(e).__name__, e)
                self._on_event("error", {"error": self.last_error,
                                         "traceback": traceback.format_exc()[-2000:]})
            if kind is None:
                self._sleep(IDLE_SECONDS)
            else:
                # A SHORT BREATH AFTER REAL WORK TOO. Sleeping only when idle meant a film that
                # failed on every attempt was retried as fast as the thread could load the segment
                # maps. A completed pass is 30-70 minutes of work and does not notice a second.
                self._sleep(BUSY_SECONDS)
