"""The TV-show side of the library: episode parsing, ordering, featurettes, path parsing.

These are the rules ported from Visionary's series.py, and they carry the incidents that
earned them: numeric sort, featurettes last, "1920x1080" never read as an episode, the
volume map rebuilt per pass, and unreadable-vs-empty on listings."""

import shutil
import tempfile
import unittest
from unittest import mock

import series
import settings


class ParseEpisodeTests(unittest.TestCase):
    def test_standard_and_xp_patterns(self):
        eps = series.parse_episodes([
            "Show S01E02.mkv",
            "The Office - 9x01 - New Guys.mkv",
            "Show S01E10.mkv",
        ])
        self.assertEqual([e["ep"] for e in eps], ["S01E02", "S01E10", "S09E01"])

    def test_numeric_not_lexicographic(self):
        # "S01E10" sorts BEFORE "S01E2" lexicographically; zero-padded keys must not.
        eps = series.parse_episodes(["A S01E2.mkv", "A S01E10.mkv"])
        self.assertEqual([e["ep"] for e in eps], ["S01E02", "S01E10"])

    def test_resolution_never_matches(self):
        # 1920x1080 has the shape of 9x01; word boundaries and the .mp4 suffix carry it.
        eps = series.parse_episodes(["Show.S02E03.1920x1080.BluRay.mkv"])
        self.assertEqual([e["ep"] for e in eps], ["S02E03"])

    def test_sxxexx_wins_over_xpattern(self):
        # "S09E01" also contains nothing like 9x01 — but "9x01" must not re-read SxxExx first.
        eps = series.parse_episodes(["S09E01 Intro.mkv"])
        self.assertEqual([e["ep"] for e in eps], ["S09E01"])

    def test_a_space_or_a_dot_between_season_and_episode(self):
        """Seven shows of the library are named so, 414 files, and the list left every one of them out."""
        names = ["Heat - S02 E06.mkv", "Heat - S01.E03 - Two.mkv", "Heat (2016) - S01 E20 - Six (1080p).mp4", "Heat - S01 - Extras.mkv"]
        self.assertEqual([e["ep"] for e in series.parse_episodes(names)], ["S01E03", "S01E20", "S02E06"])
        self.assertEqual(series.held_in("Heat - S01.E01-E02 - One.mkv"), ["S01E01", "S01E02"])
        self.assertEqual(series.parse_path("/tv/Heat (2016)/Season 2/Heat - S02 E06.mkv")["ep"], "S02E06")

    def test_non_video_and_unmatched_skipped(self):
        eps = series.parse_episodes(["notes.txt", "Sample.mkv", "A S01E01.mkv"])
        self.assertEqual([e["ep"] for e in eps], ["S01E01"])

    def test_duplicate_episode_key_first_wins(self):
        eps = series.parse_episodes(["A S01E01 v1.mkv", "A S01E01 v2.mkv"])
        self.assertEqual(eps[0]["name"], "A S01E01 v1.mkv")


class FeaturetteTests(unittest.TestCase):
    def test_specials_sort_last(self):
        # Visionary, 2026-09-05: "S00" sorts first numerically, which puts every special
        # ahead of the season — the opposite of what the queue is for.
        q = series.build_queue([
            "Lost S00E01 Missing Pieces.mkv",
            "Lost S01E01 Pilot.mkv",
            "Lost S00E02 Another Special.mkv",
            "Lost S01E02 .mkv",
        ])
        self.assertEqual(q["remaining"], ["S01E01", "S01E02", "S00E01", "S00E02"])
        self.assertEqual(q["featurette_count"], 2)
        self.assertEqual(q["next"], {"ep": "S01E01", "name": "Lost S01E01 Pilot.mkv"})

    def test_is_featurette(self):
        self.assertTrue(series.is_featurette("S00E01"))
        self.assertFalse(series.is_featurette("S10E01"))
        self.assertFalse(series.is_featurette(None))


class ParsePathTests(unittest.TestCase):
    def test_full_remote_path(self):
        p = series.parse_path("/Media/TV-Shows/Better Call Saul (2015)/Season 3/BSCS S03E07.mkv")
        self.assertEqual(p["show"], "Better Call Saul")
        self.assertEqual(p["year"], 2015)
        self.assertEqual(p["season"], 3)
        self.assertEqual(p["ep"], "S03E07")
        self.assertEqual(p["basename"], "BSCS S03E07.mkv")

    def test_season_folder_number_when_filename_bare(self):
        p = series.parse_path("/Media/TV-Shows/Freaks and Geeks (1999)/Season 2/one.mkv")
        self.assertEqual(p["season"], 2)
        self.assertIsNone(p["ep"])
        self.assertEqual(p["show"], "Freaks and Geeks")

    def test_xpattern_in_filename(self):
        p = series.parse_path("/Media/TV-Shows/Scrubs (2001)/S09/Scrubs 9x01.mkv")
        self.assertEqual(p["ep"], "S09E01")

    def test_movie_path_returns_none(self):
        # vidalign handles "Movie (2015).mkv"; parse_path is the episode sibling only.
        self.assertIsNone(series.parse_path("/Media/Movies/Dune (2021)/Dune (2021).mkv"))

    def test_unparseable_returns_none(self):
        self.assertIsNone(series.parse_path("/Media/TV-Shows/Some Show/notes.txt"))
        self.assertIsNone(series.parse_path(""))

    def test_yearless_show_still_parses(self):
        p = series.parse_path("/Media/TV-Shows/Some Show/Season 1/one.mkv")
        self.assertEqual(p["show"], "Some Show")
        self.assertIsNone(p["year"])
        self.assertEqual(p["season"], 1)


