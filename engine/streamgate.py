"""Never move a film over the NAS while someone is watching Plex.

Adam's rule (universal): "when movies are streaming, every single precaution should be taken on the
nas so that the cpu doesn't spike". The NAS's stream-guard holds a flag file while any Plex session
is active, and a multi-gigabyte download or upload is exactly the kind of load it exists to keep off
the box. The training harvest has honoured that flag since it was written; the app's own pipeline
did not — caught 2026-10-06, when queueing a test film would have pulled ~10 GB off a NAS that was
mid-stream with its swap full and a load average of 200.

The flag is read over the app's own FTP connection (the login lands in the user's home, so it is
/home/stream-guard/ACTIVE there). The listing must also show the guard's state.json: an empty or
wrong directory proves nothing. ANY failure to read it counts as streaming — the rule is about not
hurting a stream, and a check that cannot run must not license heavy NAS work.

THE PLEX THROTTLE SETTING (user-dictated 2026-10-06, after Visionary's toggle): on by default, and
on means everything above plus a cap on a transfer already in flight when a stream starts
(StreamLimiter). Off means full speed, stream or not — Adam's call to make, made in Settings.
"""

import threading
import time

FLAG_DIR = "/home/stream-guard"
POLL_SECONDS = 120
# HOW OFTEN A WAIT LOOKS UP between checks of the flag: a removed film or the Plex throttle being
# switched off in Settings is noticed within this, not at the next two-minute check of the NAS.
TICK_SECONDS = 5
# THE IN-FLIGHT CAP, Visionary's dvlane.THROTTLE_BPS: a transfer already running when a stream
# starts slows to this rather than stopping, so a 40 GB pull is not thrown away at 90%.
THROTTLE_BPS = 25000000
# How long one answer about the stream is trusted by a transfer's limiter (each check is an FTP
# login of its own, and a transfer asks every couple of seconds).
LIMITER_CACHE_SECONDS = 30

# The last answer any check got, for the Settings popover's "Now:" line. Read by the poll, which must
# never touch the NAS itself — so it shows what the gate last saw, with when.
_LAST = {"busy": None, "why": None, "at": None}
_LAST_LOCK = threading.Lock()


def last():
    """POLL-SAFE. {busy, why, at} from the most recent check, or Nones before the first one."""
    with _LAST_LOCK:
        return dict(_LAST)


def _record(busy, why):
    with _LAST_LOCK:
        _LAST.update({"busy": bool(busy), "why": why, "at": time.time()})
    return busy, why


def _brief(e):
    """PURE. What went wrong, readable: the message (transfer.connect names every host's failure),
    or the type when there is no message."""
    msg = str(e).strip()
    return (msg if msg else type(e).__name__)[:240]


def throttle_enabled():
    """The Plex throttle setting, read now. Fails safe to ON."""
    try:
        import settings
        return settings.plex_throttle()
    except Exception:  # noqa: BLE001 — unreadable: keep protecting the stream
        return True


def streaming(connect=None):
    """(True|False, reason). True while a stream is on OR when that cannot be established."""
    if connect is None:
        import transfer
        connect = transfer.connect
    try:
        ftp = connect(timeout=60)
    except Exception as e:                       # noqa: BLE001 — any failure is "cannot tell"
        return _record(True, "NAS unreachable (%s) — treated as streaming" % _brief(e))
    try:
        names = [str(n).rsplit("/", 1)[-1] for n in ftp.nlst(FLAG_DIR)]
    except Exception as e:                       # noqa: BLE001
        return _record(True, "could not read the stream flag (%s) — treated as streaming"
                       % type(e).__name__)
    finally:
        try:
            ftp.quit()
        except Exception:                        # noqa: BLE001
            pass
    if "state.json" not in names:
        return _record(True, "stream-guard's state is not where it should be — treated as streaming")
    if "ACTIVE" in names:
        return _record(True, "someone is streaming from Plex")
    return _record(False, "no stream")


