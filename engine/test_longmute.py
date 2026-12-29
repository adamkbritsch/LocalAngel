"""The lines of a mute that is far longer than its word (longmute.py)."""
import unittest
from fractions import Fraction

import lexicon
import longmute

LX = lexicon.Lexicon()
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
    def made(self, rows, words=(), moments=(), never=None, cues=None):
        if never is None:
            never = [[r["start_frame"] / 24.0, r["end_frame"] / 24.0] for r in rows]
        return longmute.lines(rows, moments, list(words), RATE, never, cues)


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

    def test_each_of_two_people_is_asked_after_by_their_own_words(self):
        """The first one's line came in the voice of the second: most of its share by letters was theirs."""
        heard = [word("He", 10.7, 10.9), word("can.", 10.9, 11.2), word("Yes,", 11.2, 11.5), word("you", 11.5, 11.8),
                 word("can.", 11.8, 12.8)]
        a, b = self.made([mute(10, 20, line(11, 13, "- I can't.\n- Yes, you can."))], heard)
        self.assertEqual(a["said"], [11, 11])                  # too little of it to know a voice by
        self.assertEqual((b["said"], b["lo"]), ([11.3, 13], int(11.3 * 48000)))
        cues = [{"track": "s1", "start_cs": 1100, "end_cs": 1300, "text": "- Yes. Yes.\n- You did it."}]
        heard = [word("Yeah.", 10.7, 11.3), word("Yeah.", 11.3, 11.9), word("You", 11.9, 12.2), word("did", 12.2, 12.4), word("it.", 12.4, 13)]
        u, = self.made([mute(10, 20, line(11, 13, "You did it."))], heard, cues=cues)
        self.assertEqual((u["said"], u["lo"]), ([12, 13], 12 * 48000))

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

    def text(self, row, words, cues=None):
        return [u["text"] for u in self.made([row], words, cues=cues)]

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
        row = mute(10, 20, line(9.8, 12, "I miss you, Sunshine."))
        u, = self.made([row])
        self.assertEqual((u["text"], u["lo"]), ("I miss you, Sunshine.", 10 * 48000))

    def test_the_films_word_at_the_edge_may_lie_beside_the_captions_time(self):
        """A caption comes up late or goes early by a word, and it would have been heard twice."""
        front, back = mute(10, 20, line(9.8, 12, "I miss you, Sunshine.")), mute(5, 10, line(8, 10.2, "I guess it's over."))
        self.assertEqual(self.text(front, [word("I", 9.4, 9.9)]), ["miss you, Sunshine."])
        self.assertEqual(self.text(back, [word("over", 9.95, 10.6)]), ["I guess it's"])
        # Only the line's own word, and only right there.
        self.assertEqual(self.text(front, [word("Fine", 9.4, 9.9)]), ["I miss you, Sunshine."])
        self.assertEqual(self.text(front, [word("I", 8.4, 8.9)]), ["I miss you, Sunshine."])

    def test_the_whole_run_tells_where_the_film_begins_again_and_not_one_word(self):
        """By one word, an "a" that stands twice in the line, most of the line was left to the film, which
        is muted there. The next caption's first words are heard in this one's time."""
        row = mute(5, 12, line(10, 13, "She was keeping a hundred clocks in a warehouse"))
        heard = [word("a", 12, 12.1), word("ware", 12.1, 12.3), word("house.", 12.3, 12.6), word("She", 12.6, 12.8),
                 word("was", 12.8, 13)]
        u, = self.made([row], heard)
        self.assertEqual((u["text"], u["late"]), ("She was keeping a hundred clocks in", True))
        self.assertEqual(self.text(row, heard[:3]), ["She was keeping a hundred clocks in"])

    def test_a_sentence_the_film_began_before_its_caption_is_not_begun_again(self):
        row = mute(12, 20, line(11.9, 13.5, "Can I bring you a cup of tea?"))
        self.assertEqual(self.text(row, [word("I", 10.95, 11.1), word("bring", 11.1, 11.95)]), ["you a cup of tea?"])

    def test_what_is_another_captions_is_no_beginning_of_this_one(self):
        """Said twice is better than never."""
        row = mute(12, 20, line(11.9, 13.5, "Hold on, sailor, I am coming."))
        self.assertEqual(self.text(row, spread("Hold on", 11, 11.6), [
            {"track": "s1", "start_cs": 1000, "end_cs": 1150, "text": "Hold on."},
            {"track": "s1", "start_cs": 1190, "end_cs": 1350, "text": "Hold on, sailor, I am coming."}]),
            ["Hold on, sailor, I am coming."])
        # And heard in this one's time already, it is no word this line should have had.
        row = mute(5, 10, line(8, 10.5, "I guess it's over."))
        after = {"track": "s1", "start_cs": 1050, "end_cs": 1200, "text": "Fine, let us go."}
        self.assertEqual(self.text(row, [word("Fine,", 10.2, 10.45)], [after]), ["I guess it's over."])
        self.assertEqual(self.text(row, [word("Fine,", 10.2, 10.45)]), [])

    def test_a_word_said_twice_running_is_counted_twice(self):
        row = mute(12, 20, line(10, 14, "No, no, not the blue one, please."))
        self.assertEqual(self.text(row, spread("No, no,", 10.5, 11.9)), ["not the blue one, please."])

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


