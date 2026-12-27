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


class EscapeTests(unittest.TestCase):
    def test_a_comma_and_semicolon_survive_inside_quotes(self):
        """sendcmd separates commands with commas and ends entries with semicolons. Verified on
        pixels with a caption containing both."""
        out = captions.escape("Nudity covered, and a gunshot muted; picture returns")
        self.assertTrue(out.startswith("'") and out.endswith("'"))
        self.assertIn(", and a gunshot", out)
        self.assertIn("; picture", out)
        self.assertNotIn("\\,", out)

    def test_commas_are_NOT_escaped_because_that_printed_backslashes(self):
        self.assertNotIn("\\", captions.escape("a, b, c"))

    def test_a_quote_is_escaped(self):
        self.assertIn("\\'", captions.escape("it's fine"))

    def test_backslashes_are_escaped_first(self):
        """Or the escape of the quote gets escaped again."""
        self.assertEqual(captions.escape("a\\b"), "'a\\\\b'")

    def test_empty_text_is_still_a_valid_argument(self):
        self.assertEqual(captions.escape(""), "''")
        self.assertEqual(captions.escape(None), "''")


class LayoutTests(unittest.TestCase):
    def test_font_scales_with_the_frame(self):
        self.assertEqual(captions.font_size(2160), 54)
        self.assertGreater(captions.font_size(2160), captions.font_size(1080))

    def test_a_caption_never_outgrows_its_own_box(self):
        """Overflowing lands text on the picture, which is the thing the box exists to hide."""
        self.assertLessEqual(captions.font_size(2160, 60), 30)

    def test_there_is_a_floor_so_it_stays_readable(self):
        self.assertGreaterEqual(captions.font_size(2160, 2), captions.MIN_FONT)

    def test_it_centres_on_the_box_using_drawtexts_own_text_width(self):
        """An expression, not a number: the text centres itself whatever its length."""
        x, y = captions.position((400, 300, 900, 500), 54)
        self.assertIn("text_w", x)
        self.assertIn("max(", x)
        self.assertEqual(y, "324")

    def test_a_long_caption_cannot_start_left_of_its_box(self):
        x, _y = captions.position((400, 300, 100, 500), 54)
        self.assertTrue(x.startswith("max(4"))


class ChainTests(unittest.TestCase):
    def test_one_instance_per_slot_hidden_by_alpha(self):
        """Hidden by alpha rather than empty text: an empty-text drawtext still costs a
        measure-and-skip every frame."""
        chain = captions.build_text_chain(3, "/f.ttf", 2160)
        self.assertEqual(chain.count("drawtext@"), 3)
        self.assertEqual(chain.count("alpha=0"), 3)

    def test_no_font_means_no_chain_rather_than_a_broken_graph(self):
        """A missing font is a cosmetic loss, not a reason to fail a render."""
        self.assertEqual(captions.build_text_chain(2, None, 2160), "")

    def test_commands_set_everything_the_caption_needs_at_once(self):
        cmds = captions.commands_for(0, {"category": "nudity", "decision": "blackout"},
                                     (100, 200, 800, 300), 2160)
        keys = [k for k, _v in cmds]
        self.assertIn("drawtext@t0 text", keys)
        self.assertIn("drawtext@t0 alpha", keys)
        self.assertIn("drawtext@t0 x", keys)

    def test_expression_values_are_quoted_because_they_contain_commas(self):
        """The centring expression contains a comma, which is sendcmd's own command separator. The
        graph failed to initialise with "No command specified in interval #0, command #8" — a long
        way from naming a comma."""
        cmds = dict(captions.commands_for(0, {"category": "nudity", "decision": "blackout",
                                              "label": "FEMALE_BREAST_EXPOSED"},
                                          (100, 200, 800, 300), 2160))
        x = cmds["drawtext@t0 x"]
        self.assertTrue(x.startswith("'") and x.endswith("'"), x)
        self.assertIn(",", x)

    def test_the_caption_hides_with_its_box(self):
        self.assertEqual(captions.hide_commands(0), [("drawtext@t0 alpha", "0")])

    def test_a_font_is_actually_present_on_this_machine(self):
        self.assertIsNotNone(captions.font_path())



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


if __name__ == "__main__":
    unittest.main()


class FontSizeIsBuildTimeOnlyTests(unittest.TestCase):
    """Commanding drawtext's `fontsize` to a value other than the one the graph was built with
    SEGFAULTS ffmpeg 8.0. Measured directly 2026-09-24 on this machine: built 20 commanded 20
    renders 273,436 bytes; built 20 commanded 15 exits 139 with a 48-byte file; built 15 with no
    command renders fine. The option carries the `T` commandable flag and looks perfectly
    addressable, which is exactly how it came to be commanded."""

    def test_commands_for_never_emits_a_fontsize(self):
        mom = {"category": "nudity", "label": "FEMALE_BREAST_EXPOSED", "decision": "blackout",
               "severity": 4}
        pairs = captions.commands_for(0, mom, (10, 10, 200, 120), 360)
        self.assertTrue(pairs)
        self.assertEqual([k for k, _v in pairs if "fontsize" in k], [])

    def test_the_chain_carries_a_size_per_slot(self):
        chain = captions.build_text_chain(3, "/System/Library/Fonts/SFNS.ttf", 360,
                                          {0: 12, 1: 30, 2: 18})
        self.assertIn("fontsize=12", chain)
        self.assertIn("fontsize=30", chain)
        self.assertIn("fontsize=18", chain)

    def test_a_slot_with_no_size_falls_back_to_the_frame_default(self):
        chain = captions.build_text_chain(1, "/System/Library/Fonts/SFNS.ttf", 360, {})
        self.assertIn("fontsize=%d" % captions.font_size(360), chain)

    def test_no_font_means_no_chain_rather_than_a_broken_one(self):
        self.assertEqual(captions.build_text_chain(2, None, 360), "")


class CaptionFitsItsBoxTests(unittest.TestCase):
    """Rendered at 640x360 with a 288-px-wide box, "Lucy Whitmore — bare chest covered" ran to
    478 px and spilled a third of its length onto the picture beside the mask — the exact failure
    font_size's docstring already claimed to prevent, never having been rendered to check."""

    TEXT = "Lucy Whitmore — bare chest covered"

    def test_a_long_caption_on_a_narrow_box_is_shrunk(self):
        wide = captions.font_size(360, 144, 900, self.TEXT)
        narrow = captions.font_size(360, 144, 288, self.TEXT)
        self.assertLess(narrow, wide)

    def test_the_estimated_width_fits_inside_the_box(self):
        for box_w in (160, 288, 480, 900):
            size = captions.font_size(360, 144, box_w, self.TEXT)
            pad = 2 * int(round(size * captions.PAD_EM))
            est = len(self.TEXT) * size * captions.GLYPH_EM + pad
            self.assertLessEqual(est, box_w + 1, "overflows a %d px box" % box_w)

    def test_a_short_caption_is_not_shrunk_needlessly(self):
        self.assertEqual(captions.font_size(360, 144, 288, "Bare chest"),
                         captions.font_size(360, 144))

    def test_the_height_cap_still_applies(self):
        self.assertLessEqual(captions.font_size(2160, 40, 4000, "x"), 20)

    def test_it_never_returns_a_size_below_one(self):
        self.assertGreaterEqual(captions.font_size(360, 1, 1, "a very long caption indeed"), 1)
