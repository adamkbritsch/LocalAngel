#!/usr/bin/python3
"""engine/catalog.py — VidAngel's own pages, beside what is on the NAS.

Adam, 2026-12-28: "Expurgate should have nearly all of vidangel's pages (when vidangel is signed
in), it should have a navigator for titles able ot be processed by vidangel, and a signifier that
the user still needs to download the movie, then it can process it".

This is the navigator: the rows of VidAngel's Browse page, its title lists with their genres,
ratings and orders, its search, and a title's page, each asked for the way the site asks (plain
GETs, no sign-in, found 2026-12-28 in the site's own script; docs/VIDANGEL.md "The catalogue").
The pages that belong to an account are VidAngel's own, shown by the app (macapp/VidAngelWeb.swift):
no sign-in ever reaches this engine.

THE MARK every title carries is what the engine adds:

    queued    in Expurgate's queue already
    here      on the NAS: it can be added and started
    away      not on the NAS: it has to be downloaded first
    unmarked  VidAngel has the title and no filters for it yet
    None      NOT KNOWN: the NAS could not be read. Never shown as "still to be downloaded".

VidAngel's lists hold only what a streaming service has today, because there it plays the service's
copy. Expurgate plays his own file, so the films they leave out are gathered from the site map and
are a row of their own (`gather`; 2026-12-28: Drive, Venom and Paddington were in no list).

A title VidAngel has not marked cannot be processed, so the lists leave it out. A SHOW's own count
is always 0 there: its episodes are what is marked, and its page says so for each.
"""
import concurrent.futures
import json
import os
import re
import threading
import time
import urllib.parse
import uuid

import vidangel

PAGE = 100                    # what the site asks for at a time
HOME_S = 6 * 3600.0           # the rows and lists change daily, by hand, on their side
TITLE_S = 86400.0             # a title page: new episodes, filters added since
LIBRARY_S = 120.0             # one listing of six folders, 0.2 s MEASURED on 786 films
RETRY_S = 15.0                # and after a listing that failed: a sleeping NAS wakes in seconds
RECORD_S = 30 * 86400.0       # a gathered film's record: its filters hardly ever change
TIMEOUT = 15

NOT_STREAMING = "not-streaming"
NOT_STREAMING_ROW = "Not Streaming Right Now"
KINDS = ("movie", "show")
ORDERS = ("-popularity", "-published_at", "title", "-title")
RATINGS = {"Y": (1, 7), "G": (8,), "PG": (9,), "PG-13": (13, 14), "R": (17, 18)}
GENRES = (("action-and-adventure", "Action & Adventure"), ("animation", "Animation"),
          ("comedy", "Comedy"), ("crime", "Crime"), ("documentary", "Documentary"),
          ("drama", "Drama"), ("family", "Family"), ("history", "History"), ("horror", "Horror"),
          ("kids", "Kids"), ("music", "Music"), ("mystery", "Mystery"), ("reality", "Reality"),
          ("romance", "Romance"), ("sci-fi-and-fantasy", "Sci-Fi & Fantasy"),
          ("thriller", "Thriller"), ("war-and-politics", "War & Politics"), ("western", "Western"))
VIDEO = (".mkv", ".mp4", ".m4v", ".ts", ".mov")
COUNTS = ("f_words", "profanity", "blasphemy", "sex_nudity_minutes", "extreme_violence_minutes")

_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,119}$")
_NAMED = re.compile(r"^(.+?)\s*\((\d{4})\)")
_EPISODE = re.compile(r"[sS]\d{1,2}[eE]\d{1,3}|\b\d{1,2}x\d{2,3}\b")
# Plex's own suffixes for what lies beside a film and is not the film.
_EXTRA = re.compile(r"[-\s.](trailer|sample|featurette|behindthescenes|deleted|interview|scene|short|other)\.\w+$", re.I)


# ---- PURE --------------------------------------------------------------------------------------------

def _web(url):
    return url if isinstance(url, str) and url.startswith("https://") else None


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def tidy(w):
    """PURE. One title in one shape: the browse rows call them name/poster/rating and give no year,
    the lists title/poster_url/mpaa_rating. None for anything that is not a movie or a show."""
    if not isinstance(w, dict) or w.get("type") not in KINDS:
        return None
    title, slug = w.get("title") or w.get("name"), w.get("slug")
    if not (isinstance(title, str) and title.strip() and isinstance(slug, str) and _SLUG.match(slug)):
        return None
    return {"id": w.get("id"), "slug": slug, "type": w["type"], "title": title.strip(),
            "year": _num(w.get("year")), "rating": vidangel.rating_of(w),
            "poster": _web(w.get("poster_url") or w.get("poster")),
            "tags": int(_num(w.get("tag_count")) or 0)}


