"""The edition's subtitles and chapters (texttracks.py). Every line here is ours."""
import os
import subprocess
import tempfile
import unittest

import lexicon
import render
import texttracks as tt
import versions

RATE = "24/1"
LX = lexicon.load(None)[0]


def stream(i, title="", lang="eng", codec="subrip", **marks):
    return {"index": i, "codec_type": "subtitle", "codec_name": codec, "disposition": marks,
            "tags": dict({"language": lang}, **({"title": title} if title else {}))}


def cue(a, b, text, track="s3_full", role="full"):
    return {"start_cs": a * 100, "end_cs": b * 100, "text": text, "track": track, "role": role}


def card(a, b, text, decision="mute", **more):
    return dict({"category": "language", "label": "profanity", "text": text, "decision": decision,
                 "start_frame": int(a * 24), "end_frame": int(b * 24)}, **more)


class WhichTracks(unittest.TestCase):
    def test_the_track_marked_for_foreign_lines_is_the_foreign_one(self):
        for marked in (stream(2, forced=1), stream(2, "English (Forced only)"), stream(2, "English foreign parts"),
                       stream(2, "Non-English")):
            self.assertEqual([t["index"] for t in tt.marked([marked, stream(3), stream(4, "SDH")])], [2])
        self.assertEqual(tt.marked([stream(3), stream(4, "SDH"), stream(5, "Forced", lang="ita", forced=1),
                                    stream(6, "Forced commentary", forced=1)]), [])

    def test_words_before_pictures(self):
        got = tt.marked([stream(2, forced=1, codec="hdmv_pgs_subtitle"), stream(5, "Forced")])
        self.assertEqual([t["index"] for t in got], [5, 2])

    def test_a_marked_track_with_everything_in_it_is_a_full_one(self):
        self.assertTrue(tt.sparse(130, 1.0))
        self.assertFalse(tt.sparse(512, 1.0))
        self.assertFalse(tt.sparse(900, 1.5))

    def test_the_plain_full_track_with_the_most_lines(self):
        cues = [cue(i, i + 1, "Good morning to you", "s4_sdh", "sdh") for i in range(9)] \
            + [cue(i, i + 1, "Good morning to you", "s3_full") for i in range(5)] \
            + [cue(i, i + 1, "Good morning to you", "s7_full") for i in range(2)]
        self.assertEqual(tt.pick_full(cues, set()), "s3_full")
        self.assertEqual(tt.pick_full([c for c in cues if c["role"] == "sdh"], set()), "s4_sdh")
        self.assertEqual(tt.pick_full(cues, {"s3_full"}), "s7_full")
        self.assertIsNone(tt.pick_full([], set()))


