"""engine/vabackup.py — VidAngel's lists, kept here as well.

- A film's or an episode's list is read from this copy first (vidangel.timeline_for, since 2026-12-29;
  for a day it was the other way round). VidAngel is asked only for what the copy does not have, and
  once a day for what is new or changed there. So no film waits for VidAngel, and a title it dropped
  is as ready to be made as any other.
- Kept: every film and every show on its site map with every list it has. Not kept, asked for live as
  before: pictures, search, the pages.
- The lists are VidAngel's work: the folder lies outside this repo and none of it may ever go in here.

HOW IT ASKS. One question at a time and at most one a second, what he owns first. A busy or silent
VidAngel is left alone for longer each time. A "no entry" (401, 403) ends it for good and is said on
the page: nothing here looks for another way in. What was fetched is never fetched again, so a round
that was cut off goes on where it stood. After the first round it looks once a day, and asks only for
what the site map says is new or changed. THE FIRST FILL IS NEVER THE ENGINE'S OWN: with nothing here
it waits until a filled folder is put in its place, index.json last, and goes on from there.

AN EPISODE IS ASKED FOR ONCE, a film four times: there are forty thousand episodes. Its tag set holds all
the preview has but the length, which is in the show's record, and the headings, which are the same
for every title (MEASURED 2026-12-29 on 316 lists: not one entry read differently): `tree` keeps them.
What a summary alone can tell is a list the record does not offer, for a newer copy of the title. So
it is asked for every episode in the library, and elsewhere once a season (Backup.show).

ON DISK, in ~/.expurgate/vidangel-backup/: one folder a kind (movie, summary, preview, tagset, show),
one answer a file, as it came, gzipped, named by VidAngel's own id; tree/categories, the headings of
every preview together; and index.json, which finds a title by name, year and length. Ids stay the
same; the slug in a title's address does not."""
from __future__ import annotations

import gzip
import http.client
import io
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
import zlib

import vidangel

FOLDER = "vidangel-backup"
INCOMING = "incoming"
OURS = 10 ** 9                   # above every number of VidAngel's: a show it names no more gets one from here (adopt)
GAP_S = 1.0                      # between two questions
WAITS = (30.0, 60.0, 120.0)      # before one question is put again
AWAY_S = 3600.0                  # when nobody answers at all
EMPTY_S = 60.0                   # between two looks for a filled folder
IN_A_ROW = 3                     # titles unanswered in a row before that is what it is
ROUND_S = 86400.0
SAVE_S = 120.0                   # the index is written this often: at most this much is asked again


class Refused(Exception):
    """VidAngel said no entry. Never retried."""


class Gone(Exception):
    """VidAngel answered: there is no such thing."""


class NoAnswer(Exception):
    """This question was put several times and not answered."""


class Away(Exception):
    """Several titles in a row were not answered: VidAngel or the network is away."""


def beside(cache_dir):
    """PURE. Where the copy of a cache's VidAngel lies: beside it."""
    return os.path.join(os.path.dirname(os.path.abspath(cache_dir)), FOLDER)


# ---- the folder ---------------------------------------------------------------------------------

class Store:
    def __init__(self, root):
        self.root = root

    def path(self, kind, key):
        return os.path.join(self.root, kind, re.sub(r"[^0-9A-Za-z_-]", "_", str(key)) + ".json.gz")

    def kept(self, kind):
        """The ids there is an answer of."""
        try:
            return sorted(f[:-8] for f in os.listdir(os.path.join(self.root, kind)) if f.endswith(".json.gz"))
        except OSError:
            return []

    def has(self, kind, key):
        return os.path.exists(self.path(kind, key))

    def read(self, kind, key):
        """The kept answer, or None: not there, or not whole."""
        try:
            with gzip.open(self.path(kind, key), "rb") as f:
                return json.loads(f.read().decode("utf-8", "replace"))
        except (OSError, EOFError, ValueError, zlib.error):
            return None

    def write(self, kind, key, raw):
        """The same answer is the same file, to the byte: no time in it, and one packed by another
        machine's zlib is left as it is. The folder is backed up by what changed in it."""
        path = self.path(kind, key)
        try:
            with gzip.open(path, "rb") as f:
                if f.read() == raw:
                    return
        except (OSError, EOFError, zlib.error):
            pass
        packed = io.BytesIO()
        with gzip.GzipFile(filename="", mode="wb", compresslevel=6, fileobj=packed, mtime=0) as f:
            f.write(raw)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".part", "wb") as f:
            f.write(packed.getvalue())
        os.replace(path + ".part", path)

    def index(self):
        try:
            with open(os.path.join(self.root, "index.json")) as f:
                got = json.load(f)
        except (OSError, ValueError):
            got = None
        got = got if isinstance(got, dict) else {}
        for k in ("films", "shows", "empty", "round"):
            if not isinstance(got.get(k), dict):
                got[k] = {}
        return got

    def save_index(self, index):
        os.makedirs(self.root, exist_ok=True)
        path = os.path.join(self.root, "index.json")
        with open(path + ".part", "w") as f:
            json.dump(index, f)
        os.replace(path + ".part", path)


