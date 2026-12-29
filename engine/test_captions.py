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
        self.assertEqual(self._say("violence", "Drugs & Alcohol", "blackout"),
                         "Drug or alcohol use \u2014 picture blacked out")
        self.assertEqual(self._say("violence", "Non-graphic Violence", "blackout"),
                         "Violence \u2014 picture blacked out")
        self.assertEqual(self._say("violence", "Medical & Body Process", "blackout+mute"),
                         "A medical or bodily scene \u2014 picture blacked out, sound muted")

    def test_a_gesture_is_called_a_gesture(self):
        """Live-caught 2026-12-27 (user: "it said 'sex scene' while the 2 men were talking in
        a restaurant"): the tag was a raised middle finger, filed under Sex."""
        import vidangel
        self.assertEqual(self._say("nudity", vidangel.GESTURE_LABEL, "blackout"),
                         "A crude gesture \u2014 picture blacked out")
        self.assertEqual(captions.subject_of({"category": "nudity",
                                              "label": vidangel.GESTURE_LABEL}),
                         "a crude gesture")

    def test_sexual_content_that_is_not_a_scene_says_so(self):
        """MEASURED 2026-12-28 on Pulp Fiction: "A sex scene" over two men talking in a
        bar (VidAngel's leaf 36). A caption never says more than the filing proves."""
        import vidangel
        self.assertEqual(self._say("nudity", vidangel.CONTENT_LABEL, "blackout"),
                         "Sexual content \u2014 picture blacked out")
        self.assertEqual(self._say("nudity", vidangel.CONTENT_LABEL, "blackout+mute"),
                         "Sexual content \u2014 picture blacked out, sound muted")
        self.assertEqual(captions.subject_of({"category": "nudity",
                                              "label": vidangel.CONTENT_LABEL}),
                         "sexual content")

    def test_at_g_the_reason_does_not_say_they_had_sex(self):
        """User-dictated 2026-12-27, of the sentence under the reason: "if the setting is set
        to 'g' then don't say they had sex, say they kissed, lying is okay or revising the
        statement if the plot is still maintained". The reason above a G sentence that said
        "They kiss" still read "A sex scene": one screen said both (seen 2026-12-28)."""
        sex = {"id": "m", "category": "nudity", "label": "Sex", "decision": "blackout+mute",
               "shot_id": None}
        self.assertEqual(captions.caption_for(sex, tier="G")[0],
                         "A kissing scene \u2014 picture blacked out, sound muted")
        self.assertEqual(captions.caption_for(sex, tier="G", seconds=1.0)[0], "A kissing scene")
        # the detector's own category and concept for one, the same
        for m in ({"id": "m", "category": "sexual", "decision": "blackout+mute"},
                  {"id": "m", "category": "nudity", "label": "sexual_act",
                   "decision": "blackout+mute"}):
            self.assertTrue(captions.caption_for(m, tier="G")[0].startswith("A kissing scene"), m)
        # every other level says what it is, and so does a call that names no level
        for tier, said in (("PG", "love"), ("PG-13", "sex"), (None, "sex"), ("", "sex")):
            self.assertEqual(captions.caption_for(sex, tier=tier)[0],
                             "A %s scene \u2014 picture blacked out, sound muted" % said, tier)
        # and nothing else is reworded at G
        for label, category, said in (("Nudity & Immodesty", "nudity", "Nudity"),
                                      ("Crude gesture", "nudity", "A crude gesture"),
                                      ("Graphic Violence", "violence", "Graphic violence"),
                                      ("Kissing", "nudity", "Kissing")):
            m = {"id": "m", "category": category, "label": label, "decision": "blackout"}
            self.assertEqual(captions.caption_for(m, tier="G")[0],
                             said + " \u2014 picture blacked out", label)
        # the whole film's lines take the level too
        self.assertEqual(captions.lines_for([{"id": "m"}], [sex], tier="G"),
                         {"m": "A kissing scene \u2014 picture blacked out, sound muted"})
        self.assertEqual(captions.lines_for([{"id": "m"}], [sex]),
                         {"m": "A sex scene \u2014 picture blacked out, sound muted"})
        # what the summary model is told stays the truth: it has to know what to soften
        self.assertEqual(captions.subject_of(sex), "a sex scene")

    def test_a_scene_that_may_have_a_sound_of_its_own_says_nothing_of_the_sound(self):
        """User-dictated 2026-12-28: "remove them while keeping the background noises". Once a
        scene keeps its music and its room, "sound muted" is untrue over it, and the line is
        drawn before anybody knows whether that sound could be made: it says why the picture
        is black and leaves the sound out."""
        m = [{"id": "a", "category": "nudity", "label": "Sex", "decision": "blackout+mute"},
             {"id": "b", "category": "violence", "label": "Graphic Violence",
              "decision": "blackout+mute"},
             {"id": "c", "category": "nudity", "label": "Kissing", "decision": "blackout"}]
        t = [{"id": "a", "start_frame": 0, "end_frame": 480},
             {"id": "b", "start_frame": 490, "end_frame": 950},
             {"id": "c", "start_frame": 960, "end_frame": 1440}]
        got = captions.lines_for(t, m, "24/1", remade=[(0, 480), (960, 1440)])
        self.assertEqual(got, {"a": "A sex scene \u2014 picture blacked out",
                               "b": "Graphic violence \u2014 picture blacked out, sound muted",
                               "c": "Kissing \u2014 picture blacked out"})
        # most of it decides: a few new seconds in a silent scene do not make it one
        self.assertIn("sound muted", captions.lines_for(t, m, "24/1", remade=[(0, 100)])["a"])
        self.assertNotIn("sound", captions.lines_for(
            t, m, "24/1", remade=[(0, 100), (90, 200), (300, 480)])["a"])
        # the short forms, and nobody told anything
        short = [dict(t[0], end_frame=60)]
        self.assertEqual(captions.lines_for(short, m, "24/1", remade=[(0, 60)]),
                         {"a": "A sex scene"})
        self.assertIn("sound muted", captions.lines_for(t, m, "24/1")["a"])

    def test_a_scene_somebody_is_heard_in_is_not_called_muted(self):
        """A line on a silent black screen may be SPOKEN by a made voice (voices.py). One such
        line anywhere in a scene and "sound muted" is untrue over it."""
        m = [{"id": "a", "category": "nudity", "label": "Sex", "decision": "blackout+mute"},
             {"id": "b", "category": "violence", "label": "Graphic Violence",
              "decision": "blackout+mute"}]
        t = [{"id": "a", "start_frame": 0, "end_frame": 4790},
             {"id": "b", "start_frame": 4800, "end_frame": 9600}]
        self.assertEqual(captions.lines_for(t, m, "24/1", voiced=[(96, 140)]),
                         {"a": "A sex scene \u2014 picture blacked out",
                          "b": "Graphic violence \u2014 picture blacked out, sound muted"})
        # a line that ends as the scene starts is not in it
        self.assertIn("sound muted", captions.lines_for(t, m, "24/1", voiced=[(4700, 4800)])["b"])

    def test_an_assault_is_never_called_kissing(self):
        """Pulp Fiction 1:42:18, 2026-12-28: "A kissing scene" at G over a rape. "Lying is okay
        ... if the plot is still maintained" is what he said of a sex scene, and here it is
        not maintained: the men are avenged for it. Each level names it as plainly as it can."""
        import vidangel
        m = {"id": "m", "category": "nudity", "label": vidangel.ASSAULT_LABEL,
             "decision": "blackout+mute"}
        for tier, said in (("PG-13", "A sexual assault"), ("PG", "An assault"),
                           ("G", "An attack"), (None, "A sexual assault")):
            self.assertEqual(captions.caption_for(m, tier=tier)[0],
                             said + " \u2014 picture blacked out, sound muted", tier)
        self.assertEqual(captions.subject_of(m), "a sexual assault")

    def test_immodesty_is_not_called_nudity(self):
        import vidangel
        self.assertEqual(self._say("nudity", vidangel.IMMODESTY_LABEL, "blackout"),
                         "Immodesty \u2014 picture blacked out")
        self.assertEqual(captions.subject_of({"category": "nudity",
                                              "label": vidangel.IMMODESTY_LABEL}), "immodesty")

    def test_a_scene_with_no_heading_is_called_disturbing_and_no_more(self):
        """VidAngel's free list has no name for the category (vidangel.UNNAMED_LEAVES), and a
        caption never says more than the filing proves. "A scene VidAngel marks" told a viewer
        nothing (the hub, 2026-12-29). The sentence under it says what happens."""
        import vidangel
        self.assertEqual(self._say("violence", vidangel.UNNAMED_LABEL, "blackout"),
                         "A disturbing scene \u2014 picture blacked out")
        self.assertEqual(captions.subject_of({"category": "violence",
                                              "label": vidangel.UNNAMED_LABEL}),
                         captions.UNNAMED_WORDS)

    def test_no_black_screen_is_worded_for_a_word_heading(self):
        """User-dictated 2026-12-28: "the picture should never black out when the only trigger
        is a swear word". No black screen can carry a word heading, so none has words."""
        self.assertNotIn("onscreen", captions.CATEGORY_WORDS)
        for words in list(captions.CATEGORY_WORDS.values()) + list(captions.VIDANGEL_WORDS.values()):
            self.assertNotIn("on screen", words)

    def test_a_word_that_is_written_in_the_picture_is_never_named(self):
        """2026-12-29. The sign is what the black covers, so its reason fits a swear word and a sexual remark alike
        and does not say which. The sound stays on and the line does not promise otherwise."""
        m = {"id": "a", "category": "seen", "label": "Written word", "decision": "blackout", "start_frame": 0,
             "end_frame": 96, "vidangel": {"tags": [1], "heading": "Sexual Reference"}}
        t = [{"id": "a", "start_frame": 0, "end_frame": 96}]
        for tier in ("G", "PG", "PG-13"):
            self.assertEqual(captions.subject_of(m, tier), "offensive writing")
            self.assertEqual(captions.lines_for(t, [m], "24/1", tier=tier), {"a": "Offensive writing \u2014 picture blacked out"})
            self.assertEqual(captions.lines_for([dict(t[0], end_frame=42)], [dict(m, end_frame=42)], "24/1", tier=tier),
                             {"a": "Offensive writing"})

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


