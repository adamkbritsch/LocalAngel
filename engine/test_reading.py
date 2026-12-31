#!/usr/bin/python3
"""Tests for engine/reading.py, what Trust goes by (2026-12-30). Every sentence here is ours."""
import os
import shutil
import tempfile
import threading
import unittest
from unittest import mock

import cancel
import judge
import lexicon
import plan
import reading

LX = lexicon.Lexicon()
LEVELS = ("G", "PG", "PG-13")


def _tag(tag_id, mapped_to, leaf, root, said, start):
    return {"tag_id": tag_id, "leaf_id": leaf, "leaf": "", "root": root, "mapped_to": mapped_to, "start": start, "end": start + 5,
            "description": said, "type": "visual"}


SHOT = "A man shoots another man."
FILM = [_tag(4, "violence", 14, "Non-graphic Violence", SHOT, 900), _tag(1, "violence", 14, "Non-graphic Violence", SHOT, 100),
        _tag(2, "language", 61, "Profanity", "", 101), _tag(3, "violence", 14, "Non-graphic Violence", "A father beats his son with a belt.", 300),
        _tag(5, "unmapped", 33, "Credits & Extras", "", 5000)]


class ReadingTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)
        mock.patch.object(plan, "_graded", return_value="PG").start()
        mock.patch.object(reading, "MARK", "a reader").start()
        self.addCleanup(mock.patch.stopall)

    def film(self, answers=None, tags=FILM, **k):
        """The film read by somebody who answers this, and what he was given."""
        said = {i: {"stays": s, "why": "Because."} for i, s in (answers or {}).items()}
        with mock.patch.object(reading, "read", return_value=(said, "")) as read:
            got, why = reading.film(tags, LX, folder=self.d, **dict({"of": "a file"}, **k))
        return got, why, read

    def does(self, tags, tier, tag_id):
        return plan.action_for({"groups": {}, "tags": {}, "set": {"violence": "trust"}, "rule": 3}, [t for t in tags if t["tag_id"] == tag_id][0], LX, tier)

    def test_the_reader_is_given_the_whole_list_in_the_order_it_is_on_the_screen(self):
        parts = self.film()[2].call_args[0][0]
        self.assertEqual([p["id"] for p in parts], ["1", "2", "3", "4"], "and not what no filter is for")
        self.assertEqual([p["kind"] for p in parts], ["scene", "word", "scene", "scene"])
        self.assertEqual(parts[0], {"id": "1", "start": 100, "end": 105, "heading": "Non-graphic Violence", "kind": "scene", "asked": True, "said": SHOT, "hard": [], "alone": "PG", "cause": "shot", "of": "violence", "because": judge.stays(FILM[1])[1]})
        self.assertTrue(parts[0]["because"].startswith("Shot"), "one sentence why, for a person")
        self.assertEqual(parts[1]["because"], "", "a word goes by the level's own table")
        self.assertTrue(parts[2]["because"].startswith("Never left in"), "and what a hard rule holds says which")
        self.assertEqual([p["asked"] for p in parts], [True, False, True, True], "a word tells what is going on")
        self.assertTrue(parts[1]["said"], "a word says which one it is")
        self.assertTrue(parts[2]["hard"])
        self.assertIsNone(parts[2]["alone"])

    def test_the_same_sentence_is_kept_at_one_place_and_filtered_at_another(self):
        got, _why, _read = self.film({"1": "PG", "4": None})
        self.assertEqual([self.does(got, l, 1) for l in LEVELS], ["filter", "keep", "keep"])
        self.assertEqual([self.does(got, l, 4) for l in LEVELS], ["filter"] * 3)
        self.assertEqual([self.does(FILM, "PG", n) for n in (1, 4)], ["keep", "keep"], "by the sentence alone they are one")

    def test_it_may_be_stricter_as_it_likes_and_one_step_milder(self):
        for alone, want in (("G", ["G", "PG", "PG-13", None]), ("PG", ["G", "PG", "PG-13", None]),
                            ("PG-13", ["PG", "PG", "PG-13", None]), (None, ["PG-13", "PG-13", "PG-13", None])):
            self.assertEqual([reading.limited(s, alone) for s in ("G", "PG", "PG-13", None)], want, alone)
        self.assertEqual([reading.limited(s, None, ("child",)) for s in ("G", "PG-13")], [None, None])
        self.assertIsNone(reading.limited("fine", "G"), "no answer at all")

    def test_no_reading_moves_what_a_hard_rule_filters(self):
        got, _why, _read = self.film({str(n): "G" for n in range(6)})
        self.assertEqual([self.does(got, l, 3) for l in LEVELS], ["filter"] * 3)
        loose = [dict(t, read={"stays": "G", "why": ""}) for t in FILM]
        self.assertEqual([self.does(loose, l, 3) for l in LEVELS], ["filter"] * 3, "nor one that was not limited")

    def test_an_entry_without_an_answer_is_filtered(self):
        got, _why, _read = self.film({"1": "PG"})
        self.assertEqual([self.does(got, "PG-13", n) for n in (1, 4)], ["keep", "filter"])
        for odd in ({"4": "yes"}, {"4": {}}, {"4": None}):
            tags = reading.attached(FILM, odd, LX)
            self.assertEqual(self.does(tags, "PG-13", 4), "filter", odd)

    def test_what_the_reader_is_not_asked_about_goes_by_its_own_sentence(self):
        """A kiss and a swear word on Trust by hand: nobody answers for them, and that is no doubt."""
        kiss = _tag(9, "nudity", 13, "Kissing", "Two people kiss.", 400)
        with mock.patch.object(reading, "read", return_value=({"9": {"stays": None}, "2": {"stays": None}}, "")):
            got, _why = reading.film(FILM + [kiss], LX, folder=self.d)
        self.assertEqual([t["tag_id"] for t in got if "read" in t], [4, 1, 3])
        for t in (kiss, FILM[2]):
            for level in LEVELS:
                p = {"groups": {plan.group_of(t)["key"]: "trust"}, "rule": 3}
                self.assertEqual(plan.action_for(p, [x for x in got if x["tag_id"] == t["tag_id"]][0], LX, level), plan.action_for(p, t, LX, level))
        self.assertEqual(plan.action_for({"groups": {plan.group_of(kiss)["key"]: "trust"}, "rule": 3}, got[-1], LX, "PG"), "keep")

    def test_nothing_that_is_not_on_trust_asks_for_the_reading(self):
        got, _why, _read = self.film()
        for level in LEVELS:
            for p in ({"set": {"trust": False}, "rule": 3}, {"set": {"violence": False}, "rule": 3}, {"set": {"violence": True}, "rule": 3}):
                self.assertEqual([plan.action_for(p, t, LX, level) for t in got], [plan.action_for(p, t, LX, level) for t in FILM], (p, level))

    def test_one_reading_is_kept_and_serves_every_level(self):
        self.assertIsNone(reading.kept(FILM, LX, self.d, "a file"))
        self.film({"1": "PG"})
        got, _why, read = self.film({"1": None})
        read.assert_not_called()
        self.assertEqual([t["read"]["stays"] for t in got if t["tag_id"] == 1], ["PG"])
        self.assertEqual(reading.kept(FILM, LX, self.d, "a file"), got)
        with mock.patch.object(plan, "_graded", return_value="G"):
            self.assertIsNotNone(reading.kept(FILM, LX, self.d, "a file"), "another judge of sentences is another limit, not another list")

    def test_another_file_and_another_reader_are_read_anew(self):
        self.film({"1": "PG"})
        self.assertIsNone(reading.kept(FILM, LX, self.d, "another cut of it"))
        self.assertIsNone(reading.kept(FILM, LX, self.d), "nor for a film nobody named")
        with mock.patch.object(reading, "MARK", "a better one"):
            self.assertIsNone(reading.kept(FILM, LX, self.d, "a file"))

    def test_it_is_kept_entry_by_entry(self):
        """The page's list and the one the scan went by need not be the same to the last entry."""
        self.film({"1": "PG", "3": None, "4": "PG-13"})
        other = [dict(FILM[0], description="Two men shake hands.")] + FILM[1:] + [_tag(8, "violence", 14, "Non-graphic Violence", SHOT, 950)]
        got = reading.kept(other, LX, self.d, "a file")
        self.assertEqual({t["tag_id"]: t["read"]["stays"] for t in got if "read" in t}, {1: "PG", 3: None}, "4 is another entry now, and nobody read 8")
        self.assertIsNone(reading.kept([other[0]], LX, self.d, "a file"), "none of it was read")
        got, _why, read = self.film({"1": "PG"}, tags=FILM[1:])
        read.assert_not_called()
        self.assertEqual([t["tag_id"] for t in got if "read" in t], [1, 3])
        got, _why, read = self.film({"1": "PG-13", "3": None, "4": "PG-13", "8": "PG-13"}, tags=other)
        read.assert_called_once()
        self.assertEqual({t["tag_id"]: t["read"]["stays"] for t in reading.kept(other, LX, self.d, "a file") if "read" in t}, {1: "PG-13", 3: None, 4: "PG-13", 8: "PG-13"})

    def test_a_reading_that_fails_says_why_and_leaves_nothing(self):
        with mock.patch.object(reading, "read", return_value=(None, "no room on the card")):
            self.assertEqual(reading.film(FILM, LX, folder=self.d, of="a file"), (None, "no room on the card"))
        with mock.patch.object(reading, "read", side_effect=OSError("no room on the card")):
            got, why = reading.film(FILM, LX, folder=self.d, of="a file")
        self.assertEqual(why, "no room on the card")
        self.assertEqual([t["read"]["stays"] for t in got if "read" in t], [plan.alone(t, plan.group_of(t), LX) for t in FILM if plan.group_of(t) and plan.read_for(plan.group_of(t))], "each by its sentence")
        self.assertEqual(os.listdir(self.d), [])

    def test_one_that_was_stopped_is_not_kept(self):
        stop = threading.Event()
        with mock.patch.object(reading, "read", side_effect=lambda *a, **k: (stop.set(), ({"1": {"stays": "G"}}, ""))[1]):
            self.assertEqual(reading.film(FILM, LX, folder=self.d, abort=stop), (None, cancel.REASON))
        self.assertEqual(os.listdir(self.d), [])
        with reading._ONE:
            self.assertEqual(reading.film(FILM, LX, folder=self.d, abort=stop), (None, cancel.REASON), "while another is read, too")

    def test_where_nobody_can_look_each_sentence_holds_and_nothing_is_kept(self):
        for look in (None, lambda asks: ({a: None for a in asks}, "the model is not in its folder")):
            got, why = reading.film(FILM, LX, folder=self.d, of="a file", rows=[{"tag_id": 1, "local_start": 100, "local_end": 105}], fps=24.0, look=look)
            self.assertTrue(why)
            for level in LEVELS:
                for n in (1, 3, 4):
                    self.assertEqual(self.does(got, level, n), self.does(FILM, level, n))
        self.assertEqual(os.listdir(self.d), [], "the next scan looks")

    def test_with_nobody_to_read_nothing_is_kept(self):
        with mock.patch.object(reading, "MARK", None):
            self.assertIsNone(reading.kept(FILM, LX, self.d))


