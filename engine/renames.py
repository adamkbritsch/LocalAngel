"""Follow Magnet's rename record, so a queued film is still found after its file is renamed.

PORTED FROM VISIONARY (its engine/renames.py), user-dictated 2026-12-27 ("copy the refresh
mechanism from visionary"), as Expurgate's own code: the same record, the same reader, the same
rules. Nothing here imports Visionary or needs it installed.

WHY. Magnet's Automatic renames and moves library files and folders on its own, and the queue
names a film by its path on the NAS. Drive (2011) was queued as "... [2160p UHD BluRay HEVC 10bit
...].mkv". On 2026-12-24 Automatic renamed the file to "... [2160p UHD BluRay HDR10 DV HEVC 10bit
...].mkv", and on 2026-12-27 the download asked the NAS three times for a file that had not been
there for three days and parked the film as "not found on the NAS". Visionary's queue had
followed the same line within a minute of it being written.

THE RECORD. Automatic writes one line per change to renames.jsonl, AFTER the change succeeded:

    {"at": "YYYY-MM-DDTHH:MM:SSZ", "old": "<relay path>", "new": "<relay path>",
     "by": "rename|organizer|backfill", "kind": "file|folder"}

It is permanent and append-only, never pruned or rewritten, and a line you can see is a change
that happened. A "folder" line moves everything under `old`. Relay paths are /queue/<Volume>/...;
the FTP path is /<Volume>/... with the same, real names, which the queue mostly holds in
smbftpd's wire form (transfer.display_name), because that is what a listing hands back.

poll() reads the record on from a saved byte offset and applies each new complete line once, in
order, then saves the offset past it. A line that cannot be applied is tried again on the next
pass and holds back the lines after it. Every step is a no-op once done, so a second pass is safe.

THE WHOLE RECORD IS READ THE FIRST TIME, from byte 0. Expurgate started following with 315 lines
already written, and the one Drive needed was line 78.

WHAT FOLLOWS A LINE: only where the film's file IS (the queue row's `nas_path`,
worklist.follow_rename). The row keeps the path it was queued under as its name, which is
Visionary's rule for a queued movie and the reason nothing under way starts again: the scan
folder, the local copy, the plan, the pipeline's steps and the app's own page are all found by
that name. The download, the subtitle files beside the film and the upload of the edition read
`nas_path`, and they read it from the queue file each time, so there is no second copy of a path
in memory to keep in step (Visionary needs a journal for that; Expurgate does not).
"""
import collections
import ftplib
import io
import json
import os
import threading
import time

import transfer
import worklist

STATE_DIR = os.path.expanduser("~/.expurgate")
STATE_NAME = "renames_state.json"
RECORD = "/MediaVolume3/magnet/renames.jsonl"   # Automatic's own record; read-only, never written
VOLUMES = ("Media", "MediaVolume2", "MediaVolume3")   # /queue/<Volume>/... = /<Volume>/...
KINDS = ("file", "folder")
POLL_SECONDS = 60

FOLLOWED = []            # callables (move, [queued path, ...]) told when queued films moved
SAY = []                 # callables (kind, detail): the engine's event log, when there is one
_STATUS = {}             # read_at (last good read), error (the current trouble), said (told once)
_LOCK = threading.Lock()  # one pass at a time


def _say(kind, detail):
    for tell in list(SAY):
        try:
            tell(kind, detail)
        except Exception:  # noqa: BLE001 — a log line must never cost a rename its place
            pass


# ---- names --------------------------------------------------------------------------------

def _real(s):
    return transfer.display_name(s) if isinstance(s, str) else s


def _ascii(s):
    try:
        s.encode("ascii")
        return True
    except UnicodeEncodeError:
        return False


def _gb(s):
    """PURE. `s` in smbftpd's wire form: its GB18030 bytes read as latin-1 (what listings give)."""
    try:
        return s.encode("gb18030").decode("latin-1")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return transfer.to_wire(s)


def rewire(new_real, like, old_real):
    """PURE. `new_real` written the way the queue's `like` (which names `old_real`) is written.

    A path typed as real Unicode stays real, smbftpd's GB18030 wire form stays GB18030, and
    to_wire's form stays to_wire's. An ASCII name gives no hint, so a new non-ASCII name takes the
    listings' form: the next walk of the folder hands back the same string."""
    try:
        like.encode("latin-1")
    except UnicodeEncodeError:
        return new_real
    if like == old_real:
        if _ascii(old_real):
            return new_real if _ascii(new_real) else _gb(new_real)
        return transfer.to_wire(new_real)
    if like == _gb(old_real):
        return _gb(new_real)
    return transfer.to_wire(new_real)


