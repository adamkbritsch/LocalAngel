#!/usr/bin/python3
"""engine/catalog.py — VidAngel's own pages, beside what is on the NAS.

Decided 2026-12-28: Expurgate has nearly all of VidAngel's pages, a navigator through every title it has
filters for, and a mark on each title that still has to be downloaded before it can be processed.

This is the navigator. It is made of what VidAngel's API gives and of nothing that only its site of today
shows. So nothing of VidAngel's front page is
here (its banners, its Top 10 of the day, its picked shelves, the "new episodes" stamps on its
posters), and nothing it offers is written down here either: the genres, the ratings, the kinds and
the orders are asked for (`offered`), Browse is a row for each genre there is, and a title's filters
come with VidAngel's own names and icons. Plain GETs, no sign-in (docs/VIDANGEL.md "The catalogue").
What belongs to an account never comes this way: the page has links to it on VidAngel's own site.

THE MARK every title carries is what the engine adds:

    queued    in Expurgate's queue already
    here      on the NAS: it can be added and started
    away      not on the NAS: it has to be downloaded first
    unmarked  VidAngel has the title and no filters for it yet
    None      NOT KNOWN: the NAS could not be read. Never shown as "still to be downloaded".

VidAngel's lists hold only what a streaming service has today, because there it plays the service's
copy. Expurgate plays his own file, so the films they leave out are gathered from the site map and
put into the lists here (`gather`; 2026-12-28: Drive, Venom and Paddington were in no list).

A title VidAngel has not marked cannot be processed, so the lists leave it out. A SHOW's own count
is always 0 there: its episodes are what is marked, and its page says so for each.

A TITLE THAT IS G OR PG ITSELF (decided 2026-12-29): Browse and its lists have a tab for each rating, as Your Library
has, and begin with PG-13 and R (`switched`). "More like this" and the "Add from the NAS" panel leave it out (`shown`).
It is found by searching, there too, and its page and its filtering are like any other's. Its own rating as VidAngel has it, on television too, and never a filter level; one
that has none stays. The panel lists films VidAngel has never heard of as well: for those Plex's rating counts.
"""
import concurrent.futures
import json
import os
import re
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

import cast
import folders
import plan
import posters
import render
import slotfit
import transfer
import vabackup
import vidangel
import worklist

PAGE = 100                    # what the site asks for at a time
LIST_S = 6 * 3600.0           # the lists change daily on their side
TITLE_S = 86400.0             # a title page: new episodes, filters added since
LIBRARY_S = 120.0             # one listing of six folders, 0.2 s MEASURED on 786 films
RETRY_S = 15.0                # and after a listing that failed: a sleeping NAS wakes in seconds
RECORD_S = 30 * 86400.0       # a gathered film's record: its filters hardly ever change
PLEX_S = 3600.0               # what Plex has: a film that came today has its rating and poster within the hour
PLEX_FORM = 2                 # what `plex_titles` writes: 2 has posters and editions
PLEX_RETRY_S = 900.0          # and after Plex did not answer
TIMEOUT = 15

SHELF = 28                    # titles in a row of Browse; the rest is behind "See all"
THESE = 200                   # titles by number in one question

KINDS = ("movie", "show")
MILD = ("G", "PG", "TV-G", "TV-PG", "TV-Y", "TV-Y7", "TV-Y7-FV")
VIDEO = (".mkv", ".mp4", ".m4v", ".ts", ".mov")

_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,119}$")
_NAMED = re.compile(r"^(.+?)\s*\((\d{4})\)")
_EPISODE = re.compile(r"[sS]\d{1,2}[ ._-]{0,3}[eE]\d{1,3}|\b\d{1,2}x\d{2,3}\b")
# "…/show-82596_2026.new-episodes.jpg" is the poster with a ribbon across it, and the same address
# without the word is the poster (2026-12-28: all 47 of the 4,212 listed that had one).
_STAMP = re.compile(r"\.new-[a-z]+(?=\.\w+$)")
# Plex's own suffixes for what lies beside a film and is not the film.
_EXTRA = re.compile(r"[-\s.](trailer|sample|featurette|behindthescenes|deleted|interview|scene|short|other)\.\w+$", re.I)


# ---- PURE --------------------------------------------------------------------------------------------

def _web(url):
    return url if isinstance(url, str) and url.startswith("https://") else None


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def tidy(w):
    """PURE. One title in one shape, or None for anything that is not a movie or a show. A list has
    its rating as mpaa_rating, a title's record as rating."""
    if not isinstance(w, dict) or w.get("type") not in KINDS:
        return None
    title, slug = w.get("title"), w.get("slug")
    if not (isinstance(title, str) and title.strip() and isinstance(slug, str) and _SLUG.match(slug)):
        return None
    return dict({"id": w.get("id"), "slug": slug, "type": w["type"], "title": title.strip(),
                 "year": _num(w.get("year")), "rating": vidangel.rating_of(w),
                 "poster": _web(_STAMP.sub("", w.get("poster_url") or "")),
                 "tags": int(_num(w.get("tag_count")) or 0)}, **({"gone": True} if w.get("gone") else {}))


def mild(rating):
    """PURE. Is this a rating whose titles the pages leave out? NR, none at all and one nobody knows are not."""
    return str(rating or "").strip().upper() in MILD


