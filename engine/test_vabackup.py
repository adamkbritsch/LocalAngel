"""VidAngel's lists kept here as well (vabackup.py), against a VidAngel that is a dict. No network."""
import gzip
import json
import os
import shutil
import tempfile
import unittest
import urllib.error
from unittest import mock

import catalog
import vabackup
import vidalign
import vidangel

CATS = [{"id": 90, "display_title": "Language", "child_ids": [60], "default_type": "audio", "count": 3},
        {"id": 60, "display_title": "", "default_type": "audio", "count": 3}]


def preview(tid, n=3, shift=0):
    return {"id": tid, "runtime": 6000, "categories": CATS,
            "tags": [{"id": tid * 100 + i, "category_id": 60, "type": "audio",
                      "start_approx": 60 * i + shift, "end_approx": 60 * i + 6 + shift} for i in range(n)]}


def tagset(tid, n=3):
    return {"id": tid, "tags": [{"id": tid * 100 + i, "ref_id": "r%d" % i, "description": "d*mn %d" % i}
                                for i in range(n)]}


def work(wid, title, year, lists=(), slug=None, tags=3):
    return {"id": wid, "title": title, "year": year, "runtime": 6000, "slug": slug, "tag_count": tags,
            "imdb_id": "tt%d" % wid, "offerings": [{"tag_set_id": t, "recording_id": t + 1, "catalog_id": "x"} for t in lists]}


class VidAngel:
    """Answers `pages` by address, in bytes; a value that is an exception is raised."""

    def __init__(self):
        self.pages, self.asked, self.now, self.waits = {}, [], 1000.0, []

    def film(self, w, lastmod="2026-12-01", summary=None):
        slug = w["slug"]
        self.pages[vidangel.url_movie_by_slug(slug)] = {"results": [w]}
        self.pages[vidangel.url_summary(w["id"])] = {"tag_set_id": summary}
        for tid in {o["tag_set_id"] for o in w["offerings"]} | ({summary} if summary else set()):
            self.pages.setdefault(vidangel.url_preview(tid), preview(tid))
            self.pages.setdefault(vidangel.url_tag_set(tid), tagset(tid))
        self.map = getattr(self, "map", {})
        self.map["movie/" + slug] = lastmod

    def show(self, s, lastmod="2026-12-01"):
        self.pages[vidangel.BASE + "content/v2/shows/?slug=" + s["slug"]] = {"results": [s]}
        self.map = getattr(self, "map", {})
        self.map["show/" + s["slug"] + "/season/1"] = lastmod

    def fetch(self, url):
        self.asked.append((self.now, url))
        self.now += 0.2
        if url == vidangel.SITEMAP_URL:
            return ("<urlset>" + "".join(
                "<url><loc>https://www.vidangel.com/%s</loc><lastmod>%s</lastmod></url>" % r
                for r in self.map.items()) + "</urlset>").encode()
        got = self.pages.get(url)
        if got is None:
            got = urllib.error.HTTPError(url, 404, "no", {}, None)
        if isinstance(got, list):
            got = got.pop(0) if len(got) > 1 else got[0]
        if isinstance(got, Exception):
            raise got
        return json.dumps(got).encode()

    def wait(self, s):
        self.waits.append(s)
        self.now += s

    def urls(self):
        return [u for _at, u in self.asked if u != vidangel.SITEMAP_URL]


def http(code, headers=None):
    return urllib.error.HTTPError("u", code, "x", headers or {}, None)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.cache = os.path.join(self.tmp, "vidangel")
        self.root = vabackup.beside(self.cache)
        self.va = VidAngel()
        self.said = []
        self.va.film(work(1, "Alpha", 2001, [11], "alpha-1a2b3"), summary=11)
        self.va.film(work(2, "The Beta", 2002, [21, 22], "the-beta-1a2b3"), summary=23)

    def backup(self, films=(), shows=()):
        return vabackup.Backup(self.root, owned=lambda: (list(films), list(shows)),
                               tell=lambda k, f: self.said.append(k), fetch=self.va.fetch,
                               clock=lambda: self.va.now, wait=self.va.wait)


class PureTests(unittest.TestCase):
    def test_a_title_has_every_list_once_and_the_summarys_first(self):
        o = [{"tag_set_id": 5, "recording_id": 6, "catalog_id": "a"}, {"tag_set_id": 7}, {"tag_set_id": 5}, None]
        self.assertEqual([r["tag_set_id"] for r in vabackup.lists_of(o, {"tag_set_id": 7})], [7, 5])
        self.assertEqual(vabackup.lists_of(o, {"tag_set_id": 5})[0]["recording_id"], 6)
        self.assertEqual([r["tag_set_id"] for r in vabackup.lists_of([], {"tag_set_id": 9})], [9])
        self.assertEqual(vabackup.lists_of(None, None), [])
        self.assertEqual([r["tag_set_id"] for r in vabackup.lists_of(o)], [7, 5], "the newest first, as summaries have it")

    def test_a_list_vidangel_no_longer_names_is_kept(self):
        had = [{"tag_set_id": 1, "at": 5}, {"tag_set_id": 2, "at": 6}]
        self.assertEqual([(r["tag_set_id"], r.get("at")) for r in vabackup.merged(had, [{"tag_set_id": 2}, {"tag_set_id": 3}])],
                         [(2, 6), (3, None), (1, 5)])

    def test_the_site_map(self):
        films, shows = vabackup.site_map(
            "<url><loc>https://www.vidangel.com/movie/a-1</loc><lastmod>2</lastmod></url>"
            "<url><loc>https://www.vidangel.com/movie/b-2</loc></url>"
            "<url><loc>https://www.vidangel.com/show/s-3/season/1</loc><lastmod>1</lastmod></url>"
            "<url><loc>https://www.vidangel.com/show/s-3/season/2</loc><lastmod>4</lastmod></url>")
        self.assertEqual((films, shows), ({"a-1": "2", "b-2": ""}, {"s-3": "4"}))

    def test_a_slug_is_compared_without_its_code(self):
        self.assertEqual(vabackup.head_key("the-beta-1a2b3"), vidangel.match_key("Beta"))
        self.assertEqual(vabackup.head_key("fast-furious"), vidangel.match_key("Fast & Furious"))


