#!/usr/bin/python3
"""Tests for engine/shotlevel.py: may a gunshot be heard as it is, at PG-13 and at PG. Every sentence is made up."""
import unittest

import shotlevel
from shotlevel import OTHER, OWN, SOFT

MILD, GRAPHIC, GORE = "Non-graphic Violence", "Graphic Violence", "Gore"


class ShotLevel(unittest.TestCase):

    def check(self, heading, pg13, pg, *texts):
        for t in texts:
            self.assertEqual(shotlevel.answers(t, heading), {"PG-13": pg13, "PG": pg}, (heading, t, shotlevel.read(t, heading)))

    def test_nobody_is_hurt(self):
        self.check(MILD, OWN, OWN, "A sailor shoots a gun into the air.", "A bomb blast knocks two cooks off their feet.", "A barn explodes.", "A guard fires a pistol at a van.",
                   "A man shoots a robot with a laser.", "Many soldiers are shot on a beach.", "A woman shoots a man with a paintball gun.", "Two robots explode far away.")
        self.check(GRAPHIC, OWN, OWN, "In a video game, a man is shot in the head.")

    def test_somebody_is_hit(self):
        self.check(MILD, OWN, SOFT, "A man shoots a guard in the arm with a rifle.", "A woman is shot and sinks to the floor.", "A man shoots a woman in the head with a pistol.", "A bullet hits a man.")
        self.check(GRAPHIC, OWN, SOFT, "A man shoots a guard in the chest at point-blank range.", "A man shoots a guard. Blood is on his shirt.", "A cop shoots her with a pistol.", "A grenade explodes and injures a man.",
                   "A man shoots a monster in the face.", "Two men are caught in an explosion.")

    def test_cruel_for_a_childs_film(self):
        self.check(MILD, OWN, OTHER, "A man fires a rifle at a teenage girl and misses.", "A man shoots a guard who crawls on the ground.", "A man's coat is on fire as a woman shoots him.")

    def test_ultra_violent(self):
        self.check(GRAPHIC, SOFT, OTHER, "A man shoots a guard in the forehead.", "A man shoots one in the leg and another in the throat.", "A man shoots a guard in the arm, chest, and neck.", "A cook is shot several times.",
                   "Blood sprays onto a door as a guard is shot.", "A man shoots a guard who is tied to a chair.", "A man shoots himself.", "A rocket hits a van and two men catch fire.", "A guard is blown up.",
                   "A man shoots a zombie in the head.", "A man blows himself up with a bomb.")
        self.check(MILD, SOFT, OTHER, "A guard shoots a small boy.", "A teenage girl is shot in the arm.", "Three boys are caught in an explosion.")
        self.check(GORE, SOFT, OTHER, "A man shoots a monster and its arm comes off.", "A man is shot.")

    def test_a_moment_goes_by_the_strictest_of_what_goes_off_in_it(self):
        def m(label, *said):
            return {"label": label, "vidangel": {"descriptions": list(said)}}
        self.assertEqual(shotlevel.of(m(MILD, "A barn explodes.", "A man shoots a guard in the arm.")), {"PG-13": OWN, "PG": SOFT})
        self.assertEqual(shotlevel.of(m(GRAPHIC, "A guard is shot in the leg.", "A man stabs a cook in the eye.")), {"PG-13": OWN, "PG": SOFT})
        self.assertEqual(shotlevel.of(m(MILD)), {"PG-13": OWN, "PG": SOFT})
        self.assertEqual(shotlevel.of({"label": GORE, "vidangel": None}), {"PG-13": SOFT, "PG": OTHER})


if __name__ == "__main__":
    unittest.main()
