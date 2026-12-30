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

    def test_the_weights_only_ever_make_it_stricter(self):
        rules = {t: judge.rule(tag(t))[0] for t in ("A baker shoves a miller.", "A sailor shoots a cook.", "A clerk waters a plant.", "A miller's hand is cut off.")}
        mild = {"base": [-99.0] * 3, "points": {k: [0.0] * 3 for k in ("violence", "drugs", "medical")}, "left_out": [], "weights": {}}
        for base, want in ((-99.0, None), (99.0, "R")):
            with mock.patch.object(judge, "_LEARNED", [dict(mild, base=[base] * 3)]):
                for text, by_rule in rules.items():
                    self.assertEqual(judge.stays(tag(text))[0] or "R", want or by_rule, text)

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
        self.assertEqual([len(m["points"][k]) for k in ("violence", "drugs", "medical")], [3, 3, 3])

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