def usable(works):
    """PURE. The titles that can be processed, each once, in VidAngel's order."""
    out, seen = [], set()
    for w in works or []:
        t = tidy(w)
        if t and (t["type"] == "show" or t["tags"] > 0) and t["slug"] not in seen:
            seen.add(t["slug"])
            out.append(t)
    return out


def entry(path):
    """PURE. A folder (or a film lying loose) on the NAS: its title and year as its name has them."""
    name = path.rstrip("/").rsplit("/", 1)[-1]
    m = _NAMED.match(name)
    title = m.group(1) if m else name
    return {"path": path, "name": name, "key": vidangel.match_key(title),
            "year": int(m.group(2)) if m else None}


def _find(work, entries):
    """PURE. (the entry that is this title or None, is that certain). A year apart is a release
    date; further apart is a remake. Without a year on VidAngel's side a namesake that has one is
    a maybe."""
    key = vidangel.match_key(work["title"])
    same = [e for e in entries if e["key"] == key] if key else []
    if not same:
        return None, True
    if work["year"] is None:
        plain = [e for e in same if e["year"] is None]
        return (plain[0], True) if plain else (None, False)
    near = [e for e in same if e["year"] is None or abs(e["year"] - work["year"]) <= 1]
    near.sort(key=lambda e: 2 if e["year"] is None else abs(e["year"] - work["year"]))
    return (near[0] if near else None), True


def _queued_films(queue):
    """PURE. The queue's films (not episodes) as entries: a film lies in its own folder, and one
    that does not is known by its file's name."""
    out = []
    for p in queue:
        parts = (p or "").split("/")
        if len(parts) < 2 or _EPISODE.search(parts[-1]):
            continue
        folder = entry("/".join(parts[:-1]))
        out.append(dict(folder if folder["year"] else entry(p), path=p))
    return out


def mark(work, lib, queue):
    """PURE. {"status", "path"} for one title (the module's own notes say what each one means)."""
    if work["type"] == "movie":
        got, _sure = _find(work, _queued_films(queue))
        if got:
            return {"status": "queued", "path": got["path"]}
    if not lib or not lib.get("at"):
        return {"status": None, "path": None}
    got, sure = _find(work, lib["shows" if work["type"] == "show" else "movies"])
    if got:
        return {"status": "here", "path": got["path"]}
    if not sure or work["type"] in (lib.get("unsure") or ()):
        return {"status": None, "path": None, "year_would_tell": not sure}
    return {"status": "away", "path": None}


def originals(rows):
    """PURE. The files in a film's folder that are the film: not an edition made here, not a
    trailer beside it. Largest first."""
    films = [r for r in rows or [] if not r.get("dir") and "{edition-filtered" not in (r.get("name") or "").lower()
             and not _EXTRA.search(r.get("name") or "")]
    return sorted(films, key=lambda r: -(r.get("size") or 0))


# ---- asking VidAngel ---------------------------------------------------------------------------------

def _get(url, key, max_age):
    """The answer, from the cache while it is younger than `max_age` seconds (False: at any age).
    An old answer is better than none: when nobody answers now it is given as it is."""
    cache = vidangel.DEFAULT_CACHE
    try:
        return vidangel.get_json(url, cache, key, refresh=max_age, timeout=TIMEOUT)
    except Exception:  # noqa: BLE001 — raised again below when there is nothing to fall back on
        if max_age is False or not os.path.exists(vidangel.cache_path(cache, key)):
            raise
        return vidangel.get_json(url, cache, key, refresh=False, timeout=TIMEOUT)


def _failed(exc):
    return {"ok": False, "reason": "%s (%s)" % (vidangel.UNREACHABLE, type(exc).__name__)}


def _results(d):
    return d.get("results") if isinstance(d, dict) and isinstance(d.get("results"), list) else []


def _record(kind, slug, max_age):
    """VidAngel's own record of one title, or None when it has none."""
    url = vidangel.url_movie_by_slug(slug) if kind == "movie" else \
        vidangel.BASE + "content/v2/shows/?slug=" + urllib.parse.quote(slug)
    got = _results(_get(url, ("movie-%s" if kind == "movie" else "show-slug-%s") % slug, max_age))
    return got[0] if got else None


