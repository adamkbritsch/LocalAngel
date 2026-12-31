#!/usr/bin/python3
"""Tests for engine/vidangel.py — PURE matcher logic plus the cached fetch chain with
urllib stubbed out (no test ever touches the network)."""
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import vidangel

# Drive-shaped fixtures, trimmed from the live responses (2026-12-25).
WORK_1249 = {"id": 1249, "title": "Drive", "year": 2011, "runtime": 6000,
             "slug": "drive-6bfce", "tag_count": 85}
WORK_DRIFT = {"id": 9999, "title": "Drive", "year": 2011, "runtime": 5400}
WORK_WRONG = {"id": 8888, "title": "Mulholland Drive", "year": 2001, "runtime": 7860}
SEARCH_RESPONSE = {"count": 3, "results": [WORK_WRONG, WORK_1249]}
PREVIEW = {
    "runtime": 6028,
    "categories": [
        {"id": 1, "display_title": "Language", "child_ids": [10, 11]},
        {"id": 2, "display_title": "Nudity", "child_ids": [20]},
        {"id": 3, "display_title": "Violence", "child_ids": [30, 31]},
        {"id": 10, "display_title": "Profanity", "child_ids": []},
        {"id": 11, "display_title": "Blasphemy", "child_ids": []},
        {"id": 20, "display_title": "Sex", "child_ids": []},
        {"id": 30, "display_title": "Graphic Violence", "child_ids": []},
        {"id": 31, "display_title": "Non-graphic Violence", "child_ids": []},
    ],
    "tags": [
        {"id": 5, "category_id": 30, "type": "audio", "start_approx": 100.0,
         "end_approx": 104.0},
        {"id": 1, "category_id": 10, "type": "audio", "start_approx": 50.0,
         "end_approx": 52.0},
        {"id": 2, "category_id": 74, "type": "audio", "start_approx": 70.0,
         "end_approx": 72.0},
    ],
}
SITEMAP_XML = (
    '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
    "<loc>https://www.vidangel.com/movie/drive-6bfce/</loc>"
    "<loc>https://www.vidangel.com/movie/show-some-show-abc123/</loc>"
    "<loc>https://www.vidangel.com/</loc>"
    "</urlset>"
)

# Show fixtures, trimmed from the live API (verified 2026-12-26: BB is show 655396, S1E1
# "Pilot" is catalog item 300933 with runtime 2940). Shows carry runtime 0 and a truthy
# season_count — the two fields that mark a search result as a SHOW rather than a film.
SHOW_BB = {"id": 655396, "title": "Breaking Bad", "year": 2008, "runtime": 0,
           "season_count": 5}
SHOW_MOVIE_NAMESAKE = {"id": 777, "title": "Breaking Bad", "year": 2019, "runtime": 5400}
SHOW_DETAIL = {
    "seasons": [
        {"number": 1, "episodes": [
            {"id": 300933, "title": "Pilot", "episode_number": 1, "runtime": 2940},
        ]},
        {"number": 3, "episodes": [
            {"id": 300950, "title": "Sunset", "episode_number": 7,
             "season_number": 3, "runtime": 2820},
        ]},
    ]
}


class FakeUrlopen:
    """Replaces vidangel.urllib.request.urlopen. Routes by URL substring; every call is
    recorded so cache tests can prove a second call never hit the network."""

    def __init__(self, routes):
        self.routes = routes  # [(url-substring, payload-dict-or-str)]
        self.calls = []

    def __call__(self, req, timeout=None):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        self.calls.append(url)
        for sub, payload in self.routes:
            if sub in url:
                body = (payload if isinstance(payload, str)
                        else json.dumps(payload)).encode("utf-8")

                class _Resp:
                    # urlopen's result is a context manager; get_json uses `with`.
                    def read(self):
                        return body

                    def __enter__(self):
                        return self

                    def __exit__(self, *a):
                        return False

                return _Resp()
        raise OSError("no route for %s" % url)


