"""engine/vabackup.py — VidAngel's lists, kept here as well.

- A film's or an episode's list is read from this copy first (vidangel.timeline_for, since 2026-12-29;
  for a day it was the other way round). VidAngel is asked only for what the copy does not have, and
  once a day for what is new or changed there. So no film waits for VidAngel, and a title it dropped
  is as ready to be made as any other.
- Kept: every film on its site map with every list it has, and the shows in the library. Not kept, asked
  for live as before: other shows, pictures, search, the pages.
- The lists are VidAngel's work: the folder lies outside this repo and none of it may ever go in here.

HOW IT ASKS. One question at a time and at most one a second, what he owns first. A busy or silent
VidAngel is left alone for longer each time. A "no entry" (401, 403) ends it for good and is said on
the page: nothing here looks for another way in. What was fetched is never fetched again, so a round
that was cut off goes on where it stood. After the first round it looks once a day, and asks only for
what the site map says is new or changed. THE FIRST FILL IS NEVER THE ENGINE'S OWN: with nothing here
it waits until a filled folder is put in its place, index.json last, and goes on from there.

ON DISK, in ~/.expurgate/vidangel-backup/: one folder a kind (movie, summary, preview, tagset, show),
one answer a file, as it came, gzipped, named by VidAngel's own id; and index.json, which finds a
title by name, year and length. Ids stay the same; the slug in a title's address does not."""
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
KINDS = ("movie", "summary", "preview", "tagset", "show")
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
    has no offering at all, only the summary's."""
    out, seen = [], set()
    rows = [dict(summary or {}, recording_id=None, catalog_id=None)] + \
        [o for o in offerings or [] if isinstance(o, dict)]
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


def same_year(a, b):
    """PURE. A year apart is a release date, further apart a remake (catalog._find). Not known is not a no."""
    return a is None or b is None or abs(int(a) - int(b)) <= 1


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
        self._left = None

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
                    raise Refused("VidAngel answered %d" % exc.code)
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
        return said

    def _lists(self, work, had):
        """The lists of a film or an episode, each fetched once and again when VidAngel counts
        another number of tags. What it no longer names is kept and not asked for."""
        eid = str(work["id"])
        named = lists_of(work.get("offerings"), self._keep("summary", eid, vidangel.url_summary(eid)))
        anew = bool(had) and had.get("tag_count") != work.get("tag_count")
        rows = merged(had.get("lists"), named)
        for row in rows[:len(named)]:
            tid = row["tag_set_id"]
            for kind, url in (("preview", vidangel.url_preview(tid)), ("tagset", vidangel.url_tag_set(tid))):
                if (anew or not self.store.has(kind, tid)) and self._keep(kind, tid, url):
                    row.update({"from": "vidangel", "at": self.clock()})
        return [r for r in rows if self.store.has("preview", r["tag_set_id"])]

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

    def show(self, slug, lastmod, year_ok):
        raw, said = self.ask(vidangel.BASE + "content/v2/shows/?slug=" + slug)
        work = record(said)
        if work is None or not year_ok(work.get("year")):
            self.index["empty"][slug] = lastmod
            return
        sid = str(work["id"])
        self.store.write("show", sid, raw)
        had = (self.index["shows"].get(sid) or {}).get("episodes") or {}
        episodes = dict(had)
        for ep in [e for s in work.get("seasons") or [] for e in (s or {}).get("episodes") or [] if isinstance(e, dict)]:
            if not ep.get("tag_count") or ep.get("id") is None:
                continue
            old = had.get(str(ep["id"])) or {}
            if not old.get("lists") or old.get("tag_count") != ep["tag_count"]:
                episodes[str(ep["id"])] = {"tag_count": ep["tag_count"], "lists": self._lists(ep, old)}
        self.index["shows"][sid] = dict(_facts(work), slug=slug, lastmod=lastmod, episodes=episodes, at=self.clock())

    # -- one round --

    def round(self):
        """Everything that is new or changed, what he owns first. Returns how many titles were left
        unanswered; they are asked for again in the next round."""
        _raw, xml = self.ask(vidangel.SITEMAP_URL)
        films, shows = site_map(xml.decode("utf-8", "replace"))
        if not films:
            raise Away("the site map names no film")
        my_films, my_shows = self.owned()
        mine = {e["key"] for e in my_films}
        wanted = {}
        for e in my_shows:
            wanted.setdefault(e["key"], []).append(e["year"])
        todo = [("film", s) for s in due(films, self.index["films"], self.index["empty"])]
        todo.sort(key=lambda t: head_key(t[1]) not in mine)          # stable: the site map's order
        first = [t for t in todo if head_key(t[1]) in mine]
        todo = first + [("show", s) for s in due(shows, self.index["shows"], self.index["empty"])
                        if head_key(s) in wanted] + todo[len(first):]
        self.index["round"].update(began=self.clock(), ended=None, films=len(films))
        missed = 0
        for n, (kind, slug) in enumerate(todo):
            self._left = len(todo) - n
            self.take_in()
            try:
                if kind == "film":
                    self.film(slug, films[slug])
                else:
                    years = wanted[head_key(slug)]
                    self.show(slug, shows[slug], lambda y: any(same_year(y, w) for w in years))
            except Gone:
                self.index["empty"][slug] = (films if kind == "film" else shows)[slug]
            except NoAnswer:
                missed += 1
                self._quiet += 1
                if self._quiet >= IN_A_ROW:
                    raise Away("VidAngel does not answer")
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
        """For the page: {films, of, left, looked, refused}. `left` is None between rounds."""
        r, films = self.index["round"], self.index["films"]
        return {"films": sum(1 for e in list(films.values()) if e.get("lists")), "of": r.get("films"),
                "left": self._left, "looked": r.get("looked"), "refused": (self.index.get("refused") or {}).get("at")}


