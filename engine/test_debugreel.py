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
                         "2 clip(s): 1 black screen(s) and 1 muted word(s), 0:00:36 long with "
                         "its cards")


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

    def test_chapters_start_on_the_card_where_it_was_measured(self):
        """Measured in the joined reel, not summed: the first reel's sums drifted a frame a
        join, and its last label was 1.08 s early (2026-12-27)."""
        got = debugreel.clips([scene("a", 1000, 1240), scene("b", 9000, 9100)], RATE)
        text = debugreel.chapters_text(got, [(0.0, 3.5, 23.5), (23.532, 27.032, 41.2)], RATE)
        self.assertIn("CHAPTER01=00:00:00.000\n", text)
        self.assertIn("CHAPTER02=00:00:23.532\n", text)
        self.assertIn("CHAPTER02NAME=Graphic Violence: black screen", text)

    def test_a_chapter_names_its_first_moment_and_counts_the_rest(self):
        got = debugreel.clips([scene("a", 1000, 1300), word("w", 1100)], RATE)
        self.assertTrue(debugreel.chapter_name(got[0], RATE).endswith("(a)  (+1 more)"))

    def test_the_label_is_over_the_film_after_the_card_and_gone_before_the_padding_is(self):
        """A black screen carries its own caption; the label must not sit over it."""
        got = debugreel.clips([scene("a", 1000, 1240), scene("b", 9000, 9100)], RATE)
        srt = debugreel.srt_text(got, [(0.0, 3.5, 23.5), (23.5, 27.0, 41.0)], RATE)
        self.assertIn("1\n00:00:03,500 --> 00:00:07,500\n1 of 2\nGraphic Violence", srt)
        self.assertIn("2\n00:00:27,000 --> 00:00:31,000\n2 of 2\n", srt)
        self.assertLessEqual(debugreel.LABEL_S, debugreel.SCENE_PAD_S)
        self.assertLessEqual(debugreel.LABEL_S, debugreel.WORD_PAD_S)

    def test_every_moment_in_a_clip_is_on_its_label(self):
        got = debugreel.clips([scene("a", 1000, 1300), word("w", 1100)], RATE)
        srt = debugreel.srt_text(got, [(0.0, 4.5, 26.5)], RATE)
        self.assertIn("black screen", srt)
        self.assertIn('muted "hell"', srt)