class PureTests(unittest.TestCase):
    def test_normalize_title(self):
        self.assertEqual(vidangel.normalize_title("The Drive (2011)"), "drive")
        self.assertEqual(vidangel.normalize_title("  Mulholland Drive!! "),
                         "mulholland drive")
        self.assertEqual(vidangel.normalize_title(""), "")
        self.assertEqual(vidangel.normalize_title(None), "")

    def test_slugify(self):
        self.assertEqual(vidangel.slugify("The Drive (2011)"), "drive")
        self.assertEqual(vidangel.slugify("A Quiet Place"), "a-quiet-place")

    def test_score_work_exact(self):
        score, reasons = vidangel.score_work("Drive (2011)", 2011, 6034.5, WORK_1249)
        self.assertGreaterEqual(score, 0.9)
        self.assertIn("title exact", reasons)
        self.assertIn("year exact", reasons)
        self.assertIn("runtime within 2%", "; ".join(reasons))

    def test_score_work_runtime_out_of_band_subtracts(self):
        # WORK_DRIFT: 5400 vs 6034.5 is 10.5% off — over the 10% band, must subtract.
        score, reasons = vidangel.score_work("Drive", 2011, 6034.5, WORK_DRIFT)
        self.assertLess(score, 0.5)
        self.assertTrue(any("runtime mismatch" in r for r in reasons))

    def test_score_work_wrong_film_below_floor(self):
        score, reasons = vidangel.score_work("Drive", 2011, 6034.5, WORK_WRONG)
        self.assertLess(score, vidangel.MIN_SCORE)
        self.assertTrue(any("title partial" in r for r in reasons))

    def test_pick_work_prefers_exact(self):
        work, score, reason = vidangel.pick_work(
            [WORK_WRONG, WORK_1249, WORK_DRIFT], "Drive", 2011, 6034.5)
        self.assertEqual(work, WORK_1249)
        self.assertGreaterEqual(score, 0.9)

    def test_pick_work_none_below_floor(self):
        work, score, reason = vidangel.pick_work(
            [WORK_WRONG], "Drive", 2011, 6034.5)
        self.assertIsNone(work)
        # pick_work reports the best attempt's reason even below the floor
        self.assertIn("title partial", reason)

    def test_pick_work_empty(self):
        work, score, reason = vidangel.pick_work([], "Drive", 2011, 6034.5)
        self.assertIsNone(work)
        self.assertIn("no candidates", reason)

    def test_slug_candidates_strips_hash_suffix(self):
        slugs = vidangel.parse_sitemap(SITEMAP_XML)
        self.assertEqual(slugs, ["drive-6bfce", "show-some-show-abc123"])
        self.assertEqual(vidangel.slug_candidates(slugs, "The Drive (2011)"),
                         ["drive-6bfce"])
        self.assertEqual(vidangel.slug_candidates(slugs, "Drive"), ["drive-6bfce"])
        self.assertEqual(vidangel.slug_candidates(slugs, ""), [])

    def test_root_of_walks_parents(self):
        cats = PREVIEW["categories"]
        self.assertEqual(vidangel.root_of(10, cats), 1)
        self.assertEqual(vidangel.root_of(31, cats), 3)
        self.assertEqual(vidangel.root_of(1, cats), 1)  # already a root
        self.assertEqual(vidangel.root_of(74, cats), 74)  # orphan leaf -> itself

    def test_root_of_cycle_safe(self):
        cats = [{"id": 5, "display_title": "A", "child_ids": [6]},
                {"id": 6, "display_title": "B", "child_ids": [5]}]
        self.assertIn(vidangel.root_of(5, cats), (5, 6))  # terminates, no hang

    def test_root_of_walks_unlisted_leaves(self):
        # 2026-12-26 (Saw preview 40714): live category lists carry the root nodes only; the
        # leaf ids appear just inside a root's child_ids. root_of must resolve them too —
        # before, the entry guard made every such leaf return itself, i.e. unmapped.
        cats = [{"id": 1, "display_title": "Profanity", "child_ids": [33, 152]}]
        self.assertEqual(vidangel.root_of(33, cats), 1)
        self.assertEqual(vidangel.root_of(152, cats), 1)

    def test_root_map_live_titles(self):
        # 2026-12-26: live previews key on second-tier titles ("Profanity", "Gore", ...) and
        # never on "Language"/"Nudity"/"Violence". Credits & Extras stays unmapped on purpose
        # (credits are not the film). Kissing is a picture filter since 2026-12-27: VidAngel
        # offers it, so Expurgate does (off above G unless switched on, plan.py).
        for title, cat in (("Profanity", "language"), ("Blasphemy", "language"),
                           ("Racial & Bigoted Slurs", "language"),
                           ("Sexual Reference", "language"),
                           ("Sex", "nudity"), ("Nudity & Immodesty", "nudity"),
                           ("Kissing", "nudity"),
                           ("Graphic Violence", "violence"),
                           ("Non-graphic Violence", "violence"),
                           ("Gore", "violence"), ("Medical & Body Process", "violence"),
                           ("Language", "language"), ("Nudity", "nudity"),
                           ("Violence", "violence")):
            self.assertEqual(vidangel.ROOT_MAP.get(title), cat)
        self.assertNotIn("Credits & Extras", vidangel.ROOT_MAP)
        self.assertEqual(vidangel.ROOT_MAP.get("Childish Language"), "language")

    def test_drugs_and_alcohol_is_a_heading_with_a_filter(self):
        """MEASURED 2026-12-28 on Pulp Fiction: VidAngel lists "Drugs & Alcohol" (7 tags: a
        needle going in, powder snorted off a mirror and in a restroom, an overdose) and the
        heading mapped to nothing, so every one stayed in at every tier, G included."""
        self.assertEqual(vidangel.ROOT_MAP.get("Drugs & Alcohol"), "violence")
        tag = {"root": "Drugs & Alcohol", "mapped_to": "violence", "type": "audiovisual"}
        self.assertTrue(vidangel.picture(tag))
        # The bucket is the engine's, not a claim about the scene: these headings are not
        # violence and nothing may treat them as violence (dialogue.mild_violence).
        self.assertIn("Drugs & Alcohol", vidangel.NOT_VIOLENCE)
        self.assertIn("Medical & Body Process", vidangel.NOT_VIOLENCE)
        self.assertNotIn("Non-graphic Violence", vidangel.NOT_VIOLENCE)

    def test_extract_tags_maps_and_sorts(self):
        tags = vidangel.extract_tags(PREVIEW)
        self.assertEqual([t["start"] for t in tags], [50.0, 70.0, 100.0])
        self.assertEqual(tags[0]["mapped_to"], "language")
        self.assertEqual(tags[1]["mapped_to"], "language")  # leaf 74, sound only: a word that is said
        self.assertNotIn("seen", tags[1])
        self.assertEqual(tags[2]["mapped_to"], "violence")
        self.assertEqual(tags[0]["root"], "Language")

    def test_a_tag_carries_what_vidangel_takes_away(self):
        """Every VidAngel tag is "audio" (the sound goes) or "audiovisual" (the picture goes
        too). The field was dropped until 2026-12-27, so a sound-only tag filed under Sex became
        a black screen whose sound could be KEPT, and a profanity SHOWN on screen stayed on
        screen (Pulp Fiction: 3 of the first kind, 13 of the second)."""
        preview = {"categories": [
            {"id": 1, "display_title": "Profanity", "child_ids": [10], "default_type": "audio"},
            {"id": 2, "display_title": "Sex", "child_ids": [20], "default_type": "audiovisual"}],
            "tags": [
                {"id": 1, "category_id": 10, "type": "audio", "start_approx": 6, "end_approx": 6},
                {"id": 2, "category_id": 10, "type": "audiovisual", "start_approx": 12,
                 "end_approx": 18},
                {"id": 3, "category_id": 20, "type": "audio", "start_approx": 24, "end_approx": 24},
                {"id": 4, "category_id": 20, "type": "audiovisual", "start_approx": 30,
                 "end_approx": 60},
                {"id": 5, "category_id": 20, "start_approx": 66, "end_approx": 66},
                {"id": 6, "category_id": 10, "type": "smellovision", "start_approx": 72,
                 "end_approx": 72}]}
        tags = {t["tag_id"]: t for t in vidangel.extract_tags(preview)}
        self.assertEqual([tags[i]["type"] for i in (1, 2, 3, 4)],
                         ["audio", "audiovisual", "audio", "audiovisual"])
        # A tag that does not say takes what its heading takes by default.
        self.assertEqual(tags[5]["type"], "audiovisual")
        self.assertEqual(tags[6]["type"], "audio")
        self.assertEqual([vidangel.picture(tags[i]) for i in (1, 2, 3, 4, 5, 6)],
                         [False, True, False, True, True, False])

    def test_a_tag_from_before_the_type_was_kept_is_read_off_its_heading(self):
        """A join stored in a map before 2026-12-27 has no `type`: scenes stay pictures and
        words stay sounds, which is what every one of them was treated as then."""
        self.assertTrue(vidangel.picture({"mapped_to": "nudity"}))
        self.assertTrue(vidangel.picture({"mapped_to": "violence"}))
        self.assertFalse(vidangel.picture({"mapped_to": "language"}))
        self.assertFalse(vidangel.picture({"mapped_to": "unmapped"}))
        self.assertFalse(vidangel.picture(None))

    def _unnamed_preview(self):
        return {"runtime": 6028,
                "categories": [{"id": 15, "display_title": "Graphic Violence", "child_ids": [15]},
                               {"id": 18, "display_title": "Profanity", "child_ids": [61]}],
                "tags": [{"id": 1, "category_id": 13, "type": "audiovisual",
                          "start_approx": 5262.0, "end_approx": 5268.0},
                         {"id": 2, "category_id": 17, "type": "audiovisual",
                          "start_approx": 3636.0, "end_approx": 3654.0},
                         {"id": 3, "category_id": 26, "type": "audio",
                          "start_approx": 4068.0, "end_approx": 4068.0},
                         {"id": 4, "category_id": 74, "type": "audiovisual",
                          "start_approx": 8736.0, "end_approx": 8742.0},
                         {"id": 5, "category_id": 99913, "type": "audiovisual",
                          "start_approx": 100.0, "end_approx": 106.0}]}

    def test_a_scene_marked_under_a_category_the_list_never_names_is_still_a_scene(self):
        """MEASURED 2026-12-28 on four cached lists: leaves 13, 17 and 26 are tagged in films
        and are the child of no heading in any of them, so their tags mapped to nothing and
        stayed in at every tier. Looked at on the two films here: Drive's drowning and its
        stabbing in shadow (13), Pulp Fiction's bloody revival and basement (17), a needle
        going in (26). They are scenes, and VidAngel's free list has no name for them."""
        tags = {t["tag_id"]: t for t in vidangel.extract_tags(self._unnamed_preview())}
        for tid in (1, 2):
            self.assertEqual(tags[tid]["mapped_to"], "violence", tid)
            self.assertEqual(tags[tid]["root"], "")
            self.assertTrue(vidangel.unnamed(tags[tid]))
            self.assertEqual(vidangel.apart(tags[tid]), vidangel.UNNAMED_LABEL)
        self.assertIn(vidangel.UNNAMED_LABEL, vidangel.NOT_VIOLENCE)

    def test_only_what_takes_the_picture_and_only_the_leaves_that_were_looked_at(self):
        tags = {t["tag_id"]: t for t in vidangel.extract_tags(self._unnamed_preview())}
        # one VidAngel only mutes is no scene: a mute of its own, under a heading of ours
        self.assertEqual((tags[3]["mapped_to"], tags[3]["root"]), ("violence", vidangel.HEARD_TALK))
        # leaf 74 sits among the WORD leaves (52 to 153): a swear word in the picture
        self.assertEqual((tags[4]["mapped_to"], tags[4]["seen"]), ("language", True))
        # a leaf nobody has looked at is not guessed at
        self.assertEqual(tags[5]["mapped_to"], vidangel.UNMAPPED)
        for tid in (3, 4, 5):
            self.assertFalse(vidangel.unnamed(tags[tid]))
            self.assertIsNone(vidangel.apart(tags[tid]))

    def test_violence_that_is_only_heard_has_a_heading_of_ours(self):
        def one(leaf, kind, cats=()):
            t, = vidangel.extract_tags({"categories": list(cats), "tags": [
                {"id": 1, "category_id": leaf, "type": kind, "start_approx": 60, "end_approx": 60}]})
            return t["mapped_to"], t["root"]
        self.assertEqual(one(13, "audio"), ("violence", vidangel.HEARD_VIOLENCE))
        self.assertEqual(one(13, "audiovisual"), ("violence", ""), "a scene, as before")
        self.assertEqual(one(17, "audio"), (vidangel.UNMAPPED, ""), "never seen, never guessed at")
        gore = [{"id": 15, "display_title": "Graphic Violence", "child_ids": [13]}]
        self.assertEqual(one(13, "audio", gore), ("violence", "Graphic Violence"), "VidAngel's own heading goes first")
        self.assertIn(vidangel.HEARD_TALK, vidangel.NOT_VIOLENCE)

    def test_a_swear_word_that_is_seen_is_a_word_and_says_so(self):
        def tags(leaf, kind, cats=()):
            return vidangel.extract_tags({"categories": list(cats), "tags": [
                {"id": 1, "category_id": leaf, "type": kind, "start_approx": 60, "end_approx": 60}]})[0]
        for leaf in range(65, 78):
            t = tags(leaf, "audiovisual")
            self.assertEqual((t["mapped_to"], t["seen"], t["root"]), ("language", True, ""), leaf)
            self.assertFalse(vidangel.unnamed(t))
            # one VidAngel only mutes is said, not seen
            self.assertEqual(tags(leaf, "audio")["mapped_to"], "language")
            self.assertNotIn("seen", tags(leaf, "audio"))
            self.assertNotIn("said", t)
        self.assertNotIn("seen", tags(61, "audiovisual"))
        self.assertEqual(tags(78, "audiovisual")["mapped_to"], vidangel.UNMAPPED, "a leaf nobody has looked at")

    def test_a_word_under_a_heading_says_where_it_is_by_its_sentence(self):
        preview = {"categories": [{"id": 1, "display_title": "Sexual Reference", "child_ids": [90]}], "tags": [
            {"id": i, "category_id": 90, "type": "audiovisual", "start_approx": 60 * i, "end_approx": 60 * i} for i in (1, 2, 3)]}
        got = vidangel.extract_tags(preview, {1: "A poster has a rude word on it.", 2: "Somebody tells a rude joke.",
                                              3: "Somebody tells a rude joke. A poster has a rude word on it."})
        self.assertEqual([(t.get("seen"), t.get("said")) for t in got], [(True, None), (None, None), (True, True)])
        self.assertEqual({t["mapped_to"] for t in got}, {"language"})

    def test_a_symbol_is_seen_and_says_that_it_is_no_word(self):
        """A flag or a costume under the slurs' heading: the row says it, so its switch can start as left in (plan.starts)."""
        preview = {"categories": [{"id": 1, "display_title": "Racial & Bigoted Slurs", "child_ids": [101]}], "tags": [
            {"id": i, "category_id": 101, "type": "audiovisual", "start_approx": 60 * i, "end_approx": 60 * i} for i in (1, 2, 3)]}
        got = vidangel.extract_tags(preview, {1: "A flag with a swastika hangs on a wall.", 2: "A poster has a rude word on it.",
                                              3: "A swastika is on a wall while a man tells a rude joke."})
        self.assertEqual([(t.get("seen"), t.get("said"), t.get("symbol")) for t in got],
                         [(True, None, True), (True, None, None), (None, None, None)])

    def test_the_immodesty_leaf_is_not_nudity(self):
        """LOOKED AT 2026-12-28, all 10 of leaf 46's tags in Pulp Fiction: waitresses in
        costume, a shirtless man in bed, a woman in a long T-shirt. Nobody undressed in any
        of 42 frames, and every one was a black screen that said "Nudity"."""
        t = {"leaf_id": 46, "root": "Nudity & Immodesty", "mapped_to": "nudity",
             "type": "audiovisual"}
        self.assertEqual(vidangel.apart(t), vidangel.IMMODESTY_LABEL)
        # only under the heading it was seen under, and only where the picture goes
        self.assertIsNone(vidangel.apart(dict(t, root="Sex")))
        self.assertIsNone(vidangel.apart(dict(t, type="audio")))
        # the heading's other leaves are what the heading says (42: Drive's dressing room)
        for leaf in (41, 42, 43, 45, 47):
            self.assertIsNone(vidangel.apart(dict(t, leaf_id=leaf)), leaf)
        # and the Sex leaves keep their own labels, under Sex alone
        self.assertEqual(vidangel.apart(dict(t, leaf_id=25, root="Sex")), vidangel.GESTURE_LABEL)
        self.assertEqual(vidangel.apart(dict(t, leaf_id=36, root="Sex")), vidangel.CONTENT_LABEL)
        self.assertIsNone(vidangel.apart(dict(t, leaf_id=25)))

    def test_a_leaf_that_has_a_heading_is_never_unnamed(self):
        t = {"leaf_id": 13, "root": "Kissing", "mapped_to": "nudity", "type": "audiovisual"}
        self.assertFalse(vidangel.unnamed(t))

    def test_extract_tags_garbage(self):
        self.assertEqual(vidangel.extract_tags(None), [])
        self.assertEqual(vidangel.extract_tags({}), [])

    def test_cache_path_sanitizes(self):
        p = vidangel.cache_path("/tmp/x", "preview/../weird key?")
        self.assertTrue(p.startswith("/tmp/x/"))
        self.assertNotIn("..", os.path.basename(p))
        self.assertTrue(p.endswith(".json"))

    def test_url_builders(self):
        self.assertEqual(vidangel.url_movie_by_slug("drive-6bfce"),
                         "https://api.vidangel.com/api/content/v2/movies/?slug=drive-6bfce")
        self.assertIn("filtering/filter-summary/?catalog_item_id=1249",
                      vidangel.url_summary(1249))
        self.assertIn("bff/filter-preview/40613/", vidangel.url_preview(40613))
        self.assertIn("content/v2/works/?query=", vidangel.url_search("Drive"))
        self.assertEqual(vidangel.url_show(655396),
                         "https://api.vidangel.com/api/content/v2/shows/655396/")

    def test_find_episode(self):
        # "S03E07" from a parsed local key: the key's season wins over the argument.
        ep = vidangel.find_episode(SHOW_DETAIL, 1, "S03E07")
        self.assertEqual(ep["id"], 300950)
        # The '9x01' convention names the show in the file too; same episode.
        self.assertEqual(vidangel.find_episode(SHOW_DETAIL, 3, "3x07")["id"], 300950)
        # A bare number with the season argument: the argument is the only season source.
        self.assertEqual(vidangel.find_episode(SHOW_DETAIL, 1, "1")["id"], 300933)
        # The key's season (01) wins over the argument (3): Pilot, not Sunset.
        self.assertEqual(vidangel.find_episode(SHOW_DETAIL, 3, "S01E01")["id"], 300933)
        # The right season answered with no matching episode number inside: None (an early
        # exit — a later season must not be searched for an episode the key already fixed).
        self.assertIsNone(vidangel.find_episode(SHOW_DETAIL, 1, "S01E03"))
        self.assertIsNone(vidangel.find_episode(None, 1, "S01E01"))
        self.assertIsNone(vidangel.find_episode("junk", 1, "S01E01"))

    def test_parse_sitemap_empty(self):
        self.assertEqual(vidangel.parse_sitemap(""), [])
        self.assertEqual(vidangel.parse_sitemap(None), [])


class FetchTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="vidangel-test-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self._real = vidangel.urllib.request.urlopen

    def tearDown(self):
        vidangel.urllib.request.urlopen = self._real

    def routes(self, **kw):
        base = [
            ("filter-preview", PREVIEW),
            ("filter-summary", {"catalog_item_id": 1249, "tag_set_id": 40613}),
            ("movies/?slug=", {"results": [WORK_1249]}),
            ("works/", SEARCH_RESPONSE),
            ("sitemap.xml", SITEMAP_XML),
        ]
        return [(k, r) for k, r in base if kw.get(k, True)]

    def test_timeline_for_drive_via_sitemap(self):
        # Search returns only the wrong film; Drive must come through the slug fallback.
        fake, _ = self._stub([("works/", {"count": 1, "results": [WORK_WRONG]}),
                              ("sitemap.xml", SITEMAP_XML),
                              ("movies/?slug=", {"results": [WORK_1249]}),
                              ("filter-summary",
                               {"catalog_item_id": 1249, "tag_set_id": 40613}),
                              ("filter-preview", PREVIEW)])
        tl, err = vidangel.timeline_for("Drive", 2011, 6034.5, cache_dir=self.dir)
        self.assertIsNone(err)
        self.assertEqual(tl["work_id"], 1249)
        self.assertEqual(tl["tag_set_id"], 40613)
        self.assertEqual(len(tl["tags"]), 3)
        self.assertEqual(tl["match_score"] >= vidangel.MIN_SCORE, True)
        # the sitemap fallback really ran
        self.assertTrue(any("sitemap.xml" in u for u in fake.calls))
        self.assertTrue(any("movies/?slug=drive-6bfce" in u for u in fake.calls))

    def test_timeline_cache_second_call_no_network(self):
        self._stub(self.routes())
        tl1, _ = vidangel.timeline_for("Drive", 2011, 6034.5, cache_dir=self.dir)
        n1 = len([c for c in self.fake.calls])
        self._stub(self.routes())  # fresh fake: any new call would be recorded
        tl2, _ = vidangel.timeline_for("Drive", 2011, 6034.5, cache_dir=self.dir)
        self.assertEqual(len(self.fake.calls), 0,
                         "second call must be pure cache: %s" % self.fake.calls)
        self.assertGreater(n1, 0)
        self.assertEqual(tl1["tag_set_id"], tl2["tag_set_id"])

    # -- what a person wrote of each entry (the hub, 2026-12-29) --
    TAG_SET = {"id": 40613, "work_id": 1249, "tags": [
        {"id": t["id"], "category_id": t.get("category_id"), "description": said}
        for t, said in zip(PREVIEW["tags"], ("A man drowns  another\nman. ", "f-word", None))]}

    def _said(self, tl):
        return {t["tag_id"]: t["description"] for t in tl["tags"]}

    def test_every_entry_says_what_a_person_wrote_of_it(self):
        self._stub([("tag-sets/40613/", self.TAG_SET)] + self.routes())
        tl, err = vidangel.timeline_for("Drive", 2011, 6034.5, cache_dir=self.dir)
        self.assertIsNone(err)
        ids = [t["id"] for t in PREVIEW["tags"]]
        self.assertEqual(self._said(tl), {ids[0]: "A man drowns another man.", ids[1]: "f-word", ids[2]: ""})
        self._stub([])
        again, _ = vidangel.timeline_for("Drive", 2011, 6034.5, cache_dir=self.dir)
        self.assertEqual((self._said(again), self.fake.calls), (self._said(tl), []))

    def test_a_list_kept_from_before_gets_its_descriptions(self):
        self._stub(self.routes())
        with mock.patch.object(vidangel, "tag_descriptions", return_value={}):
            vidangel.timeline_for("Drive", 2011, 6034.5, cache_dir=self.dir)
        self._stub([("tag-sets/40613/", self.TAG_SET)])
        tl, _ = vidangel.timeline_for("Drive", 2011, 6034.5, cache_dir=self.dir)
        self.assertIn("f-word", self._said(tl).values())
        self.assertEqual(len(self.fake.calls), 1, "only the descriptions were missing")

    def test_no_descriptions_never_costs_the_list_and_is_not_waited_for_twice(self):
        for route in ([], [("tag-sets/", "<html>not json")], [("tag-sets/", ["what"])]):
            with mock.patch.dict(vidangel._undescribed, clear=True):
                shutil.rmtree(self.dir, True)
                self._stub(route + self.routes())
                tl, err = vidangel.timeline_for("Drive", 2011, 6034.5, cache_dir=self.dir)
                self.assertIsNone(err)
                self.assertEqual(set(self._said(tl).values()), {""})
                self.assertEqual(len(tl["tags"]), 3)
                self._stub(route)
                vidangel.timeline_for("Drive", 2011, 6034.5, cache_dir=self.dir)
                self.assertEqual(self.fake.calls, [])

    def test_descriptions_that_cannot_be_asked_again_stand_as_they_were(self):
        self._stub([("tag-sets/40613/", self.TAG_SET)] + self.routes())
        vidangel.timeline_for("Drive", 2011, 6034.5, cache_dir=self.dir)
        self._stub(self.routes())
        with mock.patch.dict(vidangel._undescribed, clear=True):
            tl, _ = vidangel.timeline_for("Drive", 2011, 6034.5, cache_dir=self.dir, refresh=True)
            self.assertIn("f-word", self._said(tl).values())

    def test_what_is_no_tag_set_describes_nothing(self):
        for bad in (None, [], "x", {}, {"tags": 3}, {"tags": [None, 4, {"id": 1, "description": 7}, {"description": "x"}]}):
            self.assertEqual(vidangel.descriptions(bad), {})
        long = {"tags": [{"id": 1, "description": "a" * 5000}]}
        self.assertEqual(len(vidangel.descriptions(long)[1]), vidangel.DESCRIPTION_MAX)

    def test_timeline_corrupt_cache_recovers(self):
        self._stub(self.routes())
        vidangel.timeline_for("Drive", 2011, 6034.5, cache_dir=self.dir)
        p = vidangel.cache_path(self.dir, "preview-40613")
        with open(p, "w") as f:
            f.write("{not json")
        self._stub(self.routes())
        tl, err = vidangel.timeline_for("Drive", 2011, 6034.5, cache_dir=self.dir)
        self.assertIsNone(err)
        self.assertEqual(len(tl["tags"]), 3)
        self.assertTrue(any("filter-preview" in u for u in self.fake.calls),
                        "corrupt cache must be deleted and refetched")

    def test_timeline_dead_chain_never_raises(self):
        fake, _ = self._stub([("works/", OSError("boom")),
                              ("sitemap.xml", OSError("boom"))])
        tl, err = vidangel.timeline_for("Drive", 2011, 6034.5, cache_dir=self.dir)
        self.assertIsNone(tl)
        self.assertTrue(vidangel.unreachable(err), "nothing answered, so nothing said no")

    def test_timeline_no_tags(self):
        self._stub([
            ("filter-preview", {"runtime": 100, "categories": [], "tags": []}),
            ("filter-summary", {"tag_set_id": 40613}),
            ("works/", SEARCH_RESPONSE),
            ("movies/?slug=", {"results": [WORK_1249]}),
            ("sitemap.xml", SITEMAP_XML),
        ])
        tl, err = vidangel.timeline_for("Drive", 2011, 6034.5, cache_dir=self.dir)
        self.assertIsNone(tl)
        self.assertIn("no tags", err)

    def test_timeline_no_title(self):
        tl, err = vidangel.timeline_for("   ", None, None, cache_dir=self.dir)
        self.assertIsNone(tl)
        self.assertEqual(err, "no title")

    def test_the_title_in_the_name_goes_before_the_number(self):
        """VidAngel counts a special as an episode, so its numbers run one ahead of a file's."""
        titles = ["The Winter Special", "Harbour Lights", "A Lamp & a Ladder", "The Cr*ck in the Wall", "Low Tide (1)", "Low Tide (2)",
                  "Orchard Street", "Two Moons, Part II", "Twins", "Twins", "Episode 11", "The Gardner's Folly"]
        show = {"seasons": [{"number": 2, "episodes": [{"id": n, "episode_number": n, "season_number": 2, "title": t} for n, t in enumerate(titles, 1)]},
                            {"number": 3, "episodes": [{"id": 99, "episode_number": 1, "season_number": 3, "title": "Lantern Row"}]}]}

        def got(number, said, season=2):
            return (vidangel.find_episode(show, season, number, said) or {}).get("id")
        for number, said, want, why in (
                (1, "Harbour Lights", 2, "the title"), (0, "The Winter Special", 1, "a number VidAngel has not"),
                (2, "Lamp and a Ladder", 3, "& is and, the and a do not count"), (3, "The Crack in the Wall", 4, "a star is a letter"),
                (4, "Low Tide (1)", 5, "the first part"), (5, "Low Tide Part Two", 6, "the second"), (4, "Low Tide", 4, "either could be meant"),
                (4, "Low Tide, Parts 1-2", 5, "a file with both begins with the first"), (9, "Two Moons (2)", 8, ""), (7, "Two Moons (1)", 7, "another part"),
                (11, "The Gardener's Folly", 12, "off by a letter"), (3, "Orchard Street II", 3, "a second part is another episode"),
                (3, "Twins", 3, "two of that title"), (3, "Episode 11", 3, "says nothing"), (3, "", 3, ""), (3, "PROPER", 3, ""),
                (3, "Lantern Row", 3, "of another season")):
            self.assertEqual(got(number, said), want, (said, why))
        self.assertEqual(got("S02E01", "Harbour Lights", None), 2)
        self.assertIsNone(vidangel.find_episode(show, 2, 3, "Nobody Knows", titled=True))
        self.assertIsNone(vidangel.find_episode(show, 2, 40, "Nobody Knows"))

    # ---- the episode chain (timeline_for_episode) --------------------------
    # Route order matters: "content/v2/shows/" must precede any looser route that could
    # also match a show-detail URL (FakeUrlopen takes the FIRST substring match).

    def ep_routes(self, summary=None, preview=PREVIEW, results=None):
        return [("content/v2/shows/", SHOW_DETAIL),
                ("filter-preview", preview),
                ("filter-summary", summary if summary is not None
                 else {"catalog_item_id": 300933, "tag_set_id": 48020}),
                ("works/", {"count": 1,
                            "results": results if results is not None else [SHOW_BB]})]

    def test_timeline_for_episode_happy(self):
        # Title exact 0.50 + year exact 0.25 = 0.75, over MIN_SCORE on the first pass; the
        # local runtime is deliberately unused (shows carry runtime 0), and the episode's
        # OWN runtime 2940 comes back on the timeline for the fit.
        fake, _ = self._stub(self.ep_routes())
        tl, err = vidangel.timeline_for_episode("Breaking Bad", 2008, 1, "S01E01",
                                                cache_dir=self.dir)
        self.assertIsNone(err)
        self.assertEqual(tl["work_id"], 655396)
        self.assertEqual(tl["episode_id"], 300933)
        self.assertEqual(tl["episode_runtime"], 2940)
        self.assertEqual(tl["season"], 1)
        self.assertEqual(tl["episode"], "S01E01")
        self.assertEqual(len(tl["tags"]), 3)
        # The show-detail GET really ran, and the tag chain ran on the EPISODE's catalog id.
        self.assertTrue(any("content/v2/shows/655396/" in u for u in fake.calls))
        self.assertTrue(any("catalog_item_id=300933" in u for u in fake.calls))

    def test_a_show_of_that_name_from_another_year_is_another_show(self):
        """The first Doctor Who had the filters of the one of 2005: a year that was known and did not agree
        was dropped on the second look."""
        cache = tempfile.mkdtemp()
        show = {"id": 7, "title": "Doctor Who", "year": 2005, "season_count": 2}
        with mock.patch.object(vidangel, "search_works", return_value=[show]), \
                mock.patch.object(vidangel, "show_detail", return_value={"seasons": []}) as asked:
            for year in (1963, 2023):
                timeline, why = vidangel.timeline_for_episode("Doctor Who", year, 1, "S01E01", cache)
                self.assertIsNone(timeline)
                self.assertIn("no show with filters matched", why)
            asked.assert_not_called()
            for year in (None, 2005, 2006):
                vidangel.timeline_for_episode("Doctor Who", year, 1, "S01E01", cache)
            self.assertTrue(asked.called)

    def test_timeline_for_episode_yearless_retry(self):
        # Year None: title exact alone is 0.50, under MIN_SCORE — the SHOW_MIN_SCORE retry
        # is what carries it.
        self._stub(self.ep_routes())
        tl, err = vidangel.timeline_for_episode("Breaking Bad", None, 1, "S01E01",
                                                cache_dir=self.dir)
        self.assertIsNone(err)
        self.assertEqual(tl["work_id"], 655396)

    def test_timeline_for_episode_movie_namesake_never_matches(self):
        # A FILM sharing the show's name has no season_count and is filtered out before
        # scoring — it must not win on title alone (live: several "Breaking Bad" films).
        self._stub(self.ep_routes(results=[SHOW_MOVIE_NAMESAKE]))
        tl, err = vidangel.timeline_for_episode("Breaking Bad", 2019, 1, "S01E01",
                                                cache_dir=self.dir)
        self.assertIsNone(tl)
        self.assertIn("search returned no show", err)

    def test_timeline_for_episode_not_found(self):
        # The show matched but the season/episode is not in it: the reason says so, with
        # the show id and the key it was looking for.
        self._stub(self.ep_routes())
        tl, err = vidangel.timeline_for_episode("Breaking Bad", 2008, 99, "S99E99",
                                                cache_dir=self.dir)
        self.assertIsNone(tl)
        self.assertIn("season 99 episode S99E99 not found", err)

    def test_timeline_for_episode_no_tag_set(self):
        # summary without a tag_set_id (the tag chain runs on the episode's catalog id).
        self._stub(self.ep_routes(summary={"catalog_item_id": 300933}))
        tl, err = vidangel.timeline_for_episode("Breaking Bad", 2008, 1, "S01E01",
                                                cache_dir=self.dir)
        self.assertIsNone(tl)
        self.assertIn("filter-summary returned no tag_set_id", err)

    def test_timeline_for_episode_no_tags(self):
        self._stub(self.ep_routes(preview={"runtime": 2940, "categories": [], "tags": []}))
        tl, err = vidangel.timeline_for_episode("Breaking Bad", 2008, 1, "S01E01",
                                                cache_dir=self.dir)
        self.assertIsNone(tl)
        self.assertIn("returned no tags", err)

    def test_timeline_for_episode_no_title(self):
        # No stub installed: the guard must fire before ANY network call.
        tl, err = vidangel.timeline_for_episode("   ", None, 1, "S01E01",
                                                cache_dir=self.dir)
        self.assertIsNone(tl)
        self.assertEqual(err, "no title")

    def test_work_by_slug_missing(self):
        self._stub([("movies/?slug=", {"results": []})])
        self.assertIsNone(vidangel.work_by_slug("nope-abc", cache_dir=self.dir))

    def test_search_works_network_failure(self):
        self._stub([("works/", OSError("boom"))])
        self.assertEqual(vidangel.search_works("Drive", cache_dir=self.dir), [])

    def test_sitemap_bad_xml_gives_no_slugs(self):
        self._stub([("sitemap.xml", "not xml at all")])
        self.assertEqual(vidangel.sitemap_movie_slugs(cache_dir=self.dir), [])

    def test_get_json_refresh_bypasses_cache(self):
        self._stub([("works/", SEARCH_RESPONSE)])
        vidangel.get_json(vidangel.url_search("Drive"), self.dir, "search-drive",
                          refresh=True)
        n = len(self.fake.calls)
        vidangel.get_json(vidangel.url_search("Drive"), self.dir, "search-drive",
                          refresh=True)
        self.assertEqual(len(self.fake.calls), n + 1, "refresh must refetch")
        vidangel.get_json(vidangel.url_search("Drive"), self.dir, "search-drive")
        self.assertEqual(len(self.fake.calls), n + 1, "cached read adds no calls")

    def _stub(self, routes):
        fake = FakeUrlopen(routes)
        vidangel.urllib.request.urlopen = fake
        self.fake = fake
        return fake, None



