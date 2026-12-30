"""The front of LocalAngel: a web page the engine serves itself, and who may open it.

Decided 2026-12-28: a page in the browser instead of a Mac app, made for a phone first. The page is
engine/web/ (plain files, nothing built, nothing fetched from anybody but VidAngel's pictures), the
engine hands it out beside its API, and `tailscale serve` on the engine's machine carries it to its
owner's computers and phones over https.

WHO GETS IN. The relay changes what "this machine" means: every request it carries reaches the
engine FROM 127.0.0.1, which the engine trusts outright. Left at that, the relay would have
opened the engine to every device on the tailnet, a shared or tagged one included, and to any web
page such a device had open. So:
  - a relayed request is known by the headers a proxy adds, and is never "this machine";
  - it comes in only as the person who owns the engine's machine on Tailscale. Tailscale writes
    that login on the request itself and throws away one a caller wrote;
  - and only from a device a person sits at (2026-12-29). A server that is signed in as the owner has the
    owner's login too, so Tailscale is asked what the machine is. The machine told Tailscale that itself:
    this keeps a program on a server away from the films, not somebody who has taken the server over;
  - a request another site's page made is refused, whoever's browser it came from.
A caller straight to the port still needs the token, as before (dashboard/server.authorized).
"""

import gzip
import hashlib
import html
import ipaddress
import json
import os
import re
import shutil
import subprocess
import time
from urllib.parse import urlsplit

WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
LOOPBACK = ("127.0.0.1", "::1", "localhost")

# What a proxy adds. Any one of them and the request did not begin on this machine. A program
# here that sends one only makes its own way in harder.
RELAY_HEADERS = ("Tailscale-User-Login", "X-Forwarded-For", "X-Forwarded-Host", "X-Forwarded-Proto",
                 "Forwarded")

TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".js": "text/javascript; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png",
         ".webmanifest": "application/manifest+json"}

# The page runs its own files and nothing else. Pictures come from VidAngel's own addresses, and it
# is not told whose page asked for them: this machine's name on the tailnet is in the address.
PAGE_HEADERS = (
    ("Content-Security-Policy",
     "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' https://*.vidangel.com data:; "
     "connect-src 'self'; manifest-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"),
    ("Referrer-Policy", "no-referrer"),
    ("X-Content-Type-Options", "nosniff"),
    ("Cross-Origin-Opener-Policy", "same-origin"),
)

# NOTHING ONE CAN READ NAMES WHERE THE FILTERS COME FROM (decided 2026-12-29), and no link goes there. The sentences
# themselves do without; this is for what was kept before: a film's reasons and steps stand in its map for good.
_SAID = [(re.compile(a), b) for a, b in (
    (r"VidAngel has no filters\b", "there are no filters"), (r"VidAngel's version\b", "the version the filters were made for"),
    (r"VidAngel's copy\b", "the copy the filters were made for"), (r"VidAngel's filters\b", "the filters"), (r"VidAngel's list\b", "the filter list"),
    (r"VidAngel version check\b", "Version check"), (r"\blooking this title up on VidAngel\b", "looking this title up"), (r"\bon VidAngel\b", "in the filter list"),
    (r"\b(no|this|that|the) VidAngel\b", r"\1 filter"), (r"(?i)vidangel's\b", "the filter list's"), (r"(?i)vidangel\b", "the filter list"))]
_NOT_TEXT = ("remote_path", "path", "source_name", "slug")
# NOR DOES ANYTHING NAME WHERE THE NAS IS (2026-12-30): what a connection said when it failed starts with the address.
_ADDRESS = re.compile(r"(?<![\w.])(?:(?!127\.)\d{1,3}(?:\.\d{1,3}){3}|[A-Za-z][\w-]*(?:\.[\w-]+)*\.(?:local|ts\.net))(?::\d+)?(?![\w]|\.\w)")


