"""engine/posters.py — small posters out of Plex, for what stands in the library and has none in the filter lists.

The page asks the engine and never Plex: Plex's address and its token stay here. Only a poster Plex itself named
in its last list (catalog.plex_titles) can be asked for, by two numbers, so nobody can have the engine fetch
anything else. One at a time, and only as a tile comes into view (the page loads them so), since Plex makes each
one smaller on the NAS that plays films. Kept in the engine's state folder up to KEEP_BYTES, the longest unseen out first.
"""
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import cast

WIDTH, HEIGHT = 300, 450        # a tile is 110 to 190 points wide, on screens of two and three dots a point
MOST_BYTES = 1 << 20            # one that is larger is no small poster
KEEP_BYTES = 64 << 20           # MEASURED 2026-12-29: about 30 KB each
TIMEOUT = 10
TURN_S = 20                     # how long one waits for those before it
QUIET_S = 60                    # after Plex did not answer, nobody asks it again for this long

_THUMB = re.compile(r"/library/metadata/([0-9]{1,12})/thumb/([0-9]{1,12})")
_OF = re.compile(r"([0-9]{1,12})-([0-9]{1,12})")
_KINDS = ((b"\xff\xd8\xff", "image/jpeg"), (b"\x89PNG\r\n\x1a\n", "image/png"))
_TURN = threading.Lock()
_away = {"until": 0.0}


def address(thumb):
    """PURE. What the page asks for to see this poster of Plex's, or None where there is none."""
    m = _THUMB.fullmatch(thumb or "")
    return "/api/poster?of=%s-%s" % m.groups() if m else None


def kind_of(raw):
    """PURE. The type of a picture by its first bytes, or None for anything else."""
    return next((kind for begins, kind in _KINDS if raw.startswith(begins)), None)


def _fetch(thumb):
    """The poster as Plex makes it smaller, or None with no Plex set up. Raises when it does not answer."""
    base, token = cast._config()
    if not (base and token):
        return None
    at = "%s/photo/:/transcode?width=%d&height=%d&minSize=1&url=%s" % (base.rstrip("/"), WIDTH, HEIGHT, urllib.parse.quote(thumb, safe=""))
    # In a header: an address turns up in error messages.
    with urllib.request.urlopen(urllib.request.Request(at, headers={"X-Plex-Token": token}), timeout=TIMEOUT) as r:
        return r.read(MOST_BYTES + 1)


def _kept(path):
    try:
        with open(path, "rb") as f:
            raw = f.read()
        os.utime(path)                      # seen today
    except OSError:
        return None
    return (raw, kind_of(raw)) if kind_of(raw) else None


def trim(folder, most=KEEP_BYTES):
    """The longest unseen go until what is left fits."""
    rows = []
    for name in os.listdir(folder):
        try:
            st = os.stat(os.path.join(folder, name))
            rows.append((st.st_mtime, st.st_size, name))
        except OSError:
            pass
    total = sum(size for _at, size, _name in rows)
    for _at, size, name in sorted(rows):
        if total <= most:
            break
        try:
            os.unlink(os.path.join(folder, name))
            total -= size
        except OSError:
            pass


def picture(of, folder, plex, fetch=None, now=time.time):
    """(bytes, type) of the poster the page asks for as `of`, or None. `plex` is what Plex has (catalog.plex_rated)."""
    m = _OF.fullmatch(of or "")
    if not m:
        return None
    thumb, path = "/library/metadata/%s/thumb/%s" % m.groups(), os.path.join(folder, of)
    got = _kept(path)
    if got:
        return got
    if not any(w.get("thumb") == thumb for kind in ("movie", "show") for w in plex[kind]):
        return None
    if now() < _away["until"] or not _TURN.acquire(timeout=TURN_S):
        return None
    try:
        got = _kept(path)                   # somebody before us in the line asked for the same one
        if got or now() < _away["until"]:
            return got
        try:
            raw = (fetch or _fetch)(thumb)
        except urllib.error.HTTPError:      # it answers, and has not this one
            return None
        except Exception:  # noqa: BLE001 — Plex away: a page full of tiles must not wait for each in turn
            _away["until"] = now() + QUIET_S
            return None
        if not raw or len(raw) > MOST_BYTES or not kind_of(raw):
            return None
        try:
            os.makedirs(folder, exist_ok=True)
            with open(path + ".part", "wb") as f:
                f.write(raw)
            os.replace(path + ".part", path)
            trim(folder)
        except OSError:
            pass                            # shown, and asked for again the next time
        return raw, kind_of(raw)
    finally:
        _TURN.release()