def _marked(works, lib, queue):
    """Every title with its mark. A title whose YEAR would settle it (the browse rows have none,
    and there is a film of that name here) is asked for its record: once, it is cached for good."""
    marks = [mark(w, lib, queue) for w in works]
    ask = [i for i, m in enumerate(marks) if m.pop("year_would_tell", False) and works[i]["year"] is None]

    def year(i):
        try:
            return i, _num((_record(works[i]["type"], works[i]["slug"], False) or {}).get("year"))
        except Exception:  # noqa: BLE001 — then it stays unknown
            return i, None
    if ask:
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            for i, y in pool.map(year, ask):
                if y:
                    works[i] = dict(works[i], year=y)
                    marks[i] = mark(works[i], lib, queue)
                    marks[i].pop("year_would_tell", None)
    return [dict(w, **m) for w, m in zip(works, marks)]


def home(kind, lib, queue):
    """VidAngel's Browse page (kind None), its Movies page or its Shows page: rows of titles."""
    q = {"browse_session_token": str(uuid.uuid4())}
    if kind in KINDS:
        q["media_type"] = kind + "s"
    try:
        raw = _get(vidangel.BASE + "categories-v2/?" + urllib.parse.urlencode(sorted(q.items(), reverse=True)),
                   "browse-%s" % (kind if kind in KINDS else "all"), HOME_S)
    except Exception as exc:  # noqa: BLE001 — a page that says why, never a traceback
        return _failed(exc)
    rows = []
    for r in raw if isinstance(raw, list) else []:
        works = usable((r or {}).get("works"))
        if works:
            slug = r.get("slug")
            rows.append({"name": str(r.get("name") or ""), "works": works,
                         "slug": slug if isinstance(slug, str) and _SLUG.match(slug) else None})
    flat = _marked([w for r in rows for w in r["works"]], lib, queue)
    for r in rows:
        n = len(r["works"])
        r["works"], flat = flat[:n], flat[n:]
    if kind != "show":
        rest = _not_streaming(lib, queue)[:28]      # as many as one of VidAngel's own rows has
        if rest:
            rows.append({"name": NOT_STREAMING_ROW, "slug": NOT_STREAMING, "works": rest})
    return {"ok": True, "rows": rows}


# ---- the films no service streams --------------------------------------------------------------------

_GATHERING = threading.Lock()
_gathered = {"tried": None}


def _gathered_path():
    return vidangel.cache_path(vidangel.DEFAULT_CACHE, NOT_STREAMING)


def _gathered_films():
    try:
        with open(_gathered_path()) as f:
            d = json.load(f)
        return d if isinstance(d.get("works"), list) else {"at": 0, "works": []}
    except (OSError, ValueError, AttributeError):
        return {"at": 0, "works": []}


def _not_streaming(lib, queue, order=None):
    """The gathered films, marked. There is no popularity to put them in, so what can be processed
    now comes first and then the newest; by name when that is what was asked."""
    works = _marked(_gathered_films()["works"], lib, queue)
    if order in ("title", "-title"):
        return sorted(works, key=lambda w: w["title"].lower(), reverse=order == "-title")
    first = ("queued", "here") if order != "-published_at" else ()
    return sorted(works, key=lambda w: (w["status"] not in first, -(w["year"] or 0), w["title"].lower()))


def gather(slugs=None):
    """The films of the site map that are in none of VidAngel's lists and have filters, kept in one
    file. MEASURED 2026-12-28: 585 of 3,456, each asked for by itself, about half a minute. False =
    somebody did not answer, and the last gathering stands."""
    index = (slugs or (lambda: vidangel.sitemap_movie_slugs(refresh=vidangel.NO_STANDS_S)))()
    if not index:
        return False
    listed, offset = set(), 0
    try:
        while True:
            query = urllib.parse.urlencode(sorted({"limit": PAGE, "offset": offset, "order_by": "title", "type": "movie"}.items()))
            got = _results(_get(vidangel.BASE + "content/v2/works/?" + query, "list-" + query, HOME_S))
            listed.update(w.get("slug") for w in got if isinstance(w, dict))
            offset += PAGE
            if len(got) < PAGE:
                break
    except Exception:  # noqa: BLE001 — half a list would file the other half under "not streaming"
        return False

    def one(slug):
        try:
            return _record("movie", slug, RECORD_S)
        except Exception:  # noqa: BLE001 — one film short until the next gathering
            return None
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        works = usable(pool.map(one, [s for s in index if s not in listed]))
    path = _gathered_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".part", "w") as f:
            json.dump({"at": time.time(), "works": works}, f)
        os.replace(path + ".part", path)
    except OSError:
        return False
    return True