class CardTests(unittest.TestCase):
    """EVERY JUMP IS ANNOUNCED ON THE PICTURE (user, 2026-12-27, of the first reel: "it looks
    like it is skipping things, not blacking things out")."""

    def reel(self):
        return debugreel.clips([scene("a", 24 * 600, 24 * 640),
                                scene("b", 24 * 1400, 24 * 1410, "blackout+mute", "Violence")], RATE)

    def test_every_card_says_it_is_a_reel_and_that_the_edition_skips_nothing(self):
        got = self.reel()
        for i in range(len(got)):
            lines = debugreel.card_lines(i, got, RATE)
            self.assertEqual(lines[0], "Debug reel, not the edition  \u2014  clip %d of 2" % (i + 1))
            self.assertIn("The edition plays every frame of the film", lines[1])

    def test_the_first_card_says_where_the_reel_starts(self):
        self.assertEqual(debugreel.card_lines(0, self.reel(), RATE)[2],
                         "This clip starts at 0:09:55 in the film")

    def test_a_later_card_says_how_much_film_the_reel_left_out(self):
        self.assertEqual(debugreel.card_lines(1, self.reel(), RATE)[2],
                         "The reel now leaves out 12 min 30 s of unchanged film and resumes "
                         "at 0:23:15")

    def test_a_card_names_what_its_clip_shows(self):
        lines = debugreel.card_lines(0, self.reel(), RATE)
        self.assertEqual(lines[3], "Graphic Violence: black screen, sound kept, for 40 s at "
                                   "0:10:00 in the film (a)")
        self.assertEqual(len(lines), 4)

    def test_a_crowded_clip_names_a_few_and_counts_the_rest(self):
        ms = [scene("s", 1000, 3000)] + [word("w%d" % i, 1100 + i * 100) for i in range(8)]
        got = debugreel.clips(ms, RATE, per_kind=8)
        lines = debugreel.card_lines(0, got, RATE)
        self.assertEqual(len(lines), 3 + debugreel.CARD_MEMBERS + 1)
        self.assertEqual(lines[-1], "and %d more in this clip" % (9 - debugreel.CARD_MEMBERS))

    def test_a_card_stays_longer_the_more_it_has_to_say_up_to_a_limit(self):
        one = {"members": [1]}
        self.assertEqual(debugreel.card_frames(one, RATE), int(debugreel.CARD_S * 24))
        self.assertGreater(debugreel.card_frames({"members": [1, 2, 3]}, RATE),
                           debugreel.card_frames(one, RATE))
        self.assertEqual(debugreel.card_frames({"members": list(range(40))}, RATE),
                         debugreel.card_frames({"members": list(range(debugreel.CARD_MEMBERS))}, RATE))
        self.assertLessEqual(debugreel.card_frames({"members": list(range(40))}, RATE),
                             int(debugreel.CARD_MAX_S * 24))

    def test_film_left_out_is_said_in_words(self):
        self.assertEqual(debugreel.gap_words(42), "42 s")
        self.assertEqual(debugreel.gap_words(702), "11 min 42 s")
        self.assertEqual(debugreel.gap_words(120), "2 min")
        self.assertEqual(debugreel.gap_words(3900), "1 h 5 min")

    def test_the_reel_keeps_the_editions_shape_at_1920_wide(self):
        self.assertEqual(debugreel.reel_size(3840, 1600), (1920, 800))
        self.assertEqual(debugreel.reel_size(3840, 2160), (1920, 1080))
        self.assertEqual(debugreel.reel_size(3840, 1606), (1920, 804))   # an even height
        self.assertEqual(debugreel.reel_size(None, None), (1920, 1080))

    def test_the_lines_sit_in_the_middle_as_a_block_and_none_runs_off(self):
        lines = ["one", "two", "three", "not drawn"]
        drawn = {"one": (600, 30, 28), "two": (900, 30, 28), "three": (300, 30, 28)}
        got = debugreel.card_layout(lines, drawn, (1920, 800))
        self.assertEqual([t for t, _x, _y in got], ["one", "two", "three"])
        self.assertEqual([x for _t, x, _y in got], [660, 510, 810])
        ys = [y for _t, _x, y in got]
        self.assertEqual(ys, sorted(ys))
        self.assertGreater(ys[2] - ys[1], ys[1] - ys[0])       # the wider gap under line two
        self.assertAlmostEqual(ys[0], 800 - (ys[2] + 30), delta=2)   # centred top to bottom
        self.assertEqual(debugreel.card_layout(lines, {}, (1920, 800)), [])


class MarkTests(unittest.TestCase):
    def test_each_parts_card_and_clip_are_found_by_counting_frames(self):
        times = [k / 24.0 for k in range(84 + 1200 + 84 + 480)]
        got = debugreel.marks([(84, 1200), (84, 480)], times)
        self.assertEqual(got[0][:2], (0.0, 3.5))
        self.assertAlmostEqual(got[0][2], 53.5)
        self.assertAlmostEqual(got[1][0], 53.5)
        self.assertAlmostEqual(got[1][1], 57.0)
        self.assertAlmostEqual(got[1][2], 77.0)

    def test_a_join_that_slipped_is_measured_not_assumed(self):
        """A 32 ms hole at the join (the sound's last block) moves everything after it."""
        times = [k / 24.0 for k in range(100)] + [0.032 + k / 24.0 for k in range(100, 200)]
        got = debugreel.marks([(10, 90), (10, 90)], times)
        self.assertAlmostEqual(got[1][0], 100 / 24.0 + 0.032)
        self.assertAlmostEqual(got[1][1], 110 / 24.0 + 0.032)

    def test_a_reel_with_the_wrong_number_of_frames_has_no_marks(self):
        self.assertIsNone(debugreel.marks([(10, 90)], [k / 24.0 for k in range(99)]))
        self.assertIsNone(debugreel.marks([], []))

    def test_frame_times_come_from_whole_ticks_in_display_order(self):
        doc = {"streams": [{"time_base": "1/1000"}],
               "packets": [{"pts": 0}, {"pts": 125}, {"pts": 42}, {"pts": 83}, {}]}
        self.assertEqual(debugreel.frame_times(doc), [0.0, 0.042, 0.083, 0.125])
        self.assertEqual(debugreel.frame_times({}), [])