def _facts(work):
    return {k: work.get(k) for k in ("title", "year", "runtime", "rating", "imdb_id", "tag_count")}


# ---- reading the copy ---------------------------------------------------------------------------

def _timeline(store, tag_set_id):
    """What the chain at VidAngel answers of one list (vidangel._movie_chain), read here. None when
    there is no such list."""
    preview = store.read("preview", tag_set_id)
    if not isinstance(preview, dict) or not preview.get("tags"):
        return None
    return {"tag_set_id": tag_set_id, "summary": {}, "preview": preview,
            "tags": vidangel.extract_tags(preview, vidangel.descriptions(store.read("tagset", tag_set_id)))}


def _first(store, rows):
    for row in rows or []:
        got = _timeline(store, row["tag_set_id"])
        if got:
            return dict(got, kept=row.get("at") or True)
    return None


def certain(work, title, year):
    """PURE. Is this kept title the one asked for whatever else VidAngel may have? The same name, and
    the year known to agree. VidAngel's own search answers with a film AND its remake and the better
    one wins; a copy still being filled may hold only the wrong one, and a title and a length alone
    are enough for the score."""
    return year is not None and vidangel.match_key(work.get("title")) == vidangel.match_key(title) \
        and same_year(work.get("year"), year)


def film(title, year, runtime, root, sure=False):
    """The kept timeline of a film, or None. Chosen by the same rule as VidAngel's own answers, `sure`
    only among those that are `certain`."""
    store = Store(root)
    works = [dict(e, id=int(k)) for k, e in store.index()["films"].items()
             if e.get("lists") and (not sure or certain(e, title, year))]
    work, score, reason = vidangel.pick_work(works, title, year, runtime)
    if work is None and not sure:
        # Its year was never written down: the name alone, unless the list is for another length.
        unknown = [dict(w, runtime=w.get("runtime") or (store.read("preview", w["lists"][0]["tag_set_id"]) or {}).get("runtime"))
                   for w in works if w.get("year") is None and vidangel.match_key(w["title"]) == vidangel.match_key(title)]
        work, score, reason = vidangel.pick_work(unknown, title, None, runtime, min_score=vidangel.SHOW_MIN_SCORE)
    if work is None:
        return None
    got = _first(store, work["lists"])
    if got is None:
        return None
    whole = record(store.read("movie", work["id"])) or work
    return dict(got, work=whole, work_id=work["id"], match_score=score, match_reason=reason)


def episode(title, year, season, number, root, sure=False):
    """The kept timeline of an episode, or None. `sure` as for a film."""
    store = Store(root)
    works = [dict(e, id=int(k)) for k, e in store.index()["shows"].items()
             if e.get("episodes") and (not sure or certain(e, title, year))]
    work, score, reason = vidangel.pick_work(works, title, year, None)
    if work is None:
        work, score, reason = vidangel.pick_work(works, title, None, None, min_score=vidangel.SHOW_MIN_SCORE)
    if work is None:
        return None
    whole = record(store.read("show", work["id"])) or {}
    ep = vidangel.find_episode(whole, season, number) or {}
    got = _first(store, (work["episodes"].get(str(ep.get("id"))) or {}).get("lists"))
    if got is None:
        return None
    return dict(got, work=whole, work_id=work["id"], match_score=score, match_reason=reason,
                show=whole.get("title"), season=season, episode=number, episode_id=ep.get("id"),
                episode_title=ep.get("title"), episode_runtime=ep.get("runtime"),
                usual_runtime=vidangel.usual_runtime(whole, season))


def lists(root, work_id, episode_id=None):
    """Every kept list of a film, or of an episode of a show: [(tag set id, preview, tag set)], the
    ones VidAngel no longer names among them."""
    store = Store(root)
    index = store.index()
    of = index["films"].get(str(work_id)) if episode_id is None else \
        ((index["shows"].get(str(work_id)) or {}).get("episodes") or {}).get(str(episode_id))
    rows = [(r["tag_set_id"], store.read("preview", r["tag_set_id"]), store.read("tagset", r["tag_set_id"]))
            for r in (of or {}).get("lists") or []]
    return [r for r in rows if isinstance(r[1], dict) and r[1].get("tags")]


# ---- what somebody else kept --------------------------------------------------------------------

def adopt(folder, store, index):
    """Take in answers another archive kept: `folder` holds <kind>/<id>.json as they came, and
    lists.json: [{tag_set_id, work_id, title, year, at, url}]. What VidAngel itself gave stands; only
    what is missing here is added. Returns {"lists": n, "films": n}."""
    def raw(kind, key):
        try:
            with open(os.path.join(folder, kind, "%s.json" % key), "rb") as f:
                return f.read()
        except OSError:
            return None
    with open(os.path.join(folder, "lists.json")) as f:
        rows = json.load(f)
    added, films = 0, set()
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
        work = record(store.read("movie", wid)) or {}
        e = index["films"].setdefault(wid, dict(_facts(dict(row, **work)), slug=None, lastmod=None, lists=[], at=None))
        if tid not in [r["tag_set_id"] for r in e["lists"]]:
            e["lists"].append({"tag_set_id": tid, "recording_id": None, "catalog_id": None, "from": "archive",
                               "at": row.get("at"), "url": row.get("url")})
            added += 1
            films.add(wid)
    return {"lists": added, "films": len(films)}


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
