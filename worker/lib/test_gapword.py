"""One word of a sentence said again in its mute (gapword.py): what is said there, and whether it
was."""
import unittest

import numpy as np

import gapword


class SwallowedTests(unittest.TestCase):
    """The mute takes more than the word: what it took of its neighbours is said again with it."""

    LINE = "Put out the flipping cigarette. I'm eating."

    def said(self, line, words, heard):
        return gapword.parts(line, words, heard)

    def test_a_word_alone_when_nothing_else_is_gone(self):
        self.assertEqual(self.said(self.LINE, ["flipping"], ["Put out the", "Cigarette, I'm eating."]),
                         ["Put out the", "flipping", "cigarette. I'm eating."])

    def test_the_neighbours_the_mute_took_are_said_with_it(self):
        self.assertEqual(self.said(self.LINE, ["flipping"], ["Put out.", "I'm eating."]),
                         ["Put out", "the flipping cigarette.", "I'm eating."])

    def test_a_neighbour_heard_as_another_word_is_still_there(self):
        self.assertEqual(self.said(self.LINE, ["flipping"], ["Put out a", "cigarette, I'm eating."]),
                         ["Put out the", "flipping", "cigarette. I'm eating."])

    def test_what_the_subtitle_leaves_out_is_read_as_it_is_heard(self):
        self.assertEqual(self.said(self.LINE, ["flipping"], ["Hey, put out the", "cigarette, man, I'm eating"]),
                         ["Hey, Put out the", "flipping", "cigarette. man, I'm eating."])

    def test_beside_a_mute_the_line_is_believed_and_not_the_listener(self):
        """A stretch that begins or ends in the middle of a sentence is misheard there (live-caught
        2026-12-29: "Granted" for "grand", "What?" for "you?", "Get out of here" for "out of here":
        the model said what it was given)."""
        self.assertEqual(self.said("We paid 300 fudging grand for it.", ["fudging"], ["We pay 300", "Granted for it."]),
                         ["We pay 300", "fudging", "grand for it."])
        self.assertEqual(self.said("Come on, man. Where the hiccup are you?", ["hiccup"], ["Come on, man.", "What?"]),
                         ["Come on, man.", "Where the hiccup are", "you?"])
        self.assertEqual(self.said("Nino, get the fudge out of here.", ["fudge"], ["Nino!", "Get out of here"]),
                         ["Nino,", "get the fudge", "out of here."])

        self.assertEqual(self.said("Get the fudge out of my fudging house.", ["fudge", "fudging"],
                                   ["", "Get out of mine", "house"]),
                         ["", "Get the fudge", "out of my", "fudging", "house."])
        self.assertEqual(self.said("We paid 300 fudging grand for this piece of shrimp now.", ["fudging", "shrimp"],
                                   ["We paid 300", "Granted for this piece off", "now"]),
                         ["We paid 300", "fudging", "grand for this piece of", "shrimp", "now."])

    def test_nothing_is_heard_but_the_line_is_all_there(self):
        self.assertEqual(self.said("How's the frizzling leg?", ["frizzling"], ["", ""]),
                         ["", "How's the frizzling leg?", ""])

    def test_words_a_listener_runs_together_are_told_by_their_letters(self):
        """One word heard where the line has three: all three were heard."""
        line = "laugh at her frizzling jokes, and that's it."
        for heard in ("Clothes, laughter.", "laughter"):
            got = gapword.parts(line, ["frizzling"], [heard, "jokes, and that's it."])
            self.assertEqual(got[1], "frizzling", heard)
            self.assertIn("laugh at her", got[0])
        got = gapword.parts("They all want to play frizzling games", ["frizzling"], ["They all wanna", "games"])
        self.assertEqual(got[1], "play frizzling")

    def test_a_shorter_way_of_saying_it_keeps_the_nearest_words(self):
        self.assertEqual(gapword.nearest("How's the frizzling leg?", "frizzling", 14), "the frizzling")
        self.assertEqual(gapword.nearest("How's the frizzling leg?", "frizzling", 99), "How's the frizzling leg?")
        self.assertEqual(gapword.nearest("How's the frizzling leg?", "frizzling", 3), "frizzling")

    def test_what_there_is_no_time_for_in_a_mute_is_beside_it(self):
        self.assertEqual(gapword.around("They frizzling drown them in that", "frizzling", 14),
                         ("", "They frizzling", "drown them in that"))
        self.assertEqual(gapword.around("How's the frizzling leg?", "frizzling", 14), ("How's", "the frizzling", "leg?"))
        self.assertEqual(gapword.around("How's the frizzling leg?", "frizzling", 99),
                         ("", "How's the frizzling leg?", ""))

    def test_what_a_mute_took_of_somebody_elses_line_is_known(self):
        _said, (own,) = gapword.lay("Not on your frizzling lawn.\nNow, come on, help me.", ["frizzling"],
                                    ["Not on your", "Come on, help me."])
        self.assertEqual(own.others, ("", "Now,"))
        _said, (own,) = gapword.lay(self.LINE, ["flipping"], ["Put out.", "I'm eating."])
        self.assertEqual(own.others, ("", ""))
        self.assertEqual(gapword.nearest("golly", "golly", 3), "golly")

    def test_a_figure_is_said_longer_than_it_is_written(self):
        self.assertEqual(gapword.nearest("We paid 300 fudging", "fudging", 15), "fudging")

    def test_a_clean_word_the_line_has_only_part_of(self):
        """The word may be the transcript's and the line the subtitles' (Drive, 0:21:59)."""
        self.assertEqual(self.said("Fudge you eating food in my fudging restaurant?",
                                   ["Fudge you eating local", "fudging"], ["I can't lose.", "Good.", "restaurant"])[1:],
                         ["Fudge you eating food in", "my", "fudging", "restaurant?"])

    def test_nothing_is_said_in_two_mutes(self):
        self.assertEqual(self.said("Forget you! Go on and forget you too!", ["Forget", "forget"], ["", "", "you too"]),
                         ["", "Forget you! Go on and", "", "forget", "you too!"])

    def test_the_words_of_somebody_else_are_not_said(self):
        """The line breaks where another may begin to speak. What a mute took of him stays away."""
        said, own = gapword.lay("What did he say?\nFudge you, man.", ["Fudge"], ["What did he", "man"])
        self.assertEqual(said, ["What did he", "Fudge you,", "man."])
        self.assertEqual([o[:3] for o in own], [(True, True, 1)])

    def test_a_line_that_is_all_in_its_mute_is_nobodys(self):
        said, own = gapword.lay("What did he say?\nFudge you.\nCome on.", ["Fudge"], ["What did he say", "come on"])
        self.assertEqual((said[1], own[0][:3]), ("Fudge you.", (False, False, 1)))
        self.assertIsNone(gapword.lay("", ["Fudge"], ["What", "come on"])[1])
        _said, own = gapword.lay("Fudge you, and fudge him.", ["Fudge", "fudge"], ["", "", ""])
        self.assertEqual([o.heard for o in own], [False, False])

    def test_two_mutes_in_one_sentence(self):
        self.assertEqual(self.said("We pay 300 fudging grand for this piece of shrimp?", ["fudging", "shrimp"],
                                   ["We pay 300", "grand for this piece", ""]),
                         ["We pay 300", "fudging", "grand for this piece", "of shrimp?", ""])

    def test_the_same_word_twice_is_each_in_its_place(self):
        self.assertEqual(self.said("Fudge this and fudge that.", ["Fudge", "fudge"], ["", "this and", "that"]),
                         ["", "Fudge", "this and", "fudge", "that."])

    def test_no_line_or_a_line_without_the_word_is_the_word_between_what_is_heard(self):
        for line in ("", "Something else is written here."):
            self.assertEqual(self.said(line, ["golly"], ["Listen to me.", "Listen to me, Shan."]),
                             ["Listen to me", "golly", "Listen to me, Shan."])

    def test_a_break_in_the_line_stays_a_break(self):
        self.assertEqual(self.said("Well... heck, no.", ["heck,"], ["Well", "no"]), ["Well...", "heck,", "no."])


