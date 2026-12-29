#!/usr/bin/python3
"""Tests for engine/dialogue.py — black screen with the sound on or off (2026-12-27)."""
import unittest

import dialogue
import vidangel

RATE = "24000/1001"


def _cue(a, b, text, track="s1_sdh"):
    return {"track": track, "role": "sdh", "start_cs": a * 100, "end_cs": b * 100, "text": text}


def _w(t, text, prob=0.9):
    return {"start_cs": t * 100, "end_cs": t * 100 + 30, "text": text, "prob": prob}


class SplitCueTests(unittest.TestCase):
    def test_a_song_nobody_closed_and_a_name_with_a_number_are_not_speech(self):
        """Three words of either kept the sound of a scene on that nobody speaks in."""
        for text in ("\u266a I drove all night\nTo get to you", "\u266a I drove\n\u266a All night", "To get to you \u266a"):
            self.assertEqual(dialogue.split_cue(text), ("", []), text)
        self.assertEqual(dialogue.split_cue("- MAN 1: Sit down.\n- JOS\u00c9: No."), ("Sit down. No.", []))
        self.assertEqual(dialogue.split_cue("\u266a I drove \u266a\n- Who is there?"), ("Who is there?", []))
        self.assertEqual(dialogue.split_cue("We live at #5, they at #6."), ("We live at #5, they at #6.", []))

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
        """Nothing is ever skipped, a moment is black and muted or just black: where no line would be lost, the black screen is also silent."""
        r = dialogue.reading(100, 130, "violence", [_cue(105, 108, "[gunshot]\n(screaming)")], [])
        self.assertEqual(dialogue.method(r), "blackout+mute")
        self.assertIn("nobody speaks", dialogue.why(r))

    def test_a_moans_caption_mutes_even_when_someone_also_speaks(self):
        """A caption that says a sound is sexual: the sound is the content, so it goes."""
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

    def test_a_number_is_speech(self):
        cues = [{"start_cs": 100, "end_cs": 300, "text": "- How old?\n- 17.", "track": "s1"}]
        self.assertEqual(dialogue.reading(0, 10, "violence", cues, [])["speech_words"], 3)
        words = [{"start_cs": 100, "end_cs": 130, "text": "$430,000.", "prob": 0.9}]
        self.assertEqual(dialogue.reading(0, 10, "violence", [], words)["lines"], ["$430,000."])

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


