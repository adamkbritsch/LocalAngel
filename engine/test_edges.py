#!/usr/bin/python3
"""edges.py: where a black screen begins and ends. At 24 frames a second, so a frame is a second's 24th."""
# PARTS 3
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import captions
import dialogue
import edges
import lineword
import pass2
import segmap
import seen as edges_seen
import shotsound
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
        self.assertEqual(self.moved(600, 925), (600, 960))
        self.assertEqual(self.moved(600, 924), (600, 924))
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

    def both(self, *lengths, **kw):
        """How far an edge goes that has shots of these lengths behind it and then a long one: the end, and by mirror the start."""
        cuts = [0]
        for n in lengths:
            cuts.append(cuts[-1] + n)
        off, far = kw.get("off", 0), 3000
        after = [[0, 1000 + cuts[0]]] + [[1000 + a, 1000 + b] for a, b in zip(cuts, cuts[1:])] + [[1000 + cuts[-1], far]]
        end, start = scene("a", 500, 1000 - off), scene("a", far - 1000 + off, far - 500)
        edges.scraps([end], after, RATE)
        edges.scraps([start], [[far - b, far - a] for a, b in reversed(after)], RATE)
        self.assertEqual(end["end_frame"] - 1000, far - 1000 - start["start_frame"], lengths)
        return end["end_frame"] - 1000

    def test_a_shot_under_half_a_second_behind_the_cut_goes_too(self):
        """That is a flash and no shot (decision of 2026-12-29). A longer one stays."""
        self.assertEqual(self.both(30, 11), 41)
        self.assertEqual(self.both(30, 12), 30)
        self.assertEqual(self.both(30, 7, 7, 7, 40), 51, "and so on while they are that short")
        self.assertEqual(self.both(30, 7, 20, 7), 37, "never over a longer one")
        self.assertEqual(self.both(40, 5), 0, "where the edge did not reach the cut nothing behind it is looked at")

    def test_a_flash_that_begins_within_two_and_a_half_seconds_goes_whole(self):
        """Or its last pictures are the flash the rule is there for. So an edge goes under three seconds."""
        self.assertEqual(self.both(30, 11, 11, 7, 11, 11), 70)
        self.assertEqual(self.both(30, 11, 11, 8, 11, 11), 71, "it begins on the limit")
        self.assertEqual(self.both(30, 11, 11, 9, 11, 11), 61, "and this one after it")
        self.assertEqual(self.both(30, 11, 11, 8, 11, off=1), 60, "the old place counts, not the cut")
        # At 23.976 it is 59.94 pictures, and there are only whole ones.
        for far, now in ((60, 65), (61, 61)):
            m = scene("a", 500, 1000)
            edges.scraps([m], [[0, 1000], [1000, 1030], [1030, 1041], [1041, 1052], [1052, 1000 + far],
                               [1000 + far, 1005 + far], [1005 + far, 3000]], "24000/1001")
            self.assertEqual(m["end_frame"] - 1000, now)

    def test_false_shots_of_a_few_pictures_are_gone_over_to_the_real_cut(self):
        """Something that moves fast right before the camera is a cut every few pictures to the detector."""
        m, false = scene("a", 500, 1000), [1030, 1034, 1041, 1046, 1050, 1056, 1061]
        edges.scraps([m], [[0, 1030]] + [list(x) for x in zip(false, false[1:])] + [[1061, 3000]], "24000/1001")
        self.assertEqual(m["end_frame"], 1061)

    def test_an_end_on_a_cut_shows_no_picture_of_the_old_shot(self):
        """A cut that scores over a few pictures is kept at the first of them (shots.dedupe_cuts): right where the black
        begins. Where it ends the new shot begins at the strongest."""
        def ends(end, *scores, **kw):
            m = scene("a", kw.get("start", 300), end)
            self.said = edges.scraps([m], SHOTS, RATE, [[470, 0.1]] + [list(x) for x in scores] + [[960, 7.0], [961, 0.2]])
            return m["start_frame"], m["end_frame"]
        late = (480, 0.9), (481, 9.1), (482, 2.2)
        real = (490, 0.9), (491, 9.1), (492, 2.2)
        self.assertEqual(ends(478, *(late + real)), (300, 491))
        self.assertEqual([(r["edge"], r["was"], r["now"]) for r in self.said], [("end", 478, 491)])
        self.assertEqual(ends(478, (490, 9.1), (491, 2.0)), (300, 490))
        self.assertEqual(ends(478, (490, 0.9), (493, 9.1)), (300, 493))
        self.assertEqual(ends(478, (490, 0.9), (494, 9.1)), (300, 490), "that is another cut")
        self.assertEqual(ends(478, (490, 5.0), (491, 5.0)), (300, 490))
        self.assertEqual(ends(960, start=490), (480, 960), "a cut whose first picture is the strongest")
        self.assertEqual(ends(700, (700, 0.1), (701, 0.4)), (300, 700), "no cut, no matter how the picture moves")
        for end in (490, 491, 492):
            m = scene("a", 300, end)
            edges.scraps([m], [[0, 490], [490, 2400]], RATE, [list(x) for x in ((490, 0.9), (491, 2.0), (492, 9.1))])
            self.assertEqual(m["end_frame"], 492, "also one that was there already, or between the two")

    def test_a_start_stays_at_the_first_picture_of_a_cut(self):
        m = scene("a", 485, 700)
        edges.scraps([m], [[0, 480], [480, 2400]], RATE, [[480, 0.9], [481, 9.1]])
        self.assertEqual((m["start_frame"], m["end_frame"]), (480, 700))

    def test_scores_that_are_none(self):
        for scores in (None, [], [[1]], [None], "x", [["a", 1.0]], [[480, None]], 7):
            m = scene("a", 300, 478)
            edges.scraps([m], SHOTS, RATE, scores)
            self.assertEqual(m["end_frame"], 490, scores)

    def test_an_edge_on_a_cut_between_two_long_shots_stays(self):
        self.assertEqual(self.moved(960, 1500), (960, 1500))
        self.assertEqual(self.said, [])

    def test_the_films_first_and_last_frame(self):
        self.assertEqual(self.moved(0, 100), (0, 100))
        self.assertEqual(self.moved(20, 100), (0, 100))
        self.assertEqual(self.moved(1500, 2399), (1500, 2400))
        self.assertEqual(self.moved(1500, 2400), (1500, 2400))

    def test_what_vidangel_marks_is_kept_beside_it(self):
        self.moved(241, 930)
        self.assertEqual(self.card["vidangel"]["marked"], [241, 930])
        self.assertEqual(segmap.shape_moment("m1", self.card)["vidangel"]["marked"], [241, 930])
        self.assertEqual([(r["edge"], r["was"], r["now"]) for r in self.said], [("start", 241, 240), ("end", 930, 960)])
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


