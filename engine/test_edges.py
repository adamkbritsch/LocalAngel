#!/usr/bin/python3
"""edges.py: where a black screen begins and ends. At 24 frames a second, so a frame is a second's 24th."""
# PARTS 2
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import captions
import edges
import lineword
import pass2
import segmap
import test_seen
import versions

RATE = "24/1"
SHOTS = [[0, 240], [240, 480], [480, 490], [490, 960], [960, 2400]]


def scene(mid, lo, hi, decision="blackout", category="violence", label="Graphic Violence", **more):
    return dict({"id": mid, "category": category, "label": label, "start_frame": lo, "end_frame": hi, "decision": decision,
                 "shot_id": 0, "severity": 1, "confidence": 1.0, "bucket": "review", "sources": ["vidangel"],
                 "vidangel": {"tags": [mid], "confirmed": True, "heading": label}}, **more)


def sex(mid, lo, hi, decision="blackout+mute"):
    return scene(mid, lo, hi, decision, "nudity", "Sex")


class ScrapTests(unittest.TestCase):
    """B: less than a second and a half of a shot is not shown beside a black screen."""

    def moved(self, lo, hi, **more):
        m = scene("a", lo, hi, **more)
        self.said = edges.scraps([m], SHOTS, RATE)
        self.card = m
        return m["start_frame"], m["end_frame"]

    def test_it_begins_at_the_cut_where_the_shot_had_just_begun(self):
        self.assertEqual(self.moved(241, 400), (240, 400))
        self.assertEqual(self.moved(275, 400), (240, 400))
        self.assertEqual(self.moved(276, 400), (276, 400), "a second and a half can be seen")

    def test_it_ends_at_the_cut_where_the_shot_is_nearly_over(self):
        self.assertEqual(self.moved(600, 959), (600, 960))
        self.assertEqual(self.moved(300, 445), (300, 480))
        self.assertEqual(self.moved(300, 444), (300, 444))

    def test_a_whole_shot_that_short_beside_it_is_not_shown(self):
        self.assertEqual(self.moved(300, 480), (300, 490))
        self.assertEqual(self.moved(490, 700), (480, 700))
        for long, stays in ((35, False), (36, True)):
            m = scene("a", 300, 480)
            edges.scraps([m], [[0, 480], [480, 480 + long], [480 + long, 2400]], RATE)
            self.assertEqual(m["end_frame"], 480 if stays else 480 + long)
            m = scene("a", 480, 700)
            edges.scraps([m], [[0, 480 - long], [480 - long, 480], [480, 2400]], RATE)
            self.assertEqual(m["start_frame"], 480 if stays else 480 - long)

    def test_of_several_cuts_that_near_it_goes_to_the_furthest(self):
        """A shot of a few pictures left beside a black screen is a flash (decision of 2026-12-29)."""
        self.assertEqual(self.moved(300, 478), (300, 490))
        self.assertEqual(self.moved(492, 700), (480, 700))
        fast = [[0, 200], [200, 210], [210, 225], [225, 235], [235, 250], [250, 600]]
        for lo, hi, now in ((100, 205, (100, 235)), (100, 200, (100, 235)), (228, 400, (200, 400)), (250, 400, (225, 400))):
            m = scene("a", lo, hi)
            edges.scraps([m], fast, RATE)
            self.assertEqual((m["start_frame"], m["end_frame"]), now)

    def test_an_edge_moves_once_and_never_further_than_that(self):
        """Or a black screen would eat its way through a fight that is cut fast."""
        fast = [[k * 20, k * 20 + 20] for k in range(120)]
        m = scene("a", 1000, 1200)
        self.assertEqual(len(edges.scraps([m], fast, RATE)), 2)
        self.assertEqual((m["start_frame"], m["end_frame"]), (980, 1220))

    def test_an_edge_on_a_cut_between_two_long_shots_stays(self):
        self.assertEqual(self.moved(960, 1500), (960, 1500))
        self.assertEqual(self.said, [])

    def test_the_films_first_and_last_frame(self):
        self.assertEqual(self.moved(0, 100), (0, 100))
        self.assertEqual(self.moved(20, 100), (0, 100))
        self.assertEqual(self.moved(1500, 2399), (1500, 2400))
        self.assertEqual(self.moved(1500, 2400), (1500, 2400))

    def test_what_vidangel_marks_is_kept_beside_it(self):
        self.moved(241, 450)
        self.assertEqual(self.card["vidangel"]["marked"], [241, 450])
        self.assertEqual(segmap.shape_moment("m1", self.card)["vidangel"]["marked"], [241, 450])
        self.assertEqual([(r["edge"], r["was"], r["now"]) for r in self.said], [("start", 241, 240), ("end", 450, 480)])
        self.moved(300, 400)
        self.assertNotIn("marked", self.card["vidangel"])

    def test_only_a_scenes_picture_moves(self):
        """A written word is exact, and a word or a stretch of sound has no picture."""
        for category in ("seen", "language"):
            self.assertEqual(self.moved(241, 479, category=category), (241, 479))

    def test_garbage(self):
        for some, shots, rate in ((None, SHOTS, RATE), ([None, {}], SHOTS, RATE), ([scene("a", 241, 300)], None, RATE),
                                  ([scene("a", 241, 300)], SHOTS, "x")):
            self.assertEqual(edges.scraps(some, shots, rate), [])