class RoundTests(Base):
    def test_a_film_is_kept_with_every_list_it_has(self):
        b = self.backup()
        self.assertEqual(b.round(), 0)
        e = b.index["films"]["2"]
        self.assertEqual([r["tag_set_id"] for r in e["lists"]], [23, 21, 22])
        self.assertEqual((e["title"], e["year"], e["imdb_id"], e["lists"][1]["recording_id"]), ("The Beta", 2002, "tt2", 22))
        for tid in (21, 22, 23):
            self.assertEqual(b.store.read("preview", tid), preview(tid))
            self.assertEqual(b.store.read("tagset", tid), tagset(tid))
        self.assertEqual(b.status()["films"], 2)
        self.assertEqual(vabackup.Store(self.root).index()["films"]["2"], e)

    def test_one_question_at_a_time_and_at_most_one_a_second(self):
        self.backup().round()
        at = [t for t, _u in self.va.asked]
        self.assertGreater(len(at), 8)
        self.assertGreaterEqual(min(b - a for a, b in zip(at, at[1:])), 1.0)

    def test_what_he_owns_comes_first(self):
        self.backup(films=[{"key": vidangel.match_key("The Beta"), "year": 2002}]).round()
        self.assertEqual(self.va.urls()[0], vidangel.url_movie_by_slug("the-beta-1a2b3"))

    def test_the_second_day_asks_only_for_what_changed(self):
        self.backup().round()
        self.va.asked.clear()
        self.backup().round()
        self.assertEqual(self.va.urls(), [])
        w = work(2, "The Beta", 2002, [21, 24], "the-beta-1a2b3")
        self.va.film(w, lastmod="2026-12-30", summary=23)
        b = self.backup()
        b.round()
        self.assertEqual(self.va.urls(), [vidangel.url_movie_by_slug("the-beta-1a2b3"), vidangel.url_summary(2),
                                          vidangel.url_preview(24), vidangel.url_tag_set(24)])
        self.assertEqual([r["tag_set_id"] for r in b.index["films"]["2"]["lists"]], [23, 21, 24, 22])

    def test_another_number_of_tags_fetches_the_lists_again_and_fewer_never_replace_more(self):
        self.backup().round()
        self.va.film(work(1, "Alpha", 2001, [11], "alpha-1a2b3", tags=5), lastmod="2026-12-30", summary=11)
        self.va.pages[vidangel.url_preview(11)] = preview(11, 5)
        self.va.pages[vidangel.url_tag_set(11)] = tagset(11, 1)
        b = self.backup()
        b.round()
        self.assertEqual(len(b.store.read("preview", 11)["tags"]), 5)
        self.assertEqual(len(b.store.read("tagset", 11)["tags"]), 3)

    def test_a_round_that_was_cut_off_goes_on_where_it_stood(self):
        self.va.pages[vidangel.url_preview(21)] = http(403)
        with self.assertRaises(vabackup.Refused):
            self.backup().round()
        self.va.pages[vidangel.url_preview(21)] = preview(21)
        done = [u for u in self.va.urls() if "preview" in u][:-1]
        self.va.asked.clear()
        self.backup().round()
        self.assertEqual([u for u in self.va.urls() if u in done], [])

    def test_a_busy_vidangel_is_left_alone_for_longer_each_time(self):
        self.va.pages[vidangel.url_preview(11)] = [http(429), http(503), http(429, {"Retry-After": "900"}), preview(11)]
        b = self.backup()
        self.assertEqual(b.round(), 0)
        self.assertEqual([w for w in self.va.waits if w > 1], [30.0, 60.0, 900.0])
        self.assertIsNotNone(b.store.read("preview", 11))

    def test_one_title_that_never_answers_costs_only_itself(self):
        self.va.pages[vidangel.url_preview(11)] = http(500)
        b = self.backup()
        self.assertEqual(b.round(), 1)
        self.assertEqual(sorted(b.index["films"]), ["2"])

    def test_three_silent_titles_in_a_row_are_an_absent_vidangel(self):
        for i in range(3, 9):
            self.va.film(work(i, "F%d" % i, 2000, [i * 10], "f%d-1a2b3" % i))
        for u in list(self.va.pages):
            self.va.pages[u] = OSError("no network")
        with self.assertRaises(vabackup.Away):
            self.backup().round()
        self.assertEqual(len(set(self.va.urls())), 3)

    def test_a_title_vidangel_has_nothing_of_is_not_asked_for_every_day(self):
        self.va.map["movie/gone-1a2b3"] = "2026-12-01"
        self.va.pages[vidangel.url_movie_by_slug("none-1a2b3")] = {"results": []}
        self.va.map["movie/none-1a2b3"] = "2026-12-01"
        self.backup().round()
        self.va.asked.clear()
        self.backup().round()
        self.assertEqual(self.va.urls(), [])

    def shows(self):
        """Three shows of two episodes. "Mine" is his. "Told"'s summaries name a list its record does not
        offer; "Plain"'s name what it offers."""
        for sid, name, unoffered in ((50, "Mine", 1), (60, "Told", 1), (70, "Plain", 0)):
            seasons = []
            for season in (1, 2):
                eps = []
                for number in (1, 2):
                    eid = sid * 100 + season * 10 + number
                    eps.append(dict(work(eid, "E%d" % number, 2010, [eid * 10]), episode_number=number))
                    self.va.pages[vidangel.url_summary(eid)] = {"tag_set_id": eid * 10 + unoffered}
                    for tid in (eid * 10, eid * 10 + 1):
                        self.va.pages[vidangel.url_tag_set(tid)] = {"id": tid, "tags": [
                            dict(t, **u) for t, u in zip(preview(tid)["tags"], tagset(tid)["tags"])]}
                        self.va.pages[vidangel.url_preview(tid)] = preview(tid)
                seasons.append({"number": season, "episodes": eps + [{"id": sid * 100 + 99, "tag_count": 0}]})
            self.va.show({"id": sid, "slug": name.lower() + "-1a2b3", "title": name, "year": 2010, "seasons": seasons})

    def asked_of(self, kind, sid):
        made = {"summary": vidangel.url_summary, "preview": vidangel.url_preview, "tagset": vidangel.url_tag_set}[kind]
        tens = 1 if kind == "summary" else 10
        ids = [(sid * 100 + s * 10 + n) * tens + x for s in (1, 2) for n in (1, 2) for x in range(tens)]
        return [i for i in ids if made(i) in self.va.urls()]

    def test_every_show_is_kept_his_first(self):
        self.shows()
        b = self.backup(films=[{"key": "beta", "year": 2002}], shows=[{"key": "mine", "year": 2010}])
        b.round()
        self.assertEqual(sorted(b.index["shows"]), ["50", "60", "70"])
        slugs = [u.rsplit("=", 1)[-1] for u in self.va.urls() if "slug=" in u]
        self.assertEqual(slugs, ["the-beta-1a2b3", "mine-1a2b3", "alpha-1a2b3", "told-1a2b3", "plain-1a2b3"])
        self.assertEqual(b.status()["shows"], 3)
        self.assertEqual(sorted(b.index["shows"]["50"]["episodes"]), ["5011", "5012", "5021", "5022"])

    def test_an_episode_costs_one_question_and_its_summary_only_where_it_tells_something(self):
        """MEASURED 2026-12-29: a tag set holds all a preview has but the headings and the length. But on
        one show in thirteen (Monk) the summary names a list the show's record does not offer."""
        self.shows()
        self.backup(films=[{"key": "alpha", "year": 2001}], shows=[{"key": "mine", "year": 2010}]).round()
        for sid in (50, 60, 70):
            self.assertEqual(self.asked_of("preview", sid), [])
        self.assertEqual(self.asked_of("summary", 50), [5011, 5012, 5021, 5022], "his: every one")
        self.assertEqual(self.asked_of("summary", 60), [6011, 6012, 6021, 6022], "the first told of another list")
        self.assertEqual(self.asked_of("summary", 70), [7011, 7021], "one a season")
        self.assertEqual(self.asked_of("tagset", 70), [70110, 70120, 70210, 70220])
        self.assertEqual(len(self.asked_of("tagset", 60)), 8)

    def test_an_episode_kept_without_its_preview_reads_like_vidangels_answer(self):
        self.shows()
        self.backup(shows=[{"key": "mine", "year": 2010}]).round()
        got = vabackup.episode("Mine", 2010, 2, 1, self.root)
        self.assertEqual((got["tag_set_id"], got["episode_id"], got["preview"]["runtime"]), (50211, 5021, 6000))
        theirs = vidangel.extract_tags(preview(50211), vidangel.descriptions(tagset(50211)))
        self.assertEqual(got["tags"], theirs)
        self.assertEqual({t["root"] for t in theirs}, {"Language"}, "the headings are there")
        self.assertEqual([r[0] for r in vabackup.lists(self.root, 50, 5021)], [50211, 50210])
        self.assertIsNone(vabackup.episode("Mine", 2010, 3, 1, self.root))
        self.assertIsNotNone(vabackup.episode("Mine", None, 2, 1, self.root))
        self.assertIsNone(vabackup.episode("Mine", 1963, 2, 1, self.root), "another show of that name")

    def test_a_leaf_no_heading_is_known_of_is_asked_about_and_never_guessed(self):
        """Read as a scene of no heading it would be left in the film without a word."""
        self.shows()
        cats = CATS + [{"id": 91, "display_title": "Violence", "child_ids": [55], "default_type": "audiovisual"}]
        for tid in (70110, 70120):
            self.va.pages[vidangel.url_tag_set(tid)]["tags"][0]["category_id"] = 55
            self.va.pages[vidangel.url_preview(tid)] = dict(preview(tid), categories=cats)
            self.va.pages[vidangel.url_preview(tid)]["tags"][0]["category_id"] = 55
        b = self.backup()
        b.round()
        self.assertEqual(self.asked_of("preview", 70), [70110], "once: then the heading is known")
        self.assertEqual([t["root"] for t in vabackup.episode("Plain", 2010, 1, 2, self.root)["tags"]][:1], ["Violence"])
        b.store.write("tree", "categories", b"{\"categories\": [], \"loose\": []}")
        self.assertIsNone(vabackup.episode("Plain", 2010, 1, 2, self.root))

    def test_the_headings_are_read_off_the_previews_of_a_folder_that_has_none_yet(self):
        b = self.backup()
        b.round()
        os.remove(b.store.path("tree", "categories"))
        self.shows()
        self.backup().round()
        self.assertEqual([c["id"] for c in b.store.read("tree", "categories")["categories"]], [60, 90])
        self.assertIsNotNone(vabackup.episode("Plain", 2010, 1, 1, self.root))


