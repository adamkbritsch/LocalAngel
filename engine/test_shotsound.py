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
        self.all(shotsound.DOOR, "A cook shoots open a door.", "A sailor fires a rifle into the gate.")
        self.all("lock", "A sailor shoots the lock off a shed.", "A padlock is shot off.")
        self.all(shotsound.CAR, "A sailor shoots at a car.", "A car is shot at with cooks in it.", "Two cooks shoot out the tires of a truck.",
                 "A sailor fires several rounds into a parked van.", "A cook shoots an old vehicle, causing it to stop.",
                 "A sailor shoots several cars.", "A sailor shoots a van multiple times.",
                 "A cook shoots a moving truck.", "A cook fires a rocket-propelled grenade at a car.")
        self.all(shotsound.GLASS, "A cook shoots a window.", "A sailor shoots out the lights.", "A car's window is shot out.", "A cook shoots a car window.")

    def test_where_nobody_is_hit_people_run(self):
        self.all(shotsound.RUNS, "A sailor fires a gun into the air.", "A cook shoots at the ceiling.", "A sailor fires a warning shot.",
                 "A sailor fires a gun repeatedly into the air.", "A cook shoots a laser gun at the ceiling.",
                 "Several sailors shoot at each other.", "A sailor shoots at a cook but misses.", "A gunfight breaks out.")

    def test_what_nobody_can_tell_and_an_explosion_are_something_that_drops(self):
        self.all(shotsound.DROPS, "Gunfire is heard.", "An explosion.", "An explosion throws a cook into the air.", "A shed explodes.")

    def test_the_sentence_that_tells_of_it_counts_and_no_other(self):
        self.assertEqual(of("A cook sits in a car.", "He shoots open a door."), shotsound.DOOR)
        self.assertEqual(of("A cook sits in a car. He shoots open a door."), shotsound.DOOR)

    def test_where_no_shot_is_told_nothing_is_named(self):
        for moment in (None, {}, {"category": "violence"}):
            self.assertIsNone(shotsound.stands_for(moment))
        self.assertIsNone(of("Two cooks fight beside a car."))
        self.assertIsNone(of("A cook takes a shot.", label=vidangel.NOT_VIOLENCE[1]))

    def test_every_name_is_a_sound_of_the_library_and_there_are_two_of_it(self):
        import collections
        import json
        import os
        import soundfill
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))      # this tree's, wherever it is tried
        with open(os.path.join(here, "worker", "lib", "softsounds", soundfill.SOUNDS_FILE)) as f:
            kinds = collections.Counter(s["kind"] for s in json.load(f)["sounds"])
        self.assertEqual([n for n in shotsound.SAYS if kinds[n] < 2], [])
        self.assertLessEqual(set(shotsound.NAMES), set(shotsound.SAYS))
        self.assertGreaterEqual(len(shotsound.SAYS), 25)


