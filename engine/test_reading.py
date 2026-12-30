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

    def film(self, answers=None, **k):
        """The film read by somebody who answers this, and what he was given."""
        said = {i: {"stays": s, "why": "Because."} for i, s in (answers or {}).items()}
        with mock.patch.object(reading, "read", return_value=(said, "")) as read:
            got, why = reading.film(FILM, LX, folder=self.d, **k)
        return got, why, read

    def does(self, tags, tier, tag_id):
        return plan.action_for({"groups": {}, "tags": {}, "set": {"violence": "trust"}, "rule": 3}, [t for t in tags if t["tag_id"] == tag_id][0], LX, tier)

    def test_the_reader_is_given_the_whole_list_in_the_order_it_is_on_the_screen(self):
        parts = self.film()[2].call_args[0][0]
        self.assertEqual([p["id"] for p in parts], ["1", "2", "3", "4"], "and not what no filter is for")
        self.assertEqual([p["kind"] for p in parts], ["scene", "word", "scene", "scene"])
        self.assertEqual(parts[0], {"id": "1", "start": 100, "end": 105, "heading": "Non-graphic Violence", "kind": "scene", "asked": True, "said": SHOT, "hard": [], "alone": "PG", "because": judge.stays(FILM[1])[1]})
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
        self.assertIsNone(reading.kept(FILM, LX, self.d))
        self.film({"1": "PG"})
        got, _why, read = self.film({"1": None})
        read.assert_not_called()
        self.assertEqual([t["read"]["stays"] for t in got if t["tag_id"] == 1], ["PG"])
        self.assertEqual(reading.kept(FILM, LX, self.d), got)
        with mock.patch.object(plan, "_graded", return_value="G"):
            self.assertIsNotNone(reading.kept(FILM, LX, self.d), "another judge of sentences is another limit, not another list")

    def test_another_list_and_another_reader_are_read_anew(self):
        self.film({"1": "PG"})
        self.assertIsNone(reading.kept(FILM[1:], LX, self.d))
        self.assertIsNone(reading.kept([dict(FILM[0], description="Two men shake hands.")] + FILM[1:], LX, self.d))
        with mock.patch.object(reading, "MARK", "a better one"):
            self.assertIsNone(reading.kept(FILM, LX, self.d))

    def test_a_reading_that_fails_says_why_and_leaves_nothing(self):
        for answer in ({"return_value": (None, "no room on the card")}, {"side_effect": OSError("no room on the card")}):
            with mock.patch.object(reading, "read", **answer):
                self.assertEqual(reading.film(FILM, LX, folder=self.d), (None, "no room on the card"))
        self.assertEqual(os.listdir(self.d), [])

    def test_one_that_was_stopped_is_not_kept(self):
        stop = threading.Event()
        with mock.patch.object(reading, "read", side_effect=lambda *a, **k: (stop.set(), ({"1": {"stays": "G"}}, ""))[1]):
            self.assertEqual(reading.film(FILM, LX, folder=self.d, abort=stop), (None, cancel.REASON))
        self.assertEqual(os.listdir(self.d), [])
        with reading._ONE:
            self.assertEqual(reading.film(FILM, LX, folder=self.d, abort=stop), (None, cancel.REASON), "while another is read, too")

    def test_the_stand_in_says_what_the_sentences_say(self):
        got, why = reading.film(FILM, LX, folder=self.d)
        self.assertEqual(why, "")
        for level in LEVELS:
            for n in (1, 3, 4):
                self.assertEqual(self.does(got, level, n), self.does(FILM, level, n))

    def test_with_nobody_to_read_nothing_is_kept(self):
        with mock.patch.object(reading, "MARK", None):
            self.assertIsNone(reading.kept(FILM, LX, self.d))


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
        tags, on = FILM + [kiss, rope], {"set": {k: "trust" for k in plan.TRUSTED}, "rule": 3}
        now = lambda p, l: [plan.action_for(p, t, LX, l) for t in tags]
        got = {l: now(on, l) for l in LEVELS}
        off = {l: (now({"set": {"trust": False}, "rule": 3}, l), now({"set": {"violence": True}, "rule": 3}, l)) for l in LEVELS}
        with mock.patch.object(plan, "JUDGE", plan.levels):
            self.clear()
            for l in LEVELS:
                self.assertEqual(off[l], (now({"set": {"trust": False}, "rule": 3}, l), now({"set": {"violence": True}, "rule": 3}, l)))
                self.assertEqual([(t["tag_id"], a) for t, a, b in zip(tags, got[l], now(on, l)) if a != b], [(4, "keep"), (1, "keep")], "the two shots, and not the belt, the kiss or the word")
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
        self.assertTrue(plan.weighs({"groups": {row: "trust"}, "set": {"trust": False}, "rule": 3}, FILM, LX, "G"))
        self.assertTrue(plan.weighs({"set": {"violence": "trust"}, "rule": 3}, FILM, LX, "G"))
        self.assertFalse(plan.weighs({"groups": {plan.group_of(FILM[2])["key"]: "trust"}, "set": {"trust": False, "god": "trust"}, "rule": 3}, FILM, LX, "PG"), "words are not read for")
        self.assertFalse(plan.weighs({"tags": {"1": "keep", "3": "keep", "4": "filter"}, "rule": 3}, FILM, LX, "PG"), "every one of them by hand")


if __name__ == "__main__":
    unittest.main()
