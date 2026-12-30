#!/usr/bin/python3
"""seen.py: a swear word that is SEEN is looked for in the picture, and covered. The writing here is made up
or drawn by the test: no picture of a film and no sentence of VidAngel's is in this repository."""
# PARTS 4
import json
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from unittest import mock

import lexicon
import pass1
import pass2
import procs
import segmap
import seen
import settings
import versions
import views

LX = lexicon.Lexicon()
RATE = "24/1"
FIT = {"verdict": "fits", "scale": 1.0, "offset": 10.0, "offset_lo": 9.5, "offset_hi": 10.5}


def tag(start, end, says, leaf=74, tid=1, **more):
    return dict({"tag_id": tid, "leaf_id": leaf, "root": "Profanity", "mapped_to": "language", "type": "audiovisual",
                 "start": start, "end": end, "description": says, "seen": True}, **more)


def want(words=("fuck",), written=None, lo=100, hi=124, tid=1):
    return {"tag": tid, "words": frozenset(words), "written": written, "says": "", "first": lo, "last": hi}


def answer(*texts):
    return json.dumps([{"bbox_2d": [10, 20, 300, 60], "text_content": t} for t in texts])


def greys(pictures, size, vf):
    """[the grey levels of each of these stills, `size` of them, once `vf` has been at it]: one ffmpeg for them all."""
    folder = os.path.dirname(pictures[0])
    raw = subprocess.run([versions.FFMPEG, "-nostdin", "-v", "error", "-f", "image2", "-pattern_type", "glob", "-i",
                          os.path.join(folder, "f*.jpg"), "-vf", vf + ",format=gray", "-fps_mode", "passthrough", "-f", "rawvideo", "-"],
                         stdout=subprocess.PIPE, check=True).stdout
    at = dict((name, n) for n, name in enumerate(sorted(n for n in os.listdir(folder) if n.endswith(".jpg"))))
    return [bytearray(raw[size * n:size * (n + 1)]) for n in (at[os.path.basename(p)] for p in pictures)]


class WhatIsLookedForTests(unittest.TestCase):
    def test_only_a_mark_that_is_seen_is_looked_for(self):
        spoken = tag(60, 60, "f-word", leaf=61, tid=2)
        del spoken["seen"]
        got = seen.wants({"fit": FIT}, [spoken, tag(60, 66, "f-word"), None], RATE, 10 ** 6)
        self.assertEqual([w["tag"] for w in got], [1])

    def test_it_can_be_anywhere_its_slots_allow(self):
        """Six-second slots, the offset known to a second: 60 to 66 is 69.5 to 82.5, and the pad."""
        w = seen.wants({"fit": FIT}, [tag(60, 66, "f-word")], RATE, 10 ** 6)[0]
        self.assertLessEqual(w["first"], int(69.5 * 24))
        self.assertGreaterEqual(w["last"], int(82.5 * 24))
        self.assertLess(w["last"] - w["first"], 16 * 24)

    def test_never_outside_the_film(self):
        w = seen.wants({"fit": dict(FIT, offset=-3.0, offset_lo=-4.0, offset_hi=-2.0)}, [tag(0, 0, "f-word")], RATE, 60)[0]
        self.assertEqual((w["first"], w["last"]), (0, 60))
        self.assertEqual(seen.wants({"fit": FIT}, [tag(600, 600, "f-word")], RATE, 240), [])

    def test_the_word_is_known_by_what_was_written_and_by_its_hidden_leaf(self):
        def words(says, leaf):
            return seen.wants({"fit": FIT}, [tag(0, 0, says, leaf=leaf)], RATE, 10 ** 6)[0]["words"]
        self.assertIn("fuck", words("f-word", 74))
        self.assertIn("shit", words("sh*t", 77))
        self.assertIn("bitch", words("", 68))
        self.assertIn("fuck", words(None, 74))

    def test_a_sentence_only_tells_about_the_writing(self):
        """A list on a blackboard "with sexual words" has "sex" in one line of it, and what is beside that would stay."""
        for says in ("A blackboard has sexual words on it.", "A placard reads, Sexy Socks.", "A poster advertises a nightclub."):
            w = seen.wants({"fit": FIT}, [tag(0, 0, says, leaf=151)], RATE, 10 ** 6)[0]
            self.assertEqual((w["words"], w["written"], seen.question(w)), (frozenset(), None, None), says)


class TheQuestionTests(unittest.TestCase):
    def test_it_is_asked_for_the_word_and_what_stands_for_it(self):
        q = seen.question(want(("fuck",)))
        self.assertIn('the word "fuck" (', q)
        self.assertIn('"WTF"', q)
        self.assertNotIn("%", q)
        self.assertNotIn("WTF", seen.question(want(("shit",))))

    def test_a_mark_that_can_be_one_of_two_words_asks_for_either(self):
        self.assertIn('the word "christ" or "jesus" (', seen.question(want(("jesus", "christ"))))

    def test_a_word_no_list_of_ours_has_is_asked_for_as_it_was_meant(self):
        self.assertIn('the word "eggplant" (', seen.question(want((), ["eggplant"])))
        self.assertIn('the word "shut up" (', seen.question(want((), ["shut", "up"])))
        self.assertIn('the word "skank" (', seen.question(want((), ["sk*nk"])))
        self.assertIn('the word "qz*rk" (', seen.question(want((), ["qz*rk"])))

    def test_a_remark_names_no_word_to_ask_for(self):
        self.assertIsNone(seen.question(want(())))


class WhatTheModelReadTests(unittest.TestCase):
    def test_a_list_of_lines_with_their_places(self):
        self.assertEqual(seen.rows('```json\n[{"bbox_2d": [1, 2, 3, 4], "text_content": "GO HOME"}]\n```'),
                         [("GO HOME", (1, 2, 3, 4))])

    def test_no_writing_is_an_answer(self):
        for said in ("[]", "```json\n[]\n```", " [ ] "):
            self.assertEqual(seen.rows(said), [])

    def test_what_is_no_list_is_no_answer(self):
        """Nothing read and nothing answered are two things: the second was never looked at."""
        for said in (None, "", "There is a sign that says stop.", "{", '[{"text": 4}'):
            self.assertIsNone(seen.rows(said), said)

    def test_a_long_page_is_cut_off_and_its_whole_lines_still_count(self):
        """But what it had not come to nobody knows, and the last row says so."""
        two = [("Dear all", (10, 20, 300, 60)), ("Chapter one", (10, 20, 300, 60))]
        for rest in (', {"bbox_2d": [5, 5, 9, 9], "text_con', ', {"bbox_2d": [5, 5, 9, 9], "text_content": "Once', ", ", ""):
            self.assertEqual(seen.rows(answer("Dear all", "Chapter one")[:-1] + rest), two + [seen.BROKE_OFF], rest)
        self.assertEqual(seen.rows(answer("Dear all", "Chapter one")), two)
        self.assertIsNone(seen.rows('[{"bbox_2d": [375, 0, 788, 178], "text_content": "1.2.3.4.5.6.7.'), "it counted for ever")

    def test_a_row_nobody_can_read_is_missing_and_those_after_it_count(self):
        self.assertEqual(seen.rows('[{"bbox_2d": [1, 2, 3, 4], "text_content": "the "F" word"}, {"bbox_2d": [5, 6, 7, 8], "text_content": "ON"}]'),
                         [("ON", (5, 6, 7, 8)), seen.BROKE_OFF])

    def test_a_line_without_a_place_is_still_read(self):
        self.assertEqual(seen.rows('[{"text_content": "GO"}, {"bbox_2d": [3, 1], "text_content": "ON"}]'), [("GO", None), ("ON", None)])


