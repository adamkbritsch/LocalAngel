#!/usr/bin/python3
"""Tests for engine/debugreel.py — a finished edition cut down to what was changed (2026-12-27).
Only the planning is tested: the encode is ffmpeg's."""
import unittest

import debugreel

RATE = "24/1"


def scene(mid, a, b, decision="blackout", label="Graphic Violence"):
    return {"id": mid, "category": "violence", "label": label, "decision": decision,
            "start_frame": a, "end_frame": b}


def word(mid, a, b=None, text="hell", **kw):
    m = {"id": mid, "category": "language", "label": "profanity", "decision": "mute",
         "start_frame": a, "end_frame": b if b is not None else a + 24, "text": text}
    m.update(kw)
    return m


class KindTests(unittest.TestCase):
    def test_each_path_through_the_engine_is_its_own_kind(self):
        self.assertEqual(debugreel.mute_kind(word("a", 0)), "heard")
        self.assertEqual(debugreel.mute_kind(word("a", 0, vidangel={"confirmed": True})), "listed")
        self.assertEqual(debugreel.mute_kind(
            word("a", 0, vidangel={"confirmed": True, "reheard": True})), "second listen")
        self.assertEqual(debugreel.mute_kind(
            word("a", 0, unheard=1, vidangel={"confirmed": True})), "read")
        self.assertEqual(debugreel.mute_kind(
            word("a", 0, unheard=1, vidangel={"confirmed": False, "slot": True})), "stretch")

    def test_every_kind_has_its_reason_in_words(self):
        self.assertEqual(sorted(debugreel.WHY), sorted(debugreel.KINDS))


class PickTests(unittest.TestCase):
    def test_some_of_each_kind_from_across_the_film(self):
        ms = [word("h%02d" % i, i * 1000) for i in range(9)]
        ms += [word("l%02d" % i, 500 + i * 1000, vidangel={"confirmed": True}) for i in range(2)]
        got = [m["id"] for m in debugreel.pick_words(ms)]
        self.assertEqual(got, ["h00", "l00", "l01", "h04", "h08"])

    def test_the_same_film_gives_the_same_words(self):
        ms = [word("h%02d" % i, i * 1000) for i in range(30)]
        self.assertEqual(debugreel.pick_words(ms), debugreel.pick_words(list(reversed(ms))))

    def test_only_muted_words_are_picked(self):
        ms = [scene("s", 0, 100), word("kept", 500, decision="doesnt_count"), word("w", 900)]
        self.assertEqual([m["id"] for m in debugreel.pick_words(ms)], ["w"])

    def test_garbage_is_total(self):
        self.assertEqual(debugreel.pick_words(None), [])
        self.assertEqual(debugreel.pick_words([None, 7, {"decision": "mute"},
                                               {"decision": "mute", "start_frame": 9, "end_frame": 2}]), [])
        self.assertEqual(debugreel.clips(None, RATE), [])


class ClipTests(unittest.TestCase):
    def test_every_black_screen_is_in_it_whole_with_room_either_side(self):
        got = debugreel.clips([scene("a", 1000, 1240), scene("b", 9000, 9100, "blackout+mute")], RATE)
        self.assertEqual([(c["start_frame"], c["end_frame"]) for c in got],
                         [(1000 - 120, 1240 + 120), (9000 - 120, 9100 + 120)])

    def test_a_word_gets_a_line_of_dialogue_either_side(self):
        got = debugreel.clips([word("w", 5000, 5012)], RATE)
        self.assertEqual((got[0]["start_frame"], got[0]["end_frame"]), (5000 - 96, 5012 + 96))

    def test_clips_that_touch_are_one_clip_and_no_second_of_film_is_there_twice(self):
        """Drive: two scenes that start on the same frame, and a muted word inside a scene."""
        ms = [scene("a", 1000, 1300), scene("b", 1000, 1450, label="Nudity & Immodesty"),
              word("w", 1100), scene("c", 1500, 1600)]
        got = debugreel.clips(ms, RATE)
        self.assertEqual(len(got), 1)
        self.assertEqual((got[0]["start_frame"], got[0]["end_frame"]), (880, 1720))
        self.assertEqual([m["id"] for m in got[0]["members"]], ["a", "b", "w", "c"])

    def test_a_clip_never_runs_off_either_end_of_the_film(self):
        got = debugreel.clips([scene("a", 10, 50), scene("z", 9950, 9990)], RATE, total_frames=10000)
        self.assertEqual(got[0]["start_frame"], 0)
        self.assertEqual(got[-1]["end_frame"], 10000)

    def test_the_summary_counts_what_is_in_it(self):
        got = debugreel.clips([scene("a", 1000, 1240), word("w", 9000, 9024)], RATE)
        self.assertEqual(debugreel.summary(got, RATE),
                         "2 clip(s): 1 black screen(s) and 1 muted word(s), 0:00:29 long")


