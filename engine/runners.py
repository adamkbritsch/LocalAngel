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

A FILM HOLDS THE MACHINE FOR ONE STAGE, NOT FOR THE BATCH. Pass 1 downloads, scans, uploads its
review assets and deletes its source before the next film starts, because the laptop holds one film
at a time (user-dictated) and a 33 GB source cannot sit around waiting for a human decision.
"""

import os
import threading
import time
import traceback

import batch
import segmap
import worklist

STATE_DIR = os.path.expanduser("~/.discretion")
SCRATCH = os.path.expanduser("~/discretion-scratch")

# How long to sleep when there is nothing to do. Short enough that submitting a review starts the
# render promptly, long enough that an idle app is not spinning.
IDLE_SECONDS = 5.0

RUNNING_TO_QUEUED = {"pass1_running": "pass1_queued", "pass2_running": "pass2_queued"}


def _noop_lease(*_a, **_k):
    """A yield lease that does nothing, successfully. Used when coexistence is switched off.

    Visionary may not be installed, and Discretion must not refuse to work because its sibling is
    absent. A missing lease is a scheduling inefficiency, not an error."""
    return True, "no lease taken"


def default_lease_pair(enabled=True):
    """The real (take, release) pair, talking to Visionary on loopback.

    Both directions fail benign: visionary.take returns ok even when Visionary is absent, refuses, or
    predates the endpoint, because the only thing worse than not getting the lease is not running."""
    import visionary
    return visionary.lease_pair(enabled=enabled)


class Supervisor(object):
    """Drains the work list. Survives restart. Never runs two stages at once."""

    def __init__(self, state_dir=STATE_DIR, scratch=SCRATCH, download=None, upload=None,
                 batch_id=None,
                 scan=None, render=None, take_lease=None, release_lease=None, now=None,
                 on_event=None, sleep=None, yield_to_visionary=True):
        self.state_dir = state_dir
        self.scratch = scratch
        self._download = download
        self._upload = upload
        self._scan = scan
        self._render = render
        if take_lease is None and release_lease is None:
            take_lease, release_lease = default_lease_pair(yield_to_visionary)
        self._take_lease = take_lease or _noop_lease
        self._release_lease = release_lease or _noop_lease
        self._now = now or (lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        self._sleep = sleep or time.sleep
        self._on_event = on_event or (lambda kind, detail: None)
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

    # ---- state -------------------------------------------------------------------------------

    def _maps_dir(self):
        return os.path.join(self.state_dir, "maps")

    def load_maps(self):
        """{fingerprint: segmap} for every map on disk. The single source of truth for film state."""
        out = {}
        d = self._maps_dir()
        if not os.path.isdir(d):
            return out
        for name in sorted(os.listdir(d)):
            if not name.endswith(".json"):
                continue
            sm, why = segmap.load(os.path.join(d, name))
            if sm and why == "loaded" and sm.get("fingerprint"):
                out[sm["fingerprint"]] = sm
        return out

    def load_list(self):
        wl, _why = worklist.load(worklist.list_path(self.state_dir))
        return wl

    def save_list(self, wl):
        worklist.save(wl, worklist.list_path(self.state_dir), self._now())

    def reconcile(self):
        """Reset films whose runner is gone. Returns the fingerprints it reset.

        Called ONCE before any work is taken. `*_running` means a process that no longer exists was
        working on it — respecting that state would idle forever, ignoring it would double-render."""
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

    # ---- one unit of work --------------------------------------------------------------------

    def tick(self):
        """(kind, detail). Do at most one unit of work. `kind` is None when there was nothing to do.

        Synchronous and side-effect-injected so the whole ordering and failure story is testable
        without a network."""
        wl = self.load_list()
        maps = self.load_maps()
        kind, item = worklist.next_work(wl, maps)
        if not kind:
            return None, "idle"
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
            self._fail(item, maps, self.last_error)
            return kind, "failed: %s" % self.last_error
        finally:
            self.current = None

    def _fail(self, item, maps, reason):
        """Record the failure ON THE FILM, so review shows it instead of the queue quietly stalling."""
        fp = item.get("fingerprint")
        sm = maps.get(fp) if fp else None
        if not sm:
            return
        ok, _why = segmap.set_state(sm, "failed", reason[:400])
        if ok:
            segmap.save(sm, segmap.map_path(self._maps_dir(), fp), self._now())

    def _lease(self, why):
        ok, detail = self._take_lease(why)
        self._on_event("lease", {"ok": ok, "detail": detail, "why": why})
        return ok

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
        """Download, scan, upload the review assets, delete the local source."""
        path = item["remote_path"]
        self._on_event("pass1_start", {"path": path})
        self._lease("Pass 1 on %s" % os.path.basename(path))
        try:
            local = None
            if self._download:
                ok, local, why = self._download(path, os.path.join(self.scratch, "in"))
                if not ok:
                    return "pass1", "download failed: %s" % why
            sm, report = self._scan(local or path, item.get("tier") or "PG")
            self._measure(os.path.basename(path), report, sm)
            if sm is None:
                self._on_event("pass1_failed", {"path": path, "error": report.get("error")})
                wl = self.load_list()
                for i in wl.get("items") or []:
                    if i.get("remote_path") == path:
                        i["note"] = (report.get("error") or "")[:300]
                self.save_list(wl)
                return "pass1", "scan failed: %s" % report.get("error")
            # The fingerprint is learned here, and it is what ties the film to its map from now on.
            wl = self.load_list()
            for i in wl.get("items") or []:
                if i.get("remote_path") == path:
                    i["fingerprint"] = sm["fingerprint"]
            self.save_list(wl)
            if self._upload:
                self._upload("pass1", sm, report)
            self._on_event("pass1_done", {"path": path, "counts": segmap.counts_by_bucket(sm)})
            return "pass1", "scanned %s" % os.path.basename(path)
        finally:
            # The source goes NOW, not when the batch ends: the laptop holds one film at a time and a
            # 33 GB file cannot sit waiting for a human decision.
            self._cleanup_source(item)
            self._release_lease("Pass 1 finished")

    def _run_pass2(self, item, maps):
        """Download again, render, upload the edition, delete the local source."""
        path = item["remote_path"]
        fp = item.get("fingerprint")
        sm = maps.get(fp)
        if not sm:
            return "pass2", "no segment map for %s" % path
        ready, why = segmap.ready_for_pass2(sm)
        if not ready:
            return "pass2", "not ready: %s" % why
        self._on_event("pass2_start", {"path": path})
        self._lease("Pass 2 on %s" % os.path.basename(path))
        try:
            local = None
            if self._download:
                ok, local, dwhy = self._download(path, os.path.join(self.scratch, "in"))
                if not ok:
                    return "pass2", "download failed: %s" % dwhy
            out, report = self._render(local or path, sm, os.path.dirname(path))
            self._measure(os.path.basename(path), report, sm)
            if not out:
                self._on_event("pass2_failed", {"path": path, "error": report.get("error")})
                return "pass2", "render failed: %s" % report.get("error")
            self._on_event("pass2_done", {"path": path, "output": out})
            return "pass2", "rendered %s" % os.path.basename(out)
        finally:
            self._cleanup_source(item)
            self._release_lease("Pass 2 finished")

    def _cleanup_source(self, item):
        local = os.path.join(self.scratch, "in", os.path.basename(item.get("remote_path") or ""))
        try:
            if local and os.path.isfile(local):
                size = os.path.getsize(local)
                os.unlink(local)
                self._on_event("cleanup", {"path": local, "freed_bytes": size})
        except OSError as e:
            self._on_event("cleanup_failed", {"path": local, "error": str(e)})

    # ---- the thread --------------------------------------------------------------------------

    def start(self):
        """Idempotent. Reconciles first, then drains until stopped."""
        with self._lock:
            if self._thread and self._thread.is_alive():
                return False
            self._stop.clear()
            self.reconcile()
            self._thread = threading.Thread(target=self._loop, name="discretion-supervisor",
                                            daemon=True)
            self._thread.start()
            return True

    def stop(self, timeout=None):
        self._stop.set()
        t = self._thread
        if t and t.is_alive():
            t.join(timeout)
        return not (t and t.is_alive())

    def running(self):
        return bool(self._thread and self._thread.is_alive())

    def _loop(self):
        while not self._stop.is_set():
            kind, _detail = self.tick()
            if kind is None:
                self._sleep(IDLE_SECONDS)