class JoinedTests(unittest.TestCase):
    """A: two black screens of scenes less than a slot apart are one."""

    def holes(self, *moments, **kw):
        self.moments = list(moments)
        self.cards = edges.joined(self.moments, kw.get("rate", RATE))
        return [(c["start_frame"], c["end_frame"], c["decision"]) for c in self.cards]

    def black(self):
        return pass2.mask_spans(pass2.build_tracks({"moments": self.moments + self.cards}))

    def test_less_than_six_seconds_between_two_is_black_too(self):
        self.assertEqual(self.holes(scene("a", 100, 200), scene("b", 300, 400)), [(200, 300, "blackout")])
        self.assertEqual(self.black(), [(100, 400)])
        self.assertEqual(self.holes(scene("a", 100, 200), scene("b", 343, 400)), [(200, 343, "blackout")])
        self.assertEqual(self.holes(scene("a", 100, 200), scene("b", 344, 400)), [], "six seconds are a piece of film")

    def test_three_in_a_row(self):
        self.assertEqual(self.holes(scene("c", 500, 600), scene("a", 100, 200), scene("b", 300, 400)),
                         [(200, 300, "blackout"), (400, 500, "blackout")])
        self.assertEqual(self.black(), [(100, 600)])

    def test_scenes_that_touch_or_lie_over_each_other_have_no_hole(self):
        self.assertEqual(self.holes(scene("a", 100, 200), scene("b", 200, 400), scene("c", 150, 300)), [])
        self.assertEqual(self.holes(scene("a", 100, 400), scene("b", 150, 200), scene("c", 450, 500)), [(400, 450, "blackout")])

    def test_only_where_both_are_black_at_this_level(self):
        for other in ("doesnt_count", "pending", "mute"):
            self.assertEqual(self.holes(scene("a", 100, 200), scene("b", 300, 400, other)), [], other)
        # The scene in between is kept at this level: the other two are near enough by themselves.
        self.assertEqual(self.holes(scene("a", 100, 200), scene("k", 220, 260, "doesnt_count"), scene("b", 300, 400)),
                         [(200, 300, "blackout")])

    def test_a_written_word_is_exact(self):
        word = scene("w", 300, 320, category="seen", label="Written word")
        self.assertEqual(self.holes(scene("a", 100, 200), word), [])
        self.assertEqual(self.holes(word, scene("b", 340, 400)), [])
        self.assertEqual(self.holes(scene("a", 200, 280), word, scene("b", 340, 400)), [(280, 340, "blackout")])

    def test_a_muted_word_blacks_nothing(self):
        word = {"id": "w", "category": "language", "label": "profanity", "start_frame": 250, "end_frame": 260, "decision": "mute"}
        self.assertEqual(self.holes(scene("a", 100, 200), word), [])

    def test_the_sound_in_the_hole_is_the_films_own(self):
        """Where only one of the two is silent it is heard, and nothing in it is made milder."""
        for a, b in (("blackout", "blackout"), ("blackout+mute", "blackout"), ("blackout", "blackout+mute")):
            self.assertEqual(self.holes(scene("a", 100, 200, a), scene("b", 300, 400, b)), [(200, 300, "blackout")])
            sm = {"moments": self.moments + self.cards, "vidangel": {"rating": "R"}}
            self.assertFalse([s for s in pass2.remade_scenes(sm, RATE) if s[0] < 300 / 24.0 and s[1] > 200 / 24.0], (a, b))
            self.assertFalse([s for s in pass2.silent_frames(sm) if s[0] < 300 and s[1] > 200], (a, b))

    def test_it_is_off_where_it_is_off_on_both_sides(self):
        """And what is in it is then made again like the scenes beside it: one scene, not three."""
        self.assertEqual(self.holes(sex("a", 100, 200), sex("b", 300, 400)), [(200, 300, "blackout+mute")])
        sm = {"moments": self.moments + self.cards}
        self.assertEqual(pass2.remade_scenes(sm, RATE), [(100 / 24.0, 400 / 24.0, "sex")])
        self.assertEqual(pass2.mute_spans(pass2.full_mute_moments(sm), RATE), [(100 / 24.0, 400 / 24.0)])

    def test_off_means_whatever_takes_it(self):
        """VidAngel takes the sound alone over the end of the first scene."""
        moan = {"id": "s", "category": "language", "label": "Sex", "start_frame": 150, "end_frame": 200, "decision": "mute",
                "vidangel": {"tags": [9], "sound_only": True}}
        self.assertEqual(self.holes(scene("a", 100, 200), moan, sex("b", 300, 400)), [(200, 300, "blackout+mute")])
        self.assertEqual(self.holes(scene("a", 100, 200), dict(moan, end_frame=180), sex("b", 300, 400)), [(200, 300, "blackout")])

    def test_what_it_is_black_for_is_what_the_scenes_beside_it_are(self):
        """One line for the whole of it, and beside a body the wording is as careful as in the scene."""
        self.holes(scene("a", 100, 200), sex("b", 300, 400))
        (card,) = self.cards
        self.assertEqual((card["category"], card["label"]), ("nudity", "Sex"))
        self.assertIn("sexual", lineword.kinds_at(self.moments + self.cards, 220, 260))
        every = self.moments + [dict(card, id="hole")]
        said = captions.lines_for(pass2.build_tracks({"moments": every}), every, RATE)
        self.assertEqual((sorted(said), len(set(said.values()))), (["a", "b", "hole"], 1))
        self.assertEqual(captions.reasons_of(self.moments + self.cards), captions.reasons_of(self.moments))

    def test_it_is_no_mark_of_vidangels_and_says_so(self):
        self.holes(scene("a", 100, 200), scene("b", 300, 400))
        (card,) = self.cards
        self.assertEqual((card["vidangel"]["tags"], card["vidangel"]["between"]), ([], ["a", "b"]))
        self.assertNotIn("descriptions", card["vidangel"])
        self.assertEqual(card["decision_source"], "plan")
        self.assertTrue(segmap.decision_fits(card["category"], card["decision"]))
        ids = [m["id"] for m in segmap.assign_ids(self.moments + self.cards)]
        self.assertEqual(len(set(ids)), 3)

    def test_twice_is_once(self):
        self.holes(scene("a", 100, 200), scene("b", 300, 400))
        self.assertEqual(edges.joined(self.moments + self.cards, RATE), [])

    def test_the_moments_handed_in_are_not_changed(self):
        a, b = scene("a", 100, 200), scene("b", 300, 400)
        self.holes(a, b)
        self.assertEqual((a, b), (scene("a", 100, 200), scene("b", 300, 400)))

    def test_garbage(self):
        self.assertEqual(self.holes(rate="x"), [])
        self.assertEqual(edges.joined([None, {}, scene("a", 100, 200)], RATE), [])
        self.assertEqual(edges.joined([scene("a", 100, 200), scene("b", 300, 400)], "x"), [])