class IsItTheWordTests(unittest.TestCase):
    def yes(self, text, *words):
        self.assertTrue(seen.holds(text, want(words), LX), text)

    def no(self, text, *words):
        self.assertFalse(seen.holds(text, want(words), LX), text)

    def test_the_word_and_what_is_built_on_it(self):
        for t in ("FUCK YOU", "Fuckwad", "BAD MOTHERFUCKER", "MOTHER FUCKER", "f*ck this", "F**K", "fuckin' A", "What the Fuck?!"):
            self.yes(t, "fuck")
        for t in ("SHITHEAD", "Bullsh*t", "holy shit."):
            self.yes(t, "shit")
        self.yes("a bunch of bitches", "bitch")
        self.yes("GO TO HELL", "hell")
        self.yes("kick ass", "ass")

    def test_as_people_paint_and_type_it(self):
        for t in ("F U C K", "F.U.C.K.", "FVCK", "FU CK", "fuuuuck", "phuck", "WTF? Really!?", "stfu", "#FML"):
            self.yes(t, "fuck")
        for t in ("SH1T", "$hit", "5HIT", "S H I T"):
            self.yes(t, "shit")
        self.yes("B!TCH", "bitch")
        self.yes("OMG", "god")
        self.yes("LMAO", "ass")
        self.yes("W.T.F.", "fuck")
        self.yes("F U C K  Y O U", "fuck")
        self.yes("GODDAMN IT", "god")
        self.yes("GODDAMN IT", "damn")

    def test_an_ordinary_word_is_never_it(self):
        for t in ("DUCK", "LUCKY BUCK", "Suffolk", "FUN", "truck stop", "of UCKFIELD", "F", ""):
            self.no(t, "fuck")
        for t in ("SHELL", "Hello", "shellfish", "MICHELLE", "HELLMANN'S"):
            self.no(t, "hell")
        for t in ("CLASS OF 86", "PASS", "Massachusetts", "grass", "as is"):
            self.no(t, "ass")
        for t in ("SHIFT", "SHIRT", "sh"):
            self.no(t, "shit")
        self.no("GODZILLA", "god")
        for t in ("455", "$100", "A55", "**", "C L A S S  O F", "A SS OFFICER", "AS SOON AS", "D.S.S."):
            self.no(t, "ass")
        for t in ("he'll", "HE'LL", "H E L L O"):
            self.no(t, "hell")

    def test_another_listed_word_is_not_the_marked_one(self):
        self.no("BULLSHIT", "fuck")

    def test_the_word_as_it_was_written_counts_where_no_list_has_it(self):
        w = want((), written=("sk*nk",))
        self.assertTrue(seen.holds("She's a skank", w, LX))
        self.assertFalse(seen.holds("skunk works", w, LX))      # stars stand for no ordinary word

    def test_a_piece_of_it_is_only_a_piece(self):
        """A hand over it, or the edge of the picture: "FUC". Never enough to say that this is the place."""
        w = want()
        for t in ("FUC", "UCK", "FU"):
            self.assertFalse(seen.holds(t, w, LX), t)
            self.assertTrue(seen.partly(t, w), t)
        for t in ("F", "FUN", "DUCK", "up", "", "a"):
            self.assertFalse(seen.partly(t, w), t)


class WhichFramesTests(unittest.TestCase):
    SHOTS = [(0, 90), (90, 400), (400, 404), (404, 2000)]
    LONG = [(0, 1000)]
    FRAMES = list(range(100, 341, 6))

    def test_four_looks_a_second_and_the_first_and_last_frame_of_every_shot(self):
        """A cut ends a black screen, so the frames either side of it are read and not guessed at."""
        got = seen.samples(380, 420, RATE, self.SHOTS)
        self.assertEqual((got[0], got[-1]), (380, 419))
        self.assertTrue(all(b - a <= 6 for a, b in zip(got, got[1:])))
        self.assertTrue({399, 400, 403, 404} <= set(got), got)
        self.assertEqual(got, sorted(set(got)))

    def test_where_our_subtitles_say_it_a_look_a_second_and_one_in_every_shot(self):
        got = seen.few(380, 620, RATE, self.SHOTS)
        self.assertEqual((got[0], len(got)), (380, 11))
        self.assertEqual([f for f in got if 400 <= f < 404], [402], "a shot of four frames is looked at too")
        self.assertTrue(all(b - a <= 24 for a, b in zip(got, got[1:])), got)
        self.assertEqual(seen.few(395, 398, RATE, self.SHOTS), [395])

    def test_a_faster_film_is_looked_at_as_often_a_second(self):
        self.assertLessEqual(len(seen.samples(0, 600, "60000/1001", [(0, 600)])), 42)

    def test_half_a_second_more_than_where_it_was_read(self):
        """A person still reads a word that a reader has lost: turned away, blurred, half out of the picture."""
        self.assertEqual(seen.covered([148, 154, 160], [], self.FRAMES, RATE, self.LONG), [(136, 173)])

    def test_two_places_two_seconds_apart_are_one_black_screen(self):
        self.assertEqual(len(seen.covered([148, 190], [], self.FRAMES, RATE, self.LONG)), 1)
        self.assertEqual(len(seen.covered([106, 330], [], self.FRAMES, RATE, self.LONG)), 2)

    def test_in_one_shot_it_was_there_between_two_looks_that_have_it(self):
        """Four seconds in which a sign is turned away or a face is before it. After a cut nobody can say that."""
        self.assertEqual(seen.covered([148, 244], [], self.FRAMES, RATE, self.LONG), [(136, 257)])
        self.assertEqual(seen.covered([148, 244], [], self.FRAMES, RATE, [(0, 200), (200, 1000)]), [(136, 161), (232, 257)])

    def test_a_piece_of_the_word_beside_it_is_the_word(self):
        self.assertEqual(seen.covered([160], [166, 172, 300], self.FRAMES, RATE, self.LONG), [(148, 185)])

    def test_a_cut_ends_it(self):
        frames = seen.samples(60, 140, RATE, self.SHOTS)
        self.assertEqual(seen.covered([f for f in frames if f < 90], [], frames, RATE, self.SHOTS), [(48, 90)])

    def test_no_scrap_of_its_shot_is_left_beside_a_cut(self):
        """Twelve frames of the very shot with the sign in it, between the cut and the black screen."""
        self.assertEqual(seen.covered([114], [], list(range(90, 400, 6)), RATE, self.SHOTS), [(90, 127)])


class ReadAgainTests(unittest.TestCase):
    """Asked for a word, the model now and then finds it in other writing (what is on a shirt, half of some red letters). So its places are
    shown once more, from near by, and everything that is written there is asked for: that question does not name the word."""
    SHOTS = [(0, 100), (100, 200)]
    PLACE = (.4, .4, .6, .5)

    def test_every_shot_it_was_read_in_is_asked_about_by_itself(self):
        word, other = ("FUCK", (400, 400, 600, 500)), ("OPEN", (0, 0, 90, 90))
        looked = {6: [other], 12: [word], 18: [other, word], 24: None, 30: [("fucker", None)], 120: [word], 126: [], 130: [seen.BROKE_OFF]}
        self.assertEqual(seen.places(want(lo=0, hi=200), looked, self.SHOTS, LX), [(12, self.PLACE), (18, self.PLACE), (120, self.PLACE)])

    def test_on_three_of_its_pictures_at_most(self):
        looked = dict((f, [("FUCK", (400, 400, 600, 500))]) for f in range(0, 96, 6))
        self.assertEqual([f for f, _at in seen.places(want(lo=0, hi=200), looked, self.SHOTS, LX)], [0, 48, 90])

    def test_in_the_time_that_is_marked_where_it_is_there(self):
        """That frees the rest of it. A shot that has it only outside is asked about as well: it may be other writing."""
        looked = dict((f, [("FUCK", (400, 400, 600, 500))]) for f in (6, 60, 150))
        self.assertEqual([f for f, _at in seen.places(want(lo=50, hi=100), looked, self.SHOTS, LX)], [60, 150])


class OtherWritingTests(unittest.TestCase):
    """Pulp Fiction 2:25:50 (2026-12-30): a wallet with the word on it was confirmed, and so the print of a university on a shirt in the
    next shot, which only the first question had taken for the word, got a black box as well. From near by the print reads the same at
    every look; on the dark wallet, where the word is, the model made up new words at each."""
    SHIRT = [["PLATO", "F.C.", "CA", "UG", "ARINA", "SANTA CRU"], ["FLATO", "F", "CA", "TF", "UG", "ARMINA", "SANTA CR", "RAT"],
             ["HAT", "HATO", "IF", "F.C.", "M", "DE", "FAC", "SANTACRUZ", "RINA"]]

    def other(self, *looks, **kw):
        def rows(lines):
            return None if lines is None else [seen.BROKE_OFF if t is None else (t, (0, 0, 9, 9)) for t in lines]
        return seen.other_writing(want(**kw), [(6 * n, rows(x)) for n, x in enumerate(looks)], LX)

    def test_a_print_that_reads_the_same_twice_is_no_swear_word(self):
        self.assertTrue(self.other(*self.SHIRT))
        self.assertTrue(self.other(["PLATO", "SANTACRU"], ["PLATO", "SANTACRO"]))

    def test_words_made_up_anew_at_each_look_say_nothing(self):
        self.assertFalse(self.other(["EAG", "NEVADA", "PURSES"], ["BOLD", "BOLD", "BOLD"], ["BIG BROTHER"]))
        self.assertFalse(self.other(["EGL", "VATURE", "COKER"], ["RADIO", "CABLE", "CABLE"], ["COSMOS"]))

    def test_one_word_read_twice_is_too_little(self):
        """A still picture is read wrong the same way each time."""
        self.assertFalse(self.other(["CANDY"], ["CANDY"], ["CANDY"]))
        self.assertFalse(self.other(["BOLD", "BOLD", "BOLD"], ["BOLD", "BOLD"]))

    def test_one_look_is_too_little(self):
        self.assertFalse(self.other(self.SHIRT[0]))
        self.assertFalse(self.other(self.SHIRT[0], None, []))
        self.assertFalse(self.other())

    def test_two_pieces_of_one_picture_are_one_look(self):
        rows = [(t, (0, 0, 9, 9)) for t in self.SHIRT[0]]
        self.assertFalse(seen.other_writing(want(), [(6, rows), (6, rows)], LX))
        self.assertTrue(seen.other_writing(want(), [(6, rows), (6, rows), (12, rows)], LX))

    def test_an_answer_that_broke_off_is_none(self):
        self.assertFalse(self.other(self.SHIRT[0], self.SHIRT[1] + [None]))

    def test_the_word_or_anything_like_it_at_one_look_keeps_the_place(self):
        """A page (The Girl with the Dragon Tattoo): "explain to me what the FOCK is", read so twice from near by."""
        page = ["please explain to me what", "Wennerstrom Group"]
        self.assertTrue(self.other(page, page))
        for said in ("the FOCK is", "FUCK", "FUC", "UCK", "FLICK", "FVCK", "MOTHERFOCKER", "F0CK", "F U C K", "F U G K"):
            self.assertFalse(self.other(page, page, [said]), said)
            self.assertFalse(self.other(page + [said], page), said)
        self.assertFalse(self.other(page, page + ["F", "U", "C", "K"]), "painted letter by letter, each one a line")
        self.assertFalse(self.other(page, page + ["F U", "C K"]), "on two lines")
        self.assertFalse(self.other(page, page + ["BULLSHLT"], words=("shit",)))
        self.assertFalse(self.other(page, page + ["skonk"], words=(), written=("skunk",)))

    def test_a_word_of_three_letters_is_looked_for_as_it_is(self):
        """One letter off it is half of all writing."""
        cans = ["BOOTY SWEAT", "ENERGY DRINK"]
        self.assertTrue(self.other(cans, cans, words=("ass",)))
        self.assertFalse(self.other(cans, cans + ["CLASS"], words=("ass",)))


