#!/usr/bin/python3
"""The clean words themselves: sillyword.py's engine with both its lists (G, and PG with PG-13)."""
import re
import unittest

import lexicon
import plainword
import sillyword

LISTS = (("G", sillyword.SILLY), ("PG", plainword.TABLE))


def marked(text):
    """"What the [heck]" with each bracketed word muted."""
    return re.sub(r"\[([^\]]*)\]", lambda m: sillyword.OPEN + m.group(1) + sillyword.CLOSE, text)


def slot(text, table=plainword.TABLE):
    return sillyword.bare(sillyword.slots(marked(text), None, table))


def whole(text, table=plainword.TABLE):
    return sillyword.put(marked(text), None, table)


class ThePlainList(unittest.TestCase):
    def test_what_a_word_becomes_is_read_off_the_words_round_it(self):
        for said, want in (
                ("What the [fuck] is that?", "What the heck is that?"),
                ("[Fuck] are you doing?", "What are you doing?"),
                ("[Fuck] you eating here for?", "Why you eating here for?"),
                ("[Fuck]!", "Shoot!"),
                ("[Fuck] you, Lance!", "Forget you, Lance!"),
                ("[Fuck] pride!", "Forget pride!"),
                ("So, what'd he do, [fuck] her?", "So, what'd he do, mess with her?"),
                ("Hey, [fuck] him, Scotty.", "Hey, forget him, Scotty."),
                ("They don't give a [fuck].", "They don't give a hoot."),
                ("Marsellus [fucked] him up good.", "Marsellus messed him up good."),
                ("don't like to be [fucked] by anybody", "don't like to be messed with by anybody"),
                ("I'm [fucked].", "I'm finished."),
                ("Silly [fuck].", "Silly fool."),
                ("[fucking] up the way he talks", "messing up the way he talks"),
                ("Why are you [fucking] freaking out?", "Why are you flat-out freaking out?"),
                ("I'm [fucking] going.", "I'm freaking going."),
                ("This [shit] is between me and you.", "This stuff is between me and you."),
                ("[Shit], man!", "Shoot, man!"),
                ("Foot massages don't mean [shit].", "Foot massages don't mean squat."),
                ("this piece of [shit]", "this piece of junk"),
                ("You're full of [shit].", "You're full of it."),
                ("He overcharged the [shit] out of me.", "He overcharged the stuffing out of me."),
                ("I got to take a [shit].", "I got to take a pit stop."),
                ("the son of a [bitch]", "the son of a gun"),
                ("Does he look like a [bitch]?", "Does he look like a chump?"),
                ("Oh, my [God]!", "Oh, my gosh!"),
                ("Thank [God].", "Thank goodness."),
                ("[Jesus] [Christ]!", "Jeez Louise!"),
                ("You [pissed] me off, [asshole].", "You ticked me off, "))[:-1]:
            self.assertEqual(slot(said), want)
        self.assertIn(slot("You [pissed] me off, [asshole]."),
                      ("You ticked me off, jerk.", "You ticked me off, idiot."))

    def test_with_the_picture_showing_nothing_but_the_muted_word_changes(self):
        """The rest of the line is the film's own sound: "a" is heard as "a"."""
        for _name, table in LISTS:
            for said in ("You're an [ass].", "He's an [asshole].", "That's a [goddamn] shame.",
                         "Kiss my [ass].", "I'm gonna take a [shit].", "I hate [gook] food."):
                kept = re.split(r"\[[^\]]*\]", said)
                self.assertTrue(re.match("^%s.+%s$" % tuple(re.escape(k) for k in kept),
                                         slot(said, table)), (said, slot(said, table)))
        self.assertEqual(slot("He's an [asshole]."), "He's an idiot.")
        self.assertEqual(whole("I hate [gook] food."), "I hate food.")

    def test_a_slur_is_one_plain_word_on_both_lists(self):
        for _name, table in LISTS:
            self.assertEqual(slot("Who is that [nigger]?", table), "Who is that fella?")
            self.assertEqual(slot("Don't call me [retard].", table), "Don't call me dummy.")


class BothLists(unittest.TestCase):
    def setUp(self):
        self.lx = lexicon.Lexicon()

    def test_every_word_our_list_mutes_has_a_clean_one_wherever_it_stands(self):
        """And no clean word is one the list mutes at ANY level."""
        for name, table in LISTS:
            for form in sorted(self.lx.index):
                for round_it in ("%s", "%s!", "Look at that %s, Paul.", "You %s him.", "%s you",
                                 "Give me a %s.", "He is %s up.", "the %s car", "my %s", "Oh, %s",
                                 "What the %s is it?", "I don't know %s", "holy %s", "a lot of %s",
                                 "an %s", "eating a %s out"):
                    for put in (slot, whole):
                        said = put(round_it % ("[%s]" % form), table)
                        self.assertNotIn(sillyword.OPEN, said, (name, form, round_it))
                        for w in said.split():
                            self.assertIsNone(self.lx.match_any(w), (name, form, said))

    def test_a_word_nobody_listed_with_a_listed_one_inside(self):
        self.assertEqual(slot("Un[xfuckingx]", sillyword.SILLY), "Unxfudgingx")
        self.assertEqual(slot("That's [unfuckingbelievable]."), "That's unfreakingbelievable.")

    def test_a_joined_word_is_put_right_part_by_part(self):
        self.assertEqual(slot("this [fucked-up] car"), "this messed-up car")
        self.assertEqual(slot("some [crazy-ass] stuff"), "some crazy stuff")
        self.assertEqual(slot("some [crazy-ass] stuff", sillyword.SILLY), "some crazy-pants stuff")
        self.assertNotIn("bitch", slot("that [bitch-ass] fella", sillyword.SILLY))

    def test_a_clean_word_does_not_sound_like_the_one_it_stands_for(self):
        """These are spoken. "Shiitake" begins with the word itself."""
        for name, table in LISTS:
            for form in sorted(self.lx.index):
                new = slot("[%s]" % form, table).lower()
                for root in ("shi", "fuc", "cun", "nig", "bitc", "cock", "whor"):
                    self.assertNotIn(root, new.replace("machine", ""), (name, form, new))

    def test_the_line_picks_and_line_breaks_and_dashes_make_no_difference(self):
        a = sillyword.seed(marked("- We should have [fucking]\n- shotguns."))
        self.assertEqual(a, sillyword.seed("We should have fucking shotguns"))

    def test_shouted_is_still_shouted(self):
        self.assertEqual(slot("SHUT THE [FUCK] UP!"), "SHUT THE HECK UP!")


if __name__ == "__main__":
    unittest.main()
