#!/usr/bin/python3
"""engine/test_catalog.py — VidAngel's catalogue beside what is on the NAS. Nothing here asks
VidAngel or the NAS: `catalog._get` and the listings are stood in for."""
import json
import os
import shutil
import tempfile
import unittest
import urllib.error
import xml.etree.ElementTree as ET
from unittest import mock

import catalog


def work(title, year=None, slug=None, kind="movie", tags=9, wid=1, **kw):
    return dict({"id": wid, "slug": slug or catalog.vidangel.slugify(title) + "-ab12c", "type": kind,
                 "title": title, "year": year, "tag_count": tags, "mpaa_rating": "R",
                 "poster_url": "https://p/x.jpg", "runtime": 6000}, **kw)


def shelf(*movies, **kw):
    lib = {"at": 1000.0, "movies": [], "shows": [], "error": None}
    lib["movies"] = [catalog.entry("/Media/Movies/" + m) for m in movies]
    lib["shows"] = [catalog.entry("/Media/TV-Shows/" + s) for s in kw.get("shows", ())]
    return lib


class TidyTests(unittest.TestCase):
    def test_a_list_and_a_record_come_out_the_same(self):
        a, b = work("Drive", 2011), work("Drive", 2011, rating="R")
        del b["mpaa_rating"]
        self.assertEqual(catalog.tidy(a), catalog.tidy(b))
        self.assertEqual((catalog.tidy(a)["year"], catalog.tidy(a)["rating"]), (2011, "R"))

    def test_a_movie_nobody_has_marked_cannot_be_processed_and_a_show_says_so_per_episode(self):
        rows = [work("A", tags=0), work("B", tags=3), work("C", kind="show", tags=0), {"id": 3}, "junk",
                work("D", kind="collection")]
        self.assertEqual([w["title"] for w in catalog.usable(rows)], ["B", "C"])

    def test_only_a_picture_from_the_web_is_passed_on(self):
        self.assertIsNone(catalog.tidy(work("A", poster_url="file:///etc/passwd"))["poster"])


class MarkTests(unittest.TestCase):
    def test_a_film_that_lies_loose_without_a_year_is_found_by_its_name(self):
        got = catalog.mark(work("Gladiator", None), shelf("Gladiator.mkv"), [])
        self.assertEqual(got["status"], "here")
        self.assertEqual(catalog.entry("/Media/Movies/Dr. No")["key"], catalog.entry("/Media/Movies/Dr No")["key"])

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

    def test_a_film_here_under_a_shorter_name_is_here(self):
        """His folder says "Glass Onion": VidAngel's title has a subtitle, and read "Not downloaded"."""
        lib = shelf("Glass Onion (2022)", "F1 - The Movie (2025)", "Mission - Impossible (1996)")
        self.assertEqual(self.mark(work("Glass Onion: A Knives Out Mystery", 2022), lib), ("here", "/Media/Movies/Glass Onion (2022)"))
        self.assertEqual(self.mark(work("F1", 2025), lib)[0], "here")
        self.assertEqual(self.mark(work("Mission: Impossible - Dead Reckoning Part One", 2023), lib)[0], "away")

    def test_a_name_that_may_be_one_that_is_here_is_not_guessed(self):
        """E.T. is his "E.T. the Extra-Terrestrial"; Home is not his "Daddy's Home". Names cannot tell."""
        lib = shelf("E.T. (1982)", "Home (2015)", "It (2017)")
        for t, y in (("E.T. the Extra-Terrestrial", 1982), ("Daddy's Home", 2015)):
            self.assertEqual(self.mark(work(t, y), lib), (None, None), t)
        for t, y in (("Daddy's Home 2", 2017), ("The City of Planets", 2017)):
            self.assertEqual(self.mark(work(t, y), lib), ("away", None), t)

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
        self.assertEqual(self.mark(work("The Grinch"), lib), (None, None))
        self.assertEqual(self.mark(work("Heat"), lib), ("away", None), "no film of that name at any year")


OFFERS = {"orders_by": {"options": [{"value": "-popularity", "title": "Popular", "default": True}, {"value": "title", "title": "A-Z"},
                                    {"value": "-title", "title": "Z-A"}, {"value": "shuffle", "title": "Shuffle"}]},
          "types": {"options": [{"title": "All", "default": True}, {"title": "Movies", "value": "movie"}]},
          "maturity_ratings": {"options": [{"ids": [9], "title": "PG/TV-PG"}, {"ids": [13, 14], "title": "PG-13/TV-14"}, {"ids": [17, 18], "title": "R/TV-MA"}]},
          "categories": {"options": [{"slug": "crime", "title": "Crime", "is_genre": True}, {"slug": "drama", "title": "Drama", "is_genre": True},
                                     {"slug": "angel-picks", "title": "Our Picks", "is_genre": False}]}}


