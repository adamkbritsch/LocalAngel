"""The engine's HTTP surface. ThreadingHTTPServer on 8766; the SwiftUI app polls /api/state.

Port 8766, not 8765: Visionary owns 8765 and both are expected to run at once.

Loopback is trusted unconditionally; anything else needs the token in ~/.discretion/remote_token,
the same rule Visionary uses. Everything here must be POLL-SAFE — no NAS or FTP I/O on the
/api/state path, because a cold cache during an outage would hang every poll for the duration of
the outage (Visionary live-caught exactly that).
"""

import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import segmap  # noqa: E402
import versions  # noqa: E402

STATE_DIR = os.path.expanduser("~/.discretion")
MAPS_DIR = os.path.join(STATE_DIR, "maps")
TOKEN_PATH = os.path.join(STATE_DIR, "remote_token")
_LOOPBACK = ("127.0.0.1", "::1", "localhost")

_LOCK = threading.Lock()          # segment maps are read-modify-written by several handlers
_SELECTED = {"fingerprint": None}


def _maps():
    """Every segment map on disk, newest first. Cheap enough to poll: a handful of small JSONs."""
    out = []
    try:
        names = os.listdir(MAPS_DIR)
    except OSError:
        return out
    for n in sorted(names):
        if not n.endswith(".json"):
            continue
        doc, why = segmap.load(os.path.join(MAPS_DIR, n))
        if doc:
            out.append(doc)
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
        "dv_profile": media.get("dv_profile"),
        "counts": segmap.counts_by_bucket(sm),
    }


def build_state(selected=None):
    """PURE-ish. The whole /api/state payload."""
    films = _maps()
    rows = [_film_row(f) for f in films]
    sel = selected or _SELECTED.get("fingerprint")
    if sel is None and rows:
        sel = rows[0]["fingerprint"]
    moments = []
    for f in films:
        if f.get("fingerprint") == sel:
            moments = f.get("moments") or []
            break
    return {
        "status": "idle" if not films else "ready",
        "queue": rows,
        "max_queue": versions.MAX_QUEUE,
        "selected": sel,
        "moments": moments,
    }


def apply_decision(fingerprint, decision, moment_id=None, label=None, scope=None):
    """Write a decision into a segment map. Returns (ok, reason, changed).

    `scope='label'` applies to every moment sharing the label in that film — the bulk action that
    makes a long queue tractable. Guarded by a lock because the UI can fire these faster than a
    read-modify-write cycle completes, and a lost update would silently drop a decision Adam made."""
    if decision not in segmap.DECISIONS:
        return False, "unknown decision %r" % decision, 0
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
            if not segmap.decision_fits(m.get("category"), decision):
                rejected.append(m.get("id"))
                continue
            m["decision"] = decision
            m["decision_source"] = "bulk_rule" if scope == "label" else "me"
            changed += 1
        if changed:
            segmap.save(sm, path)
    if rejected and not changed:
        return False, ("%r does nothing for those moment(s) — refused rather than written, because "
                       "a decision that renders nothing reads in review as one that was made"
                       % decision), 0
    return (changed > 0), ("%d moment(s) updated%s"
                           % (changed, (", %d refused as inert" % len(rejected)) if rejected
                              else "")), changed


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass                                # the poll would otherwise write a line every 1.5 s

    def _authorized(self):
        if (self.client_address or ("",))[0] in _LOOPBACK:
            return True
        try:
            with open(TOKEN_PATH) as f:
                want = f.read().strip()
        except OSError:
            return False
        return bool(want) and self.headers.get("X-Discretion-Token") == want

    def _json(self, payload, code=200):
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self._authorized():
            self._json({"error": "unauthorized"}, 403)
            return
        if self.path.startswith("/api/state"):
            self._json(build_state())
        elif self.path.startswith("/healthz"):
            self._json({"ok": True, "service": "discretion"})
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):
        if not self._authorized():
            self._json({"error": "unauthorized"}, 403)
            return
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
        except (ValueError, TypeError):
            self._json({"error": "bad json"}, 400)
            return

        if self.path.startswith("/api/decision"):
            ok, why, changed = apply_decision(
                body.get("fingerprint"), body.get("decision"),
                moment_id=body.get("moment"), label=body.get("label"),
                scope=body.get("scope"))
            self._json({"ok": ok, "reason": why, "changed": changed},
                       200 if ok else 400)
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
            self._json({"ok": ok, "reason": moved})
        else:
            self._json({"error": "not found"}, 404)


def main():
    os.makedirs(MAPS_DIR, exist_ok=True)
    srv = ThreadingHTTPServer(("0.0.0.0", versions.DISCRETION_PORT), Handler)
    srv.serve_forever()


if __name__ == "__main__":
    main()
