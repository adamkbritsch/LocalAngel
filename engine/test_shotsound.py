"""What stands for a shot where no shot may be heard, by the sentence that tells of it."""
import unittest

import shotsound
import vidangel


def of(*said, **over):
    return shotsound.stands_for(dict({"category": "violence", "vidangel": {"descriptions": list(said)}}, **over))


class StandsForTests(unittest.TestCase):
    def all(self, name, *sentences):
        for said in sentences:
            self.assertEqual(of(said), name, said)

    def test_somebody_who_is_shot_drops(self):
        self.all(shotsound.DROPS, "A sailor shoots a cook in the leg with a rifle.", "Two cooks are shot.", "A sailor is shot down.",
                 "A cook has been shot with a gun.", "A sailor fires a gun at a cook.", "A sailor shoots several cooks and a car crashes.",
                 "A sailor shoots a cook who sits in a car.", "A sailor shoots a cook riding a motorcycle with a pistol.",
                 "A cook falls against a window after he is shot in the arm.", "Paint lands on a car as a cook is shot.",
                 "A sailor shoots a cook through a door.", "Two sailors shoot each other in the arm.", "A cook is shot during a shootout.")

    def test_a_thing_that_is_shot_is_that_thing(self):
        self.all(shotsound.DOOR, "A sailor shoots the lock off a shed.", "A cook shoots open a door.", "A padlock is shot off.",
                 "A sailor fires a rifle into the gate.")
        self.all(shotsound.CAR, "A sailor shoots at a car.", "A car is shot at with cooks in it.", "Two cooks shoot out the tires of a truck.",
                 "A sailor fires several rounds into a parked van.", "A cook shoots an old vehicle, causing it to stop.",
                 "A sailor shoots several cars.", "A sailor shoots a van multiple times.",
                 "A cook shoots a moving truck.", "A cook fires a rocket-propelled grenade at a car.")
        self.all(shotsound.GLASS, "A cook shoots a window.", "A sailor shoots out the lights.", "A car's window is shot out.", "A cook shoots a car window.")

    def test_where_nobody_is_hit_people_run(self):
        self.all(shotsound.RUNS, "A sailor fires a gun into the air.", "A cook shoots at the ceiling.", "A sailor fires a warning shot.",
                 "Several sailors shoot at each other.", "A sailor shoots at a cook but misses.", "A gunfight breaks out.")

    def test_what_nobody_can_tell_and_an_explosion_are_something_that_drops(self):
        self.all(shotsound.DROPS, "Gunfire is heard.", "An explosion.", "An explosion throws a cook into the air.", "A shed explodes.")

    def test_the_sentence_that_tells_of_it_counts_and_no_other(self):
        self.assertEqual(of("A cook sits in a car.", "He shoots the lock off a door."), shotsound.DOOR)
        self.assertEqual(of("A cook sits in a car. He shoots the lock off a door."), shotsound.DOOR)

    def test_where_no_shot_is_told_nothing_is_named(self):
        for moment in (None, {}, {"category": "violence"}):
            self.assertIsNone(shotsound.stands_for(moment))
        self.assertIsNone(of("Two cooks fight beside a car."))
        self.assertIsNone(of("A cook takes a shot.", label=vidangel.NOT_VIOLENCE[1]))

    def test_every_name_is_a_sound_of_the_library(self):
        import json
        import os
        import soundfill
        with open(os.path.join(soundfill.SOUNDS_DIR, soundfill.SOUNDS_FILE)) as f:
            kinds = set(s["kind"] for s in json.load(f)["sounds"])
        self.assertLessEqual(set(shotsound.NAMES), kinds)


if __name__ == "__main__":
    unittest.main()