class LetGoTests(unittest.TestCase):
    PLACE, FAR = (400, 400, 600, 500), (0, 0, 90, 90)

    def test_only_what_was_looked_at_again(self):
        looked = {90: [("FUCK", self.PLACE)], 100: [("UCK", self.PLACE), ("FUCK", self.PLACE), ("OPEN", self.PLACE), ("FUC", self.FAR)],
                  106: None, 112: [("FUCK", self.PLACE), seen.BROKE_OFF], 118: [("UCK", self.PLACE)]}
        got = seen.without(want(), looked, {1}, [(0, 100), (100, 200)], LX)
        self.assertEqual(got, {90: [("FUCK", self.PLACE)], 100: [("OPEN", self.PLACE), ("FUC", self.FAR)], 106: None,
                               112: [seen.BROKE_OFF], 118: [("UCK", self.PLACE)]})


class OneShotTests(unittest.TestCase):
    """What a shot comes to in which other writing was taken for the word at a few looks."""
    PLACE = (10, 20, 300, 60)

    def left(self, finds, looks=(range(60, 192, 6),), shots=((0, 60), (60, 192)), wants=(want(lo=0, hi=156),)):
        """[frames that still have the word] for each mark. From near by it always reads the same print, and never the word."""
        class Reader(object):
            why = ""

            def read(_self, asks):
                return dict((a, [("SANTA CRUZ SLUGS", self.PLACE)] if a[1] == seen.LETTERS else []) for a in asks)
        reads = [dict((f, [("FUCK", finds[f])] if f in finds else []) for f in some) for some in looks]
        got, sure = seen._sure(list(wants), reads, list(shots), Reader(), (320, 180), LX)
        self.assertEqual(sure, [False] * len(wants))
        return [sorted(f for f in mine if mine[f]) for mine in got]

    def test_it_is_let_go(self):
        self.assertEqual(self.left({60: self.PLACE, 90: self.PLACE, 120: self.PLACE}), [[]])

    def test_not_where_one_of_them_was_not_looked_at_again(self):
        """There are more than three, or nobody can say where in the picture it is."""
        self.assertEqual(self.left(dict((f, self.PLACE) for f in (60, 90, 120, 150))), [[60, 90, 120, 150]])
        self.assertEqual(self.left({60: self.PLACE, 90: self.PLACE, 120: None}), [[60, 90, 120]])

    def test_the_marks_of_one_word_say_it_together(self):
        """The looks of the first stop a second after the cut, and one look alone lets nothing go."""
        marks, looks = [want(lo=0, hi=60, tid=1), want(lo=0, hi=156, tid=2)], [range(60, 90, 6), range(60, 192, 6)]
        self.assertEqual(self.left({60: self.PLACE, 120: self.PLACE, 126: self.PLACE}, looks, wants=marks), [[], []])

    def test_nothing_is_let_go_where_nobody_knows_the_shot(self):
        self.assertEqual(self.left({60: self.PLACE, 90: self.PLACE, 120: self.PLACE}, shots=[(0, 60)]), [[60, 90, 120]])


class MisreadTests(unittest.TestCase):
    """A small dark wallet: the word was read on three looks, and half a second before the first of them three other words, right where it
    is. A person reads it there."""
    SHOTS = [(0, 100), (100, 400)]
    WORD, SHIFTED = [("FUCK", (460, 814, 557, 972))], ("TICKETS", (483, 853, 580, 990))

    def told(self, looked, **kw):
        got = seen.misread(want(**kw), looked, RATE, self.SHOTS, LX)
        self.assertEqual(sorted(got), sorted(looked))
        return dict((f, [r for r in rows if seen.holds(r[0], want(**kw), LX)]) for f, rows in got.items() if rows)

    def test_other_writing_in_its_very_place_is_the_word(self):
        """Also past a look that read nothing at all, and on both sides."""
        got = self.told({126: [], 132: [self.SHIFTED], 138: [], 144: self.WORD, 150: self.WORD, 156: None, 162: [("COCO", (450, 800, 550, 950))]})
        self.assertEqual([got[f] and got[f][0][1] for f in (132, 144, 162)], [self.SHIFTED[1], self.WORD[0][1], (450, 800, 550, 950)])

    def test_two_lines_that_lie_on_it_are_one_place(self):
        """The wallet has moved, and nobody knows which of its lines is the one."""
        got = self.told({132: [("EGG", (475, 767, 540, 853)), ("NOTHING", (475, 807, 560, 927)), self.SHIFTED], 144: self.WORD})
        self.assertEqual([box for _text, box in got[132]], [(475, 807, 580, 990)])

    def test_elsewhere_or_later_or_past_a_cut_it_is_what_it_says(self):
        beside = [("OPEN", (600, 814, 700, 972)), ("MENU", None)]
        got = self.told({96: [self.SHIFTED], 102: self.WORD, 108: beside, 132: [self.SHIFTED]})
        self.assertEqual([got[f] for f in (96, 108, 132)], [[], [], []], "another shot, beside it, more than a second later")

    def test_what_was_read_and_what_broke_off_stay_as_they_were(self):
        looked = {132: [self.SHIFTED, seen.BROKE_OFF], 138: None, 144: self.WORD}
        got = seen.misread(want(), looked, RATE, self.SHOTS, LX)
        self.assertEqual(([r for r in got[132] if r in looked[132]], got[138], got[144]), (looked[132], None, self.WORD))
        self.assertFalse(seen.complete(got[132]))
        self.assertEqual(len(looked[132]), 2, "what is kept is what the model said")

    def test_a_word_no_list_of_ours_has_is_found_so_too(self):
        got = self.told({132: [self.SHIFTED], 144: [("skank", self.WORD[0][1])]}, words=(), written=("sk*nk",))
        self.assertEqual([box for _text, box in got[132]], [self.SHIFTED[1]])


class ExplainedBySubtitlesTests(unittest.TestCase):
    """VidAngel's copy of a film in another language has its subtitles IN the picture; ours has them as a track."""
    CUES = [{"start_cs": 420, "end_cs": 520, "text": "Give me the fucking key."}]

    def test_a_line_that_is_read_and_heard_from_nobody(self):
        self.assertTrue(seen.explained(want(), self.CUES, [], RATE, LX))

    def test_a_line_that_somebody_says_in_english_explains_nothing(self):
        heard = [{"start_cs": 440, "end_cs": 470, "text": "fucking"}]
        self.assertFalse(seen.explained(want(), self.CUES, heard, RATE, LX))

    def test_a_line_for_another_language_is_not_asked_who_says_it(self):
        """The listener writes such talk down in English too, so it would be "heard" (Parasite, John Wick's Russians)."""
        heard = [{"start_cs": 440, "end_cs": 470, "text": "fucking"}]
        self.assertTrue(seen.explained(want(), [], heard, RATE, LX, foreign=self.CUES))

    def test_nor_what_its_words_are(self):
        """Another translation says it in other words. MEASURED on Parasite: 53 marks of words that are seen, none of them marked as
        said by anybody, and of the first three one has its word in the subtitles of our copy."""
        self.assertTrue(seen.explained(want(("shit",)), [], [], RATE, LX, foreign=self.CUES))
        self.assertFalse(seen.explained(want(("shit",), lo=2000, hi=2100), [], [], RATE, LX, foreign=self.CUES), "at that time")
        self.assertFalse(seen.explained(want(()), [], [], RATE, LX, foreign=self.CUES), "a sentence about some writing")

    def test_a_line_from_a_file_beside_the_film_is_not_the_films(self):
        """It may be another cut's, and says something else at that time."""
        cues = [dict(self.CUES[0], track=n) for n in ("s3_full", "sidecar:Film.en.srt", None)] + self.CUES
        self.assertEqual([c.get("track") for c in seen.of_the_film(cues)], ["s3_full", None, None])
        self.assertEqual(seen.of_the_film(None), [])

    def test_letters_where_a_subtitle_stands_are_one(self):
        """Then the picture of our own copy has them too."""
        self.assertTrue(seen.subtitled([("Where is my car?", (300, 500, 700, 700))]))
        self.assertTrue(seen.subtitled([("EXIT", (20, 100, 200, 300)), ("Now.", (460, 700, 540, 800))]))
        self.assertTrue(seen.subtitled([("Where is my car?", None)]))
        self.assertTrue(seen.subtitled(None), "nobody could look")
        self.assertTrue(seen.subtitled([seen.BROKE_OFF]))
        self.assertFalse(seen.subtitled([]))
        self.assertFalse(seen.subtitled([("EXIT", (20, 100, 200, 300))]), "a sign at the side is none")
        self.assertFalse(seen.subtitled([("...", (400, 500, 600, 600))]))

    def test_and_what_no_english_line_looks_like_is_none(self):
        """MEASURED on Parasite: a plaque on a wall, one letter where there is nothing, a word made up for a telephone somebody holds. They
        made half a minute of its first two black, over nothing."""
        self.assertFalse(seen.subtitled([("\uc740\uba54\ub2ec", (448, 98, 473, 136)), ("86M", (474, 98, 500, 136)), ("21\ud68c", (500, 98, 520, 136))]))
        self.assertFalse(seen.subtitled([("C", (507, 18, 520, 78))]))
        self.assertFalse(seen.subtitled([("OK", (475, 0, 555, 348))]), "letters three times the size of a subtitle's")
        self.assertTrue(seen.subtitled([("OK.", (480, 600, 520, 730))]))
        self.assertTrue(seen.subtitled([("Are you sure that he has it?\nI am.", (330, 560, 670, 860))]), "two lines")

    def test_another_word_or_another_time_explains_nothing(self):
        self.assertFalse(seen.explained(want(("shit",)), self.CUES, [], RATE, LX))
        self.assertFalse(seen.explained(want(lo=2000, hi=2100), self.CUES, [], RATE, LX))
        self.assertFalse(seen.explained(want(()), self.CUES, [], RATE, LX))