class BeyondTests(unittest.TestCase):
    """C: what was marked is still there in the same shot, right outside a black screen. Shots of 100 s, looks half a
    second (12 frames) apart, twelve at most."""
    SHOTS = [[0, 2400], [2400, 4800], [4800, 7200]]

    def look(self, *moments, **kw):
        """`there`: the frames somebody would say yes to, but not for blood (BloodGoesOnTests). `none`: frames that get no answer."""
        self.moments, self.asked, self.rounds = list(moments), [], 0
        there, none = kw.get("there", ()), kw.get("none", ())

        def ask(asks):
            self.rounds += 1
            self.asked += asks
            if kw.get("why"):
                return {}, kw["why"]
            return dict((a, None if a[0] in none else kw.get("yes", "Yes.") if a[0] in there and a[1] != edges.BLOOD else "No.") for a in asks), ""
        self.said = edges.beyond(self.moments, kw.get("shots", self.SHOTS), RATE, ask, kw.get("scores"), kw.get("never", ()))
        return [(m["start_frame"], m["end_frame"]) for m in self.moments]

    def frames(self):
        return sorted(f for f, _q in self.asked)

    def test_nothing_is_there(self):
        self.assertEqual(self.look(scene("a", 1000, 1200)), [(1000, 1200)])
        self.assertEqual(self.frames(), [963, 975, 987, 999, 1200, 1212, 1224, 1236], "four no in a row end the look in its own shot")
        self.assertNotIn("marked", self.moments[0]["vidangel"])

    def test_the_black_goes_on_to_half_a_second_after_the_last_yes(self):
        self.assertEqual(self.look(scene("a", 1000, 1200), there=range(1200, 1240)), [(1000, 1248)])
        self.assertEqual(self.look(scene("a", 1000, 1200), there=range(960, 1000)), [(952, 1200)])
        self.assertEqual([r["still"] for r in self.said["rows"]], [False])
        self.assertEqual(self.moments[0]["vidangel"]["marked"], [1000, 1200])

    def test_out_of_sight_for_two_seconds_is_not_gone(self):
        """In the shot the mark ends in somebody steps before it, or bends over it, and it is there again."""
        self.assertEqual(self.look(scene("a", 1000, 1200), there=(1200, 1224)), [(1000, 1236)])
        self.assertEqual(self.look(scene("a", 1000, 1200), there=(1236,)), [(1000, 1248)], "three no before the first yes")
        self.assertEqual(self.look(scene("a", 1000, 1200), there=(1200, 1248)), [(1000, 1260)], "and three between two")
        self.assertEqual(self.look(scene("a", 1000, 1200), there=(1200, 1260)), [(1000, 1212)], "four end it")

    def test_six_seconds_and_no_further_and_the_report_counts_it(self):
        self.assertEqual(self.look(scene("a", 1000, 1200), there=range(0, 4800)), [(856, 1344)])
        self.assertEqual(len([a for a in self.asked if a[1] != edges.BLOOD]), 24)
        self.assertEqual([(r["edge"], r["still"]) for r in self.said["rows"]], [("start", True), ("end", True)])

    def test_to_the_cut_and_no_further_where_it_is_not_behind_it(self):
        self.assertEqual(self.look(scene("a", 2450, 4738), there=range(2400, 4800)), [(2400, 4800)])
        self.assertTrue({2387, 2399, 4800, 4812} <= set(self.frames()), "and behind each cut it was looked for")
        self.assertEqual([r["still"] for r in self.said["rows"]], [False, False], "the shot is over: nothing is left of it")

    def test_an_end_that_reaches_the_cut_shows_no_picture_of_the_old_shot(self):
        scores = [[2400, 0.9], [2401, 9.1], [4800, 0.9], [4802, 9.1]]
        self.assertEqual(self.look(scene("a", 2450, 4750), there=range(2400, 4800), scores=scores), [(2400, 4802)])
        self.assertEqual([r["now"] for r in self.said["rows"]], [2400, 4802])
        self.assertEqual(self.look(scene("a", 2600, 4600), there=range(4600, 4610), scores=scores), [(2600, 4612)])

    def test_the_film_begins_and_ends_somewhere(self):
        self.assertEqual(self.look(scene("a", 0, 7200), there=range(0, 7200)), [(0, 7200)])
        self.assertEqual(self.asked, [])

    def test_nobody_asks_about_the_scrap_of_a_shot(self):
        """All of that is black without a question (scraps)."""
        self.look(scene("a", 2435, 4765), there=range(2400, 4800))
        self.assertEqual(self.frames(), [2387, 2399, 4800, 4812])
        self.look(scene("a", 2436, 4764))
        self.assertEqual(self.frames(), [2387, 2399, 2411, 2423, 2435, 4764, 4776, 4788, 4800, 4812], "a second and a half of its shot is looked at")

    def test_the_scrap_left_by_an_edge_that_went_on_goes_with_it(self):
        """Where it is looked at comes first, the cut after it, and the slot of the list stays beside both."""
        self.look(scene("a", 2600, 4700), there=(4700, 4712, 4724, 4736, 4748, 4760))
        self.assertEqual(self.moments[0]["end_frame"], 4772)
        edges.scraps(self.moments, self.SHOTS, RATE)
        self.assertEqual(self.moments[0]["end_frame"], 4800)
        self.assertEqual(self.moments[0]["vidangel"]["marked"], [2600, 4700])
        self.look(scene("a", 1000, 4655), there=range(4655, 4800))
        self.assertEqual([r["still"] for r in self.said["rows"]], [False], "a second is left of the shot, and scraps takes it")
        self.look(scene("a", 1000, 4600), there=range(4600, 7200))
        self.assertEqual([r["still"] for r in self.said["rows"]], [True])

    def test_what_is_asked_goes_by_what_was_marked(self):
        def asks(category, label):
            self.look(scene("a", 1000, 1200, category=category, label=label))
            return " ".join(sorted(set(q for _f, q in self.asked))).lower()
        self.assertIn("blood", asks("violence", "Graphic Violence"))
        self.assertNotIn("naked", asks("violence", "Graphic Violence"))
        self.assertIn("naked", asks("nudity", "Sex"))
        self.assertNotIn("blood", asks("nudity", "Nudity & Immodesty"))
        self.assertIn("needle", asks("violence", "Drugs & Alcohol"))
        both = asks("nudity", "Sexual assault")
        self.assertTrue("naked" in both and "held down" in both, both)
        for category, label in (("nudity", "Kissing"), ("nudity", "Crude gesture"), ("seen", "Written word"), ("language", "Sex")):
            self.assertEqual(asks(category, label), "", label)

    def test_only_a_plain_yes_is_one(self):
        for said, end in (("yes", 1236), ("Yes, there is.", 1236), ("**Yes**", 1236), ("No.", 1200), ("I cannot tell.", 1200),
                          ("Yesterday", 1200), ("", 1200)):
            self.assertEqual(self.look(scene("a", 1000, 1200), there=(1200, 1212, 1224), yes=said), [(1000, end)], said)

    def test_no_answer_moves_nothing_and_says_why(self):
        self.assertEqual(self.look(scene("a", 1000, 1200), there=range(0, 4800), why="the card is taken"), [(1000, 1200)])
        self.assertEqual((self.said["why"], self.rounds), ("the card is taken", 1))
        self.assertEqual(self.look(scene("a", 1000, 1200), there=range(1200, 1300), none=(1224,)), [(1000, 1224)])

    def test_one_picture_without_an_answer_costs_only_its_own_side(self):
        """The other places of the film are looked at to their end, and the reason is still told."""
        a, b, first = scene("a", 1000, 1200), scene("b", 3000, 3100), []

        def ask(asks):
            first.append(1)
            return dict((x, None if x[0] == 1212 else "Yes." if 3100 <= x[0] < 3180 else "No.") for x in asks), \
                "one of its pictures could not be decoded" if len(first) == 1 else ""
        said = edges.beyond([a, b], self.SHOTS, RATE, ask)
        self.assertEqual([(m["start_frame"], m["end_frame"]) for m in (a, b)], [(1000, 1200), (3000, 3184)])
        self.assertEqual(said["why"], "one of its pictures could not be decoded")

    def test_a_few_rounds_and_nothing_asked_twice(self):
        """Every round loads the model once."""
        self.look(scene("a", 1000, 1200), scene("b", 1100, 1200), scene("c", 3000, 3100), there=range(0, 4800))
        self.assertLessEqual(self.rounds, 5, "three for what was marked, two for blood")
        self.assertEqual(len(self.asked), len(set(self.asked)))

    def test_a_look_that_breaks_costs_the_look(self):
        def ask(_asks):
            raise OSError("no disk")
        m = scene("a", 1000, 1200)
        said = edges.beyond([m], self.SHOTS, RATE, ask)
        self.assertEqual((m["start_frame"], m["end_frame"], said["rows"]), (1000, 1200, []))
        self.assertIn("no disk", said["why"])

    def test_garbage(self):
        for some, shots, rate in ((None, self.SHOTS, RATE), ([None, {}], self.SHOTS, RATE), ([scene("a", 1000, 1200)], None, RATE),
                                  ([scene("a", 1000, 1200)], self.SHOTS, "x")):
            self.assertEqual(edges.beyond(some, shots, rate, None)["rows"], [])