# ---- what an answer holds -----------------------------------------------------------------------

def record(answer):
    """PURE. The title in an answer: asked for by slug it is the first of `results`."""
    if isinstance(answer, dict) and isinstance(answer.get("results"), list):
        answer = answer["results"][0] if answer["results"] else None
    return answer if isinstance(answer, dict) and answer.get("id") is not None else None


def lists_of(offerings, summary=None):
    """PURE. Every list a title has, each once: the one VidAngel's summary names first, then one a
    recording. A film has several when services stream different cuts (Terminator 2: two), and Drive
    has no offering at all, only the summary's. With no summary the newest comes first: that is the one
    a summary names (MEASURED 2026-12-29: 55 of 61 titles with several)."""
    out, seen = [], set()
    offered = [o for o in offerings or [] if isinstance(o, dict)]
    if not (summary or {}).get("tag_set_id"):
        offered.sort(key=lambda o: -(o.get("tag_set_id") or 0))
    rows = [dict(summary or {}, recording_id=None, catalog_id=None)] + offered
    for o in rows:
        tid = o.get("tag_set_id")
        if tid and tid not in seen:
            seen.add(tid)
            out.append({"tag_set_id": tid, "recording_id": o.get("recording_id"),
                        "catalog_id": o.get("catalog_id")})
    named = {o.get("tag_set_id"): o for o in reversed(rows[1:])}
    for row in out:
        for k in ("recording_id", "catalog_id"):
            row[k] = row[k] or (named.get(row["tag_set_id"]) or {}).get(k)
    return out


def merged(had, now):
    """PURE. The lists of a title: what VidAngel names today, then what it no longer does."""
    today = {r["tag_set_id"] for r in now}
    kept = {r["tag_set_id"]: r for r in had or []}
    return [dict(kept.get(r["tag_set_id"]) or {}, **r) for r in now] + \
        [r for r in had or [] if r["tag_set_id"] not in today]


def grown(tree, preview):
    """PURE. The headings known so far with what this preview adds: {"categories": as in a preview, less
    the counts; "loose": the leaves a preview had entries of and no heading for}."""
    cats = {c["id"]: dict(c, child_ids=set(c["child_ids"])) for c in (tree or {}).get("categories") or []}
    for c in preview.get("categories") or []:
        if isinstance(c, dict) and c.get("id") is not None:
            had = cats.setdefault(c["id"], dict({k: v for k, v in c.items() if k != "count"}, child_ids=set()))
            had["child_ids"] |= set(c.get("child_ids") or [])
    leaves = {t.get("category_id") for t in preview.get("tags") or [] if isinstance(t, dict)}
    out = {"categories": [dict(c, child_ids=sorted(c["child_ids"])) for _id, c in sorted(cats.items())]}
    out["loose"] = sorted((set((tree or {}).get("loose") or []) | leaves) - _placed(out) - {None})
    return out


def _placed(tree):
    cats = (tree or {}).get("categories") or []
    return {c["id"] for c in cats} | {x for c in cats for x in c.get("child_ids") or []}


def as_preview(tree, said, runtime=None):
    """PURE. The preview of a list, made of its tag set and the headings known. None when an entry sits
    under a leaf no preview ever had: nothing may guess what it marks."""
    tags = [t for t in (said or {}).get("tags") or [] if isinstance(t, dict)]
    if not tree or not tags or {t.get("category_id") for t in tags} - _placed(tree) - set(tree.get("loose") or []):
        return None
    return {"runtime": runtime, "categories": tree["categories"], "tags": tags}


def site_map(xml):
    """PURE. ({film slug: lastmod}, {show slug: lastmod}) of a site map. A show has a page a season."""
    films, shows = {}, {}
    for kind, slug, at in re.findall(
            r"<loc>[^<]*/(movie|show)/([^/<]+)[^<]*</loc>\s*(?:<lastmod>([^<]*)</lastmod>)?", xml or ""):
        of = films if kind == "movie" else shows
        of[slug] = max(of.get(slug, ""), at)
    return films, shows