def gather_soon():
    """Behind the page being asked for, once a day: no page waits half a minute for its last row.
    After a gathering that failed, not again for ten minutes."""
    now = time.time()
    if 0 <= now - (_gathered_films().get("at") or 0) <= TITLE_S or not _GATHERING.acquire(False):
        return
    if _gathered["tried"] is not None and 0 <= now - _gathered["tried"] <= 600:
        _GATHERING.release()
        return
    _gathered["tried"] = now

    def run():
        try:
            gather()
        finally:
            _GATHERING.release()
    threading.Thread(target=run, name="catalog-gather", daemon=True).start()


def titles(lib, queue, kind=None, genre=None, order=None, ratings=None, category=None, offset=0):
    """One page of VidAngel's title list. Anything it does not offer is left out of the question."""
    try:
        offset = max(0, int(offset))
    except (TypeError, ValueError):
        offset = 0
    if category == NOT_STREAMING:
        works = [] if kind == "show" else _not_streaming(lib, queue, order)
        return {"ok": True, "works": works[offset:offset + PAGE], "more": len(works) > offset + PAGE, "next": offset + PAGE}
    q = {"limit": PAGE, "offset": offset, "order_by": order if order in ORDERS else ORDERS[0]}
    if kind in KINDS:
        q["type"] = kind
    if genre in dict(GENRES):
        q["genre"] = genre
    if category and _SLUG.match(category):
        q["category"] = category
    ids = sorted(i for r in ratings or [] for i in RATINGS.get(r, ()))
    if ids:
        q["maturities"] = ",".join(str(i) for i in ids)
    query = urllib.parse.urlencode(sorted(q.items()))
    try:
        got = _results(_get(vidangel.BASE + "content/v2/works/?" + query, "list-" + query, HOME_S))
    except Exception as exc:  # noqa: BLE001
        return _failed(exc)
    return {"ok": True, "works": _marked(usable(got), lib, queue),
            "more": len(got) >= PAGE, "next": offset + PAGE}


def _by_address(head, index):
    """PURE. The addresses holding what was typed at the start of a word, the title itself first.
    `head` has lost its "the" (vidangel.normalize_title) and an address keeps it: held against
    the front of the address alone, no title that begins with one was ever found."""
    if not head:
        return []

    def far(slug):
        name = slug.rsplit("-", 1)[0]
        name = name[4:] if name.startswith("the-") else name
        return (name != head, not name.startswith(head), len(name))
    return sorted((s for s in index if "-" + head in "-" + s.rsplit("-", 1)[0]), key=far)


def search(query, lib, queue, slugs=None):
    """VidAngel's search, and the titles its index leaves out: Drive (2011) has filters and a page
    and is in no search answer, only in the site map."""
    query = " ".join(str(query or "").split())[:80]
    want, trouble, got = vidangel.match_key(query), None, []
    if not want:
        return {"ok": True, "works": []}
    try:
        got = usable(_results(_get(vidangel.BASE + "content/v2/works/?limit=60&query=" + urllib.parse.quote(query),
                                   "find-" + vidangel.normalize_title(query), HOME_S)))
    except Exception as exc:  # noqa: BLE001 — the site map may still have it
        trouble = exc
    seen = {w["slug"] for w in got}
    index = (slugs or (lambda: vidangel.sitemap_movie_slugs(refresh=vidangel.NO_STANDS_S)))()
    extra = []
    for s in _by_address(vidangel.slugify(query), [s for s in index if s not in seen])[:12]:
        try:
            extra += usable([_record("movie", s, False)])
        except Exception as exc:  # noqa: BLE001
            trouble = trouble or exc
    works = sorted(got + extra, key=lambda w: vidangel.match_key(w["title"]) != want)
    if trouble and not works:
        return _failed(trouble)
    return {"ok": True, "works": _marked(works, lib, queue)}