class SameTitleTests(unittest.TestCase):
    """VidAngel's title index and the name on the folder spell one title in different ways.
    MEASURED 2026-12-28 on the cached index (3,455 movies): 654 of them begin with "the-" and
    the fallback found none, because "The" was dropped from the local side only; and a film
    named by a year ("1917", "2012") had no title left at all."""

    INDEX = ["the-magnificent-seven-82ae7", "breakfast-at-tiffanys-e4f7e", "1917-c972e",
             "2012-94415", "fear-street-1994-9b385", "fast-furious-e22ab", "drive-6bfce",
             "bones-and-all-7f29f", "a-beautiful-mind-f7417"]

    def test_the_fallback_finds_each_of_them(self):
        for title, slug in (("The Magnificent Seven", "the-magnificent-seven-82ae7"),
                            ("Breakfast at Tiffany's", "breakfast-at-tiffanys-e4f7e"),
                            ("Breakfast at Tiffany\u2019s", "breakfast-at-tiffanys-e4f7e"),
                            ("1917", "1917-c972e"), ("2012", "2012-94415"),
                            ("Fear Street 1994", "fear-street-1994-9b385"),
                            ("Fast & Furious", "fast-furious-e22ab"),
                            ("Fast and Furious", "fast-furious-e22ab"),
                            ("Bones & All", "bones-and-all-7f29f"),
                            ("Bones and All", "bones-and-all-7f29f"),
                            ("A Beautiful Mind", "a-beautiful-mind-f7417"),
                            ("The Drive (2011)", "drive-6bfce")):
            self.assertEqual(vidangel.slug_candidates(self.INDEX, title), [slug], title)

    def test_a_different_title_is_not_found_by_it(self):
        for title in ("Fear Street", "Fear Street 1978", "Seven", "The", "", None, "Tiffany"):
            self.assertEqual(vidangel.slug_candidates(self.INDEX, title), [], title)

    def test_a_year_that_is_the_title_is_kept_and_one_in_brackets_is_not(self):
        self.assertEqual(vidangel.normalize_title("1917 (2019)"), "1917")
        self.assertEqual(vidangel.normalize_title("Blade Runner 2049 (2017)"), "blade runner 2049")
        self.assertEqual(vidangel.normalize_title("Drive [2011]"), "drive")

    def test_a_name_off_the_nas_is_the_title_it_is(self):
        """Its bytes come one letter each: Les Miserables with its accent was two letters longer than the title
        VidAngel has, so the film was refused for having no filters. It has 140."""
        wire = "Les Mis\xc3\xa9rables"
        self.assertEqual(vidangel.spelled(wire), "Les Mis\u00e9rables")
        self.assertEqual(vidangel.match_key(wire), vidangel.match_key("Les Mis\u00e9rables"))
        self.assertEqual(vidangel.slugify(wire), "les-miserables")
        for right in ("Les Mis\u00e9rables", "Am\u00e9lie", "Ocean\u2019s Eleven", "Drive", ""):
            self.assertEqual(vidangel.spelled(right), right)
        self.assertEqual(vidangel.spelled(None), "")

    def test_accents_and_apostrophes_are_spelling(self):
        self.assertEqual(vidangel.normalize_title("Am\u00e9lie"), "amelie")
        self.assertEqual(vidangel.normalize_title("Ocean\u2019s Eleven"), "oceans eleven")

    def test_two_spellings_are_the_same_film_to_the_matcher(self):
        for a, b in (("Fast and Furious", "Fast & Furious"), ("Ocean's Eleven", "Oceans Eleven"),
                     ("Spiderman", "Spider-Man"), ("Amelie", "Am\u00e9lie"), ("1917", "1917"),
                     ("Matrix", "The Matrix")):
            score, reasons = vidangel.score_work(a, 2001, None, {"title": b, "year": 2001})
            self.assertIn("title exact", reasons, (a, b))
            self.assertGreaterEqual(score, vidangel.MIN_SCORE)

    def picked(self, title, year, length, *works):
        got = vidangel.pick_work([{"title": t, "year": y, "runtime": r} for t, y, r in works], title, year, length)[0]
        return got and got["title"]

    def test_letters_inside_a_word_are_no_title(self):
        """"It" stands in "City": the same year and as long, and its page showed the other film's filters."""
        for title, year, length, other in (("It", 2017, 8100, ("The City of Planets", 2017, 8160)),
                                           ("Her", 2013, 7560, ("Jack Reacher", 2013, 7560)),
                                           ("Saw", 2004, 6180, ("Sawdust", 2004, 6180))):
            self.assertIsNone(self.picked(title, year, length, other), title)

    def test_a_word_of_a_title_counts_with_the_year_and_the_length(self):
        self.assertIsNone(self.picked("Home", 2015, 5635, ("Daddy's Home", 2015, 5760)), "2.2% apart")
        self.assertIsNone(self.picked("Frozen", 2013, 6120, ("The Frozen Ground", 2013, 6300)))
        self.assertIsNone(self.picked("Saw", 2004, 5600, ("Saw II", 2005, 5580)), "a sequel is a year later")
        for title, year, length, whole in (("E.T.", 1982, 6890, ("E.T. the Extra-Terrestrial", 1982, 6900)),
                                           ("National Lampoon's Animal House", 1978, 6530, ("Animal House", 1978, 6540))):
            self.assertEqual(self.picked(title, year, length, whole), whole[0])

    def test_a_title_without_its_subtitle_is_the_same_film(self):
        for title, year, length, whole in (("Glass Onion", 2022, 8350, ("Glass Onion: A Knives Out Mystery", 2022, 8400)),
                                           ("F1 - The Movie", 2025, 9330, ("F1", 2025, 9720))):
            self.assertEqual(self.picked(title, year, length, whole), whole[0])

    def test_a_film_of_that_name_from_another_year_is_another_film(self):
        """The name and a length within a tenth were enough: a cartoon had the filters of a film with actors."""
        self.assertIsNone(self.picked("Hercules", 1997, 5580, ("Hercules", 2014, 5880)))
        self.assertIsNone(self.picked("Hercules", 1997, 5880, ("Hercules", 2014, 5880)), "as long to the second")
        self.assertEqual(self.picked("Hercules", None, 5880, ("Hercules", 2014, 5880)), "Hercules", "not known is not a no")
        self.assertEqual(self.picked("Hercules", 2013, 5880, ("Hercules", 2014, 5880)), "Hercules")

    def test_a_sequel_named_by_a_year_is_another_film(self):
        score, reasons = vidangel.score_work("Blade Runner 2049", None, None,
                                             {"title": "Blade Runner", "year": 1982})
        self.assertNotIn("title exact", reasons)
        self.assertLess(score, vidangel.SHOW_MIN_SCORE)


