"""The subtitle cross-check (user-dictated 2026-10-07). Each test names the word it would have missed
or misplaced."""

import json
import os
import shutil
import tempfile
import unittest

import asr
import lexicon
import lineword
import moments
import subtitles as st


def W(text, s, e, prob=0.9):
    return {"text": text, "start_cs": float(s), "end_cs": float(e), "prob": prob}


def cue(s, e, text, track="s6_full", role="full"):
    return {"track": track, "role": role, "start_cs": s, "end_cs": e, "text": text}


LX, _ = lexicon.load(None)


class TrackTests(unittest.TestCase):
    def _s(self, index, codec, lang="eng", title="", forced=0, hi=0):
        return {"index": index, "codec_type": "subtitle", "codec_name": codec,
                "tags": {"language": lang, "title": title},
                "disposition": {"forced": forced, "hearing_impaired": hi}}

    def test_plain_and_sdh_english_are_both_read(self):
        """Drive (2011): English and English (SDH), both PGS, every disposition 0."""
        got = st.pick_tracks([self._s(6, "hdmv_pgs_subtitle", title="English"),
                              self._s(7, "hdmv_pgs_subtitle", title="English (SDH)"),
                              self._s(8, "hdmv_pgs_subtitle", lang="chi")])
        self.assertEqual([(t["index"], t["kind"], t["role"]) for t in got],
                         [(6, "pgs", "full"), (7, "pgs", "sdh")])

    def test_forced_and_commentary_tracks_are_skipped(self):
        got = st.pick_tracks([self._s(3, "subrip", forced=1), self._s(4, "subrip", title="Forced"),
                              self._s(5, "subrip", title="Commentary #2"), self._s(9, "subrip")])
        self.assertEqual([t["index"] for t in got], [9])

    def test_an_unreadable_codec_is_reported_not_dropped(self):
        got = st.pick_tracks([self._s(3, "dvb_teletext")])
        self.assertEqual(got[0]["kind"], "unsupported")

    def test_dvd_subtitles_are_read(self):
        """30 of the library's 806 films have their English subtitles only so (2026-12-29)."""
        got = st.pick_tracks([self._s(2, "dvd_subtitle"), self._s(3, "dvd_subtitle", lang="ger")])
        self.assertEqual([(t["index"], t["kind"]) for t in got], [(2, "vobsub")])
        self.assertEqual(st.build_extract_command("ffmpeg", "/f.mkv", got[0], "/o.mks")[-5:],
                         ["-c", "copy", "-f", "matroska", "/o.mks"])

    def test_a_film_with_nothing_better_has_the_track_it_calls_forced_read(self):
        """The Spy Next Door and The Adventures of Food Boy: one English track each, every line in
        it, with the "forced" mark on. One that is NAMED forced holds a few signs and no talk."""
        whole = self._s(3, "subrip", title="Eng BD-PGS", forced=1)
        self.assertEqual([t["index"] for t in st.pick_tracks([whole, self._s(4, "subrip", title="{Forced}", forced=1)])], [3])
        self.assertEqual([t["index"] for t in st.pick_tracks([whole, self._s(5, "subrip")])], [5])

    def test_tracks_nobody_named_a_language_for_are_read_when_none_is_english(self):
        """Idiocracy, The Giver, A Star Is Born and six more. What language each is in shows once
        it is read (ReadAllTests)."""
        got = st.pick_tracks([self._s(3, "subrip", lang=""), self._s(4, "mov_text", lang="und"),
                              self._s(5, "subrip", lang="ita"), self._s(6, "subrip", lang="", title="Forced")])
        self.assertEqual([(t["index"], t.get("unnamed")) for t in got], [(3, True), (4, True)])
        self.assertEqual([t["index"] for t in st.pick_tracks([self._s(3, "subrip", lang=""), self._s(7, "subrip")])],
                         [7])

    def test_extraction_shares_the_wavs_clock(self):
        """The file's own times, less the first picture's (read_all): the WAV begins there. Real
        files with every kind of start: test_soundclock.test_a_subtitle_is_on_it_too."""
        argv = st.build_extract_command("ffmpeg", "/f.mkv", {"index": 6, "kind": "pgs"}, "/o.sup")
        self.assertLess(argv.index("-copyts"), argv.index("-i"))
        self.assertEqual(argv[argv.index("-map") + 1], "0:6")
        self.assertIn("sup", argv)
        argv = st.build_extract_command("ffmpeg", "/f.mkv", {"index": 3, "kind": "text"}, "/o.srt")
        self.assertEqual(argv[argv.index("-c:s") + 1], "srt")

    def test_sidecars_by_plex_naming(self):
        names = ["Drive (2011).mkv", "Drive (2011).en.srt", "Drive (2011).eng.sdh.srt",
                 "Drive (2011).en.forced.srt", "Drive (2011).fr.srt", "Other.en.srt", "Drive (2011).srt"]
        got = st.match_sidecars("Drive (2011).mkv", names)
        self.assertEqual(sorted(got), [("Drive (2011).en.srt", "full"),
                                       ("Drive (2011).eng.sdh.srt", "sdh"),
                                       ("Drive (2011).srt", "full")])


class SidecarStrictnessTests(unittest.TestCase):
    def test_another_edition_or_another_film_is_not_ours(self):
        """Review 2026-10-07: "X.mkv" took "X {edition-Final Cut}.en.srt", and "Up.mkv" took "Upgrade"."""
        self.assertEqual(st.match_sidecars("X (1982).mkv", ["X (1982) {edition-Final Cut}.en.srt"]), [])
        self.assertEqual(st.match_sidecars("Up.mkv", ["Upgrade.en.srt"]), [])
        self.assertEqual(st.match_sidecars("Up (2009).mkv", ["Up (2009) {edition-Filtered PG}.en.srt"]), [])


class ReadingTests(unittest.TestCase):
    def test_a_missing_blank_line_does_not_fold_cues_together(self):
        text = "1\n00:00:01,000 --> 00:00:02,000\nfirst\n2\n00:00:03,000 --> 00:00:04,000\nsecond\n"
        self.assertEqual([c["text"] for c in st.parse_srt(text)], ["first", "second"])

    def test_hash_masks_survive_but_music_hashes_do_not(self):
        self.assertEqual(st.tokens(st.clean("# la la # shut the f### up")), ["la", "la", "shut", "the", "f###", "up"])

    def test_srt_with_markup_bom_and_dots(self):
        text = "﻿1\n00:01:02,500 --> 00:01:04,250\n<i>Hello</i> there\n\n" \
               "00:01:05.000 --> 00:01:06.000\n{\\an8}Second line\n"
        got = st.parse_srt(text)
        self.assertEqual(got, [{"start_cs": 6250, "end_cs": 6425, "text": "Hello there"},
                               {"start_cs": 6500, "end_cs": 6600, "text": "Second line"}])

    def test_a_clock_time_in_capitals_is_no_speaker(self):
        self.assertEqual(st.clean("MEET ME AT 5:30."), "MEET ME AT 5:30.")
        self.assertEqual(st.clean("MAN: DAMN, IT IS 5:30."), "DAMN, IT IS 5:30.")

    def test_sdh_annotations_speakers_and_dashes_are_not_speech(self):
        self.assertEqual(st.clean("[DOOR SLAMS]\nDRIVER: - Get in.\n(laughs) Now"), "Get in. Now")

    def test_god_damn_is_read_as_the_one_word_it_is(self):
        self.assertEqual(st.clean("God damn it! Oh, god\ndamned."), "Goddamn it! Oh, goddamned.")
        for fine in ("God, damn it", "God bless", "Damn God", "a demigod damn it"):
            self.assertEqual(st.clean(fine), fine)
        for words in ([], [W("God", 1000, 1020), W("damn", 1025, 1060)], [W("Goddamn", 1000, 1060)]):
            x = st.cross_reference(words, [cue(990, 1200, "God damn")], LX, lexicon, "PG-13")
            self.assertEqual(len(x["read_only"]) + len(x["corroborated"]), 1, words)

    def test_sung_words_are_kept(self):
        self.assertEqual(st.clean("♪ Into the night ♪"), "Into the night")

    def test_ocr_capital_i_misreads_are_repaired(self):
        self.assertEqual(st.clean("l've got it. l know."), "I've got it. I know.")
        # "lf they find us" was printed on a black screen (Pulp Fiction 1:18:51, 2026-12-28).
        self.assertEqual(st.clean("lf they find us\n- ls he a bad guy? lt's lrish, lsn't it"),
                         "If they find us Is he a bad guy? It's Irish, Isn't it")
        for fine in ("two lbs of it", "Smith ltd", "the llama", "lying low, all", "l***", "the lt. said"):
            self.assertEqual(st.clean(fine), fine)

    def test_tokens_keep_masks_and_apostrophes(self):
        self.assertEqual(st.tokens("Don't f*** with me, all-right"),
                         ["Don't", "f***", "with", "me", "all-right"])


