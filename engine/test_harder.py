#!/usr/bin/python3
"""Tests for engine/harder.py, what Trust never leaves in beyond the floor. Every sentence here is made up: none is from a list."""
import unittest
from unittest import mock

import harder
import levels
import plan

LEAF = {"Non-graphic Violence": 14, "Graphic Violence": 15, "Medical & Body Process": 31, "Drugs & Alcohol": 12, "Nudity & Immodesty": 46}


def tag(text, root="Non-graphic Violence"):
    return {"tag_id": 7, "description": text, "root": root, "leaf_id": LEAF[root], "mapped_to": "nudity" if root.startswith("Nudity") else "violence", "type": "visual", "start": 1, "end": 2}


class HarderTests(unittest.TestCase):

    def test_what_the_floor_misses(self):
        for text, want in (("A sailor whips a cook's back.", levels.TORTURE), ("A cook is hung by his wrists.", levels.TORTURE), ("A sailor is engulfed in flames.", levels.TORTURE),
                           ("A guard injects a substance into a sailor's neck.", levels.DRUGS), ("A sailor tears a hook out of a cook's cheek.", levels.GORE),
                           ("Blood runs down a cook's arm.", levels.GORE), ("A sailor is choking on his own blood.", levels.GORE), ("A guard forces a cook to undress.", levels.ASSAULT),
                           ("A child is smothered.", levels.CHILD), ("A woman holds a boy's throat.", levels.CHILD), ("A man points a gun at a small girl.", levels.CHILD),
                           ("A man throws a boy against the wall.", levels.CHILD), ("A guard yanks a girl's shirt.", levels.YOUNG)):
            self.assertIn(want, harder.floor(tag(text)), text)

    def test_what_is_none_of_it(self):
        for text in ("A sailor punches a cook.", "A man whips a cream.", "A cook has a nosebleed. Blood drips from his nose.", "A nurse gives a sailor a vaccine.", "A boy throws a ball to a man.",
                     "A statue has blood running down its arm.", "A man holds a boy's hand.", "", None):
            self.assertEqual(harder.floor(tag(text)), (), text)
        self.assertEqual(harder.floor(None), ())

    def test_it_is_asked_on_trust_alone_and_only_for_what_a_reading_answers_for(self):
        t = tag("A sailor whips a cook's back.")
        g = plan.group_of(t)
        self.assertEqual(levels.floor(t), (), "the floor of every switch does not know it")
        self.assertEqual(plan.hard(t, g), (levels.TORTURE,))
        self.assertTrue(plan.because(t, g).startswith("Never left in"))
        self.assertTrue(all(plan.judged(dict(t, read={"stays": "G"}), g, None, l) for l in levels.LEVELS[:3]), "whatever a reading says")
        off = {"set": {"trust": False}, "rule": 3}
        with mock.patch.object(harder, "floor", side_effect=AssertionError("asked")):
            plan._too_much.cache_clear()
            self.assertEqual(plan.action_for(off, t, None, "PG-13"), "keep", "the heading is off there, as it was")
            self.assertEqual(plan.action_for(None, t, None, "G"), "filter")
            bare = tag("A sailor's behind is seen.", "Nudity & Immodesty")
            plan.hard(bare, plan.group_of(bare))
            plan.action_for({"set": {"clothes": "trust"}, "rule": 3}, bare, None, "PG-13")

    def test_it_only_ever_adds(self):
        for text in ("A sailor is tortured and whipped by a guard.", "A man cuts a cook's hand off."):
            t = tag(text)
            self.assertEqual(plan.hard(t, plan.group_of(t))[:len(levels.floor(t))], levels.floor(t), text)


if __name__ == "__main__":
    unittest.main()
