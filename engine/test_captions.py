"""The caption on the box. Verified on pixels 2026-09-23: 96.9% black with 1.7% white text, appearing
and disappearing on exactly the intended frames."""

import unittest

import captions


class TextSourceTests(unittest.TestCase):
    def test_a_written_caption_wins_verbatim(self):
        """Only a human who has seen the scene can say what happened in it."""
        m = {"category": "nudity", "decision": "blackout",
             "caption": "Hank finds the letter and burns it"}
        text, source = captions.caption_for(m)
        self.assertEqual(text, "Hank finds the letter and burns it")
        self.assertEqual(source, "written")

    def test_it_says_what_is_under_the_box_in_plain_words(self):
        text, source = captions.caption_for(
            {"category": "nudity", "decision": "blackout", "label": "FEMALE_BREAST_EXPOSED"})
        self.assertEqual(text, "Bare chest — picture blacked out")
        muted, _ = captions.caption_for(
            {"category": "nudity", "decision": "blackout+mute", "label": "FEMALE_BREAST_EXPOSED"})
        self.assertEqual(muted, "Bare chest — picture blacked out, sound muted")
        self.assertEqual(source, "composed")

    def test_a_blackout_says_the_picture_went(self):
        text, _s = captions.caption_for({"category": "violence", "decision": "blackout",
                                         "label": "gore"})
        self.assertIn("picture blacked out", text)

    def test_the_muted_thing_is_NAMED_not_just_counted(self):
        """Naming it is what lets somebody tell an edit from a fault in their own system."""
        text, _s = captions.caption_for({"category": "violence", "decision": "blackout",
                                         "label": "gore"}, 2.4, ["Gunshot"])
        self.assertIn("gunshot muted", text)
        self.assertNotIn("2s of sound", text)

    def test_an_unnamed_mute_falls_back_to_a_duration(self):
        text, _s = captions.caption_for({"category": "sexual", "decision": "blackout",
                                         "label": "sexual_act"}, 18.0)
        self.assertIn("18s of sound muted", text)

    def test_a_language_mute_NEVER_PRINTS_THE_WORD(self):
        """Putting the swearword on screen in white text defeats the entire point of muting it, and
        is the one caption mistake that would be worse than no caption at all."""
        text, _s = captions.caption_for({"category": "language", "decision": "mute",
                                         "label": "profanity", "text": "damn"})
        self.assertNotIn("damn", text.lower())
        self.assertEqual(text, "A word muted")

    def test_several_labels_collapse_to_the_most_revealing_one(self):
        """An inventory is not what anybody reads off a black box in the two seconds they have."""
        text, _s = captions.caption_for(
            {"category": "nudity", "decision": "blackout", "label": "FEMALE_BREAST_EXPOSED",
             "also": ["FEMALE_GENITALIA_EXPOSED", "BELLY_EXPOSED"]})
        self.assertIn("full nudity", text.lower())
        self.assertNotIn("bare chest", text.lower())

    def test_the_people_count_comes_from_moments_sharing_the_shot(self):
        text, _s = captions.caption_for(
            {"category": "nudity", "decision": "blackout", "label": "FEMALE_BREAST_EXPOSED"},
            peers_in_shot=2)
        self.assertTrue(text.startswith("Two people,"))

    def test_the_count_is_omitted_where_it_reads_badly(self):
        """"Two people, a sex scene" is worse English than no count, and for a fight the number of
        people is not why the picture went black."""
        for cat, label in (("sexual", "sexual_act"), ("violence", "fighting")):
            text, _s = captions.caption_for({"category": cat, "decision": "blackout",
                                             "label": label}, peers_in_shot=3)
            self.assertNotIn("three people", text.lower())

    def test_no_label_name_ever_reaches_the_screen(self):
        """A viewer is not reading FEMALE_BREAST_EXPOSED."""
        for label in ("FEMALE_BREAST_EXPOSED", "BUTTOCKS_EXPOSED", "MALE_GENITALIA_EXPOSED"):
            text, _s = captions.caption_for({"category": "nudity", "decision": "blackout",
                                             "label": label})
            self.assertNotIn("_", text)
            self.assertEqual(text, text.replace(label, ""))

    def test_peers_in_shot_counts_only_visual_moments(self):
        ms = [{"shot_id": 4, "category": "nudity"}, {"shot_id": 4, "category": "nudity"},
              {"shot_id": 4, "category": "language"}, {"shot_id": 9, "category": "nudity"}]
        self.assertEqual(captions.peers_in_shot({"shot_id": 4}, ms), 2)

    def test_a_moment_with_no_shot_counts_as_one(self):
        self.assertEqual(captions.peers_in_shot({"shot_id": None}, []), 1)

    def test_a_written_caption_still_wins(self):
        text, source = captions.caption_for(
            {"category": "nudity", "decision": "blackout", "label": "FEMALE_BREAST_EXPOSED",
             "caption": "Hank finds the letter"})
        self.assertEqual(source, "written")
        self.assertEqual(text, "Hank finds the letter")

    def test_an_empty_written_caption_falls_back(self):
        text, source = captions.caption_for({"category": "nudity", "decision": "blackout",
                                             "label": "FEMALE_BREAST_EXPOSED", "caption": "   "})
        self.assertEqual(source, "composed")