class LetterTests(unittest.TestCase):
    """The letters say on which side of a mute a word of the line is (byletters.stretch): then the line alone
    says which word it is. Nothing a listener makes up is given to the voice."""

    def said(self, line, words, heard, reach):
        return gapword.lay(line, words, heard, reach)[0]

    def test_the_words_beside_each_mute_are_the_lines(self):
        self.assertEqual(gapword.sides("Come on.\nWhere the fudge is he?", ["fudge"]), [["Come", "on.", "Where", "the"], ["is", "he?"]])
        self.assertEqual(gapword.sides("Fudge this and fudge that.", ["Fudge", "fudge"]), [[], ["this", "and"], ["that."]])
        self.assertIsNone(gapword.sides("Something else.", ["fudge"]))
        self.assertIsNone(gapword.sides("", ["fudge"]))

    def test_a_question_word_is_the_subtitles(self):
        """Drive, 0:04:58: the first pass had "What the" there, a second too early."""
        line = "Come on.\nWhere the fudge is he? Come on."
        self.assertEqual(self.said(line, ["fudge"], ["on. What the", "he? Come on."], [(0, 2), (1, 4)]),
                         ["Come on.", "Where the fudge is", "he? Come on."])
        self.assertEqual(self.said(line, ["fudge"], ["on. What the", "he? Come on."], [(0, 4), (1, 4)]),
                         ["Come on. Where the", "fudge is", "he? Come on."])

    def test_what_the_film_says_itself_is_not_said_again(self):
        """Pulp Fiction, 0:34:16: a quarter of a second, and a listener made "Thank you." of it."""
        self.assertEqual(self.said("What the fudge is this house?", ["fudge"], ["Thank you.", "house"], [(0, 2), (2, 3)]),
                         ["What the", "fudge is this", "house?"])

    def test_what_is_heard_too_much_between_two_words_stays(self):
        """A subtitle leaves words out; what the line has there is what is said there."""
        self.assertEqual(self.said("I told him the fudge is gone.", ["fudge"], ["I then told Jim the", "is gone"], [(0, 4), (0, 2)]),
                         ["I then told him the", "fudge", "is gone."])
        self.assertEqual(self.said("I told him the fudge is gone.", ["fudge"], ["Yes. I told him the", "is gone now"], [(0, 4), (0, 2)]),
                         ["Yes. I told him the", "fudge", "is gone. now"])

    def test_nothing_of_the_line_beside_it_is_what_is_heard_there(self):
        self.assertEqual(self.said("The fudge is gone.", ["fudge"], ["Hello, you.", "is gone"], [(0, 0), (0, 2)]),
                         ["Hello, you.", "The fudge", "is gone."])
        self.assertEqual(self.said("The fudge is gone.", ["fudge"], ["Hello. The", "is gone"], [(0, 0), (0, 2)]),
                         ["Hello.", "The fudge", "is gone."])

    def test_nothing_between_two_mutes_is_said_in_the_first(self):
        self.assertEqual(self.said("Fudge this and fudge that.", ["Fudge", "fudge"], ["", "", "that"], [(0, 0), (0, 0), (0, 1)]),
                         ["", "Fudge this and", "", "fudge", "that."])
        self.assertEqual(self.said("Fudge this and fudge that.", ["Fudge", "fudge"], ["", "and", "that"], [(0, 0), (1, 2), (0, 1)]),
                         ["", "Fudge this", "and", "fudge", "that."])

    def test_somebody_elses_words_are_theirs(self):
        said, own = gapword.lay("What did he say?\nFudge you, man.", ["Fudge"], ["What did he", "man"], [(0, 3), (1, 2)])
        self.assertEqual((said, own[0].others), (["What did he", "Fudge you,", "man."], ("say?", "")))