class _Fake(unittest.TestCase):
    def setUp(self):
        self.asked, self.answers = [], {"work-parameters": OFFERS}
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

    def test_browse_is_a_row_for_each_genre_the_api_offers(self):
        """And of nothing that is on VidAngel's site only today (catalog.py)."""
        self.answers["genre=crime"] = {"results": [work("The Grinch", 2000), work("Drive", 2011), work("X", tags=0)]}
        self.answers["genre=drama"] = {"results": [work("Y", tags=0)]}
        page = catalog.home("movie", self.LIB, [])
        self.assertTrue(page["ok"], page)
        self.assertEqual([(r["name"], r["slug"]) for r in page["rows"]], [("Crime", "crime")],
                         "a genre with nothing to process is no row, and a picked shelf is no genre")
        self.assertEqual([(w["title"], w["status"]) for w in page["rows"][0]["works"]],
                         [("The Grinch", "away"), ("Drive", "here")])
        self.assertTrue(all("type=movie" in u for u in self.asked if "works/" in u))
        self.assertFalse([u for u in self.asked if "categories-v2" in u or "hero" in u], "VidAngel's own front page is not asked for")

    def test_a_genre_that_did_not_come_is_said(self):
        self.answers["genre=crime"] = {"results": [work("Drive", 2011)]}
        page = catalog.home(None, self.LIB, [])
        self.assertEqual((page["ok"], len(page["rows"]), page["missing"]), (True, 1, 1))

    def test_what_a_list_can_be_narrowed_by_is_the_apis_to_say(self):
        o = catalog.offered()
        self.assertEqual(o["genres"], [{"name": "Crime", "value": "crime"}, {"name": "Drama", "value": "drama"}])
        self.assertEqual(o["ratings"], [{"name": "PG/TV-PG", "value": "9"}, {"name": "PG-13/TV-14", "value": "13,14"}, {"name": "R/TV-MA", "value": "17,18"}])
        self.assertEqual(o["kinds"], [{"name": "All", "value": None}, {"name": "Movies", "value": "movie"}])
        self.assertEqual([x["value"] for x in o["orders"]], ["-popularity", "title", "-title"],
                         "a shuffled list has no second page: it is dealt again")

    def test_a_list_is_asked_for_the_way_vidangels_page_asks(self):
        self.answers["works/"] = {"results": [work("Drive", 2011)] + [work("T%03d" % i, 1990) for i in range(100)]}
        page = catalog.titles(self.LIB, [], kind="movie", genre="crime", order="title", ratings="PG-13,R", offset=100)
        asked = self.asked[-1]
        for part in ("type=movie", "genre=crime", "order_by=title", "maturities=13%2C14%2C17%2C18&", "offset=100"):
            self.assertIn(part, asked)
        self.assertEqual((page["more"], page["next"]), (True, 200))
        self.assertEqual(page["works"][0]["status"], "here")
        self.assertEqual(page["offers"], catalog.offered())

    def test_what_nobody_offers_is_not_passed_on(self):
        self.answers["works/"] = {"results": []}
        catalog.titles(self.LIB, [], kind="junk", genre="../x", order="; drop", ratings="8,x", offset="-5")
        asked = self.asked[-1]
        for part in ("type=", "genre="):
            self.assertNotIn(part, asked)
        self.assertIn("maturities=13%2C14%2C17%2C18&", asked, "an old address with the API's numbers opens as a first visit does")
        self.assertIn("order_by=-popularity", asked)
        self.assertIn("offset=0", asked)

    def test_a_poster_carries_no_stamp_of_what_is_new(self):
        for stamp in ("new-episodes", "new-season", "new-show", "new-platform"):
            t = catalog.tidy(work("Silo", 2023, kind="show", poster_url="https://p/posters/show-1_ab.%s.jpg" % stamp))
            self.assertEqual(t["poster"], "https://p/posters/show-1_ab.jpg")
        self.assertEqual(catalog.tidy(work("A", poster_url="https://p/a.poster.jpg"))["poster"], "https://p/a.poster.jpg")

    def test_titles_by_number_keep_their_order_and_say_which_have_no_filters(self):
        self.answers["works/2/"] = work("Drive", 2011, wid=2)
        self.answers["works/1/"] = work("Heat", 1995, wid=1)
        self.answers["works/4/"] = work("Lion", 2016, wid=4, tags=0)
        works = catalog._by_number(catalog._numbers("2,1,4,9,x,2"), self.LIB, [])
        self.assertEqual([(w["title"], w["status"]) for w in works], [("Drive", "here"), ("Heat", "away"), ("Lion", "unmarked")])

    def test_more_like_this(self):
        self.answers["recommends/public/7/"] = {"results": [{"id": 2, "poster_url": "https://p/x.jpg"}, {"id": 4}, {"id": 9}]}
        self.answers["works/2/"] = work("Drive", 2011, wid=2)
        self.answers["works/4/"] = work("Lion", 2016, wid=4, tags=0)
        self.assertEqual([w["title"] for w in catalog.related("7", self.LIB, [])["works"]], ["Drive"])
        self.assertFalse(catalog.related("../7", self.LIB, [])["ok"])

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

    def gathered(self):
        """Drive, The Walk and The Grinch are in none of VidAngel's lists; Lion has no filters."""
        for slug, w in (("drive-6bfce", work("Drive", 2011, slug="drive-6bfce", mpaa_rating=None, rating="R", genres=["Crime", "Drama"])),
                        ("the-walk-838bc", work("The Walk", 2015, slug="the-walk-838bc", mpaa_rating="PG-13", genres=["Drama"])),
                        ("the-grinch-1", work("The Grinch", 2000, slug="the-grinch-1", mpaa_rating="TV-14", genres=["Comedy"])),
                        ("lion-5282d", work("Lion", 2016, slug="lion-5282d", tags=0, genres=["Drama"]))):
            self.answers["movies/?slug=" + slug] = {"results": [w]}
        self.answers["works/"] = {"results": [work("Heat", 1995, slug="heat-11111")]}
        self.assertTrue(catalog.gather(slugs=lambda: ["heat-11111", "drive-6bfce", "the-walk-838bc", "the-grinch-1", "lion-5282d"]))

    def names(self, **kw):
        return [w["title"] for w in catalog.titles(self.LIB, [], **kw)["works"]]

    def test_the_films_in_no_list_are_in_the_lists_here(self):
        """VidAngel's lists hold what a streaming service has today. Drive has 85 filters and is on
        none, and Expurgate plays his own file: 585 of the site map's 3,456 films were in no list."""
        self.gathered()
        self.assertFalse([u for u in self.asked if "slug=heat" in u], "a title in the lists is not asked for again")
        self.assertEqual(self.names(), ["Heat", "Drive", "The Walk", "The Grinch"], "what is on the NAS first, then the newest")
        self.assertEqual(self.names(genre="drama"), ["Heat", "Drive", "The Walk"])
        self.assertEqual(self.names(ratings="PG-13"), ["The Walk", "The Grinch"])
        self.assertEqual(self.names(ratings="R"), ["Heat", "Drive"], "Heat has no rating")
        self.assertEqual(self.names(kind="show"), ["Heat"], "they are films")
        self.assertEqual([r["name"] for r in catalog.home("movie", self.LIB, [])["rows"]], ["Crime", "Drama"])

    def test_they_come_after_the_last_page_and_not_after_every_page(self):
        self.gathered()
        self.answers["works/"] = {"results": [work("T%03d" % i, 1990, slug="t%03d-aaaaa" % i) for i in range(101)]}
        first = catalog.titles(self.LIB, [])
        self.assertEqual((len(first["works"]), first["more"]), (100, True))
        self.assertNotIn("Drive", [w["title"] for w in first["works"]])

    def test_a_list_ends_where_vidangel_stops_answering(self):
        """MEASURED 2026-12-28: past offset 2,500 every order but by name is answered with the page
        there, over and over, and the list had no end."""
        rows = [work("T%04d" % i, 1990, slug="t%04d-aaaaa" % i) for i in range(400)]

        def answer(url):
            q = dict(x.split("=") for x in url.split("?")[1].split("&"))
            at, n = min(int(q["offset"]), 200), int(q["limit"])
            return {"count": n, "next": None, "results": rows[at:at + n],
                    "previous": "https://x/works/?limit=%d&offset=%d&order_by=-popularity" % (n, at - n) if at > n else None}
        self.answers["works/"] = answer
        pages, at = [], 0
        while len(pages) < 9:
            pages.append(catalog.titles(self.LIB, [], offset=at))
            at = pages[-1]["next"]
            if not pages[-1]["more"]:
                break
        names = [w["title"] for p in pages for w in p["works"]]
        self.assertEqual([len(p["works"]) for p in pages], [100, 100, 100, 1])
        self.assertEqual(names, ["T%04d" % i for i in range(301)], "each once, and the last one there too")
        self.assertEqual([p["stopped"] for p in pages], [False, False, False, True])
        self.assertEqual(catalog.titles(self.LIB, [], offset=5000)["works"], [])

    # ---- a tab for each rating ----

    def rated(self, rows):
        """VidAngel's list is `rows`, asked for by offset, limit and rating: then what has none is left out."""
        ids = {"PG": 9, "TV-PG": 9, "PG-13": 13, "TV-14": 14, "R": 17, "TV-MA": 18}

        def answer(url):
            q = dict(x.split("=") for x in url.split("?")[1].split("&"))
            of = q.get("maturities", "").split("%2C")
            got = [w for w in rows if of == [""] or str(ids.get(w["mpaa_rating"])) in of]
            got = got[::-1] if q["order_by"] == "-title" else got
            return {"results": got[int(q["offset"]):int(q["offset"]) + int(q["limit"])]}
        self.answers["works/"] = answer
        return rows

    def test_the_tabs_hold_for_the_lists_and_for_browse_s_shelves(self):
        of = {"A": "G", "B": "PG", "C": "TV-G", "D": "TV-PG", "I": "PG-13", "J": "R", "K": "NR", "L": None, "M": "TV-14", "N": "TV-MA"}
        rows = self.rated([dict(work(n, 1990, slug="%s-aaaaa" % n.lower(), mpaa_rating=r), genres=["Crime", "Drama"]) for n, r in of.items()])
        with mock.patch.object(catalog.vabackup, "unrated", side_effect=lambda root, kind, ratings: [w for w in rows if w["mpaa_rating"] not in ratings and kind == "movie"]):
            for ratings, want in ((None, "IJMNKL"), ("PG-13,R", "IJMNKL"), ("9", "IJMNKL"), ("R", "JNKL"), ("PG", "BD"), ("PG,PG-13", "BDIM"),
                                  ("G,PG,PG-13,R", "".join(of)), ("none", "")):
                self.assertEqual("".join(self.names(ratings=ratings)), want, ratings)
                shelves = catalog.home(None, self.LIB, [], ratings=ratings)["rows"]
                self.assertEqual(["".join(w["title"] for w in r["works"]) for r in shelves], [want, want] if want else [], ratings)
            self.assertEqual("".join(self.names(ratings="R", order="title")), "JKLN", "by name each is in its place")
        self.rated([work("A", 1990, mpaa_rating="PG")])
        self.assertEqual(catalog.home(None, self.LIB, [])["rows"], [], "a shelf with none left is none")

    def test_all_four_ask_for_no_rating_and_none_asks_for_nothing(self):
        self.rated([work("A", 1990, mpaa_rating="PG")])
        catalog.titles(self.LIB, [], ratings="G,PG,PG-13,R")
        self.assertNotIn("maturities", self.asked[-1])
        del self.asked[:]
        self.assertEqual(self.names(ratings="none"), [])
        self.assertFalse([u for u in self.asked if "/works/" in u])

    def test_an_answer_of_two_groups_shows_the_one_that_is_on(self):
        """VidAngel's "TV-Y/TV-Y7" is one to ask for: the first stands with G, the second with PG."""
        both = [work("Y", 1990, slug="y-aaaaa", mpaa_rating="TV-Y"), work("Z", 1990, slug="z-aaaaa", mpaa_rating="TV-Y7")]
        self.answers["work-parameters"] = dict(OFFERS, maturity_ratings={"options": [{"ids": [1, 7], "title": "TV-Y/TV-Y7"}, {"ids": [17], "title": "R/TV-MA"}]})
        self.answers["works/"] = {"results": both}
        self.assertEqual(self.names(ratings="G"), ["Y"])
        self.assertIn("maturities=1%2C7&", self.asked[-1])
        self.assertEqual(self.names(ratings="PG"), ["Z"])

    def test_a_film_in_no_list_goes_by_the_same_tabs(self):
        self.answers["movies/?slug=paddington-1aaaa"] = {"results": [work("Paddington", 2014, slug="paddington-1aaaa", mpaa_rating=None, rating="PG", genres=["Drama"])]}
        self.rated([work("Heat", 1995, slug="heat-11111", mpaa_rating="R")])
        self.assertTrue(catalog.gather(slugs=lambda: ["paddington-1aaaa"]))
        self.assertEqual([w["title"] for w in catalog._gathered_films()["works"]], ["Paddington"], "gathered like any other")
        self.assertEqual(self.names(), ["Heat"])
        self.assertEqual(self.names(genre="drama", order="title"), ["Heat"])
        self.assertEqual(self.names(genre="drama", ratings="PG"), ["Paddington"])
        self.assertEqual(self.names(genre="drama", order="title", ratings="PG,R"), ["Heat", "Paddington"])

    def test_a_page_is_filled_and_none_is_missed_or_there_twice(self):
        rows = self.rated([work("T%04d" % i, 1990, slug="t%04d-aaaaa" % i, mpaa_rating="R" if i % 5 == 0 else "PG") for i in range(1230)])
        want = [w["title"] for w in rows if w["mpaa_rating"] == "R"]
        for order in ("-popularity", "title", "-title"):
            pages, at = [], 0
            while not pages or pages[-1]["more"]:
                pages.append(catalog.titles(self.LIB, [], order=order, offset=at))
                at = pages[-1]["next"]
            self.assertEqual([len(p["works"]) for p in pages], [100, 100, 46], order)
            self.assertEqual([w["title"] for p in pages for w in p["works"]], want[::-1] if order == "-title" else want, order)
        del self.asked[:]
        catalog.titles(self.LIB, [], want=catalog.SHELF)
        self.assertEqual(len([u for u in self.asked if "works/" in u]), 1, "asked by rating, one answer fills a shelf")

    def test_a_list_with_nothing_to_show_ends(self):
        self.rated([work("T%04d" % i, 1990, slug="t%04d-aaaaa" % i, mpaa_rating="PG") for i in range(450)])
        page = catalog.titles(self.LIB, [])
        self.assertEqual((page["ok"], page["works"], page["more"]), (True, [], False))
        self.answers["works/"] = {"results": [work("T%04d" % i, 1990, slug="t%04d-aaaaa" % i, mpaa_rating="PG") for i in range(101)]}
        self.assertEqual(catalog.titles(self.LIB, [])["more"], False, "the same page for ever")

    def test_what_came_before_an_answer_failed_is_a_page(self):
        rows = [work("T%04d" % i, 1990, slug="t%04d-aaaaa" % i, mpaa_rating="PG" if i % 2 else "R") for i in range(300)]

        def answer(url):
            q = dict(x.split("=") for x in url.split("?")[1].split("&"))
            if int(q["offset"]) == 100:
                raise urllib.error.URLError("no route to host")
            return {"results": rows[int(q["offset"]):int(q["offset"]) + int(q["limit"])]}
        self.answers["works/"] = answer
        page = catalog.titles(self.LIB, [])
        self.assertEqual((page["ok"], len(page["works"]), page["more"], page["next"]), (True, 50, True, 100))
        self.assertFalse(catalog.titles(self.LIB, [], offset=100)["ok"])

    def test_search_and_a_titles_own_page_have_them(self):
        w = work("Paddington", 2014, slug="paddington-1aaaa", mpaa_rating="PG")
        self.answers["query=paddington"] = {"results": [w]}
        self.answers["movies/?slug=paddington-1aaaa"] = {"results": [w]}
        self.assertEqual([(x["title"], x["rating"]) for x in catalog.search("paddington", self.LIB, [], slugs=lambda: [])["works"]], [("Paddington", "PG")])
        self.assertEqual(catalog.title("movie", "paddington-1aaaa", self.LIB, [])["title"]["rating"], "PG")

    def test_more_like_this_leaves_them_out(self):
        self.answers["recommends/public/5/"] = {"results": [{"id": 7}, {"id": 8}]}
        self.answers["works/7/"], self.answers["works/8/"] = work("Up", 2009, wid=7, mpaa_rating="PG"), work("Heat", 1995, wid=8)
        self.assertEqual([w["title"] for w in catalog.related("5", self.LIB, [])["works"]], ["Heat"])

    def test_by_name_each_is_on_the_one_page_it_belongs_to(self):
        self.gathered()
        names = ["A%03d" % i for i in range(100)] + ["Dune", "Heat", "The Wall", "Zulu"]
        rows = [work(n, 1990, slug=catalog.vidangel.slugify(n) + "-aaaaa") for n in names]

        def answer(url):
            q = dict(x.split("=") for x in url.split("?")[1].split("&"))
            got = rows[::-1] if q["order_by"] == "-title" else rows
            return {"results": got[int(q["offset"]):int(q["offset"]) + int(q["limit"])]}
        self.answers["works/"] = answer
        want = names[:100] + ["Drive", "Dune", "Heat", "The Grinch", "The Walk", "The Wall", "Zulu"]
        for order in ("title", "-title"):
            got = self.names(order=order) + self.names(order=order, offset=100)
            self.assertEqual(got, want if order == "title" else want[::-1])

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

    def test_a_list_that_goes_round_its_last_page_ends_the_walk(self):
        """In every order but by name VidAngel answers for ever with the page it stopped at."""
        asked = []

        def for_ever(url):
            asked.append(url)
            if len(asked) > 5:
                raise AssertionError("still asking")
            return {"results": [work("T%d" % i, 2000, slug="t%d-aaaaa" % i) for i in range(catalog.PAGE)]}
        self.answers["works/"] = for_ever
        self.assertFalse(catalog.gather(slugs=lambda: ["drive-6bfce"]), "it is not known what the list left out")
        self.assertEqual(len(asked), 2)

    def test_a_gathering_that_fails_leaves_the_last_one(self):
        self.answers["works/"] = {"results": []}
        self.answers["movies/?slug=drive-6bfce"] = {"results": [work("Drive", 2011, slug="drive-6bfce")]}
        self.assertTrue(catalog.gather(slugs=lambda: ["drive-6bfce"]))
        self.assertFalse(catalog.gather(slugs=lambda: []), "a site map nobody answered with is not an empty one")
        del self.answers["works/"]
        self.assertFalse(catalog.gather(slugs=lambda: ["drive-6bfce"]))
        self.assertEqual(len(catalog._gathered_films()["works"]), 1)

    def test_nobody_answering_is_said_and_is_not_an_empty_page(self):
        for page in (catalog.home(None, self.LIB, []), catalog.titles(self.LIB, []),
                     catalog.search("drive", self.LIB, [], slugs=lambda: []),
                     catalog.title("movie", "drive-6bfce", self.LIB, [])):
            self.assertFalse(page["ok"])
            self.assertIn("could not be reached", page["reason"])