class CommandTests(unittest.TestCase):
    CLIP = {"start_frame": 2400, "end_frame": 2640, "members": []}

    def test_a_clip_is_cut_from_the_edition_on_exact_frames_at_1080p(self):
        cmd = debugreel.build_clip_command("/e.mkv", self.CLIP, RATE, "/o.mkv",
                                           "hevc_videotoolbox", True, ffmpeg="ffmpeg")
        self.assertLess(cmd.index("-ss"), cmd.index("-i"), "seek on the input: frame-exact")
        self.assertEqual(cmd[cmd.index("-t") + 1], "10.000000")
        self.assertEqual(cmd[cmd.index("-vf") + 1], "scale=1920:-2:flags=bicubic")
        self.assertNotIn("-filter_complex", cmd)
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

    CARD = {"path": "/c.yuv", "frames": 84}
    SOUND = {"layout": "5.1", "rate": 48000}

    def carded(self, **kw):
        args = dict(ffmpeg="ffmpeg", size=(1920, 800), card=self.CARD, sound=self.SOUND)
        args.update(kw)
        return debugreel.build_clip_command("/e.mkv", self.CLIP, RATE, "/o.mkv", "libx265", True,
                                            **args)

    def test_a_part_is_its_card_then_its_clip_as_one_stream(self):
        cmd = self.carded()
        graph = cmd[cmd.index("-filter_complex") + 1]
        self.assertEqual(cmd[cmd.index("-i") + 1], "/c.yuv")
        self.assertEqual(cmd[cmd.index("-s") + 1], "1920x800")
        self.assertIn("[0:v]loop=loop=-1:size=1:start=0,trim=end_frame=84,", graph)
        self.assertIn("[1:v:0]scale=1920:800:flags=bicubic,format=yuv420p10le,trim=end_frame=240,", graph)
        self.assertIn("[kv][cv]concat=n=2:v=1:a=0,", graph)
        self.assertIn("[ka][ca]concat=n=2:v=0:a=1[a]", graph)
        self.assertEqual([cmd[i + 1] for i, x in enumerate(cmd) if x == "-map"], ["[v]", "[a]"])
        self.assertNotIn("-vf", cmd)
        self.assertEqual(cmd[-1], "/o.mkv")

    def test_an_hdr_part_says_so_on_its_frames(self):
        """Live-caught 2026-12-27: the card is raw video with no colour of its own, the joined
        stream took its silence, and VideoToolbox wrote a reel with no transfer or primaries."""
        graph = self.carded()[self.carded().index("-filter_complex") + 1]
        self.assertIn("concat=n=2:v=1:a=0,setparams=color_primaries=bt2020:color_trc=smpte2084:"
                      "colorspace=bt2020nc:range=tv[v]", graph)
        sdr = debugreel.build_clip_command("/e.mkv", self.CLIP, RATE, "/o.mkv", "libx265", False,
                                           ffmpeg="ffmpeg", size=(1920, 800), card=self.CARD,
                                           sound=self.SOUND)
        self.assertNotIn("setparams", " ".join(sdr))

    def test_a_reel_that_lost_its_hdr_marks_is_refused(self):
        ok = {"color_transfer": "smpte2084", "color_primaries": "bt2020"}
        self.assertIsNone(debugreel.colour_verdict(True, ok))
        self.assertIn("not marked HDR", debugreel.colour_verdict(
            True, {"color_transfer": "unknown", "color_primaries": "unknown"}))
        self.assertIn("not marked HDR", debugreel.colour_verdict(True, {}))
        self.assertIsNone(debugreel.colour_verdict(False, {"color_transfer": "bt709"}))

    def test_the_cards_sound_is_silence_in_the_editions_layout(self):
        cmd = self.carded()
        self.assertIn("anullsrc=channel_layout=5.1:sample_rate=48000", cmd)
        graph = cmd[cmd.index("-filter_complex") + 1]
        self.assertEqual(graph.count("channel_layouts=5.1"), 2)

    def test_sound_never_outlasts_its_picture(self):
        """Whole samples, rounded DOWN: a part whose sound runs past its picture pushes the
        next part late, which is how the first reel's labels drifted."""
        graph = debugreel.clip_filter((1920, 800), 240, 84, self.SOUND, "24000/1001")
        self.assertIn("[2:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=5.1,"
                      "atrim=end_sample=168168,", graph)        # 84 frames, exactly
        self.assertIn("atrim=end_sample=480480,", graph)        # 240 frames, exactly
        odd = debugreel.clip_filter((1920, 800), 7, 5, {"layout": "stereo", "rate": 44100}, "24000/1001")
        self.assertIn("atrim=end_sample=%d," % (5 * 1001 * 44100 // 24000), odd)

    def test_the_read_has_a_frame_to_spare_and_the_graph_counts(self):
        cmd = self.carded()
        self.assertEqual(cmd[cmd.index("-t") + 1], "%.6f" % (241 / 24.0))
        self.assertLess(cmd.index("-ss"), cmd.index("/e.mkv"))

    def test_an_edition_with_no_sound_gets_a_reel_with_none(self):
        cmd = self.carded(sound=None)
        self.assertNotIn("anullsrc", " ".join(cmd))
        self.assertNotIn("-c:a", cmd)
        self.assertEqual([cmd[i + 1] for i, x in enumerate(cmd) if x == "-map"], ["[v]"])

    def test_the_card_is_never_text_drawn_by_ffmpeg(self):
        self.assertNotIn("drawtext", " ".join(self.carded()))

    def test_the_reels_sound_is_never_wider_than_the_encoder_goes(self):
        self.assertEqual(debugreel.sound_layout(8, "7.1"), "5.1")
        self.assertEqual(debugreel.sound_layout(6, "5.1(side)"), "5.1")
        self.assertEqual(debugreel.sound_layout(2, "stereo"), "stereo")
        self.assertEqual(debugreel.sound_layout(1), "mono")
        self.assertEqual(debugreel.sound_layout(None), "stereo")

    def test_the_parts_are_joined_end_to_end_first(self):
        cmd = debugreel.build_join_command(["/a.mkv", "/b.mkv", "/c.mkv"], "/j.mkv",
                                           mkvmerge="mkvmerge")
        self.assertEqual(cmd[cmd.index("-o") + 1], "/j.mkv")
        self.assertEqual(cmd[cmd.index("/a.mkv"):], ["/a.mkv", "+", "/b.mkv", "+", "/c.mkv"])
        self.assertNotIn("--chapters", cmd)

    def test_chapters_and_labels_go_on_the_joined_reel(self):
        cmd = debugreel.build_finish_command("/j.mkv", "/ch.txt", "/l.srt", "/out.mkv",
                                             mkvmerge="mkvmerge")
        self.assertEqual(cmd[cmd.index("-o") + 1], "/out.mkv")
        self.assertEqual(cmd[cmd.index("--chapters") + 1], "/ch.txt")
        self.assertLess(cmd.index("/j.mkv"), cmd.index("/l.srt"))
        self.assertEqual(cmd[-1], "/l.srt")

    def test_the_times_are_asked_for_as_whole_ticks(self):
        cmd = debugreel.build_times_command("/j.mkv", ffprobe="ffprobe")
        self.assertIn("stream=time_base:packet=pts", cmd)
        self.assertNotIn("pts_time", " ".join(cmd))


if __name__ == "__main__":
    unittest.main()
