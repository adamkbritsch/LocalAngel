#!/usr/bin/python3
"""One plain and one silly word for each swear word (pairs.py), in every sentence, at every level."""
import re
import unittest

import lexicon
import pairs
import plainword
import sillyword
import slotfit

LISTS = (("plain", plainword.TABLE, False), ("plain at G", plainword.MILD, False), ("silly", sillyword.SILLY, True))
FRAMES = ("%s", "%s!", "Oh, %s!", "You %s.", "You %s him.", "He is a %s.", "He is an %s.", "I'm %s.", "a piece of %s", "What the %s is it?",
          "the %s car", "my %s", "holy %s", "poor %s", "go %s yourself", "One %s of a night.", "%s, no.", "Get your %s in here.",
          "a load of %s", "He kicked my %s.", "That %s lied.", "%s it.", "%s off.", "He was %s off.", "%s me off", "They %s up.", "I have to %s.",
          "I don't give a %s.", "He %s on it.", "%s your mother.", "no %s", "Don't be a %s.", "They were %s around.", "I %s my pants.")
MARK = re.compile("%s[^%s]*%s" % (sillyword.OPEN, sillyword.CLOSE, sillyword.CLOSE))


def marked(text):
    return re.sub(r"\[([^\]]*)\]", lambda m: sillyword.OPEN + m.group(1) + sillyword.CLOSE, text)


def alone(text, table):
    """What is said in the mute itself, the film's own sound round it: "___" where nothing is."""
    return sillyword.bare(MARK.sub("___", sillyword.slots(marked(text), None, table)))


def line(text, table):
    """The line as a whole, printed or said again."""
    return sillyword.bare(MARK.sub("___", sillyword.put(marked(text), None, table)))


class OneWord(unittest.TestCase):
    def test_a_swear_word_is_the_same_clean_word_in_every_sentence(self):
        for name, table, silly in LISTS:
            for root, forms in pairs.FORMS.items():
                for form, ending in forms:
                    one = pairs.one(root, silly, ending)
                    for frame in FRAMES:
                        if (form, frame) == ("suck", "%s it."):         # a phrase of its own (everyday.py)
                            continue
                        got = [new.lower() for new in sillyword._PIECE.findall(sillyword.slots(marked(frame % ("[%s]" % form)), None, table))]
                        want = pairs.one("asshole", silly, ending) if root == "ass" and "an %s" in frame else one
                        off = pairs.one("piss", silly, ending)         # "... me off"
                        self.assertEqual([w for w in got if w not in (want.lower(), off)], [], (name, form, frame))

    def test_the_level_does_not_change_it(self):
        for form in (f for forms in pairs.FORMS.values() for f, _e in forms):
            for frame in FRAMES:
                text = frame % ("[%s]" % form)
                self.assertEqual(alone(text, plainword.TABLE), alone(text, plainword.MILD))

    def test_its_endings_are_the_endings_of_that_word(self):
        for said, plain, silly in (("What the [fuck]?", "What the flip?", "What the fudge?"), ("He [fucked] up.", "He flipped up.", "He fudged up."),
                                   ("Stop [fucking] about.", "Stop flipping about.", "Stop fudging about."), ("You [fuckers]!", "You flippers!", "You fudgers!"),
                                   ("Those [bitches].", "Those grouches.", "Those biscuits."), ("Quit [bitching].", "Quit grouching.", "Quit biscuiting."),
                                   ("a [shitty] boat", "a cruddy boat", "a shrimpy boat"), ("Those [pussies].", "Those chickens.", "Those puffins."),
                                   ("Those [sluts].", "Those flirts.", "Those silly geese."), ("Two sons of [bitches].", "Two sons of guns.", "Two sons of biscuits.")):
            self.assertEqual((alone(said, plainword.TABLE), alone(said, sillyword.SILLY)), (plain, silly))
        for word, ending, want in (("flip", "ing", "flipping"), ("tick", "ed", "ticked"), ("goof", "ing", "goofing"), ("fudge", "ing", "fudging"), ("fudge", "in", "fudgin'"),
                                   ("ninny", "s", "ninnies"), ("grouch", "s", "grouches"), ("lovely", "est", "loveliest"), ("goodness", "'s", "goodness'"),
                                   ("rub", "ed", "rubbed"), ("play", "ed", "played"), ("play", "s", "plays")):         # any word may be swapped in
            self.assertEqual(pairs.shape(word, ending), want)

    def test_a_compound_has_its_own(self):
        for said, plain, silly in (("What a [motherfucker].", "What a rascal.", "What a marshmallow."), ("That's [bullshit].", "That's baloney.", "That's bullfrogs."),
                                   ("the [goddamn] door", "the doggone door", "the googly door"), ("You're an [asshole].", "You're an oaf.", "You're an acorn."),
                                   ("the son of a [bitch]", "the son of a gun", "the son of a biscuit"), ("[Jesus] [Christ]!", "Good grief!", "Jiminy Cricket!")):
            self.assertEqual((alone(said, plainword.TABLE), alone(said, sillyword.SILLY)), (plain, silly))

    def test_the_mild_word_for_it_has_the_same(self):
        """Where a level mutes "heck", it stands for the strong one there too."""
        for mild, strong in (("heck", "hell"), ("darn", "damn"), ("dang", "damn"), ("freaking", "fucking"), ("frigging", "fucking"), ("butt", "ass")):
            for _name, table, _silly in LISTS:
                self.assertEqual(alone("What a [%s] mess." % mild, table), alone("What a [%s] mess." % strong, table))


