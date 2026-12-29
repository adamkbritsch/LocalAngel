#!/usr/bin/python3
"""engine/test_catalog.py — VidAngel's catalogue beside what is on the NAS. Nothing here asks
VidAngel or the NAS: `catalog._get` and the listings are stood in for."""
import os
import shutil
import tempfile
import unittest
import urllib.error

import catalog


def work(title, year=None, slug=None, kind="movie", tags=9, wid=1, **kw):
    return dict({"id": wid, "slug": slug or catalog.vidangel.slugify(title) + "-ab12c", "type": kind,
                 "title": title, "year": year, "tag_count": tags, "mpaa_rating": "R",
                 "poster_url": "https://p/x.jpg", "runtime": 6000}, **kw)


def tile(title, **kw):
    """A title as the browse rows have it: other field names, and no year."""
    w = work(title, **kw)
    return {"id": w["id"], "slug": w["slug"], "type": w["type"], "item_type": w["type"], "name": title,
            "rating": "R", "poster": "https://p/x.jpg", "tag_count": w["tag_count"], "offers": []}


def shelf(*movies, **kw):
    lib = {"at": 1000.0, "movies": [], "shows": [], "error": None}
    lib["movies"] = [catalog.entry("/Media/Movies/" + m) for m in movies]
    lib["shows"] = [catalog.entry("/Media/TV-Shows/" + s) for s in kw.get("shows", ())]
    return lib


class TidyTests(unittest.TestCase):
    def test_both_shapes_come_out_the_same(self):
        a, b = catalog.tidy(work("Drive", 2011)), catalog.tidy(tile("Drive"))
        for k in ("id", "slug", "type", "title", "rating", "poster", "tags"):
            self.assertEqual(a[k], b[k], k)
        self.assertEqual((a["year"], b["year"]), (2011, None))

    def test_a_movie_nobody_has_marked_cannot_be_processed_and_a_show_says_so_per_episode(self):
        rows = [work("A", tags=0), work("B", tags=3), work("C", kind="show", tags=0), {"id": 3}, "junk",
                work("D", kind="collection")]
        self.assertEqual([w["title"] for w in catalog.usable(rows)], ["B", "C"])

    def test_only_a_picture_from_the_web_is_passed_on(self):
        self.assertIsNone(catalog.tidy(work("A", poster_url="file:///etc/passwd"))["poster"])


class MarkTests(unittest.TestCase):
    """The mark on a title: in the queue, on the NAS, or still to be downloaded."""

    def mark(self, w, lib, queue=()):
        m = catalog.mark(catalog.tidy(w), lib, list(queue))
        return m["status"], m.get("path")

    def test_the_three_marks(self):
        lib = shelf("Drive (2011)", "Pulp Fiction (1994)")
        self.assertEqual(self.mark(work("Drive", 2011), lib), ("here", "/Media/Movies/Drive (2011)"))
        self.assertEqual(self.mark(work("Heat", 1995), lib), ("away", None))
        q = "/Media/Movies/Drive (2011)/Drive (2011) {edition-Theatrical} [2160p].mkv"
        self.assertEqual(self.mark(work("Drive", 2011), lib, [q]), ("queued", q))

    def test_a_remake_is_another_film(self):
        lib = shelf("The Grinch (2018)")
        self.assertEqual(self.mark(work("The Grinch", 2000), lib)[0], "away")
        self.assertEqual(self.mark(work("The Grinch", 2018), lib)[0], "here")
        self.assertEqual(self.mark(work("The Grinch", 2019), lib)[0], "here", "one year apart is a release date")

    def test_the_nearest_year_wins(self):
        lib = shelf("Robin Hood (2018)", "Robin Hood (2019)")
        self.assertEqual(self.mark(work("Robin Hood", 2019), lib)[1], "/Media/Movies/Robin Hood (2019)")

    def test_folder_names_are_not_vidangels_spelling(self):
        lib = shelf("Ocean's Eleven (2001)", "50 50 (2011)", "Amelie (2001) {edition-Extended}")
        for t, y in (("Ocean’s Eleven", 2001), ("50/50", 2011), ("Amélie", 2001)):
            self.assertEqual(self.mark(work(t, y), lib)[0], "here", t)

    def test_a_show_is_looked_for_among_the_shows(self):
        lib = shelf("Silo (2023)", shows=["Breaking Bad", "Lost (2004)"])
        self.assertEqual(self.mark(work("Silo", 2023, kind="show"), lib)[0], "away")
        self.assertEqual(self.mark(work("Breaking Bad", 2008, kind="show"), lib)[0], "here")
        self.assertEqual(self.mark(work("Lost", 2004, kind="show"), lib)[0], "here")

    def test_a_nas_nobody_could_read_marks_nothing(self):
        """Unknown is not a no: "still to be downloaded" would be a guess."""
        self.assertEqual(self.mark(work("Drive", 2011), None), (None, None))
        self.assertEqual(self.mark(work("Drive", 2011), {"at": None, "movies": [], "shows": []}), (None, None))

    def test_a_title_without_a_year_that_might_be_here_is_not_guessed(self):
        lib = shelf("The Grinch (2018)")
        self.assertEqual(self.mark(tile("The Grinch"), lib), (None, None))
        self.assertEqual(self.mark(tile("Heat"), lib), ("away", None), "no film of that name at any year")


