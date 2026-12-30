#!/usr/bin/python3
"""Tests for engine/spoken.py — the film's own captions on its black screens (2026-12-27)."""
import json
import os
import shutil
import tempfile
import unittest

import captions
import lexicon
import lineword
import spoken

RATE = "24/1"          # a frame is 1/24 s, so 100 cs is 24 frames


def cue(a, b, text, track="s1", role="full"):
    return {"track": track, "role": role, "start_cs": a * 100, "end_cs": b * 100, "text": text}


def word(t, text, prob=0.9, length=30):
    return {"start_cs": t * 100, "end_cs": t * 100 + length, "text": text, "prob": prob}


def track(a, b, tid="m1"):
    return {"id": tid, "start_frame": a * 24, "end_frame": b * 24}


def mute(a, b, text=None, decision="mute", **more):
    m = {"category": "language", "decision": decision, "start_frame": int(a * 24),
         "end_frame": int(b * 24)}
    if text is not None:
        m["text"] = text
    m.update(more)
    return m


LX = lexicon.Lexicon()


class SaidTests(unittest.TestCase):
    def test_a_plain_line_is_shown_as_it_is(self):
        self.assertEqual(spoken.said("You want a glass of water?"), ["You want a glass of water?"])

    def test_a_described_sound_is_not_shown(self):
        """On a black screen "[moans]" describes exactly what was filtered."""
        self.assertEqual(spoken.said("[moans]"), [])
        self.assertEqual(spoken.said("(gunshot)"), [])
        self.assertEqual(spoken.said("[sighs] Come here."), ["Come here."])

    def test_a_described_sound_over_two_rows_is_not_shown_either(self):
        """It was read out as a line, and printed: the very sound that was taken away."""
        self.assertEqual(spoken.said("[woman moaning\nsoftly]"), [])
        self.assertEqual(spoken.said("- (man sighing\nin his sleep)\n- Come here."), ["Come here."])

    def test_a_song_is_not_shown(self):
        self.assertEqual(spoken.said("\u266a I drove all night \u266a"), [])

    def test_a_line_of_noises_is_not_shown(self):
        self.assertEqual(spoken.said("Oh! Oh!"), [])
        self.assertEqual(spoken.said("Mmm."), [])
        for noise in ("Aaaargh!", "Ungh!", "Uuugh...", "Arrgh!", "Ooooh!", "Hmmm.", "Grrr!", "Nnngh!", "Hahaha!"):
            self.assertEqual(spoken.said(noise), [], noise)
        for word in ("Ow, my arm!", "A gun!", "Among us.", "High.", "Hang on!", "No!"):
            self.assertEqual(spoken.said(word), [word])

    def test_a_number_is_something_said(self):
        """A sum, an age or a time is plot; a line of nothing else was dropped, and that half of a line of two."""
        for line in ("$430,000.", "45.60.", "11:00.", "100%."):
            self.assertEqual(spoken.said(line), [line])
            self.assertEqual(spoken.said(line, noises=True), [line])
        self.assertEqual(spoken.said("- She was 19 years old.\n- 17."), ["- She was 19 years old.", "- 17."])
        self.assertEqual(spoken.said("[2 gunshots]"), [])
        self.assertEqual(spoken.said("MAN 2: Oh!"), [])

    def test_a_speaker_label_goes_and_the_line_stays(self):
        self.assertEqual(spoken.said("IRENE: Who were they?"), ["Who were they?"])

    def test_the_name_of_who_speaks_is_never_a_word_of_the_line(self):
        """A made voice said "Woman" before what the woman said."""
        for text, lines in (("- MAN 1: Sit down.\n- WOMAN: Why should I?", ["- Sit down.", "- Why should I?"]),
                            ("JOS\u00c9: Come in.", ["Come in."]), ("MAN #2: Come in.", ["Come in."]),
                            ("McCOY: Come in.", ["Come in."]), ("Woman: Come in.", ["Come in."]),
                            ("[man]: Come in.", ["Come in."]), ("MAN (ON PHONE): Come in.", ["Come in."]),
                            ("- (JOHN) Come in.", ["Come in."])):
            self.assertEqual(spoken.said(text), lines, text)
        for text in ("Listen: I was wrong.", "He said: come in."):
            self.assertEqual(spoken.said(text), [text])

    def test_a_song_over_two_rows_is_a_song_in_both(self):
        for text in ("\u266a I drove all night\nTo get to you", "I drove all night\nTo get to you \u266a",
                     "\u266a I drove all night\n\u266a To get to you", "# I drove all night\nTo get to you #",
                     "\u266a\u266a I drove all night"):
            self.assertEqual(spoken.said(text), [], text)
        self.assertEqual(spoken.said("\u266a I drove all night\n- Who is there?"), ["Who is there?"])
        self.assertEqual(spoken.said("- Who is there?\n- \u266a I drove all night"), ["Who is there?"])
        self.assertEqual(spoken.said("\u266a I drove \u266a Who is there?"), ["Who is there?"])
        self.assertEqual(spoken.said("We live at #5.\nThey live at #6."), ["We live at 5.", "They live at 6."])

    def test_two_speakers_keep_their_dashes(self):
        self.assertEqual(spoken.said("- You want a glass of water?\n- OK."),
                         ["- You want a glass of water?", "- OK."])

    def test_a_hidden_word_becomes_a_dash_and_a_run_of_them_is_one(self):
        hidden = lambda w: w.lower().strip(".,") in ("darn", "heck")   # noqa: E731
        self.assertEqual(spoken.said("What the heck do you want?", hidden),
                         ["What the \u2014 do you want?"])
        self.assertEqual(spoken.said("That is one darn heck car.", hidden),
                         ["That is one \u2014 car."])

    def test_a_line_that_is_nothing_but_hidden_words_is_not_shown(self):
        hidden = lambda w: w.lower().strip(".,!") in ("darn", "heck")  # noqa: E731
        self.assertEqual(spoken.said("Darn!", hidden), [])
        self.assertEqual(spoken.said("Darn!\nGet out.", hidden), ["Get out."])

    def test_what_each_dash_stands_for_is_told_when_it_is_asked_for(self):
        """lineword words a line by the word behind the dash, so it is told which; and a line
        that is nothing but one stays, for G has a silly word to put there."""
        hidden = lambda w: w.lower().strip(".,!") in ("darn", "heck")  # noqa: E731
        words = []
        self.assertEqual(spoken.said("One darn heck car \u2014 no.\nDarn!", hidden, words),
                         ["One \u2014 car \u2014 no.", "\u2014!"])
        self.assertEqual(words, ["darn heck", "", "Darn"])

    def test_at_most_two_lines_of_about_a_subtitles_width(self):
        long = ("They said they were going to come after Benicio and Irene next "
                "if I did not do what they asked me to do this week")
        rows = spoken.said(long)
        self.assertLessEqual(len(rows), captions.MAX_SPOKEN_LINES)
        rows = spoken.said("One.\nTwo.\nThree.")
        self.assertLessEqual(len(rows), captions.MAX_SPOKEN_LINES)

    def test_garbage_is_total(self):
        for junk in (None, "", "\n\n", "...", "-"):
            self.assertEqual(spoken.said(junk), [])
        self.assertEqual(spoken.said(7), ["7"])