class OneReasonLine(unittest.TestCase):
    """A black screen made of several scenes says once why it is black."""

    def lines(self, *scenes, **k):
        """scenes: (label, first second, last second, muted)."""
        ms = [{"id": "m%d" % i, "category": "violence", "label": s[0], "decision": "blackout+mute" if s[3:] and s[3] else "blackout"}
              for i, s in enumerate(scenes)]
        t = [{"id": "m%d" % i, "start_frame": s[1] * 24, "end_frame": s[2] * 24} for i, s in enumerate(scenes)]
        got = captions.lines_for(t, ms, "24/1", **k)
        self.assertEqual(sorted(got), [m["id"] for m in ms])
        return [got[m["id"]] for m in ms]

    def test_the_reasons_are_joined_the_graver_first(self):
        want = "Graphic violence, nudity \u2014 picture blacked out"
        self.assertEqual(self.lines(("Nudity & Immodesty", 0, 20), ("Graphic Violence", 10, 30)), [want, want])
        self.assertEqual(self.lines(("Nudity & Immodesty", 0, 20), ("Graphic Violence", 20, 30)), [want, want])     # they touch
        self.assertEqual(self.lines(("Nudity & Immodesty", 0, 20), ("Graphic Violence", 21, 41)),
                         ["Nudity \u2014 picture blacked out", "Graphic violence \u2014 picture blacked out"])

    def test_no_reason_has_a_word_its_level_mutes(self):
        """PG muted "sex" and printed "A sex scene" in the middle of the picture."""
        import lexicon
        lx = lexicon.Lexicon()
        said = set(captions.CONCEPT_WORDS.values()) | set(row[-1] for row in captions.LABEL_WORDS) | set(captions.VIDANGEL_WORDS.values()) | set(captions.CATEGORY_WORDS.values())
        self.assertIn("a sexual reference", said)
        for tier in ("G", "PG", "PG-13"):
            for words in said | {captions.UNNAMED_WORDS}:
                line = captions._at_level(words, tier)
                self.assertEqual(lx.flagged([{"text": w} for w in line.split()], tier), [], (tier, words, line))
                self.assertTrue(tier != "PG-13" or line == words)

    def test_near_doubles_are_one(self):
        for a, b, tier, want in (("Kissing", "Sex", "G", "A kissing scene"), ("Kissing", "Sex", "PG", "A love scene"),
                                 ("Non-graphic Violence", "Graphic Violence", "PG", "Graphic violence"),
                                 ("Immodesty", "Nudity & Immodesty", "G", "Nudity"), ("Sexual content", "Sex", "PG-13", "A sex scene"),
                                 ("Marked scene", "Drugs & Alcohol", "PG", "Drug or alcohol use"), ("Marked scene", "Marked scene", "PG", "A disturbing scene"),
                                 ("Sex", "Sexual assault", "G", "An attack")):
            for x, y in ((a, b), (b, a)):
                self.assertEqual(self.lines((x, 0, 20), (y, 10, 30), tier=tier), [want + " \u2014 picture blacked out"] * 2, (x, y, tier))

    def test_three_at_most(self):
        self.assertEqual(self.lines(("Kissing", 0, 20), ("Drugs & Alcohol", 5, 30), ("Nudity & Immodesty", 6, 30), ("Graphic Violence", 7, 30))[0],
                         "Graphic violence, nudity, drug or alcohol use \u2014 picture blacked out")

    def test_the_sound_is_off_only_where_all_of_it_is(self):
        self.assertTrue(self.lines(("Nudity & Immodesty", 0, 20, True), ("Graphic Violence", 10, 30, True))[0].endswith(", sound muted"))
        self.assertNotIn("sound", self.lines(("Nudity & Immodesty", 0, 20, True), ("Graphic Violence", 10, 30))[0])
        self.assertNotIn("sound", self.lines(("Nudity & Immodesty", 0, 20, True), ("Graphic Violence", 10, 30, True), voiced=[(500, 510)])[0])

    def test_it_can_be_read_while_it_is_up(self):
        for seconds in (2, 3, 4, 6):
            line = self.lines(("Nudity & Immodesty", 0, seconds, True), ("Graphic Violence", 0, seconds, True))[0]
            self.assertTrue(line.startswith("Graphic violence") and captions.read_seconds(line) <= seconds, (seconds, line))

    def test_a_scene_in_two_black_screens_has_one_line_for_both(self):
        ms = [{"id": "a", "category": "violence", "label": "Graphic Violence", "decision": "blackout"},
              {"id": "b", "category": "nudity", "label": "Nudity & Immodesty", "decision": "blackout"}]
        t = [{"id": "a", "start_frame": 0, "end_frame": 240}, {"id": "a", "start_frame": 480, "end_frame": 720},
             {"id": "b", "start_frame": 600, "end_frame": 900}]
        self.assertEqual(set(captions.lines_for(t, ms, 24).values()), {"Graphic violence, nudity \u2014 picture blacked out"})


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
        self.assertEqual(spec["size"], captions.reason_size(2160))
        self.assertEqual(spec["max_width"], int(3840 * captions.MAX_WIDTH_FRACTION))
        self.assertEqual(spec["font"], "/f.ttf")

    def test_text_that_is_not_a_caption_can_be_drawn_at_its_own_size(self):
        """The debug reel's cards (debugreel.make_cards): smaller than a caption so six lines
        fit, and still no wider than the picture allows."""
        usual = captions.worker_spec({"a": "x"}, "/f.ttf", (1920, 800, 0, 0), "/d")
        card = captions.worker_spec({"a": "x"}, "/f.ttf", (1920, 800, 0, 0), "/d", size=29)
        self.assertEqual(usual["size"], captions.reason_size(800))
        self.assertEqual(card["size"], 29)
        self.assertEqual(card["max_width"], int(1920 * captions.MAX_WIDTH_FRACTION))
        self.assertEqual(captions.worker_spec({"a": "x"}, "/f.ttf", (1920, 800, 0, 0), "/d",
                                              size=None)["size"], usual["size"])

    def test_the_size_follows_the_picture_with_a_floor(self):
        self.assertEqual(captions.reason_size(1600), 64)
        self.assertEqual(captions.summary_size(1600), 80)
        self.assertEqual(captions.reason_size(2160), 86)
        self.assertEqual(captions.reason_size(240), captions.MIN_FONT)
        self.assertGreater(captions.summary_size(1080), captions.reason_size(1080))

    def test_a_sentence_is_drawn_as_its_wrapped_lines_and_larger_than_a_reason(self):
        texts = {"a": "Graphic violence — picture blacked out",
                 "d0001": "A man is attacked in a lift and the driver fights back hard."}
        sizes = captions.draw_list(texts, ["d0001"], (3840, 1600, 0, 280))
        self.assertEqual(sizes["Graphic violence — picture blacked out"], 64)
        rows = captions.wrap(texts["d0001"])
        self.assertEqual(len(rows), 2)
        for row in rows:
            self.assertEqual(sizes[row], 80)
        self.assertNotIn(texts["d0001"], sizes)          # never as one long line
        spec = captions.worker_spec(texts, "/f.ttf", (3840, 1600, 0, 280), "/d", sizes=sizes)
        self.assertEqual(sorted(i["text"] for i in spec["items"]), sorted(sizes))
        self.assertEqual(dict((i["text"], i["size"]) for i in spec["items"]), sizes)

    def test_half_a_sentence_is_not_shown(self):
        texts = {"a": "Reason", "d1": "A man is attacked in a lift and the driver fights back."}
        rows = captions.wrap(texts["d1"])
        drawn = dict((r, 1) for r in rows[:1] + ["Reason"])
        self.assertEqual(captions.shown(texts, drawn, ["d1"]), {"a": "Reason"})
        drawn = dict((r, 1) for r in rows + ["Reason"])
        self.assertEqual(captions.shown(texts, drawn, ["d1"]), texts)