class _Fake(unittest.TestCase):
    def setUp(self):
        self.asked, self.answers = [], {}
        cache = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, cache, True)
        self._cache, catalog.vidangel.DEFAULT_CACHE = catalog.vidangel.DEFAULT_CACHE, cache
        self.addCleanup(lambda: setattr(catalog.vidangel, "DEFAULT_CACHE", self._cache))
        self._get, catalog._get = catalog._get, self.get
        self.addCleanup(lambda: setattr(catalog, "_get", self._get))

    def get(self, url, key, max_age):
        self.asked.append(url)
        for part, answer in self.answers.items():
            if part in url:
                if isinstance(answer, Exception):
                    raise answer
                return answer(url) if callable(answer) else answer
        raise urllib.error.URLError("no route to host")


class PagesTests(_Fake):
    LIB = shelf("The Grinch (2018)", "Drive (2011)")

    def test_the_rows_carry_marks_and_ask_the_year_only_where_it_matters(self):
        self.answers["categories-v2/"] = [
            {"name": "New", "slug": "new", "works": [tile("The Grinch", slug="grinch-1"), tile("Heat")]},
            {"name": "Empty", "slug": "e", "works": [tile("X", tags=0)]}]
        self.answers["movies/?slug=grinch-1"] = {"results": [work("The Grinch", 2000)]}
        page = catalog.home("movie", self.LIB, [])
        self.assertTrue(page["ok"], page)
        self.assertEqual([r["name"] for r in page["rows"]], ["New"], "a row with nothing to process is not a row")
        self.assertEqual([(w["title"], w["year"], w["status"]) for w in page["rows"][0]["works"]],
                         [("The Grinch", 2000, "away"), ("Heat", None, "away")])
        self.assertEqual(len([u for u in self.asked if "slug=" in u]), 1)
        self.assertIn("media_type=movies", self.asked[0])

    def test_a_list_is_asked_for_the_way_vidangels_page_asks(self):
        self.answers["works/"] = {"results": [work("Drive", 2011)] * 100}
        page = catalog.titles(self.LIB, [], kind="movie", genre="crime", order="title", ratings=["PG", "G"], offset=100)
        for part in ("type=movie", "genre=crime", "order_by=title", "maturities=8%2C9", "offset=100", "limit=100"):
            self.assertIn(part, self.asked[0])
        self.assertEqual((page["more"], page["next"]), (True, 200))
        self.assertEqual(page["works"][0]["status"], "here")

    def test_what_nobody_offers_is_not_passed_on(self):
        self.answers["works/"] = {"results": []}
        page = catalog.titles(self.LIB, [], kind="x&y=1", genre="../etc", order="drop table", ratings=["Q"], offset="z")
        self.assertTrue(page["ok"])
        for bad in ("x&y", "..", "drop", "maturities", "Q"):
            self.assertNotIn(bad, self.asked[0])
        self.assertIn("offset=0", self.asked[0])

    def test_a_search_adds_the_titles_vidangels_own_index_leaves_out(self):
        """Drive (2011) is in the site map and not in the search index."""
        self.answers["works/"] = {"results": [work("Driven", 2019, slug="driven-1")]}
        self.answers["movies/?slug=drive-6bfce"] = {"results": [work("Drive", 2011, slug="drive-6bfce")]}
        page = catalog.search("drive", self.LIB, [], slugs=lambda: ["drive-6bfce", "driven-1", "overdrive-77"])
        self.assertEqual([(w["title"], w["status"]) for w in page["works"]], [("Drive", "here"), ("Driven", "away")])

    def test_a_title_that_begins_with_the_is_found_by_its_name(self):
        """The Hateful Eight has filters and is in no search answer. What is typed loses its "the",
        the site map's addresses keep theirs, so no such title was ever found (2026-12-28)."""
        self.answers["works/"] = {"results": []}
        self.answers["movies/?slug=the-hateful-eight-27ba0"] = {"results": [work("The Hateful Eight", 2015, slug="the-hateful-eight-27ba0")]}
        for typed in ("The Hateful Eight", "hateful eight", "hatefu", "eight"):
            page = catalog.search(typed, self.LIB, [], slugs=lambda: ["the-hateful-eight-27ba0", "freight-1a2b3"])
            self.assertEqual([w["title"] for w in page["works"]], ["The Hateful Eight"], typed)

    def test_the_title_typed_comes_before_the_ones_that_only_hold_its_words(self):
        self.answers["works/"] = {"results": []}
        many = ["a-%d-saw-1a2b%d" % (i, i) for i in range(9)] + ["saw-ii-99999", "saw-12345"]
        for s in many:
            self.answers["movies/?slug=" + s] = {"results": [work(s, 2004, slug=s)]}
        got = [w["slug"] for w in catalog.search("saw", self.LIB, [], slugs=lambda: many)["works"]]
        self.assertEqual(got[:2], ["saw-12345", "saw-ii-99999"])

    def test_the_films_no_service_streams_are_gathered_and_listed(self):
        """VidAngel's lists hold what a streaming service has today. Drive has 85 filters and is on
        none, and Expurgate plays his own file: 585 of the site map's 3,456 films were in no list."""
        self.answers["works/"] = {"results": [work("Heat", 1995, slug="heat-11111")]}
        self.answers["movies/?slug=drive-6bfce"] = {"results": [work("Drive", 2011, slug="drive-6bfce", mpaa_rating=None, rating="R")]}
        self.answers["movies/?slug=the-walk-838bc"] = {"results": [work("The Walk", 2015, slug="the-walk-838bc")]}
        self.answers["movies/?slug=lion-5282d"] = {"results": [work("Lion", 2016, slug="lion-5282d", tags=0)]}
        self.assertEqual(catalog.titles(self.LIB, [], category=catalog.NOT_STREAMING)["works"], [])
        index = ["heat-11111", "drive-6bfce", "the-walk-838bc", "lion-5282d"]
        self.assertTrue(catalog.gather(slugs=lambda: index))
        self.assertFalse([u for u in self.asked if "slug=heat" in u], "a title in the lists is not asked for again")
        page = catalog.titles(self.LIB, [], category=catalog.NOT_STREAMING)
        self.assertEqual([(w["title"], w["status"]) for w in page["works"]], [("Drive", "here"), ("The Walk", "away")])
        self.assertFalse(page["more"])
        by_name = catalog.titles(self.LIB, [], category=catalog.NOT_STREAMING, order="-title")
        self.assertEqual([w["title"] for w in by_name["works"]], ["The Walk", "Drive"])
        self.assertEqual(catalog.titles(self.LIB, [], category=catalog.NOT_STREAMING, kind="show")["works"], [])

    def test_they_are_the_last_row_of_browse_and_of_movies_and_no_row_of_shows(self):
        self.answers["categories-v2"] = [{"name": "Top 10", "slug": "top", "works": [tile("Heat")]}]
        self.answers["works/"] = {"results": []}
        self.answers["movies/?slug=drive-6bfce"] = {"results": [work("Drive", 2011, slug="drive-6bfce")]}
        self.assertEqual(len(catalog.home(None, self.LIB, [])["rows"]), 1)
        catalog.gather(slugs=lambda: ["drive-6bfce"])
        for kind, rows in ((None, ["Top 10", "Not Streaming Right Now"]), ("movie", ["Top 10", "Not Streaming Right Now"]), ("show", ["Top 10"])):
            page = catalog.home(kind, self.LIB, [])
            self.assertEqual([r["name"] for r in page["rows"]], rows, kind)
        self.assertEqual(catalog.home(None, self.LIB, [])["rows"][-1]["works"][0]["status"], "here")

    def test_it_gathers_once_a_day_behind_the_page_and_never_twice_at_once(self):
        runs, real = [], catalog.gather
        self.addCleanup(lambda: setattr(catalog, "gather", real))
        self.addCleanup(lambda: catalog._gathered.update(tried=None))
        catalog.gather = lambda: runs.append(1)

        def soon():
            catalog.gather_soon()
            with catalog._GATHERING:        # held until the one it started is done
                pass
        catalog._gathered["tried"] = None
        soon()
        soon()
        self.assertEqual(len(runs), 1, "one that failed is not tried again at every page")
        catalog._gathered["tried"] = 1.0
        soon()
        self.assertEqual(len(runs), 2)
        self.answers["works/"] = {"results": []}
        self.answers["movies/?slug=drive-6bfce"] = {"results": [work("Drive", 2011, slug="drive-6bfce")]}
        real(slugs=lambda: ["drive-6bfce"])
        catalog._gathered["tried"] = 1.0
        soon()
        self.assertEqual(len(runs), 2, "gathered today")

    def test_a_gathering_that_fails_leaves_the_last_one(self):
        self.answers["works/"] = {"results": []}
        self.answers["movies/?slug=drive-6bfce"] = {"results": [work("Drive", 2011, slug="drive-6bfce")]}
        self.assertTrue(catalog.gather(slugs=lambda: ["drive-6bfce"]))
        self.assertFalse(catalog.gather(slugs=lambda: []), "a site map nobody answered with is not an empty one")
        del self.answers["works/"]
        self.assertFalse(catalog.gather(slugs=lambda: ["drive-6bfce"]))
        self.assertEqual(len(catalog.titles(self.LIB, [], category=catalog.NOT_STREAMING)["works"]), 1)

    def test_nobody_answering_is_said_and_is_not_an_empty_page(self):
        for page in (catalog.home(None, self.LIB, []), catalog.titles(self.LIB, []),
                     catalog.search("drive", self.LIB, [], slugs=lambda: []),
                     catalog.title("movie", "drive-6bfce", self.LIB, [])):
            self.assertFalse(page["ok"])
            self.assertIn("could not be reached", page["reason"])


