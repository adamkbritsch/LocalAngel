"""How strong a moment is that is seen and not sexual. Every sentence here is made up: what the lists' people wrote is not
in this repository."""
import unittest

import acts
import judge

MILD, GRAPHIC, GORE, NO_HEADING, OTHER = 14, 15, 16, 17, 26
TALKED, LEGAL, ILLEGAL = 10, 11, 12
MEDICAL, BODY, GRAPHIC_MEDICAL, MILD_MEDICAL = 29, 30, 31, 32


def tag(text, leaf=MILD, **more):
    return dict({"description": text, "root": "", "leaf_id": leaf, "mapped_to": "violence", "type": "audiovisual"}, **more)


class Base(unittest.TestCase):

    def is_(self, level, leaf, *texts):
        for text in texts:
            self.assertEqual(judge.rule(tag(text, leaf))[0], level, (text, leaf, judge.rule(tag(text, leaf))))


class HeadingTests(Base):
    """The heading is a hint: it raises by one level what the sentence leaves open, and no more than that."""

    def test_the_same_blow_under_the_two_headings(self):
        for text in ("A baker punches a miller.", "A sailor throws a cook over a table.", "A barn explodes."):
            self.is_("PG", MILD, text)
            self.is_("PG-13", GRAPHIC, text)

    def test_a_shot_and_a_stab(self):
        for text in ("A guard shoots a man with a rifle.", "A woman stabs a man in the leg.", "A man is shot in the back."):
            self.is_("PG-13", MILD, text)
            self.is_("R", GRAPHIC, text)

    def test_where_the_sentence_says_what_is_seen_the_sentence_decides(self):
        self.is_("PG-13", GRAPHIC, "Blood is on a miller's hand.", "A miller burns his hand on a stove.", "A cook stitches a miller's bloody wound.",
                 "A man with a bandage on his bloody cheek is seen.", "A woman breaks a man's arm.")

    def test_what_a_person_goes_through_under_a_graphic_heading_is_out(self):
        """The sentence is short, the picture is not: only kinds known to be harmless stay."""
        self.is_("R", GRAPHIC, "A dead miller is seen.", "A dead man with a bloody shirt is seen.", "A baker has a bloody wound on his arm.", "A sailor is on fire.",
                 "A blast hits a sailor.", "A bear eats a man.", "A miller is hit by arrows.", "Blood runs down a sailor's cheek.", "A sailor steps on a mine.",
                 "A guard kicks a miller. Blood is seen.", "A baker bites a miller in the neck. There is blood on both.", "A sailor slices a guard across the stomach.", "A guard slashes a sailor's chest with a sword.", "A sailor's leg has two knives in it.")
        self.is_("R", 31, "A nurse makes an incision in a miller's stomach.", "A nurse removes a sailor's appendix.", "A nurse operates on a cook's brain.")
        self.is_("PG-13", 31, "A nurse operates on a sailor.", "A nurse operates on a sailor's leg.", "A nurse stitches a wound on a miller's chest.")
        self.is_("PG-13", GRAPHIC, "A guard cuts a sailor's arm with a knife.")
        self.is_("PG-13", GRAPHIC, "A guard kicks a miller.", "A miller holds a bloody rag.", "A barn explodes.", "A dragon is on fire.")

    def test_a_milder_word_beside_it_hides_no_act(self):
        """"Hits a baker with a van" is no blow, and a drug under a medical heading is no medicine."""
        self.is_("PG-13", MILD, "A guard hits a man with a van.", "A guard drives his truck into a man.", "A man drowns in a lake.", "A man holds a woman under water and drowns her.",
                 "A man is hanging from a strap around his neck.", "A man's hand is pounded with a mallet.", "A man straddles a woman and slaps her.")
        self.is_("R", MILD, "A girl is burned alive.", "A man sets a boy on fire.", "A man bores into a woman's skull with a device.", "A man cuts a woman's stomach open.")
        self.is_("R", GRAPHIC, "A guard saws through a man's leg. The sound is heard.", "A guard hits a man on the knee with a hammer.", "Several men's bloody bodies are shown.")
        self.is_("PG-13", 32, "A woman injects a man with drugs.", "A woman injects an unknown liquid into a man's arm.")
        self.is_("R", 32, "A teenage girl injects herself with a drug.", "A surgeon reaches into a man's open chest.")
        self.is_("PG", 32, "A nurse injects a man with insulin.", "A nurse gives a boy a shot.", "A dentist drills a man's tooth.")
        self.is_("PG-13", 30, "A man foams at the mouth.")
        self.is_("R", 10, "A teenage girl lies unconscious beside a syringe.", "A teenage boy holds acid.")
        self.is_("R", 12, "A teenage boy takes acid.", "A woman takes acid at a concert.")
        self.is_("PG-13", 10, "A man talks about taking acid.")

    def test_plain_sentences_of_the_measure(self):
        """A part of a person in a hand, a child shot, a body cut in half in a game, the young with a flask, bones that are heard."""
        self.is_("R", 17, "A baker holds a man's brain.", "A man lifts a woman's heart out of a box.")
        self.is_("R", MILD, "A man and a girl are shot by a guard.", "A man shoots a boy.")
        self.is_("R", 16, "A video game shows a man cutting a man in half.")
        self.is_("PG-13", 10, "A teenage girl opens a flask.", "A teenage boy holds a red cup.")
        self.is_("PG-13", MILD, "Bones crunch and can be heard as a man falls on a man.")

    def test_who_does_it_to_whom(self):
        self.is_("PG-13", MILD, "A man grabs a boy by the arm.", "A woman shoves a teenage girl against a door.", "A man forces a spoon into a boy's mouth.")
        self.is_("PG", MILD, "A teenage girl kicks a man.", "A boy shoves a man.", "A boy pushes a boy.", "A man hugs a boy and pushes a door.")

    def test_and_what_only_sounds_like_it_stays_mild(self):
        self.is_("PG", MILD, "A truck crashes into a van with a man in it.", "A dog nearly drowns.", "A man drives his car into a wall.", "A robot is hit with a hammer.", "A device on a man's head hums.", "A dog crashes into several men.")
        self.is_("PG-13", GRAPHIC, "A bloody hammer lies on a bench.")
        self.is_("G", 11, "A man wipes beer foam off his lips.")

    def test_the_same_without_the_graphic_heading(self):
        self.is_("PG-13", MILD, "A dead miller is seen.", "A sailor is on fire.", "A bear eats a man.", "A van runs over a sailor.", "A coach explodes with four men inside.",
                 "A guard strangles a miller with a rope.", "A cook pulls a hook out of a sailor's back.", "A man slaps a teenage boy.")
        self.is_("PG", MILD, "A coach explodes.", "A sailor runs into a guard.", "A teenage girl slaps a teenage boy.")

    def test_graphic_and_nothing_named_stays_out(self):
        self.is_("R", GRAPHIC, "Something is seen.")
        self.is_("PG", MILD, "Something is seen.")

    def test_only_heard_is_not_raised(self):
        self.is_("PG", GRAPHIC, "A blow is heard off-screen.")