def shown(works):
    """PURE. Those of these titles that "more like this" shows."""
    return [w for w in works if not mild(w.get("rating"))]


def unshown(rows, works, plex=()):
    """PURE. The paths among a NAS folder's `rows` that are such a title. `works` and `plex` are every title VidAngel
    and Plex know, with its rating: VidAngel's goes first, Plex's counts where VidAngel has none. Where a name and a
    year fit two titles equally well, all must be mild."""
    entries = {}
    for r in rows:
        e = entry(r["path"])
        entries.setdefault((e["key"], e["year"]), []).append(e)
    first, then = _rated(entries, works), _rated(entries, [w for w in plex if w["rating"]])
    said = {at: first[at] if any(first.get(at) or ()) else then.get(at) or [None] for at in entries}
    return {e["path"] for at, same in entries.items() if all(mild(r) for r in said[at]) for e in same}


def _rated(entries, works):
    """PURE. {(key, year): the ratings of the titles nearest to it}, for those of `entries` that any of `works` is."""
    return {at: [w["rating"] for w in of] for at, of in _nearest(entries, works).items()}


def _nearest(entries, works):
    """PURE. {(key, year): the titles nearest to it}, for those of `entries` that any of `works` is."""
    by_key, by_year = {}, {}
    for (key, year), same in entries.items():
        by_key.setdefault(key, []).append(same[0])
        by_year.setdefault(year, []).append(same[0])
    fits = {}
    for w in works:
        key = vidangel.match_key(w["title"])
        # All that `_find` can take: the same name, or the same year.
        for e in by_key.get(key) or ([] if w["year"] is None else by_year.get(w["year"]) or []):
            if _find(w, [e])[0]:
                off = 1 if None in (w["year"], e["year"]) else abs(w["year"] - e["year"])
                fits.setdefault((e["key"], e["year"]), []).append(((e["key"] != key, off), w))
    return {at: [w for far, w in of if far == min(f[0] for f in of)] for at, of in fits.items()}


GROUPS = ("G", "PG", "PG-13", "R")
_GROUP = {"TV-G": "G", "TV-Y": "G", "TV-PG": "PG", "TV-Y7": "PG", "TV-Y7-FV": "PG", "TV-14": "PG-13"}


def group_of(rating):
    """PURE. Under which of the four a title of this rating stands. None at all, and one nobody knows, is with R:
    nothing on the NAS is missing there without a sign."""
    r = str(rating or "").strip().upper()
    r = _GROUP.get(r, r)
    return r if r in GROUPS else "R"


FIRST = ("PG-13", "R")
RATED = GROUPS + tuple(_GROUP) + ("TV-MA",)


def switched(ratings):
    """PURE. The ratings that are on, out of an address: those it names, and none for "none". For anything else, an old
    address with the API's own numbers too, those a first visit begins with."""
    on = [g for g in GROUPS if g in str(ratings or "").split(",")]
    return on if on or ratings == "none" else list(FIRST)


def owned(lib, queue, known, plex, looks=None):
    """PURE. Your Library (decided 2026-12-29): every film and every show on the NAS by title, with filters or without:
    [{"type", "title", "year", "path", "slug", "group", "poster", "levels", "filters", "queued"}].

    `known` is {kind: what the copy knows of (vabackup.known)}, `plex` what Plex has (plex_rated), `looks` {kind:
    {slug: a poster's address}}. The rating is the copy's, then Plex's; where several titles fit a folder equally
    well, the strictest. `levels` are those of the editions Plex has of a film, `queued` its files (a show's episodes)
    in the queue."""
    out, files = [], sorted(p for p in queue if p)
    for kind, folders in (("movie", lib["movies"]), ("show", lib["shows"])):
        entries = {}
        for e in folders:
            entries.setdefault((e["key"], e["year"]), []).append(e)
        ours, theirs = _nearest(entries, known[kind]), _nearest(entries, plex[kind])
        for at, same in entries.items():
            fit, has = ours.get(at) or [], sorted(theirs.get(at) or [], key=lambda w: not w["rating"])
            said = [w["rating"] for w in fit if w["rating"]] or [w["rating"] for w in has if w["rating"]]
            group = max((group_of(r) for r in said), key=GROUPS.index) if said else "R"
            named = sorted((w for w in fit if w["slug"]), key=lambda w: not w["filters"])
            slug = named[0]["slug"] if named else None
            poster = ((looks or {}).get(kind) or {}).get(slug) or next(
                (p for p in (posters.address(w.get("thumb")) for w in has) if p), None)
            made = {x for w in has for x in _made_at(w.get("edition"))}
            for e in same:
                inside = e["path"].rstrip("/") + "/"
                out.append({"type": kind, "title": _titled(e["name"]), "year": e["year"], "path": e["path"],
                            "slug": slug, "group": group, "poster": poster, "levels": [x for x in _LEVELS if x in made],
                            "filters": any(w["filters"] for w in fit),
                            "queued": [_queued_as(queue, p) for p in files if p == e["path"] or p.startswith(inside)]})
    return sorted(out, key=lambda r: (_alphabetical(r["title"]), r["year"] or 0))


