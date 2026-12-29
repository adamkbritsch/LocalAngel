#!/usr/bin/python3
"""Tests for engine/remark.py: which sentences a tag about a remark means. The lines are the films' own."""
import unittest

import lexicon
import remark

LX = lexicon.Lexicon()


class SexTests(unittest.TestCase):
    def test_lines_that_are_sexual(self):
        for t in ("He wouldn't be able to find pussy in a whorehouse.", "So, what'd he do, fuck her?",
                  "Then why you trying to fuck him like a bitch, Brett?", "Well, he don't like to be fucked",
                  "It's as if it turns every part of your body into the tip of a penis.", "Helps fellatio.",
                  "It's a sex thing.", "One in my lip. One in my clit.", "Did it involve the F-word?",
                  "Go home, jerk off, and that's all you're gonna do.", "Giving me oral pleasure?",
                  "Well, let\u2019s not start sucking each other\u2019s dicks quite yet.", "Let's fuck.",
                  "He's fucking a maid.", "Eating a bitch out and giving a bitch a foot massage"):
            self.assertTrue(remark.sexual(t, LX), t)

    def test_lines_that_are_not_whatever_words_are_in_them(self):
        """One of these taken for the remark would leave the real one audible beside it."""
        for t in ("Fuck you!", "What the fuck his problem is", "You fucked with me.", "I'm fucked.",
                  "We fucking did it.", "Let's do it. Right now, right here.", "Fuck me! Fuck me!",
                  "Any of you fucking pricks move,", "You fu-- Jesus Christ.", "I didn't call you a mongoloid.",
                  "It's fucking his.", "Eating a bitch of a sandwich", "Shut the fuck up.", "", None):
            self.assertFalse(remark.sexual(t, LX), t)

    def test_acts_that_are_named_by_no_word_of_the_list(self):
        for t in ("She said she eats ass.", "Would you eat her ass?", "He put a finger in my ass.", "I came so hard.",
                  "Is that a sloppy top?", "She gives great head.", "He likes getting head.", "I slept with her.",
                  "Did you sleep with him?", "He's sleeping with somebody.", "We made love.", "They make love.",
                  "Doggy style.", "They were having an affair.", "He had an affair with her.", "She's a virgin.",
                  "I lost my virginity."):
            self.assertTrue(remark.sexual(t, LX), t)
        for t in ("Get your ass in here and eat.", "The rain came so hard we stopped.", "Move your ass.",
                  "I came so far.", "He has a stick up his ass.", "It came so hard to me.",
                  "Off with her head.", "He gives the orders, head down.", "She gave me her head start.",
                  "She slept with the light on.", "I slept with her dog.", "You made love look easy.",
                  "It was a formal affair.", "The virgin forest.", "That is an affair of state.",
                  "He's getting head cold after head cold."):
            self.assertFalse(remark.sexual(t, LX), t)

    def test_an_insult_is_one_only_for_a_tag_about_insults(self):
        self.assertFalse(remark.sexual("You're a prick.", LX))
        self.assertTrue(remark.sexual("You're a prick.", LX, insult=True))

    def test_what_hides_in_ordinary_words_is_never_looked_for(self):
        for d, want in (("A man drops a sexual innuendo on a friend.", False),
                        ("A woman says something suggestive.", False),
                        ("A sign over the door promises nude dancing. ", False), ("Somebody talks about sex. ", True),
                        ("A man shouts a sexual insult at a driver.", True), ("A man is rude to a woman.", False),
                        ("A man says something hateful of a whole people.", False),
                        ("Two men discuss nude photographs.", True),
                        ("A woman complains of a sore breast.", True), (None, False)):
            self.assertEqual(remark.can_be_seen(d, ("sexual",)), want, d)
        self.assertFalse(remark.can_be_seen("Somebody talks about sex.", ("slur",)))
        self.assertFalse(remark.can_be_seen("Somebody talks about sex.", None))