class NoAnswerIsNotNoTests(unittest.TestCase):
    """A lookup that got NO ANSWER (the network down, VidAngel's server failing) used to read
    exactly like VidAngel answering "not carried": the film's page said "VidAngel has no
    filters for this title" and Start was refused, for a film it has."""

    setUp, tearDown, _stub = FetchTests.setUp, FetchTests.tearDown, FetchTests._stub

    HIT = [("filter-preview", PREVIEW),
           ("filter-summary", {"catalog_item_id": 1249, "tag_set_id": 40613}),
           ("movies/?slug=", {"results": [WORK_1249]}),
           ("works/", {"results": [WORK_WRONG]}), ("sitemap.xml", SITEMAP_XML)]

    def _failing(self, part, exc):
        """Every answer as it should be, but `part` of the chain fails with `exc`."""
        fake, _ = self._stub(self.HIT)

        def call(req, timeout=None):
            if part in req.full_url:
                fake.calls.append(req.full_url)
                raise exc
            return fake(req, timeout)
        vidangel.urllib.request.urlopen = call
        return fake

    @staticmethod
    def _http(code):
        import urllib.error
        return urllib.error.HTTPError("https://example.invalid", code, "x", {}, None)

    def test_a_failure_anywhere_in_the_chain_is_not_a_no(self):
        for part in ("sitemap.xml", "movies/?slug=", "filter-summary", "filter-preview"):
            for exc in (OSError("no route to host"), self._http(503), self._http(429),
                        self._http(403), TimeoutError("timed out")):
                self._failing(part, exc)
                tl, why = vidangel.timeline_for("Drive", 2011, None,
                                                cache_dir=os.path.join(self.dir, "none"))
                shutil.rmtree(os.path.join(self.dir, "none"), True)
                self.assertIsNone(tl)
                self.assertTrue(vidangel.unreachable(why), (part, exc, why))

    def test_an_answer_that_says_no_is_a_no(self):
        self._failing("filter-summary", self._http(404))
        tl, why = vidangel.timeline_for("Drive", 2011, None, cache_dir=self.dir)
        self.assertIsNone(tl)
        self.assertFalse(vidangel.unreachable(why), why)
        self._stub([("works/", {"results": []}), ("sitemap.xml", SITEMAP_XML)])
        _tl, why = vidangel.timeline_for("Nothing Like It", 2011, None, cache_dir=self.dir)
        self.assertFalse(vidangel.unreachable(why), why)

    def test_a_failure_the_chain_got_past_does_not_matter(self):
        self._failing("works/", OSError("down"))
        tl, why = vidangel.timeline_for("Drive", 2011, None, cache_dir=self.dir)
        self.assertEqual((tl or {}).get("work_id"), 1249, why)

    def test_an_episode_the_same(self):
        self._stub([("works/", {"results": [SHOW_BB]})])      # and nothing else answers
        tl, why = vidangel.timeline_for_episode("Breaking Bad", 2008, 1, 1, cache_dir=self.dir)
        self.assertIsNone(tl)
        self.assertTrue(vidangel.unreachable(why), why)

    def test_garbage_is_not_unreachable(self):
        for why in (None, "", 7, "no title"):
            self.assertFalse(vidangel.unreachable(why))
        self.assertTrue(vidangel.unreachable("vidangel fetch failed: 'NoneType' ..."))

    # A NO IS ASKED AGAIN. VidAngel adds titles; the answers were cached for good, so a film
    # looked up the week before it arrived there stayed "no filters" even after Remove and add.

    def _older(self, seconds):
        for n in os.listdir(self.dir):
            p = os.path.join(self.dir, n)
            t = os.path.getmtime(p) - seconds
            os.utime(p, (t, t))

    def _said_no(self):
        self._stub([("works/", {"results": []}), ("sitemap.xml", "<urlset></urlset>")])
        tl, _why = vidangel.timeline_for("Drive", 2011, None, cache_dir=self.dir)
        self.assertIsNone(tl)

    def test_a_no_from_days_ago_is_asked_again(self):
        self._said_no()
        self._older(3 * 86400)
        self._stub(self.HIT)
        tl, why = vidangel.timeline_for("Drive", 2011, None, cache_dir=self.dir)
        self.assertEqual((tl or {}).get("work_id"), 1249, why)

    def test_a_no_from_today_costs_nothing(self):
        self._said_no()
        self._stub(self.HIT)
        tl, _why = vidangel.timeline_for("Drive", 2011, None, cache_dir=self.dir)
        self.assertIsNone(tl)
        self.assertEqual(self.fake.calls, [])

    def test_a_yes_is_never_asked_again(self):
        self._stub(self.HIT)
        vidangel.timeline_for("Drive", 2011, None, cache_dir=self.dir)
        self._older(400 * 86400)
        self._stub(self.HIT)
        tl, _why = vidangel.timeline_for("Drive", 2011, None, cache_dir=self.dir)
        self.assertEqual(tl["work_id"], 1249)
        self.assertEqual(self.fake.calls, [], "VidAngel's data for a title does not change")

    def test_an_old_no_stands_while_vidangel_cannot_be_asked(self):
        self._said_no()
        self._older(3 * 86400)
        self._failing("", OSError("down"))
        tl, why = vidangel.timeline_for("Drive", 2011, None, cache_dir=self.dir)
        self.assertIsNone(tl)
        self.assertFalse(vidangel.unreachable(why), "it was answered, only not today: %s" % why)