class WhatIsSeenTests(Base):

    def test_out_at_all_three_whatever_the_heading(self):
        for leaf in (MILD, GRAPHIC, GORE, NO_HEADING):
            self.is_("R", leaf, "A man's hand is cut off with an ax.", "A woman is tortured in a cellar.", "A man's intestines are visible.",
                     "Blood sprays onto a window.", "A man lies in a pool of blood.", "A man's throat is slit.", "A man is decapitated.",
                     "A man has a gaping wound in his side.", "The human heart in a jar is seen.")

    def test_a_little_blood_is_no_floor_any_more(self):
        self.is_("PG-13", MILD, "A man has blood on his lip.", "A woman's nose bleeds.", "A bloody handkerchief is seen.")
        self.is_("PG-13", GRAPHIC, "A man has blood on his lip.", "A woman's nose bleeds.", "A bloody handkerchief is seen.")

    def test_a_dead_body(self):
        self.is_("PG-13", NO_HEADING, "A dead man is seen in a boat.")
        self.is_("PG", NO_HEADING, "A dead animal is seen in a boat.", "A skeleton hangs in a cupboard.")
        self.is_("R", GRAPHIC, "Several bloody dead men are seen in a barn.")

    def test_the_blood_of_one_sentence_belongs_to_the_shot_of_the_other(self):
        self.is_("PG-13", MILD, "A man shoots a woman.")
        self.is_("R", MILD, "A man shoots a woman. Blood is seen.")

    def test_something_driven_into_a_body(self):
        self.is_("PG-13", MILD, "A man has a splinter of glass in his back.")
        self.is_("R", GRAPHIC, "A man is impaled on a fence.", "A man pushes a woman's face onto a rake.")

    def test_as_strong_as_the_strongest_sentence(self):
        self.is_("PG-13", MILD, "A cook trips. A cook shoots a man. A cook waves.")

    def test_a_clumsy_fall_and_a_hard_one(self):
        self.is_("G", MILD, "A man stumbles.", "A woman slips.")
        self.is_("PG", MILD, "A man falls off a ladder.", "A woman trips and hits her head.")

    def test_pretended(self):
        self.is_("PG", MILD, "A man shoots a man in a video game.")
        self.is_("PG-13", MILD, "A man lies dead with a plastic bag over his head.")

    def test_a_drawing_of_the_inside_of_a_body(self):
        self.is_("PG", MILD_MEDICAL, "An x-ray of a man's internal organs is seen.")