class AnswersTests(unittest.TestCase):
    """What the chooser is asked, and what of its answer counts."""

    def moment(self, *said, **over):
        return dict({"id": "m7", "category": "violence", "start_frame": 48, "end_frame": 96, "vidangel": {"descriptions": list(said)}}, **over)

    def test_the_plain_rule_is_the_first_of_a_handful(self):
        for said in ("A sailor shoots a cook.", "A cook shoots open a door.", "A sailor shoots at a car.", "A cook shoots a window.",
                     "Several sailors shoot at each other.", "A shed explodes."):
            m = self.moment(said)
            names = [n for n, _words in shotsound.answers(m)]
            self.assertEqual(names[0], shotsound.stands_for(m), said)
            self.assertTrue(3 <= len(names) <= 8, said)
            self.assertEqual(len(set(names)), len(names))
            self.assertLessEqual(set(names), set(shotsound.SAYS))
        self.assertEqual(shotsound.answers(self.moment("Two cooks fight.")), [])

    def test_a_thing_that_is_told_of_is_among_them(self):
        """Somebody is hit, so the rule says a thud: but the car, the horse and the water that are there may tell it better."""
        among = lambda said: [n for n, _words in shotsound.answers(self.moment(said))]
        self.assertIn("car_off", among("A sailor shoots a cook who sits in a car."))
        self.assertIn("horse", among("A cook is shot off his horse."))
        self.assertIn("splash", among("A sailor shoots a cook, who falls into a river."))
        self.assertIn("run_hard", among("A cook is shot at the top of the stairs."))
        self.assertNotIn("horse", among("A sailor shoots a cook."))

    def test_an_answer_counts_only_when_it_was_offered(self):
        m = self.moment("A sailor shoots a cook.")
        self.assertEqual(shotsound.stands_for(m, "chair"), "chair")
        for no in ("horse", "shot", "", None, 3, ["chair"]):
            self.assertEqual(shotsound.stands_for(m, no), shotsound.DROPS, no)
        self.assertIsNone(shotsound.stands_for(self.moment("Two cooks fight."), "chair"))

    def test_no_two_of_them_mean_nearly_the_same(self):
        """The model weighs one against the other: two that say the same take each other's weight."""
        alike = [set(s) for s in shotsound.ALIKE]
        self.assertLessEqual(set().union(*alike), set(shotsound.SAYS))
        for said in ("A sailor shoots a cook.", "A cook shoots the lock off a gate.", "A sailor shoots at a car with old tires.", "A shed explodes.",
                     "Several sailors shoot at each other on the stairs.", "A cook is shot in bed and falls on the floor.", "A cook shoots a window."):
            names = {n for n, _words in shotsound.answers(self.moment(said))}
            self.assertGreaterEqual(len(names), 3, said)
            for s in alike:
                self.assertLessEqual(len(names & s), 1, (said, names))

    def test_where_the_sentence_says_what_it_falls_on_the_rule_goes_by_that(self):
        for said, name in (("A sailor shoots a cook in the street.", "drop_ground"), ("A cook is shot in a hotel room.", "drop_carpet"),
                           ("A sailor shoots a cook on the porch.", "drop_wood"), ("A sailor shoots a cook.", "thud"),
                           ("A cook shoots the lock off a door.", "lock"), ("A cook shoots open a door.", "door_open"),
                           ("Two sailors shoot at each other on the stairs.", "run_hard")):
            self.assertEqual(shotsound.stands_for(self.moment(said)), name, said)

    def test_a_word_is_not_taken_for_a_place_or_a_thing(self):
        """Read on 40 places drawn from the lists."""
        among = lambda said: [n for n, _words in shotsound.answers(self.moment(said))]
        self.assertNotIn("machine", among("Several cooks are shot by a sailor with a machine gun."))
        self.assertIn("machine", among("A cook is shot beside a machine."))
        self.assertEqual(among("A sailor shoots several wooden spears at a cook, all of which miss.")[0], shotsound.RUNS)

    def test_where_a_bird_is_shot_the_birds_fly_up(self):
        for said in ("A cook shoots a bird.", "Two sailors are shooting at three grey birds.", "A bird is shot by a cook.",
                     "Several lasers are shot at two birds."):
            self.assertEqual(shotsound.stands_for(self.moment(said)), "birds", said)
        for said in ("A cook shoots at a clay pigeon.", "A sailor shoots a cook beside a bird.", "A cook feeds a bird and is shot."):
            self.assertEqual(shotsound.stands_for(self.moment(said)), shotsound.DROPS, said)

    def test_who_falls_into_water_is_heard_to(self):
        for said in ("A sailor shoots a cook, and he falls into the water.", "A cook staggers and falls into a river after he has been shot."):
            self.assertEqual(shotsound.stands_for(self.moment(said)), "splash", said)
        for said in ("A cook in a river is shot.", "A sailor shoots a cook with water."):
            self.assertEqual(shotsound.stands_for(self.moment(said)), shotsound.DROPS, said)

    def test_each_is_a_whole_short_sentence(self):
        for name, words in shotsound.SAYS.items():
            self.assertRegex(words, r"^[A-Z][a-z]*(?: [a-z]+)+\.$", name)
            self.assertTrue(5 <= len(words.split()) <= 7, (name, words))
        self.assertEqual(len(set(shotsound.SAYS.values())), len(shotsound.SAYS))

    def test_the_words_tell_nothing_violent(self):
        for words in shotsound.SAYS.values():
            self.assertNotRegex(words, r"(?i)\b(?:guns?|shots?|shoot|blast|explo\w*|blood|body|bodies|scream\w*|dead|kill\w*)\b")


if __name__ == "__main__":
    unittest.main()
