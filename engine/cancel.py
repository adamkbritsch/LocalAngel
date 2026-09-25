"""Cancellation tokens, keyed by the film a pass is working on.

WHY A REGISTRY AND NOT A FLAG ON THE SUPERVISOR. The thread that learns a film was removed is the
HTTP handler; the thread doing the work is the supervisor, and the work it is inside is a 30 GB FTP
transfer or a subprocess three modules down. A token both threads can reach by the film's own
identity is the smallest thing that lets one interrupt the other without either holding a reference
to the other, and without the deep layers importing the dashboard.

KEYED BY REMOTE PATH. Not by fingerprint: the fingerprint is not known until the scan that is being
cancelled has already opened and read the file, so it cannot name the work while the work is
cancellable. The remote path is what the work list, the supervisor's `current`, and the downloaded
file's basename all agree on.

`cancel` NEVER CREATES A TOKEN, and that restraint is the whole correctness argument. A `cancel`
that registered a set event for an unknown film would leave that event in the table forever, and
re-adding the same film later would abort its pass the instant it started — a removal in September
silently killing a scan in October. So cancellation only reaches work that has announced itself,
and the race it cannot cover (a removal landing between `next_work` picking a film and `_run_pass1`
taking its token) is closed on the supervisor's side instead, by re-reading the work list after the
token exists. Two cheap mechanisms, neither of which can outlive the pass it belongs to.
"""

import threading

# What a cancelled stage reports, everywhere. Compared against by `pass1` and the supervisor, so it
# is a constant rather than a literal spelled four ways.
REASON = "cancelled"


class Registry(object):
    """Live cancellation tokens. Thread-safe; one instance is the module default."""

    def __init__(self):
        self._lock = threading.Lock()
        self._tokens = {}

    def token(self, key):
        """The abort event for `key`, created if this is the first claim on it.

        Returns the SAME event for a repeated claim, so a re-entrant caller cannot end up holding a
        token nobody can cancel."""
        if not key:
            return threading.Event()
        with self._lock:
            ev = self._tokens.get(key)
            if ev is None:
                ev = threading.Event()
                self._tokens[key] = ev
            return ev

    def cancel(self, key):
        """Set the token for `key` if work is holding one. (cancelled, reason).

        Deliberately does not create one — see the module docstring."""
        if not key:
            return False, "no key"
        with self._lock:
            ev = self._tokens.get(key)
        if ev is None:
            return False, "nothing in flight for that film"
        ev.set()
        return True, "cancelled the pass in flight"

    def is_cancelled(self, key):
        with self._lock:
            ev = self._tokens.get(key)
        return bool(ev and ev.is_set())

    def release(self, key):
        """Drop the token. Called from the `finally` of the pass that took it, always."""
        if not key:
            return False
        with self._lock:
            return self._tokens.pop(key, None) is not None

    def active(self):
        """[(key, cancelled)] for everything holding a token. Diagnostics only."""
        with self._lock:
            return sorted((k, ev.is_set()) for k, ev in self._tokens.items())


_DEFAULT = Registry()


def token(key):
    return _DEFAULT.token(key)


def cancel(key):
    return _DEFAULT.cancel(key)


def is_cancelled(key):
    return _DEFAULT.is_cancelled(key)


def release(key):
    return _DEFAULT.release(key)


def active():
    return _DEFAULT.active()


def stopped(abort):
    """PURE-ish. True when `abort` is a set event. The one-line check the deep layers use."""
    return abort is not None and abort.is_set()