class LookedAtTests(unittest.TestCase):
    """What the film's own pictures do to an entry (2026-12-30): how much blood is seen, at most every half second. Ten to thirteen seconds of
    a film with 24 frames a second are the frames 240 to 300, every twelfth."""

    def setUp(self):
        mock.patch.object(plan, "_graded", side_effect=lambda mapped, root, leaf, kind, assault, said: self.graded).start()
        self.addCleanup(mock.patch.stopall)
        self.graded = None

    def read(self, lot=(), little=(), said="A man is shot.", graded=None, leaf=15, root="Graphic Violence", place=(10.0, 13.0), never=(), silent=(), takes=()):
        self.graded, self.asked = graded, []

        def look(asks):
            self.asked.append([f for f, _q in asks])
            self.question = asks[0][1]
            return {(f, q): None if f in silent else ("Yes." if f in takes else "No.") if "taking a drug" in q else "A lot." if f in lot else "a little" if f in little else "None" for f, q in asks}, ""
        parts = reading.parts_of([_tag(1, "violence", leaf, root, said, 900)], LX)
        got, self.why = reading.read(parts, {"1": place}, 24.0, look, never)
        self.assertRegex(got["1"]["why"], r"^[A-Z].*\.$", "one sentence why, for a person")
        return got["1"]["stays"]

    def test_too_much_by_its_sentence_it_stays_where_little_or_no_blood_is_seen(self):
        self.assertEqual(self.read(), "PG-13")
        self.assertEqual(self.read(little=(240, 264, 276)), "PG-13")
        self.assertIsNone(self.read(lot=(276,)), "one picture is enough to keep it out")

    def test_blood_that_was_written_down_and_is_not_seen_was_missed(self):
        """A photograph in black and white, a dark room: the model said none, and whoever wrote the list had seen it."""
        said = "A man is shot. His shirt is bloody."
        self.assertIsNone(self.read(said=said))
        self.assertEqual(self.read(said=said, little=(264,)), "PG-13")

    def test_what_is_too_much_for_another_reason_is_not_looked_at(self):
        """A picture without blood makes a strangling no milder, and "covered in blood" says how much it is."""
        for said, leaf, root in (("A man strangles a woman.", 14, "Non-graphic Violence"), ("A man is tortured.", 15, "Graphic Violence"), ("A man's face is covered in blood.", 15, "Graphic Violence"),
                                 ("A man's arm is cut off.", 15, "Graphic Violence")):
            self.assertIsNone(self.read(said=said, leaf=leaf, root=root), said)
            self.assertEqual(self.asked, [], said)

    def test_it_takes_two_pictures_to_be_stricter_than_the_sentence(self):
        self.assertEqual([self.read(lot=lot, graded="PG-13") for lot in ((), (240,), (240, 264))], ["PG-13", "PG-13", None])
        fight = {"said": "A man hits a man.", "leaf": 14, "root": "Non-graphic Violence", "graded": "PG"}
        self.assertEqual([self.read(little=little, **fight) for little in ((), (240,), (240, 264))], ["PG", "PG", "PG-13"])
        self.assertIsNone(self.read(lot=(240, 288), **fight))
        self.assertIsNone(self.read(lot=(240,), graded="PG-13", place=(10.0, 10.4)), "where there is only one, it is that one")

    def test_the_pictures_are_asked_for_in_rounds_until_it_is_settled(self):
        self.read()
        self.assertEqual(self.asked, [[240, 288], [264], [252, 276, 300]])
        self.assertIn("How much blood", self.question)
        self.read(graded="PG-13")
        self.assertEqual(self.asked, [[240, 288], [264]], "once a second for what may stay by its sentence")
        self.read(lot=(288,))
        self.assertEqual(self.asked, [[240, 288]])
        self.read(lot=(240, 288), graded="PG-13")
        self.assertEqual(self.asked, [[240, 288]])
        self.read(place=(10.2, 11.8))
        self.assertEqual(sorted(f for a in self.asked for f in a), [252, 264, 276], "the same ones for whatever lies over it")

    def test_a_hard_rule_is_not_looked_at_and_nor_is_what_nobody_may_see(self):
        self.assertIsNone(self.read(leaf=14, root="Non-graphic Violence", said="A father beats his son with a belt.", graded="PG"))
        self.assertEqual(self.asked, [])
        self.assertIsNone(self.read(never=[(290, 400)]))
        self.assertEqual(self.asked, [])

    def test_a_picture_without_an_answer_is_none_without_blood(self):
        self.assertIsNone(self.read(silent=(264,)), "the sentence holds")
        self.assertIsNone(self.read(silent=(264,), said="A man takes a drug.", leaf=35, root="Drugs & Alcohol"))
        self.assertIsNone(self.read(lot=(240, 288), silent=(264,), graded="PG-13"), "but what was seen was seen")

    def test_a_drug_is_out_where_somebody_is_seen_taking_it(self):
        drug = {"said": "A man holds a pipe.", "leaf": 35, "root": "Drugs & Alcohol"}
        self.assertEqual(self.read(**drug), "PG-13")
        self.assertIn("taking a drug", self.question)
        self.assertIsNone(self.read(takes=(300,), **drug))
        self.assertEqual(self.read(graded="PG-13", **drug), "PG-13")
        self.assertEqual(self.asked, [], "what may stay by its sentence is not looked at")

    def test_what_stood_in_the_way_is_said_and_nobody_is_asked_again(self):
        self.graded, calls = None, []

        def look(asks):
            calls.append(asks)
            return dict.fromkeys(asks), "no room on the card"
        parts = reading.parts_of([_tag(1, "violence", 15, "Graphic Violence", "A man is shot.", 900)], LX)
        got, why = reading.read(parts, {"1": (10.0, 13.0)}, 24.0, look)
        self.assertEqual((got["1"]["stays"], why, len(calls)), (None, "no room on the card", 1))


