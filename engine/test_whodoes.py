"""whodoes.py and the last look told.py takes at a line. The sentences here are OURS, in the shape
VidAngel's have: this repository is public and their list is not in it."""

import unittest

import describe
import levelwords
import told
import whodoes

VIOLENCE = ["graphic violence"]


def at(raw, tier, reasons=VIOLENCE):
    return told.line(raw, reasons, tier)[0]


class WhoItIsTests(unittest.TestCase):
    """A word like "dead" or "bloody" is of the one it stands beside, not of the first one named."""

    def test_the_blood_is_of_the_one_it_stands_beside(self):
        for raw in ("A woman carrying a lantern follows a bloody horse.", "A bloody horse and a man covered in mud stand in a barn."):
            for tier in ("PG-13", "PG", "G"):
                line = at(raw, tier) or ""
                self.assertNotIn("woman has blood", line)
                self.assertNotIn("woman is hurt", line)
                self.assertNotIn("man is hurt", line)

    def test_a_dead_animal_makes_nobody_else_dead(self):
        for tier in ("PG-13", "PG", "G"):
            line = at("A dead horse lies in a barn as a woman sleeps.", tier)
            self.assertNotIn("woman", line)
            self.assertIn("horse lies", line)

    def test_who_does_it_and_who_is_hurt(self):
        for raw, want in (
                ("A boy hits a creature's head with a bucket.", "A boy hurts a creature"),
                ("Three wolves are seen eating two men in a field.", "Three wolves hurt two men"),
                ("A man is stabbed by a woman with a garden fork.", "A man is hurt"),
                ("A storm throws three women back.", "Three women are hurt")):
            self.assertEqual(whodoes.hurt(raw.rstrip(".")), want, raw)

    def test_his_own_hand_is_himself(self):
        self.assertEqual(at("A man burns his hand on a stove.", "PG"), "A man burns himself on a stove.")
        self.assertEqual(at("A man burns his hand on a stove.", "G"), "A man hurts himself.")


class NotDoneTests(unittest.TestCase):
    """What is threatened, joked about or only drawn has not happened."""

    def test_a_threat_is_told_as_a_threat(self):
        for tier in ("PG", "G"):
            line = at("A woman threatens to break a man's fingers with a hammer.", tier)
            self.assertTrue(line is None or "threatens" in line, line)
            self.assertNotIn("hurts", line or "")

    def test_a_joke_hurts_nobody(self):
        for tier in ("PG", "G"):
            line = at("A comedian jokes about strangling a goose.", tier) or ""
            self.assertNotIn("hurts", line)
            self.assertIn(line, ("", "A comedian jokes about strangling a goose.") if tier == "PG" else ("",))

    def test_a_thing_is_not_hurt(self):
        for tier in ("PG", "G"):
            self.assertNotIn("hurt", at("A truck is hit by a boulder and explodes.", tier) or "")


class TooMuchTests(unittest.TestCase):
    """At G what is done to somebody is told as who hurts whom, whatever the word for it."""

    def test_violence_is_turned_round_at_g(self):
        for raw, want in (
                ("A woman stomps on a man's foot and breaks two of his toes.", "A woman hurts a man."),
                ("A creature bites a man with its two good teeth.", "A creature hurts a man."),
                ("A man is electrocuted by a fence.", "A man is hurt."),
                ("Two women slap and shove each other in a kitchen.", "Two women fight.")):
            self.assertEqual(at(raw, "G"), want)

    def test_what_is_harmless_stays_as_it_is(self):
        for raw in ("A man falls off a ladder and lands in a cart.", "A boy trips over a bucket.", "Two men wrestle in a barn."):
            self.assertEqual(at(raw, "G"), raw)

    def test_what_sticks_out_of_somebody_is_not_said_below_pg13(self):
        for tier in ("PG", "G"):
            line = at("A woman has a fork sticking out of her ear.", tier) or ""
            self.assertNotIn("fork", line)
            self.assertNotIn("ear", line.replace("hurt", ""))

    def test_nobody_is_told_from_a_rope_round_a_neck(self):
        self.assertTrue(whodoes.a_noose("A man ties a rope around a goose's neck"))
        self.assertIsNone(at("A man ties a rope around his own neck in a barn.", "PG"))

    def test_a_word_nobody_has_read_is_not_said_below_pg13(self):
        self.assertNotIn("zarbles", levelwords.READ)
        for tier in ("PG", "G"):
            self.assertNotIn("zarble", at("A man zarbles a woman in a kitchen.", tier) or "")

    def test_what_pg_does_not_say_g_does_not_say_either(self):
        pg, g = (told._too_much("", describe.grade(t), VIOLENCE) for t in ("PG", "G"))
        self.assertTrue(all(pg(w) and g(w) for w in levelwords.NOT_AT_PG))
        self.assertTrue(all(g(w) for w in levelwords.NOT_AT_G))
        for w in levelwords.READ | levelwords.NOT_AT_PG | levelwords.NOT_AT_G:
            self.assertEqual(w, w.lower().strip())


