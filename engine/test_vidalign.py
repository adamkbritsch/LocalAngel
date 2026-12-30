#!/usr/bin/python3
"""Tests for engine/vidalign.py — the VidAngel join, rebuilt 2026-12-27 around the version check
(slotfit) and word-by-word assignment. No network: every fetch is a seam."""
import random
import unittest

import lexicon
import slotfit
import subtitles
import segmap
import timing
import vidalign
import vidangel

RATE = "24000/1001"
DRIVE_PATH = ("/Media/Movies/Drive (2011)/Drive (2011) {edition-Theatrical} "
              "[2160p UHD BluRay HEVC 10bit TrueHD 7.1 Atmos].mkv")
LX = lexicon.Lexicon()
LEAF_OF = {"fuck": 61, "shit": 63, "ass": 53, "hell": 62, "bitch": 55}


def _tag(start, end, mapped_to="language", leaf_id=61, tag_id=None, root=None):
    return {"tag_id": tag_id if tag_id is not None else int(start * 10 + end), "leaf_id": leaf_id,
            "leaf": "", "root": root or "", "mapped_to": mapped_to, "start": start, "end": end}


def _events(n=80, runtime=6000.0, seed=3, bases=("fuck", "shit", "ass", "hell", "bitch")):
    rnd = random.Random(seed)
    out = []
    for i in range(n):
        t = rnd.uniform(60.0, runtime - 60.0)
        b = rnd.choice(bases)
        hit = LX.index[b]
        out.append({"start": t, "end": t + 0.3, "base": b, "category": hit[0], "severity": hit[1],
                    "index": i, "text": b})
    return sorted(out, key=lambda e: e["start"])


