"""Discretion's side of the handshake with Visionary: ask for the machine, give it back.

Visionary is the 4K upscaling appliance that shares this laptop. It runs overnight and picks its own
work; Discretion needs the whole machine in bursts for a scan or a masked render. So Discretion asks
for a TTL'd lease on Visionary's `POST /api/yield`, and Visionary holds its stages at their next
segment boundary and resumes by itself when the lease lapses.

EVERY FAILURE HERE IS BENIGN, and that is a design decision rather than laziness. Visionary may not
be installed, may not be running, may be a different version without the endpoint, or may simply be
unreachable. In every one of those cases Discretion carries on and does its work: a missing lease is
a scheduling inefficiency — the two apps compete for CPU for a while — not a reason to refuse to
filter a film. The only thing that would be worse than not getting the lease is not running.

THE TTL IS WHAT MAKES THIS SAFE IN THE OTHER DIRECTION. If Discretion crashes, is force-quit, or the
laptop sleeps mid-render, the lease expires on Visionary's side and the upscaling queue resumes
without anyone noticing anything. Nothing here has to run a cleanup path for that to happen, which
is the point — a cleanup path that must run is a cleanup path that sometimes does not.

A lease is RENEWED rather than taken once for the whole stage. A Pass 2 render can be six hours if a
film needs the slow path, and asking for six hours up front would mean a crash costs Visionary six
hours of idling. Renewing every few minutes bounds that to the renewal interval.
"""

import json
import os
import socket
import urllib.error
import urllib.request

import versions

HOLDER = "discretion"
BASE = versions.VISIONARY_BASE
LEASE_SECONDS = versions.YIELD_LEASE_SECONDS
# Short. Visionary is on loopback, so anything slow means it is wedged — and waiting on a sibling is
# never worth delaying our own work for.
TIMEOUT = 4.0


