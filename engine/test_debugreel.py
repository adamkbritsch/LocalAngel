#!/usr/bin/python3
"""Tests for engine/debugreel.py — a finished edition cut down to what was changed (2026-12-27).
Only the planning is tested: the encode is ffmpeg's."""
import os
import subprocess
import tempfile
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
                         [(1000 - 720, 1240 + 480), (9000 - 720, 9100 + 480)])

    def test_a_black_screen_has_more_film_round_it_than_a_word(self):
        """User, 2026-12-29: "have them include more context footage around the blacked out parts"."""
        self.assertGreaterEqual(debugreel.SCENE_BEFORE_S, 30)
        self.assertGreaterEqual(debugreel.SCENE_AFTER_S, 20)

    def test_a_black_screen_s_clip_starts_at_a_shot_near_by(self):
        ms, shots = [scene("a", 10000, 10240)], [[0, 9100], [9100, 9200], [9200, 9500], [9500, 20000]]
        self.assertEqual(debugreel.clips(ms, RATE, shots=shots)[0]["start_frame"], 9200)   # 9280 was asked
        self.assertEqual(debugreel.clips(ms, RATE, shots=[[0, 5000], [5000, 20000]])[0]["start_frame"], 9280)
        self.assertEqual(debugreel.clips([scene("a", 300, 400)], RATE, shots=shots)[0]["start_frame"], 0)

    def test_no_clip_begins_or_ends_inside_a_line(self):
        ms, shots = [scene("a", 10000, 10240)], [[0, 9100], [9100, 9200], [9200, 20000]]
        got = debugreel.clips(ms, RATE, shots=shots, lines=[(9180, 9230), (10700, 10750), (10740, 10790)])
        self.assertEqual((got[0]["start_frame"], got[0]["end_frame"]), (9100, 10790))
        got = debugreel.clips(ms, RATE, lines=[(9250, 9300), (9300, 9350), (10650, 10720)])
        self.assertEqual((got[0]["start_frame"], got[0]["end_frame"]), (9250, 10720))   # between lines is not inside one
        got = debugreel.clips([word("w", 5000, 5012)], RATE, shots=[[0, 4900], [4900, 9000]],
                              lines=[(4890, 4950), (5100, 5130)])
        self.assertEqual((got[0]["start_frame"], got[0]["end_frame"]), (4890, 5130))

    def test_a_jump_shorter_than_its_card_is_not_made(self):
        ms = [scene("a", 10000, 10240), scene("b", 10240 + 480 + 720 + 60, 13000)]
        self.assertEqual(len(debugreel.clips(ms, RATE)), 1)
        ms[1]["start_frame"] += 60
        self.assertEqual(len(debugreel.clips(ms, RATE)), 2)

    def test_a_film_can_give_only_the_scenes_named(self):
        ms = [scene("a", 10000, 10240), scene("b", 20000, 20100), word("w", 30000)]
        got = debugreel.clips(ms, RATE, only=["b"], per_kind=0)
        self.assertEqual([[m["id"] for m in c["members"]] for c in got], [["b"]])
        with self.assertRaises(ValueError):
            debugreel.clips(ms, RATE, only=["b", "nobody"])

    def test_a_film_can_give_exactly_the_mutes_named(self):
        ms = [scene("a", 10000, 10240), word("w1", 30000), word("w2", 40000), word("w3", 50000), word("w4", 60000), word("w5", 70000)]
        got = lambda **k: [[m["id"] for m in c["members"]] for c in debugreel.clips(ms, RATE, **k)]
        self.assertEqual(got(per_kind=["w4", "w2"]), [["a"], ["w2"], ["w4"]])       # in the film's order, however many of a kind
        self.assertEqual(got(per_kind=["w3"], only=[]), [["w3"]])
        self.assertEqual(got(per_kind=[]), [["a"]])
        self.assertEqual(got(per_kind=1), [["a"], ["w1"]])
        for wrong in ("nobody", "a"):                                               # a black screen is asked for with `only`
            with self.assertRaises(ValueError) as e:
                got(per_kind=["w1", wrong])
            self.assertIn(wrong, str(e.exception))

    def test_the_lines_people_say_are_the_film_s_fullest_track_or_its_transcript(self):
        cues = [{"track": 1, "role": "dialogue", "start_cs": 100 * k, "end_cs": 100 * k + 80, "text": "Come here."}
                for k in range(1, 4)] + [{"track": 2, "role": "dialogue", "start_cs": 5000, "end_cs": 5100, "text": "EXIT"},
                                         {"track": 1, "start_cs": 900, "end_cs": 950, "text": "[door slams]"}]
        self.assertEqual(debugreel.line_frames(cues, [], RATE), [(24, 44), (48, 68), (72, 92)])
        words = [{"start_cs": 100, "end_cs": 150, "text": "hello"}, {"start_cs": 160, "end_cs": 200, "text": "there"}]
        (a, b), = debugreel.line_frames([], words, RATE)
        self.assertLessEqual(a, 24)
        self.assertGreaterEqual(b, 48)
        self.assertEqual(debugreel.line_frames([], [], RATE), [])

    def test_a_word_gets_a_line_of_dialogue_either_side(self):
        got = debugreel.clips([word("w", 5000, 5012)], RATE)
        self.assertEqual((got[0]["start_frame"], got[0]["end_frame"]), (5000 - 96, 5012 + 96))

    def test_clips_that_touch_are_one_clip_and_no_second_of_film_is_there_twice(self):
        """Drive: two scenes that start on the same frame, and a muted word inside a scene."""
        ms = [scene("a", 1000, 1300), scene("b", 1000, 1450, label="Nudity & Immodesty"),
              word("w", 1100), scene("c", 1500, 1600)]
        got = debugreel.clips(ms, RATE)
        self.assertEqual(len(got), 1)
        self.assertEqual((got[0]["start_frame"], got[0]["end_frame"]), (280, 2080))
        self.assertEqual([m["id"] for m in got[0]["members"]], ["a", "b", "w", "c"])

    def test_a_clip_never_runs_off_either_end_of_the_film(self):
        got = debugreel.clips([scene("a", 10, 50), scene("z", 9950, 9990)], RATE, total_frames=10000)
        self.assertEqual(got[0]["start_frame"], 0)
        self.assertEqual(got[-1]["end_frame"], 10000)

    def test_the_summary_counts_what_is_in_it(self):
        got = debugreel.clips([scene("a", 1000, 1240), word("w", 9000, 9024)], RATE)
        self.assertEqual(debugreel.summary(got, RATE),
                         "2 clip(s): 1 black screen(s) and 1 muted word(s), 0:01:16 long with "
                         "its cards")


    def test_a_box_over_a_written_word_has_a_clip_of_its_own_and_is_counted_apart(self):
        box = dict(scene("v1", 24 * 3024, 24 * 3030, "box", "Offensive writing"), category="seen")
        (clip,) = debugreel.clips([box], RATE)
        self.assertEqual((clip["start_frame"], clip["end_frame"]), (24 * 2994, 24 * 3050), "with as much film round it as a black screen")
        self.assertIn("1 clip(s): 0 black screen(s), 1 box(es) over a written word and 0 muted word(s), ", debugreel.summary([clip], RATE))
        self.assertEqual(debugreel.clips([box], RATE, only=["v1"]), [clip])