def wait_for_no_stream(abort=None, poll=POLL_SECONDS, on_wait=None, check=None, sleep=time.sleep,
                       enabled=None, tick=TICK_SECONDS):
    """True once nobody is streaming, or once the Plex throttle is OFF; False if `abort` was set while
    waiting (a removed film).

    The flag is read every `poll` seconds, but the wait wakes every `tick` to look at `abort` and the
    setting, so neither waits out a two-minute sleep. `enabled` defaults to the live setting."""
    check = check or streaming
    enabled = enabled or throttle_enabled
    waited = 0
    while True:
        if abort is not None and abort.is_set():
            return False
        if not enabled():
            return True
        busy, why = check()
        if not busy:
            return True
        if on_wait:
            on_wait(why, waited)
        slept = 0
        while slept < poll:
            step = min(tick, poll - slept)
            sleep(step)
            slept += step
            if abort is not None and abort.is_set():
                return False
            if not enabled():
                return True
        waited += poll


class StreamLimiter(object):
    """The transfer `limit` callable: THROTTLE_BPS while someone is streaming and the throttle is on,
    None (full speed) otherwise. Like Visionary's DV lane, an unanswerable check counts as streaming.

    THE CHECK NEVER RUNS ON THE TRANSFER'S THREAD. It is an FTP login of its own, with a 60 s timeout
    per host, and the transfer asks from inside its RETR/STOR callback — so a check run inline on a
    loaded NAS stalled the transfer one login at a time, left its data connection idle long enough to
    be dropped, and kept a removed film waiting on the login (caught in review 2026-10-06, before it
    shipped). A stale answer starts ONE background refresh and the transfer carries on with the last
    answer it had. Until the first answer, nothing is capped: the transfer only started because the
    gate had just found no stream (or the throttle is off). The cache is stamped when an answer
    ARRIVES, as Visionary's is, so a slow check is not followed straight away by another.

    `on_change(capped, why)` fires when the cap comes on or goes off, for the UI. `background=False`
    runs the check inline, for tests."""

    def __init__(self, check=None, enabled=None, cap=THROTTLE_BPS, cache=LIMITER_CACHE_SECONDS,
                 clock=time.monotonic, on_change=None, background=True):
        self._check = check or streaming
        self._enabled = enabled or throttle_enabled
        self._cap = cap
        self._cache = cache
        self._clock = clock
        self._on_change = on_change
        self._background = background
        self._lock = threading.Lock()
        self._at = None
        self._checking = False
        self._busy, self.why = False, None
        self._capped = False

    def _refresh(self):
        try:
            busy, why = self._check()
        except Exception as e:  # noqa: BLE001 — a check that cannot run counts as streaming
            busy, why = True, "stream check failed (%s) — treated as streaming" % _brief(e)
        with self._lock:
            self._busy, self.why = bool(busy), why
            self._at = self._clock()
            self._checking = False

    def _maybe_refresh(self):
        with self._lock:
            if self._checking:
                return
            if self._at is not None and self._clock() - self._at < self._cache:
                return
            self._checking = True
        if self._background:
            threading.Thread(target=self._refresh, name="expurgate-stream-check", daemon=True).start()
        else:
            self._refresh()

    def __call__(self):
        if not self._enabled():
            capped = False
        else:
            self._maybe_refresh()
            with self._lock:
                capped = self._busy
        if capped != self._capped:
            self._capped = capped
            if self._on_change:
                self._on_change(capped, self.why if capped else None)
        return self._cap if capped else None


def throttle_note(capped, why):
    """PURE. The running step's note for a cap coming on (None when it comes off). Says WHY: a cap
    because the check could not be answered is not "someone is watching", and saying so would point
    at the wrong thing."""
    if not capped:
        return None
    mbs = THROTTLE_BPS // 1000000
    if not why or why == "someone is streaming from Plex":
        return "slowed to %d MB/s for a Plex stream" % mbs
    return "slowed to %d MB/s: %s" % (mbs, why)