class VerdictTests(unittest.TestCase):
    """The mark is 100 to 148 (two seconds); what is looked at begins and ends further out."""
    FRAMES = list(range(52, 200, 6))
    W = dict(lo=100, hi=148)

    def verdict(self, there=(), said="FUCK YOU", w=None, why="", failed=(), **kw):
        reads = dict((f, seen.rows(answer(said) if f in there else "[]")) for f in self.FRAMES)
        reads.update((f, None) for f in failed)
        return seen.verdict(w or want(**self.W), self.FRAMES, reads, RATE, [(0, 1000)], LX, why, **kw)

    def test_read_it_is_black_where_it_is_and_nowhere_else(self):
        v = self.verdict([118, 124])
        self.assertEqual((v["found"], v["black"]), (True, [(106, 137)]))

    def test_it_is_followed_out_of_the_time_that_was_marked(self):
        self.assertEqual(self.verdict([142, 148, 154, 160])["black"], [(130, 173)])

    def test_nobody_looked_so_the_whole_time_is_black(self):
        v = self.verdict(failed=self.FRAMES, why="the model is not there")
        self.assertEqual((v["found"], v["black"], v["why"]), (None, [(100, 148)], "the model is not there"))

    def test_looked_at_and_not_read_is_black_too(self):
        """It is there, a person at VidAngel saw it. What nobody can read cannot be said to be gone."""
        v = self.verdict([112, 118, 124], said="OPEN")
        self.assertEqual((v["found"], v["black"]), (False, [(100, 148)]))

    def test_read_only_outside_its_time_covers_both(self):
        self.assertEqual(self.verdict([190])["black"], [(100, 148), (178, 203)])

    def test_a_look_that_failed_beside_the_word_may_have_it_too(self):
        self.assertEqual(self.verdict([118], failed=[124])["black"], [(106, 137)])

    def test_an_answer_that_broke_off_before_the_word_proves_nothing(self):
        reads = dict((f, []) for f in self.FRAMES)
        page = [("Dear all", (1, 1, 9, 9)), seen.BROKE_OFF]
        ask = lambda: seen.verdict(want(**self.W), self.FRAMES, reads, RATE, [(0, 1000)], LX)
        reads[124] = page
        self.assertEqual((ask()["found"], ask()["black"]), (None, [(100, 148)]))
        reads[118] = [("FUCK YOU", (1, 1, 9, 9)), seen.BROKE_OFF]
        self.assertEqual((ask()["found"], ask()["black"]), (True, [(106, 137)]), "read is read, and the look beside it may have it")

    def test_one_failed_look_without_the_word_anywhere_proves_nothing(self):
        v = self.verdict(failed=[124], why="the card was busy")
        self.assertEqual((v["found"], v["black"]), (None, [(100, 148)]))

    def test_a_subtitle_of_vidangels_own_copy_is_not_in_our_picture(self):
        v = self.verdict(explained=True)
        self.assertEqual((v["found"], v["black"]), (False, []))
        self.assertIn("subtitle", v["why"])

    def test_a_place_that_nobody_could_confirm_frees_nothing(self):
        """The word itself may stand where nobody read it. Until 2026-12-29 one wrong place was enough, and the rest of the time that is
        marked was let go."""
        v = self.verdict([118, 124], sure=False)
        self.assertEqual((v["found"], v["black"], v["why"]), (None, [(100, 148)], seen.NOT_SURE))
        self.assertEqual(self.verdict([142, 148, 154, 160], sure=False)["black"], [(100, 173)], "and it stays covered itself")

    def test_not_looked_at_is_never_explained_away(self):
        self.assertEqual(self.verdict(failed=self.FRAMES, explained=True, why="no model")["black"], [(100, 148)])

    def test_a_remark_names_no_word_so_all_of_its_time_is_black(self):
        v = self.verdict([118], said="LIVE GIRLS", w=want((), **self.W))
        self.assertEqual(v["black"], [(100, 148)])


    def test_a_frame_nobody_may_look_at_is_never_decoded(self):
        """Not for this, and not from an answer that was kept: it counts as a look that failed, and stops no other look."""
        took = []

        def stills(source, frames, *more, **kw):
            took.extend(frames)
            return dict((f, "x") for f in frames)
        reader = seen._Reader("film", "24/1", False, tempfile.mkdtemp(), "x", {"ready": lambda: (True, "")}, None, None, None, never=[(100, 200)])
        with mock.patch.object(seen, "stills", stills), mock.patch.object(reader, "_ask", side_effect=lambda todo: reader._shown(todo) and ""):
            reader.said[seen._key((150, "q"))] = "[]"
            self.assertIsNone(reader.read([(99, "q"), (150, "q"), (199, "q"), (200, "q")])[(150, "q")])
        self.assertEqual((sorted(took), reader.why), ([99, 200], ""))


class CardTests(unittest.TestCase):
    def test_a_card_of_the_map_that_says_nothing_of_the_word(self):
        got = seen.cards([{"tags": [7], "black": [(101, 112)]}, {"tags": [8], "black": [(110, 130)]},
                          {"tags": [9], "black": []}], [(0, 1000)], [tag(0, 0, "sh*t", tid=7), tag(0, 0, "f-word", tid=8)], RATE)
        self.assertEqual([(m["category"], m["start_frame"], m["end_frame"], m["suggested_decision"]) for m in got],
                         [("seen", 101, 130, "blackout")])
        self.assertEqual(got[0]["vidangel"]["tags"], [7, 8])
        self.assertNotIn("descriptions", got[0]["vidangel"])
        near = seen.cards([{"tags": [1], "black": [(100, 120)]}, {"tags": [2], "black": [(130, 150)]}, {"tags": [3], "black": [(190, 200)]}],
                          [(0, 1000)], [], RATE)
        self.assertEqual([(m["start_frame"], m["end_frame"]) for m in near], [(100, 150), (190, 200)])       # no blink between
        blob = json.dumps(got).lower()
        self.assertFalse(any(w in blob for w in ("sh*t", "f-word", "fuck", "shit")), blob)

    def test_the_map_takes_it_and_the_film_can_be_made(self):
        m = segmap.shape_moment("m0001", seen.cards([{"tags": [7], "black": [(5, 9)]}], [(0, 100)], [], RATE)[0])
        self.assertIn(m["category"], segmap.CATEGORIES)
        self.assertTrue(segmap.decision_fits("seen", "blackout"))
        self.assertFalse(segmap.decision_fits("seen", "blackout+mute"))       # what is written makes no sound
        self.assertFalse(segmap.decision_fits("seen", "mute"))


