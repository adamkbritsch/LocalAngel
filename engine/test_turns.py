"""Which seconds of a caption are whose (turns.py)."""
import unittest

import turns


def word(text, a, b, exact=None):
    w = {"text": text, "start_cs": a * 100.0, "end_cs": b * 100.0}
    return dict(w, exact_cs=[exact[0] * 100.0, exact[1] * 100.0]) if exact else w


def cue(a, b, text, track="s1"):
    return {"track": track, "start_cs": a * 100.0, "end_cs": b * 100.0, "text": text}


class SharesTests(unittest.TestCase):
    PEOPLE = ["- Is that your car?", "- No, my sister's."]
    HEARD = [word("Is", 9.8, 10.2), word("that", 10.2, 10.4), word("your", 10.4, 10.6), word("car?", 10.6, 11.2),
             word("No,", 11.0, 11.9), word("my", 11.9, 12.1), word("sister's.", 12.1, 12.9)]

    def test_each_has_the_time_their_own_words_were_heard_in(self):
        """Shared out by the letters it was more than 0.3 s off in every third caption of two films."""
        one, two = turns.shares(10, 13, self.PEOPLE, self.HEARD)
        self.assertEqual((one.begin, one.own), (10, [10, 11.0]))
        self.assertEqual((two.begin, two.own), (11.1, [11.1, 13]))
        self.assertEqual((one.end, two.end), (11.1, 13))

    def test_a_word_whose_edges_were_measured_is_exactly_there(self):
        heard = self.HEARD[:3] + [word("car?", 10.6, 11.2, (10.7, 10.95)), word("No,", 11.0, 11.9, (11.5, 11.7))] + self.HEARD[5:]
        one, two = turns.shares(10, 13, self.PEOPLE, heard)
        self.assertEqual((one.own, two.own), ([10, 10.95], [11.5, 13]))

    def test_a_word_heard_wrong_on_one_side_does_not_matter(self):
        for i, w in ((3, "cart?"), (3, "bus?"), (4, "Oh,")):
            heard = list(self.HEARD)
            heard[i] = dict(heard[i], text=w)
            one, two = turns.shares(10, 13, self.PEOPLE, heard)
            self.assertTrue(10.6 <= one.own[1] <= 11.1 <= two.own[0] <= 11.2, (w, one, two))

    def test_what_the_next_caption_says_again_is_not_taken_for_it(self):
        heard = [word("He", 9.7, 9.9), word("can.", 9.9, 10.15), word("Yes,", 10.2, 10.5), word("you", 10.5, 10.7),
                 word("can.", 10.7, 11.4), word("Yes,", 11.5, 12.0), word("you", 12.0, 12.2), word("can,", 12.2, 12.5)]
        one, two = turns.shares(10, 11.4, ["- I can't.", "- Yes, you can."], heard)
        self.assertEqual(one.own, [10, 10])                    # a tenth of a second is nobody's voice
        self.assertAlmostEqual(two.own[0], 10.3)

    def test_where_it_was_not_heard_only_what_is_surely_theirs(self):
        for heard in ([], [word("Mumble", 10.5, 12)], None):
            one, two = turns.shares(10, 16, self.PEOPLE, heard)
            self.assertLess(one.own[1] + 1.0, two.own[0])
            self.assertEqual((one.own[0], two.own[1]), (10, 16))
            self.assertTrue(one.own[1] < two.begin < two.own[0])
        one, two = turns.shares(10, 11, self.PEOPLE, [])
        self.assertEqual((one.own, two.own), ([10, 10], [11, 11]))


class OfTests(unittest.TestCase):
    HEARD = [word("You", 9.8, 10.2), word("would", 10.2, 10.4), word("go?", 10.4, 11.0), word("Yeah.", 11.0, 11.8),
             word("Yeah.", 11.8, 12.8)]
    CUES = [cue(8, 9.9, "I will drive there tonight."), cue(10, 13, "-You would go?\n-Yes. Yes."),
            cue(10, 13, "Tu irais ?", "s2")]

    def test_one_persons_caption_is_all_theirs(self):
        t, = turns.of(["I will drive there tonight."], 8, 9.9, self.CUES, self.HEARD)
        self.assertEqual((t.begin, t.end, t.own, t.alone), (8, 9.9, [8, 9.9], True))

    def test_the_other_person_is_there_though_their_line_was_left_out(self):
        """A "Yes. Yes." is no line of its own, and the whole caption was held to be the one's who asked:
        the question came in the voice of whoever answers it."""
        t, = turns.of(["You would go?"], 10, 13, self.CUES, self.HEARD)
        self.assertEqual((t.begin, t.own, t.alone), (10, [10, 11.0], False))
        cues = [cue(10, 13, "-Yes. Yes.\n-You would go?")]
        heard = [word("Yeah.", 9.8, 10.4), word("Yeah.", 10.4, 11.2), word("You", 11.2, 11.7), word("would", 11.7, 12), word("go?", 12, 12.6)]
        t, = turns.of(["You would go?"], 10, 13, cues, heard)
        self.assertEqual((t.begin, t.own), (11.3, [11.3, 13]))

    def test_a_line_in_other_words_is_still_told_from_the_others(self):
        t, = turns.of(["You'd leave?"], 10, 13, [cue(10, 13, "-You'd bloody leave?\n-Yes. Yes.")], [])
        self.assertEqual(t.begin, 10)
        t, = turns.of(["Something else."], 10, 13, [cue(10, 13, "-You would go?\n-Yes. Yes.")], self.HEARD)
        self.assertEqual(t.own[0], t.own[1])                   # nobody knows whose it is, and nobody guesses

    def test_a_caption_that_is_black_for_a_part_of_its_time(self):
        a, b = turns.of(["- You would go?", "- Yes, at once."], 10.8, 13, [cue(10, 13, "-You would go?\n-Yes, at once.")],
                        self.HEARD)
        self.assertEqual((a.begin, a.own[0], b.begin), (10.8, 10.8, 11.1))

    def test_a_film_without_captions(self):
        a, b = turns.of(["- You would go?", "- Yes, at once."], 10, 13, [], self.HEARD)
        self.assertEqual((a.own, b.begin), ([10, 11.0], 11.1))


if __name__ == "__main__":
    unittest.main()