def head_key(slug):
    """PURE. A slug's title, spelled for comparing (vidangel.match_key), without the code it ends in."""
    return vidangel.match_key(re.sub(r"-[0-9a-f]{4,7}$", "", slug).replace("-", " "))


def due(slugs, kept, empty):
    """PURE. The slugs to ask for: those not kept, and those the site map says changed since."""
    known = {e.get("slug"): e.get("lastmod") for e in kept.values()}
    known.update(empty)
    return [s for s, at in slugs.items() if known.get(s) is None or known[s] != at]


# ---- asking -------------------------------------------------------------------------------------

def _fetch(url):
    """NOT pure (network). The answer's bytes."""
    req = urllib.request.Request(url, headers={"User-Agent": vidangel.UA})
    with urllib.request.urlopen(req, timeout=vidangel.TIMEOUT) as r:
        return r.read()


class Backup:
    """One round after another, on one thread. `owned()` answers ([film entries], [show entries]) of
    his library (catalog.entry), `tell(kind, fields)` writes a line into the engine's log."""

    def __init__(self, root, owned=lambda: ([], []), tell=lambda kind, fields: None, fetch=_fetch,
                 clock=time.time, wait=None):
        self.store = Store(root)
        self.owned, self.tell, self.fetch, self.clock = owned, tell, fetch, clock
        self.stopping = threading.Event()
        self.wait = wait or self.stopping.wait
        self.index = self.store.index()
        self._asked, self._saved, self._quiet = None, clock(), 0
        self._left = self._tree = None

    # -- one question --

    def ask(self, url):
        """(bytes, what they say). Paced; put again after a wait when nobody answers."""
        for pause in WAITS + (None,):
            if self._asked is not None:
                self.wait(max(0.0, GAP_S - (self.clock() - self._asked)))
            if self.stopping.is_set():
                raise Away("the engine is stopping")
            after = 0.0
            try:
                raw = self.fetch(url)
                said = json.loads(raw.decode("utf-8", "replace")) if not url.endswith(".xml") else raw
                self._quiet = 0
                self.index["round"]["looked"] = self.clock()
                return raw, said
            except urllib.error.HTTPError as exc:
                if exc.code in (401, 403):
                    raise Refused("the answer was %d" % exc.code)
                if exc.code in (400, 404, 410):
                    self._quiet = 0
                    raise Gone(url)
                try:
                    after = min(AWAY_S, float((exc.headers or {}).get("Retry-After") or 0))
                except (TypeError, ValueError):
                    after = 0.0
            except (OSError, ValueError, http.client.HTTPException):
                pass
            finally:
                self._asked = self.clock()
            if pause is not None:
                self.wait(max(pause, after))
        raise NoAnswer(url)

    def _keep(self, kind, key, url):
        """What the answer says, kept. An answer with fewer tags than the kept one has is not a
        better copy of a list, and does not replace it. None = VidAngel has no such thing."""
        try:
            raw, said = self.ask(url)
        except Gone:
            return None
        n = len(said.get("tags") or []) if isinstance(said, dict) else 0
        if kind in ("preview", "tagset"):
            if not n or n < len((self.store.read(kind, key) or {}).get("tags") or []):
                return None
        self.store.write(kind, key, raw)
        if kind == "preview":
            self._learn(said)
        return said

    def _learn(self, preview):
        tree = grown(self.tree(), preview)
        if tree != self._tree:
            self._tree = tree
            self.store.write("tree", "categories", json.dumps(tree).encode())

    def tree(self):
        """The headings of every preview kept. Read off them all once, in a folder filled before
        2026-12-29."""
        if self._tree is None:
            self._tree = self.store.read("tree", "categories")
        if self._tree is None:
            self._tree = {"categories": [], "loose": []}
            for tid in self.store.kept("preview"):
                self._tree = grown(self._tree, self.store.read("preview", tid) or {})
            self.store.write("tree", "categories", json.dumps(self._tree).encode())
        return self._tree

    def _named(self, work):
        eid = str(work["id"])
        return lists_of(work.get("offerings"), self._keep("summary", eid, vidangel.url_summary(eid)))

    def _lists(self, work, had, named=None):
        """The lists of a film or an episode, each fetched once and again when VidAngel counts
        another number of tags. What it no longer names is kept and not asked for. With `named` given
        (an episode's) the tag set alone is asked for, unless a leaf in it is new to us."""
        kinds = ("preview", "tagset") if named is None else ("tagset",)
        named = self._named(work) if named is None else named
        anew = bool(had) and had.get("tag_count") != work.get("tag_count")
        rows = merged(had.get("lists"), named)
        ask = {"preview": vidangel.url_preview, "tagset": vidangel.url_tag_set}
        for row in rows[:len(named)]:
            tid = row["tag_set_id"]
            for kind in kinds:
                if (anew or not self.store.has(kind, tid)) and self._keep(kind, tid, ask[kind](tid)):
                    row.update({"from": "vidangel", "at": self.clock()})
            if "preview" not in kinds and not self.store.has("preview", tid) \
                    and self.store.has("tagset", tid) and not as_preview(self.tree(), self.store.read("tagset", tid)):
                self._keep("preview", tid, vidangel.url_preview(tid))
        return [r for r in rows if self.store.has("preview", r["tag_set_id"]) or self.store.has("tagset", r["tag_set_id"])]

    # -- one title --

    def film(self, slug, lastmod):
        raw, said = self.ask(vidangel.url_movie_by_slug(slug))
        work = record(said)
        if work is None:
            self.index["empty"][slug] = lastmod
            return
        wid = str(work["id"])
        self.store.write("movie", wid, raw)
        rows = self._lists(work, self.index["films"].get(wid) or {})
        self.index["films"][wid] = dict(_facts(work), slug=slug, lastmod=lastmod, lists=rows, at=self.clock())

    def show(self, slug, lastmod, whole=False):
        """`whole`: every episode's summary is asked for, not the first of a season alone. So is the rest
        of a show once one of them names a list its record does not offer."""
        raw, said = self.ask(vidangel.BASE + "content/v2/shows/?slug=" + slug)
        work = record(said)
        if work is None:
            self.index["empty"][slug] = lastmod
            return
        sid = str(work["id"])
        self.store.write("show", sid, raw)
        had = (self.index["shows"].get(sid) or {}).get("episodes") or {}
        episodes = dict(had)
        for season in work.get("seasons") or []:
            sampled = False
            for ep in (season or {}).get("episodes") or []:
                if not isinstance(ep, dict) or not ep.get("tag_count") or ep.get("id") is None:
                    continue
                old = had.get(str(ep["id"])) or {}
                if old.get("lists") and old.get("tag_count") == ep["tag_count"]:
                    continue
                named = offered = lists_of(ep.get("offerings"))
                if whole or not sampled or not offered:
                    named = self._named(ep)
                    sampled = sampled or bool(offered)
                    whole = whole or bool(offered) and len(named) > len(offered)
                episodes[str(ep["id"])] = {"tag_count": ep["tag_count"], "lists": self._lists(ep, old, named)}
        self.index["shows"][sid] = dict(_facts(work), slug=slug, lastmod=lastmod, episodes=episodes, at=self.clock())

    # -- one round --

    def _mark_gone(self, kind, slugs):
        """What the site map no longer names was dropped there and stays here; what it names again is back. One with
        less than half of what is kept says nothing."""
        kept = self.index[kind]
        if len(slugs) * 2 < len(kept):
            return
        for e in kept.values():
            if e.get("slug") in slugs:
                e.pop("gone", None)
            elif not e.get("gone"):
                e["gone"] = time.strftime("%Y%m%d", time.gmtime(self.clock()))

    def round(self):
        """Everything that is new or changed, what he owns first. Returns how many titles were left
        unanswered; they are asked for again in the next round."""
        _raw, xml = self.ask(vidangel.SITEMAP_URL)
        films, shows = site_map(xml.decode("utf-8", "replace"))
        if not films:
            raise Away("the site map names no film")
        self._mark_gone("films", films)
        self._mark_gone("shows", shows)
        mine = {kind: {e["key"] for e in had} for kind, had in zip(("film", "show"), self.owned())}
        todo = [("film", s) for s in due(films, self.index["films"], self.index["empty"])] + \
            [("show", s) for s in due(shows, self.index["shows"], self.index["empty"])]
        todo.sort(key=lambda t: head_key(t[1]) not in mine[t[0]])    # stable: his films, his shows, films, shows
        self.index["round"].update(began=self.clock(), ended=None, films=len(films))
        missed = 0
        for n, (kind, slug) in enumerate(todo):
            self._left = len(todo) - n
            self.take_in()
            try:
                if kind == "film":
                    self.film(slug, films[slug])
                else:
                    self.show(slug, shows[slug], head_key(slug) in mine["show"])
            except Gone:
                self.index["empty"][slug] = (films if kind == "film" else shows)[slug]
            except NoAnswer:
                missed += 1
                self._quiet += 1
                if self._quiet >= IN_A_ROW:
                    raise Away("no answer")
            self._save()
        self._left = None
        self.index["round"].update(ended=self.clock(), missed=missed)
        self._save(now=True)
        return missed

    def take_in(self):
        """What somebody else kept (adopt), once its folder lies in INCOMING: moved there whole."""
        folder = os.path.join(self.store.root, INCOMING)
        if not os.path.exists(os.path.join(folder, "lists.json")):
            return
        try:
            end = "taken"
            self.tell("backup_adopted", adopt(folder, self.store, self.index))
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            end = "unread"
            self.tell("backup_failed", {"why": "the lists handed over could not be read (%s)" % exc})
        os.rename(folder, "%s-%s-%d" % (folder, end, self.clock()))
        self._save(now=True)

    def _save(self, now=False):
        if now or self.clock() - self._saved >= SAVE_S:
            self.store.save_index(self.index)
            self._saved = self.clock()

    def run(self):
        """Forever, or until VidAngel refuses."""
        while not self.stopping.is_set() and not self.index.get("refused"):
            self.take_in()
            if not self.index["films"]:
                self.index = self.store.index()
            if not self.index["films"]:
                self.wait(EMPTY_S)
                continue
            r = self.index["round"]
            rest = (r.get("ended") and r.get("began", 0) + ROUND_S - self.clock()) or 0
            if rest > 0:
                self.wait(min(rest, AWAY_S))
                continue
            try:
                self.round()
            except Refused as exc:
                self.index["refused"] = {"at": self.clock(), "why": str(exc)}
                self.tell("backup_refused", {"why": str(exc)})
            except Away:
                self.wait(AWAY_S)
            except Exception as exc:  # noqa: BLE001 — the copy is an extra: it never takes the engine with it
                self.tell("backup_failed", {"why": "%s: %s" % (type(exc).__name__, exc)})
                self.wait(AWAY_S)
            finally:
                self._left = None
                try:
                    self._save(now=True)
                except OSError:
                    pass

    def status(self):
        """For the page: {films, of, shows, left, looked, refused}. `left` is None between rounds."""
        r, films = self.index["round"], self.index["films"]
        shows = [e for e in list(self.index["shows"].values()) if any(p.get("lists") for p in (e.get("episodes") or {}).values())]
        return {"films": sum(1 for e in list(films.values()) if e.get("lists")), "of": r.get("films"), "shows": len(shows),
                "left": self._left, "looked": r.get("looked"), "refused": (self.index.get("refused") or {}).get("at")}