class HushTests(unittest.TestCase):
    def test_a_mutes_own_words_are_hidden_in_the_caption_over_it(self):
        over = spoken.hush([mute(10.5, 11, "frak")], RATE, LX)
        hidden, unplaced = over(1000, 1300)
        self.assertTrue(hidden("frak"))
        self.assertTrue(hidden("Frak!"))
        self.assertFalse(hidden("water"))
        self.assertEqual(unplaced, 0.0)

    def test_one_or_more_of_it_is_the_same_word(self):
        """Pulp Fiction 1:07:30: whisper wrote "slope's", the subtitles say "slopes", no list has
        either (VidAngel marks it), and the caption printed it."""
        for heard, read in (("slope's", "slopes"), ("mongoloids", "Mongoloid!"), ("fairy", "fairies")):
            hidden = spoken.hush([mute(10.5, 11, heard)], RATE, LX)(1000, 1300)[0]
            self.assertTrue(hidden(read), read)
        self.assertFalse(spoken.hush([mute(10.5, 11, "ass")], RATE, None)(1000, 1300)[0]("as"))

    def test_what_the_subtitle_says_another_way_itself_is_not_hidden(self):
        """A card of the subtitles' own table (lineword.unsaid): the line is reworded whole, and dashes for "in" and "my"
        would only spoil it. Nor is it a stretch nobody knows the word of."""
        over = spoken.hush([mute(10.5, 11, "in my clit.", unsaid=True)], RATE, LX)
        hidden, unplaced = over(1000, 1300)
        self.assertEqual([hidden(w) for w in ("in", "my", "clit")], [False, False, False])
        self.assertEqual(unplaced, 0.0)

    def test_a_mute_elsewhere_in_the_film_hides_nothing_here(self):
        over = spoken.hush([mute(60, 61, "frak")], RATE, LX)
        self.assertFalse(over(1000, 1300)[0]("frak"))

    def test_the_harmless_half_of_a_muted_word_is_not_hidden_in_the_rest_of_the_line(self):
        """2026-12-29: the "up" of a line was a dash because its other sentence had this word."""
        hidden = spoken.hush([mute(10.5, 11, "messed fucked-up")], RATE, LX)(1000, 1300)[0]
        self.assertEqual([hidden(w) for w in ("fucked-up", "Fucked", "up", "half-up")], [True, True, False, False])
        hidden = spoken.hush([mute(10.5, 11, "half-assed")], RATE, LX)(1000, 1300)[0]
        self.assertEqual([hidden(w) for w in ("half-assed", "half", "half-baked")], [True, False, False])
        hidden = spoken.hush([mute(10.5, 11, "frak-frik")], RATE, LX)(1000, 1300)[0]      # not on the list: whole
        self.assertEqual([hidden(w) for w in ("frak-frik", "frik")], [True, False])

    def test_a_bleep_is_a_mute(self):
        """pass2 renders it as one (MUTE_DECISIONS), so its word is not printed either."""
        hidden = spoken.hush([mute(10.5, 11, "hell", decision="bleep")], RATE, LX)(1000, 1300)[0]
        self.assertTrue(hidden("hell"))

    def test_a_listed_word_is_hidden_unless_this_edition_keeps_it_right_here(self):
        over = spoken.hush([], RATE, LX)
        self.assertTrue(over(1000, 1300)[0]("hell"))
        over = spoken.hush([mute(10.5, 11, "hell", decision="doesnt_count")], RATE, LX)
        self.assertFalse(over(1000, 1300)[0]("hell"))
        self.assertTrue(over(9000, 9300)[0]("hell"))        # kept there, not known here

    def test_a_word_muted_and_kept_in_one_caption_is_hidden(self):
        over = spoken.hush([mute(10.2, 10.5, "hell", decision="doesnt_count"),
                            mute(11, 11.4, "hell")], RATE, LX)
        self.assertTrue(over(1000, 1300)[0]("hell"))

    def test_a_hyphenated_word_is_hidden_for_any_part(self):
        over = spoken.hush([], RATE, LX)
        self.assertTrue(over(0, 100)[0]("fine-ass"))

    def test_the_word_drive_printed_is_on_the_list_now(self):
        over = spoken.hush([], RATE, LX)
        self.assertTrue(over(0, 100)[0]("pussy"))
        self.assertTrue(over(0, 100)[0]("whorehouse"))

    def test_a_mute_with_no_word_is_counted_by_how_much_of_the_caption_it_takes(self):
        over = spoken.hush([mute(10, 20)], RATE, LX)
        self.assertEqual(over(1200, 1400)[1], 1.0)
        self.assertAlmostEqual(over(1900, 2100)[1], 0.5)
        self.assertEqual(over(3000, 3100)[1], 0.0)

    def test_a_scenes_own_mute_hides_nothing(self):
        """A sex scene is muted and its lines are shown; the sound-only tags are that kind."""
        scene = {"category": "nudity", "decision": "blackout+mute", "start_frame": 0,
                 "end_frame": 2400}
        sound = mute(10, 20, vidangel={"sound_only": True})
        over = spoken.hush([scene, sound], RATE, LX)
        hidden, unplaced = over(1200, 1400)
        self.assertEqual(unplaced, 0.0)
        self.assertFalse(hidden("water"))

    def test_without_a_list_only_the_mutes_speak(self):
        over = spoken.hush([mute(10.5, 11, "frak")], RATE, None)
        hidden, _u = over(1000, 1300)
        self.assertTrue(hidden("frak"))
        self.assertFalse(hidden("hell"))

    def test_garbage_is_total(self):
        over = spoken.hush([None, {}, {"category": "language"}, mute(5, 4, "x")], RATE, LX)
        self.assertEqual(over(0, 0)[1], 0.0)
        self.assertEqual(spoken.hush(None, "junk", LX)(0, 100)[1], 0.0)