class CrossReferenceTests(unittest.TestCase):
    def test_heard_and_read_keeps_the_transcripts_timing(self):
        words = [W("get", 1000, 1020), W("the", 1025, 1040), W("hell", 1045, 1090), W("out", 1095, 1120)]
        x = st.cross_reference(words, [cue(950, 1200, "Get the hell out")], LX, lexicon, "G")
        self.assertIn(2, x["corroborated"])
        self.assertEqual(x["read_only"], [])

    def test_another_form_of_the_same_entry_still_corroborates(self):
        """"fuckin" heard, "fucking" read: one word, not two."""
        words = [W("what", 1000, 1020), W("the", 1022, 1030), W("fuckin", 1035, 1080)]
        x = st.cross_reference(words, [cue(990, 1200, "What the fucking hell")], LX, lexicon, "PG-13")
        self.assertEqual(list(x["corroborated"]), [2])

    def test_a_word_read_but_not_heard_becomes_a_hit_placed_between_its_neighbours(self):
        """Drive: 3 of 8 sampled cues with listed words had one the transcript missed."""
        words = [W("get", 1000, 1020), W("out", 1100, 1120)]
        x = st.cross_reference(words, [cue(950, 1200, "Get the hell out")], LX, lexicon, "G")
        self.assertEqual(len(x["read_only"]), 1)
        h = x["read_only"][0]
        self.assertEqual((h["base"], h["category"]), ("hell", "profanity"))
        self.assertTrue(1020 <= h["start_cs"] < 1100, h)
        self.assertEqual(h["how"], "between heard words")

    def test_a_censored_subtitle_word_is_still_found(self):
        x = st.cross_reference([], [cue(1000, 1200, "Shut the f*** up")], LX, lexicon, "PG-13")
        self.assertEqual(len(x["read_only"]), 1)
        self.assertTrue(x["read_only"][0]["censored"])

    def test_the_same_line_on_two_tracks_is_one_word(self):
        cues = [cue(1000, 1200, "Oh hell", "s6_full", "full"), cue(1010, 1190, "Oh, hell!", "s7_sdh", "sdh")]
        x = st.cross_reference([], cues, LX, lexicon, "G")
        self.assertEqual(len(x["read_only"]), 1)

    def test_a_word_the_tier_does_not_mute_is_not_a_hit(self):
        x = st.cross_reference([], [cue(1000, 1200, "Oh hell")], LX, lexicon, "PG-13")
        self.assertEqual(x["read_only"], [])

    def test_an_impossibly_long_heard_word_cannot_drag_an_estimate_out_of_its_cue(self):
        """Drive: an 11-second DTW word pulled an estimate 13 s out of its own line."""
        words = [W("stretched", 28670, 29900), W("out", 30050, 30080)]
        x = st.cross_reference(words, [cue(29940, 30160, "stretched hell out")], LX, lexicon, "G")
        h = x["read_only"][0]
        self.assertTrue(29940 - 50 <= h["start_cs"] <= 30160, h)

    def test_a_word_read_twice_and_heard_once_is_one_heard_and_one_read(self):
        """Review 2026-10-07: one heard word "corroborated" every copy, so the second got no moment."""
        words = [W("oh", 1000, 1020), W("hell", 1030, 1070), W("no", 1080, 1100)]
        x = st.cross_reference(words, [cue(990, 1400, "Oh hell no, hell")], LX, lexicon, "G")
        self.assertEqual((x["stats"]["corroborated"], x["stats"]["read_only"]), (1, 1))

    def test_a_word_said_twice_in_one_line_is_two_hits(self):
        """Review 2026-10-07: the dedupe meant for two tracks collapsed two utterances on one."""
        x = st.cross_reference([], [cue(1000, 1150, "hell hell hell")], LX, lexicon, "G")
        self.assertEqual(len(x["read_only"]), 3)

    def test_two_tracks_of_a_word_said_twice_pair_up_one_to_one(self):
        cues = [cue(1000, 1200, "hell, hell", "s6_full"), cue(1000, 1200, "hell, hell", "s7_sdh", "sdh")]
        self.assertEqual(len(st.cross_reference([], cues, LX, lexicon, "G")["read_only"]), 2)

    def test_a_missing_word_is_placed_in_the_gap_not_its_first_half(self):
        """Review 2026-10-07: the interpolation divided by one too many."""
        words = [W("get", 1000, 1040), W("out", 1160, 1200)]
        h = st.cross_reference(words, [cue(950, 1250, "get hell out")], LX, lexicon, "G")["read_only"][0]
        self.assertEqual((h["start_cs"], h["end_cs"]), (1040.0, 1160.0))

    def test_a_line_that_ends_before_it_begins_is_muted_like_any_other(self):
        """Its range ran backwards and the mute was one frame long: the word could be heard."""
        for end in (900, 1000, None):
            x = st.cross_reference([], [cue(1000, end, "Oh hell")], LX, lexicon, "G")
            (m,) = moments.language_moments(st.flagged_with_sources([], x, LX, "G"), 25, [])
            self.assertTrue(m["start_frame"] <= 250 and m["end_frame"] >= 300, (end, m))

    def test_a_word_two_tracks_show_at_other_times_is_muted_in_both(self):
        """One hit stands for both, and only the first one's time was muted."""
        cues = [cue(1000, 1100, "Oh hell", "s6_full"), cue(1060, 1300, "Oh, hell!", "s7_sdh", "sdh")]
        (h,) = st.cross_reference([], cues, LX, lexicon, "G")["read_only"]
        self.assertTrue(h["within"][0] <= 1000 and h["within"][1] >= 1300, h)

    def test_a_reverent_line_read_but_not_heard_opens_as_not_counting(self):
        x = st.cross_reference([], [cue(1000, 1200, "God bless you")], LX, lexicon, "G")
        rows = st.flagged_with_sources([], x, LX, "G")
        self.assertTrue(rows and len(rows[0]) > 4 and rows[0][4])

    def test_the_stops_of_a_line_are_read_with_it(self):
        """"Thank you. God, that hurt." is no prayer, and only the full stop says so."""
        def reverent(text):
            return [h["reverent"] for h in
                    st.cross_reference([], [cue(1000, 1200, text)], LX, lexicon, "G")["read_only"]]
        self.assertEqual(reverent("Thank you. God, that hurt."), [False])
        self.assertEqual(reverent("- Well, thank God.\n- Oh, God, I love it."), [True, False])
        self.assertEqual(reverent("Oh, hell. God bless you."), [False, True])

    def test_a_loop_copy_the_subtitles_carry_is_corroborated(self):
        self.assertTrue(st.corroborates("No, no, no", 1000, 1150, [cue(990, 1200, "No, no, no!")], lexicon))
        self.assertFalse(st.corroborates("No, no, no", 9000, 9150, [cue(990, 1200, "No, no, no!")], lexicon))