class LabelTests(unittest.TestCase):
    def test_a_box_over_a_written_word_is_not_called_a_black_screen(self):
        box = dict(scene("v1", 24 * 3024, 24 * 3030, "box", "Offensive writing"), category="seen")
        self.assertEqual(debugreel.describe(box, RATE),
                         "Offensive writing: a black box goes with it, for 6 s at 0:50:24 in the film (v1)")

    def test_a_scene_says_what_was_done_and_where_it_is_in_the_film(self):
        self.assertEqual(debugreel.describe(scene("m0029", 24 * 2540, 24 * 2577), RATE),
                         "Graphic Violence: black screen, sound kept, for 37 s at 0:42:20 in "
                         "the film (m0029)")
        self.assertIn("sound off", debugreel.describe(scene("m", 0, 240, "blackout+mute"), RATE))

    def test_a_word_says_what_was_muted_and_how_it_was_found(self):
        self.assertEqual(debugreel.describe(word("m0001", 24 * 299, text="hell,", unheard=1), RATE),
                         'muted "h**l,": read in the subtitles, not heard, at 0:04:59 in the '
                         'film (m0001)')
        got = debugreel.describe(word("m6", 0, text=None, unheard=1, vidangel={"slot": True}), RATE)
        self.assertTrue(got.startswith("muted stretch: the filter list marks a word here"), got)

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
        self.assertLessEqual(debugreel.LABEL_S, debugreel.SCENE_BEFORE_S)
        self.assertLessEqual(debugreel.LABEL_S, debugreel.WORD_PAD_S)

    def test_every_moment_in_a_clip_is_on_its_label(self):
        got = debugreel.clips([scene("a", 1000, 1300), word("w", 1100)], RATE)
        srt = debugreel.srt_text(got, [(0.0, 4.5, 26.5)], RATE)
        self.assertIn("black screen", srt)
        self.assertIn('muted "h**l"', srt)