class PickTrackTests(unittest.TestCase):
    BLACK = [(1000, 2000)]

    def test_the_dialogue_track_before_the_sdh_one_when_they_say_the_same(self):
        cues = [cue(11, 12, "Hello.", "s7", "sdh"), cue(11, 12, "Hello.", "s6", "full")]
        self.assertEqual(spoken.pick_track(cues, self.BLACK), "s6")

    def test_the_track_that_says_the_most_during_the_black(self):
        cues = [cue(11, 12, "SIGN: KEEP OUT", "s2", "forced"),
                cue(11, 12, "Hello.", "s7", "sdh"), cue(13, 14, "Goodbye.", "s7", "sdh")]
        self.assertEqual(spoken.pick_track(cues, self.BLACK), "s7")

    def test_a_track_that_only_describes_sounds_there_is_not_chosen(self):
        cues = [cue(11, 12, "[moans]", "s7", "sdh"), cue(50, 51, "Hello.", "s7", "sdh")]
        self.assertIsNone(spoken.pick_track(cues, self.BLACK))

    def test_garbage_is_total(self):
        self.assertIsNone(spoken.pick_track(None, self.BLACK))
        self.assertIsNone(spoken.pick_track([None, {}, {"track": "a", "start_cs": "x"}], self.BLACK))