class RefineTests(unittest.TestCase):
    def test_a_read_word_heard_again_takes_the_measured_timing(self):
        hits = st.cross_reference([], [cue(1000, 1200, "Oh hell no")], LX, lexicon, "G")["read_only"]
        calls = []

        def hear(wav, a, b, prefix, prompt=None, max_context=None, abort=None):
            calls.append((a, b, prompt, max_context))
            return [W("oh", 1010, 1030), W("hell", 1061, 1098, 0.8), W("no", 1100, 1130)], "ok"
        st.refine(hits, "/a.wav", "/tmp/x", LX, hear)
        self.assertEqual((hits[0]["start_cs"], hits[0]["end_cs"], hits[0]["refined"]), (1061.0, 1098.0, True))
        self.assertEqual(calls[0][2], "Oh hell no")
        self.assertEqual(calls[0][3], 0, "heard with the decoder's context reset")

    def test_not_heard_even_then_keeps_its_estimate_and_says_so(self):
        hits = st.cross_reference([], [cue(1000, 1200, "Oh hell no")], LX, lexicon, "G")["read_only"]
        est = hits[0]["start_cs"]
        st.refine(hits, "/a.wav", "/tmp/x", LX, lambda *a, **k: ([W("oh", 1010, 1030)], "ok"))
        self.assertEqual((hits[0]["start_cs"], hits[0]["refined"]), (est, False))

    def test_every_line_with_a_word_nobody_heard_is_listened_to(self):
        """Pulp Fiction had 79 such words and the cap was 60: the last nine, a robbery full of
        shouting, were never listened for (2026-12-28)."""
        cues = [cue(1000 * n, 1000 * n + 200, "Oh hell no %d" % n) for n in range(1, 131)]
        hits = st.cross_reference([], cues, LX, lexicon, "G")["read_only"]
        st.refine(hits, "/a.wav", "/tmp/x", LX,
                  lambda wav, a, b, *r, **k: ([W("oh", a + 110, a + 130), W("hell", a + 150, a + 180)], "ok"))
        self.assertEqual((len(hits), sum(1 for h in hits if h["refined"])), (130, 130))

    def test_timing_that_is_not_a_words_is_not_accepted_as_measured(self):
        """Review 2026-10-07: a window's first word starts on its first sample, and was once taken as
        a measurement that stretched a mute a second before its line."""
        hits = st.cross_reference([], [cue(1000, 1200, "hell")], LX, lexicon, "G")["read_only"]
        st.refine(hits, "/a.wav", "/tmp/x", LX, lambda *a, **k: ([W("hell", 900, 1207)], "ok"))
        self.assertEqual((hits[0]["refined"], hits[0]["reheard"]), (False, True))

    def test_a_line_that_comes_up_late_is_reached_back_from_where_nobody_is_heard(self):
        """Pulp Fiction 0:55:29: the word was said 0.9 s before its line, and 0.3 s of it stayed audible."""
        cue = {"start_cs": 1000, "end_cs": 1200, "text": "Damn you, Lance!"}

        def heard(*rows):
            return [{"text": t, "start_cs": float(a), "end_cs": float(b)} for t, a, b in rows]
        far = heard(("Before.", 300, 340), ("After.", 1900, 1950))
        self.assertEqual(st.reach(0, cue, {}, far), [1000 - st.FREE_EDGE_CS, 1250])
        # Up to who is heard there, and never less than the line's own edge.
        near = heard(("Before.", 850, 920), ("After.", 1280, 1350))
        self.assertEqual(st.reach(0, cue, {}, near), [920, 1250])
        close = heard(("Before.", 900, 980), ("After.", 1210, 1300))
        self.assertEqual(st.reach(0, cue, {}, close), [950, 1250])
        # A heard word of the line itself still says where the missing one cannot be.
        you = heard(("you,", 1040, 1060))
        self.assertEqual(st.reach(0, cue, {1: 0}, you), [1000 - st.FREE_EDGE_CS, 1060])
        # And it is nobody else, however early the transcript has it.
        early = heard(("Damn", 580, 760), ("you,", 930, 1075))
        self.assertEqual(st.reach(0, cue, {1: 1}, early), [1000 - st.FREE_EDGE_CS, 1075])

    def test_a_word_shorter_than_any_word_is_a_guess_from_the_prompt(self):
        """Told the line, whisper writes its word whether or not it hears it: 0.06 s long, half a second late,
        and the mute stood on the word behind it."""
        hits = st.cross_reference([], [cue(1000, 1200, "hell, man")], LX, lexicon, "G")["read_only"]
        st.refine(hits, "/a.wav", "/tmp/x", LX, lambda *a, **k: ([W("hell", 1100, 1106), W("man", 1106, 1150)], "ok"))
        self.assertEqual((hits[0]["refined"], hits[0]["reheard"]), (False, True))
        self.assertTrue(st.flagged_with_sources([], {"read_only": hits}, LX, "G")[0][1]["within"])

    def _short(self, line, answers, words=(), asked=None):
        """The one word of `line` that is only read, after short cuts that heard `answers`, a list a shape."""
        hits = st.cross_reference(list(words), [line], LX, lexicon, "G")["read_only"]

        def cuts(them):
            if asked is not None:
                asked.extend(them)
            return [list(a) for a in answers], "ok"
        st.refine(hits, "/a.wav", "/tmp/x", LX, lambda *a, **k: ([], "ok"), hear_cuts=cuts, words=list(words))
        return hits

    def test_two_short_cuts_that_agree_place_a_word(self):
        asked = []
        h = self._short(cue(1000, 1200, "Oh hell no"), [[W("hell", 1040, 1080, .5)], [W("hell", 1052, 1090, .9)], []],
                        asked=asked)[0]
        self.assertEqual((h["refined"], h["start_cs"], h["end_cs"], h["prob"]), (True, 1040.0, 1090.0, .9))
        self.assertEqual(asked, [[1000 - a, 1200 + b] for a, b in st.SHORT_CUTS])

    def test_one_alone_or_two_that_differ_do_not(self):
        line = cue(1000, 1200, "Oh hell no")
        for answers in ([[W("hell", 1040, 1080)], [], []], [[W("hell", 1040, 1080)], [W("hell", 1120, 1160)], []],
                        [[W("no", 1040, 1080)], [W("no", 1040, 1080)], []],
                        [[W("hell", 1040, 1046)], [W("hell", 1040, 1046)], []]):
            self.assertFalse(self._short(line, answers)[0]["refined"], answers)

    def test_one_on_no_time_at_all_still_says_where(self):
        """Pulp Fiction 1:56:08: 0.06 s long in one cut and 0.8 s in another, at the same mark."""
        h = self._short(cue(1000, 1200, "Oh hell no"), [[W("hell", 1064, 1070)], [dict(W("hell", 1062, 1142), mark_cs=1082)], []])[0]
        self.assertEqual((h["refined"], h["start_cs"], h["end_cs"]), (True, 1062.0, 1142.0))

    def test_nor_do_they_outside_where_the_word_can_be(self):
        line, far = cue(1000, 1200, "Oh hell no"), [W("hell", 1300, 1340)]
        self.assertFalse(self._short(line, [far, far, far])[0]["refined"])

    def test_a_place_that_is_taken_is_another_word(self):
        """"I'm fucked. I'm fucked.", heard once: the short cuts hear both."""
        line, words = cue(1000, 1300, "Oh hell. Oh hell."), [dict(W("hell", 1020, 1060), mark_cs=1060)]
        first, second = W("hell", 1024, 1062), W("hell", 1190, 1230)
        h = self._short(line, [[first, second], [first, second], [first]], words)
        self.assertEqual([(x["refined"], x["start_cs"]) for x in h], [(True, 1190.0)])
        h = self._short(line, [[first], [first], [first]], words)
        self.assertEqual([x["refined"] for x in h], [False])
        # The transcript may begin a word in the pause before it: it is still that word.

    def test_words_are_compared_by_whispers_mark_not_by_where_they_start(self):
        """Behind a pause a word's start takes in the pause, in a short cut too: 1.0 s before the word at
        Drive 0:50:03. Its mark stayed the same to 0.19 s in 98 of 100."""
        def said(s, mark):
            return dict(W("hell", s, mark + 10), mark_cs=mark)
        hit = {"base": "hell", "text": "hell", "start_cs": 1100.0, "within": [950, 1250],
               "cue": cue(1000, 1240, "Hell. Oh hell.")}
        at = st._agreed(hit, [[said(1000, 1150)], [said(1110, 1155)], []], LX, [])
        self.assertEqual(at[:2], (1000.0, 1165.0), "the same word, begun early by one of them")
        self.assertIsNone(st._agreed(hit, [[said(1000, 1150)]] * 3, LX, [said(1090, 1158)]), "heard before")
        self.assertIsNotNone(st._agreed(hit, [[said(1000, 1150)]] * 3, LX, [said(990, 1010)]), "another one")
        self.assertIsNone(st._agreed(hit, [[said(1200, 1260)]] * 3, LX, []), "behind the range")
        self.assertIsNone(st._agreed(hit, [[said(900, 940)]] * 3, LX, []), "before it")

    def test_a_misheard_neighbour_does_not_keep_a_word_out_of_its_own_line(self):
        """Pulp Fiction 1:55:42, 1:56:08: the range ended at the next word the transcript has, which was
        "God" heard as "I", and "man" at the wrong time. All of "damn" was audible."""
        words = [dict(W("I", 1010, 1030), mark_cs=1020)]
        there, line = dict(W("hell", 1025, 1050), mark_cs=1045), cue(1000, 1200, "Hell. I said no")
        h = self._short(line, [[there], [there], []], words)[0]
        self.assertLess(h["within"][1], 1045)
        self.assertEqual((h["refined"], h["start_cs"], h["end_cs"]), (True, 1025.0, 1050.0))
        inside = dict(W("hell", 980, 1002), mark_cs=998)
        h = self._short(line, [[inside, there], [inside, there], [there]], words)[0]
        self.assertEqual(h["start_cs"], 980.0, "a place between its neighbours goes first")

    def test_one_word_heard_as_two_is_that_word(self):
        god, damn = dict(W("God", 1010, 1024), mark_cs=1022), dict(W("damn", 1024, 1050), mark_cs=1048)
        h = [x for x in self._short(cue(1000, 1200, "Goddamn it."), [[god, damn], [god, damn], []])
             if x["text"].lower().startswith("goddamn")][0]
        self.assertEqual((h["refined"], h["start_cs"], h["end_cs"]), (True, 1010.0, 1050.0))
        # The transcript's own two are not a second one.
        hit = {"base": "goddamn", "text": "Goddamn", "start_cs": 1010.0, "within": [950, 1250], "cue": cue(1000, 1200, "x")}
        self.assertIsNone(st._agreed(hit, [[god, damn]] * 3, LX, [god, damn]))

    def test_a_word_already_placed_is_not_asked_about(self):
        hits = st.cross_reference([], [cue(1000, 1200, "Oh hell no")], LX, lexicon, "G")["read_only"]
        st.refine(hits, "/a.wav", "/tmp/x", LX, lambda *a, **k: ([W("hell", 1061, 1098, .8)], "ok"),
                  hear_cuts=lambda them: self.fail("asked"))
        self.assertEqual((hits[0]["refined"], hits[0]["start_cs"]), (True, 1061.0))

    def test_short_cuts_that_failed_leave_the_range(self):
        hits = st.cross_reference([], [cue(1000, 1200, "Oh hell no")], LX, lexicon, "G")["read_only"]
        st.refine(hits, "/a.wav", "/tmp/x", LX, lambda *a, **k: ([], "ok"), hear_cuts=lambda them: (None, "broken"))
        self.assertFalse(hits[0]["refined"])

    def test_a_listen_that_never_ran_is_not_reported_as_one(self):
        hits = st.cross_reference([], [cue(1000, 1200, "hell")], LX, lexicon, "G")["read_only"]
        st.refine(hits, "/a.wav", "/tmp/x", LX, lambda *a, **k: (None, "whisper missing"))
        self.assertEqual((hits[0]["refined"], hits[0]["reheard"]), (False, False))
        rows = st.flagged_with_sources([], {"read_only": hits}, LX, "G")
        self.assertEqual(rows[0][1]["prob"], 0.0, "no invented confidence")

    def test_regroup_keeps_a_measurement_over_a_new_estimate(self):
        old = [{"base": "hell", "cue": {"start_cs": 1000}, "refined": True, "start_cs": 1061, "end_cs": 1098,
                "how": "heard again with the subtitle line", "prob": 0.8}]
        new = [{"base": "hell", "cue": {"start_cs": 1000}, "start_cs": 1050, "end_cs": 1090, "how": "x"}]
        st.carry_refined(new, old)
        self.assertEqual((new[0]["start_cs"], new[0]["refined"]), (1061, True))