class RunTests(Base):
    def setUp(self):
        super().setUp()
        store = vabackup.Store(self.root)          # begun by somebody: the engine goes on with it
        store.save_index({"films": {"99": {"title": "Old", "slug": "old-1a2b3", "lastmod": "x", "lists": []}}})

    def run_until(self, b, waits):
        """run(), stopped after that many waits longer than a question's gap."""
        def wait(s):
            self.va.wait(s)
            if s > 1 and len([w for w in self.va.waits if w > 1]) >= waits:
                b.stopping.set()
        b.wait = wait
        b.run()

    def test_refused_ends_it_for_good_and_says_so(self):
        self.va.pages[vidangel.url_summary(1)] = http(403)
        b = self.backup()
        b.run()
        self.assertEqual(self.said, ["backup_refused"])
        self.assertIsNotNone(b.status()["refused"])
        self.va.asked.clear()
        self.backup().run()
        self.assertEqual(self.va.asked, [])

    def test_a_round_a_day(self):
        b = self.backup()
        self.run_until(b, 25)
        self.assertEqual(len([u for _t, u in self.va.asked if u == vidangel.SITEMAP_URL]), 2)

    def test_the_first_fill_is_never_the_engines_own(self):
        """Five hours of questions are a person's to start. A folder filled elsewhere is found while
        the engine runs, and gone on with where it stands."""
        os.remove(os.path.join(self.root, "index.json"))
        b = self.backup()
        waits = []

        def wait(s):
            waits.append(s)
            if len(waits) == 2:
                full = vabackup.Backup(self.root, fetch=self.va.fetch, clock=lambda: self.va.now, wait=self.va.wait)
                full.film("alpha-1a2b3", "2026-12-01")
                full._save(now=True)
                self.va.asked.clear()
            elif b.index["round"].get("ended"):
                b.stopping.set()
        b.wait = wait
        with mock.patch.object(b, "round", wraps=b.round) as rounds:
            b.run()
        self.assertEqual(waits[:2], [vabackup.EMPTY_S] * 2)
        self.assertEqual(rounds.call_count, 1)
        self.assertEqual(sorted(b.index["films"]), ["1", "2"])
        self.assertNotIn(vidangel.url_movie_by_slug("alpha-1a2b3"), self.va.urls(), "what is there is not asked for")

    def test_a_fault_of_its_own_is_said_and_never_raised(self):
        b = self.backup()
        b.owned = lambda: 1 / 0
        self.run_until(b, 1)
        self.assertEqual(self.said, ["backup_failed"])