class WhatTheReportSaysTests(unittest.TestCase):
    def test_what_came_of_every_mark(self):
        def mark(found, black, why=""):
            return {"tags": [1], "first": 0, "last": 100, "found": found, "black": black, "why": why}
        rec = {"looks": 61, "marks": [mark(True, [(5, 30)]), mark(False, [], seen.OF_THEIR_COPY),
                                      mark(False, [(0, 100)], seen.NOT_READ), mark(None, [(0, 100)], "the model is not whole")]}
        self.assertEqual(seen.summary(rec), "1 of 4 read in the picture; 1 nothing to cover (%s); 2 black for all of the marked "
                                            "time (%s; the model is not whole)" % (seen.OF_THEIR_COPY, seen.NOT_READ))

    def test_a_word_with_a_box_over_it_is_no_black_screen(self):
        """Each mark has its own cards for its boxes: a word that is left in at a level takes only its own box with it."""
        box = [[10, 20, 30, 40]]
        marks = [{"tags": [1], "found": True, "black": [], "why": "", "boxes": [{"first": 50, "boxes": [box, box, box]}]},
                 {"tags": [2], "found": True, "black": [(90, 120)], "why": "lost", "boxes": [{"first": 51, "boxes": [box]}]}]
        got = seen.cards(marks, [(0, 60), (60, 200)], [{"tag_id": 1, "root": "Profanity"}, {"tag_id": 2, "root": "Crude"}], RATE)
        self.assertEqual([(m["start_frame"], m["end_frame"], m["vidangel"]["tags"], len(m.get("boxes") or [])) for m in got],
                         [(50, 53, [1], 3), (51, 52, [2], 1), (90, 120, [2], 0)])
        self.assertEqual([(m["category"], m["suggested_decision"]) for m in got], [("seen", "box"), ("seen", "box"), ("seen", "blackout")])
        self.assertEqual(got[0]["boxes"], [box, box, box])
        self.assertNotIn("boxes", got[2])
        self.assertEqual([m["vidangel"]["heading"] for m in got], ["Profanity", "Crude", "Crude"])

    def test_the_report_tells_a_box_from_a_black_screen(self):
        def mark(black, boxes, why=""):
            return {"tags": [1], "first": 0, "last": 9, "found": True, "black": black, "why": why, "boxed": boxes}
        rec = {"looks": 61, "marks": [mark([], [(5, 9)]), mark([(5, 9)], [], "it was lost"), mark([(5, 9)], [(20, 30)], "it was lost")]}
        self.assertEqual(seen.summary(rec), "3 of 3 read in the picture, 2 with a box that goes with the word; 2 black while it is "
                                            "there (it was lost)")

    def test_a_mark_that_was_simply_found_says_no_more_than_that(self):
        rec = {"looks": 61, "marks": [{"tags": [1], "first": 0, "last": 9, "found": True, "black": [(5, 9)], "why": ""}]}
        self.assertEqual(seen.summary(rec), "1 of 1 read in the picture")


def whole_views(kept):
    """A stand-in for the follower as far as it only makes pictures: each view is the whole still. `kept` gets what was asked for."""
    def run(spec_path, done_path, abort=None, on_progress=None):
        with open(spec_path) as f:
            asked = json.load(f)["pictures"]
        for v in asked:
            shutil.copy(v["image"], v["out"])
        kept.extend(asked)
        with open(done_path, "w") as f:
            json.dump({"pictures": [v["id"] for v in asked]}, f)
        return True, done_path
    return run