class ReadingTests(unittest.TestCase):
    """User-dictated 2026-12-27: "the writing on black screens needs to be reformatted, they
    need to be able to read it within the span of it appearing"."""

    VIOLENCE = {"id": "a", "category": "violence", "label": "Graphic Violence",
                "decision": "blackout", "shot_id": None}

    def test_the_clock_is_fifteen_characters_a_second_after_half_a_second(self):
        self.assertAlmostEqual(captions.read_seconds("x" * 30), 2.5)
        self.assertEqual(captions.read_seconds(""), 0.0)
        self.assertEqual(captions.read_seconds(0), 0.0)
        self.assertEqual(captions.chars_for(2.5), 30)
        self.assertEqual(captions.chars_for(0.2), 0)

    def test_chars_for_and_read_seconds_agree(self):
        for n in (10, 38, 52, 110):
            self.assertGreaterEqual(captions.chars_for(captions.read_seconds(n) + 0.001), n)

    def test_a_long_black_screen_carries_the_whole_line(self):
        text, _s = captions.caption_for(self.VIOLENCE, seconds=8.0)
        self.assertEqual(text, "Graphic violence — picture blacked out")

    def test_a_short_one_carries_what_it_is_and_nothing_else(self):
        text, _s = captions.caption_for(self.VIOLENCE, seconds=2.0)
        self.assertEqual(text, "Graphic violence")
        self.assertLessEqual(captions.read_seconds(text), 2.0)

    def test_a_short_muted_one_still_says_the_sound_is_off_when_that_can_be_read(self):
        m = dict(self.VIOLENCE, decision="blackout+mute")
        self.assertEqual(captions.caption_for(m, seconds=9.0)[0],
                         "Graphic violence — picture blacked out, sound muted")
        self.assertEqual(captions.caption_for(m, seconds=3.0)[0], "Graphic violence, sound muted")
        self.assertEqual(captions.caption_for(m, seconds=1.7)[0], "Graphic violence")

    def test_a_written_caption_is_never_shortened(self):
        m = dict(self.VIOLENCE, caption="Hank finds the letter and burns it in the sink")
        self.assertEqual(captions.caption_for(m, seconds=1.0)[0], m["caption"])

    def test_with_no_length_given_the_line_is_whole(self):
        self.assertEqual(captions.caption_for(self.VIOLENCE)[0],
                         "Graphic violence — picture blacked out")

    def test_the_film_picks_the_form_from_each_black_screens_length(self):
        tracks = [{"id": "a", "start_frame": 0, "end_frame": 48},
                  {"id": "b", "start_frame": 100, "end_frame": 340}]
        moments = [self.VIOLENCE, dict(self.VIOLENCE, id="b")]
        got = captions.lines_for(tracks, moments, "24000/1001")
        self.assertEqual(got, {"a": "Graphic violence",
                               "b": "Graphic violence — picture blacked out"})
        # Without a rate nothing is known about time, so nothing is shortened.
        self.assertEqual(captions.lines_for(tracks, moments)["a"],
                         "Graphic violence — picture blacked out")

    def test_a_moment_in_two_stretches_has_one_line_for_both(self):
        tracks = [{"id": "a", "start_frame": 0, "end_frame": 48},
                  {"id": "a", "start_frame": 100, "end_frame": 340}]
        got = captions.lines_for(tracks, [self.VIOLENCE], 24)
        self.assertEqual(got, {"a": "Graphic violence — picture blacked out"})