class TitlePageTests(_Fake):
    def test_a_movie(self):
        self.answers["movies/?slug="] = {"results": [work("Drive", 2011, wid=1249, description="A driver.",
                                                         genres=["Crime", "Drama"], backdrop_url="https://p/b.jpg",
                                                         title_logo="https://p/l.png", tagline="No clean getaways.",
                                                         rating_description="Under 17 requires a parent.",
                                                         cast=[{"actor": "Ryan Gosling", "character": "Driver"}, {"actor": None}, "x"],
                                                         scores={"mgorg": {}, "tmdb": {"percent_human": "75%"}},
                                                         trailer="https://www.youtube.com/watch?v=J8")]}
        p = catalog.title("movie", "drive-6bfce", shelf("Drive (2011)"), [])
        t = p["title"]
        self.assertEqual((t["title"], t["status"], t["path"], t["genres"], t["description"]),
                         ("Drive", "here", "/Media/Movies/Drive (2011)", ["Crime", "Drama"], "A driver."))
        self.assertEqual((t["logo"], t["tagline"], t["rating_reason"], t["score"], t["trailer"]),
                         ("https://p/l.png", "No clean getaways.", "Under 17 requires a parent.", "75%",
                          "https://www.youtube.com/watch?v=J8"))
        self.assertEqual(t["cast"], [{"actor": "Ryan Gosling", "character": "Driver"}])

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

    def test_what_a_record_leaves_out_is_left_out(self):
        self.answers["movies/?slug="] = {"results": [work("Drive", 2011, scores=None, cast=None, title_logo="http://p/l.png")]}
        t = catalog.title("movie", "drive-6bfce", shelf(), [])["title"]
        self.assertEqual((t["logo"], t["score"], t["cast"], t["trailer"], t["tagline"]), (None, None, [], None, ""))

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

    def test_a_file_that_was_renamed_is_still_the_one_in_the_queue(self):
        """The queue knows a file by the name it was added under, the NAS by the one it has now. Marked
        "on the NAS", it was offered a second time and then refused."""
        self.answers["shows/?slug="] = {"results": [work("Silo", 2023, kind="show", seasons=[
            {"number": 1, "episodes": [{"id": 1, "episode_number": 1, "season_number": 1, "tag_count": 4}]}])]}
        now, added = "/Media/TV-Shows/Silo (2023)/Silo S01E01 New.mkv", "/Media/TV-Shows/Silo (2023)/Silo S01E01.mkv"
        p = catalog.title("show", "silo-2139f", shelf(shows=["Silo (2023)"]), {now: added},
                          episodes=lambda show: [{"ep": "S01E01", "path": now}])
        e = p["title"]["seasons"][0]["episodes"][0]
        self.assertEqual((e["status"], e["path"]), ("queued", added))
        # A film whose folder was given its year since.
        got = catalog.mark(work("Heat", 1995), shelf("Heat (1995)"), {"/Media/Movies/Heat (1995)/Heat.mkv": "/Media/Movies/heat/Heat.mkv"})
        self.assertEqual(got, {"status": "queued", "path": "/Media/Movies/heat/Heat.mkv"})

    def test_two_episodes_in_one_file_are_neither_missing_nor_offered(self):
        def marks(first_runtime, queue=(), extra=()):
            eps = [{"id": n, "episode_number": n, "season_number": 1, "tag_count": 4, "runtime": first_runtime if n == 1 else 2760} for n in (1, 2, 3, 4)]
            self.answers["shows/?slug="] = {"results": [work("Silo", 2023, kind="show", seasons=[{"number": 1, "episodes": eps}])]}
            p = catalog.title("show", "silo-2139f", shelf(shows=["Silo (2023)"]), list(queue), episodes=lambda show: [
                {"ep": "S01E01", "path": "/a.mkv", "holds": ["S01E01", "S01E02"]}, {"ep": "S01E03", "path": "/c.mkv", "holds": ["S01E03"]}] + list(extra))
            return [(e["status"], e["path"]) for e in p["title"]["seasons"][0]["episodes"]]
        self.assertEqual(marks(2760), [("shared", None), ("shared", None), ("here", "/c.mkv"), ("away", None)])
        # VidAngel's own first episode is the double one: its filters are for the whole file.
        self.assertEqual(marks(5460)[0], ("here", "/a.mkv"))
        self.assertEqual(marks(2760, queue=["/a.mkv"])[0], ("queued", "/a.mkv"))
        # He has the second one in a file of its own as well.
        self.assertEqual(marks(2760, extra=[{"ep": "S01E02", "path": "/b.mkv", "holds": ["S01E02"]}])[1], ("here", "/b.mkv"))

    def test_a_show_whose_folder_could_not_be_read_marks_nothing(self):
        self.answers["shows/?slug="] = {"results": [work("Silo", 2023, kind="show", seasons=[
            {"number": 1, "episodes": [{"id": 1, "episode_number": 1, "season_number": 1, "tag_count": 4}]}])]}
        p = catalog.title("show", "silo-2139f", shelf(shows=["Silo (2023)"]), [], episodes=lambda show: None)
        self.assertIsNone(p["title"]["seasons"][0]["episodes"][0]["status"])

    def test_a_title_vidangel_does_not_have(self):
        self.answers["movies/?slug="] = {"results": []}
        p = catalog.title("movie", "nope", shelf(), [])
        self.assertEqual((p["ok"], p["reason"]), (False, "There is no such title"))