def title(kind, slug, lib, queue, episodes=None, files=None):
    """A title's page. `episodes(show folder name)`: that show's files on the NAS, and
    `files(film folder)`: what lies in it; each answers None when it could not be read."""
    if kind not in KINDS or not _SLUG.match(slug or ""):
        return {"ok": False, "reason": "not a title"}
    try:
        w = _record(kind, slug, TITLE_S)
    except Exception as exc:  # noqa: BLE001
        return _failed(exc)
    t = tidy(w) if w else None
    if not t:
        return {"ok": False, "reason": "VidAngel has no such title"}
    genres = [g.get("name") or g.get("title") if isinstance(g, dict) else g for g in w.get("genres") or []]
    t.update(mark(t, lib, queue), description=w.get("description") or "", backdrop=_web(w.get("backdrop_url")),
             runtime=_num(w.get("runtime")), genres=[g for g in genres if isinstance(g, str)],
             counts=None, seasons=None, files=None)
    t.pop("year_would_tell", None)
    if kind == "movie":
        if not t["tags"] and t["status"] != "queued":
            t["status"] = "unmarked"
        if t["status"] == "here":
            _with_files(t, files)
        try:
            s = _get(vidangel.url_summary(t["id"]), "summary-%s" % t["id"], TITLE_S)
            t["counts"] = {k: _num(s.get(k)) for k in COUNTS} if isinstance(s, dict) else None
        except Exception:  # noqa: BLE001 — a nicety on a page that stands without it
            pass
    else:
        t["seasons"] = _seasons(w, t, queue, episodes)
    return {"ok": True, "title": t}


def _with_files(t, files):
    """The film's own files, which are what the queue takes: the listing knows the folder alone."""
    if t["path"].lower().endswith(VIDEO):
        t["files"] = [{"name": t["path"].rsplit("/", 1)[-1], "path": t["path"], "size": 0}]
        return
    rows = files(t["path"]) if files else None
    if rows is None:
        return
    t["files"] = originals(rows)
    if not t["files"]:
        t.update(status="away", path=None)      # a folder waiting for its film


def _seasons(w, t, queue, episodes):
    """A show's seasons, each episode with its own mark and, when it is on the NAS, its file."""
    files = {} if t["status"] == "away" else None
    if t["status"] == "here" and episodes:
        got = episodes(t["path"].rsplit("/", 1)[-1])
        files = None if got is None else {e.get("ep"): e.get("path") for e in got}
    out = []
    for s in w.get("seasons") or []:
        rows = []
        for e in (s or {}).get("episodes") or []:
            n, season = _num(e.get("episode_number")), _num(e.get("season_number"))
            if n is None:
                continue
            season = _num(s.get("number")) if season is None else season
            path = (files or {}).get("S%02dE%02d" % (season or 0, n))
            status = ("queued" if path in queue else "here") if path else (None if files is None else "away")
            if not _num(e.get("tag_count")):
                status, path = "unmarked", None
            rows.append({"id": e.get("id"), "number": n, "title": e.get("title") or "Episode %d" % n,
                         "description": e.get("description") or "", "runtime": _num(e.get("runtime")),
                         "status": status, "path": path})
        if rows:
            out.append({"number": _num(s.get("number")) or 0, "title": s.get("title") or "Season %s" % s.get("number"),
                        "episodes": rows})
    return out


# ---- what is on the NAS ------------------------------------------------------------------------------

def library(path, listing, movie_roots, show_roots, now=None):
    """{"at", "movies", "shows", "unsure", "error"}: the folders of the film and show volumes, read
    again once they are LIBRARY_S old (RETRY_S after a failure), kept in the file `path`.

    `listing(roots)` answers {root: [(name, is_dir)] or None for a volume that did not answer}, and
    raises when the NAS is not there at all. A volume that does not answer keeps what it had; one
    that never has makes every "not here" of its kind a guess, and `unsure` names the kind."""
    now = time.time() if now is None else now
    try:
        with open(path) as f:
            held = json.load(f)
        if not isinstance(held.get("roots"), dict):
            raise ValueError("not a library file")
    except (OSError, ValueError, AttributeError):
        held = {"at": None, "tried": None, "roots": {}, "error": None}
    roots = list(movie_roots) + list(show_roots)
    tried = held.get("tried")
    if tried is None or not 0 <= now - tried <= (RETRY_S if held.get("error") else LIBRARY_S):
        held["tried"] = now
        try:
            for root, rows in listing(roots).items():
                if rows is not None:
                    held["roots"][root] = sorted(n for n, _dir in rows if not n.startswith("."))
            held.update(at=now, error=None)
        except Exception as exc:  # noqa: BLE001 — the last answer stands, and the page says why
            held["error"] = (str(exc) or type(exc).__name__)[:200]
        try:
            tmp = path + ".part"
            with open(tmp, "w") as f:
                json.dump(held, f)
            os.replace(tmp, path)
        except OSError:
            pass

    def entries(of):
        return [entry(r.rstrip("/") + "/" + n) for r in of for n in held["roots"].get(r) or []]
    unsure = [k for k, of in (("movie", movie_roots), ("show", show_roots)) if any(r not in held["roots"] for r in of)]
    return {"at": held.get("at"), "error": held.get("error"), "unsure": unsure,
            "movies": entries(movie_roots), "shows": entries(show_roots)}