class FlaggedRowsTests(unittest.TestCase):
    def test_heard_words_say_whether_they_were_also_read_and_read_words_are_added(self):
        words = [W("hell", 1045, 1090), W("damn", 5000, 5040)]
        xref = {"corroborated": {"0": {"start_cs": 950, "end_cs": 1200, "text": "Get the hell out"}},
                "read_only": [{"text": "crap", "base": "crap", "category": "crude", "severity": 2,
                               "start_cs": 7000, "end_cs": 7040, "how": "position in the subtitle",
                               "cue": {"start_cs": 6900, "end_cs": 7200, "text": "Oh crap"}}]}
        rows = st.flagged_with_sources(words, xref, LX, "G")
        by_text = {r[1]["text"]: r for r in rows}
        self.assertEqual(by_text["hell"][1]["sources"], ["asr", "subtitle"])
        self.assertEqual(by_text["damn"][1]["sources"], ["asr"])
        self.assertEqual(by_text["crap"][0], None)
        self.assertEqual(by_text["crap"][1]["sources"], ["subtitle"])
        self.assertFalse(by_text["crap"][1]["subtitle"]["agreed"])


class ReadAnotherWayTests(unittest.TestCase):
    """What no subtitle of a level says is changed in its sound as well (lineword.unsaid, the one table for both). Until
    2026-12-30 "naked" was another word to read at G and still heard."""

    @staticmethod
    def unsaid(words):
        """A table of three: "naked" is out at PG and G, "in the buff" at G alone, "hell yard" at every level."""
        said = [str(w).strip(" .,?!").lower() for w in words]
        return [(i, i, 2) for i, w in enumerate(said) if w == "naked"] \
            + [(i, i + 2, 1) for i in range(len(said) - 2) if said[i:i + 3] == ["in", "the", "buff"]] \
            + [(i, i + 1, 3) for i in range(len(said) - 1) if said[i:i + 2] == ["hell", "yard"]]

    @staticmethod
    def line(text, at=1000.0):
        return [W(w, at + 30 * i, at + 30 * i + 25) for i, w in enumerate(text.split())]

    def rows(self, words, cues=(), tier="G"):
        x = st.cross_reference(words, list(cues), LX, lexicon, tier, self.unsaid)
        return [r for r in st.flagged_with_sources(words, x, LX, tier, self.unsaid) if r[1].get("unsaid")]

    def test_a_heard_one_gets_a_row_of_its_own(self):
        (r,) = self.rows(self.line("The girl was naked there."))
        self.assertEqual((r[0], r[1]["text"], r[2], r[3]), (3, "naked", "sexual", 2))
        self.assertEqual((r[1]["start_cs"], r[1]["end_cs"], r[1]["sources"]), (1090.0, 1115.0, ["asr"]))
        (r,) = self.rows(self.line("The girl was naked there."), [cue(990, 1200, "The girl was naked there.")])
        self.assertEqual(r[1]["sources"], ["asr", "subtitle"], "heard and read is one word")

    def test_by_the_level_like_any_word(self):
        for tier, n in (("G", 1), ("PG", 1), ("PG-13", 0), (lexicon.EVERY, 1)):
            self.assertEqual(len(self.rows(self.line("He was naked."), tier=tier)), n, tier)
        for tier, n in (("G", 1), ("PG", 0)):
            self.assertEqual(len(self.rows(self.line("She was in the buff."), tier=tier)), n, tier)

    def test_a_phrase_is_one_stretch(self):
        (r,) = self.rows(self.line("She was in the buff."))
        self.assertEqual((r[1]["text"], r[1]["start_cs"], r[1]["end_cs"]), ("in the buff.", 1060.0, 1145.0))

    def test_a_phrase_said_slowly_is_muted_whole(self):
        """One word is muted for 2.5 s at most, the end of it, and a phrase of four was cut like one."""
        words = [W(t, 1000 + 90 * i, 1080 + 90 * i) for i, t in enumerate("She was in the buff there".split())]
        slow = [dict(w, start_cs=1000 + 2 * (w["start_cs"] - 1000), end_cs=1000 + 2 * (w["end_cs"] - 1000)) for w in words]
        (r,) = self.rows(slow)
        lo, hi = asr.mute_span_cs(r[1])
        self.assertLessEqual(lo, slow[2]["start_cs"])
        self.assertGreaterEqual(hi, slow[4]["end_cs"])
        (r,) = self.rows([W("He", 100, 130), W("was", 130, 160), W("naked", 1000, 3000)])
        self.assertLess(asr.mute_span_cs(r[1])[1] - asr.mute_span_cs(r[1])[0], 300, "one word with a broken time is not")

    def test_small_words_nobody_heard_are_looked_for_like_any(self):
        x = st.cross_reference([], [cue(990, 1200, "Come on to me now.")], LX, lexicon, "G",
                               lambda some: [(i, i + 2, 2) for i in range(len(some) - 2) if some[i:i + 3] == ["on", "to", "me"]])
        self.assertEqual([(h["text"], h["within"][0] < h["within"][1]) for h in x["read_only"]], [("on to me", True)])

    def test_a_listed_word_that_goes_wherever_the_phrase_does_needs_no_second_row(self):
        words = self.line("She had sex with him.")
        rows = st.flagged_with_sources(words, None, LX, "G", lineword.unsaid)
        self.assertEqual([(r[0], r[1]["text"], bool(r[1].get("unsaid"))) for r in rows], [(2, "sex", False)])

    def test_a_phrase_that_goes_where_its_listed_word_stays_is_a_row(self):
        words = self.line("A hell yard here.")
        for tier, want in (("G", [("hell", False), ("hell yard", True)]), ("PG-13", [("hell yard", True)])):
            rows = st.flagged_with_sources(words, None, LX, tier, self.unsaid)
            self.assertEqual([(r[1]["text"], bool(r[1].get("unsaid"))) for r in rows], want, tier)

    def test_one_that_is_only_read_is_found_as_well(self):
        words = self.line("The girl was there.")
        (r,) = self.rows(words, [cue(990, 1200, "The girl was naked there.")])
        self.assertEqual((r[0], r[1]["text"], r[2], r[3], r[1]["unheard"]), (None, "naked", "sexual", 2, True))
        self.assertTrue(990 <= r[1]["start_cs"] < r[1]["end_cs"] <= 1250)
        self.assertEqual(self.rows([], [cue(990, 1200, "He was naked.", "s1"), cue(995, 1200, "He was naked.", "s2")])[0][1]["text"], "naked")
        self.assertEqual(len(self.rows([], [cue(990, 1200, "He was naked.", "s1"), cue(995, 1200, "He was naked.", "s2")])), 1)

    def real(self, words, cues=()):
        x = st.cross_reference(words, list(cues), LX, lexicon, "G", lineword.unsaid)
        return [r for r in st.flagged_with_sources(words, x, LX, "G", lineword.unsaid) if r[1].get("unsaid")]

    def test_a_piece_that_says_nothing_alone_goes_with_the_rest(self):
        """ "give" and "oral pleasure" were two mutes with "him" between them, and two voices."""
        (r,) = self.real(self.line("She may give him oral pleasure today."))
        self.assertEqual((r[0], r[1]["text"], r[3]), (2, "give him oral pleasure", 3))
        self.assertEqual([r[1]["text"] for r in self.real(self.line("Mabel was naked and quite naked."))], ["naked", "naked."])

    def test_a_phrase_heard_a_little_differently_is_heard(self):
        """The small words of a phrase are no words of their own: "a" for "the" was a mute over the whole line."""
        words = self.line("She may give them oral pleasure today.")
        (r,) = self.real(words, [cue(990, 1220, "She may give him oral pleasure today.")])
        self.assertEqual((r[0], r[1]["sources"]), (2, ["asr", "subtitle"]))

    def test_a_word_heard_in_a_line_that_goes_otherwise_is_heard(self):
        words = self.line("So he is naked") + self.line("They saw naked people", 1130.0)
        cues = [cue(990, 1110, "So he is naked."), cue(1125, 1290, "Nobody has ever met a naked one.")]
        self.assertEqual([r[0] for r in self.real(words, cues)], [3, 6])

    def test_of_a_phrase_half_heard_the_rest_is_looked_for(self):
        words = self.line("She may give him oral measure today.")
        had, r = self.real(words, [cue(990, 1220, "She may give him oral pleasure today.")])
        self.assertEqual((had[0], had[1]["text"], r[0], r[1]["text"]), (2, "give him oral", None, "pleasure"))
        self.assertTrue(1110 <= r[1]["within"][0] <= r[1]["start_cs"] < r[1]["end_cs"] <= r[1]["within"][1] <= 1220, r[1])

    def test_what_the_transcript_has_in_another_shape_keeps_its_measured_place(self):
        """The transcript's sentence ends inside the phrase, so the table has only half of it, or nothing."""
        got = lambda heard, read: [(r[0], r[1]["text"], r[1]["start_cs"], r[1]["end_cs"], bool(r[1].get("within")))
                                   for r in self.real(self.line(heard), [cue(990, 1220, read)])]
        self.assertEqual(got("She may give him oral. Pleasure today.", "She may give him oral pleasure today."),
                         [(2, "give him oral.", 1060.0, 1145.0, False), (None, "pleasure", 1150.0, 1175.0, False)])
        self.assertEqual(got("You turn. Me on, Mabel.", "You turn me on, Mabel."), [(None, "turn me on", 1030.0, 1115.0, False)])

    def test_heard_again_it_takes_the_measured_time(self):
        hits = st.cross_reference([], [cue(1000, 1200, "He was naked.")], LX, lexicon, "G", self.unsaid)["read_only"]
        st.refine(hits, "x.wav", "/tmp/x", LX, lambda *a, **kw: ([W("He", 1000, 1020), W("naked.", 1130, 1170)], ""))
        self.assertEqual((hits[0]["refined"], hits[0]["start_cs"], hits[0]["end_cs"]), (True, 1130.0, 1170.0))

    def test_a_line_ends_where_the_talk_does(self):
        """The table reads a line, and a transcript has none: a sentence, or what is said without a pause."""
        asked = []
        words = self.line("Oh no. He was here") + self.line("She was with him", 2000.0)
        st.flagged_with_sources(words, None, LX, "G", lambda some: asked.append(" ".join(some)) or [])
        self.assertEqual(asked, ["Oh no.", "He was here", "She was with him"])

    def test_nobody_who_does_not_ask_gets_one(self):
        """vidalign looks for one tag's word with a list of its own."""
        words = self.line("The girl was naked there.")
        self.assertEqual(st.flagged_with_sources(words, st.cross_reference(words, [], LX, lexicon, "G"), LX, "G"), [])

    def test_with_the_real_table(self):
        words = self.line("But the exact sperm at the exact moment got you this.")
        (r,) = [r for r in st.flagged_with_sources(words, None, LX, "PG", lineword.unsaid)]
        self.assertEqual((r[1]["text"], r[2], r[3]), ("sperm", "sexual", 2))
        self.assertEqual(st.flagged_with_sources(words, None, LX, "PG-13", lineword.unsaid), [])