class LineTests(unittest.TestCase):
    def test_the_line_of_the_scan(self):
        moved = [{"edge": "start", "was": 241, "now": 240}, {"edge": "end", "was": 456, "now": 480}]
        cards = [{"start_frame": 200, "end_frame": 300}]
        self.assertEqual(edges.line(moved, cards, RATE),
                         "2 edge(s) of a black screen put on a cut (1.0 s), 1 hole(s) between two of them closed (4.2 s)")
        self.assertEqual(edges.line([], [], RATE), "")


class FromTheListToTheFilmTests(unittest.TestCase):
    """The drawn film of test_seen.py: a picture that moves, a tone, and two cuts, at 1261 and 1357."""

    @classmethod
    def setUpClass(cls):
        cls.drawn = test_seen.FromTheListToTheFilmTests
        cls.drawn.setUpClass()

    @classmethod
    def tearDownClass(cls):
        cls.drawn.tearDownClass()

    def test_the_hole_is_black_and_heard_and_an_edge_near_a_cut_is_on_it(self):
        do = self.drawn("scan")
        do.setUp()
        self.addCleanup(do.doCleanups)
        # A slot is six seconds, and the list is a second behind: 13 to 19 and 25 to 31, then 49 to 55 with a cut at 56.5.
        marks = [test_seen.tag(s, s, "", leaf=0, tid=n, root="Graphic Violence", mapped_to="violence", seen=False)
                 for n, s in ((901, 12), (902, 24), (903, 48))]
        sm, report = do.scan(do.tags + marks)
        scenes = [m for m in sm["moments"] if m["category"] == "violence"]
        self.assertEqual([m["decision"] for m in scenes], ["blackout"] * 4)
        first, hole, second, last = scenes
        self.assertEqual((hole["start_frame"], hole["end_frame"]), (first["end_frame"], second["start_frame"]))
        self.assertEqual(hole["vidangel"]["between"], [first["id"], second["id"]])
        self.assertEqual(last["end_frame"], do.SIGN[1] + 1)
        self.assertLess(last["vidangel"]["marked"][1], last["end_frame"])
        self.assertEqual(len(set(m["id"] for m in sm["moments"])), len(sm["moments"]))
        self.assertEqual([m["start_frame"] for m in sm["moments"]], sorted(m["start_frame"] for m in sm["moments"]))
        self.assertTrue(re.search(r"1 edge.*1 hole", report["edges"]["line"]), report["edges"])
        with mock.patch.object(pass2.listened.lastlisten, "hear", return_value=({"words": [], "cuts": []}, "nobody speaks")), \
                mock.patch.object(pass2.voices, "model_ready", return_value=(False, "no voices in a test")):
            out, done = pass2.run(report["map"], do.film, out_dir=tempfile.mkdtemp(dir=do.dir), summaries=False, sound_fill=False)
        self.assertIsNotNone(out, done.get("error"))
        now = do.pictures(out)
        for f in range(len(now)):
            black = max(now[f][:64] + now[f][-64:]) < 24
            self.assertEqual(black, first["start_frame"] <= f < second["end_frame"] or
                             last["start_frame"] <= f < last["end_frame"], f)
        at, long = hole["start_frame"] / 24.0, (hole["end_frame"] - hole["start_frame"]) / 24.0
        heard = subprocess.run([versions.FFMPEG, "-nostdin", "-hide_banner", "-ss", "%.3f" % (at + 0.1), "-t", "%.3f" % (long - 0.2),
                                "-i", out, "-map", "0:a:0", "-af", "silencedetect=n=-50dB:d=2,volumedetect", "-f", "null", "-"],
                               stderr=subprocess.PIPE, check=True).stderr.decode()
        self.assertNotIn("silence_start", heard)
        self.assertGreater(float(re.search(r"max_volume: (-?[\d.]+)", heard).group(1)), -30)


if __name__ == "__main__":
    unittest.main()