class FromWordsTests(unittest.TestCase):
    def test_words_become_lines_broken_at_a_pause(self):
        rows = spoken.from_words([word(10, "who"), word(10.4, "were"), word(10.8, "they?"),
                                  word(14, "nobody.")])
        self.assertEqual([r["text"] for r in rows], ["Who were they?", "Nobody."])
        self.assertEqual(rows[0]["start_cs"], 1000)
        self.assertGreater(rows[0]["end_cs"], 1080)

    def test_guessed_words_and_noises_are_not_lines(self):
        rows = spoken.from_words([word(10, "uh"), word(10.4, "listen", prob=0.1),
                                  word(11, "run")])
        self.assertEqual([r["text"] for r in rows], ["Run"])

    def test_a_long_run_of_speech_is_broken_into_readable_lines(self):
        rows = spoken.from_words([word(10 + k * 0.3, "word%d" % k) for k in range(40)])
        self.assertGreater(len(rows), 3)
        for r in rows:
            self.assertLessEqual(len(r["text"]), captions.SPOKEN_WRAP)

    def test_garbage_is_total(self):
        self.assertEqual(spoken.from_words(None), [])
        self.assertEqual(spoken.from_words([None, {}, {"start_cs": "x", "text": "a"}]), [])


class LinesTests(unittest.TestCase):
    def test_a_line_is_on_the_frames_its_caption_is_up_for(self):
        """User-dictated 2026-12-27: "they appear when they would appear if the blacked out
        scene didn't occur"."""
        rows, info = spoken.lines([track(10, 20)], [cue(12, 14, "Who were they?")], [], RATE)
        self.assertEqual(rows, [{"id": "say0001", "start_frame": 288, "end_frame": 336,
                                 "text": "Who were they?"}])
        self.assertEqual((info["source"], info["track"], info["shown"]), ("subtitles", "s1", 1))

    def test_a_line_outside_every_black_screen_is_not_a_row(self):
        rows, _i = spoken.lines([track(10, 20)], [cue(30, 32, "Later.")], [], RATE)
        self.assertEqual(rows, [])

    def test_a_line_is_clipped_to_the_black_and_never_reaches_past_it(self):
        rows, _i = spoken.lines([track(10, 20)], [cue(18, 23, "We need to leave now.")], [], RATE)
        self.assertEqual((rows[0]["start_frame"], rows[0]["end_frame"]), (432, 480))

    def test_the_last_flash_of_a_line_as_the_black_begins_is_not_shown(self):
        rows, _i = spoken.lines([track(10, 20)], [cue(7, 10.2, "Almost gone.")], [], RATE)
        self.assertEqual(rows, [])
        rows, _i = spoken.lines([track(10, 20)], [cue(10, 10.3, "No.")], [], RATE)
        self.assertEqual(len(rows), 1)                      # a short line, whole: shown

    def test_one_track_only_so_a_line_is_never_doubled(self):
        cues = [cue(12, 14, "Who were they?", "s6", "full"),
                cue(12, 14, "IRENE: Who were they?", "s7", "sdh")]
        rows, info = spoken.lines([track(10, 20)], cues, [], RATE)
        self.assertEqual(len(rows), 1)
        self.assertEqual(info["track"], "s6")

    def test_a_sex_scenes_sounds_are_not_captions_but_its_lines_are(self):
        cues = [cue(11, 12, "[moaning]", "s7", "sdh"), cue(13, 15, "Oh! Oh!", "s7", "sdh"),
                cue(16, 18, "I have to go.", "s7", "sdh")]
        rows, _i = spoken.lines([track(10, 20)], cues, [], RATE)
        self.assertEqual([r["text"] for r in rows], ["I have to go."])

    def test_a_muted_word_is_never_printed(self):
        over = spoken.hush([mute(12.5, 13, "frak")], RATE, LX)
        rows, info = spoken.lines([track(10, 20)], [cue(12, 14, "What the frak is that?")],
                                  [], RATE, over)
        self.assertEqual(rows[0]["text"], "What the \u2014 is that?")
        self.assertEqual(info["masked"], 1)
        self.assertEqual(rows[0]["muted"], ["frak"])

    def test_a_line_with_no_muted_word_says_nothing_about_one(self):
        rows, _i = spoken.lines([track(10, 20)], [cue(12, 14, "Who is that?")], [], RATE)
        self.assertNotIn("muted", rows[0])

    def test_a_line_under_a_mute_that_names_no_word_is_not_shown(self):
        """Drive, 2026-12-27: a 7 s stretch muted for a word nobody could place held a word
        the list did not know, and the caption printed it."""
        over = spoken.hush([mute(11, 19)], RATE, LX)
        rows, info = spoken.lines([track(10, 20)], [cue(12, 14, "Any word here may be it.")],
                                  [], RATE, over)
        self.assertEqual([(r["text"], r["under"], r["names"]) for r in rows], [("Any word here may be it.", True, [])])
        mutes = [dict(mute(11, 19), vidangel={"slot": True})]
        shown, info = lineword.fit(rows, mutes, RATE, "PG")     # and what may be shown of it is decided there
        self.assertEqual((shown, info["muted"]), ([], 1))

    def test_two_black_screens_a_line_spans_each_carry_it(self):
        rows, _i = spoken.lines([track(10, 12), track(13, 20, "m2")],
                                [cue(11, 14, "A long line over a gap.")], [], RATE)
        self.assertEqual([(r["start_frame"], r["end_frame"]) for r in rows],
                         [(264, 288), (312, 336)])
        self.assertEqual(len(set(r["id"] for r in rows)), 2)

    def test_with_no_subtitles_the_transcript_speaks(self):
        rows, info = spoken.lines([track(10, 20)], [],
                                  [word(12, "who"), word(12.4, "were"), word(12.8, "they")], RATE)
        self.assertEqual([r["text"] for r in rows], ["Who were they"])
        self.assertEqual(info["source"], "transcript")

    def test_nothing_to_read_is_no_rows_and_no_error(self):
        rows, info = spoken.lines([track(10, 20)], [], [], RATE)
        self.assertEqual((rows, info["shown"], info["source"]), ([], 0, None))
        self.assertEqual(spoken.lines([], [cue(1, 2, "x")], [], RATE)[0], [])
        self.assertEqual(spoken.lines([track(10, 20)], [cue(12, 14, "Hi there.")], [], "junk")[0], [])

    def test_every_row_can_be_laid_out(self):
        long = "They said they were going to come after Benicio and Irene next week"
        rows, _i = spoken.lines([track(10, 20)], [cue(12, 16, long)], [], RATE)
        got = captions.spoken_rows(rows[0]["text"])
        self.assertLessEqual(len(got), captions.MAX_SPOKEN_LINES)
        self.assertEqual(" ".join(got), long)