class Wording(unittest.TestCase):
    def rows(self, cues, moments=(), tier="PG", black=(), plan=None, total=24 * 600):
        return tt.rows(cues, list(moments), RATE, LX, tier, plan or {}, black, total)

    def said(self, *a, **k):
        return [r["text"].replace("\n", " ") for r in self.rows(*a, **k)]

    def test_a_plain_line_stays_as_it_is_on_its_own_frames(self):
        got = self.rows([cue(10, 12, "We leave at dawn.")])
        self.assertEqual([(r["start_frame"], r["end_frame"], r["text"]) for r in got], [(240, 288, "We leave at dawn.")])

    def test_a_muted_word_is_the_clean_one_and_the_sentence_stays_whole(self):
        got = self.said([cue(10, 12, "Where is my fucking car?")], [card(10.5, 11, "fucking")])
        self.assertEqual(len(got), 1)
        self.assertNotIn("fuck", got[0].lower())
        self.assertTrue(got[0].startswith("Where is my ") and got[0].endswith(" car?"), got)

    def test_it_is_the_word_the_voice_says_there(self):
        import muteword
        cues, moments = [cue(10, 12, "Where is my fucking car?")], [card(10.5, 11, "fucking")]
        spoken_there = muteword.cover(moments, cues, [], RATE, LX, "PG")[0][0]["lines"][0]["text"]
        self.assertEqual(self.said(cues, moments), [spoken_there])

    def test_a_foreign_line_nobody_scanned_goes_by_the_level(self):
        line = [cue(10, 12, "What the hell is this shit?")]
        self.assertIn("hell", self.said(line)[0])
        self.assertNotIn("shit", self.said(line)[0])
        self.assertIn("shit", self.said(line, tier="PG-13")[0])
        self.assertNotIn("hell", self.said(line, tier="G")[0])

    def test_only_a_card_ruled_to_stay_lets_a_listed_word_be_read(self):
        line = [cue(10, 12, "Where is my fucking car?")]
        for decision in ("mute", "bleep", "pending", None, "something new"):
            self.assertNotIn("fuck", self.said(line, [card(10.5, 11, "fucking", decision)])[0].lower(), decision)
        kept = [card(10.5, 11, "fucking", "doesnt_count")]
        self.assertEqual(self.said(line, kept), ["Where is my fucking car?"])
        rows = [{"start_frame": 240, "end_frame": 288, "text": "Where is my fucking car?"}]
        self.assertEqual(tt.faults(rows, kept, RATE, LX, "PG", {}, []), [])
        self.assertEqual(len(tt.faults(rows, [card(10.5, 11, "fucking", None)], RATE, LX, "PG", {}, [])), 1)

    def test_a_word_kept_once_and_muted_once_in_one_line_is_not_read(self):
        got = self.said([cue(10, 14, "Fuck this, and fuck that.")], [card(10, 10.5, "Fuck", "doesnt_count"), card(12.5, 13, "fuck")])
        self.assertNotIn("fuck", " ".join(got).lower())

    def test_and_a_prayer_stays_a_prayer(self):
        self.assertEqual(self.said([cue(10, 12, "God bless you, my son.")], tier="G"), ["God bless you, my son."])

    def test_an_answer_of_one_word_stays(self):
        """"Yeah." is a noise where a black screen's caption has to guess; 14 of Drive's 692 lines were gone."""
        self.assertEqual(self.said([cue(10, 11, "Yeah."), cue(12, 13, "Wow!"), cue(14, 15, "...")]), ["Yeah.", "Wow!"])
        self.assertEqual(self.rows([cue(10, 12, "- You got five minutes?\n- Yeah.")])[0]["text"],
                         "- You got five minutes?\n- Yeah.")
        self.assertEqual(self.said([cue(10, 12, "[sighs] Yes.")]), ["Yes."])

    def test_but_no_noise_is_read_over_a_scene_whose_sound_is_gone(self):
        noise, sound = [cue(10, 12, "Oh! Oh, yes!")], card(9, 16, "", vidangel={"sound_only": True, "tags": [1]})
        self.assertEqual(self.said(noise, [sound]), [])
        self.assertEqual(self.said(noise, [dict(sound, decision="doesnt_count")]), ["Oh! Oh, yes!"])
        self.assertEqual(self.said(noise, black=[(264, 480)]), [], "it runs into the black screen")
        self.assertEqual(self.said(noise, [card(11.8, 16, "", vidangel={"slot": True, "tags": [1]})]), [])

    def test_a_line_in_other_words_breaks_where_the_film_breaks_it(self):
        for was, now in (("Take a fucking hike.\nI want to talk to my partner.", ("hike.", "I want to talk to my partner.")),
                         ("Fuck you eating all that food\nin my restaurant?", ("food", "in my restaurant?")),
                         ("Even though\nhe overcharged the shit out of me.", ("Even though", "out of me."))):
            first, second = self.rows([cue(10, 13, was)], tier="G")[0]["text"].split("\n")
            self.assertTrue(first.endswith(now[0]) and second.endswith(now[1]), (first, second))
        long = self.rows([cue(10, 13, "I told you a hundred times to fucking leave it\nalone.")], tier="G")[0]["text"]
        self.assertTrue(all(len(x) <= 48 for x in long.split("\n")), long)

    def test_the_break_goes_with_the_words_beside_it(self):
        for was, text, want in ((["a b", "c d"], "a b c d", "a b\nc d"), (["a x", "y d"], "a B C d", "a B\nC d"),
                                (["a b", "x d"], "a b d", "a b\nd"), (["a x", "c d"], "a one two c d", "a one two\nc d"),
                                (["x", "c d"], "c d", "c d"), (["a", "b"], "a " + "b" * 60, "a " + "b" * 60)):
            self.assertEqual(tt._broken_as(was, text), want)

    def test_what_is_sung_stays(self):
        self.assertEqual(self.said([cue(10, 12, "\u266a Over the hills we go \u266a")]), ["Over the hills we go"])

    def test_a_sound_described_is_no_line(self):
        self.assertEqual(self.said([cue(10, 12, "[door slams]"), cue(13, 14, "(in French)\nCome with me.")]),
                         ["Come with me."])

    def test_no_line_is_inside_a_black_screen(self):
        black = [(264, 480)]                                   # 11 s to 20 s
        got = self.rows([cue(10, 12, "We leave at dawn."), cue(14, 16, "Is anybody there?"),
                         cue(19, 22, "They went north."), cue(10.8, 12, "Not long enough.")], black=black)
        self.assertEqual([(r["start_frame"], r["end_frame"]) for r in got], [(240, 264), (480, 528)])

    def test_a_line_round_a_short_black_screen_is_there_before_and_after(self):
        got = self.rows([cue(10, 16, "We leave at dawn.")], black=[(288, 312)])
        self.assertEqual([(r["start_frame"], r["end_frame"]) for r in got], [(240, 288), (312, 384)])

    def test_nothing_after_the_last_picture(self):
        got = self.rows([cue(10, 16, "We leave at dawn."), cue(21, 23, "Goodbye.")], total=300)
        self.assertEqual([(r["start_frame"], r["end_frame"]) for r in got], [(240, 300)])

    def test_a_line_under_a_mute_nobody_has_a_word_for_is_not_shown(self):
        self.assertEqual(self.said([cue(10, 12, "Nobody knows what this is.")],
                                   [card(9, 16, "", vidangel={"slot": True, "tags": [1]})]), [])

    def test_the_check_finds_a_listed_word_and_a_line_on_black(self):
        rows = [{"start_frame": 0, "end_frame": 48, "text": "Well, shit."},
                {"start_frame": 60, "end_frame": 90, "text": "Good morning."}]
        got = tt.faults(rows, [], RATE, LX, "PG", {}, [(80, 100)])
        self.assertEqual(len(got), 2)
        self.assertNotIn("shit", " ".join(got))                # said without the word itself
        self.assertEqual(tt.faults(rows[1:], [], RATE, LX, "PG", {}, []), [])