def _facts(work):
    return {k: work.get(k) for k in ("title", "year", "runtime", "rating", "imdb_id", "tag_count")}


# ---- reading the copy ---------------------------------------------------------------------------

_READ = {}


def _index(root):
    """The index, for reading only: with every show in it, it is 6 MB, and a title asks for it four
    times. Parsed again when its file is another one."""
    try:
        st = os.stat(os.path.join(root, "index.json"))
    except OSError:
        return Store(root).index()
    now = (root, st.st_ino, st.st_size, st.st_mtime_ns)
    if _READ.get("of") != now:
        _READ.update(index=Store(root).index(), of=now, slugs={}, records={})
    return _READ["index"]


def _titles(root, kind):
    return _index(root)["shows" if kind == "show" else "films"]


def _listed(e):
    """PURE. Is a list of this title, or of an episode of it, kept here?"""
    return bool(e.get("lists") or any((p or {}).get("lists") for p in (e.get("episodes") or {}).values()))


def known(root, kind):
    """Every title of a kind ("movie" or "show") the copy knows of: [{"title", "year", "rating", "slug", "filters", "gone"}],
    "filters" where there is a list of it here or VidAngel counts any."""
    return [dict({k: e.get(k) for k in ("title", "year", "rating", "slug", "gone")}, filters=bool(_listed(e) or e.get("tag_count")))
            for e in _titles(root, kind).values() if isinstance(e.get("title"), str)]