def lend(works, plex):
    """Mutates: Plex's poster for each of these titles that is on the NAS and has none of its own."""
    for w in works:
        if w.get("poster") or not w.get("path"):
            continue
        e = entry(w["path"])
        if w["path"].lower().endswith(VIDEO):       # a film in the queue is known by its file: its folder has the name
            folder = entry(w["path"].rsplit("/", 1)[0])
            e = folder if folder["year"] else e
        has = _nearest({(e["key"], e["year"]): [e]}, plex[w["type"]]).get((e["key"], e["year"])) or []
        w["poster"] = next((p for p in (posters.address(x.get("thumb")) for x in has) if p), None)


def _made_at(edition):
    """PURE. [the level an edition of Plex's was made at], or [] of any other and of a debug reel."""
    level = _LEVEL.match(edition or "")
    return [level.group(1).upper()] if level and "debug reel" not in edition.lower() else []


def usable(works):
    """PURE. The titles that can be processed, each once, in VidAngel's order."""
    out, seen = [], set()
    for w in works or []:
        t = tidy(w)
        if t and (t["type"] == "show" or t["tags"] > 0) and t["slug"] not in seen:
            seen.add(t["slug"])
            out.append(t)
    return out


def _titled(name):
    """PURE. The title in a folder's or a loose film's name: what stands before its year."""
    m = _NAMED.match(name)
    return m.group(1) if m else os.path.splitext(name)[0] if name.lower().endswith(VIDEO) else name


def entry(path):
    """PURE. A folder (or a film lying loose) on the NAS: its title and year as its name has them, read out of the
    form the NAS's names come in: "Les Mis\u00e9rables" stood here with two letters for one and was no film VidAngel knows."""
    name = transfer.display_name(path.rstrip("/").rsplit("/", 1)[-1])
    title, m = _titled(name), _NAMED.match(name)
    return {"path": path, "name": name, "key": vidangel.match_key(title), "heads": vidangel.heads(title),
            "words": vidangel.normalize_title(title), "year": int(m.group(2)) if m else None}


def _find(work, entries):
    """PURE. (the entry that is this title or None, is that certain). A year apart is a release
    date; further apart is a remake. Without a year on VidAngel's side a namesake that has one is
    a maybe. So is one of the same year whose name is a part of this one ("E.T."), unless the rest is
    a subtitle, when it is the title (vidangel.score_work goes by the same)."""
    key = vidangel.match_key(work["title"])
    same = [e for e in entries if e["key"] == key] if key else []
    if not same:
        near = [e for e in entries if e["year"] is not None and e["year"] == work["year"]] if key else []
        heads, words = vidangel.heads(work["title"]), vidangel.normalize_title(work["title"])
        cut = [e for e in near if key in e["heads"] or e["key"] in heads]
        return (cut[0], True) if cut else (None, not any(vidangel.holds(e["words"], words) for e in near))
    if work["year"] is None:
        plain = [e for e in same if e["year"] is None]
        if not plain and work.get("gone") and len({e["year"] for e in same}) == 1:
            plain = same        # one dropped before its year was noted: its name alone, as its list is found (vabackup.film)
        return (plain[0], True) if plain else (None, False)
    near = [e for e in same if e["year"] is None or abs(e["year"] - work["year"]) <= 1]
    near.sort(key=lambda e: 2 if e["year"] is None else abs(e["year"] - work["year"]))
    return (near[0] if near else None), True


def _queued_as(queue, path):
    """PURE. The name the queue has for the file at `path`. A `queue` that is a dict has each file's
    path of today to the one it was added under (worklist.nas_path): Magnet renames files."""
    return queue[path] if isinstance(queue, dict) else path


def _queued_films(queue):
    """PURE. The queue's films (not episodes) as entries: a film lies in its own folder, and one
    that does not is known by its file's name."""
    out = []
    for p in queue:
        parts = (p or "").split("/")
        if len(parts) < 2 or _EPISODE.search(parts[-1]):
            continue
        folder = entry("/".join(parts[:-1]))
        out.append(dict(folder if folder["year"] else entry(p), path=_queued_as(queue, p)))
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
        return {"status": None, "path": None}
    return {"status": "away", "path": None}


def _alphabetical(title):
    """PURE. As VidAngel sorts them: letters and digits alone ("AKA", "Akeelah", "A Keller ...")."""
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKD", title).casefold())


def _woven(page, rest, first, after, down):
    """PURE. One page of a list by name with those of `rest` that belong on it. `first` is the name
    the page begins with (None: the list begins here) and `after` the one the next page begins with
    (None: there is no next), so each of `rest` is on exactly one page."""
    lo, hi = (first, after) if not down else (after, first)

    def here(w):
        k = _alphabetical(w["title"])
        above = lo is None or (k > _alphabetical(lo) if down else k >= _alphabetical(lo))
        below = hi is None or (k <= _alphabetical(hi) if down else k < _alphabetical(hi))
        return above and below
    return sorted(page + [w for w in rest if here(w)], key=lambda w: _alphabetical(w["title"]), reverse=down)