class Files(unittest.TestCase):
    def test_a_line_is_never_up_on_a_frame_of_the_black_screen(self):
        text = tt.srt([{"start_frame": 101, "end_frame": 202, "text": "One.\nTwo."}], "24000/1001")
        self.assertEqual(text, "1\n00:00:04,213 --> 00:00:08,425\nOne.\nTwo.\n\n")

    def test_chapters_are_worded_and_hide_what_the_black_screens_hide(self):
        chapters = [{"start_time": "0.0", "tags": {"title": "Opening"}}, {"start_time": "100", "tags": {"title": "Shit Happens"}},
                    {"start_time": "200", "tags": {"title": "The Murder"}}, {"start_time": "300", "tags": {"title": "The Murder Trial"}},
                    {"start_time": "400"}, {"start_time": "9999", "tags": {"title": "Past the end"}}]
        got = tt.chapter_rows(chapters, 0.5, [dict(category="violence", decision="blackout", start_frame=250 * 24, end_frame=260 * 24)],
                              RATE, LX, "PG", {}, 24 * 600)
        self.assertEqual([t for t, _n in got], [0.0, 99.5, 199.5, 299.5, 399.5])
        self.assertEqual(got[0][1], "Opening")
        self.assertNotIn("shit", got[1][1].lower())
        self.assertEqual([n for _t, n in got[2:]], ["Chapter 3", "The Murder Trial", "Chapter 5"])

    def test_no_chapters_no_file(self):
        self.assertEqual(tt.chapter_rows([], 0, [], RATE, LX, "PG", {}, 100), [])


