"""engine/series.py — TV shows alongside movies, ported from Visionary's series.py.

Expurgate queues ONE FILE PER ITEM (the worklist's remote_path), so unlike Visionary there is
no synthesized download path here and no episode_dirs learning: the episode's exact path IS
its retrieval and its send-back location (runners.py uploads to os.path.dirname(remote_path)),
which is the very thing that made Visionary need a learned {basename: dir} map — season
folders are not reliably named "S01" (live-caught 2026-07-30, the first non-`SNN` show).
What IS ported whole is everything about READING a show: the episode regexes, the ordering
rules, the featurette rules, the per-volume series→root map, and the strict recursive walk
that never mistakes an unreadable folder for an empty one.

Pure logic (parsing + queue) is unit-tested. The FTP glue mirrors transfer.py's own shape:
one connect per call, errors returned as None/[] rather than raised.
"""
from __future__ import annotations
import ftplib
import os
import re

import transfer
import worklist

# Any container ffmpeg can decode is fine here too — the engine re-encodes to a CFR
# intermediate first, so accept every common video input, not just what the library mostly holds.
_VID = (".mp4", ".mkv", ".mov", ".m4v", ".ts", ".m2ts", ".mts", ".avi", ".wmv",
        ".webm", ".mpg", ".mpeg", ".vob", ".flv", ".ogv", ".m2v", ".divx", ".mpv")
# SxxExx first, then the '9x01' convention ("The Office - 9x01 - New Guys.mkv"). The 9x01
# pattern is word-bounded on BOTH numbers so resolution tokens (1920x1080) can never match,
# and it is checked AFTER SxxExx so "S09E01" is never re-read as 09x01 (Visionary's order).
# "S02 E06" and "S01.E03" are how seven shows of the library are named (2026-12-29: 414 files the list left
# out; over all 11,175 names no other answer changed).
_EP = re.compile(r"[sS](\d{1,2})[ ._-]{0,3}[eE](\d{1,3})")
_EPX = re.compile(r"\b(\d{1,2})x(\d{2,3})\b")
# What follows an episode's number when the file holds the next one too: "S05E01-E02", "S01E01E02",
# "S07E18-19", "1x01-02". A title's own number is not one ("S05E09 - 99", "S01E14 - 13"). MEASURED
# 2026-12-28 on Adam's 9,018 episodes: 175 files of 12 shows, all doubles, and none missed.
_MORE = re.compile(r"(?:[ ._]*[-&+]?[ ._]*(?:[sS]\d{1,2})?[eE]|-(?:\d{1,2}x)?)(\d{1,3})(?=$|[^0-9A-Za-z]|[eE]\d)")
# "Show Name (1994)" — the library convention, and the one parse_path leans on for a title+year.
_TITLE_YEAR = re.compile(r"^(.+?)\s*\((\d{4})\)\s*$")
# A folder that is carrying a season number, not a show name. Real libraries carry "Season 1",
# "S01", and even "Arrested Development Season 2 S02 1080p BluRay x264-BiA" — the last one is a
# SEASON folder by any reading, but its name still holds the title+season, so the folder-shape
# test only screens the bare season folders out of parse_path's title search.
_SEASON_DIR = re.compile(r"^(?:Season\s*(\d+)|S(\d{1,2}))\s*$", re.IGNORECASE)

# Where the TV library lives, same three volumes as Visionary's transfer defaults. Expurgate's
# repo ships NO addresses (transfer._config has no baked-in host either), so these are the
# only defaults this module holds, and ~/.expurgate/config.json "tv_roots" replaces them.
DEFAULT_TV_ROOTS = ["/Media/TV-Shows", "/MediaVolume2/TV-Shows", "/MediaVolume3/TV-Shows"]


def tv_roots():
    """The configured TV roots, in volume order. A bad config value (non-list, empty, non-str
    entries) falls back to the defaults rather than listing nothing silently."""
    cfg = transfer._config()
    roots = cfg.get("tv_roots") if isinstance(cfg, dict) else None
    if isinstance(roots, list) and roots and all(isinstance(r, str) and r.strip() for r in roots):
        return [r.strip().rstrip("/") for r in roots]
    return list(DEFAULT_TV_ROOTS)


# ---- pure logic (unit-tested) ---------------------------------------------