class SoundTests(unittest.TestCase):
    """What a label says of the sound is what the render put there, not that it was switched off."""
    SEC = 48000

    def said(self, m, gaps=(), scenes=(), beds=(), lines=(), voices=()):
        fill = {"rate": self.SEC, "gaps": list(gaps), "scenes": list(scenes), "beds": list(beds), "lines": list(lines)}
        return debugreel.sounds([m], RATE, fill, {"lines": list(voices)}).get(m["id"])

    def span(self, a, b, **kw):
        return dict({"lo": int(a * self.SEC), "hi": int(b * self.SEC)}, **kw)

    def test_a_word_is_said_anew_or_has_its_background_or_is_silent(self):
        m = word("w", 240, 264)
        gap = self.span(10, 11, filled=True, why="")
        self.assertEqual(self.said(m, [gap], lines=[self.span(10.2, 10.6, id="v1", why="")],
                                   voices=[{"id": "v1", "text": "heck"}]), 'a made voice says "heck"')
        self.assertEqual(self.said(m, [gap], lines=[self.span(10.2, 10.6, id="v1", why="no room")],
                                   voices=[{"id": "v1", "text": "heck"}]), "the background goes on")
        self.assertEqual(self.said(m, [self.span(10, 11, filled=False, why="too short")]), "silent: too short")
        self.assertEqual(self.said(m, [self.span(20, 21, filled=True, why="")]), "silent")

    def test_a_scene_says_what_became_of_its_sound(self):
        m = scene("s", 240, 480, "blackout+mute", "Sex")
        s = self.span(10, 20, kind="sex", on=False, why="")
        bed = {"scene": 0, "filled": True, "at": [10 * self.SEC, 20 * self.SEC]}
        self.assertEqual(self.said(m, scenes=[s], beds=[bed]), "the people taken out of its sound")
        self.assertEqual(self.said(m, scenes=[s], beds=[bed], lines=[self.span(12, 13, id="v", why="")] * 2,
                                   voices=[{"id": "v", "text": "x"}]),
                         "the people taken out of its sound, 2 line(s) said by made voices")
        self.assertEqual(self.said(m, scenes=[dict(s, why="no model")]), "silent: no model")
        v = scene("v", 240, 480, "blackout")
        self.assertEqual(self.said(v, scenes=[dict(s, kind="violent", on=True)], beds=[bed]), "its sound made milder")
        self.assertEqual(self.said(v, scenes=[dict(s, kind="violent", on=True)]), "sound kept")
        self.assertIsNone(self.said(v))
        self.assertIsNone(self.said(m))

    def test_the_label_carries_it(self):
        m = dict(scene("s", 240, 480, "blackout+mute", "Sex"), reel_sound="the people taken out of its sound")
        self.assertEqual(debugreel.describe(m, RATE),
                         "Sex: black screen, the people taken out of its sound, for 10 s at 0:00:10 in the film (s)")
        m = dict(word("w", 240, text="hell"), reel_sound='a made voice says "heck"')
        self.assertEqual(debugreel.describe(m, RATE),
                         'muted "h**l" (a made voice says "heck"): heard; not on the filter list, at 0:00:10 in the '
                         'film (w)')

    def test_nothing_is_known_without_the_render_s_notes(self):
        self.assertEqual(debugreel.sounds([word("w", 240)], RATE, None, None), {})