def plainly(x):
    """PURE. An answer of the engine's with that name, and the NAS's addresses, out of every sentence in it. A picture's
    address, paths and the names of fields stay: they are not read."""
    if isinstance(x, dict):
        return {k: v if k in _NOT_TEXT else plainly(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [plainly(v) for v in x]
    if isinstance(x, str) and not x.startswith("/"):
        x = _ADDRESS.sub("the NAS", x)
    if not isinstance(x, str) or "vidangel" not in x.lower() or x == "vidangel" or x.startswith(("/", "https://")):
        return x
    for name, plain in _SAID:
        x = name.sub(plain, x)
    return re.sub(r"(^|[.!?] )(the|there) ", lambda m: m.group(1) + m.group(2).capitalize() + " ", x)


REFUSED = """<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>LocalAngel</title><body style="background:#0a0a0a;color:#f5f5f5;font:16px system-ui;padding:32px">
<p>%s</p>
"""
NOT_HERE = "LocalAngel opens at its Tailscale address, on a device signed in to its owner's Tailscale."


def refused_page(why=NOT_HERE):
    """PURE. The whole page somebody gets who is not let in, with the one sentence that says why."""
    return (REFUSED % html.escape(why, quote=False)).encode()


def relayed(headers):
    """PURE. Did a proxy carry this request here?"""
    return any(headers.get(h) for h in RELAY_HEADERS)


def host_name(value):
    """PURE. The name in a Host header, without its port."""
    return (urlsplit("//" + (value or "").strip()).hostname or "").lower()


def same_site(headers):
    """PURE. False for a request that a page of ANOTHER site made. A browser says where a request
    came from and a page cannot change that; a program says nothing and is judged by the rest."""
    if (headers.get("Sec-Fetch-Site") or "none") not in ("same-origin", "none"):
        return False
    origin = headers.get("Origin")
    if not origin:
        return True
    came = urlsplit(origin.strip().lower())
    if relayed(headers) and came.scheme != "https":
        return False            # the relay serves https alone: the same name without it is not us
    here = {(headers.get(h) or "").strip().lower() for h in ("Host", "X-Forwarded-Host")} - {""}
    return came.netloc in here


def as_owner(client_ip, headers, me):
    """PURE. A request Tailscale carried here for the person this machine belongs to. `me`: owner().
    The login counts only from the relay itself, which is on this machine: a caller straight to
    the port writes what it likes. And only under this machine's own Tailscale name, which no
    page elsewhere can point here."""
    who = (headers.get("Tailscale-User-Login") or "").strip().lower()
    if not (me and me.get("login") and me.get("name")) or client_ip not in LOOPBACK:
        return False
    return who == me["login"].lower() and host_name(headers.get("Host")) == me["name"].lower()


def here(client_ip, headers):
    """PURE. A request that began on this machine: from its own address, carried by nobody, and
    asked for by its own name. (A page anywhere can point its own name at 127.0.0.1.)"""
    host = headers.get("Host")
    return client_ip in LOOPBACK and not relayed(headers) and (not host or host_name(host) in LOOPBACK)


def who_is(status):
    """PURE. {"login", "name"}: whose this machine is and what it is called on the tailnet, from
    `tailscale status --json`, or None. A tagged machine belongs to nobody, so nobody is let in
    as its owner."""
    me = status.get("Self") or {}
    user = (status.get("User") or {}).get(str(me.get("UserID"))) or {}
    login, name = user.get("LoginName"), (me.get("DNSName") or "").rstrip(".")
    return None if me.get("Tags") or not (login and name) else {"login": login, "name": name}


_OWNER = {"at": 0.0, "me": None}
_OWNER_S, _RETRY_S = 600, 15


def owner(run=subprocess.run, now=time.time):
    """who_is, asked of Tailscale and kept ten minutes. None when it cannot be said, and then nobody
    comes in this way. Never written to a file or a log."""
    age = now() - _OWNER["at"]
    if _OWNER["at"] and age < (_OWNER_S if _OWNER["me"] else _RETRY_S):
        return _OWNER["me"]
    me = None
    tool = shutil.which("tailscale")
    if tool:
        try:
            got = run([tool, "status", "--json", "--peers=false"], capture_output=True, timeout=5)
            me = who_is(json.loads(got.stdout)) if got.returncode == 0 else None
        except (OSError, ValueError, subprocess.SubprocessError):
            me = None
    _OWNER.update(at=now(), me=me)
    return me


# The systems of devices a person sits at, in Tailscale's words. Not here: linux, which is every server.
SAT_AT = ("macos", "ios", "tvos", "windows", "android")


def turned_away(system):
    """PURE. None for a device a person sits at, else the sentence that says why it is not let in."""
    if (system or "").lower() in SAT_AT:
        return None
    return "LocalAngel opens only on a device somebody sits at, and " + (
        "this one runs %s." % system if system else "Tailscale could not say what this one is.")


_SYSTEMS = {}       # {address: (when it was asked, its system or "")}


def system(headers, run=subprocess.run, now=time.time):
    """What the machine a relayed request came from runs, as Tailscale knows it ("macOS", "linux"), or "" when
    that cannot be said. Kept like owner(). The address is the relay's own word: it throws away what a
    caller wrote there, and anything but one plain address is not asked about."""
    try:
        came = str(ipaddress.ip_address((headers.get("X-Forwarded-For") or "").strip()))
    except ValueError:
        return ""
    at, known = _SYSTEMS.get(came, (0.0, ""))
    if at and now() - at < (_OWNER_S if known else _RETRY_S):
        return known
    known, tool = "", shutil.which("tailscale")
    if tool:
        try:
            got = run([tool, "whois", "--json", came], capture_output=True, timeout=5)
            said = json.loads(got.stdout)["Node"]["Hostinfo"]["OS"] if got.returncode == 0 else ""
            known = said if isinstance(said, str) else ""
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
            known = ""
    if len(_SYSTEMS) > 200:
        _SYSTEMS.clear()
    _SYSTEMS[came] = (now(), known)
    return known


def page_file(path, root=None):
    """(bytes, content type, etag) for a page address, or None. `/` is the page. Only a plain file
    of a known kind directly in the folder: there is no address that leads out of it."""
    name = urlsplit(path or "").path.lstrip("/") or "index.html"
    ctype = TYPES.get(os.path.splitext(name)[1])
    if not ctype or "/" in name or "\\" in name or name.startswith("."):
        return None
    try:
        with open(os.path.join(root or WEB, name), "rb") as f:
            body = f.read()
    except OSError:
        return None
    return body, ctype, '"%s"' % hashlib.sha256(body).hexdigest()[:20]


def version(root=None):
    """Which page this is: another word after any of its files changed. A page on a phone's Home
    Screen stays open for days and loads itself again when this is another one than it began with."""
    seen = hashlib.sha256()
    for name in sorted(os.listdir(root or WEB)):
        got = page_file("/" + name, root)
        if got:
            seen.update((name + got[2]).encode())
    return seen.hexdigest()[:12]


def squeezed(body, accept, least=1400):
    """PURE. `body` gzipped when the caller takes that and it is worth it, else None. A page of
    titles is 140 KB plain and a tenth of it squeezed, which a phone on the road notices."""
    if len(body) < least or "gzip" not in (accept or "").lower():
        return None
    return gzip.compress(body, 5, mtime=0)