# WHAT VIDANGEL DROPPED STAYS (decided 2026-12-29). A title the copy holds a list for is a title like any other: it stands
# in Browse, in search and on a page of its own, and can be processed. What VidAngel says of it today, a 404 or
# a record that counts nothing, takes none of that away.

def _count(store, lists):
    """How many entries the first of these kept lists has."""
    for r in lists or []:
        n = len((store.read("tagset", r["tag_set_id"]) or store.read("preview", r["tag_set_id"]) or {}).get("tags") or [])
        if n:
            return n
    return 0


def _filled(work, e):
    """PURE. A show's record with the episodes our index `e` has a place for (adopt) and the record does not name: they were
    dropped out of it. Where the record has an episode of that number, its own stands."""
    lost = [(eid, x) for eid, x in (e.get("episodes") or {}).items() if x.get("season") is not None]
    if not lost:
        return work
    seasons = [dict(s, episodes=[x for x in s.get("episodes") or [] if isinstance(x, dict)])
               for s in work.get("seasons") or [] if isinstance(s, dict)]
    named = {str(x.get("id")) for s in seasons for x in s["episodes"]}
    for eid, x in lost:
        if eid in named:
            continue
        season = next((s for s in seasons if str(s.get("number")) == str(x["season"])), None)
        if season is None:
            season = {"number": x["season"], "title": "Season %s" % x["season"], "episodes": []}
            seasons.append(season)
        if not any(str(y.get("episode_number")) == str(x["number"]) for y in season["episodes"]):
            season["episodes"].append({"id": int(eid), "season_number": x["season"], "episode_number": x["number"], "title": x.get("title"),
                                       "runtime": x.get("runtime"), "tag_count": x.get("tag_count"), "from": x.get("from")})
            season["episodes"].sort(key=lambda y: int(y.get("episode_number") or 0))
    return dict(work, seasons=sorted(seasons, key=lambda s: int(s.get("number") or 0)))