class TitlePageTests(_Fake):
    def test_a_movie(self):
        self.answers["movies/?slug="] = {"results": [work("Drive", 2011, wid=1249, description="A driver.",
                                                         genres=[{"name": "Crime"}, "Drama"], backdrop_url="https://p/b.jpg")]}
        self.answers["filter-summary"] = {"tag_set_id": 5, "f_words": 14, "profanity": 20, "blasphemy": 3,
                                          "sex_nudity_minutes": 0.6, "extreme_violence_minutes": 2.25}
        p = catalog.title("movie", "drive-6bfce", shelf("Drive (2011)"), [])
        t = p["title"]
        self.assertEqual((t["title"], t["status"], t["path"], t["genres"], t["description"]),
                         ("Drive", "here", "/Media/Movies/Drive (2011)", ["Crime", "Drama"], "A driver."))
        self.assertEqual(t["counts"], {"f_words": 14, "profanity": 20, "blasphemy": 3,
                                       "sex_nudity_minutes": 0.6, "extreme_violence_minutes": 2.25})

    def test_a_film_that_is_here_brings_its_files(self):
        """What the page's button adds is a file, and only the folder is known from the listing."""
        self.answers["movies/?slug="] = {"results": [work("Drive", 2011)]}
        folder = "/Media/Movies/Drive (2011)"
        rows = [{"name": "Drive (2011) {edition-Filtered PG}.mkv", "size": 9, "dir": False, "path": folder + "/f.mkv"},
                {"name": "Drive (2011) [2160p].mkv", "size": 8, "dir": False, "path": folder + "/a.mkv"}]
        asked = []
        t = catalog.title("movie", "drive-6bfce", shelf("Drive (2011)"), [],
                          files=lambda p: asked.append(p) or rows)["title"]
        self.assertEqual((asked, [f["path"] for f in t["files"]]), ([folder], [folder + "/a.mkv"]))
        t = catalog.title("movie", "drive-6bfce", shelf("Drive (2011)"), [], files=lambda p: None)["title"]
        self.assertEqual((t["status"], t["files"]), ("here", None), "a folder nobody could read is not an empty one")

    def test_a_folder_with_no_film_in_it_is_a_film_still_to_be_downloaded(self):
        self.answers["movies/?slug="] = {"results": [work("Drive", 2011)]}
        t = catalog.title("movie", "drive-6bfce", shelf("Drive (2011)"), [], files=lambda p: [])["title"]
        self.assertEqual((t["status"], t["path"]), ("away", None))

    def test_a_film_lying_loose_is_its_own_file(self):
        self.answers["movies/?slug="] = {"results": [work("Drive", 2011)]}
        t = catalog.title("movie", "drive-6bfce", shelf("Drive (2011).mkv"), [], files=lambda p: self.fail("a file is not a folder"))
        self.assertEqual([f["path"] for f in t["title"]["files"]], ["/Media/Movies/Drive (2011).mkv"])

    def test_the_counts_are_a_nicety(self):
        self.answers["movies/?slug="] = {"results": [work("Drive", 2011)]}
        p = catalog.title("movie", "drive-6bfce", shelf(), [])
        self.assertTrue(p["ok"])
        self.assertIsNone(p["title"]["counts"])

    def test_a_show_marks_each_episode(self):
        eps = [{"id": 1, "episode_number": 1, "season_number": 1, "title": "One", "tag_count": 4, "runtime": 3000},
               {"id": 2, "episode_number": 2, "season_number": 1, "title": "Two", "tag_count": 4},
               {"id": 3, "episode_number": 3, "season_number": 1, "title": "Three", "tag_count": 0},
               {"id": 4, "episode_number": 4, "season_number": 1, "title": "Four", "tag_count": 4}]
        self.answers["shows/?slug="] = {"results": [work("Silo", 2023, kind="show", tags=None,
                                                        seasons=[{"number": 1, "title": "Season 1", "episodes": eps}])]}
        here = "/Media/TV-Shows/Silo (2023)/S01/Silo S01E01.mkv"
        queued = "/Media/TV-Shows/Silo (2023)/S01/Silo S01E02.mkv"
        p = catalog.title("show", "silo-2139f", shelf(shows=["Silo (2023)"]), [queued],
                          episodes=lambda show: [{"ep": "S01E01", "path": here}, {"ep": "S01E02", "path": queued}])
        got = [(e["number"], e["status"], e["path"]) for e in p["title"]["seasons"][0]["episodes"]]
        self.assertEqual(got, [(1, "here", here), (2, "queued", queued), (3, "unmarked", None), (4, "away", None)])

    def test_a_show_whose_folder_could_not_be_read_marks_nothing(self):
        self.answers["shows/?slug="] = {"results": [work("Silo", 2023, kind="show", seasons=[
            {"number": 1, "episodes": [{"id": 1, "episode_number": 1, "season_number": 1, "tag_count": 4}]}])]}
        p = catalog.title("show", "silo-2139f", shelf(shows=["Silo (2023)"]), [], episodes=lambda show: None)
        self.assertIsNone(p["title"]["seasons"][0]["episodes"][0]["status"])

    def test_a_title_vidangel_does_not_have(self):
        self.answers["movies/?slug="] = {"results": []}
        p = catalog.title("movie", "nope", shelf(), [])
        self.assertEqual((p["ok"], p["reason"]), (False, "VidAngel has no such title"))


