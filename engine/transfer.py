"""FTP to the NAS, ported from Visionary's transfer.py — deliberately without its destructive half.

Visionary's module is the proven one: it has been moving 30 GB masters to this exact NAS for
months, and every comment below records a failure it actually hit. What is NOT ported is
`replace_original` and `delete_tree`. Visionary's job ends with the upscale standing in for the
source, so overwriting an original is correct there. Discretion's first hard rule is that an
original is never modified or overwritten — so the capability is absent rather than unused. A
function that cannot be called cannot be called by mistake.

Discretion only ever writes a NEW file: `<name> {edition-Filtered <tier>}.mkv`, into the directory
the original already lives in, which is also what Plex's edition grouping requires.
"""

import ftplib
import json
import os
import time

CONFIG_FILE = os.path.expanduser("~/.expurgate/config.json")

# What smbftpd yields automatically (user gid 10 + umask 007) — Plex-readable with no chown.
MEDIA_OWNER = "1000:10"
TRANSFER_TIMEOUT = 300


def _config():
    try:
        with open(CONFIG_FILE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def nas_hosts():
    """The NAS host(s) to try IN ORDER — from env/config ONLY, no baked-in defaults.

    A repo that ships someone's LAN address is a repo that quietly tries to reach it on a stranger's
    machine. `EXPURGATE_NAS_FTP_HOST` forces a single host; config `ftp_hosts` sets the list."""
    forced = os.environ.get("EXPURGATE_NAS_FTP_HOST") or _config().get("ftp_host")
    if forced:
        return [forced]
    return list(_config().get("ftp_hosts") or [])


def config_problems():
    """PURE-ish. What is missing for the NAS — key NAMES only, never values. [] when complete."""
    missing = []
    if not nas_hosts():
        missing.append("ftp_hosts")
    s = ftp_settings()
    if not s["user"]:
        missing.append("ftp_user")
    if not s["passwd"]:
        missing.append("ftp_pass")
    return missing


def ftp_settings():
    """Port/user/password from env first, then ~/.expurgate/config.json. Never committed."""
    c = _config()
    return {"port": int(os.environ.get("EXPURGATE_NAS_FTP_PORT") or c.get("ftp_port") or 21),
            "user": os.environ.get("EXPURGATE_NAS_FTP_USER") or c.get("ftp_user") or "",
            "passwd": os.environ.get("EXPURGATE_NAS_FTP_PASS") or c.get("ftp_pass") or ""}


def to_wire(s):
    """A path built from real Unicode -> the form connect()'s latin-1 encoding puts on the wire.

    latin-1 round-trips any BYTE but cannot ENCODE above U+00FF, so one en dash in a path made
    every command touching it raise UnicodeEncodeError and took down Visionary's whole state poll
    (live-caught 2026-08-20). ASCII and already-wire strings pass through untouched."""
    if not s or not isinstance(s, str):
        return s
    try:
        s.encode("latin-1")
        return s
    except UnicodeEncodeError:
        pass
    for enc in ("utf-8", "gb18030"):
        try:
            return s.encode(enc).decode("latin-1")
        except (UnicodeEncodeError, UnicodeDecodeError):
            continue
    return s


def display_name(s):
    """Human-readable form of a wire name, FOR DISPLAY ONLY.

    NEVER feed this back into a path: RETR/STOR/SIZE need the exact wire bytes, and the disk's
    clean UTF-8 name is not what smbftpd answers to."""
    if not s or not isinstance(s, str):
        return s
    try:
        b = s.encode("latin-1")
    except UnicodeEncodeError:
        return s
    for enc in ("utf-8", "gb18030"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            continue
    return s


class _WireFTP(ftplib.FTP):
    """FTP that can carry a path containing real Unicode. Everything else is unchanged."""

    def putcmd(self, line):
        super().putcmd(to_wire(line))


def connect(timeout=15):
    """Open an FTP connection, trying each host in order."""
    s = ftp_settings()
    hosts = nas_hosts()
    if not hosts:
        raise ftplib.error_perm(
            "no NAS FTP host configured — copy config.example.json to ~/.expurgate/config.json "
            "(chmod 600) and set ftp_hosts, ftp_user, ftp_pass (ftp_port if not 21), or export "
            "EXPURGATE_NAS_FTP_HOST / _USER / _PASS / _PORT")
    errors = []
    for host in hosts:
        try:
            ftp = _WireFTP()
            # latin-1 decodes ANY byte 0-255 and round-trips it exactly, so a filename carrying a
            # stray non-UTF-8 byte cannot crash a listing, and RETR/STOR still send the original
            # bytes back. The default utf-8 raises on 0xa1.
            ftp.encoding = "latin-1"
            ftp.connect(host, s["port"], timeout=timeout)
            ftp.login(s["user"], s["passwd"])
            # ASK FOR UTF-8 EXPLICITLY. ftplib only sends this when its own encoding is utf-8, and
            # ours is deliberately latin-1 — so Visionary never asked, smbftpd fell back to its
            # legacy codepage and transcoded every non-ASCII filename to GB18030 on the wire. A
            # name looked up by its real spelling then never matched, and one channel sat
            # unprocessed for EIGHT DAYS reporting zero pending work (live-caught 2026-08-29).
            try:
                ftp.sendcmd("OPTS UTF8 ON")
            except ftplib.all_errors:
                pass
            ftp.set_pasv(True)
            return ftp
        except ftplib.all_errors as e:
            errors.append((host, e))
    # EVERY HOST'S REASON, not the last one's. Live-caught 2026-10-06: the LAN address timed out
    # logging in while the NAS was loaded, the Tailscale one too, and what surfaced was the DNS
    # failure of the `.local` fallback — "NAS unreachable (gaierror)" — which pointed at the wrong
    # thing entirely. One host keeps its own exception, type and all.
    if len(errors) == 1:
        raise errors[0][1]
    raise ftplib.error_temp("; ".join("%s: %s" % (h, describe(e)) for h, e in errors)
                            or "no FTP host reachable")


def describe(e):
    """PURE. An exception as a short readable reason: its message, or its type when it has none
    (socket.timeout's message is just "timed out")."""
    msg = str(e).strip()
    return ("%s: %s" % (type(e).__name__, msg) if msg else type(e).__name__)[:160]


def remote_size(ftp, path):
    """Size in bytes, or None. None means UNKNOWN and must never be read as zero."""
    try:
        ftp.voidcmd("TYPE I")
        return ftp.size(path)
    except ftplib.all_errors:
        return None


def ftp_listdir(ftp, path):
    """Entry basenames in one FTP dir (MLSD preferred, NLST fallback)."""
    try:
        return [n for n, _f in ftp.mlsd(path) if n not in (".", "..")]
    except ftplib.all_errors:
        try:
            return [p.rsplit("/", 1)[-1] for p in ftp.nlst(path)]
        except ftplib.all_errors:
            return []


def ftp_listdir_sized(ftp, path):
    """[(basename, bytes)] — MLSD already carries the size fact, so a listing that had to happen
    anyway also answers "how big is it" with no extra round trip."""
    try:
        out = []
        for name, facts in ftp.mlsd(path):
            if name in (".", ".."):
                continue
            try:
                out.append((name, int(facts.get("size") or 0)))
            except (TypeError, ValueError):
                out.append((name, 0))
        return out
    except ftplib.all_errors:
        return [(n, 0) for n in ftp_listdir(ftp, path)]


def ftp_listdir_typed(ftp, path):
    """[(basename, bytes, is_dir)] — MLSD already knows which entries are directories.

    ftp_listdir_sized throws that fact away, which is fine for a caller that knows what it is
    looking at and useless for one BROWSING: a library is a tree, and telling a folder from a film
    by guessing at its size or its extension gets both wrong (a directory named "Movie.mkv" exists
    on somebody's disk, and an extensionless file is not a folder).

    Falls back to a plain NLST with is_dir unknown-as-False, the same shape ftp_listdir_sized falls
    back to, because a server without MLSD should still list."""
    try:
        out = []
        for name, facts in ftp.mlsd(path):
            if name in (".", ".."):
                continue
            kind = (facts.get("type") or "").lower()
            try:
                size = int(facts.get("size") or 0)
            except (TypeError, ValueError):
                size = 0
            out.append((name, size, kind == "dir"))
        return out
    except ftplib.all_errors:
        return [(n, 0, False) for n in ftp_listdir(ftp, path)]


SIDECAR_MAX_BYTES = 5000000      # a subtitle file is kilobytes; anything this big is not one


def fetch_sidecars(remote_path, dest_dir, match, timeout=60):
    """([(name, role)], reason). Subtitle files sitting beside the film on the NAS (Plex naming:
    Film.en.srt, Film.eng.sdh.srt), fetched into `dest_dir` over ONE connection. `match(film_name,
    names) -> [(name, role)]` is subtitles.match_sidecars. Best-effort by design: subtitles add recall,
    so a failure here is reported and never fails a scan. Names are matched as displayed and fetched by
    their wire form (see to_wire)."""
    folder, film = remote_path.rsplit("/", 1)
    try:
        ftp = connect(timeout=timeout)
    except ftplib.all_errors as e:
        return [], "connect failed: %s" % describe(e)
    try:
        listing = ftp_listdir_typed(ftp, to_wire(folder))
        wire = {display_name(n): n for n, size, is_dir in listing
                if not is_dir and size <= SIDECAR_MAX_BYTES}
        picks = match(display_name(film), list(wire))
        got = []
        if picks:
            os.makedirs(dest_dir, exist_ok=True)
        for name, role in picks:
            local = os.path.join(dest_dir, os.path.basename(name))
            tmp = local + ".part"
            with open(tmp, "wb") as f:
                ftp.retrbinary("RETR " + to_wire(folder) + "/" + wire[name], f.write)
            os.replace(tmp, local)
            got.append((name, role))
        return got, "%d sidecar subtitle file(s)" % len(got)
    except ftplib.all_errors as e:
        return [], "sidecar fetch failed: %s" % describe(e)
    finally:
        try:
            ftp.quit()
        except ftplib.all_errors:
            pass


class _Aborted(Exception):
    """Raised from the transfer callback so a blocking RETR/STOR returns at once when the run is
    stopped, instead of finishing a 30 GB file nobody is waiting for."""


LIMIT_POLL_SECONDS = 2   # how often a transfer asks its `limit` for the current cap (Visionary's)


class Pacer(object):
    """Holds a transfer to `limit()` bytes/s, asked at most every LIMIT_POLL_SECONDS. None = no cap.

    Rate pacing, not pausing: after each block it sleeps just long enough to keep the bytes moved
    since the cap last changed at or under the cap — Visionary's nas_ftp loop, which the Plex
    throttle copies. Clock and sleep are injected so the arithmetic is tested without a NAS."""

    def __init__(self, limit=None, clock=time.monotonic, sleep=time.sleep, poll=LIMIT_POLL_SECONDS):
        self._limit, self._clock, self._sleep, self._poll = limit, clock, sleep, poll
        self._cap = None
        self._polled = None
        self._win_t, self._win_b = clock(), 0

    def after(self, nbytes):
        """Account `nbytes` just moved, then wait as long as the cap requires.

        A CEILING, NOT JUST AN AVERAGE (review 2026-10-06). The clock is read again after `limit()`
        returns, so time spent asking is never counted as time under the cap, and slack beyond one
        poll's worth is forgotten — otherwise a stall (a slow NAS, a slow check) banked credit that
        was then spent at full line rate in the middle of the stream the cap exists for."""
        if self._limit is None:
            return
        now = self._clock()
        if self._polled is None or now - self._polled >= self._poll:
            cap = self._limit()
            now = self._clock()
            self._polled = now
            if cap != self._cap:
                self._cap, self._win_t, self._win_b = cap, now, 0
        self._win_b += nbytes
        if self._cap:
            ahead = self._win_b / float(self._cap) - (self._clock() - self._win_t)
            if ahead > 0:
                self._sleep(min(ahead, self._poll))
            elif ahead < -self._poll:
                self._win_t, self._win_b = self._clock(), 0


def download(remote_path, local_dir, timeout=None, on_progress=None, abort=None, limit=None):
    """Pull one film from the NAS. Returns (ok, local_path, reason).

    The size verify is not optional. A dropped data connection can end RETR cleanly with a PARTIAL
    file, and an unverified short download surfaces much later as a corrupt decode — Visionary shipped
    an episode that way before this check existed.

    IT CONTINUES WHERE IT STOPPED (user-dictated 2026-10-07: a restarted app re-downloaded a 47 GB
    film it already had, from byte 0). A local file already at the remote size is not fetched again;
    a shorter one is APPENDED to from its last byte with FTP REST. A server that refuses REST, or a
    local file LONGER than the remote, starts over — the size verify at the end is the same either way.

    `limit` is a callable giving the current cap in bytes/s or None (streamgate.StreamLimiter)."""
    os.makedirs(local_dir, exist_ok=True)
    local = os.path.join(local_dir, os.path.basename(remote_path))
    try:
        ftp = connect(timeout=timeout or TRANSFER_TIMEOUT)
    except ftplib.all_errors as e:
        return False, local, "FTP connect/login failed: %s" % e
    try:
        total = remote_size(ftp, remote_path)
        have = os.path.getsize(local) if os.path.isfile(local) else 0
        if total is not None and have == total:
            if on_progress and total:
                on_progress(total, total)
            return True, local, "already downloaded: %d bytes (size-verified)" % have
        offset = have if (total is not None and 0 < have < total) else 0
        done = [offset]
        pacer = Pacer(limit)

        def _pull(rest):
            with open(local, "ab" if rest else "wb") as f:
                def _write(block):
                    if abort is not None and abort.is_set():
                        raise _Aborted()
                    f.write(block)
                    done[0] += len(block)
                    if on_progress and total:
                        on_progress(done[0], total)
                    pacer.after(len(block))
                ftp.retrbinary("RETR " + remote_path, _write, rest=rest or None)
        try:
            _pull(offset)
        except ftplib.error_perm as e:
            if not offset:
                raise
            # REST refused: start over rather than append to the wrong place.
            done[0] = 0
            _pull(0)
        lsz = os.path.getsize(local)
        if total is None:
            return False, local, "size unverifiable (SIZE failed); got %d bytes — rejecting" % lsz
        if total != lsz:
            return False, local, "PARTIAL download: remote %d != local %d bytes" % (total, lsz)
        how = " (continued from %d bytes)" % offset if offset else ""
        return True, local, "downloaded %d bytes (size-verified)%s" % (lsz, how)
    except _Aborted:
        return False, local, "aborted mid-download (kept %d bytes to continue from)" % done[0]
    except ftplib.all_errors as e:
        return False, local, "download failed: %s" % e
    finally:
        try:
            ftp.quit()
        except ftplib.all_errors:
            pass


def makedirs(ftp, remote_dir):
    """mkdir -p over FTP: create each component, ignoring 'already exists'."""
    cur = ""
    for part in remote_dir.strip("/").split("/"):
        cur += "/" + part
        try:
            ftp.mkd(cur)
        except ftplib.all_errors:
            pass


def upload(local_file, remote_dir, timeout=None, on_progress=None, make_dirs=False, limit=None):
    """Push the filtered edition to the NAS. Returns (ok, remote_path, reason).

    smbftpd writes it as uid 1000 / gid 10 (umask 007), which is Plex-readable with no chown.

    The delete-before-STOR branch only ever touches THIS file's own target name, which by
    construction carries `{edition-Filtered ...}` and therefore can never be an original."""
    final = remote_dir.rstrip("/") + "/" + os.path.basename(local_file)
    lsz = os.path.getsize(local_file)
    try:
        ftp = connect(timeout=timeout or TRANSFER_TIMEOUT)
    except ftplib.all_errors as e:
        return False, final, "FTP connect/login failed: %s" % e
    try:
        if make_dirs:
            makedirs(ftp, remote_dir)
        # ALREADY SHIPPED? An upload cut after its last byte leaves a complete file at the target;
        # re-STORing it can be refused outright (553 on an existing file, observed live) and even
        # when allowed it re-sends gigabytes for nothing. Presence-at-exact-size IS the same
        # verification the fresh path requires below.
        rs = remote_size(ftp, final)
        if rs == lsz:
            return True, final, "already on the NAS at %d bytes (size-verified) — STOR skipped" % lsz
        if rs is not None:
            try:
                ftp.delete(final)
            except ftplib.all_errors:
                pass
        done = [0]
        pacer = Pacer(limit)

        def _sent(block):
            done[0] += len(block)
            if on_progress and lsz:
                on_progress(done[0], lsz)
            pacer.after(len(block))
        with open(local_file, "rb") as f:
            ftp.storbinary("STOR " + final, f, callback=_sent)
        rs = remote_size(ftp, final)
        if rs is None:
            return False, final, "upload size unverifiable (SIZE failed) — rejecting %d bytes" % lsz
        if rs != lsz:
            return False, final, "size mismatch after upload: remote %d != local %d" % (rs, lsz)
        return True, final, "uploaded %d bytes (FTP -> owner %s)" % (lsz, MEDIA_OWNER)
    except ftplib.all_errors as e:
        return False, final, "upload failed: %s" % e
    finally:
        try:
            ftp.quit()
        except ftplib.all_errors:
            pass