class JudgeTests(unittest.TestCase):
    """Another judge of single sentences moves the kinds a reading answers for, on Trust, and nothing else (2026-12-30)."""

    def setUp(self):
        self.clear()
        self.addCleanup(self.clear)
        judge = mock.Mock(grade=mock.Mock(return_value="G"), hard=mock.Mock(side_effect=lambda t: ("torture",) if "rope" in t["description"] else plan.levels.floor(t)))
        p = mock.patch.object(plan, "JUDGE", judge)
        p.start()
        self.addCleanup(p.stop)

    @staticmethod
    def clear():
        plan._graded.cache_clear()
        plan._too_much.cache_clear()

    def test_it_is_asked_about_those_kinds_on_trust_alone(self):
        kiss, rope = _tag(9, "nudity", 13, "Kissing", "Two people kiss.", 400), _tag(8, "violence", 14, "Non-graphic Violence", "A man pulls a rope tight.", 500)
        tags, on = FILM + [kiss, rope], lambda r: {"set": {k: r for k in plan.TRUSTED}, "rule": 3}
        now = lambda p, l: [plan.action_for(p, t, LX, l) for t in tags]
        got = {(r, l): now(on(r), l) for r in plan.RATED for l in LEVELS}
        off = {l: (now({"set": {"trust": False}, "rule": 3}, l), now({"set": {"violence": True}, "rule": 3}, l)) for l in LEVELS}
        with mock.patch.object(plan, "JUDGE", plan.levels):
            self.clear()
            for l in LEVELS:
                self.assertEqual(off[l], (now({"set": {"trust": False}, "rule": 3}, l), now({"set": {"violence": True}, "rule": 3}, l)))
                for r in plan.RATED:
                    self.assertEqual([(t["tag_id"], a) for t, a, b in zip(tags, got[r, l], now(on(r), l)) if a != b], [(4, "keep"), (1, "keep")], "the two shots, and not the belt, the kiss or the word")
        self.clear()
        self.assertEqual(plan.hard(rope, plan.group_of(rope)), ("torture",), "its own hard rules hold too")
        self.assertTrue(plan.hard(FILM[3], plan.group_of(FILM[3])), "and today's")
        self.assertFalse(plan.unjudged(rope, plan.group_of(rope), LX, "PG-13"), "but only on Trust")


