"""FTP to the NAS, ported from Visionary's transfer.py — deliberately without its destructive half.

Visionary's module is the proven one: it has been moving 30 GB masters to this exact NAS for
months, and every comment below records a failure it actually hit. What is NOT ported is
`replace_original` and `delete_tree`. Visionary's job ends with the upscale standing in for the
source, so overwriting an original is correct there. Discretion's first hard rule is that an
original is never modified or overwritten — so the capability is absent rather than unused. A
function that cannot be called cannot be called by mistake.

Discretion only ever writes a NEW file: the source's name with its one edition tag reading
`{edition-Filtered <tier>...}` (render.edition_name), into the directory
the original already lives in, which is also what Plex's edition grouping requires.
"""

import ftplib
import hashlib
import json
import os
import re
import socket
import sys
import threading
import time

import filehead
import mkvhead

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


def _under_test():
    return "unittest" in sys.modules


class _WireFTP(ftplib.FTP):
    """FTP that can carry a path containing real Unicode. Everything else is unchanged."""

    def putcmd(self, line):
        super().putcmd(to_wire(line))

    def connect(self, *a, **kw):
        # A TEST NEVER REACHES THE NAS (Visionary's rule, 2026-10-06: a stray live login from a test
        # took 21 s and tripped its login breaker for the rest of the run). An OSError, so the code
        # under test sees exactly an unreachable NAS. Test fakes replace the class outright.
        if _under_test():
            raise OSError("a test tried to reach the NAS over FTP — fake transfer._WireFTP")
        return super().connect(*a, **kw)


def ftp_hosts():
    """Hosts to try IN ORDER (see nas_hosts)."""
    return nas_hosts()


class NoLanRoute(ftplib.error_temp):
    """connect(lan_only=True) found no route bound to the chosen link."""


class NasBusy(ftplib.error_temp):
    """The NAS answers but cannot finish a login: logins are being rationed (see the breaker)."""


AWAY = "the NAS does not answer; waiting for it"
DISKS = "the NAS answers and its disks are not up yet; waiting for them"


class NasAway(ftplib.error_temp):
    """Nobody answered at any of the NAS's addresses: switched off, starting again, or no way there. Or it
    answers and has no disks yet (`_volume_up`)."""

    def __init__(self, why="", said=AWAY):
        super().__init__(said)
        self.why = why


class WrongDevice(ftplib.error_perm):
    """Another device answers at the NAS's address, so nothing was sent there."""


def _route_order(hosts, wait=True):
    """[(host, local address to bind or None)] in the order to try.

    When the NAS network setting's link (naslink: Ethernet first by default) reaches the NAS
    DIRECTLY, the NAS's PROVEN LAN address goes FIRST, bound to that link (user-dictated 2026-10-07,
    after Visionary's of 2026-09-30). Anything else — away from home, a host forced by env/config, a
    detection error — keeps the configured order exactly."""
    plain = [(h, None) for h in hosts]
    if os.environ.get("EXPURGATE_NAS_FTP_HOST") or _config().get("ftp_host"):
        # A forced host is Adam's call — but under Ethernet only it still has to be reachable over
        # the cable, or every transfer would wait forever with the cable plugged in (review
        # 2026-10-07). His host, bound to the wired link that reaches it.
        try:
            import naslink
            if naslink.priority_setting() == "ethernet_only" and len(hosts) == 1:
                ln = naslink.detect(hosts[0])
                if ln.get("bound") and ln.get("wired") and ln.get("src"):
                    return [(hosts[0], ln["src"])]
        except Exception:  # noqa: BLE001
            pass
        return plain
    try:
        import naslink
        route = naslink.lan_route(hosts, wait)
    except Exception:  # noqa: BLE001 — never let link detection keep a film off the NAS
        return plain
    try:
        # AN ADDRESS SOMEBODY ELSE'S DEVICE ANSWERS AT IS NOT TRIED AT ALL (naslink.literal_refuted,
        # live-caught 2026-12-27 on another network numbered like home): a login there would hand
        # that device the NAS's password. The other configured hosts are tried as before.
        plain = [(h, src) for h, src in plain if not naslink.literal_refuted(h, wait)]
    except Exception:  # noqa: BLE001
        pass
    return ([route] + plain) if route else plain


# ---- the login breaker ------------------------------------------------------------------------
# Ported from Visionary (live 2026-10-06): a NAS that is out of memory still answers — the banner
# comes back at once — but the LOGIN (smbftpd's password check) stalls behind the swap: USER in 1 s,
# PASS in 138 s. Callers that gave up at their own 8-60 s and tried again left a pile of abandoned
# password checks running on the very box they were waiting for. Expurgate's own Drive download of
# 2026-10-07 ran straight through such a stretch (15:00-15:18, while Visionary uploaded Titanic).
#
# So the first patient login that times out AFTER the banner opens the breaker: logins then go ONE
# AT A TIME, each allowed LOGIN_PATIENT, and a quick probe (a timeout under LOGIN_TRIP_MIN) is
# refused at once with NasBusy. A login that completes healthy (LOGIN_HEALTHY) closes it; while
# nothing logs in, one background check per back-off window finds that out. Open connections — a
# transfer under way — are untouched.
LOGIN_TRIP_MIN = 15
BREAKER_BASE = 30
BREAKER_MAX = 300
LOGIN_HEALTHY = 10
LOGIN_PATIENT = 180
_LOGIN_SLOT = threading.Semaphore(1)
_BREAKER = {"open": False, "since": None, "until": 0.0, "fails": 0, "login_secs": None,
            "waited": None, "checking": False, "seen": 0.0}
_BREAKER_LOCK = threading.Lock()


def nas_busy():
    """None while logins work; else {"since", "retry_in", "login_secs", "waited"}. No I/O."""
    with _BREAKER_LOCK:
        if not _BREAKER["open"]:
            return None
        return {"since": _BREAKER["since"], "login_secs": _BREAKER["login_secs"],
                "waited": _BREAKER["waited"],
                "retry_in": max(0, int(_BREAKER["until"] - time.time()))}