class CharacterTests(unittest.TestCase):
    """Identifying who is under the box. Measured: ArcFace with 5-point alignment scored 0.511 mean
    against a film's own Plex cast and 0.139 against a foreign cast, 84% of faces clearing both the
    floor and the margin."""

    M = {"category": "nudity", "decision": "blackout", "label": "FEMALE_BREAST_EXPOSED"}

    def test_the_character_leads_the_caption(self):
        text, _s = captions.caption_for(self.M, character="Lucy Whitmore")
        self.assertTrue(text.startswith("Lucy Whitmore — "))
        self.assertIn("bare chest, picture blacked out", text)

    def test_naming_somebody_replaces_counting_them(self):
        """"Two people, Lucy Whitmore, bare chest covered" is worse English than either alone, and
        naming is strictly more informative than counting."""
        text, _s = captions.caption_for(self.M, peers_in_shot=2, character="Lucy Whitmore")
        self.assertNotIn("Two people", text)
        self.assertTrue(text.startswith("Lucy Whitmore"))

    def test_only_one_em_dash_per_caption(self):
        text, _s = captions.caption_for(
            {"category": "nudity", "decision": "blackout", "label": "FEMALE_GENITALIA_EXPOSED"},
            character="Lucy Whitmore")
        self.assertEqual(text.count("—"), 1)
        self.assertIn(", picture blacked out", text)

    def test_without_a_name_the_dash_stays_where_it_was(self):
        text, _s = captions.caption_for({"category": "violence", "decision": "blackout",
                                         "label": "gore"})
        self.assertIn("— picture blacked out", text)

    def test_the_muted_event_still_appears_alongside_a_name(self):
        text, _s = captions.caption_for({"category": "violence", "decision": "blackout",
                                         "label": "gore"}, 2.4, ["Gunshot"], 1, "Henry Roth")
        self.assertIn("Henry Roth", text)
        self.assertIn("gunshot muted", text)

    def test_a_character_on_the_moment_is_used_when_none_is_passed(self):
        m = dict(self.M, character="Ula")
        text, _s = captions.caption_for(m)
        self.assertTrue(text.startswith("Ula — "))

    def test_no_character_changes_nothing(self):
        a, _s = captions.caption_for(self.M)
        b, _s2 = captions.caption_for(self.M, character=None)
        c, _s3 = captions.caption_for(self.M, character="   ")
        self.assertEqual(a, b)
        self.assertEqual(a, c)


class FontTests(unittest.TestCase):
    def test_a_font_is_actually_present_on_this_machine(self):
        self.assertIsNotNone(captions.font_path())

    def test_no_font_is_none_not_a_guess(self):
        self.assertIsNone(captions.font_path(("/nonexistent/a.ttf",)))


class VidAngelWordingTests(unittest.TestCase):
    """A moment made from VidAngel's list carries the heading as its label. Until 2026-12-27
    every heading fell through to its shelf, so a kiss was captioned "Nudity"."""

    def _say(self, category, label, decision):
        return captions.caption_for({"id": "m", "category": category, "label": label,
                                     "decision": decision, "shot_id": None})[0]

    def test_each_heading_says_what_vidangel_filed_it_under(self):
        self.assertEqual(self._say("nudity", "Kissing", "blackout"),
                         "Kissing \u2014 picture blacked out")
        self.assertEqual(self._say("nudity", "Sex", "blackout+mute"),
                         "A sex scene \u2014 picture blacked out, sound muted")
        self.assertEqual(self._say("violence", "Gore", "blackout"),
                         "Gore \u2014 picture blacked out")
        self.assertEqual(self._say("violence", "Non-graphic Violence", "blackout"),
                         "Violence \u2014 picture blacked out")
        self.assertEqual(self._say("violence", "Medical & Body Process", "blackout+mute"),
                         "A medical or bodily scene \u2014 picture blacked out, sound muted")

    def test_a_word_heading_that_takes_the_picture_is_not_called_onscreen(self):
        self.assertEqual(self._say("onscreen", "Profanity", "blackout+mute"),
                         "Profanity on screen \u2014 picture blacked out, sound muted")
        # and a heading nobody has worded yet still reads as English
        self.assertEqual(self._say("onscreen", "Something New", "blackout+mute"),
                         "Language on screen \u2014 picture blacked out, sound muted")

    def test_every_heading_the_engine_maps_has_words(self):
        import vidangel
        scene_roots = [r for r, cat in vidangel.ROOT_MAP.items()
                       if r not in ("Language", "Nudity", "Violence")]
        for root in scene_roots:
            self.assertIn(root, captions.VIDANGEL_WORDS, root)

    def test_a_vidangel_scene_never_counts_people(self):
        """The count was evidence when a moment was one detected person. A VidAngel scene is a
        tag, and it carries no shot, so nothing is counted."""
        moments = [{"id": "a", "category": "nudity", "label": "Sex", "decision": "blackout",
                    "shot_id": None},
                   {"id": "b", "category": "nudity", "label": "Sex", "decision": "blackout",
                    "shot_id": None}]
        self.assertEqual(captions.peers_in_shot(moments[0], moments), 1)


