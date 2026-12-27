#!/usr/bin/python3
"""Tests for engine/dialogue.py — black screen with the sound on or off (2026-12-27)."""
import unittest

import dialogue

RATE = "24000/1001"


def _cue(a, b, text, track="s1_sdh"):
    return {"track": track, "role": "sdh", "start_cs": a * 100, "end_cs": b * 100, "text": text}


def _w(t, text, prob=0.9):
    return {"start_cs": t * 100, "end_cs": t * 100 + 30, "text": text, "prob": prob}


class SplitCueTests(unittest.TestCase):
    def test_a_speaker_label_is_not_a_sound_and_the_line_is_speech(self):
        self.assertEqual(dialogue.split_cue("[man] You're not dead\n- Who's that?"),
                         ("You're not dead Who's that?", ["man"]))
        self.assertEqual(dialogue.split_cue("JOHN: Get in the car."), ("Get in the car.", []))

    def test_a_sound_and_a_song_are_not_speech(self):
        self.assertEqual(dialogue.split_cue("[woman moaning]"), ("", ["woman moaning"]))
        self.assertEqual(dialogue.split_cue("(Distant police sirens)")[0], "")
        self.assertEqual(dialogue.split_cue("\u266a Ooh baby baby \u266a")[0], "")
        self.assertEqual(dialogue.split_cue(None), ("", []))


class ReadingTests(unittest.TestCase):
    def test_lines_during_the_moment_mean_a_black_screen(self):
        r = dialogue.reading(100, 130, "violence",
                             [_cue(105, 108, "Put the gun down, Frank."), _cue(300, 303, "Later.")],
                             [])
        self.assertEqual((r["speech_words"], r["source"]), (5, "subtitles"))
        self.assertEqual(dialogue.method(r), "blackout")
        self.assertIn("Black screen", dialogue.why(r))

    def test_nobody_speaking_means_the_sound_goes_too(self):
        """Nothing is ever skipped (Adam: "it should just be muted fully and blacked out, or just
        blacked out"): where no line would be lost, the black screen is also silent."""
        r = dialogue.reading(100, 130, "violence", [_cue(105, 108, "[gunshot]\n(screaming)")], [])
        self.assertEqual(dialogue.method(r), "blackout+mute")
        self.assertIn("nobody speaks", dialogue.why(r))

    def test_a_moans_caption_mutes_even_when_someone_also_speaks(self):
        """Adam: "if the subtitle says 'moans' ..." — the sound is the content, so it goes."""
        r = dialogue.reading(100, 130, "nudity",
                             [_cue(104, 106, "[both moaning]"),
                              _cue(110, 114, "I love you. I always have, you know that.")], [])
        self.assertEqual(r["sexual_sounds"], ["both moaning"])
        self.assertEqual(dialogue.method(r), "blackout+mute")
        self.assertIn("moaning", dialogue.why(r))

    def test_ambiguous_sounds_count_only_inside_a_sex_scene(self):
        cues = [_cue(104, 106, "[panting]"), _cue(110, 114, "Stay down. Stay down, I said.")]
        self.assertEqual(dialogue.method(dialogue.reading(100, 130, "violence", cues, [])),
                         "blackout")                              # a fight: effort, and lines
        self.assertEqual(dialogue.method(dialogue.reading(100, 130, "nudity", cues, [])), "blackout+mute")
        moan = [_cue(104, 106, "[man moans in pain]"), _cue(110, 114, "Stay down, I said so.")]
        self.assertEqual(dialogue.method(dialogue.reading(100, 130, "violence", moan, [])), "blackout+mute")

    def test_two_tracks_carrying_the_same_line_count_it_once(self):
        cues = [_cue(105, 107, "Hello there.", "s1_full"), _cue(105, 107, "Hello there.", "s2_sdh")]
        r = dialogue.reading(100, 130, "violence", cues, [])
        self.assertEqual(r["speech_words"], 2)
        self.assertEqual(dialogue.method(r), "blackout+mute")               # two words: a stray, not a line

    def test_a_film_with_no_subtitles_is_read_from_its_transcript(self):
        words = [_w(101, "We"), _w(102, "have"), _w(103, "to"), _w(104, "go"), _w(400, "later")]
        r = dialogue.reading(100, 130, "violence", [], words)
        self.assertEqual((r["speech_words"], r["source"]), (4, "transcript"))
        self.assertEqual(dialogue.method(r), "blackout")

    def test_noises_and_guessed_words_are_not_speech(self):
        words = [_w(101, "Oh"), _w(102, "ah,"), _w(103, "Mmm"), _w(104, "yes"),
                 _w(105, "table", prob=0.1), _w(106, "chair", prob=0.2)]
        r = dialogue.reading(100, 130, "nudity", [], words)
        self.assertEqual((r["speech_words"], r["noises"]), (0, 4))
        self.assertEqual(dialogue.method(r), "blackout+mute")

    def test_garbage_is_total(self):
        self.assertEqual(dialogue.method(None), "blackout+mute")
        self.assertEqual(dialogue.reading("x", None, None, ["c", {}], [None, {"start_cs": "q"}])
                         ["speech_words"], 0)
        self.assertEqual(dialogue.reading(10, 5, "nudity", [], [])["speech_words"], 0)
        self.assertIn("muted", dialogue.why(None))


class AnnotateTests(unittest.TestCase):
    def test_picture_moments_open_with_the_treatment_their_lines_call_for(self):
        ms = [{"category": "violence", "start_frame": 2400, "end_frame": 3100,
               "suggested_decision": "blackout+mute"},
              {"category": "nudity", "start_frame": 24000, "end_frame": 24500,
               "suggested_decision": "blackout"},
              {"category": "language", "start_frame": 2500, "end_frame": 2520,
               "suggested_decision": "mute"},
              {"category": "nudity", "start_frame": 2400, "end_frame": 3100,
               "suggested_decision": "doesnt_count"}]
        cues = [_cue(105, 109, "Nobody move. This is a robbery.")]
        st = dialogue.annotate(ms, RATE, cues, [])
        self.assertEqual([m["suggested_decision"] for m in ms],
                         ["blackout", "blackout+mute", "mute", "doesnt_count"])
        self.assertEqual(ms[0]["dialogue"]["method"], "blackout")
        self.assertNotIn("dialogue", ms[2])
        self.assertEqual(st, {"blackout": 2, "blackout+mute": 1})
        self.assertEqual(dialogue.annotate(None, RATE, None, None),
                         {"blackout": 0, "blackout+mute": 0})

    def test_a_word_shown_on_screen_never_opens_with_its_sound_kept(self):
        """Under a word heading the line spoken over the picture is what VidAngel removed, so
        "somebody speaks" is no reason to keep the sound (segmap.ONSCREEN)."""
        ms = [{"category": "onscreen", "start_frame": 2400, "end_frame": 3100,
               "suggested_decision": "blackout+mute"}]
        dialogue.annotate(ms, RATE, [_cue(105, 109, "Nobody move. This is a robbery.")], [])
        self.assertEqual(ms[0]["suggested_decision"], "blackout+mute")


if __name__ == "__main__":
    unittest.main()