class LookTests(unittest.TestCase):
    """The whole look on a drawn film: real ffmpeg, a stand-in for the model."""
    @classmethod
    def setUpClass(cls):
        cls.films = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, cls.films)
        cls.film = cls.drawn(24)

    def setUp(self):
        self.dir, self.asked, self.shown, self.again, self.named, self.views = tempfile.mkdtemp(), [], [], [], [], []
        self.addCleanup(shutil.rmtree, self.dir)

    @classmethod
    def drawn(cls, fps):
        """192 frames, each with a brightness of its own (16 + its number), so a still says which frame it is."""
        path = os.path.join(cls.films, "film%d.mkv" % fps)
        subprocess.run([versions.FFMPEG, "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                        "color=c=black:s=320x180:r=%d,format=gray,geq=lum=16+N" % fps, "-frames:v", "192", "-pix_fmt", "yuv420p",
                        "-c:v", "libx264", "-qp", "0", "-g", "48", "-y", path], check=True)
        return path

    def frames_of(self, pictures):
        # The stills' own values, put through no scaler: shrunk to one pixel the same still came out up to two frames
        # darker on the engine's machine than on a Mac, and a right picture was called wrong (2026-12-29).
        return [sum(g) / float(len(g)) - 16 for g in greys(pictures, 320 * 180, "extractplanes=y")]

    def model(self, first, last, fails=None, letters=None, below=(), instead=None, named=None):
        """Sees the word on the frames first..last, told by their brightness alone. Asked for everything that is written near a place it says
        `letters(frame)`, the word itself where nobody says otherwise, and on the frames of `below` it reads a line where a subtitle stands.
        Asked there for the word by its name it says what `named(frame)` gives, lines (None: nothing one can make out), and nobody asks
        where that is not given.
        `instead` is {frame: what it says to anything it is asked about it}."""
        def run(spec_path, said_path, abort=None, on_progress=None):
            with open(spec_path) as f:
                spec, out = json.load(f), []

            def write():
                with open(said_path, "w") as f:
                    json.dump({"results": out}, f)
            closer = dict((v["id"], v) for v in self.views)
            whole = [item for item in spec["items"] if item["id"] not in closer]
            shown = dict(zip([item["id"] for item in whole], self.frames_of([item["images"][0] for item in whole]) if whole else []))
            for n, item in enumerate(spec["items"]):
                if fails and n >= fails[0]:
                    write()
                    why, fails[:] = fails[1], [10 ** 9, ""]
                    return False, why
                self.asked.append(item["id"])
                if int(item["id"][:8]) in (instead or {}):
                    out.append({"id": item["id"], "text": instead[int(item["id"][:8])]})
                    continue
                if item["id"] in closer:
                    f = int(item["id"][:8])
                    if named and '"fuck"' in item["question"]:
                        said = named(f)
                        self.named.append(f)
                        out.append({"id": item["id"], "text": "?" if said is None else answer(*said)})
                        continue
                    self.assertEqual(item["question"], seen.LETTERS)
                    if tuple(closer[item["id"]]["crop"]) == seen.SUBTITLES:
                        said = [("Give me the key.", [300, 500, 700, 700])] if f in below else []
                    else:
                        self.again.append(f)
                        said = [(letters(f) if letters else "FUCK YOU", [100, 100, 900, 900])]
                    out.append({"id": item["id"], "text": json.dumps([{"bbox_2d": b, "text_content": s} for s, b in said])})
                    continue
                self.shown.append(shown[item["id"]])
                there = first <= round(shown[item["id"]]) <= last and '"fuck"' in item["question"]
                out.append({"id": item["id"], "text": answer("FUCK YOU") if there else "[]"})
                if on_progress:
                    on_progress(n + 1, len(spec["items"]))
            write()
            return True, said_path
        return run

    def test_a_word_that_can_be_followed_gets_a_box_and_the_record_does_not_carry_it(self):
        """The boxes themselves are wordbox.py's (and its tests'); here is what the scan makes of them."""
        def place(marks, wants, reads, shots, rate, reader, lx, abort=None):
            self.assertEqual(([w["tag"] for w in wants], reader.source), ([1], self.film))
            self.assertEqual({f for f, rows in reads[0].items() if rows}, {f for f in reads[0] if 60 <= f <= 95})
            marks[0].update(black=[], boxes=[{"first": 60, "boxes": [[[0, 0, 2, 2]]] * 36}])
        cards, rec = self.look(self.model(60, 95), place=place)
        self.assertEqual([(m["start_frame"], m["end_frame"], len(m["boxes"])) for m in cards], [(60, 96, 36)])
        self.assertEqual((rec["marks"][0]["boxed"], "boxes" in rec["marks"][0]), ([[60, 96]], False))

    def look(self, model, tags=None, ready=(True, ""), film=None, rate=RATE, shots=((0, 192),), **more):
        fit = dict(FIT, offset=0.0, offset_lo=0.0, offset_hi=0.0)
        seam = dict(ready=lambda: ready, take=lambda: (type("H", (), {"release": lambda self: None})(), ""), run=model)
        with mock.patch.object(seen.worker, "run_follow", whole_views(self.views)):
            return seen.ensure({"fit": fit}, tags or [tag(0, 0, "f-word")], film or self.film, rate, 192, list(shots), None, False,
                               os.path.join(self.dir, "seen"), LX, ask=seam, **more)

    def test_somebody_elses_question_gets_the_models_own_words(self):
        """For whoever has one of his own about single pictures of a film (edges.py). An answer is kept, its picture is not."""
        def ask(asks, ready=(True, "")):
            seam = dict(ready=lambda: ready, take=lambda: (type("H", (), {"release": lambda self: None})(), ""),
                        run=self.model(-1, -1, instead={10: "Yes.", 100: "No, a goat."}))
            return seen.answers(asks, self.film, RATE, False, os.path.join(self.dir, "beside"), "a film", ask=seam)
        asks = [(10, "Is it dark?"), (100, "Is it dark?"), (100, "Is it a goat?")]
        said = dict(zip(asks, ("Yes.", "No, a goat.", "No, a goat.")))
        self.assertEqual(ask(asks), (said, ""))
        self.assertEqual(os.listdir(os.path.join(self.dir, "beside")), [seen.FILE_NAME])
        self.assertEqual(ask(asks, ready=(False, "no model")), (said, ""), "never asked for twice")
        self.assertEqual(ask([(20, "Is it dark?")], ready=(False, "no model")), ({(20, "Is it dark?"): None}, "no model"))

    def test_a_place_nobody_can_confirm_frees_nothing(self):
        cards, rec = self.look(self.model(60, 95, letters=lambda f: "SANTA CRUZ", named=lambda f: ["FUCK"]))
        self.assertEqual([(c["start_frame"], c["end_frame"]) for c in cards], [(0, rec["marks"][0]["last"])])
        self.assertEqual([(r["found"], r["why"]) for r in rec["marks"]], [(None, seen.NOT_SURE)])

    def test_and_where_another_one_is_sure_it_stays_covered(self):
        """On a small dark wallet that IS the word the open question made up another word in six pictures of seven (2026-12-29)."""
        cards, rec = self.look(self.model(40, 80, letters=lambda f: "FUCK YOU" if f < 60 else "CANDY"), shots=[(0, 60), (60, 192)])
        self.assertEqual([(r["found"], r["why"]) for r in rec["marks"]], [(True, "")])
        self.assertEqual(len(cards), 1)
        self.assertTrue(cards[0]["start_frame"] > 24 and 80 < cards[0]["end_frame"] < 110, cards)
        self.assertEqual(sorted(self.again), [42, 54, 59, 60, 72, 78], "three pictures a shot, and no more")

    PRINT = staticmethod(lambda f: "FUCK YOU" if f < 60 else "SANTA CRUZ SLUGS")        # what is written from the cut at 60 on

    def test_other_writing_in_a_shot_of_its_own_is_not_covered_for_the_word_in_another(self):
        """The shirt after the wallet (OtherWritingTests). It is asked by name only where all the rest says that it is something else."""
        cards, rec = self.look(self.model(40, 74, letters=self.PRINT, named=lambda f: ["FUCK"] if f == 72 else []),
                               shots=[(0, 60), (60, 192)])
        self.assertEqual([(r["found"], r["why"]) for r in rec["marks"]], [(True, "")])
        self.assertEqual([c["end_frame"] for c in cards], [60])
        self.assertEqual((sorted(self.again), sorted(self.named)), ([42, 54, 59, 60, 66, 72], [60, 66, 72]))

    def test_nor_does_it_get_a_box(self):
        given = []
        self.look(self.model(40, 74, letters=self.PRINT, named=lambda f: []), shots=[(0, 60), (60, 192)],
                  place=lambda marks, wants, reads, *_a, **_k: given.extend(reads))
        have = [f for f, rows in sorted(given[0].items()) if any(seen.holds(t, want(), LX) for t, _b in rows or [])]
        self.assertEqual(have, [42, 48, 54, 59])

    def test_a_shot_with_more_of_them_than_are_looked_at_again_stays_covered(self):
        cards, _rec = self.look(self.model(40, 84, letters=self.PRINT), shots=[(0, 60), (60, 192)])
        self.assertGreater(cards[0]["end_frame"], 84)
        self.assertEqual(self.named, [])

    def test_asked_by_name_it_has_to_say_no_more_often_than_not(self):
        """A door (Ghostbusters): the sign on it is read each time, the paint across it never."""
        for named in (lambda f: ["FUCK"] if f > 60 else [], lambda f: ["FUCK YOU"], lambda f: ["FOCK"] if f > 60 else [], lambda f: None):
            self.dir = tempfile.mkdtemp(dir=self.films)
            cards, _rec = self.look(self.model(40, 74, letters=self.PRINT, named=named), shots=[(0, 60), (60, 192)])
            self.assertGreater(cards[0]["end_frame"], 80)
        self.dir = tempfile.mkdtemp(dir=self.films)
        cards, _rec = self.look(self.model(40, 66, letters=self.PRINT, named=lambda f: ["FUCK"] if f == 60 else []),
                                shots=[(0, 60), (60, 192)])
        self.assertGreater(cards[0]["end_frame"], 66, "one yes and one no")

    def test_what_is_found_at_most_looks_of_its_shot_stays_covered(self):
        """Writing that stands still is read wrong the same way at each look, and there it is found at each as well."""
        cards, _rec = self.look(self.model(40, 74, letters=self.PRINT), shots=[(0, 60), (60, 84), (84, 192)])
        self.assertGreater(cards[0]["end_frame"], 80)
        self.assertEqual(self.named, [])

    def test_other_writing_alone_is_a_word_that_was_not_found(self):
        cards, rec = self.look(self.model(66, 80, letters=self.PRINT, named=lambda f: []))
        self.assertEqual([(c["start_frame"], c["end_frame"]) for c in cards], [(0, rec["marks"][0]["last"])])
        self.assertEqual([(r["found"], r["why"]) for r in rec["marks"]], [(False, seen.NOT_READ)])

    def test_the_same_past_the_time_that_is_marked(self):
        """The mark before looked on into that shot, for the word was there up to its end."""
        last = self.look(self.model(-1, -1))[1]["marks"][0]["last"]
        self.dir = tempfile.mkdtemp(dir=self.films)
        cards, rec = self.look(self.model(last - 40, last + 10, letters=lambda f: "FUCK YOU" if f < last else "SANTA CRUZ SLUGS",
                                          named=lambda f: []), shots=[(0, last), (last, 192)])
        self.assertEqual(([r["found"] for r in rec["marks"]], [c["end_frame"] for c in cards]), ([True], [last]))

    def test_a_sure_one_past_the_marked_time_frees_nothing_of_it(self):
        last = self.look(self.model(-1, -1))[1]["marks"][0]["last"]
        self.dir = tempfile.mkdtemp(dir=self.films)
        _cards, rec = self.look(self.model(last - 40, last + 10, letters=lambda f: "CANDY" if f < last else "FUCK YOU"),
                                shots=[(0, last), (last, 192)])
        self.assertEqual([(r["found"], r["why"]) for r in rec["marks"]], [(None, seen.NOT_SURE)])

    def test_it_is_shown_from_near_by_in_the_films_own_shape(self):
        self.look(self.model(60, 95), size=(3840, 1600))
        place = (.01, .02, .3, .06)                                 # answer()'s, in parts of the picture
        self.assertEqual({tuple(v["crop"]) for v in self.views}, {views.rounded(views.near(place, 1920, 800))})

    def test_one_nobody_can_say_anything_of_stays_covered(self):
        cards, _rec = self.look(self.model(40, 80, letters=lambda f: "FUCK YOU" if f < 60 else "FUOK"), shots=[(0, 60), (60, 192)])
        self.assertEqual(len(cards), 1)
        self.assertGreater(cards[0]["end_frame"], 80)

    def test_the_black_is_where_the_word_is(self):
        cards, rec = self.look(self.model(60, 95))
        self.assertEqual(len(cards), 1)
        a, b = cards[0]["start_frame"], cards[0]["end_frame"]
        self.assertTrue(42 <= a <= 54 and 102 <= b <= 114, (a, b))
        self.assertEqual([r["found"] for r in rec["marks"]], [True])

    def test_other_words_in_its_place_just_before_it_are_covered_as_well(self):
        cards, _rec = self.look(self.model(60, 95, instead={48: answer("TICKETS")}))
        self.assertEqual([c["start_frame"] for c in cards], [36])

    def test_it_is_followed_for_as_long_as_it_is_there(self):
        """Marked for six seconds, there for fifteen: the look goes on until it is gone, and stops there."""
        cards, _rec = self.look(self.model(20, 120), film=self.drawn(8), rate="8/1")
        a, b = cards[0]["start_frame"], cards[0]["end_frame"]
        self.assertTrue(14 <= a <= 18 and 122 <= b <= 128, (a, b))
        self.assertLess(max(self.shown), 189)
        self.assertEqual(len(self.asked), len(set(self.asked)))

    def test_no_mark_asks_nothing_and_leaves_nothing_behind(self):
        cards, rec = self.look(self.model(0, 0), tags=[dict(tag(0, 0, "f-word"), seen=False)])
        self.assertEqual((cards, rec, self.asked), ([], None, []))
        self.assertFalse(os.path.exists(os.path.join(self.dir, "seen")))

    def test_without_the_model_the_whole_time_is_black(self):
        cards, rec = self.look(self.model(60, 95), ready=(False, "the model is not in its folder"))
        self.assertEqual(self.asked, [])
        self.assertEqual((cards[0]["start_frame"], cards[0]["end_frame"]), (0, rec["marks"][0]["last"]))
        self.assertIn("not in its folder", rec["marks"][0]["why"])

    def test_what_was_read_is_kept_and_not_asked_again(self):
        first = self.look(self.model(60, 95))
        n = len(self.asked)
        again = self.look(self.model(60, 95))
        self.assertEqual((len(self.asked), again), (n, first))

    def test_an_ai_session_that_needs_the_card_costs_no_answer(self):
        cards, _rec = self.look(self.model(60, 95, fails=[9, procs.GAVE_WAY]))
        self.assertEqual(len(self.asked), len(set(self.asked)))
        self.assertTrue(42 <= cards[0]["start_frame"] <= 54, cards)

    def test_a_worker_that_dies_for_good_leaves_the_whole_time_black(self):
        def dies(spec_path, said_path, abort=None, on_progress=None):
            return False, "it fell over"
        cards, rec = self.look(dies)
        self.assertEqual((cards[0]["start_frame"], rec["marks"][0]["found"]), (0, None))
        self.assertIn("it fell over", rec["marks"][0]["why"])

    def test_two_marks_are_each_asked_for_their_own_word(self):
        """One is there and the other is not, in the same pictures: the answer to one says nothing of the other."""
        cards, rec = self.look(self.model(60, 95), tags=[tag(0, 0, "f-word"), tag(0, 0, "sh*t", leaf=76, tid=2)])
        self.assertEqual([r["found"] for r in rec["marks"]], [True, False])
        self.assertEqual(len(self.asked), len(set(self.asked)))
        self.assertEqual(rec["looks"], len(self.asked))
        self.assertEqual((cards[0]["start_frame"], sorted(cards[0]["vidangel"]["tags"])), (0, [1, 2]))

    def test_a_mark_that_names_no_word_is_black_without_a_look(self):
        cards, rec = self.look(self.model(60, 95), tags=[tag(0, 0, "A poster offers dancing girls.", leaf=151)])
        self.assertEqual((self.asked, rec["marks"][0]["found"], rec["marks"][0]["why"]), ([], None, seen.NO_WORD))
        self.assertEqual((cards[0]["start_frame"], cards[0]["end_frame"]), (0, rec["marks"][0]["last"]))

    def test_pictures_side_by_side_come_each_as_itself(self):
        """Live-caught 2026-12-29 by the whole film below: after a seek two neighbours fall on one tick of ffmpeg's clock
        (Matroska counts whole milliseconds), and the encoder refused the second one and stopped there."""
        for first in (61, 90):
            frames = list(range(first, first + 40))
            got = seen.stills(self.film, frames, RATE, False, self.dir)
            self.assertEqual(sorted(got), frames)
            for f, shown in zip(frames, self.frames_of([got[f] for f in frames])):
                self.assertAlmostEqual(shown, f, delta=1.5)
            for f in frames:
                os.unlink(got[f])

    def test_a_film_with_a_per_cent_sign_in_its_name_is_looked_at(self):
        """Its folder has the name of its file, and ffmpeg numbers the pictures by a pattern that has the folder in it."""
        there = os.path.join(self.dir, "100% film, 5%d off")
        os.makedirs(there)
        self.assertEqual(sorted(seen.stills(self.film, [60, 72], RATE, False, there)), [60, 72])

    def test_a_decode_that_brings_too_few_pictures_brings_none(self):
        """Nobody could say which frame is which, so it was not looked at."""
        short = os.path.join(self.dir, "short.mkv")
        subprocess.run([versions.FFMPEG, "-nostdin", "-v", "error", "-i", self.film, "-frames:v", "100", "-c", "copy", "-y", short], check=True)
        cards, rec = self.look(self.model(60, 95), film=short)
        self.assertEqual((self.asked, rec["marks"][0]["found"]), ([], None))
        self.assertEqual((cards[0]["start_frame"], cards[0]["end_frame"]), (0, rec["marks"][0]["last"]))

    FOREIGN = [{"start_cs": 0, "end_cs": 200, "text": "Where is the fucking car?"}]

    def test_the_lines_for_another_language_are_read_once_and_only_for_a_mark_that_names_a_word(self):
        """Reading them costs a walk through the whole film."""
        asked = []

        def lines():
            asked.append(1)
            return self.FOREIGN
        self.look(self.model(60, 95), tags=[tag(0, 0, "A poster offers dancing girls.", leaf=151)], foreign=lines)
        self.look(self.model(60, 95), tags=[dict(tag(0, 0, "f-word"), seen=False)], foreign=lines)
        self.assertEqual(asked, [])
        cards, rec = self.look(self.model(0, -1), foreign=lines, tags=[tag(0, 0, "f-word", tid=n) for n in (1, 2)], ident="another")
        self.assertEqual((cards, asked), ([], [1]))
        self.assertEqual([(r["found"], r["why"]) for r in rec["marks"]], [(False, seen.OF_THEIR_COPY)] * 2)

    def test_a_mark_that_such_a_line_explains_costs_a_look_a_second(self):
        """A film of them (Parasite, 492 s) was hours of looking four times a second at nothing."""
        cards, rec = self.look(self.model(0, -1), foreign=lambda: self.FOREIGN)
        self.assertEqual((cards, rec["marks"][0]["why"], rec["looks"]), ([], seen.OF_THEIR_COPY, len(self.asked)))
        self.assertEqual(sorted(set(int(a[:8]) for a in self.asked)), list(range(0, rec["marks"][0]["last"], 24)))
        self.assertEqual({tuple(v["crop"]) for v in self.views}, {seen.SUBTITLES}, "and what stands where a subtitle would")

    def test_a_look_that_got_no_answer_is_made_again_of_the_picture_beside_it(self):
        """One answer in seventy counts from 1 to 78. Such a look ended the leniency, and the screen was black for all of the time that is
        marked, over nothing."""
        count = lambda *frames: dict((f, "1, 2, 3, 4") for f in frames)
        cards, rec = self.look(self.model(0, -1, instead=count(48)), foreign=lambda: self.FOREIGN)
        self.assertEqual((cards, rec["marks"][0]["why"]), ([], seen.OF_THEIR_COPY))
        self.assertEqual(sorted(int(a[:8]) for a in self.asked if int(a[:8]) % 24), [49, 49], "both of its questions")
        cards, rec = self.look(self.model(0, -1, instead=count(48, 49)), foreign=lambda: self.FOREIGN, ident="another")
        self.assertEqual((cards[0]["start_frame"], cards[0]["end_frame"]), (0, rec["marks"][0]["last"]))

    def test_and_never_of_one_in_another_shot(self):
        self.look(self.model(0, -1, instead={48: "1, 2, 3"}), foreign=lambda: self.FOREIGN, shots=[(0, 49), (49, 192)])
        self.assertIn(47, [int(a[:8]) for a in self.asked])
        self.assertNotIn(49, [int(a[:8]) for a in self.asked])

    def test_and_any_letters_where_a_subtitle_stands_end_that(self):
        """Then our own copy has its subtitles in the picture as well, and what nobody can read among them is covered like anything else."""
        cards, rec = self.look(self.model(0, -1, below=(48,)), foreign=lambda: self.FOREIGN)
        self.assertEqual([(c["start_frame"], c["end_frame"]) for c in cards], [(0, rec["marks"][0]["last"])])
        self.assertEqual([(r["found"], r["why"]) for r in rec["marks"]], [(False, seen.NOT_READ)])
        self.assertGreater(len(self.shown), 2 * len(self.views), "looked at like any other")

    def test_and_where_the_word_is_in_our_picture_as_well_it_is_looked_for_like_any_other(self):
        plain = self.look(self.model(60, 95))[0]
        self.assertEqual(self.look(self.model(60, 95), foreign=lambda: self.FOREIGN, ident="another")[0], plain)

    def test_and_where_nobody_can_look_all_of_it_is_black(self):
        cards, rec = self.look(self.model(0, -1), foreign=lambda: self.FOREIGN, ready=(False, "the model is not in its folder"))
        self.assertEqual((cards[0]["start_frame"], cards[0]["end_frame"], rec["marks"][0]["found"]), (0, rec["marks"][0]["last"], None))

    def test_an_answer_that_had_less_room_is_asked_for_again(self):
        self.look(self.model(60, 95))
        n = len(self.asked)
        with mock.patch.object(seen, "MAX_NEW_TOKENS", 2 * seen.MAX_NEW_TOKENS):
            self.look(self.model(60, 95))
        self.assertEqual(len(self.asked), 2 * n)

    def test_no_picture_of_the_film_is_left_lying_about(self):
        self.look(self.model(60, 95))
        self.assertEqual(os.listdir(os.path.join(self.dir, "seen")), [seen.FILE_NAME])

    def test_a_stop_is_a_stop(self):
        stop = threading.Event()
        stop.set()
        self.assertEqual(self.look(self.model(60, 95), abort=stop), ([], None))
        self.assertEqual(self.asked, [])


