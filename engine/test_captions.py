"""The caption on the box. Verified on pixels 2026-09-23: 96.9% black with 1.7% white text, appearing
and disappearing on exactly the intended frames."""

import unittest

import captions


class TextSourceTests(unittest.TestCase):
    def test_a_written_caption_wins_verbatim(self):
        """Only a human who has seen the scene can say what happened in it."""
        m = {"category": "nudity", "decision": "black_box",
             "caption": "Hank finds the letter and burns it"}
        text, source = captions.caption_for(m)
        self.assertEqual(text, "Hank finds the letter and burns it")
        self.assertEqual(source, "written")

    def test_the_fallback_says_what_was_removed_not_what_happened(self):
        """A line that looks like an explanation and is not is worse than one that plainly admits to
        being an edit."""
        text, source = captions.caption_for({"category": "nudity", "decision": "black_box"})
        self.assertEqual(text, "Nudity covered")
        self.assertEqual(source, "mechanical")

    def test_a_blackout_says_the_picture_went(self):
        text, _s = captions.caption_for({"category": "violence", "decision": "blackout"})
        self.assertIn("picture blacked out", text)

    def test_audio_removal_is_named_too(self):
        """The request was explicit: say whether it was blocked via video, audio, or both."""
        text, _s = captions.caption_for({"category": "violence", "decision": "blackout"}, 2.4)
        self.assertIn("sound muted", text)

    def test_a_language_moment_says_muted(self):
        text, _s = captions.caption_for({"category": "language", "decision": "mute"})
        self.assertEqual(text, "language muted")

    def test_categories_read_as_words_not_label_names(self):
        """A viewer is not reading FEMALE_BREAST_EXPOSED."""
        text, _s = captions.caption_for({"category": "sexual", "decision": "blackout"})
        self.assertIn("sex scene", text)
        self.assertNotIn("_", text)

    def test_an_empty_written_caption_falls_back(self):
        text, source = captions.caption_for({"category": "nudity", "decision": "black_box",
                                             "caption": "   "})
        self.assertEqual(source, "mechanical")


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
        cmds = captions.commands_for(0, {"category": "nudity", "decision": "black_box"},
                                     (100, 200, 800, 300), 2160)
        keys = [k for k, _v in cmds]
        self.assertIn("drawtext@t0 text", keys)
        self.assertIn("drawtext@t0 alpha", keys)
        self.assertIn("drawtext@t0 x", keys)

    def test_the_caption_hides_with_its_box(self):
        self.assertEqual(captions.hide_commands(0), [("drawtext@t0 alpha", "0")])

    def test_a_font_is_actually_present_on_this_machine(self):
        self.assertIsNotNone(captions.font_path())


if __name__ == "__main__":
    unittest.main()