class WrittenApartTests(unittest.TestCase):
    """whisper writes "God damn it" where the subtitles say "Goddamn it". Five of Pulp Fiction's 25
    words "never heard" had been heard, and muted, as two (2026-12-28)."""

    def test_one_read_word_heard_as_two_is_heard(self):
        words = [W("God", 1010, 1030), W("damn", 1030, 1060), W("it,", 1062, 1080)]
        x = st.cross_reference(words, [cue(1000, 1200, "Goddamn it, hold his arm.")], LX, lexicon, "G")
        self.assertEqual((sorted(x["corroborated"]), x["read_only"]), ([0, 1], []))

    def test_two_read_words_heard_as_one_are_heard(self):
        words = [W("Goddamn", 1010, 1060), W("it,", 1062, 1080)]
        x = st.cross_reference(words, [cue(1000, 1200, "God damn it, hold his arm.")], LX, lexicon, "G")
        self.assertEqual((sorted(x["corroborated"]), x["read_only"]), ([0], []))

    def test_said_twice_and_heard_once_still_leaves_one_unheard(self):
        words = [W("God", 1010, 1030), W("damn", 1030, 1060), W("it,", 1062, 1080)]
        x = st.cross_reference(words, [cue(1000, 1400, "Goddamn it, goddamn it!")], LX, lexicon, "G")
        self.assertEqual([h["base"] for h in x["read_only"]], ["goddamn"])

    def test_a_half_the_level_keeps_does_not_answer_for_the_whole(self):
        """Heard as "ass hole", and "hole" is on no list: its place is known, so the whole word is
        muted there, and not the line."""
        words = [W("you", 1000, 1008), W("ass", 1010, 1040), W("hole", 1041, 1090)]
        x = st.cross_reference(words, [cue(1000, 1300, "You asshole, come here")], LX, lexicon, "G")
        rows = [r for r in st.flagged_with_sources(words, x, LX, "G") if r[0] is None]
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0][1]["start_cs"], rows[0][1]["end_cs"]), (1010.0, 1090.0))
        self.assertNotIn("within", rows[0][1])