class BloodGoesOnTests(unittest.TestCase):
    """What is still there at the last look, six seconds out, is asked about once more: blood or an open wound alone carries the
    black on, to twelve seconds at most, and the first look without it ends it."""
    SHOTS = BeyondTests.SHOTS
    END, START = [1200 + 12 * k for k in range(12, 24)], [999 - 12 * k for k in range(12, 24)]

    def look(self, *moments, **kw):
        """`there`: the frames with what was marked. `blood`: the frames with blood. `none`: no answer about blood."""
        self.moments, self.asked, self.rounds = list(moments), [], 0
        there, blood, none = kw.get("there", range(0, 7200)), kw.get("blood", ()), kw.get("none", ())

        def ask(asks):
            self.rounds += 1
            self.asked += asks
            of_blood = [a for a in asks if a[1] == edges.BLOOD]
            if of_blood and kw.get("breaks"):
                raise OSError("no disk")
            return dict((a, None if a[1] == edges.BLOOD and a[0] in none else
                         "Yes." if a[0] in (blood if a[1] == edges.BLOOD else there) else "No.") for a in asks), ""
        self.said = edges.beyond(self.moments, kw.get("shots", self.SHOTS), RATE, ask, kw.get("scores"), kw.get("never", ()))
        return [(m["start_frame"], m["end_frame"]) for m in self.moments]

    def of_blood(self):
        return sorted(f for f, q in self.asked if q == edges.BLOOD)

    def test_it_goes_on_until_the_first_look_without_blood(self):
        self.assertEqual(self.look(scene("a", 1000, 1200), there=range(1200, 4800), blood=range(1200, 1392)), [(1000, 1392)])
        self.assertEqual(self.look(scene("a", 1000, 1200), there=range(0, 1000), blood=range(808, 1000)), [(808, 1200)])
        self.assertEqual([(r["edge"], r["blood"]) for r in self.said["rows"]], [("start", 4)])
        self.assertEqual(self.moments[0]["vidangel"]["marked"], [1000, 1200])

    def test_three_looks_without_it_in_a_row_end_it(self):
        """One more than ends the first six seconds: a small face in the dark flickers in the model's eyes."""
        for blood, end in (((1344,), 1356), ((1344, 1368, 1380), 1392), ((1344, 1380), 1392), ((1344, 1392, 1404), 1356), ((1380,), 1344)):
            self.assertEqual(self.look(scene("a", 1000, 1200), there=range(1200, 4800), blood=blood), [(1000, end)], blood)
        self.assertEqual(self.of_blood(), self.END[:3], "and nobody is asked about a fourth")

    def test_the_face_in_the_mirror(self):
        """The real answers about eight stills of Pulp Fiction (frame, second), 2026-12-30. The looks lie two frames beside them; what
        no still tells of counts as a no. Six and a half seconds stayed open with the first no as the end, and the face in them."""
        stills = ((168671, 7035.0, "No."), (168719, 7037.0, "No."), (168767, 7039.0, "No."), (168803, 7040.5, "Yes."),
                  (168827, 7041.5, "No."), (168839, 7042.0, "Yes."), (168851, 7042.5, "Yes."), (168861, 7042.9, "Yes."))
        rate, shots = "24000/1001", [[166000, 168671], [168671, 170275], [170275, 173000]]
        before, after = scene("a", 166848, 168666), scene("b", 169006, 172638)

        def ask(asks):
            return dict(((f, q), next((says for at, _s, says in stills if abs(at - f) <= 3), "No.") if q == edges.BLOOD
                         else "Yes." if 168700 < f < 169006 else "No.") for f, q in asks), ""
        edges.beyond([before, after], shots, rate, ask)
        edges.scraps([before, after], shots, rate)
        self.assertEqual((before["end_frame"], after["start_frame"]), (168671, 168790))
        self.assertLess((after["start_frame"] - before["end_frame"]) * 1001 / 24000.0, 6.0)
        self.assertEqual([(c["start_frame"], c["end_frame"]) for c in edges.joined([before, after], rate)], [(168671, 168790)])

    def test_twelve_seconds_and_no_further(self):
        self.assertEqual(self.look(scene("a", 1000, 1200), blood=range(0, 7200)), [(712, 1488)])
        self.assertEqual(self.of_blood(), sorted(self.END + self.START))
        self.assertEqual([(r["edge"], r["still"], r["blood"]) for r in self.said["rows"]], [("start", True, 12), ("end", True, 12)])

    def test_a_weapon_alone_ends_at_six_seconds(self):
        self.assertEqual(self.look(scene("a", 1000, 1200)), [(856, 1344)])
        self.assertTrue(all(a[1] != edges.BLOOD or a[0] in self.END + self.START for a in self.asked))
        self.assertEqual([(r["still"], r["blood"]) for r in self.said["rows"]], [(True, 0), (True, 0)])

    def test_nobody_is_asked_where_it_was_over_before(self):
        self.look(scene("a", 1000, 1200), there=range(1200, 1330), blood=range(0, 7200))
        self.assertEqual(self.of_blood(), [])

    def test_to_the_cut_where_it_is_not_behind_it(self):
        shots = [[0, 1416], [1416, 7200]]                        # nine seconds after the mark
        self.assertEqual(self.look(scene("a", 1000, 1200), there=range(1200, 7200), blood=range(0, 1416), shots=shots), [(1000, 1416)])
        self.assertEqual(self.of_blood(), self.END)
        shots = [[0, 784], [784, 7200]]                          # and before it
        self.assertEqual(self.look(scene("a", 1000, 1200), there=range(0, 1000), blood=range(784, 7200), shots=shots), [(784, 1200)])
        self.assertEqual(self.of_blood(), sorted(self.START))

    def test_an_end_that_reaches_the_cut_shows_no_picture_of_the_old_shot(self):
        self.assertEqual(self.look(scene("a", 1000, 1200), there=range(1200, 7200), blood=range(0, 1416), shots=[[0, 1416], [1416, 7200]],
                                   scores=[[1416, 0.9], [1418, 9.1]]), [(1000, 1418)])

    def test_only_beside_a_scene_marked_for_somebody_hurt(self):
        """Blood is not what a naked body or a needle is marked for: those end at six seconds. An assault is marked for both."""
        for category, label, most in (("nudity", "Sex", 6), ("nudity", "Female Nudity", 6), ("violence", "Drugs & Alcohol", 6),
                                      ("sexual", edges.vidangel.ASSAULT_LABEL, 12), ("violence", "Gore", 12)):
            far = most * 24
            self.assertEqual(self.look(scene("a", 1000, 1200, category=category, label=label), blood=range(0, 7200)),
                             [(1000 - far, 1200 + far)], label)
            self.assertEqual(self.of_blood(), sorted(self.END + self.START) if most == 12 else [], label)

    def test_the_question_names_blood_and_no_weapon(self):
        self.assertIn("blood", edges.BLOOD)
        for word in ("weapon", "threat", "held", "body", "naked", "needle", "dead"):
            self.assertNotIn(word, edges.BLOOD)

    def test_a_look_without_an_answer_ends_it_where_it_was(self):
        self.assertEqual(self.look(scene("a", 1000, 1200), there=range(1200, 7200), blood=range(0, 7200), none=(1368,)), [(1000, 1368)])
        self.assertEqual(self.look(scene("a", 1000, 1200), there=range(1200, 7200), none=self.END), [(1000, 1344)])

    def test_looks_that_break_cost_only_themselves(self):
        self.assertEqual(self.look(scene("a", 1000, 1200), blood=range(0, 7200), breaks=True), [(856, 1344)])
        self.assertIn("no disk", self.said["why"])

    def test_where_somebody_young_is_nobody_looks_and_it_ends_at_six_seconds(self):
        self.assertEqual(self.look(scene("a", 1000, 1200), blood=range(0, 7200), never=[(800, 1400)]), [(856, 1344)])
        self.assertEqual(self.asked, [])

    def test_frames_nobody_may_look_at_are_black_and_not_asked(self):
        """The look comes from outside to where nobody looks, and the last one before said yes: in doubt it is black."""
        self.assertEqual(self.look(scene("a", 1000, 1200), there=range(1200, 7200), blood=range(1344, 1400), never=[(1392, 1500)]), [(1000, 1488)])
        self.assertEqual(self.of_blood(), [f for f in self.END if f < 1392])
        self.assertEqual(self.look(scene("a", 1000, 1200), there=range(1200, 7200), blood=(1344,), never=[(1392, 1500)]), [(1000, 1356)])
        self.assertEqual(self.look(scene("a", 1000, 1200), there=range(1200, 7200), blood=(1344, 1356), never=[(1380, 1500)]), [(1000, 1368)],
                         "a no right before it: nothing speaks for blood there")
        self.assertEqual(self.look(scene("a", 1000, 1200), there=range(1200, 7200), blood=(1344, 1404), never=[(1368, 1392)]), [(1000, 1416)])

    def test_as_far_as_it_may_go_two_scenes_may_be_one_black_screen(self):
        """`unlooked` asks scenes together that `joined` could make one of: each may now go twelve seconds towards the other."""
        body = scene("a", 1000, 1200, category="nudity", label="Sex")
        body["vidangel"]["tags"] = [1]
        far = 1200 + int((edges.slotfit.SLOT_S + 2 * (edges.BLOOD_S + edges.FLASHES_S + edges.FLASH_S)) * 24) - 1
        other = scene("b", far, far + 100, category="nudity", label="Sex")
        other["vidangel"]["tags"] = [2]
        rows = [NobodyLooksTests.row(1, 0, 6, "A girl is on a bed."), NobodyLooksTests.row(2, 0, 6, "A couple is on a bed.")]
        for r in rows:
            r.pop("local_start", None)
        self.assertTrue(edges.no_look(edges.unlooked([body, other], rows, RATE), far + 50))

    def test_a_few_rounds_more_and_nothing_asked_twice(self):
        self.look(scene("a", 1000, 1200), scene("b", 1100, 1200), scene("c", 3000, 3100), blood=range(0, 7200))
        self.assertLessEqual(self.rounds, 5)
        self.assertEqual(len(self.asked), len(set(self.asked)))

    def test_the_scan_says_how_many_went_on(self):
        self.look(scene("a", 1000, 1200), there=range(1200, 7200), blood=range(1200, 1392))
        self.assertIn("1 of them on for blood", edges.line([], [], RATE, self.said))


