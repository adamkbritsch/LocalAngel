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

    def test_somebody_young_as_the_victim_is_out_under_any_heading(self):
        for text in ("A teenage girl is hanged.", "A man beats a teenage boy.", "A dead child is visible.", "A girl is strapped to a bed.", "A woman shoots a man and a teenage boy.", "A boy lying on the floor is shot by a guard.",
                     "A man grabs a teenage boy and chokes him.", "A boy hits a man who strangles him.", "A man holds a girl's head under water.", "A teenage boy hangs from the ceiling by his wrists.", "A man locks a boy in a cellar.",
                     "A man ties a girl's hands.", "A father hits a teenage girl with a belt.", "The body of a boy lies in the snow.", "A teenage girl is burned by steam."):
            for root in ("Non-graphic Violence", "Medical & Body Process"):
                self.assertIn(levels.CHILD, harder.on_trust(tag(text, root)), text)

    def test_what_young_people_do_or_go_through_is_for_the_weights(self):
        for text in ("Two boys scuffle in a yard.", "A teenage boy hangs from a ledge.", "A teenage girl has a nosebleed.", "A teenage boy chokes a man.", "A girl stabs a man.", "A teenage girl looks at a dead man.", "A boy falls off a swing.",
                     "A boy is strapped into a car seat.", "A man beats a teenage boy in a race.", "A drawing of a dead boy is shown.", "A boy pretends to be dead.", "A dead baby bird is seen.", "A girl is locked in an embrace.", "A boy hits a man. A man chokes a man.",
                     "A teenage boy is beaten by other teenage boys.", "A man shoots a teenage boy with a water gun.", "A man is shot by a teenage girl."):
            self.assertNotIn(levels.CHILD, harder.on_trust(tag(text)), text)

    def test_what_sticks_in_a_head_a_tool_on_a_tooth_and_people_who_melt(self):
        for text in ("The blades of a mixer are in a man's head.", "An arrow protrudes from a woman's neck.", "A guard pulls out a man's tooth with pliers.", "A man's face melts.", "A clamp is put on a man's tongue."):
            self.assertIn(levels.GORE, harder.on_trust(tag(text)), text)
        for text in ("A man throws a glass of water in a woman's face.", "A man hits a man with a pole in the face.", "A doctor closes a clamp on a man's tooth.", "A man melts cheese.", "An arrow is stuck in a creature's eye.", "A man coughs up food stuck in his throat."):
            self.assertEqual(harder.on_trust(tag(text)), (), text)

    def test_a_blade_into_the_head_or_the_neck_of_a_person(self):
        for text in ("A man stabs a guard in the neck with a pen.", "Women slash men across the faces with swords.", "A man's eye is pierced.", "A woman pushes the tip of a knife into a man's throat.", "A man is hit in the eye with an arrow.",
                     "A man drives a pole into a man's eye.", "A woman pulls a spike out of a man's neck.", "A man falls down. An axe is embedded in his head.", "A creature stabs a man in the throat."):
            self.assertIn(levels.GORE, harder.on_trust(tag(text)), text)
        for text in ("A man stabs a creature in the eye.", "A nurse puts a needle into a man's neck.", "A man hits a man in the head with a bottle.", "A man puts a pipe in his mouth.", "A stick figure is stabbed in the head by a man.",
                     "A man stabs a man in the leg and punches him in the face.", "An arrow nearly hits a man in the head.", "A man hits a man in the head with the hilt of a sword.", "A man cuts a woman's hair at the neck with scissors.", "A woman throws a glass of wine into a man's face."):
            self.assertEqual(harder.on_trust(tag(text)), (), text)

    def test_somebody_of_whom_pieces_are_eaten(self):
        for text in ("A giant chews on parts of a man.", "A wolf eats a man's leg.", "Zombies are eating a woman.", "A half-eaten body lies in a cave.", "A beast gnaws on human flesh."):
            self.assertIn(levels.GORE, harder.on_trust(tag(text)), text)
        for text in ("A man eats a piece of a cake.", "A baby chews on a man's finger.", "A dog eats a man's lunch.", "A man eats with his hands.", "A wolf eats pieces of a deer."):
            self.assertEqual(harder.on_trust(tag(text)), (), text)

    def test_what_no_pg_film_shows(self):
        for text in ("Soldiers execute a prisoner. A man is executed.", "A man whips a man.", "A man is suffocated with a pillow.", "A man holds a woman under water.", "A man attacks a woman with an axe.", "A man uses a chainsaw on a man."):
            self.assertTrue(harder.past_pg(text), text)
            self.assertNotIn(plan.alone(tag(text), plan.group_of(tag(text)), None), ("G", "PG"), text)
        for text in ("A man whips cream.", "A man chops wood with an axe.", "A man hits a man with an axe handle.", "A woman holds her breath under water.", "A man executes a plan.", "A woman smothers a man with kisses.", "A man hits a robot with an axe.", ""):
            self.assertFalse(harder.past_pg(text), text)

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