def counted(root, kind, work):
    """A record of VidAngel's, with what our lists count wherever it counts nothing, and with a show's lost episodes."""
    e = _titles(root, kind).get(str((work or {}).get("id"))) or {}
    if not _listed(e):
        return work
    store, eps = Store(root), e.get("episodes") or {}
    if kind == "movie":
        return work if work.get("tag_count") else dict(work, tag_count=_count(store, e["lists"]))
    work = _filled(work, e)

    def one(x):
        had = eps.get(str(x.get("id"))) if isinstance(x, dict) and not x.get("tag_count") else None
        return dict(x, tag_count=had.get("tag_count") or _count(store, had["lists"])) if had and had.get("lists") else x
    return dict(work, seasons=[dict(s, episodes=[one(x) for x in s.get("episodes") or []]) if isinstance(s, dict) else s for s in work.get("seasons") or []])


def _whole(root, kind, wid):
    """The title as VidAngel's record had it, or as much of it as was ever known."""
    e = _titles(root, kind)[wid]
    work = dict(record(Store(root).read(kind, wid)) or {})
    for k in ("title", "year", "rating", "runtime"):
        if not work.get(k):
            work[k] = e.get(k)
    work.update(id=int(wid), type=kind, slug=e.get("slug"), gone=e.get("gone"))
    return counted(root, kind, work)


def work(root, kind, slug):
    """The kept record of the title with this address, or None when the copy has no list of it."""
    titles = _titles(root, kind)
    if kind not in _READ.setdefault("slugs", {}):
        _READ["slugs"][kind] = {e.get("slug"): wid for wid, e in titles.items() if _listed(e) and isinstance(e.get("title"), str)}
    wid = _READ["slugs"][kind].get(slug)
    return _whole(root, kind, wid) if slug and wid in titles else None


def _records(what, root, kind, which):
    """The records of the titles `which` says yes to, read once for each index and kept as `what`."""
    titles, kept = _titles(root, kind), _READ.setdefault("records", {})
    got = kept.get((what, kind))
    if got is None:
        got = kept[(what, kind)] = [_whole(root, kind, wid) for wid, e in titles.items()
                                    if e.get("slug") and isinstance(e.get("title"), str) and which(e)]
    return got


def dropped(root, kind):
    """The records of the titles that are in none of VidAngel's lists any more, or count nothing there, and have a list here."""
    return _records("dropped", root, kind, lambda e: _listed(e) and (e.get("gone") or kind == "movie" and not e.get("tag_count")))


def unrated(root, kind, ratings):
    """The records of the titles with filters whose rating is none of `ratings` ("NR", or none at all)."""
    return _records(ratings, root, kind, lambda e: (_listed(e) or e.get("tag_count")) and e.get("rating") not in ratings)


def list_of(root, number):
    """The preview of the kept list of the film or the episode with this number, or None."""
    index, store, n = _index(root), Store(root), str(number)
    e = index["films"].get(n) or next((s["episodes"][n] for s in index["shows"].values() if n in (s.get("episodes") or {})), None)
    return next((got[0] for got in (_list(store, r["tag_set_id"]) for r in (e or {}).get("lists") or []) if got), None)