class WrapTests(unittest.TestCase):
    def test_a_short_sentence_is_one_line(self):
        self.assertEqual(captions.wrap("Two men talk in a car."), ["Two men talk in a car."])

    def test_a_longer_one_is_two_even_lines(self):
        rows = captions.wrap("A man lies injured in a hallway after a fight.")
        self.assertEqual(len(rows), 2)
        self.assertLessEqual(abs(len(rows[0]) - len(rows[1])), 6)
        self.assertEqual(" ".join(rows), "A man lies injured in a hallway after a fight.")

    def test_never_more_than_three_lines_and_no_word_is_lost(self):
        text = ("A man with a hammer threatens another man in a dressing room while several "
                "women watch from the mirrors and nobody moves at all.")
        rows = captions.wrap(text)
        self.assertEqual(len(rows), 3)
        self.assertEqual(" ".join(rows), text)

    def test_a_sentence_at_the_summary_limit_fits_three_lines_of_about_forty(self):
        text = " ".join(["word"] * 22)                   # 109 characters
        rows = captions.wrap(text)
        self.assertEqual(len(rows), 3)
        self.assertLessEqual(max(len(r) for r in rows), 44)

    def test_nothing_is_no_lines_and_spacing_is_tidied(self):
        self.assertEqual(captions.wrap(""), [])
        self.assertEqual(captions.wrap("  a   b  "), ["a b"])

    def test_one_long_word_is_one_line(self):
        self.assertEqual(captions.wrap("x" * 90), ["x" * 90])