class StoreTests(Base):
    def test_the_same_answer_is_the_same_file(self):
        """The folder is kept in a repo of its own: a file is new there only when the answer is."""
        store, raw = vabackup.Store(self.root), json.dumps(preview(5)).encode()
        store.write("preview", 5, raw)
        path = store.path("preview", 5)
        with open(path, "rb") as f:
            first = f.read()
        self.assertEqual(first[4:8], b"\0\0\0\0", "no time in it")
        with open(path, "wb") as f:                      # as another machine's zlib packs it
            f.write(gzip.compress(raw, 1))
        with open(path, "rb") as f:
            theirs = f.read()
        store.write("preview", 5, raw)
        with open(path, "rb") as f:
            self.assertEqual(f.read(), theirs)
        store.write("preview", 5, raw + b" ")
        with open(path, "rb") as f:
            self.assertNotEqual(f.read(), theirs)


class ReadingTests(Base):
    def setUp(self):
        super().setUp()
        self.backup().round()

    def test_a_kept_film_reads_like_vidangels_answer(self):
        got = vabackup.film("Beta", 2002, 6000, self.root)
        self.assertEqual((got["work_id"], got["tag_set_id"], got["work"]["title"]), (2, 23, "The Beta"))
        self.assertEqual([t["description"] for t in got["tags"]], ["d*mn 0", "d*mn 1", "d*mn 2"])
        self.assertTrue(got["kept"])
        self.assertIsNone(vabackup.film("Gamma", 2002, 6000, self.root))
        self.assertIsNone(vabackup.film("Beta", 2002, 6000, os.path.join(self.tmp, "nowhere")))

    def test_the_copy_is_asked_first_and_vidangel_only_for_what_it_does_not_have(self):
        theirs = {"tags": [1], "tag_set_id": 99}
        with mock.patch.object(vidangel, "_movie_chain", return_value=(theirs, None)) as chain:
            for length in (6000, None):
                got, why = vidangel.timeline_for("Alpha", 2001, length, cache_dir=self.cache)
                self.assertEqual((got["tag_set_id"], why), (11, None))
            self.assertEqual(vidangel.timeline_for("Alpha", 2002, None, cache_dir=self.cache)[0]["tag_set_id"], 11)
            chain.assert_not_called()
            self.assertIs(vidangel.timeline_for("Gamma", 2001, 6000, cache_dir=self.cache)[0], theirs)
            self.assertIs(vidangel.timeline_for("Alpha", 2001, 6000, cache_dir=self.cache, refresh=True)[0], theirs)

    def test_another_film_of_the_same_name_is_not_answered_from_the_copy(self):
        """The copy may hold the first film and not yet its remake: as long and called the same, it
        scored just enough (title and length) to be taken for it."""
        theirs = {"tags": [1], "tag_set_id": 99}
        for title, year in (("Alpha", 2016), ("Alpha", None), ("Alpha Centauri", 2001)):
            self.assertIsNone(vabackup.film(title, year, 6000, self.root, sure=True))
            with mock.patch.object(vidangel, "_movie_chain", return_value=(theirs, None)):
                self.assertIs(vidangel.timeline_for(title, year, 6000, cache_dir=self.cache)[0], theirs, title)

    def test_a_dropped_title_nobody_knows_the_year_of_is_found_by_its_name(self):
        """VidAngel still answers for ten such by number, without a year or a length; its list has the length."""
        store = vabackup.Store(self.root)
        index = store.index()
        index["films"]["1"].update(year=None, runtime=None)
        store.save_index(index)
        with mock.patch.object(vidangel, "_movie_chain", lambda *a: (None, "no VidAngel work matched")):
            for length, found in ((None, True), (6010, True), (9000, False)):
                got = vidangel.timeline_for("Alpha", 2001, length, cache_dir=self.cache)[0]
                self.assertEqual(bool(got), found, length)
            self.assertIsNone(vidangel.timeline_for("Alpha Centauri", 2001, 6010, cache_dir=self.cache)[0])
            self.assertIsNone(vidangel.timeline_for("Beta", 2016, None, cache_dir=self.cache)[0])

    def test_nothing_waits_for_a_silent_vidangel(self):
        def silent(*a, **k):
            raise OSError("no network")
        with mock.patch.object(vidangel, "get_json", silent), mock.patch.object(vidangel, "_get_text", silent):
            got = vidangel.timeline_for("Alpha", 2001, 6000, cache_dir=self.cache)[0]
            self.assertEqual(got["tag_set_id"], 11)
            self.assertEqual(vidangel.timeline_for("Alpha", None, 6000, cache_dir=self.cache)[0]["tag_set_id"], 11)
            none, why = vidangel.timeline_for("Gamma", 2001, 6000, cache_dir=self.cache)
            self.assertIsNone(none)
            self.assertTrue(vidangel.unreachable(why))

    def test_a_film_vidangel_dropped_is_answered_from_the_copy(self):
        with mock.patch.object(vidangel, "_movie_chain", lambda *a: (None, "no VidAngel work matched")):
            for title in ("Alpha", "The Alpha Story"):
                self.assertEqual(vidangel.timeline_for(title, 2001, 6000, cache_dir=self.cache)[0]["work_id"], 1)

    def test_a_file_that_is_not_whole_is_no_list(self):
        for kind in ("preview", "tagset"):
            with open(vabackup.Store(self.root).path(kind, 11), "wb") as f:
                f.write(gzip.compress(b'{"tags": [')[:-4])
        self.assertIsNone(vabackup.film("Alpha", 2001, 6000, self.root))

    def test_every_other_list_comes_with_the_first_ones_numbers(self):
        def get_json(url, *a, **k):
            return json.loads(self.va.fetch(url))
        with mock.patch.object(vidangel, "get_json", get_json):
            own = vabackup.film("Beta", 2002, 6000, self.root)
            got = vidangel.other_lists(own, cache_dir=self.cache)
        self.assertEqual([t["tag_set_id"] for t in got], [21, 22])
        self.assertEqual([t["tag_id"] for t in got[0]["tags"]], [2300, 2301, 2302])
        self.assertEqual(got[0]["work_id"], 2)

    def test_the_other_lists_of_a_kept_film_are_the_copys_and_nobody_is_asked(self):
        with mock.patch.object(vidangel, "get_json", side_effect=AssertionError("asked VidAngel")):
            own = dict(vabackup.film("Beta", 2002, 6000, self.root), work={"id": 2})
            got = vidangel.other_lists(own, cache_dir=self.cache)
        self.assertEqual([t["tag_set_id"] for t in got], [21, 22])
        self.assertEqual([t["tag_id"] for t in got[0]["tags"]], [2300, 2301, 2302])