class SeveralFilmsTests(unittest.TestCase):
    """One reel a level, G, PG and PG-13, with both films in it (user, 2026-12-29)."""

    def reel(self):
        a = debugreel.clips([scene("a", 24 * 600, 24 * 640)], RATE)
        b = debugreel.clips([scene("b", 24 * 1400, 24 * 1410), scene("c", 24 * 2400, 24 * 2410)], RATE)
        return [dict(c, title="Drive (2011)", tier="G") for c in a] + [
            dict(c, title="Pulp Fiction (1994)", tier="G") for c in b]

    def test_a_card_says_the_level_and_which_film_a_clip_is_from(self):
        got = self.reel()
        lines = [debugreel.card_lines(i, got, RATE) for i in range(3)]
        self.assertEqual(lines[0][0], "Debug reel at G, not the edition  \u2014  clip 1 of 3")
        self.assertEqual(lines[0][2], "Drive (2011): this clip starts at 0:09:30 in the film")
        self.assertEqual(lines[1][2], "Pulp Fiction (1994): this clip starts at 0:22:50 in the film")
        self.assertEqual(lines[2][2], "Pulp Fiction (1994): the reel now leaves out 15 min 40 s of the film "
                                      "and resumes at 0:39:30")

    def test_films_that_cannot_share_a_reel_are_refused(self):
        a = {"rate": "24000/1001", "pq": True, "tier": "G"}
        self.assertIsNone(debugreel.together([a, dict(a)]))
        self.assertIn("frame rate", debugreel.together([a, dict(a, rate="25/1")]))
        self.assertIn("HDR", debugreel.together([a, dict(a, pq=False)]))
        self.assertIn("level", debugreel.together([a, dict(a, tier="PG")]))

    def test_a_film_of_another_shape_is_fitted_and_never_stretched(self):
        graph = debugreel.clip_filter((1920, 800), 240, 84, None, RATE, fit=True)
        self.assertIn("scale=1920:800:flags=bicubic:force_original_aspect_ratio=decrease,"
                      "pad=1920:800:(ow-iw)/2:(oh-ih)/2,format=yuv420p10le,trim=end_frame=240", graph)

    def test_the_times_to_look_and_listen_at_are_the_reel_s_own(self):
        got = self.reel()
        marks = [(0.0, 3.5, 93.5), (93.5, 97.0, 157.0), (157.0, 160.5, 220.5)]
        text = debugreel.times_text(got, marks, RATE)
        self.assertEqual(text.splitlines()[:3],
                         ["Drive (2011)", "  0:00:33  Graphic Violence: black screen, sound kept, for 40 s at 0:10:00 "
                                          "in the film (a)", "Pulp Fiction (1994)"])
        self.assertIn("  0:02:07  ", text)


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
                         "This clip starts at 0:09:30 in the film")

    def test_a_later_card_says_how_much_film_the_reel_left_out(self):
        self.assertEqual(debugreel.card_lines(1, self.reel(), RATE)[2],
                         "The reel now leaves out 11 min 50 s of the film and resumes "
                         "at 0:22:50")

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

    def test_a_long_line_goes_on_in_the_next_one(self):
        """The caption worker shrinks a line until it fits: a long mute's line was too small to read."""
        long = 'muted "%s" (a made voice says "%s"): heard, and on VidAngel\'s list, at 0:22:01 in the film' % (
            " ".join(["seven"] * 12), " ".join(["words"] * 12))
        got = debugreel.wrapped(["short", long, "last"], (1920, 800))
        self.assertEqual((got[0], got[-1]), ("short", "last"))
        self.assertEqual(" ".join(got[1:-1]), long)
        self.assertEqual(len(got), 4)
        self.assertLess(abs(len(got[1]) - len(got[2])), 12, "two halves, not a line and a word")

    def test_and_every_line_is_drawn_at_the_cards_own_size(self):
        import pass2
        long = "muted stretch (the background goes on): %s, at 0:31:36 in the film (m0017)" % debugreel.WHY["stretch"]
        for height, rows in ((800, 2), (1080, 2)):
            lines, size = debugreel.wrapped([long], (1920, height)), int(round(height * debugreel.CARD_FONT))
            with tempfile.TemporaryDirectory() as d:
                drawn, why = pass2.draw_captions(dict(("t%d" % i, t) for i, t in enumerate(lines)),
                                                 (1920, height, 0, 0), d, size=size)
            if why:
                self.skipTest(why)
            self.assertEqual([v[3] for v in drawn.values()], [size] * rows)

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
        cmd = self.carded(encoder="hevc_videotoolbox")
        self.assertLess(cmd.index("-ss"), cmd.index("/e.mkv"), "seek on the input: frame-exact")
        self.assertEqual(cmd[cmd.index("/e.mkv") - 1], "-i")
        graph = cmd[cmd.index("-filter_complex") + 1]
        self.assertIn("scale=1920:800:flags=bicubic", graph)
        self.assertNotIn("-vf", cmd)

    def test_a_part_is_never_made_without_its_card(self):
        with self.assertRaises(ValueError):
            debugreel.build_clip_command("/e.mkv", self.CLIP, RATE, "/o.hevc", "libx265", True,
                                         size=(1920, 800))

    def test_no_text_is_ever_drawn_by_ffmpeg(self):
        """CLAUDE.md: Homebrew's ffmpeg has no drawtext. The labels are a subtitle track."""
        for enc in ("hevc_videotoolbox", "libx265"):
            cmd = self.carded(encoder=enc)
            self.assertNotIn("drawtext", " ".join(cmd))
            self.assertNotIn("subtitles=", " ".join(cmd))

    def test_the_first_clip_of_a_film_has_no_seek_and_drops_no_sound(self):
        cmd = debugreel.build_clip_command("/e.mkv", {"start_frame": 0, "end_frame": 48}, RATE,
                                           "/o.hevc", "libx265", False, size=(1920, 800),
                                           card=self.CARD, sound=self.SOUND, sound_out="/o.wav")
        self.assertNotIn("-ss", cmd)
        self.assertNotIn("atrim=start=", cmd[cmd.index("-filter_complex") + 1])

    def test_an_hdr_edition_stays_hdr_and_ten_bit_and_never_asks_for_dolby_vision(self):
        for enc in ("hevc_videotoolbox", "libx265"):
            args = debugreel.video_args(enc, True)
            self.assertIn("smpte2084", " ".join(args))
            self.assertIn("10", args[args.index("-pix_fmt") + 1])
            self.assertNotIn("dolbyvision", " ".join(args))
        self.assertNotIn("smpte2084", " ".join(debugreel.video_args("libx265", False)))

    CARD = {"path": "/c.yuv", "frames": 84}
    SOUND = {"layout": "5.1", "rate": 48000}

    def test_the_backend_s_graphics_card_can_encode_it(self):
        """Three reels of forty minutes each: the processor there needs about as long as they last."""
        self.assertIn("hevc_nvenc", self.carded(encoder="hevc_nvenc"))
        args = " ".join(debugreel.video_args("hevc_nvenc", True))
        for want in ("-c:v hevc_nvenc", "-profile:v main10", "-pix_fmt p010le", "-color_trc smpte2084"):
            self.assertIn(want, args)
        self.assertNotIn("smpte2084", " ".join(debugreel.video_args("hevc_nvenc", False)))

    def carded(self, encoder="libx265", **kw):
        args = dict(ffmpeg="ffmpeg", size=(1920, 800), card=self.CARD, sound=self.SOUND,
                    sound_out="/o.wav")
        args.update(kw)
        return debugreel.build_clip_command("/e.mkv", self.CLIP, RATE, "/o.hevc", encoder, True,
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

    def test_a_part_is_two_files_a_bare_picture_and_its_sound_as_pcm(self):
        """Live-caught 2026-12-27 (user: "at 4 minutes the audio isn't aligned anymore", then
        "after pause unpause it isn't out of sync"): every part had its own E-AC3 encode and
        the muxer that joined them left a hole in the sound and a stalled frame at each join."""
        cmd = self.carded()
        self.assertEqual(cmd[cmd.index("/o.hevc") - 2:cmd.index("/o.hevc")], ["-f", "hevc"])
        self.assertLess(cmd.index("[v]"), cmd.index("/o.hevc"))
        self.assertLess(cmd.index("/o.hevc"), cmd.index("[a]"))
        self.assertEqual(cmd[-1], "/o.wav")
        self.assertEqual(cmd[cmd.index("-c:a") + 1], "pcm_s24le")
        self.assertNotIn("eac3", cmd)
        self.assertNotIn("-tag:v", self.carded(encoder="hevc_videotoolbox"))

    def test_a_parts_sound_is_exactly_as_long_as_its_picture(self):
        """Padded where the edition runs out, cut where it runs over: parts are joined sample
        for sample, and one a sample short would move every part after it."""
        graph = debugreel.clip_filter((1920, 800), 240, 84, self.SOUND, "24000/1001")
        self.assertIn("apad=whole_len=480480,atrim=end_sample=480480,", graph)
        self.assertEqual(debugreel.part_samples(240, 84, self.SOUND, "24000/1001"),
                         168168 + 480480)
        self.assertEqual(debugreel.part_samples(240, 84, self.SOUND, "24000/1001"),
                         (240 + 84) * 2002)

    def test_the_sound_read_before_the_clips_first_frame_is_dropped(self):
        """A seek aims half a frame early; the picture starts on the frame, the sound at the
        seek. MEASURED on a clip with a flash and a click on one frame: with the half frame
        dropped they land 5 ms apart in the reel (the encoder's lead-in) at every join."""
        cmd = self.carded()
        graph = cmd[cmd.index("-filter_complex") + 1]
        half = 0.5 / 24.0                                       # RATE here is 24/1
        self.assertIn("atrim=start=%.6f,asetpts=PTS-STARTPTS,apad" % half, graph)
        self.assertNotIn("atrim=start=", debugreel.clip_filter((1920, 800), 240, 84, self.SOUND,
                                                               "24000/1001"))

    def test_an_hdr_part_says_so_on_its_frames(self):
        """Live-caught 2026-12-27: the card is raw video with no colour of its own, the joined
        stream took its silence, and VideoToolbox wrote a reel with no transfer or primaries."""
        graph = self.carded()[self.carded().index("-filter_complex") + 1]
        self.assertIn("concat=n=2:v=1:a=0,setparams=color_primaries=bt2020:color_trc=smpte2084:"
                      "colorspace=bt2020nc:range=tv[v]", graph)
        sdr = debugreel.build_clip_command("/e.mkv", self.CLIP, RATE, "/o.hevc", "libx265", False,
                                           ffmpeg="ffmpeg", size=(1920, 800), card=self.CARD,
                                           sound=self.SOUND, sound_out="/o.wav")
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

    def test_the_joined_picture_is_stamped_at_the_frame_rate_never_appended(self):
        """MEASURED 2026-12-27: `a.mkv + b.mkv` left a stalled frame at every join."""
        cmd = debugreel.build_join_command(["/p.hevc", "/q.hevc"], "/j.mkv", RATE, mkvmerge="mkvmerge")
        self.assertEqual(cmd[cmd.index("-o") + 1], "/j.mkv")
        self.assertEqual(cmd[cmd.index("--default-duration") + 1], "0:24/1fps")
        self.assertEqual(cmd[-4:], ["(", "/p.hevc", "/q.hevc", ")"])       # one picture, never a second copy of it on the disk
        self.assertNotIn("+", cmd)
        self.assertNotIn("--chapters", cmd)
        film = debugreel.build_join_command(["/p.hevc"], "/j.mkv", "24000/1001")
        self.assertEqual(film[film.index("--default-duration") + 1], "0:24000/1001fps")

    @unittest.skipUnless(os.path.exists(debugreel.FFMPEG) and os.path.exists(debugreel.MKVMERGE), "ffmpeg and mkvmerge")
    def test_the_clips_are_the_same_file_as_one_joined_picture(self):
        with tempfile.TemporaryDirectory() as d:
            clips = [os.path.join(d, "%d.hevc" % i) for i in range(3)]
            for i, c in enumerate(clips):
                subprocess.run([debugreel.FFMPEG, "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=128x72:r=24:d=%d" % (i + 1),
                                "-c:v", "libx265", "-x265-params", "log-level=none:repeat-headers=1", c], check=True)
            whole = os.path.join(d, "whole.hevc")
            with open(whole, "wb") as out:
                for c in clips:
                    with open(c, "rb") as f:
                        out.write(f.read())
            made = []
            for name, given in (("a.mkv", clips), ("b.mkv", [whole])):
                cmd = debugreel.build_join_command(given, os.path.join(d, name), RATE)
                subprocess.run(cmd[:1] + ["--deterministic", "1"] + cmd[1:], check=True, capture_output=True)
                with open(os.path.join(d, name), "rb") as f:
                    made.append(f.read())
            self.assertGreater(len(made[0]), 1000)
            self.assertEqual(made[0], made[1])

    def test_the_sound_is_joined_sample_for_sample_and_encoded_once(self):
        self.assertEqual(debugreel.sound_list_text(["/w/a.wav", "/it's/b.wav"]),
                         "file '/w/a.wav'\nfile '/it'\\''s/b.wav'\n")
        cmd = debugreel.build_sound_command("/w/sound.txt", "/w/sound.eac3", ffmpeg="ffmpeg")
        self.assertEqual(cmd[cmd.index("-f") + 1], "concat")
        self.assertEqual(cmd[cmd.index("-i") + 1], "/w/sound.txt")
        self.assertEqual(cmd[cmd.index("-c:a") + 1], "eac3")
        self.assertEqual(cmd[-1], "/w/sound.eac3")

    def test_the_finished_reel_takes_the_one_sound_track_and_its_language(self):
        cmd = debugreel.build_finish_command("/j.mkv", "/ch.txt", "/l.srt", "/out.mkv",
                                             mkvmerge="mkvmerge", sound="/s.eac3", language="eng")
        at = cmd.index("/s.eac3")
        self.assertLess(cmd.index("/j.mkv"), at)
        self.assertEqual(cmd[at - 2:at], ["--language", "0:eng"])
        self.assertLess(at, cmd.index("/l.srt"))
        for none in (None, "", "und"):
            bare = debugreel.build_finish_command("/j.mkv", "/ch.txt", "/l.srt", "/out.mkv",
                                                  sound="/s.eac3", language=none)
            self.assertEqual(bare[bare.index("/s.eac3") - 1], "/j.mkv")
        silent = debugreel.build_finish_command("/j.mkv", "/ch.txt", "/l.srt", "/out.mkv")
        self.assertNotIn("/s.eac3", silent)

    def test_chapters_and_labels_go_on_the_joined_reel(self):
        cmd = debugreel.build_finish_command("/j.mkv", "/ch.txt", "/l.srt", "/out.mkv",
                                             mkvmerge="mkvmerge")
        self.assertEqual(cmd[cmd.index("-o") + 1], "/out.mkv")
        self.assertEqual(cmd[cmd.index("--chapters") + 1], "/ch.txt")
        self.assertLess(cmd.index("/j.mkv"), cmd.index("/l.srt"))
        self.assertEqual(cmd[-1], "/l.srt")

    STEP = 1001 / 24000.0

    def test_an_unbroken_picture_passes_stamped_in_whole_milliseconds(self):
        times = [round(n * self.STEP, 3) for n in range(2000)]
        self.assertIsNone(debugreel.picture_verdict(times, "24000/1001"))
        self.assertIsNone(debugreel.picture_verdict([0.0], "24000/1001"))

    def test_a_frame_that_stalls_at_a_join_is_refused(self):
        """The second reel: one frame's time too many at each of its 26 joins."""
        times = [round(n * self.STEP, 3) for n in range(600)]
        times = times[:216] + [t + 0.042 for t in times[216:]]
        why = debugreel.picture_verdict(times, "24000/1001")
        self.assertIn("stalls for 42 ms at frame 216", why)
        back = [round(n * self.STEP, 3) for n in range(600)]
        back = back[:216] + [t - 0.042 for t in back[216:]]
        self.assertIn("jumps back", debugreel.picture_verdict(back, "24000/1001"))

    def test_sound_packets_are_read_as_whole_ticks(self):
        doc = {"streams": [{"time_base": "1/1000"}],
               "packets": [{"pts": 32, "duration": 32}, {"pts": 0, "duration": 32},
                           {"pts": "x"}, {"duration": 32}]}
        self.assertEqual(debugreel.sound_spans(doc), [(0.0, 0.032), (0.032, 0.064)])
        cmd = debugreel.build_sound_times_command("/r.mkv", ffprobe="ffprobe")
        self.assertIn("stream=time_base:packet=pts,duration", cmd)
        self.assertEqual(cmd[cmd.index("-select_streams") + 1], "a:0")

    def test_one_unbroken_sound_track_as_long_as_the_picture_passes(self):
        spans = [(n * 0.032, (n + 1) * 0.032) for n in range(1000)]
        self.assertIsNone(debugreel.sound_verdict(spans, 31.99))
        self.assertIsNone(debugreel.sound_verdict(spans, 32.0 - 0.037))

    def test_a_hole_in_the_sound_is_refused(self):
        """What the second reel had at every join: 14 to 82 ms, 1.08 s by its end."""
        spans = [(n * 0.032, (n + 1) * 0.032) for n in range(1000)]
        holed = spans[:300] + [(a + 0.036, b + 0.036) for a, b in spans[300:]]
        self.assertIn("has a hole of 36 ms at 0:00:09", debugreel.sound_verdict(holed, 32.036))
        over = spans[:300] + [(a - 0.02, b - 0.02) for a, b in spans[300:]]
        self.assertIn("doubles back", debugreel.sound_verdict(over, 31.98))

    def test_sound_that_stops_short_of_the_picture_or_cannot_be_read_is_refused(self):
        spans = [(n * 0.032, (n + 1) * 0.032) for n in range(1000)]
        self.assertIn("ends at 32.000 s and its picture at 33.000 s",
                      debugreel.sound_verdict(spans, 33.0))
        self.assertIn("cannot be read", debugreel.sound_verdict([], 33.0))

    def test_the_times_are_asked_for_as_whole_ticks(self):
        cmd = debugreel.build_times_command("/j.mkv", ffprobe="ffprobe")
        self.assertIn("stream=time_base:packet=pts", cmd)
        self.assertNotIn("pts_time", " ".join(cmd))


if __name__ == "__main__":
    unittest.main()