class FiltersTests(_Fake):
    """The tiles under "Available Filters": VidAngel's headings, its icons, and where each falls."""
    CATS = [{"id": 18, "display_title": "Profanity", "default_type": "audio", "icon_url": "https://c/lang.png", "child_ids": [52]},
            {"id": 52, "display_title": "f", "default_type": "audio"},
            {"id": 6, "display_title": "Graphic Violence", "default_type": "audiovisual", "icon_url": "http://c/v.png", "child_ids": [15]},
            {"id": 32, "display_title": "Credits & Extras", "default_type": "audiovisual", "icon_url": "https://c/x.png", "child_ids": [33]}]
    TAGS = [{"id": 1, "category_id": 52, "type": "audio", "start_approx": 288, "end_approx": 288},
            {"id": 2, "category_id": 52, "type": "audiovisual", "start_approx": 306, "end_approx": 306},
            {"id": 3, "category_id": 15, "type": "audiovisual", "start_approx": 600, "end_approx": 612},
            {"id": 4, "category_id": 15, "type": "audio", "start_approx": 900, "end_approx": 900},
            {"id": 5, "category_id": 33, "type": "audiovisual", "start_approx": 0, "end_approx": 72}]

    def test_the_tiles(self):
        self.answers["catalog_item_id=1249"] = {"tag_set_id": 5}
        self.answers["filter-preview/5/"] = {"runtime": 6028, "categories": self.CATS, "tags": self.TAGS}
        p = catalog.filters("1249")
        self.assertEqual((p["ok"], p["runtime"]), (True, 6028))
        self.assertEqual(p["tiles"], [
            {"name": "Profanity", "icon": "https://c/lang.png", "count": 2, "mute": [288.0, 306.0], "black": []},
            {"name": "Graphic Violence", "icon": None, "count": 2, "mute": [900.0], "black": [[600.0, 618.0]]}],
            "a word never blacks the picture, a scene is black for its whole slots, and nothing here filters the credits")

    def test_a_title_with_no_list_and_one_nobody_answered_for_are_two_things(self):
        self.assertFalse(catalog.filters("1249")["ok"])
        self.answers["catalog_item_id=1249"] = {"tag_set_id": None}
        p = catalog.filters("1249")
        self.assertEqual((p["ok"], p["tiles"]), (True, []))
        self.assertFalse(catalog.filters("junk")["ok"])