class NobodyKnowsWhereTests(unittest.TestCase):
    """A listed word that is read in the line and not heard, not even on a second listen, was muted
    for about half a second at a guess. 44 of Pulp Fiction's were (2026-12-28). A wrong guess leaves
    the word in the film, so the mute covers wherever it can be."""

    def mute(self, words, line, refine=None):
        x = st.cross_reference(words, [line], LX, lexicon, "G")
        if refine:
            st.refine(x["read_only"], "/a.wav", "/tmp/x", LX, refine)
        rows = [r for r in st.flagged_with_sources(words, x, LX, "G") if r[1].get("unheard")]
        self.assertEqual(len(rows), 1)
        return asr.mute_span_cs(rows[0][1])

    def test_with_nothing_heard_in_the_line_the_whole_line_is_muted(self):
        lo, hi = self.mute([], cue(1000, 1310, "What the hell are you doing? Move!"))
        self.assertLessEqual(lo, 950)
        self.assertGreaterEqual(hi, 1360)
        self.assertLess(hi - lo, 310 + st.FREE_EDGE_CS + 70, "the line and how late it can be, not the scene")

    def test_a_long_line_is_not_cut_to_a_words_length(self):
        lo, hi = self.mute([], cue(1000, 1460, "Hey, you, throw those bags! Hell yes! Move! Move!"))
        self.assertTrue(lo <= 950 and hi >= 1510, (lo, hi))

    def test_heard_neighbours_say_where_it_can_be(self):
        words = [dict(W("get", 1000, 1075), mark_cs=1015), dict(W("the", 1015, 1085), mark_cs=1025),
                 dict(W("out", 1040, 1220), mark_cs=1160), dict(W("now", 1160, 1230), mark_cs=1190)]
        lo, hi = self.mute(words, cue(990, 1300, "Get the hell out now"))
        self.assertTrue(1000 <= lo <= 1025, "from the end of 'the': %s" % lo)
        self.assertTrue(1130 <= hi <= 1175, "to the beginning of 'out': %s" % hi)

    def test_neighbours_without_a_mark_give_all_they_may_cover(self):
        words = [W("the", 1015, 1085), W("out", 1090, 1220)]
        lo, hi = self.mute(words, cue(990, 1300, "Get the hell out now"))
        self.assertTrue(lo <= 1015 and hi >= 1200, (lo, hi))

    def test_a_gap_too_small_for_a_word_is_not_believed(self):
        """The recogniser wrote the words either side of it back to back: where it is, nobody knows."""
        words = [dict(W("the", 1015, 1030), mark_cs=1030), dict(W("out", 1030, 1050), mark_cs=1050)]
        lo, hi = self.mute(words, cue(990, 1300, "Get the hell out now"))
        self.assertTrue(lo <= 940 and hi >= 1350, (lo, hi))

    def test_found_on_the_second_listen_it_is_a_words_mute(self):
        lo, hi = self.mute([], cue(1000, 1310, "What the hell are you doing?"),
                           refine=lambda *a, **k: ([W("the", 1040, 1060), W("hell", 1061, 1098, 0.8)], "ok"))
        self.assertEqual((lo, hi), asr.mute_span_cs(W("hell", 1061, 1098)))

    def test_the_moment_covers_it_too(self):
        x = st.cross_reference([], [cue(2400, 2860, "Hey, you, throw those bags! Hell yes! Move!")], LX, lexicon, "G")
        ms = moments.language_moments(st.flagged_with_sources([], x, LX, "G"), "24/1", [])
        self.assertEqual(len(ms), 1)
        self.assertTrue(ms[0]["start_frame"] <= 564 and ms[0]["end_frame"] >= 698, ms[0])


class KeepAndStandInTests(unittest.TestCase):
    def test_a_cue_rescues_one_loop_copy_only(self):
        """Review 2026-10-07: every copy in a cue's loose window passed, and merged into one long mute."""
        keep = st.make_keep([cue(990, 1300, "No, no, no!")], lexicon)
        seg = lambda a: {"text": "No, no, no", "offsets": {"from": a * 10, "to": (a + 100) * 10}}
        self.assertEqual([keep(seg(1000)), keep(seg(1100)), keep(seg(1200))], [True, False, False])

    def test_the_subtitles_stand_in_as_the_transcript_when_whisper_failed(self):
        cues = [cue(1000, 1200, "Get in the car", "s6_full"), cue(1000, 1200, "[ENGINE] Get in the car", "s7_sdh", "sdh")]
        words = st.cue_words(cues)
        self.assertEqual([w["text"] for w in words], ["Get", "in", "the", "car"])
        self.assertTrue(all(w["from_subtitles"] for w in words))