class BestListTests(unittest.TestCase):
    """Which of a title's lists is this file's (vidalign.best_list)."""

    def timeline(self, tid, at, ids=None):
        return {"tag_set_id": tid, "tags": [
            {"tag_id": (ids or range(1000))[i], "start": float(a // 6 * 6), "end": float(a // 6 * 6 + 6), "root": "Language",
             "type": "audio", "leaf_id": 60, "leaf": "", "mapped_to": "language"} for i, a in enumerate(at)]}

    def setUp(self):
        # Fifty words at no steady distance; the second list was made for a film with 90 s more in it.
        self.at = [40 + 97 * i + (i * i * 7) % 61 for i in range(50)]
        self.other = [a if i < 25 else a + 90 for i, a in enumerate(self.at)]
        self.events = [{"start": a + 0.5, "end": a + 1.0, "base": "damn", "heard": True} for a in self.at]

    def test_a_list_that_fits_is_taken_over_the_first_that_does_not(self):
        first, second = self.timeline(1, self.other), self.timeline(2, self.at)
        self.assertNotEqual(vidalign.best_list(first, self.events, [])[1]["verdict"], "fits")
        t, f, tried = vidalign.best_list(first, self.events, [second])
        self.assertEqual((t["tag_set_id"], f["verdict"], [r["tag_set_id"] for r in tried]), (2, "fits", [1, 2]))

    def test_the_first_stands_when_both_fit_as_well_or_neither_does(self):
        a, b = self.timeline(1, self.at), self.timeline(2, self.at)
        self.assertEqual(vidalign.best_list(a, self.events, [b])[0]["tag_set_id"], 1)
        a, b = self.timeline(1, self.other), self.timeline(2, self.other)
        self.assertEqual(vidalign.best_list(a, self.events, [b])[0]["tag_set_id"], 1)

    def test_one_that_lacks_an_entry_he_switched_is_not_taken(self):
        first, second = self.timeline(1, self.other), self.timeline(2, self.at, ids=range(1, 1001))
        self.assertEqual(vidalign.best_list(first, self.events, [second], keep={"3": "keep"})[0]["tag_set_id"], 2)
        self.assertEqual(vidalign.best_list(first, self.events, [second], keep={"0": "mute"})[0]["tag_set_id"], 1)


class DroppedTests(Base):
    """What VidAngel dropped stays (decided 2026-12-29): on the pages and in the run, from the copy alone."""
    LIB = {"at": 1, "error": None, "unsure": [], "movies": [catalog.entry("/M/Movies/The Beta (2002)")], "shows": []}

    def setUp(self):
        super().setUp()
        self.addCleanup(vabackup._READ.clear)
        beta = dict(work(2, "The Beta", 2002, [21, 22], "the-beta-1a2b3"), type="movie", genres=["Drama"], rating="R")
        self.va.film(beta, lastmod="2026-12-02", summary=23)
        self.show = {"id": 50, "type": "show", "title": "Gamma", "year": 2010, "slug": "gamma-1a2b3", "rating": "TV-MA", "genres": ["Drama"], "seasons": [
            {"number": 1, "episodes": [{"id": 51, "episode_number": 1, "season_number": 1, "tag_count": 3, "offerings": [{"tag_set_id": 71}]}]}]}
        self.va.pages[vidangel.url_summary(51)] = {"tag_set_id": 71}
        self.va.pages[vidangel.url_preview(71)], self.va.pages[vidangel.url_tag_set(71)] = preview(71), tagset(71)
        self.va.show(self.show)
        self.va.show({"id": 60, "type": "show", "title": "Delta", "year": 2011, "slug": "delta-1a2b3", "seasons": []})
        self.b = self.backup()
        self.b.round()
        self.offers = {"genres": [{"name": "Drama", "value": "drama"}], "ratings": [], "orders": [{"name": "Popular", "value": "-popularity"}]}

    def drop(self, slugs=("the-beta-1a2b3", "gamma-1a2b3")):
        """Their records 404, they are out of the site map, and so is every list of theirs; a day goes by."""
        self.va.map = {k: v for k, v in self.va.map.items() if k.split("/")[1] not in slugs}
        for url in [u for u in self.va.pages if any(s in u for s in slugs) or u in {
                f(n) for n in (2, 51, 21, 22, 23, 71) for f in (vidangel.url_summary, vidangel.url_preview, vidangel.url_tag_set)}]:
            del self.va.pages[url]
        self.va.now += 2 * vabackup.ROUND_S
        self.b.round()

    def web(self, request, timeout=None):
        url = request.full_url
        if "content/v2/works/?" in url:
            raw = b'{"results": []}'
        else:
            raw = self.va.fetch(url)
        return mock.MagicMock(__enter__=lambda s: mock.Mock(read=lambda *a: raw))

    def pages(self):
        return mock.patch.multiple(catalog.vidangel, DEFAULT_CACHE=self.cache), mock.patch.object(catalog, "offered", return_value=self.offers), \
            mock.patch("urllib.request.urlopen", self.web)

    def test_a_dropped_film_stands_on_every_page_and_is_processed(self):
        self.drop()
        self.assertEqual({e["title"]: bool(e.get("gone")) for e in self.b.index["films"].values()}, {"Alpha": False, "The Beta": True})
        a, b, c = self.pages()
        with a, b, c:
            got = catalog.title("movie", "the-beta-1a2b3", self.LIB, {})
            self.assertTrue(got["ok"], got)
            self.assertEqual((got["title"]["title"], got["title"]["tags"], got["title"]["status"], got["title"]["genres"]), ("The Beta", 3, "here", ["Drama"]))
            self.assertEqual([w["title"] for w in catalog.titles(self.LIB, {}, genre="drama")["works"]], ["The Beta", "Gamma"])
            self.assertEqual([w["title"] for w in catalog.titles(self.LIB, {}, kind="movie")["works"]], ["The Beta"])
            self.assertEqual([r["name"] for r in catalog.home("show", self.LIB, {})["rows"]], ["Drama"])
            self.assertEqual([w["title"] for w in catalog.search("beta", self.LIB, {}, slugs=lambda: ["alpha-1a2b3"])["works"]], ["The Beta"])
            tiles = catalog.filters(2)
            self.assertTrue(tiles["ok"])
            self.assertEqual(sum(t["count"] for t in tiles["tiles"]), 3)
            self.assertEqual(catalog.related(2, self.LIB, {}), {"ok": True, "works": []})
            timeline, why = vidangel.timeline_for("The Beta", 2002, 6000, cache_dir=self.cache)
            self.assertEqual((why, timeline["work_id"], len(timeline["tags"])), (None, 2, 3))
            own = catalog.owned(self.LIB, {}, {k: vabackup.known(self.root, k) for k in catalog.KINDS}, {"movie": [], "show": []})
            self.assertEqual([(w["title"], w["slug"], w["filters"], w["group"]) for w in own], [("The Beta", "the-beta-1a2b3", True, "R")])

    def test_so_does_a_dropped_show_with_its_episodes(self):
        self.drop()
        a, b, c = self.pages()
        with a, b, c:
            got = catalog.title("show", "gamma-1a2b3", self.LIB, {})
            self.assertTrue(got["ok"], got)
            self.assertEqual([(e["number"], e["status"]) for e in got["title"]["seasons"][0]["episodes"]], [(1, "away")])
            self.assertEqual([w["title"] for w in catalog.search("gamma", self.LIB, {}, slugs=lambda: [])["works"]], ["Gamma"])
            self.assertEqual(sum(t["count"] for t in catalog.filters(51)["tiles"]), 3)
            timeline, why = vidangel.timeline_for_episode("Gamma", 2010, 1, 1, cache_dir=self.cache)
            self.assertEqual((why, timeline["episode_id"], len(timeline["tags"])), (None, 51, 3))
            self.assertIsNone(vabackup.episode("Gamma", 2010, 1, 4, self.root))
            with mock.patch.object(vidangel, "find_episode", wraps=vidangel.find_episode) as asked:
                vidangel.timeline_for_episode("Gamma", 2010, 1, 1, cache_dir=self.cache, said="Its Title")
            self.assertEqual(asked.call_args[0][3], "Its Title", "the copy goes by the title too")

    def test_a_record_that_counts_nothing_any_more_is_no_other_case(self):
        """MEASURED 2026-12-29: 198 films have a record at VidAngel with no entry in it, and their lists here."""
        gone = dict(self.va.pages[vidangel.url_movie_by_slug("the-beta-1a2b3")]["results"][0], tag_count=0, offerings=[])
        self.va.pages[vidangel.url_movie_by_slug("the-beta-1a2b3")] = {"results": [gone]}
        self.va.pages[vidangel.url_summary(2)] = {}
        self.va.map["movie/the-beta-1a2b3"] = "2026-12-28"
        self.show["seasons"][0]["episodes"][0].update(tag_count=0, offerings=[])
        self.b.round()
        self.assertEqual(len(self.b.index["films"]["2"]["lists"]), 3)
        a, b, c = self.pages()
        with a, b, c:
            got = catalog.title("movie", "the-beta-1a2b3", self.LIB, {})["title"]
            self.assertEqual((got["tags"], got["status"]), (3, "here"))
            self.assertEqual([w["title"] for w in catalog.titles(self.LIB, {}, kind="movie")["works"]], ["The Beta"])
            self.assertEqual(sum(t["count"] for t in catalog.filters(2)["tiles"]), 3)
            self.assertEqual(catalog.title("show", "gamma-1a2b3", self.LIB, {})["title"]["seasons"][0]["episodes"][0]["status"], "away")

    def test_what_the_site_map_names_again_is_back_and_half_a_site_map_drops_nothing(self):
        films = self.b.index["films"]
        self.drop()
        self.b._mark_gone("films", {"alpha-1a2b3": "1", "the-beta-1a2b3": "1"})
        self.assertFalse(any(e.get("gone") for e in films.values()))
        films.update({str(n): {"slug": "x-%d" % n} for n in range(100, 110)})
        self.b._mark_gone("films", {"alpha-1a2b3": "1"})
        self.assertFalse(any(e.get("gone") for e in films.values()))

    def test_what_has_no_rating_is_known_here(self):
        """VidAngel's lists leave it out as soon as they are asked by rating (catalog.titles)."""
        self.assertEqual([w["title"] for w in vabackup.unrated(self.root, "movie", catalog.RATED)], ["Alpha"])
        self.assertEqual(vabackup.unrated(self.root, "show", catalog.RATED), [], "Delta has no filters")
        a, b, c = self.pages()
        with a, b, c, mock.patch.dict(self.offers, ratings=[{"name": "R/TV-MA", "value": "17,18"}]):
            self.assertEqual([w["title"] for w in catalog.titles(self.LIB, {}, ratings="R")["works"]], ["Alpha"])
            self.assertEqual(catalog.titles(self.LIB, {}, ratings="PG")["works"], [])

    def test_one_dropped_before_its_year_was_noted_is_known_by_its_name(self):
        gone = {"type": "movie", "title": "Unheard", "year": None, "gone": True}
        self.assertEqual(catalog.mark(gone, {"at": 1, "movies": [catalog.entry("/M/Movies/Unheard (2019)")], "shows": []}, {})["status"], "here")
        two = [catalog.entry("/M/Movies/Unheard (%d)" % y) for y in (1990, 2019)]
        self.assertIsNone(catalog.mark(gone, {"at": 1, "movies": two, "shows": []}, {})["status"], "either could be meant")


class AdoptTests(Base):
    def test_what_another_archive_kept_is_added_and_vidangels_own_stands(self):
        b = self.backup()
        b.round()
        src = os.path.join(self.root, vabackup.INCOMING)
        for kind, key, what in (("preview", 77, preview(77)), ("tagset", 77, tagset(77)), ("preview", 11, preview(11, 1)),
                                ("movie", 9, work(9, "Dropped", 1999, [], "dropped"))):
            os.makedirs(os.path.join(src, kind), exist_ok=True)
            with open(os.path.join(src, kind, "%s.json" % key), "w") as f:
                json.dump(what, f)
        with open(os.path.join(src, "lists.json"), "w") as f:
            json.dump([{"tag_set_id": 77, "work_id": 9, "title": "Dropped", "year": 1999, "at": "2023", "url": "u"},
                       {"tag_set_id": 11, "work_id": 1}, {"tag_set_id": 78, "work_id": 9}, {"work_id": 9}], f)
        again = os.path.join(self.tmp, "again")
        shutil.copytree(src, again)
        b.take_in()
        self.assertEqual(self.said, ["backup_adopted"])
        self.assertEqual(vabackup.adopt(again, b.store, b.index), {"lists": 0, "films": 0, "shows": 0})
        self.assertFalse(os.path.exists(src))
        b.take_in()
        self.assertEqual(self.said, ["backup_adopted"])
        self.assertEqual(len(vabackup.Store(self.root).read("preview", 11)["tags"]), 3)
        got = vabackup.film("Dropped", 1999, 6000, self.root)
        self.assertEqual((got["tag_set_id"], got["work_id"], len(got["tags"])), (77, 9, 3))
        self.assertEqual([(w["title"], w["slug"], w["tag_count"]) for w in vabackup.dropped(self.root, "movie")], [("Dropped", "dropped", 3)])

    def handed(self, rows):
        src = os.path.join(self.tmp, "handed")
        for kind, make in (("preview", preview), ("tagset", tagset)):
            os.makedirs(os.path.join(src, kind), exist_ok=True)
            for r in rows:
                with open(os.path.join(src, kind, "%s.json" % r["tag_set_id"]), "w") as f:
                    json.dump(make(r["tag_set_id"]), f)
        with open(os.path.join(src, "lists.json"), "w") as f:
            json.dump(rows, f)
        return src

    def test_a_shows_lost_episodes_stand_in_its_record_again(self):
        store, index = vabackup.Store(self.root), vabackup.Store(self.root).index()
        told = {"id": 700, "title": "Harbour", "year": 2005, "slug": "harbour-1a2b3", "type": "show", "seasons": [
            {"number": n, "title": "Season %d" % n, "episodes": [{"id": n * 10 + k, "episode_number": k, "season_number": n, "title": "Told %d" % k,
                                                                 "runtime": 2700, "tag_count": 5} for k in (1, 3)]} for n in (1, 4)]}
        store.write("show", 700, json.dumps(told).encode())
        index["shows"]["700"] = {"title": "Harbour", "year": 2005, "slug": "harbour-1a2b3", "episodes": {}}
        of = {"show": "Harbour", "show_year": 2005, "show_id": 700, "runtime": 2800, "from": "found"}
        rows = [dict(of, tag_set_id=81, work_id=21, season=2, number=2, title="Lost Lantern"),
                dict(of, tag_set_id=82, work_id=22, season=1, number=2, title="Low Tide"),
                dict(of, tag_set_id=83, work_id=23, season=1, number=3, title="Not Told"),
                {"tag_set_id": 84, "work_id": 31, "show": "Orchard", "show_year": 2010, "season": 3, "number": 1, "from": "found", "rating": "TV-MA"},
                {"tag_set_id": 85, "work_id": 32, "show": "Orchard", "show_year": 2010, "season": 3, "number": 2, "from": "found"},
                {"tag_set_id": 86, "work_id": 5, "title": "Ladder", "year": 2003, "from": "found", "runtime": 6000},
                {"tag_set_id": 87, "work_id": 6, "unnamed": True}]
        src = self.handed(rows)
        self.assertEqual(vabackup.adopt(src, store, index), {"lists": 6, "films": 1, "shows": 2})
        self.assertEqual(vabackup.adopt(src, store, index), {"lists": 0, "films": 0, "shows": 0}, "a second time adds nothing")
        store.save_index(index)

        def shape(w):
            return [(s["number"], [(e["episode_number"], e["title"], e["tag_count"]) for e in s["episodes"]]) for s in w["seasons"]]
        want = [(1, [(1, "Told 1", 5), (2, "Low Tide", 3), (3, "Told 3", 5)]), (2, [(2, "Lost Lantern", 3)]), (4, [(1, "Told 1", 5), (3, "Told 3", 5)])]
        self.assertEqual(shape(vabackup.work(self.root, "show", "harbour-1a2b3")), want)
        self.assertEqual(shape(vabackup.counted(self.root, "show", told)), want, "VidAngel's own answer of today is filled up too")
        self.assertEqual(len(told["seasons"]), 2)
        got = vabackup.episode("Harbour", 2005, 2, "S02E01", self.root, True, "Lost Lantern")
        self.assertEqual((got["tag_set_id"], got["episode_id"], got["episode_title"], got["episode_runtime"]), (81, 21, "Lost Lantern", 2800))
        self.assertIsNone(vabackup.episode("Harbour", 2005, 2, "S02E02", self.root, True, "Another"), "its number against its title")
        self.assertEqual(vabackup.episode("Harbour", 2005, 2, "S02E02", self.root, True)["tag_set_id"], 81)

        ours = [w for w in vabackup.dropped(self.root, "show")]
        self.assertEqual([(w["title"], w["rating"], w["slug"], shape(w)) for w in ours],
                         [("Orchard", "TV-MA", "orchard-%d" % (vabackup.OURS + 31), [(3, [(1, None, 3), (2, None, 3)])])])
        self.assertEqual(vabackup.episode("Orchard", 2010, 3, 2, self.root, True)["show"], "Orchard")
        self.assertEqual(len(vabackup.list_of(self.root, 32)["tags"]), 3)
        self.assertEqual([w["title"] for w in vabackup.dropped(self.root, "movie")], ["Ladder"], "one without a name is shown nowhere")
        self.assertEqual((vabackup._index(self.root)["unnamed"], store.has("preview", 87)), ({"6": 87}, True))
        self.assertEqual(vabackup._index(self.root)["films"]["5"]["from"], "found")

        page = catalog._seasons(vabackup.work(self.root, "show", "harbour-1a2b3"), {"status": "here", "path": "/S/Harbour (2005)"}, {},
                                lambda show: [{"ep": "S02E01", "name": n, "path": "/S/" + n, "holds": ["S02E01"]} for n in ("S02E01 Lost Lantern.mkv",)])
        self.assertEqual([(e["title"], e["status"], e["path"]) for e in page[1]["episodes"]], [("Lost Lantern", "here", "/S/S02E01 Lost Lantern.mkv")])

    def test_a_round_keeps_what_was_found(self):
        b = self.backup(shows=["Gamma (2010)"])
        b.index["shows"]["5"] = {"title": "Gamma", "episodes": {"900": {"tag_count": 3, "season": 9, "number": 1, "lists": [{"tag_set_id": 90}]}}}
        self.va.pages[vidangel.BASE + "content/v2/shows/?slug=gamma-1a2b3"] = {"results": [{"id": 5, "title": "Gamma", "year": 2010, "seasons": []}]}
        b.show("gamma-1a2b3", "2026")
        self.assertEqual(b.index["shows"]["5"]["episodes"]["900"]["season"], 9)

    def test_a_folder_that_cannot_be_read_is_said_once_and_put_aside(self):
        src = os.path.join(self.root, vabackup.INCOMING)
        os.makedirs(src)
        with open(os.path.join(src, "lists.json"), "w") as f:
            f.write("{not json")
        b = self.backup()
        b.take_in()
        b.take_in()
        self.assertEqual(self.said, ["backup_failed"])


if __name__ == "__main__":
    unittest.main()