class EditionsTests(unittest.TestCase):
    def test_an_edition_never_stands_in_for_its_episode(self):
        names = ["Show - S01E01 - A {edition-Filtered PG, also h--l} [1080p].mkv", "Show - S01E01 - A [1080p].mkv",
                 "Show - S01E02 - B {edition-Filtered G}.mkv"]
        self.assertEqual(series.parse_episodes(names), [{"ep": "S01E01", "name": names[1]}])


class SeveralEpisodesTests(unittest.TestCase):
    """Names off Adam's NAS. The second episode of such a file has a list of its own."""

    def several(self, name):
        got = series.parse_path("/Media/TV-Shows/X (2004)/Season 1/" + name)
        return got["ep"], got["several"]

    def test_a_file_that_holds_the_next_episode_too(self):
        for name, ep in (("Mad Men (2007) - S05E01-E02 - A Little Kiss (1080p BluRay x265 Silence).mkv", "S05E01"),
                         ("The.Last.Man.On.Earth.S01E01E02.Alive.in.Tucson.1080p.AMZN.WEB-DL.mkv", "S01E01"),
                         ("The Fairly OddParents - S07E18-19 - Double Oh Schnozmo + Planet Poof - [WEBDL-480p x264].mkv", "S07E18"),
                         ("Star Trek TNG S01E01E02 Encounter at Farpoint  (1080p x265 10bit Joy).mkv", "S01E01"),
                         ("Show S01E01E02E03.mkv", "S01E01"), ("Show 1x01-02.mkv", "S01E01"), ("Show S01E01 & E02.mkv", "S01E01")):
            self.assertEqual(self.several(name), (ep, True), name)

    def test_which_episodes_a_file_holds(self):
        for name, held in (("Lost (2004) - S06E17-E18 - The End.mkv", ["S06E17", "S06E18"]), ("Show S01E01E02E03.mkv", ["S01E01", "S01E02", "S01E03"]),
                           ("Show S01E01-E03.mkv", ["S01E01", "S01E02", "S01E03"]), ("Show S01E04.mkv", ["S01E04"]), ("notes.mkv", []), (None, [])):
            self.assertEqual(series.held_in(name), held, name)

    def test_a_number_that_is_no_episode(self):
        for name in ("Brooklyn Nine-Nine (2013) - S05E09 - 99 (1080p BluRay x265 Silence).mkv", "S05E09 99.mkv",
                     "Danny Phantom - S01E14 - 13 - Upscale-2160p.mkv", "Loki.S02E03.1893.UHD.BluRay.2160p.mkv",
                     "Futurama.S07E14.2-D.Blacktop.1080p.Blu-ray.mkv", "Psych (2006) - S01E05 - 9 Lives.mkv",
                     "Show S01E05-10bit.mkv", "Show S01E01-720p.mkv", "Show S01E01_x264.mkv", "Show - S01E02.mkv"):
            self.assertFalse(self.several(name)[1], name)


class TvRootsTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp()                       # the choice made on the page lives in the state folder
        self.addCleanup(shutil.rmtree, d)
        p = mock.patch.object(settings, "STATE_DIR", d)
        p.start()
        self.addCleanup(p.stop)

    def test_the_folders_chosen_on_the_page_come_first(self):
        settings.set_settings({"show_folders": ["/A/Shows"]})
        with mock.patch.object(series.transfer, "_config", lambda: {"tv_roots": ["/TV"]}):
            self.assertEqual(series.tv_roots(), ["/A/Shows"])

    def test_none_where_nobody_has_chosen_any(self):
        """No folder is no fault: nothing is asked of the NAS, and nothing raises."""
        # Patched, not read live: this machine's own config.json must not decide a unit test.
        with mock.patch.object(series.transfer, "_config", lambda: {}), mock.patch.object(series.transfer, "connect") as connect, \
                mock.patch.object(series, "_SERIES_ROOTS", {"Lost (2004)": "/b"}), mock.patch.object(series, "UNREAD", ["/b"]):
            self.assertEqual((series.tv_roots(), series.list_series(), series.UNREAD), ([], [], []))
            self.assertIsNone(series.series_root("Lost (2004)"))
            self.assertIsNone(series.list_episodes("Lost (2004)"), "not known, which is not the same as no episodes")
        connect.assert_not_called()

    def test_config_overrides_and_bads_fall_back(self):
        real = series.transfer._config
        try:
            series.transfer._config = lambda: {"tv_roots": ["/Media/TV-Shows", "/TV/"]}
            self.assertEqual(series.tv_roots(), ["/Media/TV-Shows", "/TV"])
            for bad in ([], "nope", ["/ok", 7]):
                series.transfer._config = lambda bad=bad: {"tv_roots": bad}
                self.assertEqual(series.tv_roots(), [])
        finally:
            series.transfer._config = real