class MuxTests(unittest.TestCase):
    def test_the_flags_go_before_their_own_file(self):
        cmd = render.build_mux_command("mkvmerge", "v.hevc", "a.eac3", "o.mkv", texts={"chapters": "c.txt", "tracks": [
            {"path": "f.srt", "default": True, "forced": True, "sdh": False, "name": "Foreign lines"},
            {"path": "e.srt", "default": False, "forced": False, "sdh": True, "name": ""}]})
        at = cmd.index("f.srt")
        self.assertEqual(cmd[cmd.index("a.eac3") + 1:at], [
            "--sub-charset", "0:UTF-8", "--language", "0:eng", "--default-track-flag", "0:1", "--forced-display-flag", "0:1",
            "--track-name", "0:Foreign lines"])
        self.assertEqual(cmd[at + 1:], ["--sub-charset", "0:UTF-8", "--language", "0:eng", "--default-track-flag", "0:0",
                                        "--forced-display-flag", "0:0", "--hearing-impaired-flag", "0:1", "e.srt"])
        self.assertLess(cmd.index("--chapters"), cmd.index("v.hevc"))
        self.assertEqual(render.build_mux_command("mkvmerge", "v", "a", "o"), ["mkvmerge", "-o", "o", "v", "a"])


class MakeTests(unittest.TestCase):
    """make(): from a film's streams and its scan to the files the mux takes."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.read = []

    def make(self, streams, scanned=(), readable=None, sound="eng", moments=(), **k):
        def reader(source, tracks, folder, **_k):
            self.read.append([t["index"] for t in tracks])
            return [c for t in tracks for c in (readable or {}).get(t["index"], [])], {"tracks": tracks}
        sm = {"moments": list(moments), "tier": "PG", "fingerprint": "f"}
        return tt.make("film.mkv", streams, [], sm, [], RATE, 24 * 3600, list(scanned), LX, sound, self.d, reader=reader, **k)

    def test_both_tracks_and_what_each_is(self):
        full = [cue(i * 5, i * 5 + 2, "Line number %s, my friend." % "abcdefghij"[i % 10]) for i in range(400)]
        rec, info = self.make([stream(2, forced=1), stream(3)], full,
                              {2: [cue(50, 52, "Where is the station?", "s2_full")]})
        self.assertEqual([(t["default"], t["forced"]) for t in rec["tracks"]], [(True, True), (False, False)])
        self.assertEqual(self.read, [[2]])                     # the full one the scan has read already
        with open(rec["tracks"][0]["path"]) as f:
            self.assertIn("Where is the station?", f.read())

    def test_a_film_in_another_language_shows_the_full_track(self):
        rec, _i = self.make([stream(2, forced=1), stream(3)], [cue(1, 2, "Good morning.")], {2: [cue(1, 2, "Hello.", "s2_full")]},
                            sound="kor")
        self.assertEqual([(t["default"], t["forced"]) for t in rec["tracks"]], [(True, False)])

    def test_sound_nobody_named_is_english(self):
        for sound in (None, "und", ""):
            rec, _i = self.make([stream(3)], [cue(1, 2, "Good morning.")], sound=sound)
            self.assertFalse(rec["tracks"][0]["default"])

    def test_an_old_scan_with_no_lines_has_them_read_from_the_film(self):
        rec, _i = self.make([stream(3)], [], {3: [cue(1, 2, "Good morning.")]})
        self.assertEqual((self.read, len(rec["tracks"])), ([[3]], 1))

    def test_no_subtitles_no_track_and_no_failure(self):
        self.assertIsNone(self.make([], [])[0])

        def broken(*_a, **_k):
            raise OSError("no such file")
        rec, info = tt.make("film.mkv", [stream(3)], [], {"moments": [], "tier": "PG"}, [], RATE, 100, [], LX, "eng", self.d,
                            reader=broken)
        self.assertIsNone(rec)
        self.assertIn("no such file", info["why"])

    def test_the_answer_says_what_it_is_made_of(self):
        a, _ = self.make([stream(3)], [cue(1, 2, "Good morning.")])
        b, _ = self.make([stream(3)], [cue(1, 2, "Good morning.")])
        c, _ = self.make([stream(3)], [cue(1, 2, "Good evening.")])
        self.assertEqual(a["digest"], b["digest"])
        self.assertNotEqual(a["digest"], c["digest"])

    def test_what_was_read_is_kept_for_the_next_run_and_only_for_this_film(self):
        for source, reads in (("a", 1), ("a", 1), ("b", 2)):
            sm = {"moments": [], "tier": "PG", "fingerprint": source}
            tt.make("film.mkv", [stream(3)], [], sm, [], RATE, 24 * 3600, [], LX, "eng", self.d,
                    reader=lambda *_a, **_k: self.read.append(1) or ([cue(1, 2, "Good morning.", "s3_full")], {}))
            self.assertEqual(len(self.read), reads)

    def test_a_reader_that_failed_is_said_and_asked_again(self):
        for n in (1, 2):
            rec, info = tt.make("film.mkv", [stream(3)], [], {"moments": [], "tier": "PG", "fingerprint": "f"}, [], RATE, 24 * 3600, [],
                                LX, "eng", self.d,
                                reader=lambda *_a, **_k: self.read.append(1) or ([], {"ocr_error": "no reader here"}))
            self.assertEqual((rec, len(self.read)), (None, n))
            self.assertIn("no reader here", info["why"])


@unittest.skipUnless(os.path.exists(versions.MKVMERGE or "") and os.path.exists(versions.FFMPEG), "needs mkvmerge and ffmpeg")
class FinishedFileTests(unittest.TestCase):
    """A real file, muxed as an edition is, and read back."""
    SM = {"moments": [card(9, 10, "", category="violence", decision="blackout", label="x")], "tier": "PG", "plan": {}}
    BLACK = [(216, 240)]

    @classmethod
    def setUpClass(cls):
        cls.d = tempfile.mkdtemp()
        cls.v, cls.a = os.path.join(cls.d, "v.hevc"), os.path.join(cls.d, "a.eac3")
        q = [versions.FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i"]
        subprocess.check_call(q + ["color=gray:s=128x72:r=24:d=12", "-c:v", "libx265", "-x265-params", "log-level=none", cls.v])
        subprocess.check_call(q + ["anullsrc=r=48000:cl=stereo", "-t", "12", "-c:a", "eac3", cls.a])

    def film(self, *tracks, **k):
        out, made = os.path.join(self.d, "o.mkv"), []
        for n, (text, default, forced) in enumerate(tracks):
            made.append({"path": tt._write(os.path.join(self.d, "%d.srt" % n), text), "default": default, "forced": forced, "name": ""})
        rec = {"tracks": made, "chapters": k.get("names") and tt._write(os.path.join(self.d, "c.txt"), tt.chapter_file(k["names"]))}
        r = subprocess.run(render.build_mux_command(versions.MKVMERGE, self.v, self.a, out, texts=rec, fps=RATE,
                                                    audio_language=k.get("sound", "eng")), stdout=subprocess.PIPE)
        self.assertEqual(r.returncode, 0, r.stdout)
        return tt.check(out, self.SM, RATE, self.BLACK, LX, versions.FFMPEG, versions.FFPROBE)

    def line(self, a, b, text):
        return tt.srt([{"start_frame": a, "end_frame": b, "text": text}], RATE)

    def test_as_planned(self):
        wrong, n = self.film((self.line(24, 216, "Where is it?"), True, True), (self.line(240, 260, "Good morning."), False, False),
                             names=[(0.0, "Opening"), (5.0, "Chapter 2")])
        self.assertEqual((wrong, n), ([], {"tracks": 2, "lines": 2, "chapters": 2}))
        self.assertEqual(self.film(), ([], {"tracks": 0, "lines": 0, "chapters": 0}))

    def test_a_listed_word_a_line_on_black_and_a_wrong_flag_are_found(self):
        self.assertIn("a word this level mutes", self.film((self.line(24, 48, "Well, shit."), False, False))[0][0])
        self.assertIn("on a black screen", self.film((self.line(24, 217, "Good morning."), False, False))[0][0])
        self.assertIn("a chapter's name", self.film(names=[(0.0, "Shit Happens")])[0][0])
        self.assertIn("shows by itself", self.film((self.line(24, 48, "Good morning."), True, False))[0][0])
        self.assertIn("does not show by itself", self.film((self.line(24, 48, "Good morning."), False, False), sound="kor")[0][0])
        self.assertEqual(self.film((self.line(24, 48, "Good morning."), True, False), sound="kor")[0], [])


if __name__ == "__main__":
    unittest.main()
