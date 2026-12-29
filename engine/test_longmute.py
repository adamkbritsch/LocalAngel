"""The lines of a mute that is far longer than its word (longmute.py)."""
import unittest
from fractions import Fraction

import longmute

RATE = Fraction(24, 1)


def line(a, b, text, name="sub0001"):
    return {"id": name, "start_frame": int(round(a * 24)), "end_frame": int(round(b * 24)), "text": text}


def mute(a, b, *lines, **more):
    """A wide row of muteword.cover, in seconds."""
    return dict({"ids": ["m1"], "start_frame": int(a * 24), "end_frame": int(b * 24), "word": None, "wide": True,
                 "lines": list(lines), "from": "subtitles", "why": ""}, **more)


def word(text, a, b):
    return {"text": text, "start_cs": a * 100.0, "end_cs": b * 100.0}


def spread(text, a, b):
    """The words of `text`, one after another from `a` to `b` seconds, as the first pass has them."""
    words = text.split()
    step = (b - a) / len(words)
    return [word(w, a + i * step, a + (i + 1) * step - .02) for i, w in enumerate(words)]


class Case(unittest.TestCase):
    def made(self, rows, words=(), moments=(), never=None):
        if never is None:
            never = [[r["start_frame"] / 24.0, r["end_frame"] / 24.0] for r in rows]
        return longmute.lines(rows, moments, list(words), RATE, never)


class LongMuteTests(Case):
    def test_each_line_is_said_on_its_own_time_and_before_the_next(self):
        a, b = self.made([mute(10, 20, line(11, 13, "Stop right there."), line(14, 16, "It's the same ballpark."))])
        self.assertEqual((a["text"], b["text"]), ("Stop right there.", "It's the same ballpark."))
        self.assertEqual((a["lo"], b["lo"], b["hi"]), (11 * 48000, 14 * 48000, 20 * 48000))
        self.assertTrue(a["lo"] < a["hi"] < b["lo"])
        self.assertEqual((a["kind"], a["captions"], a["said"]), ("long", [], [11, 13]))
        self.assertNotEqual(a["id"], b["id"])

    def test_a_sentence_over_two_captions_is_said_once_through(self):
        got, = self.made([mute(10, 20, line(11, 13, "Any of you fudging pretzels move,"),
                               line(13.1, 16, "and I'll execute every\nlast one of you!"))])
        self.assertEqual(got["text"], "Any of you fudging pretzels move, and I'll execute every last one of you!")
        self.assertEqual(got["said"], [11, 16])

    def test_two_people_in_one_caption_are_two_lines(self):
        a, b = self.made([mute(10, 20, line(11, 13, "- I didn't.\n- Yes, you did."))])
        self.assertEqual((a["text"], b["text"]), ("I didn't.", "Yes, you did."))
        self.assertLessEqual(a["said"][1], b["said"][0])

    def test_what_a_word_already_covers_is_not_said_again(self):
        """cleanword.sentences says one word in a mute up to LONG_MUTE_S, and every mute of one word."""
        short = mute(10, 14, line(11, 13, "Oh, fudge me."), word="fudge")
        plain = mute(20, 21, line(19, 22, "What the fudge?"), word="fudge", wide=False)
        self.assertEqual(self.made([short, plain]), [])
        self.assertEqual(len(self.made([dict(short, end_frame=17 * 24)])), 1)

    def test_a_mute_nobody_is_known_to_speak_in_has_no_line(self):
        self.assertEqual(self.made([mute(10, 20, why="nobody can tell")]), [])

    def test_a_remark_is_left_silent_until_its_lines_are_cleared(self):
        """Its talk is sexual line by line, and a clean word for each act does not change that."""
        rows = [mute(10, 20, line(11, 13, "I'll do that for you.")), mute(30, 40, line(31, 33, "Stop right there."))]
        said = {"category": "language", "decision": "mute", "start_frame": 15 * 24, "end_frame": 18 * 24,
                "vidangel": {"remark": "Somebody talks of it.", "slot": True}}
        self.assertEqual([u["text"] for u in self.made(rows, moments=[said])], ["Stop right there."])
        self.assertEqual(len(self.made([dict(rows[0], cleared=True)], moments=[said])), 1)
        for other in (dict(said, decision="keep"), dict(said, vidangel=None),
                      dict(said, vidangel={"slot": True}, text="damn / god")):
            self.assertEqual(len(self.made(rows, moments=[other])), 2)

    def test_a_mark_that_names_no_word_is_for_the_talk_itself(self):
        """Drive has one such stretch, and the line it was made for would have been said again."""
        rows = [mute(10, 20, line(11, 13, "What's one of those doing in here?"))]
        said = {"category": "language", "decision": "mute", "start_frame": 10 * 24, "end_frame": 20 * 24, "text": "",
                "vidangel": {"slot": True, "confirmed": False}}
        self.assertEqual(self.made(rows, moments=[said]), [])
        self.assertEqual(len(self.made([dict(rows[0], cleared=True)], moments=[said])), 1)


