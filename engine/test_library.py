"""Library-wide weak labelling. Both halves of this file exist because of a silent failure."""

import unittest

import library


class WeakLabelTests(unittest.TestCase):
    def test_G_and_PG_are_certain_negatives(self):
        """A film rated G or PG does not contain nudity — that is what the rating means — so every
        nudity detection in one is a false positive without anybody having to look."""
        for r in ("G", "PG", "TV-Y", "TV-Y7", "TV-G", "TV-PG"):
            self.assertEqual(library.weak_label(r), "clean", r)
            self.assertTrue(library.is_certain_negative(r), r)

    def test_R_is_a_CANDIDATE_not_a_positive(self):
        """Plenty of R-rated films are rated for violence or language and contain no nudity at all."""
        for r in ("R", "NC-17", "TV-MA", "Not Rated"):
            self.assertEqual(library.weak_label(r), "adult", r)
            self.assertFalse(library.is_certain_negative(r), r)

    def test_PG_13_is_kept_separate_rather_than_folded_into_either(self):
        """Mostly clean with occasional brief nudity, which makes it the worst of both."""
        self.assertEqual(library.weak_label("PG-13"), "mid")
        self.assertEqual(library.weak_label("TV-14"), "mid")
        self.assertFalse(library.is_certain_negative("PG-13"))

    def test_a_missing_or_odd_rating_is_unknown_not_clean(self):
        """Defaulting an unrated item to clean would put unlabelled nudity into the negative set,
        which is the one error that corrupts the measurement rather than just weakening it."""
        for r in ("", None, "   ", "M", "18+", "Passed"):
            self.assertEqual(library.weak_label(r), "unknown")
            self.assertFalse(library.is_certain_negative(r))

    def test_whitespace_is_tolerated(self):
        self.assertEqual(library.weak_label("  PG  "), "clean")

    def test_summarise_counts_by_label(self):
        got = library.summarise([{"rating": "G"}, {"rating": "PG"}, {"rating": "R"},
                                 {"rating": "PG-13"}, {"rating": ""}])
        self.assertEqual(got, {"clean": 2, "adult": 1, "mid": 1, "unknown": 1})


class MountTranslationTests(unittest.TestCase):
    """Plex reports paths from inside its container. A sweep built from them samples nothing and
    reports every title as a success with zero bytes — measured 2026-09-23."""

    RAW = ("/volume1/Media/Movies|/media/Movies\n"
           "/volume3/MediaVolume3/Movies|/media/vol3/Movies\n"
           "/volume2/MediaVolume2/Movies|/media/vol2/Movies\n"
           "/volume1/Media/TV-Shows|/media/TV-Shows\n"
           "garbage line with no pipe\n")

    def test_the_longest_container_path_wins(self):
        """`/media` also matches a `/media/vol3/...` path, and would send every volume-3 title to
        volume 1 — where it does not exist."""
        m = library.parse_mounts(self.RAW)
        self.assertEqual(m[0][0], "/media/vol3/Movies")
        got = library.translate_path("/media/vol3/Movies/A Bug's Life (1998).mkv", m)
        self.assertEqual(got, "/volume3/MediaVolume3/Movies/A Bug's Life (1998).mkv")

    def test_each_volume_maps_to_its_own_host_path(self):
        m = library.parse_mounts(self.RAW)
        self.assertTrue(library.translate_path("/media/Movies/x.mkv", m)
                        .startswith("/volume1/Media/Movies/"))
        self.assertTrue(library.translate_path("/media/vol2/Movies/x.mkv", m)
                        .startswith("/volume2/MediaVolume2/Movies/"))

    def test_an_unmatched_path_survives_unchanged(self):
        """A library added outside the container is already a host path and must not be mangled."""
        m = library.parse_mounts(self.RAW)
        self.assertEqual(library.translate_path("/volume4/Other/x.mkv", m), "/volume4/Other/x.mkv")

    def test_a_prefix_that_is_not_a_path_boundary_does_not_match(self):
        m = library.parse_mounts("/host/a|/media\n")
        self.assertEqual(library.translate_path("/mediaXYZ/file.mkv", m), "/mediaXYZ/file.mkv")

    def test_malformed_lines_are_skipped(self):
        self.assertEqual(len(library.parse_mounts(self.RAW)), 4)

    def test_empty_input_translates_nothing_rather_than_failing(self):
        self.assertEqual(library.translate_path("/media/Movies/x.mkv", []), "/media/Movies/x.mkv")
        self.assertEqual(library.parse_mounts(None), [])


if __name__ == "__main__":
    unittest.main()