class BehindTheCutTests(unittest.TestCase):
    """The look goes on behind one cut: the shot that would be the first one seen beside the black screen is asked too, about what
    the level hides of it. (The Blacklist, 2026-12-30: a man's bloody face for seven seconds at G, between two black screens.)"""
    SHOTS = BeyondTests.SHOTS

    def look(self, *moments, **kw):
        """`there`: the frames that get a yes, whatever is asked. `never`, `tier`, `shots`, `scores`: as beyond has them."""
        self.moments, self.asked = list(moments), []

        def ask(asks):
            self.asked += asks
            return dict((a, "Yes." if a[0] in kw.get("there", ()) else "No.") for a in asks), ""
        self.said = edges.beyond(self.moments, kw.get("shots", self.SHOTS), RATE, ask, kw.get("scores"), kw.get("never", ()), kw.get("tier", "G"))
        return [(m["start_frame"], m["end_frame"]) for m in self.moments]

    def frames(self):
        return sorted(set(f for f, _q in self.asked))

    def test_nothing_is_there(self):
        self.assertEqual(self.look(scene("a", 2400, 4800)), [(2400, 4800)])
        self.assertEqual(self.frames(), [2387, 2399, 4800, 4812])
        self.assertNotIn("marked", self.moments[0]["vidangel"])

    def test_the_black_goes_on_in_that_shot(self):
        self.assertEqual(self.look(scene("a", 2400, 4800), there=range(4800, 4850)), [(2400, 4860)])
        self.assertEqual(self.look(scene("a", 2400, 4800), there=range(2360, 2400)), [(2352, 4800)])
        self.assertEqual(self.moments[0]["vidangel"]["marked"], [2400, 4800])
        self.assertEqual([(r["edge"], r["behind"]) for r in self.said["rows"]], [("start", True)])
        self.look(scene("a", 2600, 4600), there=range(4600, 4640))
        self.assertEqual([r["behind"] for r in self.said["rows"]], [False])

    def test_over_the_next_cuts_while_it_is_there(self):
        shots = [[0, 1000], [1000, 1040], [1040, 1100], [1100, 1160], [1160, 1220], [1220, 4800]]
        self.assertEqual(self.look(sex("a", 1100, 1160), there=range(0, 4800), shots=shots), [(964, 1304)], "six seconds at most on either side")
        self.assertEqual(self.look(scene("a", 1100, 1160), there=range(0, 4800), shots=shots), [(820, 1448)], "twelve for blood")
        self.assertEqual(self.look(scene("a", 1100, 1160), there=range(1160, 1230), shots=shots), [(1100, 1232)])
        self.assertEqual([(r["edge"], r["behind"]) for r in self.said["rows"]], [("end", True)])

    def test_nobody_looks_behind_a_shot_it_is_not_in(self):
        shots = [[0, 1100], [1100, 1160], [1160, 1220], [1220, 4800]]
        self.assertEqual(self.look(scene("a", 1100, 1160), there=range(1220, 4800), shots=shots), [(1100, 1160)])
        self.assertTrue(all(f < 1220 for f in self.frames()), self.frames())

    def test_a_shot_nobody_may_look_at_ends_it_there(self):
        """The one before it is still looked at."""
        shots = [[0, 1100], [1100, 1160], [1160, 1220], [1220, 1290], [1290, 4800]]
        self.assertEqual(self.look(scene("a", 1100, 1160), there=range(1160, 4800), shots=shots, never=[(1262, 1290)]), [(1100, 1220)])
        self.assertTrue(all(f < 1220 for f in self.frames()), self.frames())

    def test_once_it_was_seen_two_seconds_without_it_end_it(self):
        """Behind a cut two "no" are enough where nothing was found before."""
        self.assertEqual(self.look(scene("a", 2400, 4800), there=(4800, 4848)), [(2400, 4860)])
        self.assertEqual(self.look(scene("a", 2400, 4800), there=(4800, 4860)), [(2400, 4812)])
        self.assertEqual(self.look(scene("a", 2400, 4800), there=(4824,)), [(2400, 4800)])

    def test_behind_a_second_cut_only_much_of_it_counts(self):
        """Small cuts on her forehead would have carried the black on through a talk of thirteen seconds at G."""
        shots = [[0, 1100], [1100, 1160], [1160, 1220], [1220, 4800]]
        for tier, second in (("G", False), ("PG", False), ("PG-13", True)):
            self.look(scene("a", 1100, 1160), there=range(1160, 4800), shots=shots, tier=tier)
            asks = dict((f, q) for f, q in self.asked if f >= 1160)
            self.assertEqual("a lot of blood" in asks[1160], second, tier)
            self.assertIn("a lot of blood", asks[1220], tier)
            self.assertEqual(asks[1304], edges.MUCH_BLOOD, tier)
            self.look(scene("a", 1100, 1160), there=range(1160, 4800), shots=[[0, 1100], [1100, 1160], [1160, 4800]], tier=tier)
            asks = dict((f, q) for f, q in self.asked if f >= 1160)
            self.assertEqual(asks[1304], edges.MUCH_BLOOD if second else edges.BLOOD, tier)

    def test_the_face_she_bends_over(self):
        """The Blacklist, 0:29:43 (2026-12-30), the real shots. The first eight answers are the model's: she bends over him, then he turns
        into the shadow. Two "no" had ended the look, and his bloody face was seen for eight seconds."""
        rate, shots = "24000/1001", [[42200, 42725], [42725, 42812], [42812, 42874], [42874, 42956], [42956, 43500]]
        no = (42764, 42776, 42812, 42824)
        for tier in ("G", "PG", "PG-13"):
            m = scene("a", 42300, 42764)
            edges.beyond([m], shots, rate, lambda asks: (dict((a, "No." if a[0] in no or not 42764 <= a[0] < 42956 else "Yes.") for a in asks), ""), tier=tier)
            self.assertEqual((m["start_frame"], m["end_frame"]), (42300, 42956), tier)

    def test_the_carpet_behind_the_pen(self):
        """The Blacklist, 0:31:50 (2026-12-31), the real shots and the model's answers: blood on a door, then on a carpet, right behind
        the cut. At PG it was seen for three seconds."""
        rate, shots = "24000/1001", [[45449, 45774], [45774, 45806], [45806, 45839], [45839, 45869], [45869, 45880], [45880, 45923], [45923, 46145]]
        for tier, end in (("G", 45880), ("PG", 45880), ("PG-13", 45806)):
            m = scene("a", 45560, 45785)
            edges.beyond([m], shots, rate, lambda asks: (dict((a, "Yes." if a[0] in (45818, 45830) and "a lot of" not in a[1] else "No.")
                                                              for a in asks), ""), tier=tier)
            edges.scraps([m], shots, rate)
            self.assertEqual((m["start_frame"], m["end_frame"]), (45560, end), tier)

    def test_behind_what_scraps_takes(self):
        """The scrap of the shot, and a whole one under half a second behind it, are black anyway: asked is the first that is seen."""
        shots = [[0, 1000], [1000, 1220], [1220, 1230], [1230, 4800]]
        self.look(scene("a", 1010, 1200), shots=shots)
        self.assertEqual(self.frames(), [987, 999, 1230, 1242])
        self.assertEqual(self.look(scene("a", 1010, 1200), there=(1230,), shots=shots), [(1010, 1242)])
        self.look(scene("a", 1000, 1220), shots=[[0, 1220], [1220, 4800]], scores=[[1220, 0.9], [1222, 9.1]])
        self.assertEqual([f for f in self.frames() if f >= 1220], [1222, 1234], "the new shot's first whole picture")

    def test_from_inside_a_shot_over_its_cut(self):
        """Two seconds of its shot are left, and it is there to the cut and behind it."""
        self.assertEqual(self.look(scene("a", 1000, 4752), there=range(4752, 4830)), [(1000, 4836)])
        self.assertEqual(self.look(scene("a", 1000, 4752), there=range(4800, 4830)), [(1000, 4752)], "it was over before the cut")

    def test_six_seconds_from_the_edge_and_twelve_for_blood(self):
        self.assertEqual(self.look(sex("a", 2400, 4800), there=range(0, 7200)), [(2256, 4944)])
        self.assertEqual(self.look(scene("a", 2400, 4800), there=range(0, 7200)), [(2112, 5088)])
        self.assertEqual(self.look(sex("a", 1000, 4752), there=range(4752, 7200)), [(1000, 4896)])

    def test_what_is_asked_goes_by_the_level(self):
        def asks(tier, category="violence", label="Graphic Violence"):
            self.look(scene("a", 2400, 4800, category=category, label=label), tier=tier)
            (q,) = set(q for _f, q in self.asked) or ("",)
            return q.lower()
        for tier in ("G", "PG", "PG-13", None):
            q = asks(tier)
            self.assertTrue("blood" in q and "wound" in q and "dead" in q, q)
            self.assertEqual("a lot of blood" in q, tier == "PG-13", (tier, q))
            for word in ("weapon", "being hit", "held down"):
                self.assertNotIn(word, q, "what goes on there the list has marked itself")
            self.assertIn("naked", asks(tier, "nudity", "Sex"))
            self.assertIn("needle", asks(tier, "violence", "Drugs & Alcohol"))
            both = asks(tier, "nudity", "Sexual assault")
            self.assertTrue("naked" in both and "wound" in both and "held down" not in both, both)
            for category, label in (("nudity", "Kissing"), ("nudity", "Crude gesture"), ("seen", "Written word")):
                self.assertEqual(asks(tier, category, label), "", label)

    def test_a_list_on_another_rating_is_measured_by_that_one(self):
        for tier, own, much in (("PG-13", "PG", False), ("PG-13", None, True), ("G", "PG-13", True), ("PG", "PG-13", True)):
            m = scene("a", 2400, 4800)
            if own:
                m["level"] = own
            self.look(m, tier=tier)
            self.assertEqual({"a lot of blood" in q.lower() for _f, q in self.asked}, {much}, (tier, own))

    def test_in_the_same_shot_everything_is_asked_at_every_level(self):
        for tier in ("G", "PG", "PG-13"):
            self.look(scene("a", 1000, 1200), tier=tier)
            self.assertEqual(set(q for _f, q in self.asked), {edges.looked_for(scene("a", 1000, 1200))})

    def test_a_shot_nobody_may_look_at_stays_as_it_is(self):
        self.assertEqual(self.look(scene("a", 2400, 4800), there=range(0, 7200), never=[(4850, 5000)]), [(2112, 4800)])
        self.assertTrue(all(f < 2400 for f in self.frames()), self.frames())
        self.assertEqual(self.look(sex("a", 2400, 4800), never=[(2256, 4944)]), [(2400, 4800)])
        self.assertEqual(self.asked, [])

    def test_the_blacklist(self):
        """0:28:58 to 0:29:16, the real frames. The mark ends a scrap before a cut; the man's face is in the shot behind it, and with that
        shot the hole to the next black screen is under a slot."""
        rate = "24000/1001"
        shots = [[41773, 41804], [41804, 41814], [41814, 41886], [41886, 41918], [41918, 41982], [41982, 42010], [42010, 42038], [42038, 42086],
                 [42086, 42131], [42131, 42171], [42171, 42764], [42764, 43000]]
        leg, face = scene("a", 41780, 41900), scene("b", 42108, 42764)

        def ask(asks):
            return dict((a, "Yes." if 41918 <= a[0] < 41982 else "No.") for a in asks), ""
        edges.beyond([leg, face], shots, rate, ask, tier="G")
        edges.scraps([leg, face], shots, rate)
        self.assertEqual(leg["end_frame"], 42010, "the shot of his face, and the next one, a scrap")
        self.assertEqual(face["start_frame"], 42086)
        self.assertEqual([(c["start_frame"], c["end_frame"]) for c in edges.joined([leg, face], rate)], [(42010, 42086)])

    def test_the_scan_says_how_many(self):
        self.look(scene("a", 2400, 4800), there=range(4800, 4850))
        self.assertIn("1 of them behind a cut", edges.line([], [], RATE, self.said))