class WholeFilm(object):
    """A drawn film that goes through the real scan and the real render. test_wordbox.py draws another one."""
    SECONDS, SIGN = 100, (1261, 1356)               # the first and the last frame of what is written

    @classmethod
    def drawing(cls):
        """A white sign at x 200, y 20, 80 x 40."""
        return ("testsrc2=s=320x180:r=24:d=%d,drawbox=x=200:y=20:w=80:h=40:color=white:t=fill:enable='between(n,%d,%d)'"
                % ((cls.SECONDS,) + cls.SIGN))

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.film = os.path.join(cls.dir, "Drawn (2020) [1080p BluRay HEVC 10bit AC3 2.0].mkv")
        subprocess.run([versions.FFMPEG, "-nostdin", "-v", "error", "-f", "lavfi", "-i", cls.drawing(), "-f", "lavfi", "-i",
                        "sine=f=440:r=48000:d=%d" % cls.SECONDS, "-c:v", "libx265", "-preset", "ultrafast",
                        "-pix_fmt", "yuv420p10le", "-x265-params", "keyint=24:min-keyint=24:open-gop=0:log-level=error",
                        "-c:a", "ac3", "-metadata:s:a:0", "language=eng", cls.film], check=True)
        # A hundred seconds of talk, and a listed word every eight: enough to tell that the list is this film's.
        said = ("hell", "ass", "shit", "bitch", "damn", "crap")
        cls.words = [{"text": said[n // 20 % 6] if n % 20 == 10 else "word", "start_cs": 40.0 * n, "end_cs": 40.0 * n + 30,
                      "prob": 0.9} for n in range(245)]
        cls.tags = [dict(tag((w["start_cs"] / 100 - 1) // 6 * 6, (w["start_cs"] / 100 - 1) // 6 * 6, w["text"], leaf=0, tid=n,
                             type="audio"), seen=False) for n, w in enumerate(cls.words) if w["text"] != "word"]
        # The list is a second behind the film. The sign's slot is 48 to 54 s there, 49 to 55 s here, and it is up from 52.5 to
        # 56.5: it stays longer than its slot.
        cls.sign = tag(48, 48, "f*ck", leaf=0, tid=900, root="Sexual Reference")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir)

    def setUp(self):
        self.addCleanup(setattr, settings, "STATE_DIR", settings.STATE_DIR)
        settings.STATE_DIR = tempfile.mkdtemp(dir=self.dir)       # never the live ~/.expurgate
        self.looks, self.views = 0, []

    def follow(self, spec_path, done_path, abort=None, on_progress=None):
        with open(spec_path) as f:
            if "pieces" in json.load(f):
                return False, "nobody follows anything here"
        return whole_views(self.views)(spec_path, done_path)

    def model(self, spec_path, said_path, abort=None, on_progress=None):
        """Looks where the sign stands: white from edge to edge, or not. Nothing is written where a subtitle would be."""
        with open(spec_path) as f:
            spec, out = json.load(f), []
        low = set(v["id"] for v in self.views if tuple(v["crop"]) == seen.SUBTITLES)
        at = [os.path.split(item["images"][0]) for item in spec["items"]]      # a closer view has its still beside it
        for item, there in zip(spec["items"], greys([os.path.join(d, "f%s.jpg" % n[1:9]) for d, n in at], 2100, "crop=70:30:205:25")):
            box = [0, 0, 1000, 1000] if item["question"] == seen.LETTERS else [600, 100, 900, 350]
            sign = min(there) > 225 and item["id"] not in low
            out.append({"id": item["id"], "text": json.dumps([{"bbox_2d": box, "text_content": "FUCK"}]) if sign else "[]"})
        self.looks += len(out)
        with open(said_path, "w") as f:
            json.dump({"results": out}, f)
        return True, said_path

    def scan(self, tags, tier="G", ready=(True, ""), film=None, sidecar=None):
        out = tempfile.mkdtemp(dir=self.dir)
        if sidecar:
            os.makedirs(os.path.join(out, "subs", "sidecar"))
            shutil.copy(sidecar, os.path.join(out, "subs", "sidecar"))
        seam = {"ready": lambda: ready, "take": lambda: (mock.Mock(), ""), "run": self.model}

        def heard(_wav, prefix, **_kw):
            with open(prefix + ".json", "w") as f:
                json.dump({"transcription": []}, f)
            return [], "heard"
        with mock.patch.object(pass1.asr, "transcribe", side_effect=heard), \
                mock.patch.object(pass1.asr, "repair_loops", return_value=([dict(w) for w in self.words], {})), \
                mock.patch.object(pass1.wordplace, "place", return_value={"asked": 0, "placed": 0, "why": ""}), \
                mock.patch.object(pass1.vidangel, "timeline_for", return_value=({"tags": tags, "work": {}}, "")), \
                mock.patch.object(pass1.vidangel, "other_lists", return_value=[]), \
                mock.patch.object(seen.worker, "run_follow", self.follow), \
                mock.patch.object(seen, "_model", return_value=seam):
            sm, report = pass1.run(film or self.film, out_dir=out, tier=tier, plan={"groups": {}, "tags": {}})
        self.assertIsNotNone(sm, report)
        return sm, report

    def render(self, report):
        with mock.patch.object(pass2.listened.lastlisten, "hear", return_value=({"words": [], "cuts": []}, "nobody speaks")), \
                mock.patch.object(pass2.voices, "model_ready", return_value=(False, "no voices in a test")):
            out, done = pass2.run(report["map"], self.film, out_dir=tempfile.mkdtemp(dir=self.dir), summaries=False,
                                  sound_fill=False)
        self.assertIsNotNone(out, done.get("error"))
        return out, done