class CallTests(unittest.TestCase):
    """Subtitles leave out an "Oh," or a "Hey,". The film still says it beside the mute, so a take that was
    right had a word too many (Pulp Fiction, 1:14:28: six of six)."""

    def told(self, said, before, after=("", "")):
        """`before` and `after` the mute: (what the worker hears, what the first pass heard)."""
        return gapword.calls(said, [before[0], after[0]], [before[1], after[1]])

    def test_a_call_that_both_heard_right_beside_the_mute_is_the_films(self):
        said = ["He left.", "Shoot,", "Scotty, that is bad."]
        self.assertEqual(self.told(said, ("He left. Oh,", "left. Oh,")), ["He left. Oh,", "Shoot,", "Scotty, that is bad."])
        self.assertEqual(self.told(said, ("He left.", "left."), ("Hey, Scotty", "Hey, Scotty")),
                         ["He left.", "Shoot,", "Hey, Scotty, that is bad."])
        self.assertEqual(self.told(["", "Shoot!", ""], ("Oh!", "Oh")), ["Oh!", "Shoot!", ""])
        self.assertEqual(self.told(["Oh, he left us there.", "Shoot,", "Scotty."], ("Oh, he left us there. Oh,", "there. Oh,")),
                         ["Oh, he left us there. Oh,", "Shoot,", "Scotty."])      # the line's own is another one

    def test_no_other_word_is(self):
        said = ["He left.", "Shoot,", "Scotty, that is bad."]
        for before in (("He left. Oh,", "left."), ("He left.", "left. Oh,"),       # one of them only
                       ("He left us", "left us"), ("Oh, he left", "Oh, he left"), ("", "")):
            self.assertEqual(self.told(said, before), said, before)
        for there in (["He left, oh,", "shoot,", "Scotty."], ["He left.", "Oh, shoot,", "Scotty."]):
            self.assertEqual(self.told(there, ("He left. Oh,", "left. Oh,")), there)      # it has it already
        there = ["He left.", "Shoot,", "Scott. Hey, come here."]                          # and here, further on
        self.assertEqual(self.told(there, ("", ""), ("Hey, come here.", "Hey, come here.")), there)