class NobodyLooksTests(unittest.TestCase):
    """No still is taken of a scene of a body with somebody young in it, nor of the abuse of a child, nor of the six seconds on
    either side of one. What is right beside it is black without a look."""
    SHOTS = BeyondTests.SHOTS
    look, frames = BeyondTests.look, BeyondTests.frames

    @staticmethod
    def row(tid, lo, hi, says, category="nudity", leaf="Sex"):
        return {"tag_id": tid, "category": category, "leaf": leaf, "description": says, "va_start": lo, "va_end": hi,
                "local_start": lo, "local_end": hi}

    def test_which_frames_nobody_looks_at(self):
        m = scene("a", 1000, 1200, category="nudity", label="Sex")
        rows = [self.row("a", 41.7, 50.0, "A teenager undresses.")]
        ((a, b),) = edges.unlooked([m], rows, RATE)
        self.assertTrue(a <= 1000 - 144 and b >= 1200 + 144, (a, b))
        self.assertEqual(edges.unlooked([m], [self.row("a", 41.7, 50.0, "Somebody undresses.")], RATE), [])

    def test_a_scene_that_is_switched_off_counts_as_well(self):
        """It is no black screen then, and still nobody takes a still of it."""
        self.assertEqual(edges.unlooked([], [self.row("a", 50.0, 55.0, "A teenager undresses.")], RATE), [(1200 - 144, 1320 + 144)])

    def test_the_abuse_of_a_child_counts(self):
        for says, counts in (("A man beats a child.", True), ("A man beats another man.", False)):
            rows = [self.row("a", 50.0, 55.0, says, "violence", "Graphic Violence")]
            self.assertEqual(bool(edges.unlooked([scene("a", 1200, 1320)], rows, RATE)), counts, says)

    def test_where_nobody_can_say_who_is_in_it_a_scene_of_a_body_counts(self):
        body, fight = sex("a", 1000, 1200), scene("b", 3000, 3100)
        rows = [self.row("a", 41.7, 50.0, ""), self.row("b", 125.0, 129.0, "", "violence", "Graphic Violence")]
        self.assertEqual(edges.unlooked([body, fight], rows, RATE), [(856, 1344)], "nobody wrote what is in it")
        with mock.patch.object(edges.told, "young", side_effect=ValueError("broken")):
            self.assertEqual(edges.unlooked([body, fight], [], RATE), [(856, 1344)])
            with mock.patch.object(edges.told, "_of_a_body", side_effect=ValueError("broken")):
                never = edges.unlooked([body, fight], [], RATE)
        self.assertTrue(edges.no_look(never, 1100) and edges.no_look(never, 3050))

    def test_named_in_another_sentence_or_another_entry_of_the_same_time(self):
        body, fight = sex("a", 1000, 1200), scene("b", 1150, 1400)
        for one, other in (("A teenager is in a room. She undresses.", "Somebody shouts."), ("Somebody undresses.", "A teenager shouts.")):
            rows = [self.row("a", 41.7, 50.0, one), self.row("b", 48.0, 58.3, other, "violence", "Graphic Violence")]
            self.assertEqual(edges.unlooked([body, fight], rows, RATE), [(856, 1544)], (one, other))

    def test_the_scenes_that_are_joined_with_it_count_with_the_hole(self):
        """Less than a slot apart they are one black screen, so they are asked about together, as describe does."""
        body = sex("a", 1000, 1200)
        rows = [self.row("a", 41.7, 50.0, "A teenager undresses."), self.row("b", 55.0, 60.0, "Somebody is hit.", "violence", "Graphic Violence")]
        self.assertEqual(edges.unlooked([scene("b", 1340, 1440), body], rows, RATE), [(856, 1584)])

    def test_a_scene_that_only_comes_near_when_the_edges_move_counts_too(self):
        """Two edges may go towards each other, twelve seconds each by the look and three by the scraps, before it is asked
        whether the two are one."""
        rows = [self.row("a", 41.7, 50.0, "A teenager is hit.", "violence", "Graphic Violence"), self.row("b", 60.0, 66.0, "Somebody undresses.")]
        one = scene("a", 1000, 1200)
        for later in (240, 575, 863):
            self.assertEqual(edges.unlooked([one, sex("b", 1200 + later, 1344 + later)], rows, RATE), [(856, 1488 + later)], later)
        self.assertEqual(edges.unlooked([one, sex("b", 2064, 2208)], rows, RATE), [])

    def test_the_abuse_of_a_child_counts_when_nobody_can_say_who_is_young(self):
        rows = [self.row("a", 41.7, 50.0, "A man beats a small child.", "violence", "Graphic Violence")]
        with mock.patch.object(edges.told, "young", side_effect=ValueError("broken")):
            self.assertEqual(edges.unlooked([scene("a", 1000, 1200)], rows, RATE), [(856, 1344)])

    def test_the_black_goes_on_for_six_seconds_without_a_look(self):
        self.assertEqual(self.look(sex("a", 1000, 1200), never=[(856, 1344)]), [(856, 1344)])
        self.assertEqual((self.asked, self.said["looks"]), ([], 0))
        self.assertEqual([(r["edge"], r["still"], r["unlooked"]) for r in self.said["rows"]], [("start", False, True), ("end", False, True)])
        self.assertEqual(self.moments[0]["vidangel"]["marked"], [1000, 1200])

    def test_and_never_past_a_cut(self):
        self.assertEqual(self.look(sex("a", 2450, 4738), never=[(2306, 4882)]), [(2400, 4800)])
        self.assertEqual(self.asked, [])

    def test_a_kiss_and_a_gesture_too(self):
        for label in ("Kissing", "Crude gesture"):
            m = scene("a", 1000, 1200, category="nudity", label=label)
            self.assertEqual(self.look(m, never=[(856, 1344)]), [(856, 1344)], label)
            self.assertEqual(self.asked, [])

    def test_another_scene_whose_look_would_reach_one(self):
        """The violence ends four seconds before it: its end is black without a look, its start is looked at like any other."""
        self.assertEqual(self.look(scene("a", 600, 904), never=[(856, 1344)]), [(600, 1048)])
        self.assertTrue(self.frames() and max(self.frames()) < 600, self.frames())

    def test_a_written_word_is_left_alone(self):
        self.assertEqual(self.look(scene("a", 1000, 1200, category="seen", label="Written word"), never=[(856, 1344)]), [(1000, 1200)])

    def test_the_others_are_looked_at_as_before(self):
        self.look(scene("a", 1000, 1200), sex("b", 3000, 3100), there=range(1200, 1240), never=[(2856, 3244)])
        self.assertEqual([(m["start_frame"], m["end_frame"]) for m in self.moments], [(1000, 1248), (2856, 3244)])
        self.assertTrue(self.frames() and max(self.frames()) < 1400)

    def test_without_the_model_it_is_black_all_the_same(self):
        self.assertEqual(self.look(sex("a", 1000, 1200), scene("b", 3000, 3100), never=[(856, 1344)], why="the card is taken"),
                         [(856, 1344), (3000, 3100)])

    def test_the_scan_says_so(self):
        self.look(sex("a", 1000, 1200), never=[(856, 1344)])
        self.assertIn("2 edge(s) went on without a look", edges.line([], [], RATE, self.said))

    def test_the_piece_between_two_black_screens_is_asked_through_its_two_scenes(self):
        """A finished map has the pieces of `joined` in it. They answer no entry, and that is no scene nobody described."""
        def scene(name, tag, a, b):
            return {"id": name, "category": "nudity", "label": "Immodesty", "start_frame": a, "end_frame": b, "decision": "blackout", "vidangel": {"tags": [tag]}}

        def row(tag, a, b, said):
            return {"tag_id": tag, "category": "nudity", "leaf": "Immodesty", "description": said, "va_start": a / 24.0, "va_end": b / 24.0,
                    "local_start": a / 24.0, "local_end": b / 24.0}
        one, two = scene("m1", 1, 2400, 2544), scene("m2", 2, 2592, 2736)
        piece = dict(scene("m3", 0, 2544, 2592), vidangel={"tags": [], "between": ["m1", "m2"], "confirmed": True})
        grown = [row(1, 2400, 2544, "A man takes his shirt off."), row(2, 2592, 2736, "A woman takes her coat off.")]
        self.assertEqual(edges.unlooked([one, piece, two], grown, "24/1"), [])
        self.assertEqual(edges.unlooked([one, piece, two], [grown[0], row(2, 2592, 2736, "A teenage girl undresses.")], "24/1"), [(2256, 2880)])
        self.assertEqual(edges.unlooked([one, piece], grown, "24/1"), [(2256, 2736)])       # one of its two is not here: nobody can say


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

    def sound(self, *moments, **sm):
        """The rows of what is given another sound that reach into the hole from 200 to 300."""
        self.holes(*moments)
        rows = pass2.remade_scenes(dict({"moments": self.moments + self.cards, "no_shots": False}, **sm), RATE)
        return [r for r in rows if r[0] < 300 / 24.0 and r[1] > 200 / 24.0]

    def test_the_sound_in_the_hole_is_the_films_own(self):
        """Where only one of the two is silent it is heard, and between scenes that are not violent nothing in it changes."""
        bare = lambda mid, lo, hi, how: scene(mid, lo, hi, how, "nudity", "Nudity & Immodesty")
        drug = lambda mid, lo, hi, how: scene(mid, lo, hi, how, label="Drugs & Alcohol")
        for a, b in (("blackout", "blackout"), ("blackout+mute", "blackout"), ("blackout", "blackout+mute")):
            for one, other in ((bare, bare), (bare, drug), (drug, bare), (drug, drug)):
                self.assertEqual(self.holes(one("a", 100, 200, a), other("b", 300, 400, b)), [(200, 300, "blackout")])
                self.assertEqual(self.sound(one("a", 100, 200, a), other("b", 300, 400, b)), [], (a, b))
                self.assertFalse([s for s in pass2.silent_frames({"moments": self.moments + self.cards}) if s[0] < 300 and s[1] > 200])

    def test_beside_a_violent_scene_its_sound_is_a_violent_scenes(self):
        """On either side (decided 2026-12-29): a shot or a scream in it would be heard as it is, behind black."""
        kiss = lambda mid, lo, hi: scene(mid, lo, hi, category="nudity", label="Kissing")
        s = lambda *frames: tuple(f / 24.0 for f in frames)
        self.assertEqual(self.sound(scene("a", 100, 200), scene("b", 300, 400)), [s(100, 400) + ("violent",)])
        self.assertEqual(self.sound(scene("a", 100, 200), kiss("b", 300, 400)), [s(100, 300) + ("violent",)])
        self.assertEqual(self.sound(kiss("a", 100, 200), scene("b", 300, 400)), [s(200, 400) + ("violent",)])
        # The more delicate of two that end together gives the name, and the violent one still counts.
        self.assertEqual(self.sound(kiss("a", 100, 200), scene("v", 150, 200), kiss("b", 300, 400)), [s(150, 300) + ("violent",)])
        self.assertEqual(self.cards[0]["label"], "Kissing")
        self.assertEqual(self.sound(scene("a", 100, 200), sex("b", 300, 400))[0], s(100, 300) + ("violent",))

    def test_a_violent_scene_that_ends_less_than_a_slot_before_it_counts(self):
        """Drive 1:05:17: a violent scene and a nude one lie over each other, and the violent one is over 5.6 s earlier. The
        times of the list are no finer than that."""
        bare = lambda lo, hi: scene("n%d" % lo, lo, hi, category="nudity", label="Nudity & Immodesty")
        for end, counts in ((57, True), (56, False)):
            self.assertEqual(bool(self.sound(bare(10, 200), scene("v", 10, end), bare(300, 900))), counts, end)
        for start, counts in ((443, True), (444, False)):
            self.assertEqual(bool(self.sound(bare(10, 200), bare(300, 900), scene("v", start, 900))), counts, start)
        self.assertFalse(self.sound(bare(10, 200), scene("v", 100, 200, "doesnt_count"), bare(300, 900)), "left in at this level")

    def test_a_shot_that_is_told_beside_it_is_not_told_of_it(self):
        """Where one is told and none is heard the loudest jump is taken for it (softscene.make): in the hole a door."""
        def told(mid, lo, hi, *said, **more):
            m = scene(mid, lo, hi, **more)
            m["vidangel"]["descriptions"] = list(said)
            return m
        a, b = told("a", 100, 200, "Two people argue."), told("b", 300, 400, "Somebody shoots at a car.")
        (row,) = self.sound(a, b)
        self.assertEqual(row[2:], ("violent", True), "one scene with those beside it, and a shot heard in it is one")
        (hole,) = self.cards
        self.assertEqual((dialogue.goes_off(hole), shotsound.stands_for(hole)), ([], None))
        (row,) = self.sound(a, b, no_shots=True)
        self.assertEqual(row[4], ((300 / 24.0, 400 / 24.0, shotsound.stands_for(b)),))
        # A scene nobody filed is a violent one where its list tells of a shot, and a drink is none there.
        odd = dict(label="Marked scene")
        self.assertTrue(self.sound(told("a", 100, 200, "A guard is shot.", **odd), told("b", 300, 400, **odd)))
        self.assertFalse(self.sound(told("a", 100, 200, "She drinks a shot of rum.", **odd), told("b", 300, 400, **odd)))

    def test_a_silent_one_beside_a_violent_scene(self):
        off = "blackout+mute"
        s = lambda *frames: tuple(f / 24.0 for f in frames)
        drug = scene("a", 100, 200, off, label="Drugs & Alcohol")
        self.assertIn(s(200, 400) + ("violent",), self.sound(drug, scene("b", 300, 400, off)))
        self.assertEqual(self.sound(sex("a", 100, 200), scene("b", 300, 400, off))[0], s(100, 300) + ("sex+violent",))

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
        self.assertEqual(edges.line([], [], RATE, {"rows": [], "looks": 0, "why": ""}), "")

    def test_what_the_look_beside_them_found(self):
        rows = [{"edge": "end", "was": 100, "now": 148, "still": False}, {"edge": "start", "was": 500, "now": 356, "still": True}]
        self.assertEqual(edges.line([], [], RATE, {"rows": rows, "looks": 40, "why": ""}),
                         "40 still(s) beside them looked at: 2 went on (8.0 s), 1 of them still after 6 s")
        self.assertEqual(edges.line([], [], RATE, {"rows": [], "looks": 40, "why": ""}), "40 still(s) beside them looked at: 0 went on")
        self.assertEqual(edges.line([], [], RATE, {"rows": [], "looks": 0, "why": "no card"}), "not looked at beside them: no card")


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

    def test_what_is_still_seen_in_the_same_shot_is_black_too(self):
        """The model is asked in the scan. A slot is over at 19 s and what was marked is there for a second more."""
        do = self.drawn("scan")
        do.setUp()
        self.addCleanup(do.doCleanups)
        asked = []

        def model(spec_path, said_path, abort=None, on_progress=None):
            with open(spec_path) as f:
                items = json.load(f)["items"]
            asked.extend(items)
            with open(said_path, "w") as f:
                json.dump({"results": [{"id": i["id"], "text": "Yes." if first <= int(i["id"][:8]) < first + 24 else "No."}
                                       for i in items]}, f)
            return True, said_path
        mark = test_seen.tag(12, 12, "", leaf=0, tid=901, root="Graphic Violence", mapped_to="violence", seen=False)
        with mock.patch.object(do, "model", model):
            first = 10 ** 6
            plain, _report = do.scan(do.tags + [mark])
            (was,) = [m for m in plain["moments"] if m["category"] == "violence"]
            first = was["end_frame"]
            sm, report = do.scan(do.tags + [mark])
        (now,) = [m for m in sm["moments"] if m["category"] == "violence"]
        self.assertEqual((now["start_frame"], now["end_frame"]), (was["start_frame"], first + 24))
        self.assertEqual(now["vidangel"]["marked"], [was["start_frame"], first])
        self.assertEqual([(r["edge"], r["was"], r["now"], r["still"]) for r in report["edges"]["beside"]["rows"]],
                         [("end", first, first + 24, False)])
        self.assertIn("1 went on", report["edges"]["line"])
        self.assertTrue(asked and all("blood" in i["question"] and len(i["images"]) == 1 for i in asked))

    def test_no_still_is_taken_of_a_scene_with_somebody_young(self):
        """From the list to the map: neither for its edges, nor for the sign that hangs in it, nor for the violence beside it."""
        do = self.drawn("scan")
        do.setUp()
        self.addCleanup(do.doCleanups)
        took = []

        def stills(source, frames, *more, **kw):
            took.extend(frames)
            return real(source, frames, *more, **kw)
        real = edges_seen.stills
        fight = test_seen.tag(0, 0, "Somebody hits a man.", leaf=0, tid=902, root="Graphic Violence", mapped_to="violence", seen=False)
        for says, looked in (("Somebody undresses.", True), ("A teenager undresses.", False)):
            del took[:]
            mark = test_seen.tag(48, 48, says, leaf=38, tid=901, root="Sex", mapped_to="nudity", seen=False)
            with mock.patch.object(edges_seen, "stills", stills):
                sm, report = do.scan(do.tags + [mark, fight, do.sign])
            (m,) = [m for m in sm["moments"] if m["category"] == "nudity"]
            lo, hi = (m["vidangel"].get("marked") or [m["start_frame"], m["end_frame"]])
            near = [f for f in took if lo - 144 <= f < hi + 144]
            self.assertEqual(bool(near), looked, (says, near[:5]))
            self.assertTrue(took, "the violence before it is looked at where that is far enough")
        (mark,) = sm["seen"]["marks"]
        black = [(c["start_frame"], c["end_frame"]) for c in sm["moments"] if c["category"] in ("seen", "nudity")]
        self.assertTrue(all(any(a <= f < b for a, b in black) for f in range(mark["first"], mark["last"])), "nobody looked, so all of its time is black")
        self.assertEqual(mark["boxed"], [])

    def test_without_the_model_the_rest_holds_and_the_scan_says_so(self):
        do = self.drawn("scan")
        do.setUp()
        self.addCleanup(do.doCleanups)
        mark = test_seen.tag(48, 48, "", leaf=0, tid=903, root="Graphic Violence", mapped_to="violence", seen=False)
        with mock.patch.object(edges, "scraps", wraps=edges.scraps) as scraps, \
                mock.patch.object(edges, "beyond", wraps=edges.beyond) as beyond:
            sm, report = do.scan(do.tags + [mark], ready=(False, "the model is not in its folder"))
        self.assertTrue(sm["cuts"])
        self.assertEqual((scraps.call_args[0][3], beyond.call_args[0][4]), (sm["cuts"], sm["cuts"]), "each picture's own score")
        (m,) = [m for m in sm["moments"] if m["category"] == "violence"]
        self.assertEqual(m["end_frame"], do.SIGN[1] + 1)
        self.assertIn("the model is not in its folder", report["edges"]["line"])


if __name__ == "__main__":
    unittest.main()