def held_in(name):
    """PURE. The episodes a file's name says it holds, first to last: ["S05E01", "S05E02"]. Nearly
    always one; [] when the name has no episode in it."""
    m = _EP.search(name or "") or _EPX.search(name or "")
    if not m:
        return []
    season, first = int(m.group(1)), int(m.group(2))
    last, more = first, _MORE.match(name, m.end())
    while more and 0 < int(more.group(1)) - last < 10:
        last = int(more.group(1))
        more = _MORE.match(name, more.end())
    return ["S%02dE%02d" % (season, n) for n in range(first, last + 1)]


# Where an episode's title ends in a file's name: at a bracket that is no part's number, or at the first word about the copy.
_TITLE_END = re.compile(r"[\[{]|\((?!\s*(?i:part\s*)?(?:\d|[iIvV]{1,3})\s*\))|\bWEB\b|\bNF\b|\bDV\b|(?i:\b(?:\d{3,4}[pi]|[48]k|uhd|hdr\w*"
                        r"|web[ -]?(?:dl|rip)|blu-?ray|b[dr]rip|dvd\w*|hdtv|remux|proper|repack|amzn|dsnp|hmax|x ?26[45]|h ?26[45]|hevc|10bit)\b)")


def title_in(name):
    """PURE. The episode's own title as its file's name has it, between the number and the copy's marks, or ""."""
    name = os.path.splitext(name or "")[0]
    m = _EP.search(name) or _EPX.search(name)
    if not m:
        return ""
    end, more = m.end(), _MORE.match(name, m.end())
    while more:
        end, more = more.end(), _MORE.match(name, more.end())
    rest = re.sub(r"[._]", " ", name[end:])
    stop = _TITLE_END.search(rest)
    return (rest[:stop.start()] if stop else rest).strip(" -")


def parse_episodes(names):
    """Video basenames in a series dir -> ordered list of {"ep": "S02E11", "name": basename}.
    SxxExx keys are zero-padded so they sort numerically (E2 before E10) — Visionary's rule.
    Files without an episode pattern are skipped, not guessed at: a folder's contents that
    match nothing are not episodes. Nor is an edition made here: it lies beside its episode under
    the same number, and the first file of a number is the one that is kept."""
    eps = {}
    for n in names or []:
        if not n.lower().endswith(_VID) or worklist.made_here(n):
            continue
        m = _EP.search(n) or _EPX.search(n)
        if not m:
            continue
        key = "S%02dE%02d" % (int(m.group(1)), int(m.group(2)))
        # First file wins an episode key (same episode on two volumes: keep the first listed)
        eps.setdefault(key, {"ep": key, "name": n})
    return [eps[k] for k in sorted(eps)]


def is_featurette(ep_key):
    """Season 00 = specials / featurettes / behind-the-scenes. They are real, correctly-named
    SxxExx files — and because "S00" sorts BEFORE "S01" they would otherwise come FIRST, which
    is never what anyone wants (Visionary's Lost "Missing Pieces", decided 2026-09-05:
    specials sort LAST, not by choice)."""
    return str(ep_key or "").upper().startswith("S00")


def build_queue(names):
    """The episode order for a series: numeric, featurettes last (stable sort, so numeric
    order survives inside each group). No dv_map/watched_map here — Expurgate has no Plex
    watched state and its editions, not probes, say what is done; the worklist's own order
    is the queue."""
    eps = parse_episodes(names)
    remaining = [e for e in eps if not is_featurette(e["ep"])]
    remaining.sort(key=lambda e: 1 if is_featurette(e["ep"]) else 0)
    specials = [e for e in eps if is_featurette(e["ep"])]
    ordered = remaining + specials
    return {
        "next": ordered[0] if ordered else None,
        "remaining": [e["ep"] for e in ordered],
        "remaining_items": [{"ep": e["ep"], "name": e["name"]} for e in ordered],
        "remaining_count": len(ordered),
        "featurette_count": len(specials),
    }