class LabelTests(unittest.TestCase):
    def test_a_scene_says_what_was_done_and_where_it_is_in_the_film(self):
        self.assertEqual(debugreel.describe(scene("m0029", 24 * 2540, 24 * 2577), RATE),
                         "Graphic Violence: black screen, sound kept, for 37 s at 0:42:20 in "
                         "the film (m0029)")
        self.assertIn("sound off", debugreel.describe(scene("m", 0, 240, "blackout+mute"), RATE))

    def test_a_word_says_what_was_muted_and_how_it_was_found(self):
        self.assertEqual(debugreel.describe(word("m0001", 24 * 299, text="hell,", unheard=1), RATE),
                         'muted "hell,": read in the subtitles, not heard, at 0:04:59 in the '
                         'film (m0001)')
        got = debugreel.describe(word("m6", 0, text=None, unheard=1, vidangel={"slot": True}), RATE)
        self.assertTrue(got.startswith("muted stretch: VidAngel marks a word here"), got)

    def test_chapters_start_where_the_clips_really_start(self):
        """The real lengths, not the planned ones: audio is cut in 32 ms blocks."""
        got = debugreel.clips([scene("a", 1000, 1240), scene("b", 9000, 9100)], RATE)
        text = debugreel.chapters_text(got, [20.032, 14.2], RATE)
        self.assertIn("CHAPTER01=00:00:00.000\n", text)
        self.assertIn("CHAPTER02=00:00:20.032\n", text)
        self.assertIn("CHAPTER02NAME=Graphic Violence: black screen", text)

    def test_a_chapter_names_its_first_moment_and_counts_the_rest(self):
        got = debugreel.clips([scene("a", 1000, 1300), word("w", 1100)], RATE)
        self.assertTrue(debugreel.chapter_name(got[0], RATE).endswith("(a)  (+1 more)"))

    def test_the_label_is_gone_before_the_padding_is(self):
        """A black screen carries its own caption; the label must not sit over it."""
        got = debugreel.clips([scene("a", 1000, 1240), scene("b", 9000, 9100)], RATE)
        srt = debugreel.srt_text(got, [20.0, 14.0], RATE)
        self.assertIn("1\n00:00:00,000 --> 00:00:04,000\n1 of 2\nGraphic Violence", srt)
        self.assertIn("2\n00:00:20,000 --> 00:00:24,000\n2 of 2\n", srt)
        self.assertLessEqual(debugreel.LABEL_S, debugreel.SCENE_PAD_S)
        self.assertLessEqual(debugreel.LABEL_S, debugreel.WORD_PAD_S)

    def test_every_moment_in_a_clip_is_on_its_label(self):
        got = debugreel.clips([scene("a", 1000, 1300), word("w", 1100)], RATE)
        srt = debugreel.srt_text(got, [22.0], RATE)
        self.assertIn("black screen", srt)
        self.assertIn('muted "hell"', srt)


class CommandTests(unittest.TestCase):
    CLIP = {"start_frame": 2400, "end_frame": 2640, "members": []}

    def test_a_clip_is_cut_from_the_edition_on_exact_frames_at_1080p(self):
        cmd = debugreel.build_clip_command("/e.mkv", self.CLIP, RATE, "/o.mkv",
                                           "hevc_videotoolbox", True, ffmpeg="ffmpeg")
        self.assertLess(cmd.index("-ss"), cmd.index("-i"), "seek on the input: frame-exact")
        self.assertEqual(cmd[cmd.index("-t") + 1], "10.000000")
        self.assertEqual(cmd[cmd.index("-vf") + 1], "scale=1920:-2:flags=bicubic")
        self.assertEqual(cmd[cmd.index("-i") + 1], "/e.mkv")
        self.assertEqual(cmd[-1], "/o.mkv")

    def test_the_sound_keeps_the_editions_language(self):
        cmd = debugreel.build_clip_command("/e.mkv", self.CLIP, RATE, "/o.mkv", "libx265", True,
                                           language="eng")
        self.assertEqual(cmd[cmd.index("-metadata:s:a:0") + 1], "language=eng")
        self.assertEqual(cmd[-1], "/o.mkv")
        for none in (None, "", "und"):
            self.assertNotIn("-metadata:s:a:0", debugreel.build_clip_command(
                "/e.mkv", self.CLIP, RATE, "/o.mkv", "libx265", True, language=none))

    def test_no_text_is_ever_drawn_by_ffmpeg(self):
        """CLAUDE.md: Homebrew's ffmpeg has no drawtext. The labels are a subtitle track."""
        for enc in ("hevc_videotoolbox", "libx265"):
            cmd = debugreel.build_clip_command("/e.mkv", self.CLIP, RATE, "/o.mkv", enc, True)
            self.assertNotIn("drawtext", " ".join(cmd))
            self.assertNotIn("subtitles=", " ".join(cmd))

    def test_the_first_clip_of_a_film_has_no_seek_at_all(self):
        cmd = debugreel.build_clip_command("/e.mkv", {"start_frame": 0, "end_frame": 48}, RATE,
                                           "/o.mkv", "libx265", False)
        self.assertNotIn("-ss", cmd)

    def test_an_hdr_edition_stays_hdr_and_ten_bit_and_never_asks_for_dolby_vision(self):
        for enc in ("hevc_videotoolbox", "libx265"):
            args = debugreel.video_args(enc, True)
            self.assertIn("smpte2084", " ".join(args))
            self.assertIn("10", args[args.index("-pix_fmt") + 1])
            self.assertNotIn("dolbyvision", " ".join(args))
        self.assertNotIn("smpte2084", " ".join(debugreel.video_args("libx265", False)))

    def test_the_clips_are_joined_end_to_end_with_chapters_and_labels(self):
        cmd = debugreel.build_join_command(["/a.mkv", "/b.mkv", "/c.mkv"], "/ch.txt", "/l.srt",
                                           "/out.mkv", mkvmerge="mkvmerge")
        self.assertEqual(cmd[cmd.index("-o") + 1], "/out.mkv")
        self.assertEqual(cmd[cmd.index("/a.mkv"):cmd.index("/c.mkv") + 1],
                         ["/a.mkv", "+", "/b.mkv", "+", "/c.mkv"])
        self.assertEqual(cmd[cmd.index("--chapters") + 1], "/ch.txt")
        self.assertEqual(cmd[-1], "/l.srt")


if __name__ == "__main__":
    unittest.main()