class SceneKindTests(unittest.TestCase):
    """User-dictated 2026-12-27: "sex scenes should have sound muted, and graphic violence
    that's pg-13 level violence and below should not be muted"."""

    SPEECH = {"speech_words": 40, "sexual_sounds": [], "source": "subtitles"}
    SILENT = {"speech_words": 0, "sexual_sounds": [], "source": None}
    SEX = {"category": "nudity", "label": "Sex"}
    NUDITY = {"category": "nudity", "label": "Nudity & Immodesty"}
    KISS = {"category": "nudity", "label": "Kissing"}
    GRAPHIC = {"category": "violence", "label": "Graphic Violence"}
    MILD = {"category": "violence", "label": "Non-graphic Violence"}
    GORE = {"category": "violence", "label": "Gore"}

    def test_a_sex_scene_is_muted_whoever_speaks(self):
        self.assertEqual(dialogue.method(self.SPEECH, self.SEX, "R"), "blackout+mute")
        self.assertEqual(dialogue.method(self.SILENT, self.SEX, "PG-13"), "blackout+mute")
        self.assertEqual(dialogue.method(self.SPEECH, {"category": "sexual"}), "blackout+mute")
        self.assertIn("sex scene", dialogue.why(self.SPEECH, self.SEX, "R"))

    def test_an_assaults_sound_goes_whoever_speaks(self):
        """It has its own label since 2026-12-28 and lost none of its mute by it."""
        import vidangel
        m = {"category": "nudity", "label": vidangel.ASSAULT_LABEL}
        self.assertTrue(dialogue.sex_scene(m))
        self.assertEqual(dialogue.method(self.SPEECH, m, "R"), "blackout+mute")
        self.assertEqual(dialogue.method(self.SPEECH, m, "PG-13"), "blackout+mute")

    def test_a_bare_body_or_a_kiss_is_not_a_sex_scene(self):
        for m in (self.NUDITY, self.KISS):
            self.assertFalse(dialogue.sex_scene(m))
            self.assertEqual(dialogue.method(self.SPEECH, m, "R"), "blackout")
            self.assertEqual(dialogue.method(self.SILENT, m, "R"), "blackout+mute")

    def test_a_gesture_filed_under_sex_is_not_a_sex_scene(self):
        """Live-caught 2026-12-27 on Drive: a raised middle finger in a restaurant
        conversation is filed under VidAngel's Sex heading. Read as a sex scene it lost eight
        seconds of the film's plot to a mute nobody asked for."""
        import vidangel
        m = {"category": "nudity", "label": vidangel.GESTURE_LABEL}
        self.assertFalse(dialogue.sex_scene(m))
        self.assertEqual(dialogue.method(self.SPEECH, m, "R"), "blackout")
        self.assertEqual(dialogue.method(self.SILENT, m, "R"), "blackout+mute")
        self.assertIn("someone is speaking", dialogue.why(self.SPEECH, m, "R"))

    def test_sexual_content_that_is_not_a_scene_keeps_its_talk(self):
        """MEASURED 2026-12-28 on Pulp Fiction: VidAngel's leaf 36 marks a bar that is a
        strip club by day while two men talk in it ("What's up with them clothes?"). Read as
        a sex scene, eighteen seconds of plot were silent. What is heard there still decides:
        a caption that says the sound is sexual mutes it, as in any scene that shows a body."""
        import vidangel
        m = {"category": "nudity", "label": vidangel.CONTENT_LABEL}
        self.assertFalse(dialogue.sex_scene(m))
        self.assertEqual(dialogue.method(self.SPEECH, m, "R"), "blackout")
        self.assertEqual(dialogue.method(self.SILENT, m, "R"), "blackout+mute")
        self.assertEqual(dialogue.method(dict(self.SPEECH, sexual_sounds=True), m, "R"),
                         "blackout+mute")

    def test_violence_in_a_film_rated_pg13_or_below_keeps_its_sound(self):
        for rating in ("PG-13", "PG", "G", "TV-14", "pg-13", " PG-13 "):
            for m in (self.GRAPHIC, self.GORE, self.MILD):
                self.assertEqual(dialogue.method(self.SILENT, m, rating), "blackout", (rating, m))
        self.assertIn("rated PG-13", dialogue.why(self.SILENT, self.GRAPHIC, "PG-13"))

    def test_non_graphic_violence_keeps_its_sound_in_any_film(self):
        for rating in ("R", "NC-17", "TV-MA", "NR", None, ""):
            self.assertEqual(dialogue.method(self.SILENT, self.MILD, rating), "blackout")
        self.assertIn("non-graphic", dialogue.why(self.SILENT, self.MILD, "R"))

    def test_graphic_violence_above_pg13_is_read_off_what_is_said_as_before(self):
        for rating in ("R", "NC-17", "TV-MA", "NR", None, "", "Unrated"):
            for m in (self.GRAPHIC, self.GORE):
                self.assertEqual(dialogue.method(self.SILENT, m, rating), "blackout+mute")
                self.assertEqual(dialogue.method(self.SPEECH, m, rating), "blackout")

    def test_a_pained_moan_does_not_mute_violence_below_the_line(self):
        read = dict(self.SILENT, sexual_sounds=["man moaning"])
        self.assertEqual(dialogue.method(read, self.MILD, "R"), "blackout")
        self.assertEqual(dialogue.method(read, self.GRAPHIC, "PG-13"), "blackout")
        self.assertEqual(dialogue.method(read, self.GRAPHIC, "R"), "blackout+mute")

    def test_the_rating_says_nothing_about_a_scene_that_is_not_violence(self):
        self.assertFalse(dialogue.mild_violence(self.NUDITY, "PG"))
        self.assertFalse(dialogue.mild_violence(None, "PG"))
        self.assertEqual(dialogue.method(self.SILENT, self.NUDITY, "PG"), "blackout+mute")

    def test_a_drug_or_medical_scene_is_not_violence_whatever_the_film_is_rated(self):
        """They ride in the engine's violence bucket and are not violence (vidangel.
        NOT_VIOLENCE). "Violence at PG-13 level keeps its sound" says nothing about them:
        what is said during them decides, as for any scene that is not a sex scene."""
        for label in ("Drugs & Alcohol", "Medical & Body Process", vidangel.UNNAMED_LABEL):
            m = {"category": "violence", "label": label}
            for rating in ("PG-13", "PG", "R", None):
                self.assertFalse(dialogue.mild_violence(m, rating), (label, rating))
                self.assertEqual(dialogue.method(self.SILENT, m, rating), "blackout+mute")
                self.assertEqual(dialogue.method(self.SPEECH, m, rating), "blackout")
            self.assertNotIn("violence", dialogue.why(self.SILENT, m, "PG-13"))

    def test_with_no_moment_the_reading_decides_as_it_always_did(self):
        self.assertEqual(dialogue.method(self.SPEECH), "blackout")
        self.assertEqual(dialogue.method(self.SILENT), "blackout+mute")
        self.assertEqual(dialogue.method(None), "blackout+mute")