class EdgeTests(Case):
    """What the film itself still says of a line is not said twice."""

    def text(self, row, words):
        return [u["text"] for u in self.made([row], words)]

    def test_the_words_before_the_mute_stay_the_films(self):
        row = mute(12, 20, line(10, 13, "I specifically reminded you\nnot to forget the flipping watch!"))
        u, = self.made([row], spread("I specifically reminded you not to forget", 10, 12))
        self.assertEqual((u["text"], u["lo"], u["said"]), ("the flipping watch!", 12 * 48000, [10, 13]))
        self.assertFalse(u.get("late"))

    def test_the_words_after_the_mute_stay_the_films(self):
        row = mute(5, 12, line(10, 14, "They just said that he had given you a rub."))
        u, = self.made([row], spread("given you a rub", 12, 14))
        self.assertEqual((u["text"], u["hi"], u["late"]), ("They just said that he had", 12 * 48000, True))

    def test_a_word_the_first_pass_heard_wrong_is_no_matter(self):
        """Only where the film stops or begins again has to be known."""
        row = mute(12.5, 20, line(10, 13, "There's money here. You can't lose."))
        self.assertEqual(self.text(row, spread("money here. He can't", 10.4, 12.4)), ["lose."])

    def test_a_line_whose_place_nobody_can_tell_is_not_said(self):
        row = mute(12, 20, line(10, 14, "You read the Bible, Brett?"), line(15, 17, "Then listen."))
        self.assertEqual(self.text(row, spread("Yes! Yes!", 10.2, 11.8)), ["Then listen."])
        self.assertEqual(self.text(row, []), ["Then listen."])          # two seconds of it, and nobody heard a word

    def test_a_caption_that_is_up_a_little_early_is_said_whole(self):
        row = mute(10, 20, line(9.8, 12, "I love you, Pumpkin."))
        u, = self.made([row])
        self.assertEqual((u["text"], u["lo"]), ("I love you, Pumpkin.", 10 * 48000))

    def test_a_line_the_film_says_to_the_end_is_not_said(self):
        row = mute(12.9, 20, line(10, 13, "One in my left eyebrow."))
        self.assertEqual(self.text(row, spread("one in my left eyebrow", 10, 12.8)), [])
        self.assertEqual(self.text(mute(12, 20, line(10, 12.05, "Come here.")), []), [])

    def test_the_first_of_two_people_may_be_the_films_and_the_second_not(self):
        row = mute(12, 20, line(10, 14, "- Are you ready to go?\n- Shut the fudge up."))
        u, = self.made([row], spread("Are you ready to go?", 10, 11.9))
        self.assertEqual(u["text"], "Shut the fudge up.")
        self.assertGreater(u["said"][0], 11.5)

    def test_a_line_is_said_inside_the_one_mute_it_is_in(self):
        """A stretch may be two mutes a frame apart, and the film is heard between them."""
        row = mute(10, 20, line(11, 13, "Stop right there."))
        u, = self.made([row], never=[[10, 12], [12.1, 20]])
        self.assertGreaterEqual(u["lo"], int(12.1 * 48000))


if __name__ == "__main__":
    unittest.main()