class WhoDiesTests(unittest.TestCase):
    """`death`: (who did it, who died, how), or None where nobody does."""

    def test_who(self):
        self.assertEqual(whodoes.death("A man drowns a woman")[:2], ("A man", "a woman"))
        self.assertEqual(whodoes.death("A woman breaks two zombies' necks")[1], "two zombies")
        self.assertIsNone(whodoes.death("A woman breaks a robot's neck"))     # it can be put together again
        self.assertIsNone(whodoes.death("A man carries a woman over a stream"))
        self.assertIsNone(whodoes.death("A man says that he will kill a woman"))

    def test_he_is_whoever_the_sentence_before_was_about(self):
        rows = told.sentences("A creature climbs a tower. It gets sick.")
        self.assertIn("creature", rows[1].lower())


class WhoseItIsTests(unittest.TestCase):
    def test_what_goes_into_its_neck_hurts_the_beast(self):
        self.assertEqual(whodoes.runs_into("A man hits a goat with a fork and sticks the fork in its neck"), "A man hurts a goat")
        self.assertEqual(whodoes.runs_into("A woman trips a man and sticks a fork in his leg"), "A woman hurts a man")
        self.assertEqual(whodoes.runs_into("A woman looks after a man with a fork in his leg"), "A man is hurt")

    def test_both_who_are_dead_are_named(self):
        self.assertEqual(whodoes.lying("A dead woman and a dead boy are on a boat"), ("A woman and a boy", "dead"))
        self.assertEqual(whodoes.lying("Dead goats and a man are on a boat")[1], "dead")
        self.assertNotIn("man", whodoes.lying("Dead goats and a man are on a boat")[0])

    def test_nobody_lives_without_a_head(self):
        for s, want in (("A woman's severed foot and severed head are on a shelf", "A woman"), ("A man finds a woman's severed head", "A woman"),
                        ("A severed head is in a basket", "Someone"), ("A creature carries its severed head", None),
                        ("A man hits a woman with a severed head", None), ("A man finds a fake severed head", None),
                        ("A woman's severed foot is on a shelf", None)):
            self.assertEqual(whodoes.beheaded(s), want, s)


class StillASentenceTests(unittest.TestCase):
    """The last look: what a word taken out of a line leaves has to be a sentence."""

    def test_no_line_ends_on_a_small_word(self):
        for raw in ("A man and a woman kiss in bed while", "A man falls from", "A boy runs and", "A woman holds a box of", "Two men sit as"):
            line = whodoes.mend(raw)
            self.assertNotIn((line or "x").split()[-1], ("while", "from", "and", "of", "as"), raw)

    def test_hurts_takes_no_direction(self):
        for raw in ("A gust hurts three men back", "A gust hurts a woman to the ground"):
            line = whodoes.mend(raw) or ""
            self.assertNotIn("back", line)
            self.assertNotIn("to the ground", line)

    def test_one_is_and_many_are(self):
        self.assertEqual(whodoes.mend("Wolves is eating"), "Wolves are eating")
        self.assertEqual(whodoes.mend("His skin are wet"), "His skin is wet")

    def test_cut_at_the_full_stop_of_a_name(self):
        self.assertIsNone(whodoes.mend("A man says that he once lived in St"))

    def test_whoever_hurts_hurts_somebody(self):
        self.assertIsNone(whodoes.mend("A woman hurts a lamp"))
        self.assertEqual(whodoes.mend("A woman hurts a man"), "A woman hurts a man")


if __name__ == "__main__":
    unittest.main()