class ListenTests(unittest.TestCase):
    """Where the voiceprint may listen inside a long mute, to tell who is speaking and for nothing else."""

    def spans(self, rows, cues=None, words=(), moments=(), never=None):
        if cues is None:
            cues = [dict(self.cue(l["start_frame"] / 24.0, l["end_frame"] / 24.0, l["text"])) for r in rows for l in r["lines"]]
        if never is None:
            never = [[r["start_frame"] / 24.0, r["end_frame"] / 24.0] for r in rows]
        return longmute.listen(rows, moments, cues, list(words), RATE, never, LX)

    @staticmethod
    def cue(a, b, text, track="s1"):
        return {"track": track, "start_cs": a * 100, "end_cs": b * 100, "text": text}

    ROW = mute(10, 20, line(11, 13, "Stop right there."), line(14, 16, "It's a darn shame."))
    CUES = [cue.__func__(11, 13, "Stop right there."), cue.__func__(14, 16, "It's a damn shame.")]

    def test_only_a_line_without_a_listed_word_is_listened_to(self):
        self.assertEqual(self.spans([self.ROW], self.CUES), [[11, 13]])

    def test_a_quarter_of_a_second_from_any_that_has_one(self):
        row = mute(10, 20, line(11, 14, "Stop right there."), line(14, 16, "It's a darn shame."))
        cues = [self.cue(11, 14, "Stop right there."), self.cue(14, 16, "It's a damn shame.")]
        self.assertEqual(self.spans([row], cues), [[11, 13.75]])

    def test_nor_where_the_first_pass_heard_one(self):
        self.assertEqual(self.spans([self.ROW], self.CUES, [word("shit", 12, 12.2)]), [])
        self.assertEqual(self.spans([self.ROW], self.CUES, [word("shit", 10.7, 10.9)]), [[11.15, 13]])
        self.assertEqual(self.spans([self.ROW], self.CUES, [word("stop", 12, 12.2)]), [[11, 13]])

    def test_nor_where_another_subtitle_has_one(self):
        self.assertEqual(self.spans([self.ROW], self.CUES + [self.cue(11, 13, "Stop right there, bitch.", "s2")]), [])

    def test_nor_where_a_word_is_muted_that_nobody_wrote_down(self):
        placed = {"category": "language", "decision": "mute", "start_frame": 12 * 24, "end_frame": 13 * 24, "text": "damn"}
        self.assertEqual(self.spans([self.ROW], self.CUES, moments=[placed]), [[11, 11.75]])

    def test_a_line_that_had_to_be_worded_anew_is_not_listened_to(self):
        """Something in it is not for this level, whatever our list says of its words."""
        row = mute(10, 20, line(11, 13, "They kissed."))
        self.assertEqual(self.spans([row], [self.cue(11, 13, "They slept together.")]), [])
        self.assertEqual(self.spans([row], []), [])

    DAMN = [cue.__func__(14, 18, "It's a damn shame to go home.")]
    HOME = mute(10, 20, line(14, 18, "It's a darn shame to go home."))

    @staticmethod
    def on(text, a, b, **by):
        return {"category": "language", "decision": "mute", "start_frame": int(a * 24), "end_frame": int(b * 24),
                "text": text, "vidangel": by}

    def test_the_rest_of_a_line_whose_listed_word_has_its_place(self):
        """Its place is a mute put on it, or its edges in the sound (wordplace.py), and the rest of the line
        is nobody's swear word."""
        self.assertEqual(self.spans([self.HOME], self.DAMN), [])
        self.assertEqual(self.spans([self.HOME], self.DAMN, moments=[self.on("damn", 15, 15.5)]), [[14, 14.75], [15.75, 18]])
        here = word("damn", 15, 15.25)
        self.assertEqual(self.spans([self.HOME], self.DAMN, [dict(here, placed=True)]), [[14, 14.75], [15.5, 18]])
        self.assertEqual(self.spans([self.HOME], self.DAMN, [here]), [])                      # whisper's own time will not do
        self.assertEqual(self.spans([self.HOME], self.DAMN, [here], [self.on("damn", 14.5, 15.5)]), [[14, 14.25], [15.75, 18]])
        self.assertEqual(self.spans([self.HOME], self.DAMN, moments=[self.on("damn", 15, 15.5, slot=True)]), [])

    def test_every_listed_word_needs_its_own_place(self):
        cues = [self.cue(14, 18, "It's a damn shame, damn it all.")]
        row = mute(10, 20, line(14, 18, "It's a darn shame, darn it all."))
        first, second = self.on("damn", 15, 15.5), self.on("damn", 16.5, 17)
        self.assertEqual(self.spans([row], cues, moments=[first]), [])
        self.assertEqual(self.spans([row], cues, moments=[first, second]), [[14, 14.75], [15.75, 16.25], [17.25, 18]])
        # One said once and known twice, by its mute and by its sound, is one.
        self.assertEqual(self.spans([row], cues, [dict(word("damn", 15.1, 15.3), placed=True)], [first]), [])
        self.assertEqual(self.spans([self.HOME], self.DAMN, moments=[self.on("shit", 15, 15.5)]), [])  # another word

    def test_a_listed_word_only_another_track_has_needs_its_place_too(self):
        cues = self.DAMN + [self.cue(14, 18, "It's a damn shame to go home, bitch.", "s2")]
        self.assertEqual(self.spans([self.HOME], cues, moments=[self.on("damn", 15, 15.5)]), [])
        self.assertEqual(self.spans([self.HOME], cues, moments=[self.on("damn", 15, 15.5), self.on("bitch", 17, 17.5)]),
                         [[14, 14.75], [15.75, 16.75], [17.75, 18]])

    def test_a_line_worded_anew_for_more_than_its_listed_words_is_left_alone(self):
        row = mute(10, 20, line(14, 18, "They darn well kissed at home."))
        cues = [self.cue(14, 18, "They damn well slept together at home.")]
        self.assertEqual(self.spans([row], cues, moments=[self.on("damn", 15, 15.5)]), [])

    def test_only_inside_the_mute_and_only_a_long_one(self):
        """What is outside is heard anyway, and a mute of one word has its word there."""
        row = mute(12, 20, line(11, 14, "Stop right there."))
        self.assertEqual(self.spans([row]), [[12, 14]])
        self.assertEqual(self.spans([dict(row, wide=False, word="darn")]), [])

    def test_never_where_the_talk_itself_is_taken_away(self):
        said = {"category": "language", "decision": "mute", "start_frame": 240, "end_frame": 480, "text": "",
                "vidangel": {"slot": True, "remark": "Somebody talks of it."}}
        self.assertEqual(self.spans([self.ROW], self.CUES, moments=[said]), [])


if __name__ == "__main__":
    unittest.main()