def _word_tags(events, offset_at):
    out = []
    for i, e in enumerate(events):
        slot = int((e["start"] - offset_at(e["start"])) // 6) * 6
        out.append(_tag(slot, slot, leaf_id=LEAF_OF[e["base"]], tag_id=1000 + i))
    return out


def _sm(duration=6000.0):
    return {"media": {"rate": RATE, "duration_s": duration}}


def _join(tags, events, duration=6000.0, sm=None):
    timeline = {"tags": tags, "work": {"runtime": 6000}, "work_id": 7, "match_score": 0.9,
                "match_reason": "slug"}
    sm = sm if sm is not None else _sm(duration)
    return vidalign.open_join(sm, DRIVE_PATH, events, fetch=lambda *a, **k: (timeline, None)), sm


def _moment_for(e):
    """The card pass1 would have made for a heard word (moments.language_moments' shape)."""
    a = timing.seconds_to_frames(e["start"] - 0.08, RATE)
    b = timing.seconds_to_frames(e["end"] + 0.12, RATE)
    return {"category": "language", "label": e["category"], "start_frame": int(a),
            "end_frame": int(max(b, a + 1)), "sources": ["asr"], "text": e["text"]}


class TitleYearTests(unittest.TestCase):
    def test_real_drive_path(self):
        self.assertEqual(vidalign.title_year_from_path(DRIVE_PATH), ("Drive", 2011))

    def test_title_in_filename_only(self):
        self.assertEqual(vidalign.title_year_from_path("/media/Dark Knight (2008).mkv"),
                         ("Dark Knight", 2008))

    def test_a_name_off_the_nas_is_read_as_it_is_written(self):
        self.assertEqual(vidalign.title_year_from_path("/M/Movies/Les Mis\xc3\xa9rables (2012)/a.mkv"), ("Les Mis\u00e9rables", 2012))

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

class RuntimeWarningTests(unittest.TestCase):
    """The cut check (2026-12-26, Adam importing a "Director's Cut" of Saw): a file whose length
    differs from the VidAngel copy beyond score_work's 2% boundary is a different cut, and every
    timestamp would land on the wrong scene even when the fit is confident."""

    def test_ordinary_reencode_drift_is_silent(self):
        self.assertIsNone(vidalign.runtime_warning(1000.0, 1006.0))  # 0.6%
        self.assertIsNone(vidalign.runtime_warning(1020.0, 1000.0))  # exactly at the boundary

    def test_a_different_cut_warns_and_names_the_side(self):
        w = vidalign.runtime_warning(5860.0, 6172.0)  # local 5% shorter than VA
        self.assertNotIn("scaled", w)       # no timestamp is, since 2026-12-27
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

class ResidualFramesTests(unittest.TestCase):
    """The sample frames around each window that the local AI must look at to confirm nothing is
    still visible after the cut (2026-12-26, Saw)."""

    def test_both_edges_are_reported_inside_and_outside(self):
        sampled = [(0, "a.jpg"), (100, "b.jpg"), (200, "c.jpg"), (300, "d.jpg")]
        rows = vidalign.residual_frames(sampled, [(50, 150)])
        self.assertEqual([(r["edge"], r["side"], r["frame"]) for r in rows],
                         [("start", "outside", 0), ("start", "inside", 100),
                          ("end", "inside", 100), ("end", "outside", 200)])
        self.assertEqual(rows[0]["window"], [50, 150])
        self.assertEqual(rows[0]["path"], "a.jpg")

    def test_a_window_covering_the_only_sample_has_no_outside_rows(self):
        rows = vidalign.residual_frames([(100, "b.jpg")], [(50, 150)])
        self.assertEqual([(r["edge"], r["side"]) for r in rows],
                         [("start", "inside"), ("end", "inside")])

    def test_garbage_degrades_to_no_rows(self):
        self.assertEqual(vidalign.residual_frames(None, None), [])
        self.assertEqual(vidalign.residual_frames([(0, "a.jpg")], None), [])
        self.assertEqual(vidalign.residual_frames([("x", "y")], [(1, 2)]), [])
        self.assertEqual(vidalign.residual_frames([(100, None)], [(50, 150)]), [])

class OpenJoinTests(unittest.TestCase):
    def test_the_films_own_rating_rides_on_the_record(self):
        """What decides whether its violence keeps its sound behind a black screen
        (dialogue.mild_violence, user-dictated 2026-12-27)."""
        for work, want in (({"runtime": 6000, "rating": "R"}, "R"),
                           ({"runtime": 6000, "mpaa_rating": "PG-13"}, "PG-13"),
                           ({"runtime": 6000}, None)):
            sm = _sm()
            timeline = {"tags": [], "work": work, "work_id": 7, "match_score": 0.9,
                        "match_reason": "slug"}
            vidalign.open_join(sm, DRIVE_PATH, [], fetch=lambda *a, **k: (timeline, None))
            self.assertEqual(sm["vidangel"].get("rating"), want)

    def test_no_title_is_scan_only(self):
        sm = _sm()
        called = []
        j = vidalign.open_join(sm, "/media/movie.mkv", [], fetch=lambda *a, **k: called.append(1))
        self.assertIsNone(j)
        self.assertEqual(called, [])
        self.assertFalse(sm["vidangel"]["matched"])
        self.assertIn("no title", sm["vidangel"]["reason"])

    def test_dead_chain_and_raising_fetch_degrade_with_a_reason(self):
        sm = _sm()
        self.assertIsNone(vidalign.open_join(sm, DRIVE_PATH, [],
                                             fetch=lambda *a, **k: (None, "no work")))
        self.assertEqual(sm["vidangel"]["reason"], "no work")

        def boom(*a, **k):
            raise RuntimeError("socket")
        self.assertIsNone(vidalign.open_join(sm, DRIVE_PATH, [], fetch=boom))
        self.assertIn("socket", sm["vidangel"]["reason"])

    def test_the_same_cut_is_recorded_as_fitting(self):
        ev = _events()
        j, sm = _join(_word_tags(ev, lambda t: 9.5), ev)
        va = sm["vidangel"]
        self.assertTrue(va["matched"])
        self.assertEqual(va["verdict"], "fits")
        self.assertEqual(va["scale"], 1.0)
        self.assertAlmostEqual(va["offset"], 9.5, delta=1.0)
        self.assertEqual(va["zones"], [])
        self.assertEqual(len(va["timeline"]), len(ev))
        self.assertIsNone(vidalign.rejection(j))
        self.assertTrue(vidalign.lean(j))

    def test_a_different_cut_is_rejected_in_plain_words(self):
        """Adam, 2026-12-27: reject the file when it cannot match VidAngel's version."""
        ev = _events(n=160, seed=11)
        j, sm = _join(_word_tags(ev, lambda t: 2.0 if t < 2000 else 20.0), ev)
        self.assertEqual(sm["vidangel"]["verdict"], "different_cut")
        msg = vidalign.rejection(j)
        self.assertTrue(msg.startswith("Wrong version for the filters: "))
        self.assertIn("different cut", msg)
        self.assertIn("Drive (2011)", msg)
        self.assertFalse(vidalign.lean(j))
        # Nothing may be placed through a rejected fit.
        self.assertEqual(vidalign.visual_spans(j, 6000.0), [])
        self.assertEqual(vidalign.visual_seeds(j, RATE, 6000.0), [])
        self.assertTrue(all(r["local_start"] is None for r in sm["vidangel"]["timeline"]))

    def test_a_film_too_clean_to_check_is_unverified_not_rejected(self):
        ev = _events(n=1)
        j, sm = _join(_word_tags(ev, lambda t: 0.0) + [_tag(600, 630, "violence", 15)], ev)
        self.assertEqual(sm["vidangel"]["verdict"], "unverified")
        self.assertIsNone(vidalign.rejection(j))
        self.assertFalse(vidalign.lean(j))          # every local detector stays on
        self.assertEqual(len(sm["vidangel"]["zones"]), 1)

    def test_a_few_marks_and_the_length_together_confirm_a_file(self):
        """Two to four words by name were "too few to check" whatever they showed: 13 of the user's films."""
        ev = _events(n=3, seed=4)
        tags = _word_tags(ev, lambda t: 9.0) + [_tag(3000, 3006, "nudity", tag_id=5)]
        j, sm = _join(tags, ev, duration=6100.0)
        self.assertEqual(sm["vidangel"]["verdict"], "fits")
        self.assertTrue(vidalign.lean(j))
        self.assertIsNone(vidalign.rejection(j))
        self.assertTrue(sm["vidangel"]["offset_lo"] < 9.0 < sm["vidangel"]["offset_hi"])
        for said in ("all 3 words", "one offset", "100 min", "102 min"):
            self.assertIn(said, sm["vidangel"]["reasons"][0])
        span, = vidalign.visual_spans(j, 6000.0)
        self.assertTrue(span["lo"] <= 3000 + sm["vidangel"]["offset_lo"], span)
        self.assertTrue(span["hi"] >= 3012 + sm["vidangel"]["offset_hi"], span)

    def test_but_not_at_another_length_or_at_none(self):
        ev = _events(n=3, seed=4)
        tags = _word_tags(ev, lambda t: 9.0)
        for length in (6000 * 1.025, 6000 * 0.975, None, 0, "x"):
            j, sm = _join(tags, ev, sm=_sm(length))
            self.assertEqual(sm["vidangel"]["verdict"], "unverified", length)
            self.assertIn("too few to check", sm["vidangel"]["reasons"][0])
        j, sm = _join(tags, ev, duration=6000 * 1.1)
        self.assertIn("110 min", sm["vidangel"]["reasons"][0])

    def test_nor_without_a_transcript_or_with_words_elsewhere(self):
        ev = _events(n=3, seed=4)
        timeline = {"tags": _word_tags(ev, lambda t: 9.0), "work": {"runtime": 6000}}
        fetch = lambda *a, **k: (dict(timeline), None)
        self.assertEqual(vidalign.open_join(_sm(), DRIVE_PATH, ev, fetch=fetch, checkable=False)["fit"]["verdict"], "unverified")
        moved = ev[:2] + [dict(ev[2], start=ev[2]["start"] + 40, end=ev[2]["end"] + 40)]
        self.assertEqual(vidalign.open_join(_sm(), DRIVE_PATH, moved, fetch=fetch)["fit"]["verdict"], "unverified")

    def test_five_of_five_that_luck_could_explain_need_the_length_too(self):
        """Otherwise four would do where five do not."""
        ev = _events(n=200, seed=8, bases=("fuck", "shit"))
        tags = [t for i, t in enumerate(_word_tags(ev, lambda t: 4.0)) if i % 40 == 0]
        self.assertEqual(slotfit.fit(tags, ev)["verdict"], "unverified")
        j, sm = _join(tags, ev)
        self.assertEqual((sm["vidangel"]["verdict"], sm["vidangel"]["n_anchors"]), ("fits", 5))
        j, sm = _join(tags, ev, duration=6000 * 1.1)
        self.assertEqual(sm["vidangel"]["verdict"], "unverified")

    def test_a_file_with_no_transcript_cannot_be_called_the_wrong_version(self):
        """A failed transcription leaves almost nothing to line up (a few subtitle words at
        most); that is not evidence of a wrong cut."""
        ev = _events(n=120, seed=21)
        other = _events(n=120, seed=22)                 # another film's words entirely
        timeline = {"tags": _word_tags(other, lambda t: 0.0), "work": {"runtime": 6000}}
        fetch = lambda *a, **k: (dict(timeline), None)
        sm = _sm()
        j = vidalign.open_join(sm, DRIVE_PATH, ev, fetch=fetch)
        self.assertIsNotNone(vidalign.rejection(j))                 # a transcript that fits nothing
        j = vidalign.open_join(sm, DRIVE_PATH, ev, fetch=fetch, checkable=False)
        self.assertIsNone(vidalign.rejection(j))                    # ... unless there was none
        self.assertEqual(sm["vidangel"]["verdict"], "unverified")
        self.assertFalse(vidalign.lean(j))
        self.assertEqual(vidalign.open_join(sm, DRIVE_PATH, [], fetch=fetch)["fit"]["verdict"],
                         "unverified")                              # nothing heard at all

    def test_a_file_with_two_episodes_is_refused_unless_vidangels_own_is_a_double(self):
        two = "/Media/TV-Shows/Mad Men (2007)/Season 05/Mad Men (2007) - S05E01-E02 - A Little Kiss.mkv"
        one = "/Media/TV-Shows/Mad Men (2007)/Season 05/Mad Men (2007) - S05E03 - Tea Leaves.mkv"

        def ask(path, **facts):
            return vidalign.fetch_timeline(path, None, fetch_episode=lambda *a, **k: (dict({"tags": []}, **facts), None))
        for facts in ({"episode_runtime": 2940, "usual_runtime": 2880}, {"episode_runtime": 5460}, {}):
            got, info = ask(two, **facts)
            self.assertIsNone(got)
            self.assertEqual(info["refused"], vidalign.SEVERAL_EPISODES)
            self.assertFalse(vidangel.unreachable(info["reason"]))
        self.assertIsNotNone(ask(two, episode_runtime=5460, usual_runtime=2760)[0])
        self.assertIsNotNone(ask(one, episode_runtime=2880, usual_runtime=2880)[0])
        self.assertNotIn("refused", vidalign.fetch_timeline(two, None, fetch_episode=lambda *a, **k: (None, "no show"))[1])

    def test_tv_paths_route_to_the_episode_chain(self):
        seen = {}

        def ep(title, year, season, episode, **kw):
            seen.update(title=title, season=season, episode=episode, said=kw.get("said"))
            return {"tags": [], "episode_runtime": 2900}, None

        sm = _sm(2900.0)
        vidalign.open_join(sm, "/Media/TV-Shows/Mad Men (2007)/Season 01/"
                               "Mad Men (2007) - S01E01 - Smoke Gets in Your Eyes.mkv", [],
                           fetch=lambda *a, **k: self.fail("movie chain used"), fetch_episode=ep)
        self.assertEqual((seen["title"], seen["season"], seen["episode"], seen["said"]), ("Mad Men", 1, "S01E01", "Smoke Gets in Your Eyes"))
        self.assertTrue(sm["vidangel"]["matched"])

    def test_garbage_is_total(self):
        self.assertIsNone(vidalign.open_join(None, None, None, fetch=lambda *a, **k: (None, None)))
        j = vidalign.open_join({}, DRIVE_PATH, "junk",
                               fetch=lambda *a, **k: ({"tags": ["x", None, {"start": "q"}]}, None))
        self.assertEqual(j["fit"]["verdict"], "unverified")
        self.assertEqual(vidalign.visual_spans(j, "abc"), [])
        self.assertEqual(vidalign.timeline_rows(None, None), [])


    def test_the_words_on_no_list_take_part_in_the_check(self):
        words = [{"text": w, "start_cs": 20000 * i + 100, "end_cs": 20000 * i + 130}
                 for i, w in enumerate(["stupid", "geez", "butt"] * 8)]
        tags = [dict(_tag(200 * i, 200 * i, leaf_id=999, tag_id=i), description=w["text"]) for i, w in enumerate(words)]
        timeline = {"tags": tags, "work": {"runtime": 6000}, "work_id": 7}
        join = vidalign.open_join(_sm(), DRIVE_PATH, [], fetch=lambda *a, **k: (timeline, None), words=words)
        self.assertEqual(join["fit"]["verdict"], "fits")
        self.assertEqual(join["events"], [])            # the listed ones alone: nothing is pinned to another


class VisualTests(unittest.TestCase):
    def setUp(self):
        self.ev = _events()
        self.words = _word_tags(self.ev, lambda t: 10.0)

    def test_a_scene_covers_every_slot_its_timestamps_can_mean(self):
        """A tag 600-612 starts somewhere in [600, 606) and ends somewhere in [612, 618): on a
        file 10 s late that is 610..628, plus slack. The first join cut 609.5..622.5 and missed
        up to five and a half seconds of the scene.

        And the offset is itself only known to a span (live-caught 2026-12-27 on Drive: two
        machines placed every black screen 27 frames apart): the scene starts at the earliest
        offset the fit allows and ends at the latest."""
        j, _sm_ = _join(self.words + [_tag(600, 612, "nudity", 42, root="Nudity & Immodesty")],
                        self.ev)
        (sp,) = vidalign.visual_spans(j, 6000.0)
        f = j["fit"]
        self.assertLess(f["offset_lo"], f["offset"])
        self.assertLess(f["offset"], f["offset_hi"])
        self.assertAlmostEqual(sp["lo"], 600 + f["offset_lo"] - vidalign.PAD_S, places=3)
        self.assertAlmostEqual(sp["hi"], 618 + f["offset_hi"] + vidalign.PAD_S, places=3)
        # the true offset's own window is inside it
        self.assertLessEqual(sp["lo"], 610.0)
        self.assertGreaterEqual(sp["hi"], 628.0)
        # and the record carries the span for whoever reads the map
        self.assertEqual((_sm_["vidangel"]["offset_lo"], _sm_["vidangel"]["offset_hi"]),
                         (f["offset_lo"], f["offset_hi"]))
        (seed,) = vidalign.visual_seeds(j, RATE, 6000.0)
        self.assertEqual((seed["category"], seed["suggested_decision"]), ("nudity", "cut"))
        self.assertEqual(seed["label"], "Nudity & Immodesty")
        self.assertEqual(seed["sources"], ["vidangel"])
        self.assertTrue(seed["vidangel"]["confirmed"])
        self.assertNotIn("id", seed)

    def test_scenes_merge_within_a_category_and_never_across(self):
        """The first join kept ONE list of seeded spans for every category, so a nudity tag that
        overlapped a violence tag was silently never seeded."""
        j, _s = _join(self.words + [_tag(600, 612, "nudity", 46), _tag(612, 624, "nudity", 46),
                                    _tag(606, 606, "violence", 15)], self.ev)
        spans = vidalign.visual_spans(j, 6000.0)
        self.assertEqual(sorted(s["category"] for s in spans), ["nudity", "violence"])
        nud = [s for s in spans if s["category"] == "nudity"][0]
        self.assertEqual(len(nud["tags"]), 2)

    def test_two_vidangel_headings_stay_two_scenes_even_where_they_overlap(self):
        """Each heading is its own choice in the plan made before the scan."""
        j, _s = _join(self.words + [_tag(600, 612, "nudity", 46, root="Sex"),
                                    _tag(606, 618, "nudity", 47, root="Nudity & Immodesty")],
                      self.ev)
        seeds = vidalign.visual_seeds(j, RATE, 6000.0)
        self.assertEqual(sorted(s["label"] for s in seeds), ["Nudity & Immodesty", "Sex"])

    def test_a_word_tag_never_blacks_the_picture_even_where_vidangel_takes_it(self):
        """Decided 2026-12-28. VidAngel types some tags under its WORD headings "audiovisual" (13 on
        Pulp Fiction, 1 on Drive at 31:18: a line it removes with its shot). For a day such a
        tag was a black screen with the sound off for its whole stretch, fourteen seconds of
        a garage conversation for one word that already had its own mute. It is a word: it is
        muted where it is said, and the picture stays."""
        seen = dict(_tag(600, 606, "language", 61, tag_id=9001, root="Profanity"),
                    type="audiovisual")
        j, _s = _join(self.words + [seen], self.ev)
        self.assertIsNone(vidalign.scene_category(seen))
        self.assertEqual(vidalign.visual_spans(j, 6000.0), [])
        self.assertEqual(vidalign.visual_seeds(j, RATE, 6000.0), [])
        self.assertEqual(vidalign.sound_seeds(j, RATE, 6000.0), [])
        # It is one of the film's word tags like any other ...
        rows, unheard = vidalign.unheard_rows(j, LX, "PG")
        self.assertIn(9001, [r["tag_id"] for r in rows])
        # ... so a word nobody was heard saying is listened for again, as any marked word is.
        # (It used to be left out: "the black screen already covers it".)
        self.assertIn(9001, [rows[i]["tag_id"] for i in unheard])

    def test_no_category_a_word_heading_can_reach_blacks_the_screen(self):
        self.assertEqual(vidalign.PICTURE_CATS, vidalign.VISUAL_CATS)
        self.assertNotIn(segmap.ONSCREEN, vidalign.SUGGESTED)
        for kind in ("audio", "audiovisual", None):
            t = dict(_tag(600, 606, "language", 61, tag_id=9001, root="Profanity"))
            if kind:
                t["type"] = kind
            self.assertIsNone(vidalign.scene_category(t), kind)
        # A scene heading is untouched by the rule.
        self.assertEqual(vidalign.scene_category(
            dict(_tag(600, 606, "nudity", 46, root="Sex"), type="audiovisual")), "nudity")

    def test_a_scene_tag_that_is_sound_only_mutes_and_leaves_the_picture(self):
        """Three of Pulp Fiction's tags under Sex are typed "audio": VidAngel mutes there and
        shows the picture. They were black screens, and where somebody spoke during one the
        black screen KEPT its sound, which is the one thing the tag asks to lose."""
        heard = dict(_tag(600, 600, "nudity", 46, tag_id=9002, root="Sex"), type="audio")
        shown = dict(_tag(900, 912, "nudity", 46, tag_id=9003, root="Sex"), type="audiovisual")
        j, _s = _join(self.words + [heard, shown], self.ev)
        self.assertEqual([s["tags"][0]["tag_id"] for s in vidalign.visual_spans(j, 6000.0)], [9003])
        self.assertEqual([s["vidangel"]["tags"] for s in vidalign.visual_seeds(j, RATE, 6000.0)],
                         [[9003]])
        (m,) = vidalign.sound_seeds(j, RATE, 6000.0)
        f = j["fit"]
        self.assertEqual((m["category"], m["label"], m["suggested_decision"]),
                         ("language", "Sex", "mute"))
        self.assertEqual(m["vidangel"]["tags"], [9002])
        self.assertTrue(m["vidangel"]["sound_only"])
        self.assertEqual(m["start_frame"], int(timing.seconds_to_frames(
            600 + f["offset_lo"] - vidalign.PAD_S, RATE)))
        self.assertEqual(m["end_frame"], int(timing.seconds_to_frames(
            606 + f["offset_hi"] + vidalign.PAD_S, RATE)))
        self.assertNotIn("id", m)

    def test_what_is_only_heard_under_no_heading_is_muted_by_its_name(self):
        tags = vidangel.extract_tags({"categories": [], "tags": [
            {"id": i, "category_id": leaf, "type": "audio", "start_approx": 1000, "end_approx": 1000}
            for i, leaf in ((1, 13), (2, 26))]})
        join = {"tags": tags, "fit": {"verdict": "confident", "scale": 1.0, "offset": 0.0, "confidence": 0.9}}
        self.assertEqual(vidalign.visual_seeds(join, "24/1", 6000.0), [])
        got = vidalign.sound_seeds(join, "24/1", 6000.0)
        self.assertEqual(sorted((m["label"], m["category"], m["vidangel"]["sound_only"], m["vidangel"]["tags"]) for m in got),
                         [(vidangel.HEARD_TALK, "language", True, [2]), (vidangel.HEARD_VIOLENCE, "language", True, [1])])

    def test_sound_only_stretches_merge_under_one_heading_and_never_across(self):
        tags = [dict(_tag(600, 600, "nudity", 46, tag_id=1, root="Sex"), type="audio"),
                dict(_tag(606, 606, "nudity", 46, tag_id=2, root="Sex"), type="audio"),
                dict(_tag(606, 606, "violence", 15, tag_id=3, root="Gore"), type="audio")]
        j, _s = _join(self.words + tags, self.ev)
        got = vidalign.sound_seeds(j, RATE, 6000.0)
        self.assertEqual(sorted((m["label"], m["vidangel"]["tags"]) for m in got),
                         [("Gore", [3]), ("Sex", [1, 2])])
        self.assertEqual(vidalign.sound_seeds(None, RATE, 6000.0), [])
        self.assertEqual(vidalign.sound_seeds(j, "abc", 6000.0), [])

    def test_an_unverified_film_places_scenes_wide_and_says_so(self):
        ev = _events(n=1)
        j, _s = _join(_word_tags(ev, lambda t: 0.0) + [_tag(600, 612, "violence", 15)], ev)
        (sp,) = vidalign.visual_spans(j, 6000.0)
        self.assertLessEqual(sp["lo"], 600 - vidalign.UNVERIFIED_PAD_S + 0.01)
        self.assertGreaterEqual(sp["hi"], 618 + vidalign.UNVERIFIED_PAD_S - 0.01)
        (seed,) = vidalign.visual_seeds(j, RATE, 6000.0)
        self.assertFalse(seed["vidangel"]["confirmed"])
        self.assertIn("NOT confirmed", seed["note"])

    def test_a_scene_past_the_end_is_clamped_or_dropped(self):
        j, _s = _join(self.words + [_tag(5980, 5990, "violence", 15),
                                    _tag(7000, 7010, "violence", 15)], self.ev)
        spans = vidalign.visual_spans(j, 6000.0)
        self.assertEqual(len(spans), 1)
        self.assertEqual(spans[0]["hi"], 6000.0)

    def test_frame_windows_snap_outward_to_the_stride_and_merge(self):
        wins = vidalign.frame_windows([(10.0, 20.0), (20.2, 30.0), (100.0, 101.0)], RATE,
                                      total_frames=3000, margin_s=0.5, snap=12)
        self.assertEqual(len(wins), 2)
        for lo, hi in wins:
            self.assertEqual(lo % 12, 0)
        self.assertLessEqual(wins[0][0], timing.seconds_to_frames(9.5, RATE))
        self.assertGreaterEqual(wins[0][1], timing.seconds_to_frames(30.5, RATE))
        self.assertLessEqual(wins[-1][1], 2999)
        self.assertEqual(vidalign.frame_windows([(1, 2)], "abc"), [])
        self.assertEqual(vidalign.frame_windows(None, RATE), [])


class GestureTests(unittest.TestCase):
    """A tag under Sex whose leaf is a gesture (vidangel.gesture) is its own black screen, named
    for what it is. Live-caught 2026-12-27 on Drive: eight seconds of two men talking in a
    restaurant were captioned "A sex scene" and muted, for one raised middle finger."""

    def setUp(self):
        self.ev = _events()
        self.words = _word_tags(self.ev, lambda t: 10.0)

    def _gesture(self, start=1266, tag_id=2506356):
        return dict(_tag(start, start, "nudity", 25, tag_id=tag_id, root="Sex"),
                    type="audiovisual")

    def test_it_is_a_black_screen_named_a_gesture_not_a_sex_scene(self):
        j, _s = _join(self.words + [self._gesture()], self.ev)
        (seed,) = vidalign.visual_seeds(j, RATE, 6000.0)
        self.assertEqual((seed["category"], seed["label"]), ("nudity", vidangel.GESTURE_LABEL))
        self.assertEqual(seed["vidangel"]["tags"], [2506356])
        # where VidAngel filed it stays on the record
        self.assertEqual(seed["vidangel"]["heading"], "Sex")
        self.assertIn("Sex", seed["note"])

    def test_a_scene_under_the_same_heading_keeps_the_heading_as_its_label(self):
        j, _s = _join(self.words + [dict(_tag(900, 912, "nudity", 37, tag_id=7, root="Sex"),
                                         type="audiovisual")], self.ev)
        (seed,) = vidalign.visual_seeds(j, RATE, 6000.0)
        self.assertEqual(seed["label"], "Sex")
        self.assertEqual(seed["vidangel"]["heading"], "Sex")

    def test_a_gesture_is_never_merged_into_the_sex_scene_it_touches(self):
        """Merged, the scene's rule (always muted) and its caption would take the gesture's
        seconds, and the gesture's switch on the film's page would switch nothing."""
        scene = dict(_tag(1260, 1272, "nudity", 37, tag_id=8, root="Sex"), type="audiovisual")
        j, _s = _join(self.words + [scene, self._gesture()], self.ev)
        seeds = vidalign.visual_seeds(j, RATE, 6000.0)
        self.assertEqual(sorted((s["label"], s["vidangel"]["tags"]) for s in seeds),
                         [(vidangel.GESTURE_LABEL, [2506356]), ("Sex", [8])])

    def test_two_gestures_that_touch_are_one_black_screen(self):
        j, _s = _join(self.words + [self._gesture(1266, 1), self._gesture(1272, 2)], self.ev)
        (seed,) = vidalign.visual_seeds(j, RATE, 6000.0)
        self.assertEqual((seed["label"], seed["vidangel"]["tags"]),
                         (vidangel.GESTURE_LABEL, [1, 2]))

    def _content(self, start, end, tag_id):
        return dict(_tag(start, end, "nudity", 36, tag_id=tag_id, root="Sex"), type="audiovisual")

    def test_sexual_content_that_is_not_a_scene_is_named_for_what_it_is(self):
        """MEASURED 2026-12-28 on Pulp Fiction: leaf 36 marks two men talking in a bar, and
        the black screen read "A sex scene" with the talk muted, as Drive's restaurant had."""
        j, _s = _join(self.words + [self._content(1470, 1482, 5)], self.ev)
        (seed,) = vidalign.visual_seeds(j, RATE, 6000.0)
        self.assertEqual((seed["category"], seed["label"]), ("nudity", vidangel.CONTENT_LABEL))
        self.assertEqual(seed["vidangel"]["heading"], "Sex")
        self.assertIn("Sex, sexual content", seed["note"])

    def test_it_is_never_merged_into_a_sex_scene_or_a_gesture_it_touches(self):
        """Three things under one heading, three black screens: a scene's mute must not take
        the seconds either side of it (in Pulp Fiction leaf 36 runs 96 s up to and over the
        scene that leaf 40 marks)."""
        scene = dict(_tag(1476, 1488, "nudity", 40, tag_id=8, root="Sex"), type="audiovisual")
        j, _s = _join(self.words + [scene, self._content(1470, 1482, 5), self._content(1488, 1494, 6),
                                    self._gesture(1482, 9)], self.ev)
        seeds = vidalign.visual_seeds(j, RATE, 6000.0)
        self.assertEqual(sorted((s["label"], s["vidangel"]["tags"]) for s in seeds),
                         [(vidangel.GESTURE_LABEL, [9]), ("Sex", [8]),
                          (vidangel.CONTENT_LABEL, [5, 6])])


class ImmodestyTests(unittest.TestCase):
    """VidAngel's immodesty leaf (vidangel.IMMODESTY_LEAVES) is a black screen of its own,
    called what it is, never part of a nudity scene it touches."""

    def setUp(self):
        self.ev = _events()
        self.words = _word_tags(self.ev, lambda t: 10.0)

    def _n(self, start, end, leaf, tag_id):
        return dict(_tag(start, end, "nudity", leaf, tag_id=tag_id, root="Nudity & Immodesty"),
                    type="audiovisual")

    def test_it_is_named_immodesty_not_nudity(self):
        j, _s = _join(self.words + [self._n(4992, 5004, 46, 4)], self.ev)
        (seed,) = vidalign.visual_seeds(j, RATE, 6000.0)
        self.assertEqual((seed["category"], seed["label"]), ("nudity", vidangel.IMMODESTY_LABEL))
        self.assertEqual(seed["vidangel"]["heading"], "Nudity & Immodesty")
        self.assertIn("Nudity & Immodesty, immodesty", seed["note"])

    def test_it_is_never_merged_into_the_nudity_it_touches(self):
        """Pulp Fiction, 1:22:43 to 1:24:21: leaves 42, 46, 47, 46 one after another. Merged,
        leaving immodesty in at PG-13 would leave nothing in."""
        j, _s = _join(self.words + [self._n(4962, 4968, 42, 1), self._n(4968, 4980, 46, 2),
                                    self._n(4980, 4986, 47, 3)], self.ev)
        seeds = vidalign.visual_seeds(j, RATE, 6000.0)
        self.assertEqual(sorted((s["label"], s["vidangel"]["tags"]) for s in seeds),
                         [(vidangel.IMMODESTY_LABEL, [2]), ("Nudity & Immodesty", [1]),
                          ("Nudity & Immodesty", [3])])


class UnnamedTests(unittest.TestCase):
    """A scene VidAngel marks under a category its free list never names (vidangel.
    UNNAMED_LEAVES) is a black screen of its own, called no more than that."""

    def setUp(self):
        self.ev = _events()
        self.words = _word_tags(self.ev, lambda t: 10.0)

    def _unnamed(self, start, end, leaf, tag_id):
        return dict(_tag(start, end, "violence", leaf, tag_id=tag_id, root=""), type="audiovisual")

    def test_it_is_a_black_screen_named_for_what_is_known(self):
        j, _s = _join(self.words + [self._unnamed(5262, 5268, 13, 4)], self.ev)
        (seed,) = vidalign.visual_seeds(j, RATE, 6000.0)
        self.assertEqual((seed["category"], seed["label"]), ("violence", vidangel.UNNAMED_LABEL))
        self.assertEqual(seed["vidangel"]["tags"], [4])
        self.assertNotIn("violence", seed["note"].lower())

    def test_it_is_never_merged_into_the_violence_it_touches(self):
        """Its switch on the film's page must switch something, and a scene's own caption
        must not take its seconds (Drive: 30 s of it sit between two Graphic Violence
        scenes at 1:32:34)."""
        scene = dict(_tag(5532, 5544, "violence", 15, tag_id=8, root="Graphic Violence"),
                     type="audiovisual")
        j, _s = _join(self.words + [scene, self._unnamed(5544, 5568, 13, 4),
                                    self._unnamed(5568, 5574, 17, 5)], self.ev)
        seeds = vidalign.visual_seeds(j, RATE, 6000.0)
        self.assertEqual(sorted((s["label"], s["vidangel"]["tags"]) for s in seeds),
                         [("Graphic Violence", [8]), (vidangel.UNNAMED_LABEL, [4, 5])])


class AbsorbTests(unittest.TestCase):
    def _seed(self, a, b, cat="nudity"):
        return {"category": cat, "start_frame": a, "end_frame": b, "sources": ["vidangel"],
                "coarse_boxes": [], "severity": 1}

    def _det(self, a, b, cat="nudity"):
        return {"category": cat, "start_frame": a, "end_frame": b, "sources": ["detector"],
                "coarse_boxes": [[0.1, 0.1, 0.2, 0.2]], "frames": [a, b - 12], "severity": 3,
                "observations": [[a, 0.1, 0.1, 0.2, 0.2]]}

    def test_a_detection_inside_a_scene_becomes_its_boxes(self):
        """The first join DROPPED these: 41 nudity moments on Pulp Fiction, none kept, every
        VidAngel nudity card boxless."""
        seed = self._seed(1000, 2000)
        kept = vidalign.absorb_detections([seed], [self._det(1200, 1300), self._det(1500, 1560)])
        self.assertEqual(kept, [])
        self.assertEqual(len(seed["coarse_boxes"]), 2)
        self.assertEqual(seed["frames"], [1200, 1288, 1500, 1548])
        self.assertEqual(seed["sources"], ["vidangel", "detector"])
        self.assertEqual(seed["severity"], 3)
        self.assertEqual(len(seed["observations"]), 2)

    def test_a_detection_reaching_outside_stays_a_card_and_still_lends_its_boxes(self):
        seed = self._seed(1000, 2000)
        out = self._det(1900, 2400)
        kept = vidalign.absorb_detections([seed], [out])
        self.assertEqual(kept, [out])
        self.assertEqual(len(seed["coarse_boxes"]), 1)

    def test_an_edge_detection_is_marked_so_a_plan_can_tell_it_from_an_unchosen_one(self):
        seed = self._seed(1000, 2000)
        out, far = self._det(1900, 2400), self._det(5000, 5100)
        vidalign.absorb_detections([seed], [out, far])
        self.assertTrue(out["vidangel"]["edge"])
        self.assertNotIn("vidangel", far)

    def test_other_categories_and_far_detections_are_untouched(self):
        seed = self._seed(1000, 2000)
        far, viol = self._det(5000, 5100), self._det(1200, 1300, cat="violence")
        self.assertEqual(vidalign.absorb_detections([seed], [far, viol]), [far, viol])
        self.assertEqual(seed["coarse_boxes"], [])
        vseed = self._seed(1000, 2000, cat="violence")
        d = self._det(1200, 1300)
        self.assertEqual(vidalign.absorb_detections([vseed], [d]), [d])

    def test_garbage_is_total(self):
        self.assertEqual(vidalign.absorb_detections(None, None), [])
        self.assertEqual(vidalign.absorb_detections([None], ["x", {}]), ["x", {}])


class LanguageJoinTests(unittest.TestCase):
    def setUp(self):
        self.ev = _events(n=90, seed=5)
        self.tags = _word_tags(self.ev, lambda t: 9.5)

    def _cards(self, tier="PG"):
        """What the scan itself cards at a tier: every heard word the tier mutes."""
        floors = lexicon.TIERS[tier]
        return [_moment_for(e) for e in self.ev if e["severity"] >= floors[e["category"]]]

    def test_heard_words_are_confirmed_and_nothing_new_is_carded(self):
        j, _s = _join(self.tags, self.ev)
        cards = self._cards()
        new, st = vidalign.join_language(j, cards, RATE, LX, "PG")
        self.assertEqual(new, [])
        self.assertEqual(st["tags"], len(self.tags))
        self.assertGreaterEqual(st["pinned"], 0.95 * len(self.tags))
        confirmed = [c for c in cards if c.get("vidangel")]
        self.assertGreaterEqual(len(confirmed), 0.95 * len(cards))
        self.assertIn("vidangel", confirmed[0]["sources"])
        self.assertTrue(confirmed[0]["vidangel"]["confirmed"])

    def test_a_card_of_the_subtitles_table_answers_no_entry(self):
        """It lies right behind a listed word, and the entry means that one."""
        j, _s = _join(self.tags, self.ev)
        cards = self._cards()
        extra = [dict(c, text="naked", unsaid=True, start_frame=c["start_frame"] + 1, end_frame=c["end_frame"] + 5) for c in cards]
        vidalign.join_language(j, cards + extra, RATE, LX, "PG")
        self.assertEqual([c for c in extra if c.get("vidangel")], [])
        self.assertGreaterEqual(len([c for c in cards if c.get("vidangel")]), 0.95 * len(cards))

    def test_a_word_the_tier_keeps_makes_no_card(self):
        """ "hell" is severity 1 and PG mutes profanity from 2: VidAngel tagging it changes
        nothing. The first join opened a mute card for every one of them."""
        j, _s = _join(self.tags, self.ev)
        new, st = vidalign.join_language(j, self._cards(), RATE, LX, "PG")
        hells = sum(1 for e in self.ev if e["base"] == "hell")
        self.assertGreater(hells, 0)
        self.assertGreaterEqual(st["kept_by_tier"], hells - 1)
        self.assertEqual(st["cards_added"], 0)

    def test_an_unheard_word_becomes_one_slot_card(self):
        missing = [e for e in self.ev if e["base"] == "fuck"][:2]
        heard = [e for e in self.ev if e not in missing]
        j, _s = _join(self.tags, heard)
        cards = [_moment_for(e) for e in heard if e["base"] != "hell"]
        new, st = vidalign.join_language(j, cards, RATE, LX, "PG")
        self.assertEqual(len(new), 2)
        c = new[0]
        self.assertEqual((c["category"], c["suggested_decision"]), ("language", "mute"))
        self.assertEqual(c["sources"], ["vidangel"])
        self.assertEqual(c["text"], "fuck")
        self.assertTrue(c["vidangel"]["slot"])
        self.assertFalse(c["vidangel"]["confirmed"])
        secs = (c["end_frame"] - c["start_frame"]) / 23.976
        self.assertTrue(6.5 < secs < 7.6, secs)                 # the slot plus slack, no more
        lo = timing.frames_to_seconds(c["start_frame"], RATE)
        hi = timing.frames_to_seconds(c["end_frame"], RATE)
        self.assertTrue(any(lo <= m["start"] <= hi for m in missing))
        self.assertNotIn("second listen", c["note"])

    def test_an_unheard_word_the_tier_keeps_makes_no_card(self):
        missing = [e for e in self.ev if e["base"] == "hell"][:1]
        heard = [e for e in self.ev if e not in missing]
        j, _s = _join(self.tags, heard)
        new, _st = vidalign.join_language(j, [], RATE, LX, "PG")
        self.assertEqual(new, [])

    def test_a_second_listen_pins_the_word_instead_of_the_slot(self):
        missing = [e for e in self.ev if e["base"] == "shit"][:1]
        heard = [e for e in self.ev if e not in missing]
        j, _s = _join(self.tags, heard)
        rows, unheard = vidalign.unheard_rows(j, LX, "PG")
        self.assertEqual(len(unheard), 1)
        calls = []

        def hear(lo_cs, hi_cs, n):
            calls.append((lo_cs, hi_cs))
            t = missing[0]["start"] * 100
            return [{"text": "well", "start_cs": lo_cs, "end_cs": lo_cs + 20, "prob": 0.9},
                    {"text": "Shit!", "start_cs": t, "end_cs": t + 30, "prob": 0.8}]

        got = vidalign.rehear(rows, unheard, LX, hear, known=heard)
        self.assertEqual(len(calls), 1)
        self.assertEqual(list(got), unheard)
        new, st = vidalign.join_language(j, [], RATE, LX, "PG", rows, unheard, got)
        self.assertEqual(st["reheard"], 1)
        (c,) = new
        self.assertTrue(c["vidangel"]["reheard"])
        self.assertEqual(c["sources"], ["asr", "vidangel"])
        self.assertLess(c["end_frame"] - c["start_frame"], 24)   # a word, not a slot

    def test_the_second_listen_has_the_line_around_the_word(self):
        """Heard as the six seconds alone, a stretch began and ended inside a line and whisper had
        nothing to go by (Pulp Fiction, 2026-12-28: 52 marked words muted as whole stretches)."""
        missing = [e for e in self.ev if e["base"] == "shit"][:1]
        heard = [e for e in self.ev if e not in missing]
        j, _s = _join(self.tags, heard)
        rows, unheard = vidalign.unheard_rows(j, LX, "PG")
        lo, hi = rows[unheard[0]]["window"]
        asked = []

        def hear(lo_cs, hi_cs, n):
            asked.append((lo_cs, hi_cs))
            return []
        vidalign.rehear(rows, unheard, LX, hear, known=heard)
        self.assertEqual(asked, [(max(0.0, lo * 100 - vidalign.REHEAR_CONTEXT_CS),
                                  hi * 100 + vidalign.REHEAR_CONTEXT_CS)])

    def test_only_a_word_that_starts_in_the_slot_answers_for_it(self):
        """The context is there to be understood, not to be searched: a word of the kind before or
        after the slot is another tag's, or nobody's."""
        missing = [e for e in self.ev if e["base"] == "shit"][:1]
        heard = [e for e in self.ev if e not in missing]
        j, _s = _join(self.tags, heard)
        rows, unheard = vidalign.unheard_rows(j, LX, "PG")
        lo, hi = (x * 100 for x in rows[unheard[0]]["window"])

        def at(start):
            return vidalign.rehear(rows, unheard, LX, lambda *_a: [
                {"text": "shit", "start_cs": start, "end_cs": start + 30, "prob": 0.9}])
        self.assertEqual(at(lo - 20), {})
        self.assertEqual(at(hi + 20), {})
        self.assertEqual(list(at(hi - 20)), unheard)        # it may end after the slot
        self.assertEqual(list(at(lo + 0.5)), unheard)

    def test_a_second_listen_ignores_the_wrong_word_and_a_known_word(self):
        missing = [e for e in self.ev if e["base"] == "shit"][:1]
        heard = [e for e in self.ev if e not in missing]
        j, _s = _join(self.tags, heard)
        rows, unheard = vidalign.unheard_rows(j, LX, "PG")
        lo, hi = rows[unheard[0]]["window"]
        near = [e for e in heard if lo <= e["start"] <= hi]

        def hear(lo_cs, hi_cs, n):
            out = [{"text": "bitch", "start_cs": lo * 100 + 100, "end_cs": lo * 100 + 130},  # wrong word
                   {"text": "shit", "start_cs": lo * 100 + 200, "end_cs": lo * 100 + 900}]   # no timing
            out += [{"text": e["text"], "start_cs": e["start"] * 100, "end_cs": e["end"] * 100}
                    for e in near]
            return out

        self.assertEqual(vidalign.rehear(rows, unheard, LX, hear, known=heard), {})
        self.assertEqual(vidalign.rehear(rows, unheard, LX, lambda *a: None), {})
        boom = lambda *a: (_ for _ in ()).throw(OSError("whisper"))
        self.assertEqual(vidalign.rehear(rows, unheard, LX, boom), {})

    # ---- tags that name a family and no word (Pulp Fiction, 2026-12-28) ----------------------------

    SLUR, SEXUAL = "Racial & Bigoted Slurs", "Sexual Reference"

    def _slot(self, said, *roots, leaf=101, long=0):
        """(rows, unheard, words, the slot's start) of the film with one more slot in it, where
        `said` is spoken ("a word", seconds into the slot) and one unnamed tag per root sits."""
        at = 3000.0
        while any(at - 20 < e["start"] < at + 36 for e in self.ev):
            at += 6
        off = 9.4                       # the film's clock against VidAngel's, as setUp has it
        words = [{"text": t, "start_cs": (at + off + s) * 100, "end_cs": (at + off + s) * 100 + 30,
                  "mark_cs": (at + off + s) * 100 + 25, "prob": 0.9} for t, s in said]
        tags = self.tags + [_tag(at, at + long, leaf_id=leaf, tag_id=9000 + i, root=r)
                            for i, r in enumerate(roots)]
        heard = sorted(self.ev + vidalign.slotfit.word_events(words, LX), key=lambda e: e["start"])
        j, _s = _join(tags, heard)
        rows, unheard = vidalign.unheard_rows(j, LX, "PG")
        return j, rows, unheard, words

    def _marked(self, said, *roots, **kw):
        j, rows, unheard, words = self._slot(said, *roots, **kw)
        found = vidalign.named(rows, unheard, words)
        new, st = vidalign.join_language(j, [], RATE, LX, "PG", rows, unheard, found)
        return new, st

    def test_a_listed_word_does_not_answer_for_a_tag_of_another_family(self):
        """1:07:30: VidAngel marks a slur, and "damned" stood in the same slot. 1:20:28: it marks a
        sexual reference, and "retard" was taken for it, so the phrase stayed audible."""
        for said, root in (("damned", self.SLUR), ("retard", self.SEXUAL)):
            _j, rows, unheard, _w = self._slot([(said, 2.0)], root)
            self.assertEqual([rows[i]["tag_id"] for i in unheard], [9000], said)
        _j, rows, unheard, _w = self._slot([("retard", 2.0)], self.SLUR)
        self.assertEqual(unheard, [])

    def test_a_word_that_is_a_slur_only_where_vidangel_marks_one(self):
        """"He'd be damned if any slopes" — and a ski slope is a ski slope."""
        new, st = self._marked([("damned", 1.0), ("slope's", 2.5)], self.SLUR)
        (c,) = new
        self.assertEqual((c["text"], st["unheard"], st["reheard"]), ("slope's", 0, 1))
        self.assertEqual(c["vidangel"]["tags"], [9000])
        self.assertFalse(c["vidangel"].get("slot"))
        self.assertLess(c["end_frame"] - c["start_frame"], 30)
        self.assertIsNone(LX.match("slope"))
        for root in (self.SEXUAL, "Profanity", ""):         # not that kind of tag: the whole slot
            (c,) = self._marked([("slopes", 2.5)], root)[0]
            self.assertTrue(c["vidangel"].get("slot"), root)

    def test_every_marked_word_must_be_found_or_the_whole_slot_stays(self):
        """Two tags on that line: "slopes", and the words after it, which no list has."""
        new, st = self._marked([("slopes", 2.5)], self.SLUR, self.SLUR)
        self.assertEqual(st["unheard"], 1)
        slot = [c for c in new if c["vidangel"].get("slot")]
        self.assertEqual(len(slot), 1)
        self.assertGreaterEqual((slot[0]["end_frame"] - slot[0]["start_frame"]) / 23.976, 6.0)

    def test_one_word_never_answers_for_two_marks(self):
        """0:26:52: a "Childish Language" and a "Sexual Reference" mark, and one word heard."""
        new, st = self._marked([("clit.", 2.0)], "Childish Language", self.SEXUAL)
        self.assertEqual(st["unheard"], 1)
        self.assertEqual(sum(bool(c["vidangel"].get("slot")) for c in new), 1)
        new, st = self._marked([("clit.", 2.0), ("fellatio.", 5.0)], "Childish Language", self.SEXUAL)
        self.assertEqual((st["unheard"], sorted(c["text"] for c in new)), (0, ["clit.", "fellatio."]))

    def test_what_the_transcript_already_answers_is_not_listened_for_again(self):
        _j, rows, unheard, words = self._slot([("slopes", 2.0)], self.SLUR)
        asked = []
        got = vidalign.rehear(rows, unheard, LX, lambda *a: asked.append(a) or [], words=words)
        self.assertEqual((asked, [w["text"] for w in got[unheard[0]]]), ([], ["slopes"]))
        _j, rows, unheard, words = self._slot([("slopes", 2.0)], self.SLUR, self.SLUR)
        got = vidalign.rehear(rows, unheard, LX, lambda *a: asked.append(a) or [], words=words)
        self.assertEqual((len(asked), len(got)), (1, 1))        # the second mark still is

    def test_a_marked_conversation_is_not_found_by_one_word_in_it(self):
        """0:26:52: twelve seconds marked as one sexual reference. "sex" is said in them, and that
        was taken for the whole of it: the lines round it stayed audible."""
        for said in ("sex", "clit"):
            j, rows, unheard, words = self._slot([(said, 7.0)], self.SEXUAL, leaf=150, long=12)
            self.assertEqual(vidalign.named(rows, unheard, words), {})
            self.assertEqual(vidalign.rehear(rows, unheard, LX, lambda *_a: list(words)), {})
            new, st = vidalign.join_language(j, [], RATE, LX, "PG", rows, unheard, {})
            (c,) = [c for c in new if c["vidangel"].get("slot")]
            self.assertGreaterEqual((c["end_frame"] - c["start_frame"]) / 23.976, 18.0, said)

    def test_a_marked_word_said_again_in_the_slot_is_muted_again(self):
        """1:20:58, "much better than mongoloid. I'm going to call you mongoloid": one tag."""
        new, st = self._marked([("mongoloid", 1.0), ("mongoloid.", 4.0)], self.SLUR)
        self.assertEqual([c["text"] for c in new], ["mongoloid", "mongoloid."])
        self.assertEqual({c["vidangel"]["tags"][0] for c in new}, {9000})
        self.assertEqual(st["unheard"], 0)

    def test_two_words_that_are_one_marked_word(self):
        new, st = self._marked([("jerk", 2.0), ("off,", 2.4)], self.SEXUAL, leaf=150)
        (c,) = new
        self.assertEqual((c["text"], st["unheard"]), ("jerk off,", 0))
        self.assertGreaterEqual((c["end_frame"] - c["start_frame"]) / 23.976, 0.7)
        for said in ([("jerk", 2.0)], [("jerk", 1.0), ("off", 4.5)]):
            self.assertTrue(self._marked(said, self.SEXUAL, leaf=150)[0][0]["vidangel"].get("slot"))

    def test_exact_edges_stay_exact(self):
        """The aligner's own edges and their narrower margins (asr.PLACED_BEFORE_CS)."""
        _j, rows, unheard, words = self._slot([("jerk", 2.0), ("off", 2.4)], self.SEXUAL, leaf=150)
        for w in words:
            w["placed"] = True
        (w,) = vidalign.named(rows, unheard, words)[unheard[0]]
        self.assertEqual((w["placed"], w["start_cs"], w["end_cs"]),
                         (True, words[0]["start_cs"], words[1]["end_cs"]))
        words[1].pop("placed")
        self.assertNotIn("placed", vidalign.named(rows, unheard, words)[unheard[0]][0])

    def test_only_a_marked_word_that_starts_in_the_slot_counts(self):
        for at in (-3.0, 9.0):
            self.assertTrue(self._marked([("slopes", at)], self.SLUR)[0][0]["vidangel"].get("slot"))

    def test_the_second_listen_knows_these_words_too(self):
        _j, rows, unheard, _w = self._slot([], self.SLUR)
        t = rows[unheard[0]]["window"][0] * 100 + 200

        def hears(text):
            return vidalign.rehear(rows, unheard, LX, lambda *_a: [
                {"text": text, "start_cs": t, "end_cs": t + 30, "prob": 0.9}])
        self.assertEqual(list(hears("slopes")), unheard)
        self.assertEqual(list(hears("gook")), unheard)
        self.assertEqual(hears("damn"), {})

    def test_an_unverified_or_rejected_join_touches_nothing(self):
        ev = _events(n=1)
        j, _s = _join(_word_tags(ev, lambda t: 0.0), ev)
        cards = [_moment_for(e) for e in ev]
        new, st = vidalign.join_language(j, cards, RATE, LX, "PG")
        self.assertEqual((new, st["tags"]), ([], 0))
        self.assertFalse(any(c.get("vidangel") for c in cards))
        self.assertEqual(vidalign.join_language(None, None, RATE, LX, "PG")[0], [])

    def test_what_a_person_wrote_of_an_entry_goes_onto_the_map(self):
        """The text, the voices and the sound read it there: moment["vidangel"]["descriptions"]
        and the timeline row's "description"."""
        a = dict(_tag(600, 612, "nudity", 42, tag_id=901), description="Two people kiss in the rain.")
        b = dict(_tag(612, 618, "nudity", 42, tag_id=902), description="Two people kiss in the rain.")
        c = dict(_tag(618, 624, "nudity", 42, tag_id=903), description="The rain gets heavier.")
        d = _tag(900, 906, "nudity", 42, tag_id=904)
        j, _sm = _join(self.tags + [a, b, c, d], self.ev)
        seeds = vidalign.visual_seeds(j, RATE, 6000.0)
        self.assertEqual([s["vidangel"]["descriptions"] for s in seeds],
                         [["Two people kiss in the rain.", "The rain gets heavier."], []])
        rows = {r["tag_id"]: r["description"] for r in vidalign.timeline_rows(j, 6000.0)}
        self.assertEqual([rows[i] for i in (901, 903, 904)], ["Two people kiss in the rain.", "The rain gets heavier.", ""])

    def test_timeline_rows_say_which_word_each_tag_is(self):
        j, sm = _join(self.tags + [_tag(600, 612, "nudity", 46), _tag(50, 60, "unmapped", 13)],
                      self.ev)
        rows, _u = vidalign.unheard_rows(j, LX, "PG")
        out = vidalign.timeline_rows(j, 6000.0, rows)
        self.assertEqual(len(out), len(self.tags) + 2)
        word = [r for r in out if r["category"] == "language"][0]
        self.assertTrue(word["pinned"])
        self.assertIn(word["word"], LEAF_OF)
        self.assertLess(word["local_end"] - word["local_start"], 1.0)
        nud = [r for r in out if r["category"] == "nudity"][0]
        f = j["fit"]
        self.assertAlmostEqual(nud["local_end"] - nud["local_start"],
                               18 + 2 * vidalign.PAD_S + f["offset_hi"] - f["offset_lo"], places=2)
        unm = [r for r in out if r["category"] == "unmapped"][0]
        self.assertIsNone(unm["local_start"])


class WrittenByVidAngelTests(unittest.TestCase):
    """A tag's `description`: what a person at VidAngel wrote of it (2026-12-29). Under a word heading
    that is the word, with stars for some letters, or a sentence about a remark."""
    SLUR, SEXUAL, OFF = LanguageJoinTests.SLUR, LanguageJoinTests.SEXUAL, 9.4

    def setUp(self):
        self.ev = _events()
        self.tags = _word_tags(self.ev, lambda t: self.OFF)
        self.at = 3000.0
        while any(self.at - 20 < e["start"] < self.at + 50 for e in self.ev):
            self.at += 6

    def _film(self, said, *marks, long=0):
        """`said`: (word, seconds into the slot); `marks`: (leaf, heading, description)."""
        t0 = self.at + self.OFF
        words = [{"text": t, "start_cs": (t0 + s) * 100, "end_cs": (t0 + s) * 100 + 30,
                  "mark_cs": (t0 + s) * 100 + 25, "prob": 0.9} for t, s in said]
        tags = self.tags + [dict(_tag(self.at, self.at + long, leaf_id=leaf, tag_id=9000 + i, root=root),
                                 description=d) for i, (leaf, root, d) in enumerate(marks)]
        heard = sorted(self.ev + slotfit.word_events(words, LX), key=lambda e: e["start"])
        j, _s = _join(tags, heard)
        rows, unheard = vidalign.unheard_rows(j, LX, "G")
        return j, rows, unheard, words

    def _cards(self, said, *marks, cues=(), **kw):
        """{tag id: what answers it}: a word, "SLOT", or (start, end) of a remark in seconds from the
        slot's start."""
        j, rows, unheard, words = self._film(said, *marks, **kw)
        out = {r["tag_id"]: r["events"][0]["text"] for r in rows if r["events"] and r["tag_id"] >= 9000}
        t0 = self.at + self.OFF
        cues = [{"track": "s3", "role": "full", "text": t, "start_cs": (t0 + a) * 100,
                 "end_cs": (t0 + b) * 100} for t, a, b in cues]
        found = vidalign.named(rows, unheard, words, cues)
        remarks = vidalign.remarks(rows, unheard, cues, words, LX)
        new, self.stats = vidalign.join_language(j, [], RATE, LX, "G", rows, unheard, found, remarks)
        for c in new:
            if c["vidangel"].get("remark"):
                self.assertTrue(c["vidangel"]["lines"] and c["vidangel"]["slot"])
            for t in c["vidangel"]["tags"]:
                lo, hi = (timing.frames_to_seconds(c[k], RATE) - t0 for k in ("start_frame", "end_frame"))
                out[t] = (round(lo, 1), round(hi, 1)) if c["vidangel"].get("remark") \
                    else "SLOT" if c["vidangel"].get("slot") else c["text"]
        return out

    def test_what_is_a_word_and_what_is_a_remark(self):
        for d, want in (("f-word", ("word", ("fuck",))), ("d*mn", ("word", ("d*mn",))),
                        ("Jew", ("word", ("jew",))), ("*ss", ("word", ("*ss",))),
                        ("j*ngl* b*nn**s", ("word", ("j*ngl*", "b*nn**s"))),
                        ("bags of sand", ("word", ("bags", "of", "sand"))),
                        ("p*ssy galore", ("word", ("p*ssy", "galore"))),
                        ("Somebody talks about sex. ", ("remark", "Somebody talks about sex.")),
                        ("Two women talk", ("remark", "Two women talk")),
                        ("A man is rude to a woman.", ("remark", "A man is rude to a woman.")),
                        ("z-word", (None, None)), ("", (None, None)), (None, (None, None)),
                        ("***", (None, None)), (7, (None, None))):
            self.assertEqual(slotfit.meaning(d), want, d)

    def test_the_word_vidangel_wrote_is_the_one_that_answers(self):
        """1:20:58 marks "m*ng*l**d" and "retard" stood in the slot too: the wrong word answered."""
        self.assertEqual(self._cards([("retard", 1.0), ("mongoloid.", 3.0)],
                                     (101, self.SLUR, "m*ng*l**d"), (101, self.SLUR, "r*t*rd")),
                         {9000: "mongoloid.", 9001: "retard"})
        self.assertEqual(self._cards([("retard", 1.0)], (101, self.SLUR, "m*ng*l**d")), {9000: "SLOT"})

    def test_a_word_no_list_can_hold_is_found_where_it_is_written(self):
        """"These old Jews" (0:02:27), "greasy yellow hands" (1:07:32): 8 s of silence each."""
        for said, d in (("Jews", "j*w"), ("Jew", "Jew"), ("yellow", "y*ll*w"), ("eggplant,", "eggplant"),
                        ("slopes", "sl*p*"), ("boys", "boy")):
            self.assertEqual(self._cards([("the", 1.0), (said, 2.0)], (101, self.SLUR, d)), {9000: said}, d)
        self.assertEqual(self._cards([("bags", 1.0), ("of", 1.3), ("sand", 1.6)],
                                     (101, self.SLUR, "bags of sand")), {9000: "bags of sand"})
        self.assertEqual(self._cards([("fool", 1.0)], (64, "Profanity", "fool")), {9000: "fool"})

    def test_a_written_word_that_was_only_read_is_muted_between_its_neighbours(self):
        """1:07:32, "greasy yellow hands": whisper wrote "greasy other hands"."""
        cues = [("He'd be damned if any slopes gonna", 0.5, 2.0), ("put their greasy yellow hands on it", 2.1, 4.0)]
        said = [("the", 2.2), ("greasy", 2.6), ("other", 3.0), ("hands", 3.4), ("on", 3.8), ("it", 4.1)]
        j, rows, unheard, words = self._film(said, (101, self.SLUR, "y*ll*w"))
        t0 = (self.at + self.OFF) * 100
        cues = [{"track": "s3", "text": t, "start_cs": t0 + a * 100, "end_cs": t0 + b * 100} for t, a, b in cues]
        ((w,),) = vidalign.named(rows, unheard, words, cues).values()
        self.assertEqual((w["text"], w["category"], w["sources"]), ("yellow", "slur", ["subtitle"]))
        lo, hi = ((x - t0) / 100 for x in w["within"])          # muted wherever it can be
        self.assertTrue(2.6 <= lo <= 3.0 and 3.3 <= hi <= 3.8, (lo, hi))
        # Nothing of the line was heard: the line's own time, which is still not the slot.
        ((w,),) = vidalign.named(rows, unheard, [], cues).values()
        lo, hi = ((x - t0) / 100 for x in w["within"])
        self.assertTrue(2.1 - subtitles.FREE_EDGE_CS / 100 - .01 <= lo <= 2.1 and 4.0 <= hi <= 5.0, (lo, hi))
        self.assertEqual(vidalign.named(rows, unheard, words, cues[:1]), {})
        for c in cues:                  # said in another slot
            c.update(start_cs=c["start_cs"] + 1500, end_cs=c["end_cs"] + 1500)
        self.assertEqual(vidalign.named(rows, unheard, words, cues), {})
        got = vidalign.rehear(rows, unheard, LX, lambda *_a: self.fail("heard again"), words=words,
                              cues=[dict(c, start_cs=c["start_cs"] - 1500, end_cs=c["end_cs"] - 1500) for c in cues])
        self.assertEqual(len(got), 1)

    def test_a_starred_word_of_every_day_is_found(self):
        """One starred word in a hundred that VidAngel's people write is on no list: 2,172 marks in 1,065 of
        5,612 films and episodes, each a silent slot though the word is said."""
        root = "Childish Language"
        for d, said in (("st*pid", "stupid."), ("n*ts", "nuts"), ("g*sh", "Gosh,"), ("s*d", "sod"),
                        ("b*tthead", "butthead"), ("*n*s", "anus"), ("h*rny", "horny")):
            self.assertEqual(self._cards([("the", 1.0), (said, 2.0)], (89, root, d)), {9000: said}, d)
        for d, said in (("s*d", "sad"), ("n*t", "not"), ("b*m", "bam"), ("g*y", "guy")):
            self.assertEqual(self._cards([(said, 2.0)], (89, root, d)), {9000: "SLOT"}, d)

    def test_a_starred_slur_is_no_milder_word(self):
        """The slur would stay audible, and its tag be answered."""
        for d, said in (("p*nk", "punk"), ("n*ppl*", "nipple"), ("m*g**t", "maggot")):
            self.assertEqual(self._cards([(said, 2.0)], (101, self.SLUR, d)), {9000: "SLOT"}, d)
        self.assertEqual(self._cards([("lame", 2.0)], (89, "Childish Language", "l*me")), {9000: "lame"})
        self.assertEqual(self._cards([("savages", 2.0)], (101, self.SLUR, "s*v*g*s")), {9000: "savages"})

    def test_a_mark_that_is_only_written_is_no_spoken_word(self):
        """A sign, a shirt, a phone ("seen", from vidangel.extract_tags): nothing is pinned to it, listened for or
        muted. One whose sentence has something spoken as well is a word like any other."""
        tag = {"mapped_to": "language", "start": 6.0, "end": 6.0, "leaf_id": 63, "root": "Profanity",
               "tag_id": 1, "description": "sh*t"}
        self.assertEqual(len(slotfit.word_tags([tag])), 1)
        self.assertEqual(slotfit.word_tags([dict(tag, seen=True)]), [])
        self.assertEqual(len(slotfit.word_tags([dict(tag, seen=True, said=True)])), 1)

    def test_small_words_beside_a_starred_one(self):
        root = "Profanity"
        for d, said in (("scr*w*d *p", "screwed up"), ("scr*w th*s", "Screw this!"), ("scr*w *t", "screw it"),
                        ("scr*w th* r*nt", None), ("bl**dy h*ll", "bloody hell"), ("*h my g*sh", "Oh my gosh"),
                        ("n*t s*ck", "nut sack")):
            words = [(w, 1.0 + .3 * i) for i, w in enumerate((said or "screw the rent").split())]
            self.assertEqual(self._cards(words, (64, root, d)), {9000: said or "SLOT"}, d)
        # Only stars: a word left out altogether. The one beside it is the one that is found.
        self.assertEqual(self._cards([("Screw", 1.0), ("you", 1.3)], (64, root, "scr*w ***")), {9000: "Screw"})
        # Small words alone are never the marked one.
        self.assertEqual(self._cards([("off", 1.0), ("it", 1.3)], (64, root, "*ff *t")), {9000: "SLOT"})

    def test_a_spelled_word_the_level_keeps_silences_nothing(self):
        """Nobody found it, and PG lets "screw" through: until 2026-12-29 its slot went silent."""
        for d, tier, want in (("scr*w", "PG", 0), ("scr*w", "G", 1), ("p*n*s", "PG", 1), ("eggplant", "PG-13", 1),
                              ("bl**dy fr*nch", "PG", 1)):
            j, _r, _u, _w = self._film([], (64, "Profanity", d))
            rows, unheard = vidalign.unheard_rows(j, LX, tier)
            self.assertEqual(sum(rows[i]["tag_id"] == 9000 for i in unheard), want, (d, tier))

    def test_stars_never_stand_for_an_ordinary_word(self):
        """"d*ck" fits "duck" and "sh*t" fits "shut": the real word would stay audible."""
        for said, d in (("duck", "d*ck"), ("shut", "sh*t"), ("coins", "c**ns"), ("bells", "b*lls"),
                        ("jaw", "j*w"), ("fog", "f*g"), ("Gideon", "g*d")):
            self.assertEqual(self._cards([(said, 2.0)], (101, self.SLUR, d)), {9000: "SLOT"}, said)
        self.assertEqual(self._cards([("bells", 1.0), ("balls", 2.0)],
                                     (89, "Childish Language", "b*lls")), {9000: "balls"})

    def test_a_written_word_helps_where_the_leaf_already_knows_it(self):
        """"Oh, God... damn" (1:52:58): the G*d tag took "damn" because it came first."""
        self.assertEqual(self._cards([("damn", 1.0), ("God", 3.0)], (81, "Blasphemy", "G*d")), {9000: "God"})
        self.assertEqual(self._cards([("damn", 1.0)], (81, "Blasphemy", "G*d")), {9000: "damn"})
        self.assertEqual(self._cards([("Jesus", 1.0), ("Christ", 1.4)],
                                     (79, "Blasphemy", "Chr*st"), (80, "Blasphemy", "J*sus")),
                         {9000: "Christ", 9001: "Jesus"})

    def test_a_remark_never_takes_a_word_from_a_tag_that_names_it(self):
        """Drive 0:31:33, "find pussy in a whorehouse": the remark took the word, and the tag for the
        word silenced eight seconds."""
        cues = [("Shannon, sell him the car.", 0.0, 2.0), ("He couldn't find pussy in a whorehouse.", 2.5, 4.5),
                ("You know what?", 5.0, 6.0)]
        got = self._cards([("pussy", 3.4)], (150, self.SEXUAL, "A man jokes about sex."),
                          (137, self.SEXUAL, "p*ssy"), cues=cues)
        self.assertEqual(got[9001], "pussy")
        self.assertTrue(2.0 <= got[9000][0] <= 2.5 and 4.5 <= got[9000][1] <= 5.0, got)
        self.assertEqual((self.stats["remarks"], self.stats["unheard"]), (1, 0))

    def test_a_remark_is_its_whole_sentence(self):
        """"Well, he don't like to be fucked / by anybody except his wife." is one line on two captions."""
        cues = [("You read the Bible?", 0.0, 1.0), ("Well, he don't like to be fucked", 1.5, 3.0),
                ("by anybody except his wife.", 3.1, 4.5), ("What time is it?", 5.2, 6.0)]
        got = self._cards([], (150, self.SEXUAL, "Somebody talks about sex. "), cues=cues)[9000]
        self.assertTrue(1.0 <= got[0] <= 1.5 and 4.5 <= got[1] <= 5.2, got)

    def test_the_words_heard_move_its_edges_out(self):
        cues = [("Go home, jerk off, and that's all.", 2.0, 4.0)]
        said = [("Go", 1.4), ("home,", 1.7), ("that's", 4.0), ("all.", 4.4)]
        got = self._cards(said, (150, self.SEXUAL, "A man announces that he'll masturbate."), cues=cues)[9000]
        self.assertTrue(got[0] <= 1.3 and got[1] >= 4.8, got)

    def test_the_transcript_stands_in_for_missing_subtitles(self):
        said = [("I", 0.2), ("know", 0.5), ("that's", 3.0), ("oral", 3.3), ("sex,", 3.6), ("then", 3.9)]
        got = self._cards(said, (150, self.SEXUAL, "A woman mentions oral sex to a friend."))[9000]
        self.assertTrue(1.0 < got[0] <= 3.0 and 4.2 <= got[1] < 6.0, got)

    def test_a_remark_nothing_shows_keeps_its_whole_slot(self):
        """Censorship first: which line it means has to be seen, not guessed."""
        talk = [("Nice package you have there.", 0.0, 2.0), ("Fuck you!", 3.0, 4.0)]
        for d in ("Somebody talks about sex.", "A man says something sexual."):
            self.assertEqual(self._cards([], (150, self.SEXUAL, d), cues=talk), {9000: "SLOT"})
        cues = talk + [("I had sex once.", 4.2, 5.5)]
        self.assertIsInstance(self._cards([], (150, self.SEXUAL, "Somebody talks about sex."), cues=cues)[9000], tuple)
        for d in ("A man drops a sexual innuendo on a friend.", "A woman says something suggestive.",
                  "A man flirts, with a nickname for her."):    # hidden in ordinary words
            self.assertEqual(self._cards([], (150, self.SEXUAL, d), cues=cues), {9000: "SLOT"}, d)
        self.assertEqual(self._cards([], (101, self.SLUR, "A man says something hateful of a whole people."), cues=cues),
                         {9000: "SLOT"})

    def test_a_conversation_is_muted_from_its_first_such_line_to_its_last(self):
        """0:26:52 to 0:27:12: between two such lines the talk is still about it. An end is only drawn
        in where such a line stands in ITS six seconds; without one it stays as wide as it was."""
        cues = [("One in my lip. One in my clit.", 1.0, 3.0), ("Excuse me.", 4.0, 5.0),
                ("Why would you wear one there?", 10.0, 11.5), ("It's a sex thing.", 13.0, 14.0),
                ("Vincenzo.", 15.0, 15.5), ("Step into my office.", 16.0, 17.0)]
        mark = (150, self.SEXUAL, "A woman explains oral sex.")
        got = self._cards([], mark, cues=cues, long=12)[9000]
        self.assertTrue(0.0 <= got[0] <= 1.0 and 14.0 <= got[1] <= 15.0, got)
        got = self._cards([], mark, cues=cues[:3] + cues[4:], long=12)[9000]
        self.assertTrue(0.0 <= got[0] <= 1.0 and got[1] >= 18.0, got)
        got = self._cards([], mark, cues=cues[1:], long=12)[9000]
        self.assertTrue(got[0] <= 0.0 and 14.0 <= got[1] <= 15.0, got)
        self.assertEqual(self._cards([], mark, cues=cues[1:3], long=12), {9000: "SLOT"})

    def test_a_remark_is_not_answered_by_a_second_listen(self):
        _j, rows, unheard, _w = self._film([], (150, self.SEXUAL, "Somebody talks about sex."))
        t = rows[unheard[0]]["window"][0] * 100 + 200
        self.assertEqual(vidalign.rehear(rows, unheard, LX, lambda *_a: [
            {"text": "sex", "start_cs": t, "end_cs": t + 30, "prob": 0.9}]), {})
        _j, rows, unheard, _w = self._film([], (101, self.SLUR, "Jew"))
        got = vidalign.rehear(rows, unheard, LX, lambda *_a: [
            {"text": x, "start_cs": t, "end_cs": t + 30, "prob": 0.9} for x in ("gook", "Jew's")])
        self.assertEqual([w["text"] for w in got.values()], ["Jew's"])

    def test_the_scan_says_how_each_was_covered(self):
        """It called every card a word not heard, covered as a six-second stretch, found ones too."""
        cues = [("He tried to fuck him.", 1.0, 2.5)]
        self._cards([("Jew", 1.0)], (101, self.SLUR, "j*w"), (101, self.SLUR, "sp*c"),
                    (150, self.SEXUAL, "Somebody talks about sex."), cues=cues)
        self.assertEqual(vidalign.covered(self.stats),
                         "; 1 marked remark(s) muted by the line; 1 marked word(s) not heard, covered as "
                         "6-second stretches")
        self.assertEqual(vidalign.covered({"unheard": 0, "remarks": 0}), "")
        self.assertEqual(vidalign.covered(None), "")

    def test_goddamn_heard_as_damn_is_muted_from_its_god(self):
        """2:09:29: VidAngel marks "G*d" and "d*mn", and whisper wrote "Damn"."""
        j, rows, unheard, words = self._film([("Damn,", 2.0)], (60, "Profanity", "d*mn"), (81, "Blasphemy", "G*d"))
        a, b = (timing.seconds_to_frames(words[0][k] / 100.0, RATE) for k in ("start_cs", "end_cs"))
        card = {"category": "language", "start_frame": a, "end_frame": b, "sources": ["asr"]}
        vidalign.join_language(j, [card], RATE, LX, "G", rows, unheard)
        self.assertAlmostEqual((a - card["start_frame"]) / 23.976, 0.5, delta=0.1)
        self.assertEqual(card["end_frame"], b)
        j, rows, unheard, words = self._film([("Damn,", 2.0)], (60, "Profanity", "d*mn"))
        card = {"category": "language", "start_frame": a, "end_frame": b, "sources": ["asr"]}
        vidalign.join_language(j, [card], RATE, LX, "G", rows, unheard)
        self.assertEqual(card["start_frame"], a)


class MarkedTwiceTests(unittest.TestCase):
    """One word in the slot and two marks for it. VidAngel lists a word twice, or two people did; until
    2026-12-29 the second mark, which has no word of its own, silenced the whole slot. The word answers
    both, once the slot was really heard again and nothing more was in it."""

    SLUR, OFF = LanguageJoinTests.SLUR, 9.4
    setUp, _film = WrittenByVidAngelTests.setUp, WrittenByVidAngelTests._film
    F, GOD, DAMN = (61, "Profanity", "f-word"), (81, "Blasphemy", "G*d"), (60, "Profanity", "d*mn")

    def _twice(self, said, *marks, again=(), listened=True, muted=True, cues=(), **kw):
        """({tag id: the text of every card it is on, or "SLOT"}, stats)"""
        j, rows, unheard, words = self._film(said, *marks, **kw)
        t0 = (self.at + self.OFF) * 100
        lo = t0 - 200
        cards = [_moment_for(e) for e in j["events"]
                 if (muted is True or muted and e["base"] in muted) and lo <= e["start"] * 100 <= t0 + 2000]
        cues = [{"track": "s3", "role": "full", "text": t, "start_cs": t0 + a * 100,
                 "end_cs": t0 + b * 100} for t, a, b in cues]
        ears = set()
        got = vidalign.rehear(
            rows, unheard, LX, lambda *_a: None if not listened else [
                {"text": t, "start_cs": t0 + s * 100, "end_cs": t0 + s * 100 + 30, "prob": 0.9}
                for t, s in again], known=j["events"], words=words, cues=cues, listened=ears)
        new, st = vidalign.join_language(j, cards, RATE, LX, "G", rows, unheard, got, {}, ears)
        out = {}
        for c in cards + new:
            va = c.get("vidangel") or {}
            for t in va.get("tags") or []:
                if t >= 9000:
                    out.setdefault(t, []).append("SLOT" if va.get("slot") else c["text"])
        return out, st

    def test_the_word_found_once_answers_both_marks(self):
        got, st = self._twice([("fucking", 2.0)], self.F, self.F)
        self.assertEqual(got, {9000: ["fucking"], 9001: ["fucking"]})
        self.assertEqual((st["doubled"], st["unheard"], st["cards_added"]), (1, 0, 0))
        self.assertEqual(vidalign.covered(st), "; 1 word(s) marked twice, muted once")

    def test_a_slot_nobody_heard_again_stays_silent(self):
        got, st = self._twice([("fucking", 2.0)], self.F, self.F, listened=False)
        self.assertEqual((got[9001], st["doubled"], st["unheard"]), (["SLOT"], 0, 1))
        j, rows, unheard, _w = self._film([("fucking", 2.0)], self.F, self.F)
        for ears in (None, set()):
            new, _st = vidalign.join_language(j, [_moment_for(e) for e in j["events"]], RATE, LX, "G", rows,
                                              unheard, {}, {}, ears)
            self.assertEqual([c["vidangel"]["tags"] for c in new if c["vidangel"].get("slot")], [[9001]])

    def test_a_second_word_that_is_heard_or_read_is_muted_too(self):
        got, st = self._twice([("fucking", 2.0)], self.F, self.F, again=[("Fuck!", 4.0)])
        self.assertEqual((got, st["doubled"]), ({9000: ["fucking"], 9001: ["Fuck!"]}, 0))

    def test_every_word_the_slot_has_is_muted_for_the_mark_left_over(self):
        """Which of them it is the second mark of, nobody can say."""
        got, _st = self._twice([("fucking", 1.0), ("fuck", 4.0)], self.F, self.F, self.F)
        self.assertEqual(got[9002], ["fucking", "fuck"])

    def test_one_word_is_not_three(self):
        got, st = self._twice([("fucking", 2.0)], self.F, self.F, self.F)
        self.assertEqual((sorted(got.values()), st["unheard"]), ([["SLOT"], ["fucking"], ["fucking"]], 1))

    def test_a_word_nothing_mutes_answers_nothing(self):
        self.assertEqual(self._twice([("fucking", 2.0)], self.F, self.F, muted=False)[0][9001], ["SLOT"])
        # "God damn": the card of the word before reaches into it and does not cover it.
        got, _st = self._twice([("God", 2.0), ("damn", 2.35)], self.DAMN, self.DAMN, muted=("god",))
        self.assertEqual(got[9001], ["SLOT"])
        got, _st = self._twice([("God", 2.0), ("damn", 2.35)], self.DAMN, self.DAMN)
        self.assertEqual(got[9001], ["damn"])

    def test_only_the_word_the_mark_names(self):
        got, _st = self._twice([("goddamn", 2.0)], self.DAMN, self.GOD, self.DAMN, self.GOD)
        self.assertEqual(got, {t: ["goddamn"] for t in (9000, 9001, 9002, 9003)})
        got, _st = self._twice([("damn", 2.0)], self.DAMN, self.GOD, self.GOD)
        self.assertEqual(sorted(map(str, got.values())), ["['SLOT']", "['damn']", "['damn']"])
        # A mark that names no word: the other one may be a word no list has.
        slur = (101, self.SLUR, "")
        got, _st = self._twice([("slopes", 2.0)], slur, slur)
        self.assertEqual(sorted(got.values()), [["SLOT"], ["slopes"]])

    def test_a_word_only_a_description_names(self):
        jew = (101, self.SLUR, "Jew")
        got, st = self._twice([("Jews", 2.0)], jew, jew)
        self.assertEqual((got, st["doubled"]), ({9000: ["Jews"], 9001: ["Jews"]}, 1))
        got, st = self._twice([], jew, jew, cues=[("The Jews are here", 1.0, 3.0)])
        self.assertEqual(([v[0].lower() for v in got.values()], st["doubled"]), (["jews", "jews"], 1))

    def test_a_word_over_the_edge_of_two_slots_and_a_real_stretch(self):
        """A mark from one slot into the next is one word said across the edge. A longer one is a rant,
        and one word of it says nothing about the others."""
        for long, want in ((6, ["fucking"]), (12, ["SLOT"])):
            j, rows, unheard, words = self._film([("fucking", 2.0)], self.F, self.F, long=long)
            waiting = [rows[i] for i in unheard if rows[i]["tag_id"] >= 9000]
            self.assertEqual(len(waiting), 1, long)
            got, _st = self._twice([("fucking", 2.0)], self.F, self.F, long=long)
            self.assertIn(want, list(got.values()), long)
        got, _st = self._twice([("fucking", 9.0)], self.F, self.F, long=6)      # not in its first slot
        self.assertEqual(got[9001], ["SLOT"])

    def test_the_second_listen_says_which_slots_it_heard(self):
        j, rows, unheard, _w = self._film([], self.F)
        for heard, want in ((None, set()), ([], {rows[unheard[0]]["window"]})):
            ears = set()
            vidalign.rehear(rows, unheard, LX, lambda *_a: heard, listened=ears)
            self.assertEqual(ears, want)
        ears = set()
        vidalign.rehear(rows, unheard, LX, lambda *_a: [], limit=0, listened=ears)
        self.assertEqual(ears, set())


if __name__ == "__main__":
    unittest.main()