class VolumeAwayTests(unittest.TestCase):
    """One of the TV volumes does not answer: its shows are not gone and none of them is empty."""

    def setUp(self):
        self.away, self.shows = set(), {"/a": ["Heat (2016)"], "/b": ["Lost (2004)"]}

        def listing(_ftp, root):
            if root in self.away:
                raise TimeoutError("timed out")
            return [(n, 0, True) for n in self.shows[root]]
        for p in (mock.patch.object(series, "tv_roots", return_value=["/a", "/b"]), mock.patch.object(series, "_SERIES_ROOTS", {}),
                  mock.patch.object(series, "UNREAD", []), mock.patch.object(series.transfer, "connect"),
                  mock.patch.object(series.transfer, "ftp_listdir_typed", listing)):
            p.start()
            self.addCleanup(p.stop)

    def test_what_was_known_of_it_stays(self):
        self.assertEqual((series.list_series(), series.UNREAD), (["Heat (2016)", "Lost (2004)"], []))
        self.away = {"/b"}
        self.assertEqual((series.list_series(), series.UNREAD), (["Heat (2016)", "Lost (2004)"], ["/b"]))
        self.assertEqual(series.series_root("Lost (2004)"), "/b")

    def test_a_folder_taken_off_the_list_leaves_nothing_behind(self):
        series.list_series()
        self.away = {"/a"}
        with mock.patch.object(series, "tv_roots", return_value=["/a"]):
            self.assertEqual(series.list_series(), ["Heat (2016)", "Lost (2004)"], "nothing answered: what was known stands")
        self.shows["/c"] = ["New (2020)"]
        with mock.patch.object(series, "tv_roots", return_value=["/a", "/c"]):
            self.assertEqual(series.list_series(), ["Heat (2016)", "New (2020)"])
            self.assertEqual(series.series_root("New (2020)"), "/c")

    def test_a_show_nobody_could_place_is_unread_and_not_empty(self):
        self.away = {"/b"}
        with mock.patch.object(series, "ftp_walk_files", return_value=[]):
            self.assertIsNone(series.list_episodes("Lost (2004)"))
            self.away = set()
            self.assertEqual(series.list_episodes("Nothing (2000)"), [])


class FlatScratchPathTests(unittest.TestCase):
    """The scan runs on the local copy, which sits flat in the scratch folder (review
    2026-12-27): the show was read off the folder and came out as "in"."""

    def test_the_show_comes_from_the_filename_when_no_folder_names_it(self):
        got = series.parse_path("/Users/x/expurgate-scratch/in/Mad Men (2007) - S01E01 - "
                                "Smoke Gets in Your Eyes (1080p BluRay x265 Silence).mkv")
        self.assertEqual((got["show"], got["year"], got["season"], got["ep"]),
                         ("Mad Men", 2007, 1, "S01E01"))

    def test_a_filename_without_a_year_still_names_the_show(self):
        got = series.parse_path("/scratch/in/Breaking.Bad.S02E03.1080p.mkv")
        self.assertEqual((got["show"], got["season"], got["ep"]), ("Breaking.Bad", 2, "S02E03"))

    def test_a_year_folder_still_wins(self):
        got = series.parse_path("/Media/TV-Shows/Mad Men (2007)/Season 01/ep - S01E01.mkv")
        self.assertEqual((got["show"], got["year"]), ("Mad Men", 2007))

class TitleTests(unittest.TestCase):
    def test_the_title_in_an_episodes_name(self):
        for name, want in (("X (2005) - S02E05 - Harbour Lights (1) (2160p BluRay x265 Q) HDR10.mkv", "Harbour Lights (1)"),
                           ("X.S01E02.Part.Two.Lamp.and.Ladder.UHD.BluRay.2160p.mkv", "Part Two Lamp and Ladder"),
                           ("X - S01E01-E02 - Harbour [1080p].mkv", "Harbour"), ("X 1x03 Lantern WEB-DL.mkv", "Lantern"),
                           ("X S01E04 The Web We Wove.mkv", "The Web We Wove"), ("X.S01E05.1080p.WEB.mkv", ""), ("X S01E06.mkv", ""), ("Harbour.mkv", ""), (None, "")):
            self.assertEqual(series.title_in(name), want, name)


if __name__ == "__main__":
    unittest.main()