def _post(path, payload, base=BASE, timeout=TIMEOUT):
    """(ok, doc_or_reason). Never raises."""
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(base.rstrip("/") + path, data=data, method="POST",
                                headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return True, json.loads(r.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        # A 404 is the interesting one: Visionary is running but predates the endpoint.
        return False, "HTTP %s from %s" % (e.code, path)
    except (urllib.error.URLError, socket.timeout, OSError, ValueError) as e:
        return False, "%s: %s" % (type(e).__name__, e)


def _get(path, base=BASE, timeout=TIMEOUT):
    """(ok, doc_or_reason). Never raises."""
    try:
        with urllib.request.urlopen(base.rstrip("/") + path, timeout=timeout) as r:
            return True, json.loads(r.read().decode("utf-8") or "{}")
    except (urllib.error.HTTPError, urllib.error.URLError, socket.timeout, OSError, ValueError) as e:
        return False, "%s: %s" % (type(e).__name__, e)


def present(base=BASE):
    """(reachable, detail). Is Visionary there at all?

    This is the handshake mini-youtube's VisionaryBridge already established: ask /api/state and see
    what comes back. Used to decide whether to bother asking for a lease, not to gate any work."""
    ok, doc = _get("/api/state", base)
    if not ok:
        return False, doc
    if not isinstance(doc, dict):
        return False, "unexpected /api/state payload"
    return True, {"armed": bool(doc.get("automation_enabled")),
                  "status": doc.get("status"),
                  "supports_yield": "yield_lease" in doc,
                  "lease": doc.get("yield_lease")}


def take(reason, seconds=LEASE_SECONDS, base=BASE):
    """(ok, detail). Ask for the machine. A failure is benign — see the module docstring."""
    ok, doc = _post("/api/yield", {"holder": HOLDER, "seconds": int(seconds),
                                   "reason": str(reason or "")}, base)
    if not ok:
        return True, "no lease taken (%s) — carrying on without it" % doc
    if not isinstance(doc, dict):
        # NEVER RAISE (review 2026-10-07): whatever answers on this port may not be Visionary, and
        # a lease exception reaches tick() and fails the FILM.
        return True, "no lease taken (unexpected reply) — carrying on without it"
    if not doc.get("ok"):
        # Visionary refused: usually another holder. Still not a reason to stop working.
        return True, "lease refused (%s) — carrying on without it" % doc.get("detail")
    detail = "held for %ds" % int(seconds)
    if doc.get("effective_now") is False:
        # Granted, but Visionary is inside resolve/extend/upload, which a lease never interrupts.
        detail += (" (not in force yet: Visionary is in `%s`, which a lease never cuts into)"
                   % doc.get("current_stage"))
    return True, detail


def release(reason="", base=BASE):
    """(ok, detail). Give it back early. Failing to is safe: the TTL does it anyway."""
    ok, doc = _post("/api/yield", {"holder": HOLDER, "release": True,
                                   "reason": str(reason or "")}, base)
    if not ok:
        return True, "could not release (%s) — the lease will lapse on its own" % doc
    if not isinstance(doc, dict):
        return True, "could not release (unexpected reply) — the lease will lapse on its own"
    return True, doc.get("detail") or "released"


def lease_pair(base=BASE, seconds=LEASE_SECONDS, enabled=True):
    """(take_fn, release_fn) shaped for runners.Supervisor.

    `enabled=False` returns the no-op pair, so the coexistence can be switched off without the
    supervisor knowing there is such a thing as a sibling."""
    if not enabled:
        return (lambda why: (True, "yielding disabled")), (lambda why: (True, "yielding disabled"))
    return (lambda why: take(why, seconds, base)), (lambda why: release(why, base))


# ---- is Visionary on this machine at all ---------------------------------------------------------
#
# Expurgate must work completely without Visionary (user-dictated 2026-10-07). Everything above
# already fails benign when it is absent; this is for the app, which hides the controls and wording
# that only mean something when Visionary is here (house rule: hide what is inert).

APP_PATHS = (os.path.expanduser("~/topaz-overnight-pipeline/Visionary.app"),
             "/Applications/Visionary.app",
             os.path.expanduser("~/Applications/Visionary.app"))


def installed(paths=APP_PATHS):
    return any(os.path.isdir(p) for p in paths)


def listening(host="127.0.0.1", port=8765, timeout=0.3):
    """A bare TCP connect — never /api/state, whose payload is hundreds of KB and slow under load."""
    import socket
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def listener_command(port=8765, timeout=5):
    """The command line of whatever LISTENS on `port`, or "" (lsof + ps, ~50 ms)."""
    import subprocess
    try:
        pids = subprocess.run(["/usr/sbin/lsof", "-nP", "-iTCP:%d" % port, "-sTCP:LISTEN", "-t"],
                              capture_output=True, text=True, timeout=timeout).stdout.split()
        if not pids:
            return ""
        return subprocess.run(["/bin/ps", "-o", "command=", "-p", pids[0]],
                              capture_output=True, text=True, timeout=timeout).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def is_visionary_command(command):
    """PURE. Visionary's engine runs from inside its app bundle."""
    return "Visionary.app/" in (command or "")


def running(port=8765, connect=None, command=None):
    """Visionary — not merely SOMETHING — is listening on its port (review 2026-10-07: AnkiConnect's
    default port is also 8765, and a bare connect counted it as Visionary, showed Visionary
    controls and sent it lease requests). The connect is first because a closed port refuses at
    once; only a listener is identified."""
    if not (connect or listening)():
        return False
    return is_visionary_command((command or listener_command)(port))


def presence(paths=APP_PATHS, probe=None):
    """{installed, running, present}. `present` = installed or running — a Mac with Visionary
    installed but stopped still shows its setting, because it applies the next time it runs."""
    inst = installed(paths)
    run = bool((probe or running)())
    return {"installed": inst, "running": run, "present": bool(inst or run)}
