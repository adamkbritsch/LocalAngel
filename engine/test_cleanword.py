"""Which sentence each muted word is said again in (cleanword.py)."""
import unittest
from fractions import Fraction

import cleanword

RATE = Fraction(24, 1)


def mute(a, b, word, line=None, wide=False, name="sub0001"):
    """A row of muteword.cover: seconds, the clean word, and the line it stands in."""
    lines = [] if line is None else [{"id": name, "start_frame": int(line[0] * 24), "end_frame": int(line[1] * 24),
                                      "text": line[2]}]
    return {"ids": ["m1"], "start_frame": int(a * 24), "end_frame": int(b * 24), "word": word, "wide": wide,
            "lines": lines, "from": "subtitles", "why": ""}


def cue(a, b, text, track="s1"):
    return {"start_cs": a * 100.0, "end_cs": b * 100.0, "text": text, "track": track}


LINE = (10, 14, "Put out the flipping\ncigarette. I'm eating.")


class SentenceTests(unittest.TestCase):
    def made(self, rows, cues=(), words=(), never=None):
        if never is None:
            never = [[r["start_frame"] / 24.0, r["end_frame"] / 24.0] for r in rows]
        return cleanword.sentences(rows, list(cues), list(words), RATE, never)

    def test_a_word_is_said_in_its_line(self):
        s, = self.made([mute(12, 13, "flipping", LINE)])
        self.assertEqual(s["line"], "Put out the flipping cigarette. I'm eating.")
        self.assertTrue(9.5 <= s["a"] < 10 and 14 < s["b"] <= 14.5)
        g, = s["gaps"]
        self.assertEqual((g["lo"], g["hi"], g["word"]), (12 * 48000, 13 * 48000, "flipping"))
        self.assertEqual((g["start_frame"], g["end_frame"]), (288, 312))

    def test_two_words_of_one_line_are_said_together(self):
        s, = self.made([mute(11, 11.5, "fudging", (10, 14, "a fudging piece of shrimp")),
                        mute(13, 13.5, "shrimp", (10, 14, "a fudging piece of shrimp"))])
        self.assertEqual([g["word"] for g in s["gaps"]], ["fudging", "shrimp"])
        self.assertEqual(s["line"], "a fudging piece of shrimp")
        self.assertEqual(len(set(g["id"] for g in s["gaps"])), 2)

    def test_a_short_line_is_heard_with_its_neighbours(self):
        """"Oh, fudge." alone is too little of a voice."""
        s, = self.made([mute(10.5, 11.5, "fudge", (10, 11.6, "Oh, fudge."))],
                       cues=[cue(4, 6, "Far away."), cue(8, 9.8, "Come on.\nLet's go."), cue(10, 11.6, "Oh, ****."),
                             cue(12, 14, "No. No."), cue(8, 9, "Other", "s9")])
        self.assertEqual(s["line"], "Come on. Let's go.\nOh, fudge.\nNo. No.")
        self.assertTrue(s["a"] < 8 and s["b"] > 14 and s["a"] > 6)

    def test_a_short_line_beside_another_mute_is_said_with_that_ones_line(self):
        """"Shut the fudge up, you flipping monkey": each alone had too little voice beside it
        (Drive, 1:15:48)."""
        a = mute(12, 13, "fudge", (10, 13.4, "Shut the fudge up,"))
        b = mute(14, 15, "flipping", (13.5, 15.6, "you flipping monkey."), name="sub0002")
        s, = self.made([a, b])
        self.assertEqual((s["line"], len(s["gaps"])), ("Shut the fudge up, you flipping monkey.", 2))
        s, = self.made([a, b], never=[[11.9996, 13.0004], [13.9996, 15.0004]])      # rounded elsewhere
        self.assertEqual(len(s["gaps"]), 2)
        far = mute(24, 25, "flipping", (23.5, 25.6, "you flipping monkey."), name="sub0002")
        self.assertEqual(len(self.made([a, far])), 2)

    def test_what_the_first_pass_heard_outside_the_mutes_goes_with_it(self):
        """Beside a mute there may be a third of a second of a line, and a listener makes nothing of it
        (Drive, 0:32:24). Never a word whose middle is muted, by this mute or by any other."""
        def word(a, b, text, **more):
            return dict(more, start_cs=a * 100.0, end_cs=b * 100.0, text=text)
        words = [word(5, 5.5, "Before."), word(10, 10.5, "Put"), word(11, 12.4, "out", exact_cs=[1150.0, 1190.0]),
                 word(12.2, 12.8, "swear", placed=True), word(12.9, 13.6, "cigarette."), word(13.6, 13.7, "-"),
                 word(14.1, 14.3, "other"), word(20, 21, "After.")]
        s, = self.made([mute(12, 13, "flipping", LINE)], words=words, never=[[12, 13], [14, 14.4]])
        self.assertEqual(s["heard"], [["Put", 10.0, 10.5], ["out", 11.5, 11.9], ["cigarette.", 12.9, 13.6]])
        other, = self.made([mute(12, 13, "flipping", LINE)], words=words[:2], never=[[12, 13], [14, 14.4]])
        self.assertNotEqual(s["of"], other["of"])

    def test_where_somebody_else_may_begin_to_speak_the_line_breaks(self):
        """A caption is one person, two with dashes, and goes on in the next one unless it has ended:
        a word is never said in the voice of who speaks before or after."""
        def line(*texts):
            rows = [mute(12, 12.5, "fudge", (11, 13, "Oh, fudge."))]
            cues = [cue(6.0 + 2.5 * i if i < 2 else 13.1, 8.4 + 2.5 * i if i < 2 else 15, t) for i, t in enumerate(texts)]
            return self.made(rows, cues=cues)[0]["line"]
        self.assertEqual(line("", "I say it's a", ""), "I say it's a Oh, fudge.")
        self.assertEqual(line("", "", "and so on"), "Oh, fudge.\nand so on")
        self.assertEqual(line("", "I say it...", ""), "I say it...\nOh, fudge.")
        s, = self.made([mute(12, 12.5, "Fudge", (10, 13, "- What did he say?\n- Fudge you."))])
        self.assertEqual(s["line"], "What did he say?\nFudge you.")
        self.assertEqual(s["turns"], [None, None])          # nobody knows when the second begins

    def test_who_breaks_off_and_takes_it_up_again_is_one_person(self):
        """Then what is heard after the mute tells whose word it is (Drive, 1:03:53). All four places like
        it in the subtitles of two films are one person's."""
        def line(first, then):
            return self.made([mute(12, 12.5, "Fudge", (11, 13, first))], cues=[cue(13.1, 15, then)])[0]
        s = line("Fudge, we can't...", "We can't leave the boat here.")
        self.assertEqual((s["line"], s["turns"]), ("Fudge, we can't... We can't leave the boat here.", [[11.0, 15.0]]))
        self.assertEqual(line("Fudge, and then--", "...then it sank.")["line"], "Fudge, and then-- ...then it sank.")
        for first, then in (("Fudge, we can't...", "Can't what?"),           # one word again is an answer
                            ("Fudge, we can't.", "We can't leave the boat here."),
                            ("Fudge, we can't...", "- We can't leave the boat here."),
                            ("Fudge, we can't...", "Leave the boat here.")):
            self.assertEqual(line(first, then)["turns"], [[11.0, 13.0], [13.1, 15.0]], then)

    def test_and_when_each_has_the_word_is_told(self):
        s, = self.made([mute(12, 12.5, "fudge", (11, 13, "Oh, fudge."))],
                       cues=[cue(9.5, 10.2, "I say"), cue(10.3, 10.9, "it's a"), cue(13.2, 15, "No.")])
        self.assertEqual((s["line"], s["turns"]), ("I say it's a Oh, fudge.\nNo.", [[9.5, 13.0], [13.2, 15.0]]))

    def test_never_across_another_mute(self):
        """A muted stretch nothing is said in is nobody's voice, and ends what is listened to."""
        s, = self.made([mute(12, 13, "flipping", LINE)], never=[[9.9, 10.5], [12, 13], [13.9, 15]])
        self.assertEqual((s["a"], s["b"]), (10.5, 13.9))

    def test_what_has_no_word_or_is_a_long_stretch_is_not_a_word(self):
        """The rest of its line can be said in a mute that is wider than its word, up to a point."""
        self.assertEqual(self.made([mute(12, 18, "flipping", LINE, wide=True), mute(20, 21, None)]), [])
        self.assertEqual(self.made([mute(12, 14, "Golly", None, wide=True)]), [])
        s, = self.made([mute(12, 14, "flipping", LINE, wide=True)])
        self.assertEqual(s["gaps"][0]["word"], "flipping")

    def test_a_word_nobody_has_the_line_of_is_heard_with_what_is_round_it(self):
        s, = self.made([mute(12, 13, "Golly")])
        self.assertEqual(s["line"], "")
        self.assertTrue(s["a"] <= 9 and s["b"] >= 16)

    def test_no_sentence_is_longer_than_the_model_says_well(self):
        rows = [mute(10 + 4 * i, 10.5 + 4 * i, "fudge", (9 + 4 * i, 13 + 4 * i, "Line %d fudge." % i), name="s%d" % i)
                for i in range(6)]
        got = self.made(rows)
        self.assertEqual(sum(len(s["gaps"]) for s in got), 6)
        for s in got:
            self.assertLessEqual(s["b"] - s["a"], cleanword.LONGEST_S + 1.0)

    def test_it_stays_inside_one_mute(self):
        """Two mutes a frame apart are one row of muteword's: the frame between them is the film's."""
        s, = self.made([mute(12, 13, "flipping", LINE)], never=[[12, 12.25], [12.29, 13]])
        g, = s["gaps"]
        self.assertEqual((g["lo"], g["hi"]), (int(round(12.29 * 48000)), 13 * 48000))

    def test_the_start_of_the_film_is_the_start(self):
        s, = self.made([mute(.5, 1, "fudge", (0, 3, "Oh, fudge you all."))])
        self.assertEqual(s["a"], 0.0)

    def test_what_is_kept_is_kept_for_the_same_sentence_only(self):
        one, = self.made([mute(12, 13, "flipping", LINE)])
        two, = self.made([mute(12, 13, "flipping", LINE)])
        other, = self.made([mute(12, 13, "frizzling", LINE)])
        self.assertEqual(one["of"], two["of"])
        self.assertNotEqual(one["of"], other["of"])


if __name__ == "__main__":
    unittest.main()