class HeardTests(unittest.TestCase):
    """Accept a take only if exactly the words are heard."""

    PARTS = ["Put out the", "flipping", "cigarette. I'm eating."]

    def wrong(self, heard, parts=None):
        return gapword.wrong(parts or self.PARTS, 1, heard)[0]

    def test_the_word_in_its_place(self):
        self.assertEqual(self.wrong("Put out the flipping cigarette, I'm eating."), "")

    def test_what_is_wrong_outside_the_mute_is_the_films_own(self):
        self.assertEqual(self.wrong("Foot out the flipping cigarette, I am eating"), "")

    def test_another_word_no_word_or_a_word_more_is_not_it(self):
        for heard in ("Put out the fucking cigarette, I'm eating.", "Put out the cigarette, I'm eating.",
                      "Put out the flipping hot cigarette, I'm eating.", "Put out the the flipping cigarette",
                      "Put out the flip cigarette. I'm eating.", "", "Put out the clipping cigarette, I'm eating"):
            self.assertNotEqual(self.wrong(heard), "", heard)

    def test_the_next_persons_word_at_its_edge_is_the_films(self):
        """The mute was thought to have taken it, and there it is (Pulp Fiction, 0:57:24)."""
        said, others = ["Put out the", "flipping", "come on."], ("Hey,", "Now,")
        for heard in ("Put out the flipping. Now come on.", "Put out the. Hey, flipping come on.",
                      "Put out the. Hey, flipping. Now come on."):
            self.assertNotEqual(gapword.wrong(said, 1, heard)[0], "", heard)
            self.assertEqual(gapword.wrong(said, 1, heard, others), ("", "flipping"), heard)
        for heard in ("Put out the fucking. Now come on.", "Put out the flipping. Not come on.",
                      "Put out the flipping shit. Now come on.", "Put out the flipping shit come on.",
                      "Put out the now flipping come on.", "Put out the. Now come on."):
            self.assertNotEqual(gapword.wrong(said, 1, heard, others)[0], "", heard)

    def test_a_made_up_word_is_written_as_the_listener_likes(self):
        for word, heard in (("mother-clucker", "mother clucker"), ("ding-dang", "dingdang"), ("Jeez", "Geez"),
                            ("googly", "googley"), ("frizzling", "frizling")):
            self.assertEqual(self.wrong("you %s you" % heard, ["you", word, "you"]), "", heard)

    def test_the_mute_alone_may_leave_to_the_film_what_the_film_says(self):
        """The line's words the model did not say in the mute are there if something is heard where they
        belong: that is the film (Drive, 0:31:10)."""
        said = ["We're in business.", "We paid 300 fudging", "grand for this."]
        whole = "We're in business. They pay 300 fudging grand for this."
        self.assertEqual(gapword.alone(said, 1, "fudging", "300 fudging.", whole), "")
        self.assertEqual(gapword.alone(said, 1, "fudging", "We paid 300 fudging.", whole), "")
        for alone, sentence in (("300 fudging", "We're in business. 300 fudging grand for this."),   # a word short
                                ("300", whole), ("300 fucking", whole), ("They pay 300 fudging", whole), ("", whole)):
            self.assertTrue(gapword.alone(said, 1, "fudging", alone, sentence), (alone, sentence))

    def test_what_is_heard_in_the_mute_is_told(self):
        self.assertEqual(gapword.wrong(self.PARTS, 1, "Put out the fucking cigarette, I'm eating.")[1], "fucking")
        self.assertEqual(gapword.wrong(self.PARTS, 1, "Put out the flipping cigarette")[1], "flipping")
        self.assertEqual(gapword.wrong(self.PARTS, 1, "Put out the cigarette, I'm eating.")[1], "")


class SoundTests(unittest.TestCase):
    def test_the_word_is_as_long_as_its_mute_and_as_loud_as_the_line(self):
        n = 48000
        t = np.arange(n) / 24000.0
        real = (.02 * np.sin(2 * np.pi * 200 * t)).astype(np.float32)
        take = (.1 * np.sin(2 * np.pi * 200 * t)).astype(np.float32)[:n - 300]     # the vocoder's own length
        real[20000:28000] = 0
        y = gapword.cut(take, real, [(20000, 28000)], 0, 16001)
        self.assertEqual(len(y), 16001)
        self.assertAlmostEqual(float(np.abs(y[2000:-2000]).max()), .02, delta=.001)
        self.assertEqual((float(y[0]), float(y[-1])), (0.0, 0.0))

    def test_a_shouted_word_does_not_break_the_film(self):
        real = np.full(48000, .5, dtype=np.float32)
        take = np.full(48000, .1, dtype=np.float32)
        take[20000:28000] = .9
        self.assertLessEqual(float(np.abs(gapword.cut(take, real, [(20000, 28000)], 0, 16000)).max()), .9)


if __name__ == "__main__":
    unittest.main()
