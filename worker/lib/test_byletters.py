"""Which words of a line the film still says beside a mute, told by letters, with made-up scores: fifty frames
a second, a letter every other frame, as the aligner speaks up (run_align.py)."""
import unittest

import numpy as np

import byletters

VOCAB = dict((c, i) for i, c in enumerate(["<pad>", "|"] + list("ABCDEFGHIJKLMNOPQRSTUVWXYZ'")))
SURE, NOT = np.log(.93), -14.0                     # as sure of what is not said as the real one is


def sound(text, quiet=3):
    """What the aligner says of somebody saying `text`, with a pause before and after it."""
    out = [0] * quiet
    for word in text.upper().split():
        for c in word:
            out += [VOCAB[c], 0]
        out += [1, 0]
    x = np.full((len(out) + quiet, len(VOCAB)), NOT)
    for t, i in enumerate(out + [0] * quiet):
        x[t, i] = SURE
    return x


def said(text, line, **k):
    line = line.split()
    i, j = byletters.stretch(sound(text) if isinstance(text, str) else text, line, VOCAB, **k)
    return " ".join(line[i:j])


BEFORE, AFTER = {"to": False}, {"since": False}        # beside the first mute, and beside the last


class StretchTests(unittest.TestCase):
    def test_what_is_said_up_to_a_mute(self):
        self.assertEqual(said("come on", "Come on. Where the", since=False), "Come on.")
        self.assertEqual(said("come on where the", "Come on. Where the", since=False), "Come on. Where the")
        self.assertEqual(said("come on where", "Come on. Where the", since=False), "Come on. Where")

    def test_and_from_a_mute_on(self):
        self.assertEqual(said("he come on", "is he? Come on.", to=False), "he? Come on.")
        self.assertEqual(said("is he come on", "is he? Come on.", to=False), "is he? Come on.")

    def test_between_two_mutes_both_ends_are_open(self):
        self.assertEqual(said("grand for this", "300 grand for this piece of"), "grand for this")

    def test_nothing_of_the_line_is_heard(self):
        for text in ("", "z"):
            self.assertEqual(said(text, "Where the", since=False), "", text)
            self.assertEqual(said(text, "is he?", to=False), "", text)
        self.assertEqual(byletters.stretch(sound("where"), [], VOCAB), (0, 0))

    def test_what_begins_like_the_word_is_the_word_and_another_sound_is_not(self):
        """The rest of it is in the mute, or the subtitle has it otherwise: it is not said a second time."""
        for text in ("come on what", "come on whe", "come on there"):
            self.assertEqual(said(text, "Come on. Where", since=False), "Come on. Where", text)
        for text in ("come on", "come on uh", "come on w"):
            self.assertEqual(said(text, "Come on. Where", since=False), "Come on.", text)

    def test_a_word_the_subtitle_has_otherwise_costs_no_other(self):
        """A subtitle is not always what is said, and what is said right beside the mute still is."""
        self.assertEqual(said("i dunno what the", "I do not know what the", since=False), "I do not know what the")
        self.assertEqual(said("is this man place", "is this place, buddy?", to=False)[:13], "is this place")

    def test_what_is_mumbled_is_said_too(self):
        """One word in eight that is plainly there has letters nobody would swear to; it was said twice."""
        x = sound("come where")
        at = [t for t in range(len(x)) if x[t].argmax() == VOCAB["W"]][0]
        for t in range(at, at + 10):
            x[t, x[t].argmax()] = np.log(.05)
            x[t, 0] = np.log(.9)
        self.assertEqual(said(x, "Come where", since=False), "Come where")
        self.assertEqual(said("come", "Come where", since=False), "Come")

    def test_a_word_cut_in_two_goes_where_the_most_of_it_is(self):
        x = sound("come where", 0)
        self.assertEqual(said(x[:-3], "Come where", since=False), "Come where")
        self.assertEqual(said(x[:11], "Come where", since=False), "Come")

    def test_a_figure_is_anything(self):
        """How "300" is said nobody spells: the words round it tell."""
        self.assertEqual(said("we paid three hundred", "We paid 300", since=False)[:7], "We paid")


class ScoreTests(unittest.TestCase):
    def test_a_word_that_is_said_is_sure_and_another_is_not(self):
        good = byletters.scores(sound("what the fudge"), ["What", "the", "fudge"], VOCAB)
        self.assertTrue(min(good) > -.5, good)
        bad = byletters.scores(sound("what fudge"), ["What", "the", "fudge"], VOCAB)
        self.assertTrue(bad[1] < -3 and bad[2] > -.5, bad)

    def test_no_room_for_the_words_is_no_word(self):
        self.assertEqual(byletters.scores(sound("a", 0)[:2], ["What", "the"], VOCAB), [byletters.NOT_SAID] * 2)


if __name__ == "__main__":
    unittest.main()