class WhoTests(Base):
    """It matters who it is done to."""

    def test_a_machine_a_creature_and_a_person(self):
        self.is_("PG", MILD, "A man cuts a robot's arm off.", "A robot is shot.", "A man shoots a dragon.", "A man hits a snowman.")
        self.is_("PG-13", MILD, "A man cuts a dragon's tail off.", "A man shoots a man.")
        self.is_("R", MILD, "A robot cuts a man's arm off.")

    def test_who_does_it_is_not_who_has_it_done_to_him(self):
        self.assertEqual(acts.victim("a man shoots a dragon"), "beast")
        self.assertEqual(acts.victim("a dragon bites a man"), "folk")
        self.assertEqual(acts.victim("a dragon is shot by a man"), "beast")
        self.assertEqual(acts.victim("a man is bitten by a dragon"), "folk")
        self.assertEqual(acts.victim("a man hits a robot"), "thing")
        self.assertEqual(acts.victim("somebody's coat is torn"), "folk")

    def test_a_false_arm_is_nobodys(self):
        self.is_("PG", MILD, "A man's wooden leg falls off.")

    def test_fish_hooks_are_no_fish(self):
        self.assertEqual(acts.victim("fish hooks hang from a man's coat"), "folk")


class DrugsTests(Base):

    def test_drink_and_smoke(self):
        self.is_("G", LEGAL, "A man drinks a glass of wine.", "Two women hold beers.")
        self.is_("PG", LEGAL, "A man smokes a cigar.", "A drunk man sings.")

    def test_the_young(self):
        self.is_("PG-13", ILLEGAL, "A teenage boy drinks a beer.", "Two teenage girls smoke.")
        self.is_("PG-13", TALKED, "A girl holds a cigarette.", "A teenage boy shows a girl some pills.")
        self.is_("R", ILLEGAL, "A teenage girl smokes marijuana.")

    def test_seen_and_taken(self):
        self.is_("PG-13", TALKED, "A bag of cocaine lies on a table.", "A man talks about heroin.", "A man sells marijuana.")
        self.is_("R", ILLEGAL, "A man snorts cocaine.", "A woman smokes a joint.", "A man puts ecstasy on his tongue.")
        self.is_("PG-13", ILLEGAL, "A man swallows an unknown pill.")

    def test_a_medicine_is_no_drug(self):
        self.is_("PG", MILD_MEDICAL, "A nurse injects a man with medicine.", "A man takes his pills.")

    def test_a_pot_is_only_marijuana_among_the_drugs(self):
        self.is_("PG", MILD, "A cook hits a man with a pot.")


class MedicalTests(Base):

    def test_the_body(self):
        self.is_("G", BODY, "A man burps.", "A dog passes gas.")
        self.is_("PG", BODY, "A man vomits into a hat.", "A boy sits on a toilet.")

    def test_a_birth_and_an_operation(self):
        self.is_("PG", MEDICAL, "A woman gives birth.")
        self.is_("PG-13", MEDICAL, "A woman gives birth. Blood is on a sheet.")
        self.is_("PG", MILD_MEDICAL, "A man is in surgery.")
        self.is_("PG-13", MILD_MEDICAL, "A man is in surgery. Blood is on a glove.")
        self.is_("R", GRAPHIC_MEDICAL, "A surgeon opens a man's chest.", "A man has brain surgery.")

    def test_bare(self):
        self.is_("R", MEDICAL, "A doctor looks at a woman's breast.")
        self.is_("PG-13", MEDICAL, "A woman breastfeeds a baby.")


class JudgeTests(unittest.TestCase):

    def test_other_headings_are_not_asked(self):
        for leaf in (37, 42, 60, None, 0):
            self.assertIsNone(acts.judge([("a man shoots a man", "")], leaf))
        self.assertIsNone(acts.judge([], MILD))

    def test_sexual_under_one_of_these_headings_is_sexual(self):
        self.assertEqual(judge.rule(tag("A man kisses a prostitute.", OTHER))[0], "R")
        self.assertEqual(judge.rule(tag("A man straddles a man and punches him.")), ("PG", "a blow"))

    def test_each_kind_has_four_levels_and_the_graphic_heading_never_lowers(self):
        for name, folk, beast, _ in acts.KINDS:
            self.assertLessEqual(folk[0], folk[1], name)
            self.assertLessEqual(beast[0], beast[1], name)
            self.assertLessEqual(beast[1], folk[1], name)

    def test_every_leaf_has_an_answer_for_a_sentence_that_names_nothing(self):
        for leaf in acts.SEEN:
            self.assertIn(acts.judge([("something odd is there", "")], leaf)[0], range(4))

    def test_the_same_every_time(self):
        self.assertEqual(len({judge.rule(tag("A man hits a dragon with a sword. Blood is seen.", GRAPHIC)) for _ in range(5)}), 1)


if __name__ == "__main__":
    unittest.main()
