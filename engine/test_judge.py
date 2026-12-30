#!/usr/bin/python3
"""Tests for engine/judge.py, how bad a moment is by its own sentence. Every sentence here is made up: none is from a list."""
import json
import re
import unittest
from unittest import mock

import judge
import levels
import plan

MILD, GRAPHIC, ILLEGAL, OPERATED = 14, 15, 12, 31
AREAS = ("mild", "graphic", "gore", "drugs", "medical", "other")


def tag(text, leaf=MILD, **more):
    return dict({"tag_id": 1, "description": text, "root": "Non-graphic Violence", "leaf_id": leaf, "mapped_to": "violence", "type": "audiovisual"}, **more)


class JudgeTests(unittest.TestCase):

    def test_one_step_for_every_level(self):
        for text, leaf, want in (("A baker shoves a miller.", MILD, "PG"), ("A sailor shoots a cook in the chest. Blood is seen.", GRAPHIC, None),
                                 ("A nurse cuts into a miller's open chest.", OPERATED, None), ("A sailor injects heroin.", ILLEGAL, None)):
            self.assertEqual(judge.stays(tag(text, leaf))[0], want, text)

    def test_it_says_why_in_one_sentence(self):
        for text in ("A baker shoves a miller.", "A sailor shoots a cook.", "A miller is stabbed.", "A guard whips a boy.", "A clerk waters a plant."):
            stays, why = judge.stays(tag(text))
            self.assertRegex(why, r"^[A-Z][^.]*\.$", text)
            self.assertIn(stays or "every level", why)

    def test_the_weights_go_one_step_under_the_rules_at_most(self):
        cases = (("A baker shoves a miller.", MILD, "PG"), ("A man shoots a man.", MILD, "PG-13"), ("A man kills a woman.", MILD, "PG-13"), ("A clerk is hit by a burning beam.", MILD, "PG"),
                 ("A man shoots a man in the arm. Blood is seen.", GRAPHIC, "PG-13"), ("A miller has a bloody wound on the arm.", GRAPHIC, "PG-13"), ("A boy has a bloody wound on the arm.", GRAPHIC, None),
                 ("A man shoots a man in the chest.", GRAPHIC, None), ("A man stabs a man in the leg.", GRAPHIC, "PG-13"), ("A guard whips a boy.", MILD, None), ("A teenage boy holds a bag of cocaine.", 10, None), ("A sailor injects heroin.", ILLEGAL, None))
        mild = {"base": [-99.0] * 3, "points": {k: [0.0] * 3 for k in AREAS}, "left_out": [], "weights": {}}
        for base in (-99.0, 99.0):
            with mock.patch.object(judge, "_LEARNED", [dict(mild, base=[base] * 3)]):
                for text, leaf, want in cases:
                    self.assertEqual(judge.stays(tag(text, leaf))[0], want if base < 0 else None, text)

    def test_the_order_of_the_signs_changes_nothing(self):
        m = {"base": [0.0] * 3, "points": {k: [0.6] * 3 for k in AREAS}, "left_out": [], "weights": {"a": [0.1] * 3, "b": [0.2] * 3, "c": [0.3] * 3}}
        with mock.patch.object(judge, "_LEARNED", [m]):
            for order in ("abc", "cba"):
                with mock.patch.object(judge, "_signs", return_value=list(order)):
                    self.assertEqual(judge.weighed("A baker shoves a miller.", MILD, 1, "pushed or thrown"), 1, order)

    def test_trust_has_its_own_hard_rules(self):
        """A bloody nose and somebody on fire are for the weights to say; a body that is opened or torn is out whatever they say."""
        for text, leaf, want in (("A miller has a bloody wound on the arm.", GRAPHIC, ()), ("Blood runs down a baker's face.", GRAPHIC, ()), ("A sailor on fire runs across the deck.", GRAPHIC, ()), ("A man tied to a post is on fire.", GRAPHIC, (levels.TORTURE,)),
                                 ("A cook's hand is cut off.", GRAPHIC, (levels.GORE,)), ("Blood sprays across the wall as a man is shot.", GRAPHIC, (levels.GORE,)), ("A dead man lies in a pool of blood.", GRAPHIC, (levels.GORE,)),
                                 ("A man's bloody leg stump is bandaged.", GRAPHIC, (levels.GORE,)), ("A guard tortures a sailor.", MILD, (levels.TORTURE,)), ("A miller rapes a cook.", MILD, (levels.ASSAULT,))):
            t = tag(text, leaf)
            self.assertEqual(plan.hard(t, plan.group_of(t)), want, text)
        self.assertIn(levels.GORE, levels.floor(tag("A miller has a bloody wound on the arm.", GRAPHIC)), "without Trust the floor stands to the letter")

    def test_what_is_sexual_or_done_to_a_child_is_out_before_anything_is_weighed(self):
        with mock.patch.object(judge, "weighed", return_value=0):
            for t in (tag("A guard beats a boy with a belt."), tag("A miller rapes a cook."), tag("A nude woman is hit."), tag("A teenage girl in her underwear is shot.")):
                self.assertEqual(levels.LEVELS[3], judge.rule(t)[0], t["description"])

    def test_nothing_to_go_by_is_filtered(self):
        for empty in ({}, {"weights": {}}):
            with mock.patch.object(judge, "_LEARNED", [empty]):
                self.assertIsNone(judge.stays(tag("A baker shoves a miller."))[0])
        with mock.patch.object(judge, "_LEARNED", []), mock.patch.object(judge, "PATH", "/nowhere/judge.json"):
            self.assertIsNone(judge.stays(tag("A baker shoves a miller."))[0])
        for text in ("", None, "   "):
            self.assertIsNone(judge.stays(tag(text))[0])

    def test_other_headings_go_as_they_went(self):
        for t in (tag("Two people kiss.", 41, root="Kissing", mapped_to="nudity"), tag("", 61, root="Profanity", mapped_to="language")):
            self.assertIsNone(judge.rule(t))
            self.assertEqual(judge.stays(t)[0], levels.grade(t) if levels.grade(t) in levels.LEVELS[:3] else None)

    def test_the_file_holds_words_and_pairs_and_no_sentence(self):
        m = judge._learned()
        self.assertGreater(len(m["weights"]), 5000)
        kinds = r"[KLRH][^|]*"
        for sign, w in m["weights"].items():
            self.assertRegex(sign, r"^(?:%s|(?:[GM]\|)?[a-z']+|[a-z']+(?: _)? [a-z']+)$" % kinds)
            self.assertEqual(len(w), 3)
        self.assertEqual([len(m["points"][k]) for k in AREAS], [3] * len(AREAS))

    def test_the_plan_asks_it_on_trust_and_nowhere_else(self):
        t = tag("A baker shoves a miller.")
        g = plan.group_of(t)
        self.assertEqual(plan.alone(t, g, None), judge.stays(t)[0])
        with mock.patch.object(judge, "stays", side_effect=AssertionError("asked")):
            plan._graded.cache_clear()
            for level in levels.LEVELS[:3]:
                plan.starts(t, g, None, level, False)


if __name__ == "__main__":
    unittest.main()
