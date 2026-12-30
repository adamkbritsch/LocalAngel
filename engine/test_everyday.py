#!/usr/bin/python3
"""everyday.py: a clean word for "stupid", "shut up", "gosh" and their like, and what stands for a word nobody listed."""
import re
import unittest

import everyday
import lexicon
import lineword
import plainword
import sillyword
import slotfit

MILD, SILLY, TABLE = plainword.MILD, sillyword.SILLY, plainword.TABLE
BEFORE = ("", "He is a ", "You ", "I ", "to ", "my ", "the ", "that's so ", "went ", "burn ", "a ", "an ", "is ", "this is a ", "get off your ")
AFTER = ("", ".", " you.", " me out.", " door", " out", " to say it.", " it", " dog", " around", " of a day", " chance", " no", " with it", " rock", " about her")


def said(line, table=MILD):
    return sillyword.put(line.replace("[", sillyword.OPEN).replace("]", sillyword.CLOSE), None, table)


def answers(choices):
    return sorted(set(x for b in BEFORE for a in AFTER for x in (choices(b, a) if callable(choices) else choices)))


class EveryWord(unittest.TestCase):
    ALL = [(name, was, new) for name, words in (("plain", everyday.PLAIN), ("silly", everyday.SILLY), ("plain", everyday.PHRASES_PLAIN),
                                                ("silly", everyday.PHRASES_SILLY)) for was, some in words.items() for new in answers(some)]

    def test_none_is_a_word_that_g_mutes(self):
        lx, forms = lexicon.Lexicon(), slotfit._forms()
        for name, was, new in self.ALL:
            for part in re.findall(r"[a-z']+", new.lower()) + [new.lower()]:
                self.assertNotIn(part, forms, (name, was, new))
                self.assertIsNone(lx.match_any(part), (name, was, new))

    def test_none_sounds_like_the_one_it_stands_for(self):
        for name, was, new in self.ALL:
            self.assertFalse(sillyword.too_close(was, new), (name, was, new))

    def test_every_word_the_film_lists_write_out_has_one_in_every_list(self):
        for base in slotfit.SPELLED:
            word = base.replace("_", " ")
            for table in (MILD, SILLY, TABLE):
                self.assertNotIn(sillyword.OPEN, said("He said [%s] to it." % "] [".join(word.split()), table), word)

    def test_both_lists_have_the_same_words(self):
        self.assertEqual(set(everyday.PLAIN), set(everyday.SILLY))
        self.assertEqual(set(everyday.PHRASES_PLAIN), set(everyday.PHRASES_SILLY))


class WhatItDoesInItsSentence(unittest.TestCase):
    def test_the_same_word_in_two_places(self):
        for line, want in (("He's a [mad] horse.", "He's a wild horse."), ("I'm [mad] about boats.", "I'm wild about boats."), ("She drove them [mad].", "She drove them wild."),
                           ("I [hate] to ask.", "I dread to ask."), ("I [hate] boats.", "I can't stand boats."), ("They don't [hate] boats.", ("They don't dislike boats.", "They don't loathe boats.")),
                           ("Don't [freak] out.", "Don't flip out."), ("It [freaked] him out.", "It wigged him out."), ("A [freak] storm.", "A strange storm."),
                           ("You can't [fool] him.", "You can't trick him."), ("The poor [fool].", "The poor fella."), ("Quit [fooling] around.", "Quit goofing around."),
                           ("This boat gives me the [creeps].", "This boat gives me the shivers."), ("They [creep] up on us.", "They sneak up on us."),
                           ("Get off your [bum].", "Get off your behind."), ("I have a [bum] knee.", "I have a bad knee."), ("Can I [bum] a ride?", "Can I borrow a ride?"),
                           ("What the [heck] is it?", "What the blazes is it?"), ("A [heck] of a boat.", "A blazes of a boat."), ("[Heck], no!", "Blazes, no!"),
                           ("[Dang] it!", "Doggone it!"), ("This [dang] boat.", "This doggone boat."), ("Oh my [gosh]!", "Oh my goodness!"),
                           ("[Shut] [up]!", ("Hush!", "Pipe down!")), ("Then [poof], no boat.", "Then whoosh, no boat."), ("The [knob] broke.", "The handle broke."),
                           ("A [hump] in the road.", "A hill in the road."), ("[Fat] chance.", "Small chance.")):
            self.assertIn(said(line), (want,) if isinstance(want, str) else want, line)

    def test_a_first_half_stays_where_only_the_word_is_muted(self):
        self.assertEqual(said("Some [crazy-ass] boat.", TABLE), "Some crazy boat.")
        self.assertEqual(said("Some [crazy-ass] boat.", MILD), "Some wild boat.")


class ByHowStrongItIs(unittest.TestCase):
    """A word nobody listed: only where the place says what kind of word it is."""

    def test_a_person_a_deed_and_a_colour(self):
        for word, before, after, kind, want in (
                ("wuzzle", "He's a ", ".", "slur", "fella"), ("wuzzles", "Those ", " again.", "slur", "fellas"), ("wuzzle", "That ", " driver.", "slur", "local"),
                ("wuzzling", "They were ", " all night.", "sexual", "kissing"), ("wuzzled", "He ", " her.", "sexual", "kissed"), ("wuzzle", "I want to ", " her.", "sexual", "kiss"),
                ("wuzzle", "Look at his ", ".", "sexual", "thing"), ("wuzzle", "You ", "!", "crude", "rascal"), ("wuzzling", "That ", " boat!", "profanity", "doggone"),
                ("wuzzle", "Oh ", ", no.", "crude", None), ("wuzzle", "Give me ", " now.", "sexual", None), ("wuzzle", "He's a ", ".", None, None)):
            self.assertEqual(everyday.default(word, before, after, kind), want, (before, word, after, kind))

    def test_the_mark_of_the_films_list_says_how_strong(self):
        row = {"start_frame": 0, "end_frame": 48, "text": "He's a %s." % lineword.MASK, "muted": ["wuzzle"]}
        mark = {"category": "language", "decision": "mute", "label": "slur", "start_frame": 10, "end_frame": 20}
        self.assertEqual(sillyword.bare(lineword.slots(row, [mark], "G")), "He's a fella.")
        self.assertIn(sillyword.OPEN, lineword.slots(row, [dict(mark, label="other")], "G"))
        self.assertIn(sillyword.OPEN, lineword.slots(row, [mark, dict(mark, label="crude")], "G"), "two marks that differ say nothing")


if __name__ == "__main__":
    unittest.main()