class WeighsTests(unittest.TestCase):
    """Is a film read at all before it is decided?"""

    def test_only_where_something_in_the_list_is_on_trust(self):
        self.assertEqual([plan.weighs(None, FILM, LX, l) for l in LEVELS], [False, True, True])
        self.assertFalse(plan.weighs({"set": {"trust": False}, "rule": 3}, FILM, LX, "PG"))
        self.assertFalse(plan.weighs({"set": {"violence": True}, "rule": 3}, FILM, LX, "PG"))
        self.assertFalse(plan.weighs(None, FILM[2:3] + FILM[4:], LX, "PG"), "a list with nothing under the five")
        row = plan.group_of(FILM[0])["key"]
        self.assertTrue(plan.weighs({"groups": {row: "PG"}, "set": {"trust": False}, "rule": 3}, FILM, LX, "G"))
        self.assertTrue(plan.weighs({"set": {"violence": "PG-13"}, "rule": 3}, FILM, LX, "G"))
        self.assertFalse(plan.weighs({"groups": {plan.group_of(FILM[2])["key"]: "PG"}, "set": {"trust": False, "god": "PG"}, "rule": 3}, FILM, LX, "PG"), "words are not read for")
        self.assertFalse(plan.weighs({"tags": {"1": "keep", "3": "keep", "4": "filter"}, "rule": 3}, FILM, LX, "PG"), "every one of them by hand")