def _list(store, tag_set_id, runtime=None):
    """(preview, tag set) of a kept list, or None when there is no such list."""
    preview, said = store.read("preview", tag_set_id), store.read("tagset", tag_set_id)
    if not isinstance(preview, dict) or not preview.get("tags"):
        preview = as_preview(store.read("tree", "categories"), said if isinstance(said, dict) else None, runtime)
    return (preview, said) if preview else None


def _timeline(store, tag_set_id, runtime=None):
    """What the chain at VidAngel answers of one list (vidangel._movie_chain), read here. None when
    there is no such list."""
    got = _list(store, tag_set_id, runtime)
    if got is None:
        return None
    return {"tag_set_id": tag_set_id, "summary": {}, "preview": got[0],
            "tags": vidangel.extract_tags(got[0], vidangel.descriptions(got[1]))}


def _first(store, rows, runtime=None):
    for row in rows or []:
        got = _timeline(store, row["tag_set_id"], runtime)
        if got:
            return dict(got, kept=row.get("at") or True)
    return None


def certain(work, title, year):
    """PURE. Is this kept title the one asked for whatever else VidAngel may have? The same name, and
    the year known to agree. VidAngel's own search answers with a film AND its remake and the better
    one wins; a copy still being filled may hold only the wrong one, and a title and a length alone
    are enough for the score."""
    return year is not None and vidangel.same_year(work.get("year"), year) \
        and vidangel.match_key(work.get("title")) == vidangel.match_key(title)


def film(title, year, runtime, root, sure=False):
    """The kept timeline of a film, or None. Chosen by the same rule as VidAngel's own answers, `sure`
    only among those that are `certain`."""
    store = Store(root)
    works = [dict(e, id=int(k)) for k, e in _index(root)["films"].items()
             if e.get("lists") and (not sure or certain(e, title, year))]
    work, score, reason = vidangel.pick_work(works, title, year, runtime)
    if work is None and not sure:
        # Its year was never written down: the name alone, unless the list is for another length.
        unknown = [dict(w, runtime=w.get("runtime") or (store.read("preview", w["lists"][0]["tag_set_id"]) or {}).get("runtime"))
                   for w in works if w.get("year") is None and vidangel.match_key(w["title"]) == vidangel.match_key(title)]
        work, score, reason = vidangel.pick_work(unknown, title, None, runtime, min_score=vidangel.SHOW_MIN_SCORE)
    if work is None:
        return None
    got = _first(store, work["lists"], work.get("runtime"))
    if got is None:
        return None
    whole = record(store.read("movie", work["id"])) or work
    return dict(got, work=whole, work_id=work["id"], match_score=score, match_reason=reason)


def episode(title, year, season, number, root, sure=False, said=None):
    """The kept timeline of an episode, or None. `sure` as for a film, `said` as in vidangel.find_episode."""
    store = Store(root)
    works = [dict(e, id=int(k)) for k, e in _index(root)["shows"].items()
             if e.get("episodes") and (not sure or certain(e, title, year))]
    work, score, reason = vidangel.pick_work(works, title, year, None)
    if work is None:
        work, score, reason = vidangel.pick_work([w for w in works if vidangel.same_year(w.get("year"), year)],
                                                 title, None, None, min_score=vidangel.SHOW_MIN_SCORE)
    if work is None:
        return None
    whole = _filled(record(store.read("show", work["id"])) or work, work)
    ep = vidangel.find_episode(whole, season, number, said) or {}
    got = _first(store, (work["episodes"].get(str(ep.get("id"))) or {}).get("lists"), ep.get("runtime"))
    if got is None:
        return None
    return dict(got, work=whole, work_id=work["id"], match_score=score, match_reason=reason,
                show=whole.get("title"), season=season, episode=number, episode_id=ep.get("id"),
                episode_title=ep.get("title"), episode_runtime=ep.get("runtime"),
                usual_runtime=vidangel.usual_runtime(whole, season))


def lists(root, work_id, episode_id=None):
    """Every kept list of a film, or of an episode of a show: [(tag set id, preview, tag set)], the
    ones VidAngel no longer names among them."""
    store, index = Store(root), _index(root)
    of = index["films"].get(str(work_id)) if episode_id is None else \
        ((index["shows"].get(str(work_id)) or {}).get("episodes") or {}).get(str(episode_id))
    rows = [(r["tag_set_id"], _list(store, r["tag_set_id"])) for r in (of or {}).get("lists") or []]
    return [(tid,) + got for tid, got in rows if got]