class FromTheListToTheFilmTests(WholeFilm, unittest.TestCase):
    def pictures(self, path):
        raw = subprocess.run([versions.FFMPEG, "-nostdin", "-v", "error", "-i", path, "-vf", "scale=32:18:flags=area,format=gray",
                              "-fps_mode", "passthrough", "-f", "rawvideo", "-"], stdout=subprocess.PIPE, check=True).stdout
        return [raw[i:i + 576] for i in range(0, len(raw), 576)]

    def test_the_sign_is_black_in_the_finished_film_and_nothing_else_is(self):
        sm, report = self.scan(self.tags + [self.sign])
        (m,) = [m for m in sm["moments"] if m["category"] == "seen"]
        self.assertEqual((m["decision"], sm["state"]), ("blackout", "ready_for_pass_2"))
        # The sign comes and goes from one frame to the next, which is a cut: the black may begin and end right there.
        self.assertTrue(self.SIGN[0] - 24 <= m["start_frame"] <= self.SIGN[0], m["start_frame"])
        self.assertTrue(self.SIGN[1] < m["end_frame"] <= self.SIGN[1] + 24, m["end_frame"])
        self.assertEqual([r["found"] for r in sm["seen"]["marks"]], [True])
        # What is written mutes nothing: every mute of the film is one of the words that are said.
        self.assertEqual(sorted(t for x in sm["moments"] if x["category"] == "language" for t in x["vidangel"]["tags"]),
                         [t["tag_id"] for t in self.tags])
        out, done = self.render(report)
        self.assertNotIn("box_qc", done)
        was, now = self.pictures(self.film), self.pictures(out)
        self.assertEqual(len(now), self.SECONDS * 24)
        for f in range(len(now)):
            black = max(now[f][:64] + now[f][-64:]) < 24            # its reason is written in the middle
            self.assertEqual(black, m["start_frame"] <= f < m["end_frame"], f)
            if not black:
                self.assertLess(sum(abs(a - b) for a, b in zip(was[f], now[f])) / 576.0, 3.0, f)

    def test_a_film_without_such_a_mark_is_not_looked_at_and_comes_out_the_same(self):
        with mock.patch.object(seen, "stills", side_effect=AssertionError("it was looked at")):
            sm, _report = self.scan(self.tags)
        self.assertEqual(self.looks, 0)
        self.assertNotIn("seen", sm)
        self.assertEqual({m["category"] for m in sm["moments"]}, {"language"})

    def test_a_word_that_is_only_in_the_lines_for_another_language_covers_nothing(self):
        """VidAngel marks the copy it plays, which has those lines in its picture. Here they are a track that nothing else in
        the scan reads."""
        film = os.path.join(self.dir, "Drawn (2020) {edition-Two languages}.mkv")
        every, foreign = (os.path.join(self.dir, n) for n in ("every.srt", "foreign.srt"))
        for path, line in ((every, "[He asks for his car.]"), (foreign, "Where is my shitty car?")):
            with open(path, "w") as f:
                f.write("1\n00:00:50,000 --> 00:00:52,000\n%s\n" % line)
        subprocess.run([versions.FFMPEG, "-nostdin", "-v", "error", "-i", self.film, "-i", every, "-i", foreign, "-map", "0", "-map",
                        "1", "-map", "2", "-c", "copy", "-c:s", "srt", "-metadata:s:s", "language=eng", "-disposition:s:0", "0",
                        "-disposition:s:1", "forced", film], check=True)
        sm, _report = self.scan(self.tags + [dict(self.sign, description="sh*t")], film=film)
        self.assertEqual([(r["found"], r["why"]) for r in sm["seen"]["marks"]], [(False, seen.OF_THEIR_COPY)])
        self.assertEqual({m["category"] for m in sm["moments"]}, {"language"})

    def test_the_same_line_in_a_file_beside_the_film_explains_nothing(self):
        """It can be another cut's."""
        beside = os.path.join(self.dir, "Drawn (2020).en.srt")
        with open(beside, "w") as f:
            f.write("1\n00:00:50,000 --> 00:00:52,000\nWhere is my shitty car?\n")
        sm, _report = self.scan(self.tags + [dict(self.sign, description="sh*t")], sidecar=beside)
        self.assertEqual([(r["found"], r["why"]) for r in sm["seen"]["marks"]], [(False, seen.NOT_READ)])
        self.assertIn("seen", {m["category"] for m in sm["moments"]})

    def test_a_machine_without_the_model_covers_all_of_the_time_that_is_marked(self):
        sm, _report = self.scan(self.tags + [self.sign], ready=(False, "the model is not in its folder"))
        (m,) = [m for m in sm["moments"] if m["category"] == "seen"]
        self.assertLess(m["start_frame"], self.SIGN[0] - 24)
        self.assertEqual([r["found"] for r in sm["seen"]["marks"]], [None])


if __name__ == "__main__":
    unittest.main()