class CutOffEndTests(unittest.TestCase):
    def test_a_mark_that_ends_before_it_begins_is_one_slot_at_its_start(self):
        (tag,) = vidangel.extract_tags({"categories": [], "tags": [
            {"id": 1, "category_id": 13, "type": "audiovisual", "start_approx": 900, "end_approx": 600}]})
        self.assertEqual((tag["start"], tag["end"]), (900.0, 900.0))


class RatingTests(unittest.TestCase):
    def test_the_record_names_the_rating_two_ways(self):
        """A search result has mpaa_rating; a title fetched by its address has rating (Drive:
        rating "R", mpaa_rating null)."""
        self.assertEqual(vidangel.rating_of({"rating": "R", "mpaa_rating": None}), "R")
        self.assertEqual(vidangel.rating_of({"rating": None, "mpaa_rating": "PG-13"}), "PG-13")
        self.assertEqual(vidangel.rating_of({"rating": "PG", "mpaa_rating": " R "}), "R")

    def test_nothing_named_is_none(self):
        for work in (None, {}, {"rating": ""}, {"rating": 7}, "R", []):
            self.assertIsNone(vidangel.rating_of(work))


class GestureTests(unittest.TestCase):
    """Live-caught 2026-12-27 (Drive's debug reel: two men talking in a restaurant were captioned as a
    sex scene). VidAngel's tag there is filed under Sex, leaf 25, one
    slot: a man answers a price with a raised middle finger. The other film that has the leaf
    (Pulp Fiction, 53:36) has a man alone at a mirror, talking. Neither is a sex scene."""

    def _tag(self, leaf, kind="audiovisual", root="Sex", mapped="nudity"):
        return {"tag_id": 1, "leaf_id": leaf, "root": root, "mapped_to": mapped, "type": kind,
                "start": 1266, "end": 1266}

    def test_the_leaf_measured_as_a_gesture_is_one(self):
        self.assertTrue(vidangel.gesture(self._tag(25)))
        self.assertTrue(vidangel.gesture(self._tag("25")))

    def test_every_other_leaf_under_sex_is_still_a_scene(self):
        for leaf in (36, 37, 38, 39, 40, None, "x"):
            self.assertFalse(vidangel.gesture(self._tag(leaf)), leaf)
        for leaf in (37, 38, 39, 40, None, "x"):
            self.assertIsNone(vidangel.apart(self._tag(leaf)), leaf)

    def test_the_leaf_that_marks_a_bar_and_a_blown_skirt_is_not_a_sex_scene(self):
        """MEASURED 2026-12-28 on Pulp Fiction, by looking at the frames of all 8 of its
        leaf-36 tags: two men talking in a bar that is a strip club by day (24:29), a hug under
        its neon sign, a woman licking a cigarette paper, a skirt blown up in a diner, two men
        tied to chairs. The edition called each "A sex scene" and muted the talk."""
        self.assertEqual(vidangel.apart(self._tag(36)), vidangel.CONTENT_LABEL)
        self.assertEqual(vidangel.apart(self._tag("36")), vidangel.CONTENT_LABEL)
        self.assertEqual(vidangel.apart(self._tag(25)), vidangel.GESTURE_LABEL)
        self.assertEqual(vidangel.CONTENT_LABEL, "Sexual content")
        # something seen: a tag VidAngel only mutes keeps being a mute
        self.assertIsNone(vidangel.apart(self._tag(36, kind="audio")))
        # only under the heading it was seen under
        self.assertIsNone(vidangel.apart(self._tag(36, root="Graphic Violence", mapped="violence")))
        for bad in (None, "x", 3, [], {}):
            self.assertIsNone(vidangel.apart(bad))

    @staticmethod
    def _preview(tags):
        cats = [{"id": 24, "display_title": "Sex", "child_ids": [25, 36, 37, 38, 39, 40],
                 "default_type": "audiovisual"},
                {"id": 15, "display_title": "Graphic Violence", "child_ids": [15],
                 "default_type": "audiovisual"}]
        return {"categories": cats, "tags": [
            {"id": i, "category_id": leaf, "start_approx": a, "end_approx": b, "type": kind}
            for i, (leaf, a, b, kind) in enumerate(tags, 1)]}

    def test_leaf_40_with_violence_marked_inside_it_is_the_assault(self):
        """Pulp Fiction's assault is three leaf-40 tags (1:42:18 to 1:45:24), each with graphic
        violence marked inside it, and read "A kissing scene" at G. The leaf ALONE is not one:
        LOOKED AT 2026-12-28, Saw's one tag of it (0:43:30) is two men talking in a car, and
        nothing violent is marked over it, nor over Gladiator's (1:49:42)."""
        av, au = "audiovisual", "audio"
        rows = vidangel.extract_tags(self._preview([
            (40, 6138, 6204, av), (15, 6198, 6216, av),      # the assault, violence inside it
            (40, 2610, 2610, av), (15, 2538, 2544, av),      # Saw: violence a minute before
            (37, 7000, 7060, av), (15, 7030, 7040, av),      # a couple, and somebody walks in
            (40, 6036, 6036, au), (15, 6030, 6042, av)]))    # only its sound is taken
        called = dict((t["tag_id"], vidangel.apart(t)) for t in rows)
        self.assertEqual(called[1], vidangel.ASSAULT_LABEL)
        self.assertEqual([called[i] for i in range(2, 9)], [None] * 7)
        self.assertEqual(vidangel.ASSAULT_LABEL, "Sexual assault")
        self.assertNotIn(vidangel.ASSAULT_LABEL, vidangel.ROOT_MAP)
        self.assertEqual([t["mapped_to"] for t in rows if t["tag_id"] == 1], ["nudity"])

    def test_an_attack_is_called_one_by_its_sentence(self):
        """The Trial of the Chicago 7 at G called an attack "a kissing scene" (2026-12-31)."""
        def called(leaf, sentence, root="Sex"):
            t = {"type": "audiovisual", "root": root, "leaf_id": leaf, "description": sentence}
            name = vidangel.apart(t)
            self.assertNotIn("assault", t, "what the judge is told stays as it was")
            return name
        for leaf, sentence in ((40, "Two guards hold a prisoner down and pull at her coat."), (40, "A stranger grabs a woman; she gets away."),
                               (38, "A soldier rapes a villager."), (37, "He forces her down on the bed and kisses her."),
                               (None, "He tries to rape her until a neighbor comes in.")):
            self.assertEqual(called(leaf, sentence), vidangel.ASSAULT_LABEL, sentence)
        for leaf, sentence in ((40, "A woman tells a friend that she was raped."), (40, ""), (38, "A couple has sex in a car."),
                               (37, "They fall onto the bed and kiss."), (38, "She talks about a man who forced her to undress."),
                               (37, "He pulls down her dress while they kiss."), (40, "She reads a statement about what was done to her.")):
            self.assertIsNone(called(leaf, sentence), sentence)
        self.assertEqual(called(36, "He tries to rape her."), vidangel.CONTENT_LABEL)
        self.assertEqual(called(46, "He forces her to undress.", "Nudity & Immodesty"), vidangel.IMMODESTY_LABEL)

    def test_the_assault_stays_on_vidangels_own_sex_switch(self):
        import plan
        t = dict(self._tag(40), assault=True)
        self.assertEqual(vidangel.apart(t), vidangel.ASSAULT_LABEL)
        self.assertEqual(plan.group_of(t)["key"], plan.group_of(self._tag(37))["key"])

    def test_a_sound_only_tag_is_never_a_gesture(self):
        """A gesture is something seen. A tag VidAngel only mutes keeps being a mute."""
        self.assertFalse(vidangel.gesture(self._tag(25, kind="audio")))

    def test_garbage_is_total(self):
        for bad in (None, "x", 3, [], {}):
            self.assertFalse(vidangel.gesture(bad))

    def test_the_label_is_not_a_heading_vidangel_has(self):
        """The label is ours: nothing may read it back as a VidAngel heading."""
        self.assertNotIn(vidangel.GESTURE_LABEL, vidangel.ROOT_MAP)
        self.assertNotIn(vidangel.CONTENT_LABEL, vidangel.ROOT_MAP)


class UsualRuntimeTests(unittest.TestCase):
    def test_the_middle_episode_of_the_season(self):
        d = {"seasons": [{"number": 1, "episodes": [{"runtime": 5460}, {"runtime": 2760}, {"runtime": None}, {"runtime": 2700}]},
                         {"number": 2, "episodes": []}]}
        self.assertEqual(vidangel.usual_runtime(d, 1), 2760)
        for detail, season in ((d, 2), (d, 3), (d, None), (None, 1), ({"seasons": [{}]}, 1)):
            self.assertIsNone(vidangel.usual_runtime(detail, season))

    def test_an_episode_vidangel_lists_as_a_double_one(self):
        self.assertTrue(vidangel.is_double(5460, 2760))
        for runtime, usual in ((2940, 2880), (3600, 2760), (5460, None), (None, 2760), (None, None), (5460, 0)):
            self.assertFalse(vidangel.is_double(runtime, usual), (runtime, usual))


if __name__ == "__main__":
    unittest.main()