class Move(collections.namedtuple("Move", "old new kind at by", defaults=("", ""))):
    """One line of the record: `old` and `new` are FTP paths with real names."""
    __slots__ = ()

    def path(self, p):
        """PURE. What the queue's path `p` is after this move, or None when the move does not
        touch it: `p` is `old` itself or, for a folder, somewhere under it, compared one whole
        folder name at a time. The queue mostly holds the FTP wire form of a name; that matches
        by its real name and keeps its form."""
        if not p or not isinstance(p, str):
            return None
        parts = (p.rstrip("/") or p).split("/")
        n = self.old.count("/") + 1
        if len(parts) < n or (len(parts) > n and self.kind != "folder"):
            return None
        head = "/".join(parts[:n])
        if head != self.old and _real(head) != self.old:
            return None
        return "/".join([rewire(self.new, head, self.old)] + parts[n:])


def _ftp(relay):
    """PURE. /queue/<Volume>/<rest> -> /<Volume>/<rest>; None outside the three volumes, for a
    bare volume, or for a path with an empty or dot part."""
    if not isinstance(relay, str) or not relay.startswith("/queue/"):
        return None
    parts = relay[len("/queue/"):].rstrip("/").split("/")
    if len(parts) < 2 or parts[0] not in VOLUMES or any(x in ("", ".", "..") for x in parts):
        return None
    return "/" + "/".join(parts)


def _decode(raw):
    try:
        d = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def parse(raw):
    """PURE. A record line -> Move, or None for a line Expurgate cannot use (broken, about
    somewhere else, or one that changes nothing)."""
    d = _decode(raw)
    if d is None:
        return None
    old, new, kind = _ftp(d.get("old")), _ftp(d.get("new")), d.get("kind")
    if not old or not new or kind not in KINDS or old == new or new.startswith(old + "/"):
        return None
    return Move(old, new, kind, str(d.get("at") or ""), str(d.get("by") or ""))


# ---- applying one line --------------------------------------------------------------------

def follow_queue(move, state_dir=None):
    """The queued paths of the films this line moved, after writing the queue. Read, changed and
    written under the queue's one lock (worklist.LOCK): a line is applied exactly once, so a
    write that lost a race with another writer of the file would never be made again."""
    path = worklist.list_path(state_dir or STATE_DIR)
    with worklist.LOCK:
        if not os.path.exists(path):
            return []
        wl, _why = worklist.load(path)
        changed = worklist.follow_rename(wl, move)
        if changed:
            worklist.save(wl, path, wl.get("updated"))
    return changed


def apply(move, state_dir=None):
    """Apply one line; how many queued films it moved. Raises when the queue could not be
    written, so the line is tried again. Whoever asked to hear (FOLLOWED) is told after the
    queue is right, and a listener that fails is reported, never a reason to hold the record."""
    changed = follow_queue(move, state_dir)
    if not changed:
        return 0
    wl, _why = worklist.load(worklist.list_path(state_dir or STATE_DIR))
    now = {i.get("remote_path"): worklist.nas_path(i) for i in wl.get("items") or []}
    for p in changed:
        _say("film_renamed", {"path": p, "now": now.get(p)})
    for told in list(FOLLOWED):
        try:
            told(move, list(changed))
        except Exception as e:  # noqa: BLE001
            _say("rename_listener_failed", {"why": "%s: %s" % (e.__class__.__name__, e)})
    return len(changed)


# ---- reading the record -------------------------------------------------------------------

def fetch_record(offset, timeout=20):
    """The record from byte `offset` on, over Expurgate's own FTP login: None while there is no
    record (no rename has run yet, or this Mac has no NAS set up at all), else (its size, its
    bytes from `offset`). Raises when the NAS cannot be asked."""
    if transfer.config_problems():
        return None
    ftp = transfer.connect(timeout=timeout)
    try:
        ftp.voidcmd("TYPE I")
        try:
            size = int(ftp.size(RECORD) or 0)
        except ftplib.error_perm as e:
            if str(e).startswith("550"):
                return None
            raise
        if size <= offset:
            return size, b""
        buf = io.BytesIO()
        ftp.retrbinary("RETR " + RECORD, buf.write, rest=offset)
        return size, buf.getvalue()
    finally:
        try:
            ftp.quit()
        except ftplib.all_errors:
            pass