class LinesTests(unittest.TestCase):
    MOMENTS = [{"id": "a", "category": "nudity", "label": "Sex", "decision": "blackout",
                "shot_id": None},
               {"id": "b", "category": "violence", "label": "Gore", "decision": "blackout+mute",
                "shot_id": None}]

    def test_one_line_per_black_screen_keyed_by_moment(self):
        tracks = [{"id": "a"}, {"id": "b"}, {"id": "gone"}]
        got = captions.lines_for(tracks, self.MOMENTS)
        self.assertEqual(sorted(got), ["a", "b"])
        self.assertIn("sound muted", got["b"])
        self.assertNotIn("sound muted", got["a"])

    def test_a_written_caption_wins(self):
        m = dict(self.MOMENTS[0], caption="The proposal scene")
        self.assertEqual(captions.lines_for([{"id": "a"}], [m]), {"a": "The proposal scene"})

    def test_the_worker_draws_each_sentence_once_at_the_pictures_size(self):
        texts = {"a": "One", "b": "One", "c": "Two"}
        spec = captions.worker_spec(texts, "/f.ttf", (3840, 2160, 0, 0), "/d")
        self.assertEqual([i["text"] for i in spec["items"]], ["One", "Two"])
        self.assertEqual(spec["size"], 54)
        self.assertEqual(spec["max_width"], 3840 - 2 * 24)
        self.assertEqual(spec["font"], "/f.ttf")


    def test_text_that_is_not_a_caption_can_be_drawn_at_its_own_size(self):
        """The debug reel's cards (debugreel.make_cards): smaller than a caption so six lines
        fit, and still no wider than the picture less its padding."""
        usual = captions.worker_spec({"a": "x"}, "/f.ttf", (1920, 800, 0, 0), "/d")
        card = captions.worker_spec({"a": "x"}, "/f.ttf", (1920, 800, 0, 0), "/d", size=29)
        self.assertEqual(usual["size"], captions.base_size(800))
        self.assertEqual(card["size"], 29)
        self.assertEqual(card["max_width"], 1920 - 2 * int(round(29 * captions.PAD_EM)))
        self.assertEqual(captions.worker_spec({"a": "x"}, "/f.ttf", (1920, 800, 0, 0), "/d",
                                              size=None)["size"], usual["size"])

    def test_the_size_follows_the_picture_with_a_floor(self):
        self.assertEqual(captions.base_size(2160), 54)
        self.assertEqual(captions.base_size(1080), 27)
        self.assertEqual(captions.base_size(240), captions.MIN_FONT)


class PlacementTests(unittest.TestCase):
    DRAWN = {"One": (1000, 70, 54), "Two": (500, 70, 54)}

    def test_a_line_is_centred_across_the_top_of_the_picture(self):
        got = captions.layout(("a",), {"a": "One"}, self.DRAWN, (3840, 2160, 0, 0))
        self.assertEqual(got, [("One", (3840 - 1000) // 2, 24)])

    def test_on_a_letterboxed_film_it_sits_inside_the_image_not_the_bar(self):
        got = captions.layout(("a",), {"a": "One"}, self.DRAWN, (3840, 1600, 0, 280))
        self.assertEqual(got[0][2], 280 + int(round(40 * captions.PAD_EM)))

    def test_two_filters_on_one_frame_stack_and_do_not_overprint(self):
        """Both used to be drawn at the same place, one on top of the other."""
        got = captions.layout(("a", "b"), {"a": "One", "b": "Two"}, self.DRAWN,
                              (3840, 2160, 0, 0))
        self.assertEqual([t for t, _x, _y in got], ["One", "Two"])
        self.assertGreaterEqual(got[1][2], got[0][2] + 70)

    def test_the_same_sentence_twice_is_one_line(self):
        got = captions.layout(("a", "b"), {"a": "One", "b": "One"}, self.DRAWN,
                              (3840, 2160, 0, 0))
        self.assertEqual(len(got), 1)

    def test_a_line_the_worker_did_not_draw_is_left_out(self):
        self.assertEqual(captions.layout(("a",), {"a": "Three"}, self.DRAWN,
                                         (3840, 2160, 0, 0)), [])

    def test_a_line_wider_than_the_picture_starts_at_its_edge(self):
        got = captions.layout(("a",), {"a": "One"}, {"One": (5000, 70, 14)}, (3840, 2160, 0, 0))
        self.assertEqual(got[0][1], 0)

    def test_the_digest_moves_with_the_words_and_the_brightness(self):
        a = captions.digest({"a": "One"}, 573)
        self.assertEqual(a, captions.digest({"a": "One"}, 573))
        self.assertNotEqual(a, captions.digest({"a": "Two"}, 573))
        self.assertNotEqual(a, captions.digest({"a": "One"}, 940))


if __name__ == "__main__":
    unittest.main()