class RemadeTests(unittest.TestCase):
    """Every black screen for violence has a milder sound, whatever its heading (2026-12-29)."""

    def of(self, label, said=(), **over):
        return dialogue.remade(dict({"category": "violence", "label": label, "decision": "blackout",
                                     "vidangel": {"descriptions": list(said)}}, **over))

    def test_mild_violence_too(self):
        for label in ("Graphic Violence", "Non-graphic Violence", "Gore"):
            self.assertEqual(self.of(label), "violent")
            self.assertEqual(self.of(label, decision="blackout+mute"), "violent")

    def test_what_is_no_violence_keeps_its_own_unless_a_shot_is_told(self):
        for label in vidangel.NOT_VIOLENCE:
            self.assertIsNone(self.of(label), label)
        self.assertEqual(self.of(vidangel.UNNAMED_LABEL, ["A guard is shot."]), "violent")
        self.assertIsNone(self.of("Drugs & Alcohol", ["She takes a shot."]))

    def test_the_hole_between_two_black_screens_is_heard_as_it_is(self):
        self.assertIsNone(self.of("Graphic Violence", vidangel={"between": ["a", "b"]}))


class GunTests(unittest.TestCase):
    """What a person wrote of a violent moment says whether anything goes off in it."""

    def told(self, *said, **over):
        return dialogue.gun_told(dict({"category": "violence", "vidangel": {"descriptions": list(said)}}, **over))

    def test_guns_and_explosions_are_told(self):
        for said in ("Somebody shoots at a car.", "Gunfire is heard.", "A guard is shot.", "A bomb goes off.",
                     "Two people fire rifles.", "The house explodes.", "A guard fires his old gun.", "Guards open fire.",
                     "A crowd is gunned down.", "Machine gun fire is heard.",
                     "A guard fires a machinegun into the air.", "Machinegun fire is heard."):
            self.assertTrue(self.told("Two people argue.", said), said)

    def test_a_gun_that_is_not_fired_makes_no_shot(self):
        """READ: 28 of 625 such sentences name a gun and no shot, most of them because it is hit with."""
        for said in ("A guard is hit in the face with a gun.", "Somebody points a rifle at a guard.",
                     "A bullet wound is seen.", "A gunshot wound is cleaned.", "A guard uses a stun gun.",
                     "A guard explores a cave.", "Somebody exploits a guard.", "The exploitation of guards is shown."):
            self.assertFalse(self.told(said), said)

    def test_a_shot_in_a_glass_or_an_arm_is_none(self):
        """Drugs and medicine ride in the violence bucket."""
        for label in vidangel.NOT_VIOLENCE:
            self.assertFalse(self.told("She takes a shot.", label=label), label)

    def test_a_scene_nobody_filed_can_have_a_gun_in_it(self):
        """No heading, and the sentence tells it: a drink is still none."""
        self.assertTrue(self.told("A gunshot is heard outside.", label=vidangel.UNNAMED_LABEL))
        for said in ("She takes two quick shots.", "He drinks a shot of rum.", "A shot of whisky stands there."):
            self.assertFalse(self.told(said, label=vidangel.UNNAMED_LABEL), said)

    def test_a_fight_an_arrow_and_a_silent_list_tell_nothing(self):
        for said in ("Somebody is beaten with a rod.", "A guard is shot with an arrow.", "A knife is thrown.", ""):
            self.assertFalse(self.told(said), said)
        self.assertTrue(self.told("A guard is shot with an arrow. Another fires a gun."))
        for moment in (None, {}, {"category": "violence"}, {"category": "violence", "vidangel": {}},
                       {"category": "violence", "vidangel": {"descriptions": [None, 4]}}):
            self.assertFalse(dialogue.gun_told(moment))
        self.assertFalse(self.told("She takes a shot.", category="language"))


class AnnotateTests(unittest.TestCase):
    def test_what_the_scene_is_decides_before_what_is_said(self):
        talk = [_cue(105, 109, "Nobody move. This is a robbery.")]
        ms = [{"category": "nudity", "label": "Sex", "start_frame": 2400, "end_frame": 3100},
              {"category": "violence", "label": "Graphic Violence", "start_frame": 24000,
               "end_frame": 24500},
              {"category": "violence", "label": "Non-graphic Violence", "start_frame": 48000,
               "end_frame": 48500}]
        st = dialogue.annotate(ms, RATE, talk, [], rating="R")
        self.assertEqual([m["suggested_decision"] for m in ms],
                         ["blackout+mute", "blackout+mute", "blackout"])
        self.assertEqual(st, {"blackout": 1, "blackout+mute": 2})
        self.assertEqual(ms[0]["dialogue"]["speech_words"], 6)      # the reading is still kept
        ms = [dict(m) for m in ms]
        dialogue.annotate(ms, RATE, talk, [], rating="PG-13")
        self.assertEqual([m["suggested_decision"] for m in ms],
                         ["blackout+mute", "blackout", "blackout"])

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


if __name__ == "__main__":
    unittest.main()