class ReadAllTests(unittest.TestCase):
    """The stage reader with ffmpeg and the OCR worker faked."""

    def setUp(self):
        self.d = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    class _R(object):
        def __init__(self, rc=0, err=""):
            self.returncode, self.stderr, self.aborted = rc, err, False

    def test_only_the_tracks_it_is_given(self):
        """texttracks.py: the track of foreign lines, which a scan passes over."""
        streams = [{"index": i, "codec_type": "subtitle", "codec_name": "subrip",
                    "tags": {"language": "eng"}, "disposition": d} for i, d in ((3, {"forced": 1}), (4, {}))]
        asked = []

        def run(argv, abort):
            asked.append([a for a in argv if a.startswith("0:")])
            with open(argv[-1], "w") as f:
                f.write("1\n00:00:10,000 --> 00:00:12,000\nWhere is it?\n")
            return self._R()
        cues, rep = st.read_all("/film.mkv", streams, self.d, "ffmpeg", ocr=None, run=run,
                                tracks=[{"index": 3, "codec": "subrip", "kind": "text", "role": "forced"}])
        self.assertEqual((asked, [c["track"] for c in cues]), ([["0:3"]], ["s3_forced"]))

    def test_the_last_picture_of_a_track_needs_no_end(self):
        """A Blu-ray's last line ends with the picture after it, and there may be none. In a film whose
        picture begins late that stopped the whole scan with a TypeError."""
        import test_pgs
        streams = [{"index": 6, "codec_type": "subtitle", "codec_name": "hdmv_pgs_subtitle",
                    "tags": {"language": "eng"}, "disposition": {}}]

        def run(argv, abort):
            with open(argv[-1], "wb") as f:
                f.write(test_pgs.CueTests()._one_cue([test_pgs.ods(1, 4, 2, test_pgs.RLE)]))
            return self._R()

        def ocr(manifests, out, custom, cb, abort):
            with open(out, "w") as f:
                json.dump({"results": [{"track": "s6_full", "cue": 0, "start_cs": 1000, "end_cs": None,
                                        "text": "Go to hell", "confidence": 1.0}]}, f)
            return True, out
        for late in (0, 0.5):
            (c,), _rep = st.read_all("/film.mkv", streams, self.d, "ffmpeg", ocr=ocr, run=run, picture_start=late)
            self.assertEqual((c["start_cs"], c["end_cs"]), (1000 - 100 * late, 1300 - 100 * late))

    def test_a_subtitle_file_in_utf_16_is_read(self):
        """Windows writes such files. Read as UTF-8 one had no line at all, and nothing said so."""
        side = os.path.join(self.d, "subs", "sidecar")
        os.makedirs(side)
        for how in ("utf-16", "utf-8-sig", "utf-8", "cp1252"):
            with open(os.path.join(side, "Film.en.srt"), "wb") as f:
                f.write(u"1\n00:00:20,000 --> 00:00:21,000\nDamn caf\u00e9\n".encode(how))
            cues, _rep = st.read_all("/film.mkv", [], self.d, "ffmpeg", ocr=None)
            self.assertEqual([c["text"] for c in cues], [u"Damn caf\u00e9"], how)

    def test_text_tracks_sidecars_and_a_failing_track(self):
        streams = [{"index": 3, "codec_type": "subtitle", "codec_name": "subrip",
                    "tags": {"language": "eng", "title": "English"}, "disposition": {}},
                   {"index": 4, "codec_type": "subtitle", "codec_name": "ass",
                    "tags": {"language": "eng", "title": "SDH"}, "disposition": {}}]

        def run(argv, abort):
            out = argv[-1]
            if "0:4" in argv:
                return self._R(1, "boom")
            with open(out, "w") as f:
                f.write("1\n00:00:10,000 --> 00:00:12,000\nGo to hell\n")
            return self._R()
        side = os.path.join(self.d, "subs", "sidecar")
        os.makedirs(side)
        with open(os.path.join(side, "Film.en.sdh.srt"), "w") as f:
            f.write("1\n00:00:20,000 --> 00:00:21,000\n[GROANS] Damn it\n")
        cues, rep = st.read_all("/film.mkv", streams, self.d, "ffmpeg", ocr=None, run=run)
        self.assertEqual([c["text"] for c in cues], ["Go to hell", "[GROANS] Damn it"])
        self.assertEqual(cues[1]["role"], "sdh")
        self.assertIn("extraction failed", rep["tracks"][1]["skipped"])
        self.assertEqual(rep["sidecars"], 1)

    @staticmethod
    def _outputs(argv):
        """[(the track, its file)] an ffmpeg command writes."""
        at = [i for i, x in enumerate(argv) if x == "-map"] + [len(argv)]
        return [(argv[i + 1], argv[j - 1]) for i, j in zip(at, at[1:])]

    ENGLISH = ["You know what that is?", "I don't have the money with me.", "Go to hell."]
    ITALIAN = ["Sai che cosa sono?", "Non ho i soldi con me.", "Va' all'inferno, in the end."]

    def _unnamed(self, said, sample=None):
        """What read_all makes of tracks with no language, and the ffmpeg commands it took."""
        asked = []

        def run(argv, abort):
            asked.append(argv)
            for track, out in self._outputs(argv):
                lines = (said if sample is None or "-ss" not in argv else sample)[track]
                with open(out, "w") as f:
                    for k, line in enumerate(lines):
                        f.write("%d\n00:00:%02d,000 --> 00:00:%02d,000\n%s\n\n" % (k + 1, 10 * k, 10 * k + 2, line))
            return self._R()
        streams = [{"index": int(k[2:]), "codec_type": "subtitle", "codec_name": "subrip", "tags": {}}
                   for k in sorted(said)]
        cues, rep = st.read_all("/film.mkv", streams, self.d, "ffmpeg", ocr=None, run=run)
        self.assertEqual(rep["cues"], len(cues))
        return cues, rep, [[t for t, _o in self._outputs(argv)] for argv in asked]

    def test_a_track_nobody_named_a_language_for_counts_only_in_english(self):
        cues, rep, _asked = self._unnamed({"0:4": self.ITALIAN})
        self.assertEqual((cues, rep["tracks"][0]["skipped"]), ([], "not in English"))
        cues, rep, asked = self._unnamed({"0:3": self.ENGLISH})
        self.assertEqual(([c["text"] for c in cues], rep["tracks"][0].get("skipped")), (self.ENGLISH, None))
        self.assertEqual(asked, [["0:3"]])

    def test_of_many_unnamed_tracks_only_the_english_are_read_whole(self):
        """A Star Is Born has 25 of them, in a file of 30 GB: a stretch of all, in one pass, tells."""
        cues, rep, asked = self._unnamed({"0:3": self.ENGLISH, "0:4": self.ITALIAN, "0:5": self.ITALIAN})
        self.assertEqual([c["text"] for c in cues], self.ENGLISH)
        self.assertEqual([t.get("skipped") for t in rep["tracks"]], [None] + ["not in English"] * 2)
        self.assertEqual(asked, [["0:3", "0:4", "0:5"], ["0:3"]])

    def test_a_stretch_that_says_nothing_is_no_answer(self):
        cues, _rep, asked = self._unnamed({"0:3": self.ENGLISH, "0:4": self.ITALIAN}, {"0:3": [], "0:4": []})
        self.assertEqual([c["text"] for c in cues], self.ENGLISH)
        self.assertEqual(asked, [["0:3", "0:4"], ["0:3"], ["0:4"]])

    def test_of_many_unnamed_picture_tracks_a_few_lines_each_are_looked_at(self):
        import test_vobsub as tv
        streams = [{"index": i, "codec_type": "subtitle", "codec_name": "dvd_subtitle", "tags": {}}
                   for i in (2, 3, 4)]
        looked = []

        def run(argv, abort):
            r = self._R()
            if "-show_data" in argv:
                r.stdout = json.dumps(tv.doc(*[(10.0 * k, tv.spu(tv.TOP, tv.BOTTOM)) for k in range(1, 100)]))
            for _t, out in self._outputs(argv):
                open(out, "wb").close()
            return r

        def ocr(manifests, out, custom, cb, abort):
            res = []
            for p in manifests:
                with open(p) as f:
                    m = json.load(f)
                looked.append((m["track"], len(m["cues"])))
                text = self.ENGLISH[0] if m["track"].startswith("s3") else self.ITALIAN[0]
                res += [dict(c, track=m["track"], text=text, confidence=1.0) for c in m["cues"]]
            with open(out, "w") as f:
                json.dump({"results": res}, f)
            return True, out
        cues, rep = st.read_all("/film.mkv", streams, self.d, "ffmpeg", ocr=ocr, run=run)
        self.assertEqual(looked, [("s2_full", 30), ("s3_full", 30), ("s4_full", 30), ("s3_full", 99)])
        self.assertEqual((len(cues), {c["track"] for c in cues}), (99, {"s3_full"}))
        self.assertEqual([t.get("skipped") for t in rep["tracks"]], ["not in English", None, "not in English"])

    def test_dvd_subtitles_go_through_the_reader(self):
        import test_vobsub as tv
        streams = [{"index": 2, "codec_type": "subtitle", "codec_name": "dvd_subtitle",
                    "tags": {"language": "eng"}, "disposition": {}}]

        def run(argv, abort):
            r = self._R()
            if "-show_data" in argv:
                self.assertTrue(argv[-1].endswith("s2_full.mks"))
                r.stdout = json.dumps(tv.doc((10.0, tv.spu(tv.TOP, tv.BOTTOM))))
            else:
                open(argv[-1], "wb").close()
            return r

        def ocr(manifests, out, custom, cb, abort):
            with open(manifests[0]) as f:
                (c,) = json.load(f)["cues"]
            self.assertTrue(os.path.exists(c["images"][0]["png"]))
            with open(out, "w") as f:
                json.dump({"results": [dict(c, track="s2_full", text="Go to hell", confidence=1.0)]}, f)
            return True, out
        cues, rep = st.read_all("/film.mkv", streams, self.d, "ffmpeg", ocr=ocr, run=run)
        self.assertEqual([(c["text"], c["start_cs"], c["track"]) for c in cues], [("Go to hell", 1000, "s2_full")])
        self.assertEqual(rep["tracks"][0]["images"], 1)

    def test_a_dvd_track_that_cannot_be_read_is_skipped_not_fatal(self):
        streams = [{"index": 2, "codec_type": "subtitle", "codec_name": "dvd_subtitle",
                    "tags": {"language": "eng"}, "disposition": {}}]
        for printed in ("", "{}", "not json"):
            def run(argv, abort):
                r = self._R()
                r.stdout = printed
                if "-show_data" not in argv:
                    open(argv[-1], "wb").close()
                return r
            cues, rep = st.read_all("/film.mkv", streams, self.d, "ffmpeg", ocr=None, run=run)
            self.assertEqual(cues, [])
            self.assertIn("unreadable", rep["tracks"][0]["skipped"])

    def test_a_malformed_image_track_is_skipped_not_fatal(self):
        """Review 2026-10-07: a truncated PGS raised IndexError straight out of the scan."""
        streams = [{"index": 6, "codec_type": "subtitle", "codec_name": "hdmv_pgs_subtitle",
                    "tags": {"language": "eng"}, "disposition": {}}]

        def run(argv, abort):
            with open(argv[-1], "wb") as f:
                f.write(b"PG" + b"\x00" * 8 + bytes([0x15]) + b"\x00\x02" + b"\x00\x01")
            return self._R()
        cues, rep = st.read_all("/film.mkv", streams, self.d, "ffmpeg", ocr=None, run=run)
        self.assertEqual(cues, [])
        self.assertIn("unreadable", rep["tracks"][0]["skipped"])

    def test_pgs_tracks_go_through_ocr(self):
        import test_pgs
        streams = [{"index": 6, "codec_type": "subtitle", "codec_name": "hdmv_pgs_subtitle",
                    "tags": {"language": "eng", "title": "English"}, "disposition": {}}]

        def run(argv, abort):
            with open(argv[-1], "wb") as f:
                f.write(test_pgs.CueTests()._one_cue([test_pgs.ods(1, 4, 2, test_pgs.RLE)]))
            return self._R()
        seen = {}

        def ocr(manifests, out, custom, cb, abort):
            seen["manifests"] = manifests
            with open(out, "w") as f:
                json.dump({"results": [{"track": "s6_full", "cue": 0, "start_cs": 1000,
                                        "end_cs": 1250, "text": "Go to hell", "confidence": 1.0}]}, f)
            return True, out
        cues, rep = st.read_all("/film.mkv", streams, self.d, "ffmpeg", ocr=ocr, run=run)
        self.assertEqual(len(seen["manifests"]), 1)
        self.assertEqual(cues, [{"track": "s6_full", "role": "full", "start_cs": 1000, "end_cs": 1250,
                                 "text": "Go to hell", "confidence": 1.0}])
        self.assertEqual(rep["tracks"][0]["images"], 1)