# ---- what somebody else kept --------------------------------------------------------------------

def _show_for(row, index):
    """The number of the show an adopted episode belongs to: the one said, else the show of that name and year, else a new
    one."""
    shows = index["shows"]
    sid = str(row.get("show_id") or next((k for k, e in shows.items() if vidangel.same_year(e.get("year"), row.get("show_year"))
                                          and vidangel.match_key(e.get("title")) == vidangel.match_key(row["show"])), OURS + int(row["work_id"])))
    if sid not in shows:
        shows[sid] = dict(_facts({"title": row["show"], "year": row.get("show_year"), "rating": row.get("rating")}),
                          slug="%s-%s" % (vidangel.slugify(row["show"]), sid), lastmod=None, episodes={}, at=None,
                          gone="adopted", **{"from": row.get("from") or "archive"})
    return sid


def adopt(folder, store, index):
    """Take in answers another archive kept: `folder` holds <kind>/<id>.json as they came, and
    lists.json: [{tag_set_id, work_id, title, year, at, url}], and slug where it is known. What VidAngel itself
    gave stands; only what is missing here is added. A title that is new by this is one VidAngel dropped: the site
    map's are all here, or come with the next round.

    A row with a `show` (and show_year, season, number, and show_id where it is known) is an episode's, `work_id` its
    own number and `title` its own title, if known. `from` is "archive", or "found" where the names were worked out here and
    nobody said them. `unnamed`: a list nobody knows the title of is kept and shown nowhere.
    Returns {"lists": n, "films": n, "shows": n}."""
    def raw(kind, key):
        try:
            with open(os.path.join(folder, kind, "%s.json" % key), "rb") as f:
                return f.read()
        except OSError:
            return None
    with open(os.path.join(folder, "lists.json")) as f:
        rows = json.load(f)
    added, films, shows = 0, set(), set()
    for row in rows:
        tid, wid = row.get("tag_set_id"), str(row.get("work_id") or "")
        if not tid or not wid:
            continue
        for kind, key in (("preview", tid), ("tagset", tid), ("movie", wid), ("summary", wid)):
            got = None if store.has(kind, key) else raw(kind, key)
            if got:
                json.loads(got.decode("utf-8", "replace"))       # not whole: said, never kept
                store.write(kind, key, got)
        if not store.has("preview", tid):
            continue
        if row.get("unnamed"):
            index.setdefault("unnamed", {})[wid] = tid
            continue
        if row.get("show"):
            sid = _show_for(row, index)
            episodes = index["shows"][sid]["episodes"]
            if wid not in episodes:
                episodes[wid] = {"tag_count": None, "lists": [], "season": row["season"], "number": row["number"],
                                 "title": row.get("title"), "runtime": row.get("runtime"), "from": row.get("from") or "archive"}
            e = episodes[wid]
            if tid not in [r["tag_set_id"] for r in e["lists"]]:
                e["lists"].append(_taken(row, tid))
                e["tag_count"] = e.get("tag_count") or _count(store, e["lists"])
                added += 1
                shows.add(sid)
            continue
        work = record(store.read("movie", wid)) or {}
        if wid not in index["films"]:
            facts = _facts(dict(row, **work))
            index["films"][wid] = dict(facts, slug=row.get("slug") or work.get("slug") or "%s-%s" % (vidangel.slugify(facts.get("title") or "title"), wid),
                                       lastmod=None, lists=[], at=None, gone=str(row.get("gone") or "adopted"), **{"from": row.get("from") or "archive"})
        e = index["films"][wid]
        if tid not in [r["tag_set_id"] for r in e["lists"]]:
            e["lists"].append(_taken(row, tid))
            added += 1
            films.add(wid)
    return {"lists": added, "films": len(films), "shows": len(shows)}


def _taken(row, tid):
    return {"tag_set_id": tid, "recording_id": None, "catalog_id": None, "from": row.get("from") or "archive",
            "at": row.get("at"), "url": row.get("url")}


def main(argv):
    """--status | --again (after VidAngel refused and a person has looked why; the engine asks again
    from its next start)."""
    root = beside(vidangel.DEFAULT_CACHE)
    if argv == ["--again"]:
        store = Store(root)
        store.save_index({k: v for k, v in store.index().items() if k != "refused"})
    elif argv == ["--status"]:
        print(json.dumps(Backup(root).status()))
    else:
        print(main.__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
