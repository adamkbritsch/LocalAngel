#!/usr/bin/python3
"""Tests for engine/vidalign.py — V4 of docs/VIDANGEL.md ("seeds become review moments"):
the path is the metadata source, the fit lands VidAngel tags on the local timeline, the scan's
own findings are never seeded twice, and a dead chain degrades to scan-only without raising."""
import unittest

import align
import timing
import vidalign
import vidangel

RATE = "24000/1001"
# The real queue.json path shape (Radarr layout): clean "Title (Year)" folder, noisy filename.
DRIVE_PATH = ("/MediaVolume3/Movies/Drive (2011)/Drive (2011) {edition-Theatrical}"
              " [2160p].mkv")


def _tag(start, end, mapped_to="language", leaf="Profanity"):
    return {"start": start, "end": end, "mapped_to": mapped_to, "leaf": leaf,
            "tag_id": 7, "root": "language"}


class TitleYearTests(unittest.TestCase):
    def test_real_drive_path(self):
        self.assertEqual(vidalign.title_year_from_path(DRIVE_PATH), ("Drive", 2011))

    def test_title_in_filename_only(self):
        self.assertEqual(vidalign.title_year_from_path("/media/Dark Knight (2008).mkv"),
                         ("Dark Knight", 2008))

    def test_junk_and_empty(self):
        for junk in (None, "", "/media/movie.mkv", "/a/b/Some Film.mkv", 42):
            self.assertEqual(vidalign.title_year_from_path(junk), (None, None))

    def test_never_raises_on_nasty_component(self):
        self.assertEqual(vidalign.title_year_from_path("/x/((1999))").__len__(), 2)


class MapTests(unittest.TestCase):
    def test_va_by_cat_drops_unmapped_and_garbage(self):
        tags = [_tag(10, 20), _tag(30, 40, mapped_to=vidangel.UNMAPPED),
                "junk", {"start": "x", "end": 5}, _tag(50, 40)]
        out = vidalign.va_by_cat(tags)
        self.assertEqual(set(out), {"language"})
        self.assertEqual(out["language"], [(10.0, 20.0), (40.0, 50.0)])

    def test_local_by_cat_converts_frames(self):
        moments = [{"category": "nudity", "start_frame": 2400, "end_frame": 2640},
                   {"category": "nudity"},  # missing frames: skipped, not a crash
                   "junk"]
        out = vidalign.local_by_cat(moments, RATE)
        s = timing.frames_to_seconds(2400, RATE)
        e = timing.frames_to_seconds(2640, RATE)
        self.assertEqual(out["nudity"], [(s, e)])

    def test_local_by_cat_bad_rate(self):
        self.assertEqual(vidalign.local_by_cat(
            [{"category": "x", "start_frame": 10, "end_frame": 20}], "abc"), {})