class ReaderTests(unittest.TestCase):
    """Live-caught 2026-12-27 on the Ally: the picture-subtitle reader was Apple's only, it
    failed there, and "0 subtitle line(s)" was saved as the film's subtitles and reused."""

    STREAMS = [{"index": 6, "codec_type": "subtitle", "codec_name": "hdmv_pgs_subtitle",
                "tags": {"language": "eng"}},
               {"index": 7, "codec_type": "subtitle", "codec_name": "hdmv_pgs_subtitle",
                "tags": {"language": "eng", "title": "SDH"}}]

    def test_a_film_whose_dvd_subtitles_could_not_be_read_is_read_again(self):
        """Its scan recorded no lines and a finished step, under the same track."""
        dvd = [{"index": 2, "codec_type": "subtitle", "codec_name": "dvd_subtitle", "tags": {"language": "eng"}}]
        self.assertEqual(st.stage_params(dvd), {"tracks": [[2, "dvd_subtitle", "full"]], "pictures": "vobsub"})

    def test_a_mac_reads_with_vision_and_everything_else_with_tesseract(self):
        self.assertEqual(st.reader_name("darwin"), "vision")
        self.assertEqual(st.reader_name("linux"), "tesseract")

    def test_the_engine_and_the_worker_name_the_same_reader(self):
        """The worker decides for itself (run_ocr.pick); the engine names it in the step's
        parameters. Loaded by path: it imports nothing outside the standard library at the top."""
        import importlib.util
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "worker", "lib", "run_ocr.py")
        spec = importlib.util.spec_from_file_location("run_ocr_for_test", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        for platform in ("darwin", "linux"):
            self.assertEqual(st.reader_name(platform), mod.pick(platform))
        self.assertEqual((st.VISION_READER, st.TESSERACT_READER), (mod.VISION, mod.TESSERACT))

    def test_visions_scans_keep_the_parameters_they_were_made_with(self):
        tracks = [[t["index"], t["codec"], t["role"]] for t in st.pick_tracks(self.STREAMS)]
        self.assertTrue(tracks)
        self.assertEqual(st.stage_params(self.STREAMS, "vision"), {"tracks": tracks})
        self.assertEqual(st.stage_params(self.STREAMS), {"tracks": tracks})

    def test_another_reader_is_named_so_a_scan_from_before_it_is_not_reused(self):
        before = st.stage_params(self.STREAMS, "vision")
        now = st.stage_params(self.STREAMS, "tesseract")
        self.assertEqual(now["reader"], "tesseract")
        self.assertEqual(now["tracks"], before["tracks"])
        self.assertNotEqual(now, before)

    def test_a_reader_that_failed_has_not_read_the_subtitles(self):
        self.assertFalse(st.was_read({"tracks": [{}], "cues": 0, "ocr_error": "OCR worker exited 1"}))
        self.assertTrue(st.was_read({"tracks": [{}], "cues": 692, "ocr_seconds": None}))
        self.assertTrue(st.was_read({"tracks": [], "cues": 0}))        # a film with none
        self.assertTrue(st.was_read({"tracks": [{"skipped": "codec dvd_subtitle cannot be read"}]}))
        self.assertTrue(st.was_read(None))

    def test_a_track_that_could_not_be_copied_out_is_tried_again_at_the_next_start(self):
        """A full disk, or a film that went away while it was read: the step was finished without the
        film's subtitles, for every later Start too."""
        self.assertFalse(st.was_read({"tracks": [{"cues": 9}, {"skipped": "extraction failed: No space left"}]}))

    def test_the_steps_line_says_a_failed_read_is_not_an_empty_film(self):
        self.assertEqual(st.summary({"cues": 692}, 692), "692 subtitle line(s)")
        self.assertEqual(st.summary({}, 0), "0 subtitle line(s)")
        line = st.summary({"ocr_error": "OCR worker exited 1"}, 0)
        self.assertIn("could not be read", line)
        self.assertIn("OCR worker exited 1", line)
        self.assertNotIn("0 subtitle line", line)

    def test_read_all_reports_a_reader_that_failed(self):
        tmp = tempfile.mkdtemp()

        class R(object):
            returncode, stderr, aborted = 0, "", False

        def run(argv, abort):
            open(argv[-1], "wb").close()
            return R()

        def ocr(manifests, out, custom, cb, abort):
            return False, "no subtitle reader (tesseract): Tesseract's library is not on this machine"
        cues, report = st.read_all("film.mkv", self.STREAMS, tmp, "ffmpeg", ocr, run=run)
        self.assertEqual(cues, [])
        self.assertFalse(st.was_read(report))
        self.assertIn("not on this machine", st.summary(report, len(cues)))


if __name__ == "__main__":
    unittest.main()