def busy_text(b=None):
    """The plain-words state of an open breaker."""
    b = b or nas_busy()
    if not b:
        return ""
    took, waited = b.get("login_secs"), b.get("waited")
    took = ("a login took %d s" % int(took) if took else
            "a login did not finish in %d s" % int(waited) if waited else
            "a login did not finish in time")
    left = int(b.get("retry_in") or 0)
    nxt = ("next check in %d min" % (left // 60) if left >= 90 else
           "next check in %d s" % left if left else "checking now")
    return "NAS overloaded — %s (normally under 1 s); logging in one at a time, %s" % (took, nxt)


def _note(text):
    print("[transfer] %s" % text, flush=True)


def _trip(login_secs=None, waited=None):
    with _BREAKER_LOCK:
        opened = not _BREAKER["open"]
        if opened:
            _BREAKER.update(open=True, since=time.time(), fails=0, login_secs=None, waited=None,
                            until=time.time() + BREAKER_BASE)
        if login_secs is not None:
            _BREAKER["login_secs"] = login_secs
        if waited is not None and _BREAKER["login_secs"] is None:
            _BREAKER["waited"] = waited
        start = not _BREAKER["checking"] and not _under_test()
        if start:
            _BREAKER["checking"] = True
    if opened:
        _note(busy_text())
    if start:
        threading.Thread(target=_recover, daemon=True, name="nas-login-recovery").start()


def _observe(secs):
    with _BREAKER_LOCK:
        if not _BREAKER["open"]:
            return
        _BREAKER["seen"] = time.time()
        if secs > LOGIN_HEALTHY:
            _BREAKER["login_secs"] = secs
            return
        since = _BREAKER["since"]
        _BREAKER.update(open=False, since=None, until=0.0, fails=0, login_secs=None, waited=None)
    _note("NAS logins are healthy again (%.1f s) after %d min" % (
        secs, int((time.time() - since) / 60) if since else 0))


def _recover_once():
    other = None
    if not _LOGIN_SLOT.acquire(timeout=LOGIN_PATIENT):
        secs = None
    else:
        t0 = time.monotonic()
        try:
            ftp = _open(LOGIN_PATIENT, False, login_wait=LOGIN_PATIENT, observe=False)
            secs = time.monotonic() - t0
            _close(ftp)
        except NasBusy:
            secs = None
        except Exception as e:  # noqa: BLE001
            secs, other = None, e
        finally:
            _LOGIN_SLOT.release()
    with _BREAKER_LOCK:
        healthy = secs is not None and secs <= LOGIN_HEALTHY
        if healthy or other is not None:
            _BREAKER.update(open=False, since=None, until=0.0, fails=0, login_secs=None,
                            waited=None)
            closed = True
        else:
            closed = False
            _BREAKER["fails"] += 1
            if secs is not None:
                _BREAKER["login_secs"] = secs
            _BREAKER["until"] = time.time() + min(BREAKER_BASE * 2 ** _BREAKER["fails"],
                                                  BREAKER_MAX)
    if closed:
        _note("NAS logins healthy again" if healthy
              else "NAS login check: %s — no longer treated as an overload" % describe(other))
    return closed


def _recover():
    try:
        while True:
            with _BREAKER_LOCK:
                if not _BREAKER["open"]:
                    return
                wait = _BREAKER["until"] - time.time()
                if wait <= 0 and time.time() - _BREAKER["seen"] < BREAKER_BASE:
                    _BREAKER["until"] = time.time() + BREAKER_BASE
                    wait = BREAKER_BASE
            if wait > 0:
                time.sleep(min(wait, 30))
                continue
            if _recover_once():
                return
    finally:
        with _BREAKER_LOCK:
            _BREAKER["checking"] = False
            rearm = _BREAKER["open"]
        if rearm:
            _ensure_recovery()


def _ensure_recovery():
    """True while the breaker is open — and then a recovery check is running. Never OPENS it."""
    with _BREAKER_LOCK:
        if not _BREAKER["open"]:
            return False
        start = not _BREAKER["checking"] and not _under_test()
        if start:
            _BREAKER["checking"] = True
    if start:
        threading.Thread(target=_recover, daemon=True, name="nas-login-recovery").start()
    return True


def _route_died(e, src):
    """A login timeout that is the PATH failing, not the NAS stalling: an errno (the kernel gave up)
    or a bound local address no longer on an active interface (a cable pulled after the banner)."""
    if getattr(e, "errno", None):
        return True
    if not src:
        return False
    try:
        import naslink
        return not naslink.local_address_active(src)
    except Exception:  # noqa: BLE001
        return False


def connect(timeout=15, lan_only=False, abort=None):
    """Open an FTP connection, trying each route in order (_route_order: the proven LAN address bound
    to the chosen link first). `lan_only`: only that bound route — Ethernet only, which waits for the
    cable rather than fall back. While the breaker is open, logins go one at a time with
    LOGIN_PATIENT each, and a quick probe (timeout under LOGIN_TRIP_MIN) fails at once with NasBusy.

    `abort` is heard while waiting for the login slot (review 2026-10-07: a 180 s wait nothing could
    interrupt, on top of the patient login itself)."""
    if not _ensure_recovery():
        return _open(timeout, lan_only)
    if timeout < LOGIN_TRIP_MIN:
        raise NasBusy(busy_text())
    deadline = time.monotonic() + LOGIN_PATIENT
    while not _LOGIN_SLOT.acquire(timeout=LIMIT_POLL_SECONDS):
        if abort is not None and abort.is_set():
            raise Stopped("stopped")
        if time.monotonic() > deadline:
            raise NasBusy(busy_text())
    try:
        return _open(timeout, lan_only, login_wait=max(timeout, LOGIN_PATIENT))
    finally:
        _LOGIN_SLOT.release()


def _open(timeout, lan_only, login_wait=None, observe=True):
    s = ftp_settings()
    hosts = nas_hosts()
    if not hosts:
        raise ftplib.error_perm(
            "no NAS FTP host configured — copy config.example.json to ~/.expurgate/config.json "
            "(chmod 600) and set ftp_hosts, ftp_user, ftp_pass (ftp_port if not 21), or export "
            "EXPURGATE_NAS_FTP_HOST / _USER / _PASS / _PORT")
    order = _route_order(hosts)
    if not order:
        raise WrongDevice(
            "another device answers at the NAS's address on this network (%s), so nothing was "
            "sent there; the NAS has no other configured address to try" % ", ".join(hosts))
    if lan_only:
        order = [r for r in order if r[1]]
        if not order:
            raise NoLanRoute("no route to the NAS on the chosen link")
    errors = []
    for host, src in order:
        try:
            ftp = _WireFTP()
            # latin-1 decodes ANY byte 0-255 and round-trips it exactly, so a filename carrying a
            # stray non-UTF-8 byte cannot crash a listing, and RETR/STOR still send the original
            # bytes back. The default utf-8 raises on 0xa1.
            ftp.encoding = "latin-1"
            # A bound source address pins the control AND data connections to the chosen link:
            # ftplib passes source_address to the passive data socket too, and connects it to the
            # control connection's host rather than the PASV reply's (verified on 3.9.6 and 3.13).
            if src:
                ftp.connect(host, s["port"], timeout=timeout, source_address=(src, 0))
            else:
                ftp.connect(host, s["port"], timeout=timeout)
            t0 = time.monotonic()
            try:
                if login_wait and getattr(ftp, "sock", None) is not None:
                    ftp.sock.settimeout(login_wait)
                ftp.login(s["user"], s["passwd"])
                if login_wait and getattr(ftp, "sock", None) is not None:
                    ftp.sock.settimeout(timeout)
            except socket.timeout as e:
                # The banner came back, so this route reaches the NAS: the stall is its own password
                # check, and every other route leads to the same box — don't walk them.
                _close(ftp, hard=True)
                if (login_wait or timeout >= LOGIN_TRIP_MIN) and not _route_died(e, src):
                    _trip(waited=time.monotonic() - t0)
                    raise NasBusy(busy_text())
                raise
            if observe:
                _observe(time.monotonic() - t0)
            # The login SUCCEEDED, so whoever answers at this address is the NAS: remember its
            # hardware address, the proof that binds the next connection to the cable. After a
            # BOUND login too (2026-12-27): a NAS whose network card was changed is reached by
            # its name or its Tailscale ping, and the record must follow it there, or the stale
            # one would have its plain address refused for good (naslink.literal_refuted).
            try:
                import naslink
                naslink.learn(host)
            except Exception:  # noqa: BLE001
                pass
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
            ftp.expurgate_route = ("lan" if src else
                                   "tailscale" if _is_tailscale(host) else "configured")
            return ftp
        except NasBusy:
            raise
        except ftplib.all_errors as e:
            errors.append((host, e))
    # EVERY HOST'S REASON, not the last one's. Live-caught 2026-10-06: the LAN address timed out
    # logging in while the NAS was loaded, the Tailscale one too, and what surfaced was the DNS
    # failure of the `.local` fallback — "NAS unreachable (gaierror)" — which pointed at the wrong
    # thing entirely. One host keeps its own exception, type and all.
    if len(errors) == 1:
        raise errors[0][1]
    # One that said no (a wrong password) has answered, whatever became of the other addresses.
    said_no = any(isinstance(e, ftplib.error_perm) for _h, e in errors)
    raise (ftplib.error_perm if said_no else ftplib.error_temp)(
        "; ".join("%s: %s" % (h, describe(e)) for h, e in errors) or "no FTP host reachable")


def _reach(timeout, lan_only=False, abort=None):
    """connect() for a transfer: NasAway when nobody answered, which is waited for and never counted
    (2026-12-29). A NAS restarted at night cost a film its three tries in a minute and a half, and
    the pipeline switched itself off. What the NAS itself answers (a refused password) is raised as it is,
    and so is NoLanRoute."""
    try:
        return connect(timeout=timeout, lan_only=lan_only, abort=abort)
    except (NasBusy, NoLanRoute):
        raise
    except (OSError, EOFError, ftplib.error_temp) as e:
        try:
            import naslink
            naslink.forget()                # it may come back at another address
        except Exception:  # noqa: BLE001
            pass
        raise NasAway(describe(e))


def _is_tailscale(host):
    try:
        import naslink
        return naslink.is_tailscale(host)
    except Exception:  # noqa: BLE001
        return False


def _close(ftp, hard=False):
    if ftp is None:
        return
    try:
        if hard:
            ftp.close()
        else:
            ftp.quit()
    except Exception:  # noqa: BLE001
        try:
            ftp.close()
        except Exception:  # noqa: BLE001
            pass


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


def _size_strict(ftp, path):
    """Size in bytes, None ONLY when the file is not there (550). Any other failure raises, so a
    connection blip is a dropped leg rather than "nothing staged yet" — which would resend a 40 GB
    upload from byte 0."""
    ftp.voidcmd("TYPE I")
    try:
        return ftp.size(path)
    except ftplib.error_perm:
        return None


def _volume_up(ftp, path):
    """NasAway when the volume `path` is on is not there. A NAS that has started again lets people in before its
    disks are up, and then says "no such file" of every film, which counted as the film's own failure
    (2026-12-29). Asked only where something was missing: the first two folders of the path (a volume's
    Movies) are there and hold something on a NAS that is up."""
    top = "/" + "/".join(path.strip("/").split("/")[:-1][:2])
    if not ftp_listdir(ftp, top):
        raise NasAway("%s is missing or empty" % top, DISKS)


def _film_size(ftp, path):
    """_size_strict of a file that is expected to be there."""
    n = _size_strict(ftp, path)
    if n is None:
        _volume_up(ftp, path)
    return n


# THE NAS READS A LISTING'S PATH AS A PATTERN (measured 2026-12-30): a folder with one of these in its name was
# listed as itself, one entry, and a show called "What?" had no episodes. Stepping into it takes the name as it is.
_PATTERN = re.compile(r"[][*?{}]")


def _within(ftp, path, listing):
    ftp.cwd(path)
    try:
        return list(listing())
    finally:
        ftp.cwd("/")


def mlsd(ftp, path):
    """[(name, facts)]: ftp.mlsd of a folder, whatever its name. List a folder with this and nlst, never ftp's own."""
    return _within(ftp, path, ftp.mlsd) if _PATTERN.search(path) else list(ftp.mlsd(path))


def nlst(ftp, path):
    """ftp.nlst of a folder, whatever its name."""
    return _within(ftp, path, ftp.nlst) if _PATTERN.search(path) else ftp.nlst(path)


def ftp_listdir(ftp, path):
    """Entry basenames in one FTP dir (MLSD preferred, NLST fallback)."""
    try:
        return [n for n, _f in mlsd(ftp, path) if n not in (".", "..")]
    except ftplib.all_errors:
        try:
            return [p.rsplit("/", 1)[-1] for p in nlst(ftp, path)]
        except ftplib.all_errors:
            return []


def ftp_listdir_sized(ftp, path):
    """[(basename, bytes)] — MLSD already carries the size fact, so a listing that had to happen
    anyway also answers "how big is it" with no extra round trip."""
    try:
        out = []
        for name, facts in mlsd(ftp, path):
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

    Falls back to a plain NLST with is_dir unknown-as-False, because a server without MLSD should still
    list. A folder neither can read RAISES: every caller tells "could not be read" from "empty", and until
    2026-12-29 it was handed an empty one (a volume that timed out had no films on it)."""
    try:
        out = []
        for name, facts in mlsd(ftp, path):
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
        return [(p.rsplit("/", 1)[-1], 0, False) for p in nlst(ftp, path)]


SIDECAR_MAX_BYTES = 5000000      # a subtitle file is kilobytes; anything this big is not one


def fetch_sidecars(remote_path, dest_dir, match, abort=None, on_wait=None):
    """([(name, role)], reason), or (None, reason) when nobody could look. Subtitle files sitting beside
    the film on the NAS (Plex naming: Film.en.srt, Film.eng.sdh.srt), fetched into `dest_dir` over ONE
    connection. `match(film_name, names) -> [(name, role)]` is subtitles.match_sidecars. An empty list
    means there are none, and only that: a look that failed used to say the same, and the film was
    scanned without its subtitles for good (2026-12-29). Names are matched as displayed and fetched by
    their wire form (see to_wire)."""
    folder, film = remote_path.rsplit("/", 1)

    def look(ftp):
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
        return got
    try:
        got = _short(look, abort, on_wait=on_wait)
    except Stopped:
        return None, "stopped"
    except ftplib.all_errors as e:
        return None, describe(e)
    return got, "%d sidecar subtitle file(s)" % len(got)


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


# ---- resumable legs (Visionary's nas_ftp.py, 2026-10-01 onward) ------------------------------
#
# A transfer is a sequence of resumable LEGS, one connection each. A leg that dies keeps its bytes and
# the next resumes from exactly there (REST), so a dropped connection costs a pause, not the film. A
# leg reads and writes 8 MiB at a time (ftplib's own retrbinary/storbinary move 8 KiB), never reads
# past the size it was asked for, re-reads its cap and the abort flag every LIMIT_POLL_SECONDS, and
# ENDS when the NAS network setting's link changes under it — the next leg takes the new route.
CHUNK = 8 * 1024 * 1024
MAX_FAILURES = 12                       # dropped legs a transfer survives before it fails
FAIL_PAUSE_SECS = 10
SAMPLES = 8                             # ranges read back to verify a finished transfer
SAMPLE_SPAN = 1024 * 1024
NOLINK_POLL_SECS = 30                   # Ethernet only with no cable / an overloaded NAS: look again
STAGE_DIR = "_expurgate-tmp"            # at the share root: same filesystem, outside every library
STAGE_EXT = ".part"                     # not a video extension, so nothing ever lists it as a film


class Stopped(Exception):
    """The run was stopped (abort set)."""


class NoLink(Exception):
    """The NAS network setting is Ethernet only and no wired link reaches the NAS."""


class _Relink(Exception):
    """The chosen link changed under a running leg: end it; the next resumes on the new route."""


class Mismatch(RuntimeError):
    """A copy's bytes differ from the original's: it is bad, not merely unreadable right now."""


def sample_ranges(size, n=SAMPLES, span=SAMPLE_SPAN):
    """PURE. [(offset, length)] read back to verify a transfer: the head, the tail and evenly spaced
    ranges between — sorted, never overlapping, never past the end. A size match alone is what let a
    corrupt copy through in Visionary before its lane checked bytes."""
    size = int(size or 0)
    if size <= 0:
        return []
    if n <= 1 or size <= n * span:
        return [(o, min(span, size - o)) for o in range(0, size, span)]
    last = size - span
    return [(int(round(i * last / float(n - 1))), span) for i in range(n)]


def stage_path_for(final):
    """PURE. Where an upload is staged before its one rename into place: the share root's
    STAGE_DIR, keyed by the final path, so the rename never crosses a filesystem and a half-sent
    film never sits in a library folder under a name Plex would scan."""
    parts = [p for p in str(final).split("/") if p]
    key = hashlib.sha1(final.encode("utf-8", "surrogateescape")).hexdigest()[:12]
    return "/%s/%s/%s%s" % (parts[0] if parts else "", STAGE_DIR, key, STAGE_EXT)


# ONE NAS TRANSFER AT A TIME. In this process (a Pass 2 upload and the next film's download must not
# race each other for the NAS's disks) AND across processes on this Mac through a lock file — the
# harvest script imports this module, and Visionary is offered the same file (see LOCK_FILE). Live
# 2026-10-07: Expurgate's 47 GB download ran at 36 MB/s while Visionary uploaded an 82 GB Titanic to
# the same NAS, which spent 18 of those 22 minutes in overload. A lock nobody else takes costs nothing.
_GATE = threading.Lock()
LOCK_FILE = os.path.expanduser("~/Library/Caches/nas-transfer.lock")


class _Slot(object):
    """`with _Slot(abort, on_wait):` — the transfer gate, waited for without ignoring `abort`."""

    def __init__(self, abort=None, on_wait=None):
        self.abort, self.on_wait, self.fh = abort, on_wait, None

    def __enter__(self):
        told = False
        while not _GATE.acquire(timeout=LIMIT_POLL_SECONDS):
            if self.abort is not None and self.abort.is_set():
                raise Stopped("stopped")
            if self.on_wait and not told:
                self.on_wait("waiting for another NAS transfer on this machine to finish")
                told = True
        if _under_test():
            return self
        try:
            import fcntl
            os.makedirs(os.path.dirname(LOCK_FILE), exist_ok=True)
            self.fh = open(LOCK_FILE, "a")
            while True:
                try:
                    fcntl.flock(self.fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError:
                    if self.abort is not None and self.abort.is_set():
                        self._release()
                        raise Stopped("stopped")
                    if self.on_wait and not told:
                        self.on_wait("waiting for another app's NAS transfer to finish")
                        told = True
                    time.sleep(LIMIT_POLL_SECONDS)
        except Stopped:
            raise
        except Exception:  # noqa: BLE001 — a lock file we cannot open must not stop a transfer
            self.fh = None
        return self

    def _release(self):
        if self.fh is not None:
            try:
                self.fh.close()            # closing drops the flock
            except OSError:
                pass
            self.fh = None
        try:
            _GATE.release()
        except RuntimeError:
            pass

    def __exit__(self, *exc):
        self._release()
        return False


def _link():
    """The link transfers take right now (naslink), local commands only, cached, never a ping."""
    try:
        import naslink
        return naslink.current(nas_hosts())
    except Exception:  # noqa: BLE001
        return {"iface": None, "bound": False}


def link_now():
    """For the state poll and the running step: the most recent transfer's link, no detection."""
    try:
        import naslink
        return naslink.last()
    except Exception:  # noqa: BLE001
        return None


def _lan_offered():
    try:
        return any(src for _h, src in _route_order(nas_hosts(), wait=False))
    except Exception:  # noqa: BLE001
        return False


def _connect_leg(timeout=TRANSFER_TIMEOUT, abort=None):
    """A connection for one leg over the setting's route. Ethernet only + no wired route -> NoLink."""
    import naslink
    ln = _link()
    if ln.get("unavailable"):
        raise NoLink("Ethernet only, and no wired link reaches the NAS")
    lan_only = naslink.priority_setting() == "ethernet_only"
    try:
        ftp = _reach(timeout, lan_only, abort)
    except NoLanRoute:
        raise NoLink("Ethernet only needs the NAS's network name (or its Tailscale address) among "
                     "ftp_hosts, and a cable on its network")
    # WHAT THE CONNECTION ACTUALLY TOOK (review 2026-10-07): when the bound LAN connect failed and a
    # configured host answered instead, the step must not go on saying "Ethernet · 2.5 GbE".
    via = getattr(ftp, "expurgate_route", None)
    shown = ln if via == "lan" else dict(ln, bound=False, wired=False, speed="", name=None,
                                         kind="Tailscale" if via == "tailscale" else "configured host")
    naslink.remember(dict(shown, via=via))
    return ftp


def _relinker(ftp):
    """When a running leg must end so the next takes a better route: the link changed (the setting,
    a cable), or the leg went over Tailscale because the LAN was not offered then and it is now. A
    leg that fell back WHILE the LAN was offered stays put — the LAN failed it (Visionary 2026-10-01)."""
    import naslink
    key = naslink.link_key(_link())
    away = getattr(ftp, "expurgate_route", None) == "tailscale" and not _lan_offered()
    return lambda: naslink.link_key(_link()) != key or (away and _lan_offered())


def _pause(abort, secs):
    if abort is not None:
        if abort.wait(secs):
            raise Stopped("stopped")
    else:
        time.sleep(secs)


def _check(abort):
    if abort is not None and abort.is_set():
        raise Stopped("stopped")


def _leg(read, write, moved0, total, abort, pacer, on_progress, relink=None):
    """Pump one leg. Returns bytes moved; raises Stopped on abort and _Relink when the link changed.
    `read(n)` may return None for "nothing yet" (a stalled socket), so a stall never hides an abort —
    and the stall is REPORTED, so the step's speed falls to zero instead of freezing at its last
    reading (review 2026-10-07)."""
    moved, polled = 0, 0.0
    while True:
        now = time.monotonic()
        if now - polled >= LIMIT_POLL_SECONDS:
            polled = now
            _check(abort)
            if relink is not None and relink():
                raise _Relink("the chosen link changed")
        buf = read(CHUNK)
        if buf is None:
            if on_progress:
                on_progress(moved0 + moved, total)
            continue
        if not buf:
            return moved
        write(buf)
        moved += len(buf)
        if on_progress:
            on_progress(moved0 + moved, total)
        pacer.after(len(buf))


def _legs(run_leg, have_fn, size, abort, on_wait=None):
    """Drive legs until have_fn() reaches `size`. Returns the last dropped leg's error or None.

    A dropped leg, and a leg that ended having moved nothing, each cost FAIL_PAUSE_SECS and count
    toward MAX_FAILURES; a relink starts the next leg at once and is free; Stopped ends the transfer.
    An overloaded NAS, or one that is away, is WAITED out here (and said so) instead of counted: twelve instant failures
    would spend the film's attempts in two minutes and charge the NAS's trouble to the film
    (Visionary 2026-10-02). NoLink is raised to the caller, which waits for the cable OUTSIDE the
    transfer gate — holding it would block every other app's transfer while this one moves nothing."""
    failures, prev, last_error = 0, None, None
    while failures < MAX_FAILURES:
        try:
            have = have_fn()
            if have == size:
                return None
            if prev is not None and have <= prev:
                failures += 1
                last_error = last_error or "a leg ended having moved nothing"
                _pause(abort, FAIL_PAUSE_SECS)
                if failures >= MAX_FAILURES:
                    break
            prev = None
            run_leg(have)
            prev = have
        except (Stopped, NoLink):
            raise
        except _Relink:
            prev = None
            continue
        except (NasBusy, NasAway) as e:
            if on_wait:
                on_wait(str(e) or busy_text())
            _pause(abort, NOLINK_POLL_SECS)
        except Exception as e:  # noqa: BLE001 — a dropped leg: the bytes stay, the next resumes
            last_error = describe(e)
            failures += 1
            try:
                import naslink
                naslink.forget()
            except Exception:  # noqa: BLE001
                pass
            _pause(abort, FAIL_PAUSE_SECS)
    return last_error or "ran out of attempts"


def _connect_waiting(timeout, abort=None, on_wait=None):
    """connect(), with an overloaded NAS, or one that is away, WAITED out rather than failed (review
    2026-10-07: every short exchange around the legs — the size probe, the head check, the verify reads,
    the rename — used to fail the whole transfer on the first NasBusy, and a finished render with it).
    Both are only ever raised before anything is sent, so waiting here is safe even for the rename."""
    told = False
    while True:
        _check(abort)
        try:
            return _reach(timeout, abort=abort)
        except (NasBusy, NasAway) as e:
            if on_wait and not told:
                on_wait(str(e) or busy_text())
                told = True
            _pause(abort, NOLINK_POLL_SECS)


def size(remote_path, abort=None, on_wait=None):
    """The NAS file's size in bytes, or None when it cannot be learned (not there, stopped). One short
    exchange, waiting for the NAS like every other. For asking how much room a film needs before its
    first byte (diskroom.py): None there means "do not refuse", never zero."""
    try:
        return _short(lambda ftp: _film_size(ftp, remote_path), abort, on_wait=on_wait)
    except Exception:  # noqa: BLE001 — every failure is the same answer here: unknown
        return None


def picture(remote_path, nbytes, abort=None, on_wait=None):
    """How many of the NAS file's `nbytes` are its picture (mkvhead), or None. Like `size`: None means "not known"."""
    return mkvhead.picture_bytes(lambda off, n: _read_range(remote_path, off, n, abort, on_wait), nbytes or 0)


def unusable(remote_path, folder, abort=None, on_wait=None):
    """Why no edition can be made of this NAS file, from its first megabytes (filehead), or None: it can, or nobody can tell."""
    n = size(remote_path, abort, on_wait)
    return filehead.why_not(lambda off, length: _read_range(remote_path, off, length, abort, on_wait), n, remote_path, folder) if n else None


def _retrying(fn, abort=None, waits=(5, 20)):
    """fn() on a fresh connection, tried again after a connection blip — never on a 5xx (the
    answer) or Stopped. (An overloaded NAS, or one that is away, never reaches here:
    _connect_waiting waits it out.)"""
    for i in range(len(waits) + 1):
        try:
            return fn()
        except (OSError, EOFError, ftplib.error_temp, ftplib.error_reply, ftplib.error_proto):
            if i >= len(waits):
                raise
            _pause(abort, waits[i])


def _short(fn, abort=None, retry=True, on_wait=None):
    """One short exchange on its own connection, closed after. A NAS whose disks are not up is waited for like
    one that does not answer."""
    def once():
        told = False
        while True:
            ftp = _connect_waiting(60, abort, on_wait)
            try:
                return fn(ftp)
            except NasAway as e:
                if on_wait and not told:
                    on_wait(str(e))
                    told = True
            finally:
                _close(ftp)
            _pause(abort, NOLINK_POLL_SECS)
    return _retrying(once, abort) if retry else once()


def _read_range(remote_path, offset, length, abort=None, on_wait=None):
    """`length` bytes of a NAS file from `offset`, on a fresh connection — stopping a RETR early
    wedges the control connection, so it is closed hard after (Visionary's proven read-back)."""
    def once():
        ftp = _connect_waiting(120, abort, on_wait)
        hard = True
        try:
            ftp.voidcmd("TYPE I")
            conn = ftp.transfercmd("RETR " + remote_path, rest=int(offset))
            buf = bytearray()
            try:
                while len(buf) < length:
                    b = conn.recv(min(CHUNK, length - len(buf)))
                    if not b:
                        break
                    buf.extend(b)
            finally:
                conn.close()
            if len(buf) < length:
                ftp.voidresp()
                hard = False
            return bytes(buf[:length])
        finally:
            _close(ftp, hard=hard)
    return _retrying(once, abort)


HEAD_CHECK = 1024 * 1024


def _same_head(local, remote_path, have, abort=None, on_wait=None):
    """Do the first bytes of a partial copy equal the other side's? Checked before RESUMING, because
    REST appends blindly: a partial left by a different file under the same name (a re-rendered
    edition, a replaced source) would grow into a copy that only the final verify could refuse — an
    attempt spent. One short read settles it first."""
    n = min(HEAD_CHECK, int(have))
    with open(local, "rb") as fh:
        mine = fh.read(n)
    return _read_range(remote_path, 0, n, abort, on_wait) == mine


def verify_copy(local, remote_path, abort=None, on_wait=None):
    """Raise Mismatch unless sampled ranges of the NAS file equal the local file's, byte for byte.
    A connection that fails while reading raises its own error: the copy may be fine. Deactivate is
    heard between the samples, each of which is a fresh login."""
    size = os.path.getsize(local)
    with open(local, "rb") as fh:
        for off, ln in sample_ranges(size):
            _check(abort)
            fh.seek(off)
            if fh.read(ln) != _read_range(remote_path, off, ln, abort, on_wait):
                raise Mismatch("the NAS copy differs from the one here at byte %d" % off)


def _gated(ready, abort, on_wait, body):
    """Run body() holding the transfer gate, with two waits kept OUTSIDE it.

    `ready(block)` is the Plex stream gate, asked again once the gate is held (review 2026-10-07: a
    long wait for the gate made the caller's earlier "no stream" stale, and the transfer then began
    during a stream). ready(False) must answer now; ready(True) may block until it is clear and
    returns False when aborted. A NoLink from body() — Ethernet only, no cable — also gives the gate
    back while waiting. Returns body()'s value; raises Stopped when aborted."""
    while True:
        if ready is not None and not ready(True):
            raise Stopped("stopped")
        nolink = None
        with _Slot(abort, on_wait):
            if ready is not None and not ready(False):
                continue
            try:
                return body()
            except NoLink as e:
                nolink = e
        if on_wait:
            on_wait(str(nolink))
        while True:
            _pause(abort, NOLINK_POLL_SECS)
            if not _link().get("unavailable"):
                break


# How download() begins its reason when the film was already on this disk, whole, and checked
# against the NAS. The runner asks (already_here) so the film's step can say so instead of
# "done in 0.4 s", which reads as a step that broke (live-caught 2026-12-28 on Pulp Fiction,
# after the pipeline was switched off and on again mid-scan).
ALREADY = "already downloaded"


def already_here(why):
    """PURE. True when download()'s reason says nothing was fetched: the file was here."""
    return str(why or "").startswith(ALREADY)


def download(remote_path, local_dir, timeout=None, on_progress=None, abort=None, limit=None,
             on_wait=None, ready=None, local_name=None):
    """Pull one film from the NAS. Returns (ok, local_path, reason).

    IT CONTINUES WHERE IT STOPPED (user-dictated 2026-10-07): a local file already at the remote
    size is not fetched again; a shorter one is resumed from its last byte, leg after leg.

    VERIFIED BY SIZE AND BY BYTES. A dropped data connection can end a RETR cleanly with a partial
    file, and a size match alone does not prove the bytes — so every finished download (and every
    "already downloaded" one) is checked against SAMPLES ranges read back from the NAS. A copy that
    differs is deleted, never resumed onto. The NAS file's size is read again once the gate is held
    and once more after the legs: a file still being written must fail, not arrive as a verified
    prefix (review 2026-10-07).

    THE LOCAL FILE IS HELD OPEN for the whole transfer, waits included, so the supervisor's
    lsof-guarded sweep can never unlink a download in progress (the harvest shares the folder).

    `limit` is a callable giving the current cap in bytes/s or None (streamgate.StreamLimiter);
    `on_wait(reason)` hears why nothing is moving; `ready` is the stream gate (see _gated).

    `local_name` is what the local copy is called when that is not the NAS file's own name: a
    film Magnet renamed after it was queued keeps its queued name here (renames.py), so a partial
    download, the scan folder and everything else found by that name still belong to it."""
    os.makedirs(local_dir, exist_ok=True)
    local = os.path.join(local_dir, local_name or os.path.basename(remote_path))
    size_of = lambda: _short(lambda ftp: _film_size(ftp, remote_path), abort, on_wait=on_wait)
    try:
        total = size_of()
    except Stopped:
        return False, local, "aborted before the download started"
    except ftplib.all_errors as e:
        return False, local, "FTP connect/login failed: %s" % describe(e)
    have = os.path.getsize(local) if os.path.isfile(local) else 0
    if total is None:
        # NEVER TRUNCATE ON AN UNKNOWN SIZE. The old code reopened the partial "wb" here, so one
        # failed SIZE threw away a 40 GB partial and then rejected the refetch anyway.
        return False, local, "not found on the NAS (SIZE refused) — kept %d bytes" % have
    try:
        if 0 < have < total and not _same_head(local, remote_path, have, abort, on_wait):
            os.remove(local)                # a partial of some OTHER file: never append to it
            have = 0
        if have == total and total:
            try:
                verify_copy(local, remote_path, abort, on_wait)
                if on_progress:
                    on_progress(total, total)
                return True, local, (ALREADY + ": %d bytes (size and %d sampled ranges "
                                     "verified)" % (have, len(sample_ranges(total))))
            except Mismatch:
                os.remove(local)
                have = 0
    except Stopped:
        return False, local, "aborted before the download started (kept %d bytes)" % have
    except ftplib.all_errors as e:
        return False, local, "could not check the local copy against the NAS: %s" % describe(e)
    if have > total:
        os.remove(local)
        have = 0
    offset = have
    pacer = Pacer(limit)
    fh = open(local, "ab")

    def have_fn():
        fh.flush()
        return os.path.getsize(local)

    def run_leg(start):
        ftp = _connect_leg(timeout or TRANSFER_TIMEOUT, abort)
        try:
            relink = _relinker(ftp)
            ftp.voidcmd("TYPE I")
            try:
                conn = ftp.transfercmd("RETR " + remote_path, rest=start or None)
            except ftplib.error_perm:
                _volume_up(ftp, remote_path)
                raise
            # A SHORT SOCKET TIMEOUT, so a stalled read hands control back every poll and a stop is
            # heard within LIMIT_POLL_SECONDS rather than after TRANSFER_TIMEOUT. A recv that times
            # out has consumed nothing, so nothing is lost; TRANSFER_TIMEOUT of silence still fails.
            conn.settimeout(LIMIT_POLL_SECONDS)
            left = [total - start]
            quiet = [time.monotonic()]

            def read(n):
                if left[0] <= 0:
                    return b""
                try:
                    b = conn.recv(min(n, left[0]))
                except socket.timeout:
                    if time.monotonic() - quiet[0] > (timeout or TRANSFER_TIMEOUT):
                        raise
                    return None
                quiet[0] = time.monotonic()
                left[0] -= len(b)
                return b
            try:
                _leg(read, fh.write, start, total, abort, pacer, on_progress, relink)
            finally:
                conn.close()
                fh.flush()
        finally:
            _close(ftp, hard=True)          # a RETR stopped at `total` may not have ended

    def body():
        if size_of() != total:
            raise _Changed()
        err = _legs(run_leg, have_fn, total, abort, on_wait)
        lsz = have_fn()
        if lsz != total:
            return (False, local, "PARTIAL download: remote %d != local %d bytes (%s)"
                    % (total, lsz, err))
        if size_of() != total:
            raise _Changed()
        verify_copy(local, remote_path, abort, on_wait)
        return None

    try:
        failed = _gated(ready, abort, on_wait, body)
        if failed:
            return failed
    except Stopped:
        return False, local, "aborted mid-download (kept %d bytes to continue from)" % have_fn()
    except _Changed:
        return False, local, ("the NAS file changed size during the download — kept %d bytes"
                              % have_fn())
    except Mismatch:
        fh.close()
        os.remove(local)
        return False, local, "the downloaded copy does not match the NAS file — deleted"
    except ftplib.all_errors as e:
        return False, local, "download verify failed: %s" % describe(e)
    finally:
        if not fh.closed:
            fh.close()
    how = " (continued from %d bytes)" % offset if offset else ""
    return True, local, "downloaded %d bytes (size and %d sampled ranges verified)%s" % (
        total, len(sample_ranges(total)), how)


class _Changed(Exception):
    """The NAS file's size moved under a transfer."""


def makedirs(ftp, remote_dir):
    """mkdir -p over FTP: create each component, ignoring 'already exists'."""
    cur = ""
    for part in remote_dir.strip("/").split("/"):
        cur += "/" + part
        try:
            ftp.mkd(cur)
        except ftplib.all_errors:
            pass


def discard_stage(final):
    """Delete an upload's staged copy on the NAS, and the stage folder once it is empty — for a film
    removed, or failed for good, before its upload finished (review 2026-10-07: nothing ever deleted
    an abandoned stage). Best-effort; returns (ok, reason)."""
    stage = stage_path_for(final)

    def go():
        # NOT _short: that waits an overloaded NAS out, and this runs on the supervisor's thread for
        # housekeeping nobody is waiting on. One plain attempt; a NasBusy is simply a "not now".
        ftp = connect(timeout=60)
        try:
            _drop(ftp, stage)
            try:
                ftp.rmd(stage.rsplit("/", 1)[0])
            except ftplib.all_errors:
                pass
        finally:
            _close(ftp)
    try:
        go()
        return True, "discarded %s" % stage
    except ftplib.all_errors as e:
        return False, "could not discard %s: %s" % (stage, describe(e))


def _drop(ftp, path):
    """DELE that is idempotent: a 550 because it is already gone is success (a retried DELE whose
    first reply was lost must not fail the upload — review 2026-10-07)."""
    try:
        ftp.delete(path)
    except ftplib.error_perm:
        if _size_strict(ftp, path) is not None:
            raise


def _sender(conn, abort, timeout, tick):
    """conn.sendall with a short socket timeout, so a stalled NAS cannot deafen Deactivate for the
    connection's 300 s (review 2026-10-07). A send that times out has sent nothing; TRANSFER_TIMEOUT
    with no progress still fails the leg, which resumes from the staged size."""
    conn.settimeout(LIMIT_POLL_SECONDS)

    def write(buf):
        view, off, quiet = memoryview(buf), 0, time.monotonic()
        while off < len(view):
            try:
                n = conn.send(view[off:])
            except socket.timeout:
                _check(abort)
                if tick:
                    tick()
                if time.monotonic() - quiet > timeout:
                    raise
                continue
            off += n
            quiet = time.monotonic()
    return write


def _await_reply(ftp, abort, timeout):
    """Wait for the STOR's final reply without going deaf to Deactivate. The 226 is sent only after
    the data connection closes, so nothing of it can already sit in ftplib's buffer."""
    import select
    deadline = time.monotonic() + timeout
    while True:
        _check(abort)
        r, _w, _x = select.select([ftp.sock], [], [], LIMIT_POLL_SECONDS)
        if r:
            return ftp.voidresp()
        if time.monotonic() > deadline:
            raise socket.timeout("no reply to STOR")


def upload(local_file, remote_dir, timeout=None, on_progress=None, make_dirs=False, limit=None,
           abort=None, on_wait=None, ready=None):
    """Push the filtered edition to the NAS. Returns (ok, remote_path, reason).

    STAGED, RESUMED, VERIFIED, RENAMED (Visionary's lane, 2026-10-01): the bytes go to
    stage_path_for(final) at the share root in resumable legs — a dropped connection resumes from the
    staged size, Deactivate stops it — and only a staged copy that matches by size AND by SAMPLES
    ranges read back is renamed into place, in one RNFR/RNTO on the same filesystem. Until then
    nothing under the film's folder changes, so Plex never sees a half-sent edition.

    smbftpd writes it as uid 1000 / gid 10 (umask 007), which is Plex-readable with no chown.

    THE ONLY THINGS IT DELETES are this upload's own stage and its own `final`, whose name is built
    from the local file's basename — by construction it carries `{edition-Filtered ...}` and can
    never be an original."""
    final = remote_dir.rstrip("/") + "/" + os.path.basename(local_file)
    stage = stage_path_for(final)
    folder = stage.rsplit("/", 1)[0]
    lsz = os.path.getsize(local_file)
    short = lambda fn, retry=True: _short(fn, abort, retry=retry, on_wait=on_wait)
    try:
        rs = short(lambda ftp: remote_size(ftp, final))
    except Stopped:
        return False, final, "aborted before the upload started"
    except ftplib.all_errors as e:
        return False, final, "FTP connect/login failed: %s" % describe(e)
    try:
        if rs == lsz:
            # ALREADY SHIPPED? An upload cut after its rename leaves a complete file at the target;
            # sending it again would re-send gigabytes for nothing. Present at the exact size AND
            # equal by sampled bytes is the same proof a fresh upload has to give.
            try:
                verify_copy(local_file, final, abort, on_wait)
                return True, final, ("already on the NAS at %d bytes (size and sampled ranges "
                                     "verified) — not sent again" % lsz)
            except Mismatch:
                pass                        # a different file under our own name: replace it
        if make_dirs:
            short(lambda ftp: makedirs(ftp, remote_dir))
        staged0 = short(lambda ftp: _size_strict(ftp, stage)) or 0
        if 0 < staged0 <= lsz and not _same_head(local_file, stage, staged0, abort, on_wait):
            # Staged bytes from some OTHER render of this edition: never resume onto them.
            short(lambda ftp: _drop(ftp, stage))
    except Stopped:
        return False, final, "aborted before the upload started"
    except ftplib.all_errors as e:
        return False, final, "could not prepare the upload: %s" % describe(e)
    pacer = Pacer(limit)

    def have_fn():
        def go(ftp):
            have = _size_strict(ftp, stage) or 0
            if have > lsz:
                _drop(ftp, stage)
                have = 0
            return have
        return short(go)

    def run_leg(start):
        ftp = _connect_leg(timeout or TRANSFER_TIMEOUT, abort)
        hard = True
        try:
            relink = _relinker(ftp)
            # Every leg, on its own connection: a STOR into a missing folder is "553 Permission
            # denied", and the stage folder is removed whenever it empties (Visionary 2026-10-03).
            try:
                ftp.mkd(folder)
            except ftplib.error_perm:
                pass
            ftp.voidcmd("TYPE I")
            try:
                conn = ftp.transfercmd("STOR " + stage, rest=start or None)
            except ftplib.error_perm:
                _volume_up(ftp, final)
                raise
            sent = [start]
            tick = (lambda: on_progress(sent[0], lsz)) if on_progress else None

            def progress_(done, total):
                sent[0] = done
                if on_progress:
                    on_progress(done, total)
            try:
                with open(local_file, "rb") as fh:
                    fh.seek(start)
                    _leg(fh.read, _sender(conn, abort, timeout or TRANSFER_TIMEOUT, tick), start,
                         lsz, abort, pacer, progress_, relink)
            finally:
                conn.close()
            _await_reply(ftp, abort, timeout or TRANSFER_TIMEOUT)
            hard = False
        finally:
            _close(ftp, hard=hard)

    def body():
        err = _legs(run_leg, have_fn, lsz, abort, on_wait)
        staged = short(lambda ftp: _size_strict(ftp, stage))
        if staged != lsz:
            return (False, final, "upload incomplete (%s of %d bytes staged): %s"
                    % (staged, lsz, err))
        verify_copy(local_file, stage, abort, on_wait)

        def place(ftp):
            try:
                ftp.rename(stage, final)
            except ftplib.error_perm:
                # RNTO onto a wrong-size leftover of our OWN name was refused: clear it, retry.
                _drop(ftp, final)
                ftp.rename(stage, final)
        short(place, retry=False)           # a lost reply must not send the rename twice
        after = short(lambda ftp: _size_strict(ftp, final))
        if after != lsz:
            return False, final, "after the rename the NAS file has %s of %d bytes" % (after, lsz)
        try:
            short(lambda ftp: ftp.rmd(folder), retry=False)
        except ftplib.all_errors:
            pass                            # another upload's stage is still in it
        return None

    try:
        failed = _gated(ready, abort, on_wait, body)
        if failed:
            return failed
    except Stopped:
        return False, final, "aborted mid-upload (the staged bytes stay, to continue from)"
    except Mismatch:
        try:
            _short(lambda ftp: _drop(ftp, stage))
        except ftplib.all_errors:
            pass
        return False, final, "the uploaded copy does not match the one here — staged copy deleted"
    except ftplib.all_errors as e:
        return False, final, "upload failed: %s" % describe(e)
    return True, final, ("uploaded %d bytes (staged, size and %d sampled ranges verified, renamed "
                         "into place; FTP -> owner %s)" % (lsz, len(sample_ranges(lsz)), MEDIA_OWNER))