class SeedTests(unittest.TestCase):
    FIT = {"scale": 1.0, "offset": 10.0, "confidence": 0.8}

    def _seed(self, tags, local_moments=None, runtime=1000.0, fit=None):
        return vidalign.seed_moments(fit if fit is not None else self.FIT, tags,
                                     local_moments or [], RATE, runtime)

    def test_no_fit_or_bad_runtime(self):
        self.assertEqual(self._seed([_tag(100, 105)], runtime=0), [])
        self.assertEqual(self._seed([_tag(100, 105)], fit={"scale": None}), [])
        self.assertEqual(self._seed([_tag(100, 105)], runtime="junk"), [])

    def test_seed_shape_and_suggestions(self):
        seeds = self._seed([_tag(100, 105, leaf="Hell")])
        self.assertEqual(len(seeds), 1)
        s = seeds[0]
        lo = timing.seconds_to_frames(110 - vidalign.PAD_S, RATE)
        hi = timing.seconds_to_frames(115 + vidalign.PAD_S, RATE)
        self.assertEqual((s["start_frame"], s["end_frame"]), (lo, hi))
        self.assertEqual(s["category"], "language")
        self.assertEqual(s["label"], "Hell")
        self.assertEqual(s["suggested_decision"], "mute")
        self.assertEqual(s["bucket"], "review")
        self.assertEqual(s["sources"], ["vidangel"])
        self.assertEqual(s["confidence"], 0.8)
        self.assertIn("Hell", s["note"])

    def test_unmapped_tags_never_seed(self):
        self.assertEqual(self._seed([_tag(100, 105, mapped_to=vidangel.UNMAPPED)]), [])

    def test_scan_findings_are_not_seeded_twice(self):
        # Local span 2400-2640 frames ~= 100.1-110.1 s.
        local = [{"category": "language", "start_frame": 2400, "end_frame": 2640}]
        # VA 120-125 -> mapped (130,135) + pad (129.5,135.5): clear of the local span, seeded.
        self.assertEqual(len(self._seed([_tag(120, 125)], local)), 1)
        # VA 90-95 -> mapped (100,105) + pad (99.5,105.5): overlaps the local span, skipped.
        self.assertEqual(self._seed([_tag(90, 95)], local), [])

    def test_overlap_is_per_category(self):
        local = [{"category": "language", "start_frame": 2400, "end_frame": 2640}]
        seeds = self._seed([_tag(85, 95, mapped_to="nudity", leaf="Full frontal")], local)
        self.assertEqual([s["category"] for s in seeds], ["nudity"])

    def test_duplicate_tags_merge_to_one_seed(self):
        seeds = self._seed([_tag(100, 105), _tag(102, 108)])
        self.assertEqual(len(seeds), 1)

    def test_tag_past_the_end_is_dropped(self):
        self.assertEqual(self._seed([_tag(5000, 5010)]), [])

    def test_bad_entries_are_skipped(self):
        self.assertEqual(self._seed(["junk", {"start": None, "end": 3}]), [])

    def test_seed_is_pass1_raw_shape(self):
        s = self._seed([_tag(100, 105)])[0]
        for key in ("category", "label", "start_frame", "end_frame", "bucket",
                    "sources", "note"):
            self.assertIn(key, s)
        # shaped by pass1's loop, so no id and no frames list here
        self.assertNotIn("id", s)
        self.assertNotIn("frames", s)


class TimelineTests(unittest.TestCase):
    """The timeline as data (2026-12-26): one row per raw tag, mapped or not, so an AI
    reader sees everything VidAngel said — including the tags seeding skipped."""
    FIT = {"scale": 1.0, "offset": 10.0, "confidence": 0.8}

    def test_rows_map_each_tag(self):
        rows = vidalign.timeline_rows(self.FIT, [_tag(100, 105)], 1000.0)
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual((r["category"], r["leaf"], r["tag_id"]), ("language", "Profanity", 7))
        self.assertEqual((r["va_start"], r["va_end"]), (100.0, 105.0))
        self.assertEqual((r["local_start"], r["local_end"]), (110.0, 115.0))

    def test_unmapped_rows_stay_with_null_local(self):
        rows = vidalign.timeline_rows(
            self.FIT, [_tag(100, 105, mapped_to=vidangel.UNMAPPED)], 1000.0)
        self.assertEqual(rows[0]["category"], vidangel.UNMAPPED)
        self.assertEqual((rows[0]["local_start"], rows[0]["local_end"]), (None, None))

    def test_no_scale_means_null_local_but_rows_survive(self):
        rows = vidalign.timeline_rows({"scale": None}, [_tag(100, 105)], 1000.0)
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["local_start"], rows[0]["local_end"]), (None, None))

    def test_inverted_and_garbage_are_total(self):
        self.assertEqual(vidalign.timeline_rows(None, None, None), [])
        rows = vidalign.timeline_rows(self.FIT, ["junk", {"start": "x", "end": 5},
                                                  _tag(200, 150)], 1000.0)
        self.assertEqual(len(rows), 1)
        # 200-150 arrives inverted; rows keep order, not raise.
        self.assertEqual((rows[0]["va_start"], rows[0]["va_end"]), (150.0, 200.0))


class RuntimeWarningTests(unittest.TestCase):
    """The cut check (2026-12-26, Adam importing a "Director's Cut" of Saw): a file whose length
    differs from the VidAngel copy beyond score_work's 2% boundary is a different cut, and every
    timestamp would land on the wrong scene even when the fit is confident."""

    def test_ordinary_reencode_drift_is_silent(self):
        self.assertIsNone(vidalign.runtime_warning(1000.0, 1006.0))  # 0.6%
        self.assertIsNone(vidalign.runtime_warning(1020.0, 1000.0))  # exactly at the boundary

    def test_a_different_cut_warns_and_names_the_side(self):
        w = vidalign.runtime_warning(5860.0, 6172.0)  # local 5% shorter than VA
        self.assertIn("shorter", w)
        self.assertIn("5%", w)
        self.assertIn("different cut", w)
        w2 = vidalign.runtime_warning(6600.0, 6172.0)  # local longer
        self.assertIn("longer", w2)

    def test_missing_non_positive_or_garbage_runtimes_are_silent(self):
        """A show's work.runtime is 0; the episode chain supplies the real one before this runs.
        Missing or junk runtime is no signal, not a warning."""
        for lr, vr in ((None, 6000.0), (1000.0, None), (1000.0, 0), (0, 1000.0),
                       (1000.0, -5), ("junk", 1000.0), (1000.0, "junk")):
            self.assertIsNone(vidalign.runtime_warning(lr, vr), "%s vs %s" % (lr, vr))