class WhereSilentTests(unittest.TestCase):
    """User-dictated 2026-12-27, of the reel with every black screen carrying the film's
    lines: "the subtitles shouldn't appear on blacked blocks that still have sound". A line
    that can be heard is not also printed; a black screen gets the film's captions only on
    the frames where its sound is off."""

    def spans(self, tracks, silent):
        return [(t["start_frame"], t["end_frame"]) for t in spoken.where_silent(tracks, silent)]

    def test_a_black_screen_with_its_sound_on_gets_nothing(self):
        self.assertEqual(self.spans([track(10, 20)], []), [])
        self.assertEqual(self.spans([track(10, 20)], [(21 * 24, 30 * 24)]), [])

    def test_a_muted_black_screen_is_whole(self):
        self.assertEqual(self.spans([track(10, 20)], [(10 * 24, 20 * 24)]), [(240, 480)])
        self.assertEqual(self.spans([track(10, 20)], [(0, 9999)]), [(240, 480)])

    def test_only_the_frames_that_are_both_black_and_silent(self):
        """A sound-only mute that runs into a black screen whose own sound is kept."""
        self.assertEqual(self.spans([track(10, 20)], [(15 * 24, 25 * 24)]), [(360, 480)])
        self.assertEqual(self.spans([track(10, 20), track(30, 40, "m2")],
                                    [(12 * 24, 14 * 24), (16 * 24, 32 * 24)]),
                         [(288, 336), (384, 480), (720, 768)])

    def test_touching_mutes_are_one_stretch(self):
        self.assertEqual(self.spans([track(10, 20)], [(240, 300), (300, 480)]), [(240, 480)])

    def test_garbage_is_total(self):
        self.assertEqual(spoken.where_silent(None, None), [])
        self.assertEqual(spoken.where_silent([track(10, 20)], None), [])
        self.assertEqual(spoken.where_silent([track(10, 20)], [("x", 5), (9, 3), None]), [])

    def test_a_line_said_where_the_sound_is_kept_is_not_a_row(self):
        tracks = [track(10, 20), track(30, 40, "m2")]            # the first keeps its sound
        cues = [cue(12, 14, "You can hear me say this."), cue(32, 34, "And this is read.")]
        rows, info = spoken.lines(spoken.where_silent(tracks, [(30 * 24, 40 * 24)]), cues, [], RATE)
        self.assertEqual([(r["start_frame"], r["text"]) for r in rows],
                         [(32 * 24, "And this is read.")])
        self.assertEqual(info["shown"], 1)


