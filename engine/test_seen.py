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
        cut = answer("Dear all", "Chapter one")[:-1] + ', {"bbox_2d": [5, 5, 9, 9], "text_con'
        self.assertEqual([t for t, _b in seen.rows(cut)], ["Dear all", "Chapter one"])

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
        self.assertFalse(seen.explained(want(("shit",)), [], heard, RATE, LX, foreign=self.CUES))

    def test_another_word_or_another_time_explains_nothing(self):
        self.assertFalse(seen.explained(want(("shit",)), self.CUES, [], RATE, LX))
        self.assertFalse(seen.explained(want(lo=2000, hi=2100), self.CUES, [], RATE, LX))
        self.assertFalse(seen.explained(want(()), self.CUES, [], RATE, LX))


class VerdictTests(unittest.TestCase):
    """The mark is 100 to 148 (two seconds); what is looked at begins and ends further out."""
    FRAMES = list(range(52, 200, 6))
    W = dict(lo=100, hi=148)

    def verdict(self, there=(), said="FUCK YOU", w=None, cues=(), why="", failed=()):
        reads = dict((f, seen.rows(answer(said) if f in there else "[]")) for f in self.FRAMES)
        reads.update((f, None) for f in failed)
        return seen.verdict(w or want(**self.W), self.FRAMES, reads, RATE, [(0, 1000)], cues, [], LX, why)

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

    def test_one_failed_look_without_the_word_anywhere_proves_nothing(self):
        v = self.verdict(failed=[124], why="the card was busy")
        self.assertEqual((v["found"], v["black"]), (None, [(100, 148)]))

    def test_a_subtitle_of_vidangels_own_copy_is_not_in_our_picture(self):
        cues = [{"start_cs": 420, "end_cs": 500, "text": "Fuck off."}]
        v = self.verdict(cues=cues)
        self.assertEqual((v["found"], v["black"]), (False, []))
        self.assertIn("subtitle", v["why"])

    def test_not_looked_at_is_never_explained_away(self):
        cues = [{"start_cs": 420, "end_cs": 500, "text": "Fuck off."}]
        self.assertEqual(self.verdict(failed=self.FRAMES, cues=cues, why="no model")["black"], [(100, 148)])

    def test_a_remark_names_no_word_so_all_of_its_time_is_black(self):
        v = self.verdict([118], said="LIVE GIRLS", w=want((), **self.W))
        self.assertEqual(v["black"], [(100, 148)])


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

    def test_a_mark_that_was_simply_found_says_no_more_than_that(self):
        rec = {"looks": 61, "marks": [{"tags": [1], "first": 0, "last": 9, "found": True, "black": [(5, 9)], "why": ""}]}
        self.assertEqual(seen.summary(rec), "1 of 1 read in the picture")