def parse_path(path):
    """PURE. An episode file path (FTP remote OR local mirror — the shape is identical) ->
    {"show", "year", "season", "ep", "basename", "several"}, or None if the path names no episode.
    `several`: the file holds the episode after it too (held_in).

    vidalign's title_year_from_path reads "Movie (2015).mkv" and fails on episode paths, so
    this is the episode-shaped sibling: the episode pattern comes from the FILENAME (or, failing
    that, a season folder is a signal, not the number), and the show name+year come from the
    nearest parent that carries "(YYYY)", else the nearest parent that is not a season folder.
    """
    parts = [p for p in re.split(r"[/\\]+", str(path or "")) if p]
    if not parts:
        return None
    fname, parents = parts[-1], parts[:-1]
    if not fname.lower().endswith(_VID):
        return None
    m = _EP.search(fname) or _EPX.search(fname)
    season = ep = None
    if m:
        season, epnum = int(m.group(1)), int(m.group(2))
        ep = "S%02dE%02d" % (season, epnum)
    # A season folder may carry the number when the filename does not ("Series/Season 3/one.mkv")
    if season is None:
        for comp in reversed(parents):
            sm = _EP.search(comp) or _SEASON_DIR.search(comp)
            if sm:
                # _EP carries the number in group(1); _SEASON_DIR's two alternatives do not
                # share a group, so take whichever alternative matched.
                season = int(next(g for g in sm.groups() if g is not None))
                break
    show = year = None
    for comp in reversed(parents):
        tm = _TITLE_YEAR.match(comp)
        if tm:
            show, year = tm.group(1).strip(), int(tm.group(2))
            break
    if show is None and m:
        # THE FILENAME BEFORE ANY FOLDER (review 2026-12-27). The scan runs on the LOCAL copy,
        # which sits flat in the scratch folder: ".../expurgate-scratch/in/Mad Men (2007) -
        # S01E01 - ....mkv". No parent carries the year there, so the old fallback named the show
        # after the folder — "in" — and every episode scanned locally missed VidAngel. What the
        # file itself says before its episode code is the show.
        lead = re.sub(r"[\s._\-]+$", "", fname[:m.start()])
        tm = _TITLE_YEAR.match(lead)
        if tm:
            show, year = tm.group(1).strip(), int(tm.group(2))
        elif lead.strip():
            show = lead.strip()
    if show is None:
        for comp in reversed(parents):
            if _SEASON_DIR.search(comp):
                continue
            show = comp.strip()
            break
    # No episode AND no season anywhere means this is not TV: "Dune (2021)/Dune (2021).mkv"
    # is a MOVIE under a year folder, and vidalign's own parser already handles it — answering
    # with show/year but no episode would hand vidalign a half-answer it cannot use.
    if ep is None and season is None:
        return None
    return {"show": show, "year": year, "season": season, "ep": ep, "basename": fname,
            "several": len(held_in(fname)) > 1}


# ---- NAS listing (FTP glue) -------------------------------------------------

# Which volume each show lives on: {series dir name: FTP TV root}. REBUILT each successful
# list pass rather than setdefault-forever: Visionary's map never corrected a stale entry, so a
# show MOVED between volumes (or one cached from a pass where its real volume failed) kept a
# wrong root permanently — the walk found nothing and every listing said "no episodes" until a
# restart (live-caught 2026-08-01 on Lost (2004), after it moved to MediaVolume3).
_SERIES_ROOTS = {}
# The TV roots that did not answer the last time they were listed. Their shows are not gone.
UNREAD = []


def list_series(*, timeout=20):
    """Series dir names across EVERY TV root, de-duplicated; [] if unreachable. Records each
    show's volume in _SERIES_ROOTS (first root wins a name collision)."""
    global _SERIES_ROOTS, UNREAD
    try:
        ftp = transfer.connect(timeout=timeout)
    except ftplib.all_errors:
        UNREAD = tv_roots()
        return []
    try:
        fresh, unread = {}, []
        for root in tv_roots():
            try:
                for name, _size, is_dir in transfer.ftp_listdir_typed(ftp, root):
                    if not name.startswith("."):
                        fresh.setdefault(name, root)
            except ftplib.all_errors:
                unread.append(root)      # keep what we knew for THAT volume
                continue
        UNREAD = unread
        if fresh:
            # A root that failed to list keeps its old entries only when SOME root answered;
            # this pass always wins over stale data.
            merged = dict(_SERIES_ROOTS) if unread else {}
            merged.update(fresh)
            _SERIES_ROOTS = merged
        return sorted(_SERIES_ROOTS)
    finally:
        try:
            ftp.quit()
        except ftplib.all_errors:
            pass


def series_root(series):
    """The TV root (volume) a show lives on — cached from list_series, re-listed if unknown,
    defaulting to the first configured root."""
    if series in _SERIES_ROOTS:
        return _SERIES_ROOTS[series]
    list_series()
    return _SERIES_ROOTS.get(series, tv_roots()[0])