def originals(rows):
    """PURE. The files in a film's folder that are the film: not an edition made here, not a
    trailer beside it. Largest first."""
    films = [r for r in rows or [] if not r.get("dir") and not worklist.made_here(r.get("name"))
             and not _EXTRA.search(r.get("name") or "")]
    return sorted(films, key=lambda r: -(r.get("size") or 0))


_LEVEL = re.compile(r"^Filtered (PG-13|PG|G)(?=$|[ ,])", re.IGNORECASE)
_LEVELS = ("G", "PG", "PG-13")


def _named(name):
    """PURE. (what a file's name begins with, up to its first tag; the edition it says it is, or "")."""
    stem = os.path.splitext(name)[0]
    return re.split(r"[\[{]", stem)[0].strip().lower(), ", ".join(m.group(1).strip() for m in render.EDITION_TAG.finditer(stem))


def level_of(name):
    """PURE. [the level an edition's own name says], or [] of any other file."""
    level = _LEVEL.match(_named(name)[1])
    return [level.group(1).upper()] if level else []


def editions(names, film):
    """PURE. At which levels the file `film` was made, mildest first, by the `names` in its folder. Another cut
    of it there, another episode or a debug reel is not it (render.edition_name puts the film's own edition last)."""
    begins, own = _named(film)
    cuts = {o for b, o in map(_named, (n for n in names if not worklist.made_here(n))) if b == begins and o and o != own}
    found = set()
    for n in names:
        b, tag = _named(n)
        level = _LEVEL.match(tag)
        if level and b == begins and "debug reel" not in n.lower() and (
                tag.endswith("(%s)" % own) if own else not any(tag.endswith("(%s)" % c) for c in cuts)):
            found.add(level.group(1).upper())
    return [x for x in _LEVELS if x in found]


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


def _began(d, asked, limit):
    """PURE. The place in the whole list an answer really begins at. MEASURED 2026-12-28: in every
    order but by name VidAngel goes no further than offset 2,500, and answers any later one with
    that same page, `count` and `next` telling nothing. The link to the page before gives it away."""
    before = re.search(r"[?&]offset=(\d+)", str((d or {}).get("previous") or "") if isinstance(d, dict) else "")
    return min(asked, int(before.group(1)) + limit) if before else asked


def _copy():
    return vabackup.beside(vidangel.DEFAULT_CACHE)


def _record(kind, slug, max_age):
    """VidAngel's own record of one title, or the one our copy holds where VidAngel has none any more or does not
    answer (vabackup.dropped). None when neither has it."""
    url = vidangel.url_movie_by_slug(slug) if kind == "movie" else \
        vidangel.BASE + "content/v2/shows/?slug=" + urllib.parse.quote(slug)
    try:
        got = _results(_get(url, ("movie-%s" if kind == "movie" else "show-slug-%s") % slug, max_age))
    except Exception:  # noqa: BLE001 — raised again when the copy has none either
        kept = vabackup.work(_copy(), kind, slug)
        if kept is None:
            raise
        return kept
    return vabackup.counted(_copy(), kind, got[0]) if got else vabackup.work(_copy(), kind, slug)


def _marked(works, lib, queue):
    return [dict(w, **mark(w, lib, queue)) for w in works]


def offered():
    """What VidAngel's lists can be narrowed and ordered by, as its API has it: {"genres", "ratings",
    "kinds", "orders"}, each [{"name", "value"}]. Raises when nobody ever answered."""
    d = _get(vidangel.BASE + "content/v2/work-parameters/", "work-parameters", TITLE_S)

    def options(name):
        got = (d.get(name) or {}).get("options") if isinstance(d, dict) else None
        return [o for o in got or [] if isinstance(o, dict) and isinstance(o.get("title"), str)]

    def row(o, value):
        return {"name": o["title"], "value": value}
    return {"genres": [row(o, o["slug"]) for o in options("categories") if o.get("is_genre") and _SLUG.match(o.get("slug") or "")],
            "ratings": [row(o, ",".join(str(i) for i in o["ids"])) for o in options("maturity_ratings") if o.get("ids")],
            "kinds": [row(o, o.get("value")) for o in options("types") if o.get("value") in (None,) + KINDS],
            # A shuffled list is dealt again for every page of it, so it has no second page.
            "orders": [row(o, o["value"]) for o in options("orders_by") if o.get("value") not in (None, "shuffle")]}


def home(kind, lib, queue, ratings=None):
    """Browse: a row for each genre VidAngel's API has, with its first titles of the `ratings` that are on
    (`switched`). `missing` = genres that did not come this time."""
    try:
        offers = offered()
    except Exception as exc:  # noqa: BLE001 — a page that says why, never a traceback
        return _failed(exc)
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        pages = list(pool.map(lambda g: titles(lib, queue, kind=kind, genre=g["value"], ratings=ratings, want=SHELF), offers["genres"]))
    came = [p for p in pages if p["ok"]]
    if pages and not came:
        return pages[0]
    return {"ok": True, "offers": offers, "missing": len(pages) - len(came),
            "rows": [{"name": g["name"], "slug": g["value"], "works": p["works"][:SHELF]}
                     for g, p in zip(offers["genres"], pages) if p.get("works")]}


# ---- the films in none of VidAngel's lists ------------------------------------------------------------

_GATHERING = threading.Lock()
_gathered = {"tried": None}


