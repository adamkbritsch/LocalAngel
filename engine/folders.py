"""engine/folders.py: where the library is, chosen on the page (2026-12-30).

Three things, all kept in settings.json: the folders the films are in ("movie_folders"), the folders the shows are in
("show_folders"), and the one every finished edition goes to instead of beside its original ("deliver_to"). The app
knows no folder by itself: a list nobody has touched is empty, for the shows after config.json's "tv_roots" from before
there was a choice, and then every page says that none is chosen instead of calling the library empty.

A FOLDER IS READ BEFORE IT IS KEPT (Visionary's rule for its own: one that does not resolve never reaches the walk).
Its own way to them, taking them from Plex's libraries, was left out: they are picked from the NAS itself.

THE NAS LISTS A FOLDER THAT IS NOT THERE AS AN EMPTY ONE (seen 2026-12-30), so "empty" is asked again by stepping into
it: that is refused. NOTHING SAID HERE HOLDS AN ADDRESS OR A NAME TO SIGN IN WITH: what the connection said is not
passed on, only that there was none.
"""
import ftplib
import threading

import settings
import transfer

KEYS = {"movies": "movie_folders", "shows": "show_folders", "finished": "deliver_to"}
OTHER = {"movies": ("shows", "That folder is one of the TV show folders."), "shows": ("movies", "That folder is one of the movie folders.")}
NONE = {"movies": "No movie folder is chosen yet. Add one in Settings, Library folders.",
        "shows": "No TV show folder is chosen yet. Add one in Settings, Library folders."}

_LOCK = threading.Lock()


class Refused(Exception):
    """Why a folder cannot be shown or kept, as a sentence for the page."""


def _configured():
    """config.json's "tv_roots", from before the page had the choice. A bad value is none at all."""
    cfg = transfer._config()
    roots = cfg.get("tv_roots") if isinstance(cfg, dict) else None
    if isinstance(roots, list) and roots and all(isinstance(r, str) and r.strip() for r in roots):
        return [r.strip().rstrip("/") for r in roots]
    return []


def chosen(kind, path=None):
    """The folders of one of KEYS, in the order they are read: of two with the same show in them the first counts. []
    where nobody has chosen any.
    `path` is the settings file. "finished" is none or one."""
    got = settings.get_settings(path)[KEYS[kind]]
    if kind == "finished":
        return [got] if got else []
    return list(got or (_configured() if kind == "shows" else []))


def hidden(name):
    """PURE. Is this one of the NAS's own (a dotfile, its previews, its bin) and never a title? Only those by name:
    a title may begin with a # too."""
    return name.startswith((".", "@")) or name in ("#recycle", "#snapshot")


def is_folder(ftp, path):
    """Can one step into `path`? Only a refusal is a no; a dropped connection says nothing about it and raises."""
    try:
        ftp.cwd(path)
    except ftplib.error_perm:
        return False
    ftp.cwd("/")
    return True


def listed(ftp, path):
    """transfer.ftp_listdir_typed of a folder that is there. Raises for one that is not."""
    rows = transfer.ftp_listdir_typed(ftp, path)
    if not rows and not is_folder(ftp, path):
        raise ftplib.error_perm("550 %s is not there" % transfer.display_name(path))
    return rows


def _find(ftp, said):
    """The folder meant, as the NAS writes it. What was picked is written that way already; what was typed may hold a
    letter that takes another form there, so that form is tried as well."""
    parts = [p for p in str(said or "").strip().split("/") if p]
    path = "/" + "/".join(parts)
    if not parts:
        return path
    if ".." in parts or any(ord(c) < 32 for c in path):
        raise Refused("That is no folder on the NAS.")
    for p in dict.fromkeys((transfer.to_wire(path), path.encode("utf-8").decode("latin-1"))):
        if is_folder(ftp, p):
            return p
    raise Refused("There is no folder %s on the NAS." % transfer.display_name(path))


def _read(said):
    """(the folder as the NAS writes it, what is in it). Raises Refused."""
    try:
        ftp = transfer.connect(timeout=10)
    except Exception:  # noqa: BLE001
        raise Refused("The NAS did not answer. Try it again.") from None
    try:
        path = _find(ftp, said)
        return path, listed(ftp, path)
    except Refused:
        raise
    except Exception:  # noqa: BLE001
        raise Refused("That folder could not be read. Try it again.") from None
    finally:
        try:
            ftp.quit()
        except Exception:  # noqa: BLE001
            pass


def browse(said):
    """{"path", "name", "rows": [{"name", "path"}], "error"}: the folders in one folder of the NAS, to pick from.
    Nothing said is the top, where its shares are."""
    try:
        path, rows = _read(said)
    except Refused as e:
        return {"path": said, "name": transfer.display_name(said), "rows": [], "error": str(e)}
    under = [{"name": transfer.display_name(n), "path": path.rstrip("/") + "/" + n} for n, _size, is_dir in rows if is_dir and not hidden(n)]
    return {"path": path, "name": transfer.display_name(path), "rows": sorted(under, key=lambda r: r["name"].lower()), "error": None}


def change(kind, action, said, path=None):
    """Why not, or None when it is done: one folder more ("add") or one less ("remove"). For "finished", the one folder,
    or beside the original again."""
    if kind not in KEYS or action not in ("add", "remove"):
        return "There is no such change."
    if action == "add":
        try:
            said, _rows = _read(said)
        except Refused as e:
            return str(e)
        if said == "/":
            return "Open a folder first."
    with _LOCK:
        now = chosen(kind, path)
        if kind == "finished":
            now = said if action == "add" else ""
        elif action == "add":
            other, why = OTHER[kind]
            if said in now:
                return "That folder is on the list already."
            if said in chosen(other, path):
                return why
            now.append(said)
        else:
            if said not in now:
                return None
            if len(now) == 1:
                return "The last folder stays. Add another one first."
            now.remove(said)
        settings.set_settings({KEYS[kind]: now}, path)
    return None


def view(lib, path=None):
    """What the page shows: {"movies", "shows", "finished"}, each [{"path", "name", "titles", "away"}]. `lib` is
    catalog.library's answer: how many titles each folder had, and whether it answered the last time."""
    of = lib.get("folders") or {}
    return {k: [dict({"path": p, "name": transfer.display_name(p)}, **of.get(p, {})) for p in chosen(k, path)] for k in KEYS}