class OriginalsTests(unittest.TestCase):
    def test_an_edition_made_here_is_not_offered_as_the_film(self):
        rows = [{"name": "Drive (2011) {edition-Filtered G (Theatrical)} [2160p].mkv", "size": 9, "dir": False},
                {"name": "Drive (2011) {edition-Theatrical} [2160p].mkv", "size": 8, "dir": False},
                {"name": "Drive (2011) [1080p].mkv", "size": 3, "dir": False},
                {"name": "Drive (2011)-trailer.mkv", "size": 1, "dir": False}, {"name": "Extras", "dir": True, "size": 0}]
        self.assertEqual([r["size"] for r in catalog.originals(rows)], [8, 3])


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)
        self.path = os.path.join(self.d, "library.json")
        self.lists = {"/Media/Movies": ["Drive (2011)"], "/MediaVolume2/Movies": ["Heat (1995)"], "/Media/TV-Shows": ["Lost (2004)"]}
        self.calls = 0

    def read(self, now, fail=()):
        def listing(roots):
            self.calls += 1
            if fail == "all":
                raise OSError("asleep")
            return {r: (None if r in fail else [(n, True) for n in self.lists[r]]) for r in roots}
        return catalog.library(self.path, listing, ["/Media/Movies", "/MediaVolume2/Movies"], ["/Media/TV-Shows"], now=now)

    def test_it_is_read_again_only_when_it_is_old(self):
        self.read(1000.0)
        self.lists["/Media/Movies"].append("New (2026)")
        self.assertEqual(len(self.read(1000.0 + catalog.LIBRARY_S - 1)["movies"]), 2)
        self.assertEqual(len(self.read(1000.0 + catalog.LIBRARY_S + 1)["movies"]), 3)
        self.assertEqual(self.calls, 2)

    def test_a_volume_that_did_not_answer_keeps_what_it_had(self):
        self.read(1000.0)
        lib = self.read(9000.0, fail=("/MediaVolume2/Movies",))
        self.assertEqual(sorted(e["name"] for e in lib["movies"]), ["Drive (2011)", "Heat (1995)"])

    def test_a_volume_never_read_makes_the_rest_unsure(self):
        """A film may be on the volume that did not answer: not here is not known."""
        lib = self.read(1000.0, fail=("/MediaVolume2/Movies",))
        self.assertEqual(catalog.mark(catalog.tidy(work("Drive", 2011)), lib, [])["status"], "here")
        self.assertIsNone(catalog.mark(catalog.tidy(work("Heat", 1995)), lib, [])["status"])

    def test_a_nas_that_is_asleep_keeps_the_last_answer_and_is_not_asked_every_time(self):
        self.read(1000.0)
        lib = self.read(9000.0, fail="all")
        self.assertEqual(len(lib["movies"]), 2)
        self.assertIn("asleep", lib["error"])
        self.read(9001.0, fail="all")
        self.assertEqual(self.calls, 2)
        # "Look again" on a title's page: a NAS that has woken up is not kept waiting two minutes.
        self.assertIsNone(self.read(9000.0 + catalog.RETRY_S + 1)["error"])
        self.assertEqual(self.calls, 3)


if __name__ == "__main__":
    unittest.main()