class PlacementTests(unittest.TestCase):
    SENTENCE = "A man is attacked in a lift and the driver fights back hard."
    ROWS = captions.wrap(SENTENCE)                       # two lines
    DRAWN = {"One": (1000, 80, 64), "Two": (500, 80, 64),
             ROWS[0]: (900, 100, 80), ROWS[1]: (700, 100, 80)}
    SCOPE = (3840, 1600, 0, 280)

    def test_a_reason_is_centred_and_sits_just_above_the_middle(self):
        got = captions.layout(("a",), {"a": "One"}, self.DRAWN, (3840, 2160, 0, 0))
        self.assertEqual(got, [("One", (3840 - 1000) // 2, int(round(2160 * 0.47)) - 80)])

    def test_on_a_letterboxed_film_it_sits_inside_the_image_not_the_bar(self):
        got = captions.layout(("a",), {"a": "One"}, self.DRAWN, self.SCOPE)
        self.assertEqual(got[0][2], 280 + int(round(1600 * 0.47)) - 80)

    def test_two_filters_on_one_frame_stack_and_do_not_overprint(self):
        """Both used to be drawn at the same place, one on top of the other."""
        got = captions.layout(("a", "b"), {"a": "One", "b": "Two"}, self.DRAWN,
                              (3840, 2160, 0, 0))
        self.assertEqual([t for t, _x, _y in got], ["One", "Two"])
        self.assertGreaterEqual(got[1][2], got[0][2] + 80)

    def test_the_sentence_flows_down_from_just_below_the_middle(self):
        texts = {"a": "One", "d1": self.SENTENCE}
        got = captions.layout(("a", "d1"), texts, self.DRAWN, self.SCOPE, notes=["d1"])
        self.assertEqual([t for t, _x, _y in got], ["One"] + self.ROWS)
        self.assertEqual(got[1][2], 280 + int(round(1600 * 0.53)))
        self.assertGreaterEqual(got[2][2], got[1][2] + 100)
        self.assertEqual(got[1][1], (3840 - 900) // 2)

    def test_the_reason_does_not_move_when_a_sentence_arrives_under_it(self):
        alone = captions.layout(("a",), {"a": "One"}, self.DRAWN, self.SCOPE)
        both = captions.layout(("a", "d1"), {"a": "One", "d1": self.SENTENCE}, self.DRAWN,
                               self.SCOPE, notes=["d1"])
        self.assertEqual(alone[0], both[0])

    def test_the_same_sentence_twice_is_one_line(self):
        got = captions.layout(("a", "b"), {"a": "One", "b": "One"}, self.DRAWN,
                              (3840, 2160, 0, 0))
        self.assertEqual(len(got), 1)

    def test_a_line_the_worker_did_not_draw_is_left_out(self):
        self.assertEqual(captions.layout(("a",), {"a": "Three"}, self.DRAWN,
                                         (3840, 2160, 0, 0)), [])

    def test_a_sentence_missing_one_of_its_lines_is_left_out_whole(self):
        drawn = dict(self.DRAWN)
        del drawn[self.ROWS[1]]
        got = captions.layout(("a", "d1"), {"a": "One", "d1": self.SENTENCE}, drawn,
                              self.SCOPE, notes=["d1"])
        self.assertEqual([t for t, _x, _y in got], ["One"])

    def test_a_line_wider_than_the_picture_starts_at_its_edge(self):
        got = captions.layout(("a",), {"a": "One"}, {"One": (5000, 70, 14)}, (3840, 2160, 0, 0))
        self.assertEqual(got[0][1], 0)

    def test_the_digest_moves_with_the_words_the_brightness_and_the_format(self):
        a = captions.digest({"a": "One"}, 573)
        self.assertEqual(a, captions.digest({"a": "One"}, 573))
        self.assertNotEqual(a, captions.digest({"a": "Two"}, 573))
        self.assertNotEqual(a, captions.digest({"a": "One"}, 940))
        was = captions.FORMAT
        try:
            captions.FORMAT = was + 1
            self.assertNotEqual(a, captions.digest({"a": "One"}, 573))
        finally:
            captions.FORMAT = was


class SpokenPlacementTests(unittest.TestCase):
    """The film's own captions, at the bottom where subtitles are (user-dictated 2026-12-27:
    "captions should always appear inside blacked out scenes")."""

    SCOPE = (3840, 1600, 0, 280)
    DRAWN = {"One": (1000, 80, 64), "Who were they?": (800, 80, 64),
             "- You want water?": (900, 80, 64), "- OK.": (300, 80, 64),
             "A man waits.": (700, 100, 80), "Third.": (300, 80, 64)}

    def _lay(self, ids, texts, **kw):
        return captions.layout(ids, texts, self.DRAWN, self.SCOPE, **kw)

    def test_a_caption_sits_at_the_bottom_centred(self):
        got = self._lay(("a", "s1"), {"a": "One", "s1": "Who were they?"}, spoken=["s1"])
        self.assertEqual([t for t, _x, _y in got], ["One", "Who were they?"])
        self.assertEqual(got[1][2], 280 + int(round(1600 * captions.SPOKEN_BOTTOM)) - 80)
        self.assertEqual(got[1][1], (3840 - 800) // 2)

    def test_two_lines_keep_their_order_and_the_last_ends_at_the_bottom(self):
        got = self._lay(("a", "s1"), {"a": "One", "s1": "- You want water?\n- OK."},
                        spoken=["s1"])
        self.assertEqual([t for t, _x, _y in got], ["One", "- You want water?", "- OK."])
        self.assertEqual(got[2][2], 280 + int(round(1600 * captions.SPOKEN_BOTTOM)) - 80)
        self.assertLessEqual(got[1][2] + 80, got[2][2])
        self.assertGreaterEqual(got[1][2], 280 + 1600 * captions.SPOKEN_TOP)

    def test_nothing_above_it_moves_when_a_caption_arrives(self):
        texts = {"a": "One", "d1": "A man waits.", "s1": "Who were they?"}
        without = self._lay(("a", "d1"), texts, notes=["d1"], spoken=["s1"])
        with_it = self._lay(("a", "d1", "s1"), texts, notes=["d1"], spoken=["s1"])
        self.assertEqual(with_it[:2], without)
        self.assertEqual(with_it[2][0], "Who were they?")

    def test_two_captions_up_at_once_share_the_two_lines_and_a_third_waits(self):
        texts = {"a": "One", "s1": "Who were they?", "s2": "- OK.", "s3": "Third."}
        got = self._lay(("a", "s1", "s2", "s3"), texts, spoken=["s1", "s2", "s3"])
        self.assertEqual([t for t, _x, _y in got], ["One", "Who were they?", "- OK."])

    def test_a_caption_with_a_line_that_was_not_drawn_is_not_shown_in_part(self):
        got = self._lay(("a", "s1"), {"a": "One", "s1": "Who were they?\nNever drawn."},
                        spoken=["s1"])
        self.assertEqual([t for t, _x, _y in got], ["One"])

    def test_it_is_drawn_at_its_own_size_as_its_own_lines(self):
        texts = {"a": "One", "d1": "A man waits.", "s1": "- You want water?\n- OK."}
        sizes = captions.draw_list(texts, ["d1"], self.SCOPE, ["s1"])
        self.assertEqual(sizes["- OK."], captions.spoken_size(1600))
        self.assertEqual(sizes["- You want water?"], captions.spoken_size(1600))
        self.assertEqual(sizes["One"], captions.reason_size(1600))
        self.assertEqual(sizes["A man waits."], captions.summary_size(1600))
        self.assertNotIn("- You want water?\n- OK.", sizes)

    def test_shown_wants_every_line_of_a_caption_drawn(self):
        texts = {"a": "One", "s1": "- You want water?\n- OK.", "s2": "Who were they?\nNo."}
        got = captions.shown(texts, self.DRAWN, (), ["s1", "s2"])
        self.assertEqual(sorted(got), ["a", "s1"])

    def test_the_digest_knows_the_format_changed(self):
        self.assertGreaterEqual(captions.FORMAT, 3)


class GateTests(unittest.TestCase):
    """THE WRITING MUST NEVER SIT ON A PIXEL THE GATE READS. maskqc reads one sample at the
    middle of every black screen and four at its inner corners and expects black; a glyph there
    fails a correct film. This holds the layout to the gate's OWN points, so moving either one
    without the other fails here and not an hour into a render."""

    def _rows(self, active, reasons, sentence_lines, spoken_lines=0):
        aw, ah = active[0], active[1]
        rs, ss = captions.reason_size(ah), captions.summary_size(ah)
        # A drawn line is as tall as its font's ascent + descent: about 1.25 em, taken as 1.4.
        drawn, texts, ids = {}, {}, []
        for i in range(reasons):
            t = "reason %d" % i
            texts["m%d" % i] = t
            ids.append("m%d" % i)
            drawn[t] = (int(aw * 0.5), int(rs * 1.4), rs)
        sentence = " ".join("line%d" % i + "x" * 30 for i in range(sentence_lines))
        if sentence_lines:
            texts["d1"] = sentence
            ids.append("d1")
            for row in captions.wrap(sentence):
                drawn[row] = (int(aw * 0.6), int(ss * 1.4), ss)
        if spoken_lines:
            ps = captions.spoken_size(ah)
            said = "\n".join("said %d" % i + "y" * 30 for i in range(spoken_lines))
            texts["say1"] = said
            ids.append("say1")
            for row in captions.spoken_rows(said):
                drawn[row] = (int(aw * 0.7), int(ps * 1.4), ps)
        placed = captions.layout(tuple(ids), texts, drawn, active, notes=["d1"], spoken=["say1"])
        return [(y, y + drawn[t][1]) for t, _x, y in placed], placed

    def test_no_line_can_cover_a_point_the_pixel_gate_reads(self):
        import maskqc
        for active in ((3840, 1600, 0, 280), (3840, 2160, 0, 0), (2880, 2160, 480, 0),
                       (1920, 800, 0, 140), (1920, 1080, 0, 0)):
            aw, ah, ax, ay = active
            probes = [maskqc.point_to_pixels(p, active, ax * 2 + aw, ay * 2 + ah)
                      for _role, p in maskqc.interior_points((0.0, 0.0, 1.0, 1.0))]
            self.assertEqual(len(probes), 5)
            for reasons in (1, 2, 3, 6):
                for lines in (0, 1, 2, 3):
                    for said in (0, 1, 2):
                        rows, placed = self._rows(active, reasons, lines, said)
                        self.assertTrue(placed)
                        self.assertGreaterEqual(len(placed), said)   # the captions ARE there
                        margin = int(ah * 0.01)
                        for top, bottom in rows:
                            self.assertLessEqual(bottom, ay + ah)
                            for _px, py in probes:
                                self.assertFalse(
                                    top - margin <= py <= bottom + margin,
                                    "a line at rows %d-%d covers the gate's sample at row %d "
                                    "on %r" % (top, bottom, py, (active,)))

    def test_the_middle_band_and_the_corner_rows_are_what_the_layout_keeps_clear(self):
        import maskqc
        ys = sorted(set(p[1] for _r, p in maskqc.interior_points((0.0, 0.0, 1.0, 1.0))))
        self.assertEqual(ys, [0.2, 0.5, 0.8])
        self.assertLess(captions.REASON_BOTTOM, 0.5)
        self.assertGreater(captions.SUMMARY_TOP, 0.5)
        self.assertGreater(captions.CLEAR_TOP, 0.2)
        self.assertLess(captions.CLEAR_BOTTOM, 0.8)
        self.assertGreater(captions.SPOKEN_TOP, 0.8)       # the film's captions: under them
        self.assertLessEqual(captions.SPOKEN_BOTTOM, 1.0)

    def test_two_lines_of_the_films_captions_fit_under_the_lower_samples(self):
        for active in ((3840, 1600, 0, 280), (3840, 2160, 0, 0), (1920, 800, 0, 140),
                       (720, 480, 0, 0)):
            rows, placed = self._rows(active, 1, 0, 2)
            self.assertEqual(len(placed), 3, active)
            top = min(t for t, _b in rows[1:])
            self.assertGreaterEqual(top, active[3] + active[1] * captions.SPOKEN_TOP)

    def test_three_reasons_and_a_three_line_sentence_all_fit(self):
        rows, placed = self._rows((3840, 1600, 0, 280), 3, 3)
        self.assertEqual(len(placed), 6)

    def test_what_will_not_fit_is_left_out_not_pushed_onto_a_sample(self):
        rows, placed = self._rows((3840, 1600, 0, 280), 6, 0)
        self.assertLess(len(placed), 6)
        self.assertGreaterEqual(len(placed), 3)
        # The LATEST filters are the ones kept: they are nearest the middle.
        self.assertEqual(placed[-1][0], "reason 5")


if __name__ == "__main__":
    unittest.main()