def show_path(series):
    return series_root(series).rstrip("/") + "/" + series


def ftp_walk_files(ftp, base, depth=3, strict=False):
    """[(containing_dir, basename)] recursively under an FTP dir (series -> season -> files).
    MLSD where the server has it; an NLST fallback that filters by video extension and
    recurses the rest, because smbftpd may not implement MLSD (Visionary's port, and its
    extension filter: NLST carries no types, so a non-video there is treated as a folder).

    strict=True raises when any listing fails for a reason other than a refusal (5xx) — a
    timeout or dropped connection mid-walk otherwise returned the folders listed so far as if
    they were the whole show, and a queue built from that is silently short."""
    out = []
    if depth < 0:
        return out
    base = base.rstrip("/")
    entries = None
    try:
        entries = [ (n, f) for n, f in ftp.mlsd(base) if n not in (".", "..") ]
    except ftplib.error_perm:
        entries = None
    except ftplib.all_errors:
        if strict:
            raise
        entries = None
    if entries:
        for name, facts in entries:
            t = (facts.get("type") or "").lower()
            if t == "dir":
                out.extend(ftp_walk_files(ftp, base + "/" + name, depth - 1, strict))
            elif t == "file":
                out.append((base, name))
    else:
        try:
            names = ftp.nlst(base)
        except ftplib.error_perm:
            return out            # empty or missing folder: [] from the caller's view
        for name in names:
            name = name.rsplit("/", 1)[-1]
            if name in (".", ".."):
                continue
            if name.lower().endswith(_VID):
                out.append((base, name))
            else:
                out.extend(ftp_walk_files(ftp, base + "/" + name, depth - 1, strict))
    return out


def list_episode_files(series, *, timeout=40):
    """All video basenames under a series dir, recursing into season folders.

    Returns None when the NAS could NOT BE READ, and [] only when the show genuinely has no
    files. That distinction is load-bearing (Visionary's, kept whole): an unreachable NAS used
    to answer [], which every caller reads as "no episodes", and a browse UI built on that
    renders an empty show during the exact moments FTP is least likely to answer (a just-woken
    machine, a VPN rekeying)."""
    root = series_root(series)      # resolve the volume first (may re-list on its own connection)
    if series not in _SERIES_ROOTS and UNREAD:
        return None                 # it may be on the volume that did not answer
    try:
        ftp = transfer.connect(timeout=timeout)
    except ftplib.all_errors:
        return None
    try:
        pairs = ftp_walk_files(ftp, root.rstrip("/") + "/" + series, depth=3, strict=True)
        return [name for _d, name in pairs]
    except ftplib.all_errors:
        return None
    finally:
        try:
            ftp.quit()
        except ftplib.all_errors:
            pass


def list_episodes(series, *, timeout=40):
    """The browse rows for a show: [{"ep", "name", "path", "holds"}] with path the FULL remote file
    path (what the worklist queues) and `holds` every episode in it, episode-ordered. None when the NAS could not be read, [] when
    the show is genuinely empty."""
    names = list_episode_files(series, timeout=timeout)
    if names is None:
        return None
    root = series_root(series).rstrip("/") + "/" + series
    rows = []
    for e in parse_episodes(names):
        rows.append({"ep": e["ep"], "name": e["name"], "holds": held_in(e["name"])})
    # The path needs the file's REAL directory, which parse_episodes threw away: walk once more
    # with dirs (cheap — the MLSD entries are already known to the server) and pair them back.
    try:
        ftp = transfer.connect(timeout=timeout)
    except ftplib.all_errors:
        return None
    try:
        pairs = ftp_walk_files(ftp, root, depth=3, strict=True)
    except ftplib.all_errors:
        return None
    finally:
        try:
            ftp.quit()
        except ftplib.all_errors:
            pass
    by_name = {n: d for d, n in pairs}
    for r in rows:
        d = by_name.get(r["name"])
        r["path"] = (d.rstrip("/") + "/" if d else root + "/") + r["name"]
    return rows


def episode_queue(series, *, timeout=40):
    """build_queue over a live listing, or None when the NAS could not be read — never a
    queue built from an unreadable show (that reads as "finished" and gets cached as such)."""
    names = list_episode_files(series, timeout=timeout)
    if names is None:
        return None
    return build_queue(names)