class DigestAndLoadTests(unittest.TestCase):
    def test_the_digest_moves_with_a_line_or_its_frames_and_nothing_else(self):
        a = [{"id": "say0001", "start_frame": 10, "end_frame": 20, "text": "Run."}]
        self.assertEqual(spoken.digest(a), spoken.digest([dict(a[0], id="other")]))
        self.assertNotEqual(spoken.digest(a), spoken.digest([dict(a[0], text="Walk.")]))
        self.assertNotEqual(spoken.digest(a), spoken.digest([dict(a[0], end_frame=21)]))
        self.assertNotEqual(spoken.digest(a), spoken.digest([]))

    def test_load_reads_what_the_scan_left(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        self.assertTrue(spoken.load(d)[2])
        self.assertTrue(spoken.load("")[2])
        with open(os.path.join(d, "words.json"), "w") as f:
            json.dump([word(1, "hi")], f)
        cues, words, why = spoken.load(d)
        self.assertEqual((cues, len(words), why), ([], 1, ""))
        with open(os.path.join(d, "subtitles.json"), "w") as f:
            json.dump({"cues": [cue(1, 2, "Hi.")]}, f)
        self.assertEqual(len(spoken.load(d)[0]), 1)
        with open(os.path.join(d, "words.json"), "w") as f:
            f.write("{not json")
        self.assertEqual(spoken.load(d)[1], [])


if __name__ == "__main__":
    unittest.main()