def _gathered_path():
    return vidangel.cache_path(vidangel.DEFAULT_CACHE, "not-listed")


def _gathered_films():
    try:
        with open(_gathered_path()) as f:
            d = json.load(f)
        if isinstance(d.get("works"), list):
            return d if isinstance(d.get("posters"), dict) else dict(d, at=0, posters={})     # one from before 2026-12-29
    except (OSError, ValueError, AttributeError):
        pass
    return {"at": 0, "works": [], "posters": {}}


def looks():
    """{kind: {slug: address}}: the poster of every title in the lists, as of the last gathering."""
    return _gathered_films()["posters"]


def _unlisted(lib, queue, kind, genre, on, unrated):
    """The gathered films and what VidAngel dropped, of a kind (None = both), of a genre (its name) and of the ratings
    that are `on`, marked; with `unrated`, what has no rating as well. Nothing says how popular one is, so what can
    be processed now comes first and then the newest."""
    all_ = [] if kind == "show" else list(_gathered_films()["works"])
    had = {(w["type"], w["slug"]) for w in all_}
    for k in KINDS:
        if kind not in KINDS or kind == k:
            for w in vabackup.dropped(_copy(), k) + (vabackup.unrated(_copy(), k, RATED) if unrated else []):
                for t in usable([w]):
                    if (k, t["slug"]) not in had:
                        had.add((k, t["slug"]))
                        all_.append(dict(t, genres=_genres(w)))
    works = [w for w in all_ if group_of(w["rating"]) in on and (genre is None or genre in (w.get("genres") or ()))]
    return sorted(_marked(works, lib, queue),
                  key=lambda w: (w["status"] not in ("queued", "here"), -(w["year"] or 0), w["title"].lower()))


def gather(slugs=None):
    """The films of the site map that are in none of VidAngel's lists and have filters, kept in one
    file. MEASURED 2026-12-28: 585 of 3,456, each asked for by itself, about half a minute. False =
    somebody did not answer, and the last gathering stands."""
    index = (slugs or (lambda: vidangel.sitemap_movie_slugs(refresh=vidangel.NO_STANDS_S)))()
    if not index:
        return False
    seen = {k: {} for k in KINDS}

    def whole(kind):
        """The addresses of all titles in the lists of a kind, their posters into `seen`. None: it gave its last page
        once more, and what that leaves out is not known."""
        listed, offset = set(), 0
        while True:
            query = urllib.parse.urlencode(sorted({"limit": PAGE, "offset": offset, "order_by": "title", "type": kind}.items()))
            got = _results(_get(vidangel.BASE + "content/v2/works/?" + query, "list-" + query, LIST_S))
            before = len(listed)
            listed.update(w.get("slug") for w in got if isinstance(w, dict))
            seen[kind].update({t["slug"]: t["poster"] for t in map(tidy, got) if t and t["poster"]})
            offset += PAGE
            if len(got) < PAGE:
                return listed
            if len(listed) == before:
                return None
    try:
        listed = whole("movie")
    except Exception:  # noqa: BLE001 — half a list would file the other half as in none
        return False
    if listed is None:
        return False
    try:
        whole("show")
    except Exception:  # noqa: BLE001 — some shows without their poster until the next gathering
        pass

    def one(slug):
        try:
            w = _record("movie", slug, RECORD_S)
            return dict(tidy(w) or {}, genres=_genres(w))
        except Exception:  # noqa: BLE001 — one film short until the next gathering
            return None
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        works = [w for w in pool.map(one, [s for s in index if s not in listed]) if w and w.get("tags")]
    seen["movie"].update({w["slug"]: w["poster"] for w in works if w.get("poster")})
    path = _gathered_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".part", "w") as f:
            json.dump({"at": time.time(), "works": works, "posters": seen}, f)
        os.replace(path + ".part", path)
    except OSError:
        return False
    return True


def gather_soon():
    """Behind the page being asked for, once a day: no page waits half a minute for its last titles.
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


# ---- what Plex has, for what VidAngel does not know ----
#
# MEASURED 2026-12-29: of 786 film folders VidAngel rates 323 and Plex 783. Its lists of films and shows are 2.5 MB
# and take Plex 0.6 to 2.6 s, so once an hour is no load; no page asks for them or waits (server.start_reading_ratings).

def _ask_plex(base, token, path):
    # In a header: an address turns up in error messages.
    with urllib.request.urlopen(urllib.request.Request(base.rstrip("/") + path, headers={"X-Plex-Token": token}), timeout=TIMEOUT) as r:
        return ET.fromstring(r.read())


def plex_titles(ask):
    """{"movie": [{"title", "year", "rating", "thumb", "edition"}], "show": [...]}: every title Plex has. `ask(path)`
    gives the answer's XML; raises when one library does not answer, for half an answer would stand for an hour."""
    out = {k: [] for k in KINDS}
    for lib in ask("/library/sections").iter("Directory"):
        if lib.get("type") in KINDS and not (lib.get("agent") or "").endswith(".none"):     # home videos and the like
            of = "/library/sections/%s/all?type=%d&excludeElements=Media,Genre,Director,Writer,Country,Role,Collection,Image,Guid,Rating&excludeFields=summary" % (
                lib.get("key"), KINDS.index(lib.get("type")) + 1)
            out[lib.get("type")] += [{"title": t.get("title"), "year": int(t.get("year")) if (t.get("year") or "").isdigit() else None, "rating": t.get("contentRating"),
                                      "thumb": t.get("thumb"), "edition": t.get("editionTitle")} for t in ask(of) if t.get("title")]
    return out