class OriginalsTests(unittest.TestCase):
    def test_an_edition_made_here_is_not_offered_as_the_film(self):
        rows = [{"name": "Drive (2011) {edition-Filtered G (Theatrical)} [2160p].mkv", "size": 9, "dir": False},
                {"name": "Drive (2011) {edition-Theatrical} [2160p].mkv", "size": 8, "dir": False},
                {"name": "Drive (2011) [1080p].mkv", "size": 3, "dir": False},
                {"name": "Drive (2011)-trailer.mkv", "size": 1, "dir": False}, {"name": "Extras", "dir": True, "size": 0}]
        self.assertEqual([r["size"] for r in catalog.originals(rows)], [8, 3])


class EditionsTests(unittest.TestCase):
    """At which levels a film has been made, by what lies beside it."""

    def test_every_level_a_film_was_made_at_mildest_first(self):
        film = "A Film (2011) [2160p TrueHD 7.1 Atmos]-X.mkv"
        names = [film, "A Film (2011) [2160p DDP 5.1]-X {edition-Filtered PG-13}.mkv", "A Film (2011) [2160p DDP 5.1]-X {edition-Filtered G, also Kissing}.mkv",
                 "A Film (2011) [2160p DDP 5.1]-X {edition-Filtered G}.mkv", "movie.nfo"]
        self.assertEqual(catalog.editions(names, film), ["G", "PG-13"])
        self.assertEqual(catalog.editions([film], film), [])

    def test_another_cut_another_episode_and_a_reel_are_not_it(self):
        cut, plain = "A Film (2011) {edition-Theatrical} [2160p].mkv", "A Film (2011) [1080p].mkv"
        names = [cut, plain, "A Film (2011) {edition-Filtered G (Theatrical)} [2160p].mkv", "A Film (2011) {edition-Filtered PG} [1080p].mkv",
                 "A Film (2011) {edition-Filtered PG-13 (Theatrical)} debug reel.mkv"]
        self.assertEqual((catalog.editions(names, cut), catalog.editions(names, plain)), (["G"], ["PG"]))
        season = ["A Show (2007) - S01E01 - One [1080p].mkv", "A Show (2007) - S01E01 - One [1080p] {edition-Filtered PG}.mkv",
                  "A Show (2007) - S01E02 - Two [1080p].mkv"]
        self.assertEqual([catalog.editions(season, season[i]) for i in (0, 2)], [["PG"], []])

    def test_a_name_the_engine_gives_is_read_back(self):
        import render
        for film in ("A Film (2011).mkv", "A Film (2011) {edition-Director's Cut} [2160p DTS 5.1].mkv", "A Film (2011) 1080p x264.mkv"):
            for level in ("G", "PG", "PG-13"):
                made = render.edition_name(film, level, {"also": ["Kissing"], "keeps": ["h--l"]})
                self.assertEqual(catalog.editions([film, made], film), [level], made)