class LineTests(unittest.TestCase):
    def _cue(self, text, a, b, track="s3"):
        return {"track": track, "text": text, "start_cs": a, "end_cs": b}

    def test_a_sentence_over_two_captions_is_one_line(self):
        got = remark.lines([self._cue("He don't like to be fucked", 100, 200), self._cue("by anybody.", 210, 300),
                            self._cue("What?", 310, 350), self._cue("I said", 400, 450),
                            self._cue("no.", 900, 950)])
        self.assertEqual([(l["text"], l["start_cs"], l["end_cs"]) for l in got],
                         [("He don't like to be fucked by anybody.", 100, 300), ("What?", 310, 350),
                          ("I said", 400, 450), ("no.", 900, 950)])

    def test_two_tracks_are_never_mixed(self):
        got = remark.lines([self._cue("He was", 100, 200), self._cue("He was here.", 105, 290, "s4"),
                            self._cue("here.", 210, 300)])
        self.assertEqual(sorted(l["text"] for l in got), ["He was here.", "He was here."])

    def test_what_is_no_caption_is_passed_over(self):
        self.assertEqual(remark.lines([None, 3, {}, self._cue("", 1, 2), self._cue("[music]", 1, 2),
                                       {"text": "a", "start_cs": "x"}]), [])

    def _find(self, cues, said=(), window=(0.0, 8.0)):
        words = [{"text": t, "start_cs": a, "end_cs": b} for t, a, b in said]
        got = remark.find({"remark": "Somebody talks about sex.", "family": ("sexual",), "window": window,
                           "ends": [window]}, cues, words, LX)
        return got and (got["start_cs"], got["end_cs"])

    def test_two_who_speak_are_not_answered_by_one_line(self):
        """The other's line may be the one of ordinary words beside it."""
        cues = [self._cue("I would not say no.", 100, 250), self._cue("I want to have sex.", 300, 450),
                self._cue("What a day.", 500, 600)]
        row = {"family": ("sexual",), "window": (0.0, 8.0), "ends": [(0.0, 8.0)], "stretch": False}

        def find(remark_, more=()):
            return remark.find(dict(row, remark=remark_), cues + list(more), [], LX)
        self.assertIsNotNone(find("A man makes sexual comments."))
        for d in ("A woman and a man make sexual comments.", "Two men make sexual comments.",
                  "Several people make sexual remarks."):
            self.assertIsNone(find(d), d)
            self.assertIsNotNone(find(d, [self._cue("She loves sex.", 620, 700)]), d)
        # The same line on the track beside it is no second one.
        self.assertIsNone(find("Two men make sexual comments.", [self._cue("I want to have sex.", 300, 450, "s4")]))
        # They talk ABOUT one thing: a line that shows it is the talk.
        self.assertIsNotNone(find("Two men talk about sex."))

    def test_the_slack_never_reaches_into_the_line_beside_it(self):
        """Drive 0:31:37: 0.2 s of "Shannon, sell him the car." was muted with it, so that whole line
        would have been said again."""
        before, line, after = (self._cue("Shannon, sell him the car.", 100, 290),
                               self._cue("He'd find no sex there.", 300, 500), self._cue("You know what?", 505, 600))
        self.assertEqual(self._find([before, line, after]), (290, 505))
        self.assertEqual(self._find([line]), (300 - remark.BEFORE_CS, 500 + remark.AFTER_CS))
        # A word that was HEARD there is his, whatever the captions say.
        start, end = self._find([before, line, after], [("He'd", 270, 285), ("find", 290, 300),
                                                        ("sex", 480, 500), ("there.", 505, 540)])
        self.assertTrue(250 <= start <= 260 and 550 <= end <= 560, (start, end))

    def test_a_line_that_ends_before_its_caption_goes_is_muted_only_as_long_as_it_is_said(self):
        line = self._cue("He'd find no sex there.", 300, 700)
        self.assertEqual(self._find([line], [("sex", 380, 400), ("there.", 420, 450)])[1],
                         450 + remark.AFTER_WORD_CS)


if __name__ == "__main__":
    unittest.main()