def state_path(state_dir=None):
    """PURE."""
    return os.path.join(state_dir or STATE_DIR, STATE_NAME)


def _read_state(state_dir=None):
    try:
        with open(state_path(state_dir)) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_state(d, state_dir=None):
    path = state_path(state_dir)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".part"
    with open(tmp, "w") as f:
        json.dump(d, f)
    os.replace(tmp, path)


def _trouble(text):
    """The reader is stuck on `text`: kept for /api/state, said once (not every minute)."""
    _STATUS["error"] = text
    if _STATUS.get("said") != text:
        _STATUS["said"] = text
        _say("rename_record_stuck", {"why": text})


def _clear():
    _STATUS["error"] = None
    _STATUS["said"] = None


def view(state_dir=None):
    """The reader's state for /api/state: where it has read to, when it last read the record,
    and what keeps it from reading on (None when nothing does)."""
    st = _read_state(state_dir)
    return {"offset": int(st.get("offset") or 0), "lines": int(st.get("lines") or 0),
            "at": st.get("at"), "read_at": _STATUS.get("read_at"), "error": _STATUS.get("error")}


def poll(fetch, state_dir=None):
    """Read the record on from the saved offset and apply each new complete line, in order.

    `fetch(offset)` gives None while there is no record, or (the whole record's size in bytes,
    its bytes from `offset` on); it raises when the record cannot be read. Returns how many lines
    were applied."""
    with _LOCK:
        st = _read_state(state_dir)
        offset, count, at = int(st.get("offset") or 0), int(st.get("lines") or 0), st.get("at")
        try:
            got = fetch(offset)
        except Exception as e:  # noqa: BLE001 — a NAS hiccup: read again next pass
            _trouble("can't read the rename record (%s: %s); trying again"
                     % (e.__class__.__name__, e))
            return 0
        _STATUS["read_at"] = time.time()
        if got is None:
            _clear()
            return 0
        size, data = got
        if size < offset:
            _trouble("the rename record is shorter (%d bytes) than the %d bytes already read, "
                     "so it was replaced or cut: no line is applied until that is looked into"
                     % (size, offset))
            return 0
        applied = followed = 0
        stuck = None
        while True:
            nl = data.find(b"\n")
            if nl < 0:
                break                    # a line still being written waits for the next pass
            raw, rest = data[:nl], data[nl + 1:]
            text = raw.decode("utf-8", "replace").strip()
            m = parse(text)
            if m is not None:
                try:
                    followed += apply(m, state_dir)
                except Exception as e:  # noqa: BLE001 — this line, and the ones after it, wait
                    stuck = ("line %d of the rename record could not be applied (%s: %s); "
                             "trying again" % (count + 1, e.__class__.__name__, e))
                    break
                applied += 1
                at = m.at or at
            elif _decode(text) is None and text:
                _say("rename_record_line_skipped", {"line": count + 1, "text": text[:200]})
            data, offset, count = rest, offset + nl + 1, count + 1
            _write_state({"offset": offset, "lines": count, "at": at}, state_dir)
        if stuck:
            _trouble(stuck)
        else:
            _clear()
        if followed:
            _say("rename_record", {"lines": applied, "films": followed})
        return applied


def refresh(queued_path, fetch=None, state_dir=None):
    """Read the record NOW and say whether the film queued as `queued_path` moved because of it.

    For a download the NAS answered "not found" to. Visionary re-lists before it retries a source
    that is gone (its series.mark_stale); a film here is one file, so the record is what there is
    to re-read. A rename written in the last minute is then followed before the miss counts
    against the film, instead of after it has been parked."""
    sd = state_dir or STATE_DIR

    def where():
        wl, _why = worklist.load(worklist.list_path(sd))
        for i in wl.get("items") or []:
            if i.get("remote_path") == queued_path:
                return worklist.nas_path(i)
        return None

    before = where()
    if before is None:
        return False
    poll(fetch or fetch_record, sd)
    return where() != before