class FolderTests(unittest.TestCase):
    """Which rows of a NAS folder are a title that is G or PG itself (catalog.unshown)."""
    WORKS = [{"title": t, "year": y, "rating": r} for t, y, r in (
        ("Paddington", 2014, "PG"), ("The Mummy", 1999, "PG-13"), ("The Mummy", 1998, "PG"), ("Dune", 2021, "PG-13"), ("Dune", 1984, "PG"),
        ("Star Wars: Episode IV - A New Hope", 1977, "PG"), ("Twins", 2000, "PG"), ("Twins", 2000, "R"), ("Lost in Space", 2018, "TV-PG"), ("Heat", 1995, None))]

    def test_the_nearest_title_decides_and_a_doubt_stays(self):
        names = ["Paddington (2014)", "Paddington (2014) {edition-Extended}", "The Mummy (1999)", "Dune (2021)", "Dune (1984)", "Star Wars (1977)",
                 "Twins (2000)", "Lost in Space", "Heat (1995)", "Nobody Knows This (2001)", "Up (2014).mkv"]
        gone = catalog.unshown([{"path": "/Media/Movies/" + n} for n in names], self.WORKS)
        self.assertEqual({p.rsplit("/", 1)[-1] for p in gone},
                         {"Paddington (2014)", "Paddington (2014) {edition-Extended}", "Dune (1984)", "Star Wars (1977)", "Lost in Space"})
        self.assertEqual(catalog.unshown([], self.WORKS), set())
        self.assertEqual(catalog.unshown([{"path": "/Media/Movies/Paddington (2014)"}], []), set(), "nothing is known: nothing is left out")


    def test_plexs_rating_counts_where_vidangel_has_none(self):
        plex = [{"title": t, "year": y, "rating": r} for t, y, r in (
            ("Aladdin", 1992, "G"), ("Aladdin", 2019, "PG"), ("Heat", 1995, "R"), ("The Mummy", 1999, "PG"), ("Paddington", 2014, "R"),
            ("Up", 2009, None), ("Home Video", 2001, None), ("Oslo", 2021, "Not Rated"), ("WALL\u00b7E", 2008, "G"))]
        names = ["Aladdin (1992)", "Heat (1995)", "The Mummy (1999)", "Paddington (2014)", "Up (2009)", "Home Video (2001)", "Oslo (2021)",
                 "WALL\xc2\xb7E (2008)"]
        gone = catalog.unshown([{"path": "/Media/Movies/" + n} for n in names], self.WORKS, plex)
        self.assertEqual({p.rsplit("/", 1)[-1] for p in gone}, {"Aladdin (1992)", "Paddington (2014)", "WALL\xc2\xb7E (2008)"},
                         "VidAngel's goes first both ways, and what neither rates stays")

    def test_a_name_is_read_out_of_the_form_the_nas_gives_it_in(self):
        e = catalog.entry("/Media/Movies/Les Mis\xc3\xa9rables (2012)")
        self.assertEqual((e["name"], e["path"]), ("Les Mis\u00e9rables (2012)", "/Media/Movies/Les Mis\xc3\xa9rables (2012)"), "the path stays as the NAS knows it")
        self.assertIs(catalog._find({"title": "Les Mis\u00e9rables", "year": 2012}, [e])[0], e)


class OwnedTests(unittest.TestCase):
    """Your Library (catalog.owned): all of the NAS, each title under one of four ratings."""
    KNOWN = {"movie": [{"title": "Drive", "year": 2011, "rating": "R", "slug": "drive-6bfce", "filters": True},
                       {"title": "Aladdin", "year": 1992, "rating": None, "slug": "aladdin-1", "filters": False}],
             "show": [{"title": "Psych", "year": 2006, "rating": "TV-PG", "slug": "psych-1", "filters": True}]}
    PLEX = {"movie": [{"title": "Drive", "year": 2011, "rating": "PG", "thumb": "/library/metadata/5/thumb/6", "edition": "Filtered G (Theatrical)"},
                      {"title": "Drive", "year": 2011, "rating": "PG", "thumb": None, "edition": "Filtered PG"},
                      {"title": "Drive", "year": 2011, "rating": "PG", "thumb": None, "edition": "Filtered PG-13 debug reel"},
                      {"title": "Aladdin", "year": 1992, "rating": "G", "thumb": "/library/metadata/7/thumb/8", "edition": None},
                      {"title": "Up", "year": 2009, "rating": "PG", "thumb": "https://elsewhere.example/x.jpg", "edition": None}],
            "show": []}

    def owned(self, films, shows=(), queue=()):
        lib = {"movies": [catalog.entry("/Media/Movies/" + n) for n in films], "shows": [catalog.entry("/Media/TV-Shows/" + n) for n in shows]}
        return catalog.owned(lib, queue, self.KNOWN, self.PLEX, {"movie": {"drive-6bfce": "https://pictures.example/d.jpg"}, "show": {}})

    def test_the_filter_list_s_rating_and_poster_go_first_and_plex_s_count_where_it_has_none(self):
        aladdin, drive, up = self.owned(["Up (2009)", "Drive (2011)", "Aladdin (1992)"])
        self.assertEqual([(w["title"], w["group"], w["poster"], w["slug"], w["filters"]) for w in (aladdin, drive, up)],
                         [("Aladdin", "G", "/api/poster?of=7-8", "aladdin-1", False), ("Drive", "R", "https://pictures.example/d.jpg", "drive-6bfce", True),
                          ("Up", "PG", None, None, False)])
        self.assertEqual(drive["levels"], ["G", "PG"], "a debug reel is no edition")

    def test_every_rating_has_its_tab_and_none_is_with_r(self):
        for rating, tab in (("G", "G"), ("TV-G", "G"), ("TV-Y", "G"), ("PG", "PG"), ("TV-PG", "PG"), ("TV-Y7", "PG"), ("TV-Y7-FV", "PG"), ("PG-13", "PG-13"),
                            ("TV-14", "PG-13"), ("R", "R"), ("TV-MA", "R"), ("NC-17", "R"), ("NR", "R"), ("de/12", "R"), (None, "R"), ("", "R")):
            self.assertEqual(catalog.group_of(rating), tab, rating)
        self.assertEqual([(w["title"], w["group"]) for w in self.owned(["Nobody Knows This"])], [("Nobody Knows This", "R")])

    def test_nothing_on_the_nas_is_left_out_and_the_same_title_twice_is_there_twice(self):
        got = self.owned(["Drive (2011)", "Loose.mkv", "The Zoo (2001)"], ["Psych (2006)", "Unheard Of"]) + \
            catalog.owned({"movies": [catalog.entry(v + "/Movies/Drive (2011)") for v in ("/Media", "/MediaVolume2")], "shows": []}, (), self.KNOWN, self.PLEX)
        self.assertEqual([w["title"] for w in got], ["Drive", "Loose", "Psych", "The Zoo", "Unheard Of", "Drive", "Drive"])
        self.assertEqual(len({w["path"] for w in got[-2:]}), 2)

    def test_what_is_in_the_queue_is_told_by_the_name_the_queue_has_for_it(self):
        queue = {"/Media/Movies/Drive (2011)/new.mkv": "/Media/Movies/Drive (2011)/old.mkv", "/Media/TV-Shows/Psych (2006)/S01/Psych S01E01.mkv": "a",
                 "/Media/TV-Shows/Psych (2006)/S01/Psych S01E02.mkv": "b", "/Media/Movies/Drive (2011) Extras/x.mkv": "c"}
        drive, psych = self.owned(["Drive (2011)"], ["Psych (2006)"], queue)
        self.assertEqual((drive["queued"], psych["queued"]), (["/Media/Movies/Drive (2011)/old.mkv"], ["a", "b"]))