def plex_rated(path):
    """What the last answer was, from the file `path`: {"at", "movie", "show"}, empty before the first."""
    try:
        with open(path) as f:
            d = json.load(f)
        if all(isinstance(d[k], list) for k in KINDS) and isinstance(d["at"], (int, float)):
            return d
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return {"at": 0, "movie": [], "show": []}


def read_plex(path, now=None, ask=None):
    """Seconds until Plex is to be asked again. It is asked when the answer in `path` is an hour old or in the form of
    before; no answer, or an empty one, leaves the last standing."""
    now = time.time() if now is None else now
    held = plex_rated(path)
    old = now - held["at"]
    if 0 <= old < PLEX_S and held.get("form") == PLEX_FORM:
        return PLEX_S - old
    try:
        if ask is None:
            base, token = cast._config()
            if not (base and token):
                return PLEX_RETRY_S

            def ask(p):
                return _ask_plex(base, token, p)
        got = plex_titles(ask)
        if not any(got.values()):
            return PLEX_RETRY_S
        with open(path + ".part", "w") as f:
            json.dump(dict(got, at=now, form=PLEX_FORM), f)
        os.replace(path + ".part", path)
    except Exception:  # noqa: BLE001 - Plex away, or an answer that is none: nothing more is left out than before
        return PLEX_RETRY_S
    return PLEX_S


def titles(lib, queue, kind=None, genre=None, order=None, ratings=None, offset=0, want=PAGE):
    """One page of VidAngel's title list, of the `ratings` that are on (`switched`). Anything its API does not offer
    is left out of the question.

    VidAngel is asked for those ratings alone, so a page is full with any of them, and asked on until there are `want`
    titles to show: its "TV-Y/TV-Y7" is two of our groups. Asked by rating it leaves out what has none (MEASURED
    2026-12-29: 60 of the 183 titles with "NR" or nothing): those come from our copy and stand with R. `next` is the
    place in ITS list where the next page begins, so nothing is missed."""
    on = switched(ratings)
    try:
        offset = max(0, int(offset))
    except (TypeError, ValueError):
        offset = 0
    try:
        offers = offered()
        order = order if order in [o["value"] for o in offers["orders"]] else "-popularity"
        # One more than a page: whether there is a next one, and in a list by name where it begins.
        q = {"limit": PAGE + 1, "order_by": order}
        if kind in KINDS:
            q["type"] = kind
        genre = next((g for g in offers["genres"] if g["value"] == genre), None)
        if genre:
            q["genre"] = genre["value"]
        chosen = [r["value"] for r in offers["ratings"] if {group_of(n) for n in r["name"].split("/")} & set(on)]
        if chosen and len(on) < len(GROUPS):
            q["maturities"] = ",".join(chosen)
    except Exception as exc:  # noqa: BLE001
        return _failed(exc)
    if not on:
        return {"ok": True, "works": [], "more": False, "next": offset, "stopped": False, "offers": offers}
    at, came, works, first, after, more, stopped = offset, [], [], None, None, True, False
    while more and len(works) < want:
        query = urllib.parse.urlencode(sorted(dict(q, offset=at).items()))
        try:
            answer = _get(vidangel.BASE + "content/v2/works/?" + query, "list-" + query, LIST_S)
        except Exception as exc:  # noqa: BLE001
            if not works:
                return _failed(exc)
            break                   # what came is a page, and the next one begins with what did not
        # Past where VidAngel stops, what it answers was on the pages before: only what is new is
        # kept, and the list ends there. Without this it went round its last page for ever.
        begun = _began(answer, at, PAGE + 1)
        got = _results(answer)[at - begun:]
        before = len(usable(came))
        came += got[:PAGE]
        if at == offset:
            first = got[0]["title"] if offset and got else None
        elif len(usable(came)) == before:       # the same titles once more: that was its end
            more = False
            break
        more, stopped, after = len(got) > PAGE, begun < at, got[PAGE]["title"] if len(got) > PAGE else None
        works = [w for w in usable(came) if group_of(w["rating"]) in on]
        at += PAGE
    page = _marked(works, lib, queue)
    here = {(w["type"], w["slug"]) for w in page}
    rest = [w for w in _unlisted(lib, queue, kind, genre["name"] if genre else None, on, "maturities" in q) if (w["type"], w["slug"]) not in here]
    if order in ("title", "-title"):
        page = _woven(page, rest, first, after if more else None, order == "-title")
    elif not more:
        page += rest
    return {"ok": True, "works": page, "more": more, "next": at, "stopped": stopped, "offers": offers}


def _by_number(ids, lib, queue):
    """The titles with these numbers, marked and in this order. A number that is an episode's, or no
    title's, or was not answered for, is left out."""
    def one(i):
        try:
            return tidy(_get(vidangel.BASE + "content/v2/works/%d/" % i, "work-%d" % i, RECORD_S)) or {}
        except Exception:  # noqa: BLE001 — left out
            return None
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        got = list(pool.map(one, ids))
    works = _marked([w for w in got if w], lib, queue)
    for w in works:
        if w["type"] == "movie" and not w["tags"] and w["status"] != "queued":
            w["status"] = "unmarked"
    return works