class LookTests(unittest.TestCase):
    """The whole look on a drawn film: real ffmpeg, a stand-in for the model."""
    @classmethod
    def setUpClass(cls):
        cls.films = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, cls.films)
        cls.film = cls.drawn(24)

    def setUp(self):
        self.dir, self.asked, self.shown = tempfile.mkdtemp(), [], []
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

    def model(self, first, last, fails=None):
        """Sees the word on the frames first..last, told by their brightness alone."""
        def run(spec_path, said_path, abort=None, on_progress=None):
            with open(spec_path) as f:
                spec, out = json.load(f), []

            def write():
                with open(said_path, "w") as f:
                    json.dump({"results": out}, f)
            shown = self.frames_of([item["images"][0] for item in spec["items"]])
            for n, item in enumerate(spec["items"]):
                if fails and n >= fails[0]:
                    write()
                    why, fails[:] = fails[1], [10 ** 9, ""]
                    return False, why
                self.asked.append(item["id"])
                self.shown.append(shown[n])
                there = first <= round(shown[n]) <= last and '"fuck"' in item["question"]
                out.append({"id": item["id"], "text": answer("FUCK YOU") if there else "[]"})
                if on_progress:
                    on_progress(n + 1, len(spec["items"]))
            write()
            return True, said_path
        return run

    def look(self, model, tags=None, ready=(True, ""), film=None, rate=RATE, **more):
        fit = dict(FIT, offset=0.0, offset_lo=0.0, offset_hi=0.0)
        seam = dict(ready=lambda: ready, take=lambda: (type("H", (), {"release": lambda self: None})(), ""), run=model)
        return seen.ensure({"fit": fit}, tags or [tag(0, 0, "f-word")], film or self.film, rate, 192, [(0, 192)], None, False,
                           os.path.join(self.dir, "seen"), LX, ask=seam, **more)

    def test_the_black_is_where_the_word_is(self):
        cards, rec = self.look(self.model(60, 95))
        self.assertEqual(len(cards), 1)
        a, b = cards[0]["start_frame"], cards[0]["end_frame"]
        self.assertTrue(42 <= a <= 54 and 102 <= b <= 114, (a, b))
        self.assertEqual([r["found"] for r in rec["marks"]], [True])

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

    def test_the_lines_for_another_language_are_read_only_for_a_mark_nothing_else_explains(self):
        """Reading them costs a walk through the whole film."""
        asked = []

        def lines():
            asked.append(1)
            return [{"start_cs": 0, "end_cs": 200, "text": "Where is the fucking car?"}]
        self.look(self.model(60, 95), foreign=lines)
        self.assertEqual(asked, [])
        cards, rec = self.look(self.model(0, -1), foreign=lines, tags=[tag(0, 0, "f-word", tid=n) for n in (1, 2)], ident="another")
        self.assertEqual((cards, asked), ([], [1]))
        self.assertEqual([(r["found"], r["why"]) for r in rec["marks"]], [(False, seen.OF_THEIR_COPY)] * 2)

    def test_no_picture_of_the_film_is_left_lying_about(self):
        self.look(self.model(60, 95))
        self.assertEqual(os.listdir(os.path.join(self.dir, "seen")), [seen.FILE_NAME])

    def test_a_stop_is_a_stop(self):
        stop = threading.Event()
        stop.set()
        self.assertEqual(self.look(self.model(60, 95), abort=stop), ([], None))
        self.assertEqual(self.asked, [])


class FromTheListToTheFilmTests(unittest.TestCase):
    """A drawn film with a white sign on it goes through the real scan and the real render."""
    SECONDS, SIGN = 100, (1261, 1356)               # the sign's first and last frame; it stands at x 200, y 20, 80 x 40

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.film = os.path.join(cls.dir, "Drawn (2020) [1080p BluRay HEVC 10bit AC3 2.0].mkv")
        subprocess.run([versions.FFMPEG, "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                        "testsrc2=s=320x180:r=24:d=%d,drawbox=x=200:y=20:w=80:h=40:color=white:t=fill:"
                        "enable='between(n,%d,%d)'" % ((cls.SECONDS,) + cls.SIGN), "-f", "lavfi", "-i",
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
        self.looks = 0

    def model(self, spec_path, said_path, abort=None, on_progress=None):
        """Looks where the sign stands: white from edge to edge, or not."""
        with open(spec_path) as f:
            spec, out = json.load(f), []
        for item, there in zip(spec["items"], greys([item["images"][0] for item in spec["items"]], 2100, "crop=70:30:205:25")):
            out.append({"id": item["id"], "text": answer("FUCK") if min(there) > 225 else "[]"})
        self.looks += len(out)
        with open(said_path, "w") as f:
            json.dump({"results": out}, f)
        return True, said_path

    def scan(self, tags, tier="G", ready=(True, ""), film=None):
        out = tempfile.mkdtemp(dir=self.dir)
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
                mock.patch.object(seen, "_model", return_value=seam):
            sm, report = pass1.run(film or self.film, out_dir=out, tier=tier, plan={"groups": {}, "tags": {}})
        self.assertIsNotNone(sm, report)
        return sm, report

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
        with mock.patch.object(pass2.listened.lastlisten, "hear", return_value=({"words": [], "cuts": []}, "nobody speaks")), \
                mock.patch.object(pass2.voices, "model_ready", return_value=(False, "no voices in a test")):
            out, done = pass2.run(report["map"], self.film, out_dir=tempfile.mkdtemp(dir=self.dir), summaries=False,
                                  sound_fill=False)
        self.assertIsNotNone(out, done.get("error"))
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

    def test_a_machine_without_the_model_covers_all_of_the_time_that_is_marked(self):
        sm, _report = self.scan(self.tags + [self.sign], ready=(False, "the model is not in its folder"))
        (m,) = [m for m in sm["moments"] if m["category"] == "seen"]
        self.assertLess(m["start_frame"], self.SIGN[0] - 24)
        self.assertEqual([r["found"] for r in sm["seen"]["marks"]], [None])


if __name__ == "__main__":
    unittest.main()