class PlacedTests(unittest.TestCase):
    """Which file is which episode of a show's page (catalog._placed): the title in its name, then its number."""

    def placed(self, titles, *names):
        import series
        show = {"seasons": [{"number": 1, "episodes": [{"id": n, "episode_number": n, "season_number": 1, "title": t} for n, t in enumerate(titles, 1)]}]}
        return catalog._placed(show, [{"ep": series.held_in(n)[0], "name": n, "path": "/S/" + n, "holds": series.held_in(n)} for n in names])

    def test_a_season_that_is_one_ahead_there(self):
        got, shared = self.placed(["Special", "Harbour", "Lantern", "Orchard"], "X - S01E01 - Harbour (1080p).mkv", "X - S01E02 - Lantern (1080p).mkv", "X - S01E03.mkv")
        self.assertEqual(got, {2: "/S/X - S01E01 - Harbour (1080p).mkv", 3: "/S/X - S01E02 - Lantern (1080p).mkv"},
                         "the file without a title gets nothing, for the one with its number has its file")
        self.assertEqual(shared, {})

    def test_two_that_say_one_title_are_not_both_it(self):
        got, _ = self.placed(["Harbour", "Lantern"], "S01E01 Harbour.mkv", "S01E02 Harbour.mkv")
        self.assertEqual(got, {1: "/S/S01E01 Harbour.mkv"})

    def test_a_double_there_is_one_and_the_next_file_has_its_own(self):
        got, shared = self.placed(["Harbour", "Lantern", "Orchard"], "S01E01-E02 Harbour.mkv", "S01E03 Lantern.mkv")
        self.assertEqual((got, shared), ({1: "/S/S01E01-E02 Harbour.mkv", 2: "/S/S01E03 Lantern.mkv"}, {1: "/S/S01E01-E02 Harbour.mkv"}))
        _got, shared = self.placed(["Special", "Harbour", "Lantern"], "S01E01-E02 Harbour.mkv")
        self.assertEqual(sorted(shared), [2, 3], "both it holds, by VidAngel's count")


class LendTests(unittest.TestCase):
    def test_a_title_on_the_nas_without_a_poster_gets_plex_s_and_no_other_does(self):
        plex = {"movie": [{"title": "Unplanned", "year": 2019, "rating": "R", "thumb": "/library/metadata/3/thumb/4"}], "show": []}
        works = [{"type": "movie", "poster": None, "path": "/M/Movies/Unplanned (2019)"}, {"type": "movie", "poster": None, "path": "/M/Movies/Unplanned (2019)/U.mkv"},
                 {"type": "movie", "poster": "https://a.example/b.jpg", "path": "/M/Movies/Unplanned (2019)"}, {"type": "movie", "poster": None, "path": None},
                 {"type": "movie", "poster": None, "path": "/M/Movies/Else (2019)"}]
        catalog.lend(works, plex)
        self.assertEqual([w["poster"] for w in works], ["/api/poster?of=3-4", "/api/poster?of=3-4", "https://a.example/b.jpg", None, None])