def _numbers(text):
    return list(dict.fromkeys(int(i) for i in str(text or "").split(",") if re.match(r"^\d{1,12}$", i)))[:THESE]


def related(item_id, lib, queue):
    """VidAngel's "More Like This" for one title, those that can be processed and are `shown`."""
    of = _numbers(item_id)
    if len(of) != 1:
        return {"ok": False, "reason": "not a title"}
    try:
        got = _results(_get(vidangel.BASE + "content/recommends/public/%d/" % of[0], "related-%d" % of[0], TITLE_S))
    except urllib.error.HTTPError as exc:
        if exc.code not in (400, 404, 410):
            return _failed(exc)
        got = []                # one that was dropped is like nothing over there
    except Exception as exc:  # noqa: BLE001
        return _failed(exc)
    works = _by_number(_numbers(",".join(str(r.get("id")) for r in got if isinstance(r, dict))), lib, queue)
    return {"ok": True, "works": [w for w in shown(works) if w["status"] != "unmarked"]}


def filters(item_id):
    """What VidAngel marks in one film or one episode, heading by heading in its order, with its
    names and icons, and where: `mute` the seconds a word or a sound goes, `black` the stretches of
    black screen, both in VidAngel's own time. Only what Expurgate filters (plan.group_of), so a
    heading like Credits & Extras is not among them."""
    of = _numbers(item_id)
    if len(of) != 1:
        return {"ok": False, "reason": "not a title"}
    p = trouble = None
    try:
        s = _get(vidangel.url_summary(of[0]), "summary-%d" % of[0], TITLE_S)
        tag_set = s.get("tag_set_id") if isinstance(s, dict) else None
        p = _get(vidangel.url_preview(tag_set), "preview-%s" % tag_set, TITLE_S) if tag_set else None
    except Exception as exc:  # noqa: BLE001 — our copy may have it
        trouble = exc
    if not (isinstance(p, dict) and p.get("tags")):
        p = vabackup.list_of(_copy(), of[0])
    if p is None:
        return _failed(trouble) if trouble else {"ok": True, "runtime": None, "tiles": []}
    icons = {c.get("display_title"): _web(c.get("icon_url")) for c in (p or {}).get("categories") or [] if isinstance(c, dict)}
    order, tiles = list(icons), {}
    for t in vidangel.extract_tags(p):
        g = plan.group_of(t)
        if g is None:
            continue
        row = tiles.setdefault(g["root"], {"name": g["root"], "icon": icons.get(g["root"]), "count": 0, "mute": [], "black": []})
        row["count"] += 1
        a, b = min(t["start"], t["end"]), max(t["start"], t["end"])
        if g["kind"] == "scene":
            row["black"].append([a, b + slotfit.SLOT_S])
        else:
            row["mute"].append(a)
    return {"ok": True, "runtime": _num(p.get("runtime")),
            "tiles": sorted(tiles.values(), key=lambda r: order.index(r["name"]) if r["name"] in order else len(order))}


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
                                   "find-" + vidangel.normalize_title(query), LIST_S)))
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
    # What was dropped is in no index over there: by its title, films and shows.
    seen |= {w["slug"] for w in extra}
    gone = {"%s-%d" % (vidangel.slugify(w["title"]), n): w for n, w in enumerate(w for k in KINDS for w in vabackup.dropped(_copy(), k))}
    extra += [w for s in _by_address(vidangel.slugify(query), gone)[:12] for w in usable([gone[s]]) if w["slug"] not in seen]
    works = sorted(got + extra, key=lambda w: vidangel.match_key(w["title"]) != want)
    if trouble and not works:
        return _failed(trouble)
    return {"ok": True, "works": _marked(works, lib, queue)}


def _genres(w):
    return [g for g in (w or {}).get("genres") or [] if isinstance(g, str)]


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
        return {"ok": False, "reason": "There is no such title"}
    cast = [c for c in w.get("cast") or [] if isinstance(c, dict) and isinstance(c.get("actor"), str)]
    score = ((w.get("scores") or {}).get("tmdb") or {}).get("percent_human")
    t.update(mark(t, lib, queue), description=w.get("description") or "", backdrop=_web(w.get("backdrop_url")),
             logo=_web(w.get("title_logo")), tagline=w.get("tagline") or "", rating_reason=w.get("rating_description") or "",
             score=score if isinstance(score, str) else None, trailer=_web(w.get("trailer")),
             cast=[{"actor": c["actor"], "character": c.get("character") or ""} for c in cast[:12]],
             runtime=_num(w.get("runtime")), genres=_genres(w), seasons=None, files=None)
    if kind == "movie":
        if not t["tags"] and t["status"] != "queued":
            t["status"] = "unmarked"
        if t["status"] == "here":
            _with_files(t, files)
    else:
        t["seasons"] = _seasons(w, t, queue, episodes)
    return {"ok": True, "title": t}