class BodyTests(unittest.TestCase):
    """Nudity, sex scenes and sexual content on the middle position (decided 2026-12-30): what is seen decides, and nothing
    stays that nobody looked at."""
    BED, OGLE, NUDE = "A man and a woman kiss in bed.", "A man ogles a woman.", "A nude woman walks through a garden."

    def film(self, *said, **how):
        """[(leaf, root, sentence)] as a list, ten seconds apart, and where each lies in the file."""
        apart = how.get("apart", 10.0)
        tags = [{"tag_id": n, "leaf_id": leaf, "root": root, "mapped_to": "nudity", "type": "audiovisual", "description": s, "start": apart * n, "end": apart * n + 4}
                for n, (leaf, root, s) in enumerate(said, 1)]
        return tags, {str(t["tag_id"]): (t["start"], t["end"]) for t in tags}

    def read(self, said, answer, never=(), look=True, apart=10.0):
        tags, places = self.film(*said, apart=apart)
        asked = []

        def eyes(asks):
            asked.extend(asks)
            return {a: answer(*a) for a in asks}, ""
        got, why = reading.read(reading.parts_of(tags), places, 10.0, eyes if look else None, never)
        return [got[str(t["tag_id"])]["stays"] for t in tags], asked, why

    def test_what_nobody_is_naked_in_stays_and_one_picture_keeps_it_out(self):
        rows = ((37, "Sex", self.BED), (36, "Sex", self.OGLE), (41, "Nudity & Immodesty", "A man takes a shower."))
        got, asked, why = self.read(rows, lambda f, q: "No.")
        self.assertEqual((got, why), (["PG-13", "PG", "PG-13"], ""))
        self.assertEqual({q for f, q in asked if f < 180}, {reading.NAKED}, "a bed is no question of PG")
        self.assertEqual({q for f, q in asked if 180 < f < 260}, {reading.NAKED, reading.UNDRESSED})
        self.assertEqual({f for f, q in asked if f < 180}, set(range(100, 140, 5)), "every half second of it is looked at")
        bare = lambda at: self.read(rows, lambda f, q: "Yes." if q == reading.NAKED and f in at else "No.")[0]
        self.assertEqual(bare({105}), [None, "PG", "PG-13"], "one picture between two others is enough")
        self.assertEqual(bare({200, 335}), ["PG-13", None, None])

    def test_somebody_undressed_is_too_much_for_pg_only(self):
        got, _asked, _why = self.read(((36, "Sex", self.OGLE),), lambda f, q: "Yes" if q == reading.UNDRESSED else "no")
        self.assertEqual(got, ["PG-13"])

    def test_nothing_stays_that_nobody_looked_at(self):
        rows = ((37, "Sex", self.BED), (36, "Sex", self.OGLE))
        self.assertEqual(self.read(rows, None, look=False)[0], [None, None], "no model")
        self.assertEqual(self.read(rows, lambda f, q: None if f == 125 else "No.")[0], [None, "PG"], "a picture without an answer")
        self.assertEqual(self.read(rows, lambda f, q: "No.", never=[(130, 131)])[0], [None, "PG"], "one that nobody may look at")
        tags, _places = self.film(*rows)
        got, _why = reading.read(reading.parts_of(tags), {}, 10.0, lambda asks: ({}, ""))
        self.assertEqual([a["stays"] for a in got.values()], [None, None], "one that does not lie in this file")

    def test_what_is_described_naked_is_not_asked_for(self):
        got, asked, _why = self.read(((42, "Nudity & Immodesty", self.NUDE), (38, "Sex", "A man and a woman have sex.")), lambda f, q: "No.")
        self.assertEqual((got, asked), ([None, None], []))

    def test_no_picture_is_taken_beside_a_hard_rule(self):
        """Somebody who may be under 18, sexual violence: not of it, nor of what lies within six seconds of it."""
        for leaf, said in ((37, "Two teenagers are on the carpet, kissing, and one rolls over the other."), (36, "A cheerleader dances suggestively."),
                           (40, "A man says that a man attacked a woman."), (37, "A man kisses a student.")):
            got, asked, _why = self.read(((37, "Sex", self.BED), (leaf, "Sex", said), (36, "Sex", self.OGLE), (36, "Sex", self.OGLE)), lambda f, q: "No.", apart=8.0)
            self.assertEqual(got, [None, None, None, "PG"], said)
            self.assertEqual({f for f, _q in asked}, set(range(320, 360, 5)), said)


if __name__ == "__main__":
    unittest.main()