class PlexTests(unittest.TestCase):
    """What Plex has, read once an hour (catalog.read_plex)."""
    LIBS = ('<M><Directory key="2" type="movie" agent="tv.plex.agents.movie"/><Directory key="4" type="show"/><Directory key="7" type="artist"/>'
            '<Directory key="9" type="movie" agent="tv.plex.agents.none"/></M>')
    FILMS = '<M><Video title="Aladdin" year="1992" contentRating="G"/><Video title="Holiday" year="2020"/><Video title="Heat" contentRating="R" thumb="/library/metadata/7/thumb/9" editionTitle="Filtered PG"/></M>'
    SHOWS = '<M><Directory title="Psych" year="2006" contentRating="TV-PG"/></M>'

    def setUp(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        self.path, self.asked = os.path.join(d, "plex-ratings.json"), []
        self.films = self.FILMS

    def ask(self, path):
        self.asked.append(path)
        got = self.LIBS if path == "/library/sections" else self.films if "/2/" in path else self.SHOWS
        if got is None:
            raise urllib.error.URLError("no route to host")
        return ET.fromstring(got)

    def test_every_film_and_show_is_kept_for_an_hour(self):
        self.assertEqual(catalog.plex_rated(self.path), {"at": 0, "movie": [], "show": []})
        self.assertEqual(catalog.read_plex(self.path, now=1e9, ask=self.ask), 3600)
        self.assertEqual(len(self.asked), 3, "neither music nor home videos are titles")
        d = catalog.plex_rated(self.path)
        none = {"thumb": None, "edition": None}
        self.assertEqual(d["movie"], [dict(none, title="Aladdin", year=1992, rating="G"), dict(none, title="Holiday", year=2020, rating=None),
                                      {"title": "Heat", "year": None, "rating": "R", "thumb": "/library/metadata/7/thumb/9", "edition": "Filtered PG"}])
        self.assertEqual(d["show"], [dict(none, title="Psych", year=2006, rating="TV-PG")])
        self.assertEqual(catalog.read_plex(self.path, now=1e9 + 3200, ask=self.ask), 400)
        self.assertEqual(len(self.asked), 3, "nobody is asked twice an hour, however often the engine starts")
        catalog.read_plex(self.path, now=1e9 + 3601, ask=self.ask)
        self.assertEqual(len(self.asked), 6)

    def test_an_answer_in_the_form_of_before_counts_and_is_asked_for_again_at_once(self):
        with open(self.path, "w") as f:
            json.dump({"at": 1e9, "movie": [{"title": "Heat", "year": 1995, "rating": "R"}], "show": []}, f)
        self.assertEqual(catalog.plex_rated(self.path)["movie"][0]["rating"], "R")
        catalog.read_plex(self.path, now=1e9 + 5, ask=self.ask)
        self.assertEqual(len(self.asked), 3)

    def test_no_answer_leaves_the_last_one_standing(self):
        catalog.read_plex(self.path, now=1e9, ask=self.ask)
        had = catalog.plex_rated(self.path)
        for self.films in (None, "<M"):
            self.assertEqual(catalog.read_plex(self.path, now=1e9 + 90000, ask=self.ask), catalog.PLEX_RETRY_S)
            self.assertEqual(catalog.plex_rated(self.path), had, "the shows alone are half an answer")
        self.assertEqual(catalog.read_plex(self.path, now=1e9 + 90000, ask=lambda path: ET.fromstring("<M/>")), catalog.PLEX_RETRY_S)
        self.assertEqual(catalog.plex_rated(self.path), had)
        with open(self.path, "w") as f:
            f.write('{"at": 5')
        self.assertEqual(catalog.plex_rated(self.path)["movie"], [])

    def test_without_a_plex_nobody_is_asked_and_the_token_is_in_no_address(self):
        with mock.patch.object(catalog.cast, "_config", return_value=(None, None)), mock.patch("urllib.request.urlopen") as web:
            self.assertEqual(catalog.read_plex(self.path), catalog.PLEX_RETRY_S)
            web.assert_not_called()
        with mock.patch("urllib.request.urlopen") as web:
            web.return_value.__enter__.return_value.read.return_value = b"<M/>"
            catalog._ask_plex("http://plex.example:32400/", "a-token", "/library/sections")
        request = web.call_args[0][0]
        self.assertEqual(request.full_url, "http://plex.example:32400/library/sections")
        self.assertEqual(request.get_header("X-plex-token"), "a-token")
        self.assertEqual(request.get_method(), "GET")


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)
        self.path = os.path.join(self.d, "library.json")
        self.lists = {"/A/Films": ["Drive (2011)"], "/B/Films": ["Heat (1995)"], "/A/Shows": ["Lost (2004)"]}
        self.calls = 0

    def read(self, now, fail=(), films=("/A/Films", "/B/Films")):
        def listing(roots):
            self.calls += 1
            self.asked = list(roots)
            if fail == "all":
                raise OSError("asleep")
            return {r: (None if r in fail else [(n, True) for n in self.lists[r]]) for r in roots}
        return catalog.library(self.path, listing, list(films), ["/A/Shows"], now=now)

    def test_a_folder_chosen_just_now_is_read_at_once_and_alone(self):
        self.read(1000.0)
        self.lists["/New"] = ["Alien (1979)", "Aliens (1986)"]
        lib = self.read(1001.0, films=("/A/Films", "/New"))
        self.assertEqual(self.asked, ["/New"])
        self.assertEqual(sorted(e["name"] for e in lib["movies"]), ["Alien (1979)", "Aliens (1986)", "Drive (2011)"])
        self.assertEqual(lib["folders"], {"/A/Films": {"titles": 1, "away": False}, "/New": {"titles": 2, "away": False}, "/A/Shows": {"titles": 1, "away": False}})
        self.assertEqual(lib["at"], 1000.0, "the rest is as old as it was")
        self.read(1000.0 + catalog.LIBRARY_S + 1, films=("/A/Films", "/New"))
        self.assertEqual(len(self.asked), 3)

    def test_a_kind_without_a_folder_is_not_known_and_not_missing(self):
        lib = self.read(1000.0, films=())
        self.assertEqual((lib["movies"], lib["unsure"]), ([], ["movie"]))
        self.assertEqual(catalog.mark({"type": "movie", "title": "Drive", "year": 2011}, lib, {})["status"], None)
        lib = catalog.library(os.path.join(self.d, "none.json"), mock.Mock(side_effect=AssertionError("asked")), [], [], now=1000.0)
        self.assertEqual((lib["folders"], lib["at"], lib["error"], lib["unsure"]), ({}, None, None, ["movie", "show"]))

    def test_a_folder_taken_off_the_list_is_forgotten(self):
        self.read(1000.0)
        lib = self.read(1001.0, films=("/A/Films",))
        self.assertEqual([e["name"] for e in lib["movies"]], ["Drive (2011)"])
        self.assertEqual(self.calls, 1, "nothing had to be read for it")
        self.read(9000.0, films=("/A/Films",))
        lib = self.read(9001.0, fail=("/B/Films",))
        self.assertEqual((lib["folders"]["/B/Films"], lib["unsure"]), ({"titles": None, "away": True}, ["movie"]), "back later, it is new")

    def test_each_folder_says_whether_it_answered(self):
        self.read(1000.0)
        lib = self.read(9000.0, fail=("/B/Films",))
        self.assertEqual({r: f["away"] for r, f in lib["folders"].items()}, {"/A/Films": False, "/B/Films": True, "/A/Shows": False})
        self.assertEqual(lib["folders"]["/B/Films"]["titles"], 1)

    def test_it_is_read_again_only_when_it_is_old(self):
        self.read(1000.0)
        self.lists["/A/Films"].append("New (2026)")
        self.assertEqual(len(self.read(1000.0 + catalog.LIBRARY_S - 1)["movies"]), 2)
        self.assertEqual(len(self.read(1000.0 + catalog.LIBRARY_S + 1)["movies"]), 3)
        self.assertEqual(self.calls, 2)

    def test_a_volume_that_did_not_answer_keeps_what_it_had(self):
        self.read(1000.0)
        lib = self.read(9000.0, fail=("/B/Films",))
        self.assertEqual(sorted(e["name"] for e in lib["movies"]), ["Drive (2011)", "Heat (1995)"])

    def test_a_volume_never_read_makes_the_rest_unsure(self):
        """A film may be on the volume that did not answer: not here is not known."""
        lib = self.read(1000.0, fail=("/B/Films",))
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