def _with_files(t, files):
    """The film's own files, which are what the queue takes: the listing knows the folder alone."""
    if t["path"].lower().endswith(VIDEO):
        t["files"] = [{"name": transfer.display_name(t["path"].rsplit("/", 1)[-1]), "path": t["path"], "size": 0}]
        return
    rows = files(t["path"]) if files else None
    if rows is None:
        return
    t["files"] = originals(rows)
    if not t["files"]:
        t.update(status="away", path=None)      # a folder waiting for its film


def _placed(show, files):
    """PURE. ({episode id: path}, {episode id: path}) for a show's files on the NAS (series.list_episodes): the file of each
    episode, and every episode that lies in a file with several. A file has the episode whose title its name says; one that
    goes by its number gets what is left, never an episode another file has (vidangel.find_episode)."""
    import series
    rows = []
    for f in files:
        said = series.title_in(f.get("name") or (f.get("path") or "").rsplit("/", 1)[-1])
        rows.append((f, said, vidangel.find_episode(show, None, f.get("ep"), said, titled=True)))
    placed, shared, first = {}, {}, []
    for by_title in (True, False):
        for f, said, ep in rows:
            if (ep is not None) != by_title:
                continue
            ep = ep or vidangel.find_episode(show, None, f.get("ep"), said)
            if ep is not None and ep.get("id") not in placed:
                placed[ep.get("id")] = f.get("path")
                first.append((f, ep))
    for f, ep in first:
        holds = f.get("holds") or []
        for n, held in enumerate(holds if len(holds) > 1 else []):
            also = vidangel.find_episode(show, None, "%sE%02d" % (held.split("E")[0], (_num(ep.get("episode_number")) or 0) + n))
            if also is not None and placed.get(also.get("id")) in (None, f.get("path")):
                shared[also.get("id")] = f.get("path")
    return placed, shared


def _seasons(w, t, queue, episodes):
    """A show's seasons, each episode with its own mark and, when it is on the NAS, its file. Two
    episodes in one file are "shared": here, and not to be filtered (vidalign.SEVERAL_EPISODES)."""
    files, shared = {} if t["status"] == "away" else None, {}
    if t["status"] == "here" and episodes:
        got = episodes(t["path"].rsplit("/", 1)[-1])
        files, shared = (None, {}) if got is None else _placed(w, got)
    out = []
    for s in w.get("seasons") or []:
        rows = []
        for e in (s or {}).get("episodes") or []:
            n, season = _num(e.get("episode_number")), _num(e.get("season_number"))
            if n is None:
                continue
            season = _num(s.get("number")) if season is None else season
            ep = e.get("id")
            path = (files or {}).get(ep)
            status = ("queued" if path in queue else "here") if path else (None if files is None else "away")
            path = _queued_as(queue, path) if status == "queued" else path
            if status in ("here", "away") and shared.get(ep) and path in (None, shared[ep]) and not (
                    path and vidangel.is_double(e.get("runtime"), vidangel.usual_runtime(w, season))):
                status, path = "shared", None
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
    """{"at", "movies", "shows", "unsure", "error", "folders"}: the titles in the film and show folders, read
    again once they are LIBRARY_S old (RETRY_S after a failure), kept in the file `path`. A folder that was not
    among them the last time (chosen in Settings just now) is read at once, on its own. "folders" is
    {folder: {"titles": how many or None, "away": it did not answer the last time}}.

    `listing(roots)` answers {root: [(name, is_dir)] or None for a volume that did not answer}, and
    raises when the NAS is not there at all. A volume that does not answer keeps what it had; one
    that never has makes every "not here" of its kind a guess, and `unsure` names the kind; so does a kind
    no folder is chosen for."""
    now = time.time() if now is None else now
    try:
        with open(path) as f:
            held = json.load(f)
        if not isinstance(held.get("roots"), dict):
            raise ValueError("not a library file")
    except (OSError, ValueError, AttributeError):
        held = {"at": None, "tried": None, "roots": {}, "error": None}
    roots = list(movie_roots) + list(show_roots)
    tried, asked = held.get("tried"), held.get("asked") or []
    old = tried is None or not asked or not 0 <= now - tried <= (RETRY_S if held.get("error") else LIBRARY_S)
    due = roots if old else [r for r in roots if r not in asked]
    if due:
        held["asked"] = roots
        held["roots"] = {r: names for r, names in held["roots"].items() if r in roots}
        if old:
            held["tried"] = now
        try:
            away = [r for r in held.get("away") or [] if r in roots and r not in due]
            for root, rows in listing(due).items():
                if rows is None:
                    away.append(root)
                else:
                    held["roots"][root] = sorted(n for n, _dir in rows if not folders.hidden(n))
            held.update(at=now if old else held.get("at"), error=None, away=away)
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
    unsure = [k for k, of in (("movie", movie_roots), ("show", show_roots)) if not of or any(r not in held["roots"] for r in of)]
    return {"at": held.get("at"), "error": held.get("error"), "unsure": unsure,
            "movies": entries(movie_roots), "shows": entries(show_roots),
            "folders": {r: {"titles": len(held["roots"][r]) if r in held["roots"] else None,
                            "away": bool(held.get("error")) or r in (held.get("away") or [])} for r in roots}}