class AttachTests(unittest.TestCase):
    def _sm(self):
        return {"media": {"rate": RATE, "duration_s": 1000.0}}

    def test_no_title_is_scan_only(self):
        calls = []

        def fetch(*a, **k):
            calls.append(a)
            return {}, None

        sm = self._sm()
        self.assertEqual(vidalign.attach(sm, "/media/movie.mkv", [], fetch=fetch), [])
        self.assertEqual(calls, [])  # never reaches the network
        info = sm["vidangel"]
        self.assertFalse(info["matched"])
        self.assertIn("no title", info["reason"])

    def test_dead_chain_degrades_with_reason(self):
        sm = self._sm()
        seeds = vidalign.attach(sm, DRIVE_PATH, [], fetch=lambda *a, **k: (None, "no work"))
        self.assertEqual(seeds, [])
        self.assertFalse(sm["vidangel"]["matched"])
        self.assertEqual(sm["vidangel"]["reason"], "no work")

    def test_raising_fetch_degrades_with_reason(self):
        sm = self._sm()

        def boom(*a, **k):
            raise RuntimeError("api down")

        seeds = vidalign.attach(sm, DRIVE_PATH, [], fetch=boom)
        self.assertEqual(seeds, [])
        self.assertIn("api down", sm["vidangel"]["reason"])

    def test_happy_path_stores_fit_and_returns_seeds(self):
        timeline = {
            "work": {"runtime": 1006.0, "id": 1249},
            "work_id": 1249, "tag_set_id": 40613, "match_score": 0.95,
            "match_reason": "title+year",
            "tags": [_tag(100, 105), _tag(300, 310, mapped_to="nudity", leaf="Rear"),
                     _tag(500, 505, mapped_to=vidangel.UNMAPPED)],
        }
        sm = self._sm()
        seeds = vidalign.attach(sm, DRIVE_PATH, [], fetch=lambda *a, **k: (timeline, None))
        info = sm["vidangel"]
        self.assertTrue(info["matched"])
        self.assertEqual((info["title"], info["year"]), ("Drive", 2011))
        self.assertEqual(info["match_score"], 0.95)
        self.assertEqual(info["tags"], 3)
        self.assertEqual(info["unmapped_tags"], 1)
        # one row per raw tag, persisted on the map for the adjudication seam to read (2026-12-26)
        rows = info["timeline"]
        self.assertEqual(len(rows), 3)
        self.assertEqual([r["category"] for r in rows], ["language", "nudity", vidangel.UNMAPPED])
        self.assertIsNone(rows[2]["local_start"])
        # the fit here is runtime-only (1000/1006), so the mapped rows land where map_span says
        self.assertAlmostEqual(rows[0]["local_start"], 100.0 * 1000.0 / 1006.0, places=2)
        self.assertLess(rows[0]["local_end"], rows[0]["local_start"] + 6)
        self.assertEqual(info["seeded"], len(seeds))
        self.assertEqual({s["category"] for s in seeds}, {"language", "nudity"})
        # fit landed via runtime scale 1000/1006 and no anchors (no local moments):
        # confidence 0, whole film unreliable — the seed spans still map by scale.
        self.assertEqual(info["n_anchors"], 0)
        self.assertEqual(info["confidence"], 0)
        self.assertEqual(info["unreliable"], [0.0, 1000.0])
        self.assertEqual(len(info["zones"]), 1)
        limit = timing.seconds_to_frames(1000.0, RATE)
        for seed in seeds:
            self.assertGreaterEqual(seed["start_frame"], 0)
            self.assertLessEqual(seed["end_frame"], limit)

    def test_happy_path_anchors_and_skips_found_scenes(self):
        # Local language span 100-110s (frames); VA tag 90-100s should pair and map onto it.
        local = [{"category": "language", "start_frame": 2400, "end_frame": 2640}]
        timeline = {"work": {"runtime": 1000.0}, "work_id": 1,
                    "tags": [_tag(90, 100), _tag(700, 705)]}
        sm = self._sm()
        sm["media"]["duration_s"] = 1006.0
        seeds = vidalign.attach(sm, DRIVE_PATH, local, fetch=lambda *a, **k: (timeline, None))
        info = sm["vidangel"]
        self.assertGreaterEqual(info["n_anchors"], 1)
        # the 90-100s tag anchors onto the local 100-110s span: not seeded again
        cats = [s["label"] for s in seeds]
        self.assertEqual(cats, ["Profanity"])  # only the 700s tag survives
        self.assertIsInstance(info["zones"], list)


    def test_tv_path_routes_to_the_episode_chain(self):
        # Visionary's split: the path decides which API a file is fetched from. The show's
        # runtime is 0 (VidAngel does not fill it in); the EPISODE's runtime drives the fit.
        got = []

        def fetch_episode(*a, **k):
            got.append(a)
            return ({"work": {"runtime": 0, "id": 655396}, "work_id": 655396,
                     "episode_runtime": 2940, "match_score": 0.75,
                     "tags": [_tag(100, 105)]}, None)

        def fetch(*a, **k):
            got.append(("movie-chain", a))
            return ({"work": {"runtime": 1006.0}}, None)

        sm = self._sm()
        seeds = vidalign.attach(
            sm, "/Media/TV-Shows/Better Call Saul (2015)/Season 3/BSCS S03E07.mkv",
            [], fetch=fetch, fetch_episode=fetch_episode)
        info = sm["vidangel"]
        self.assertTrue(info["matched"])
        self.assertEqual((info["title"], info["year"]), ("Better Call Saul", 2015))
        self.assertEqual((info["show"], info["season"], info["episode"]),
                         ("Better Call Saul", 3, "S03E07"))
        self.assertEqual(len(seeds), 1)  # the episode-runtime fit still seeds the tag
        # The episode seam got the episode arguments; the movie chain never ran.
        self.assertEqual(got, [("Better Call Saul", 2015, 3, "S03E07")])

    def test_a_different_cut_rides_on_the_attached_record(self):
        """The 1000 s file fitted onto a 6480 s (108 min) work is a theatrical cut on a
        director's-cut timeline: attach() must say so, and pass1 must be able to print it."""
        timeline = {"work": {"runtime": 6480.0}, "work_id": 5, "tags": []}
        sm = self._sm()
        vidalign.attach(sm, DRIVE_PATH, [], fetch=lambda *a, **k: (timeline, None))
        w = sm["vidangel"]["runtime_warning"]
        self.assertIsNotNone(w)
        self.assertIn("shorter", w)
        self.assertIn("108 min", w)

    def test_the_fit_carries_no_runtime_at_all_falls_back_to_the_preview(self):
        timeline = {"work": {"runtime": 0}, "preview": {"runtime": 6480.0},
                    "work_id": 5, "tags": []}
        sm = self._sm()
        vidalign.attach(sm, DRIVE_PATH, [], fetch=lambda *a, **k: (timeline, None))
        self.assertIn("shorter", sm["vidangel"]["runtime_warning"] or "")

    def test_tv_season_without_episode_number_stops(self):
        # "Season 2/one.mkv": the season is known, the episode is not — the episode chain
        # cannot pick a timeline, so this degrades instead of guessing.
        def fetch_episode(*a, **k):
            raise AssertionError("must not reach the network")

        sm = self._sm()
        seeds = vidalign.attach(sm, "/Media/TV-Shows/Freaks and Geeks (1999)/Season 2/one.mkv",
                                [], fetch_episode=fetch_episode)
        self.assertEqual(seeds, [])
        info = sm["vidangel"]
        self.assertFalse(info["matched"])
        self.assertEqual(info["reason"], "season known but episode number missing")


class TotalsTests(unittest.TestCase):
    def test_attach_survives_garbage_inputs(self):
        sm = {}
        self.assertEqual(vidalign.attach(sm, DRIVE_PATH, "junk",
                                         fetch=lambda *a, **k: (None, "nope")), [])
        self.assertIn("vidangel", sm)

    def test_seed_moments_survives_garbage(self):
        self.assertEqual(vidalign.seed_moments(None, None, None, None, None), [])
        self.assertEqual(vidalign.seed_moments({}, [None], None, None, 10.0), [])


if __name__ == "__main__":
    unittest.main()