class WhereItDoesNotFit(unittest.TestCase):
    ODD = ("I got to take a [shit].", "I have to [piss].", "Don't [shit] me.", "Don't [bullshit] me.", "I almost [shit] my pants.", "The dog [shit] on the rug.",
           "He [pissed] his pants.", "I've got a big [dick].", "[Screw] you.", "We're [screwed].", "It all went [tits] up.", "She's [batshit] crazy.")

    def test_the_thing_somebody_has_is_no_verb(self):
        for said, plain in (("Sell all that other [shit] you bought.", "Sell all that other crud you bought."), ("He was quiet and [shit].", "He was quiet and crud."),
                            ("They eat and [shit].", "They eat and ___.")):
            self.assertEqual(alone(said, plainword.TABLE), plain)

    def test_alone_nothing_is_said_there(self):
        for _name, table, _silly in LISTS:
            for said in self.ODD:
                self.assertEqual(alone(said, table), re.sub(r"\[[^\]]*\]", "___", said))
        self.assertEqual(alone("[Piss] off!", plainword.TABLE), "___ off!")
        self.assertEqual(alone("[Fuck] off!", plainword.TABLE), "___ off!")            # "flip off" is a rude sign of its own
        self.assertEqual(alone("[Fuck] off!", sillyword.SILLY), "Fudge off!")
        self.assertEqual(alone("Get the [fuck] off him!", plainword.TABLE), "Get the flip off him!")

    def test_a_line_as_a_whole_is_never_lost_for_it(self):
        for _name, table, _silly in LISTS:
            for said in self.ODD:
                self.assertNotIn("___", line(said, table))

    def test_half_a_compound_that_is_still_heard(self):
        """"Mother ...": whatever is said behind it, everybody hears the rest."""
        for _name, table, silly in LISTS:
            self.assertEqual(alone("You mother [fucker]!", table), "You mother ___!")
            self.assertEqual(alone("You [mother] [fucker]!", table), "You %s!" % pairs.one("motherfucker", silly))

    def test_the_article_the_film_says(self):
        for _name, table, _silly in LISTS:
            self.assertEqual(alone("He's an [effing] cook.", table), "He's an ___ cook.")
            self.assertEqual(alone("He's an [asskicker].", table), "He's an ___.")
            self.assertRegex(line("He's an [effing] cook.", table), r"^He's a (?:flipp|fudg)ing cook\.$")


class WhatMayStandHere(unittest.TestCase):
    JOKE = {"golly", "crikey"}          # G mutes them, and they are the joke

    def test_none_is_a_word_g_mutes(self):
        lx, forms = lexicon.Lexicon(), slotfit._forms()
        for root, its in pairs.FORMS.items():
            for silly in (False, True):
                for new in [pairs.one(root, silly)] + [pairs.one(root, silly, e) for _f, e in its]:
                    for w in re.findall(r"[a-z']+", new.lower()):
                        self.assertFalse(w not in self.JOKE and (w in forms or lx.match_any(w)), (root, new))

    def test_every_form_our_list_mutes_is_here(self):
        known = set(f for its in pairs.FORMS.values() for f, _e in its) | {"god", "gods", "jesus", "christ"}
        self.assertEqual(set(lexicon.Lexicon().index) - known - set(sillyword.PLAIN) - set(sillyword.OTHERS), set())


if __name__ == "__main__":
    unittest.main()
