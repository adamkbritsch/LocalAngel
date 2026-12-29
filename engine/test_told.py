"""told.py: what VidAngel's own people wrote of a scene, as a black screen says it. The sentences here
are OURS, in the shape theirs have: this repository is public and their list is not in it. What the
rules do to theirs is counted and read outside it (CLAUDE.md, "comes first")."""

import shutil
import tempfile
import unittest

import captions
import describe
import told
import vidangel

RATE = "24/1"
FPS = 24.0


def screen(rows, length=20.0, label="Graphic Violence", category="violence"):
    """One black screen of `length` seconds from 100 s on, with these tags in it:
    [(tag id, start, end, description)]."""
    a, b = int(100 * FPS), int((100 + length) * FPS)
    m = {"id": "m1", "category": category, "label": label, "decision": "blackout", "start_frame": a,
         "end_frame": b, "vidangel": {"tags": [r[0] for r in rows]}}
    return [{"id": "m1", "start_frame": a, "end_frame": b}], [m], [
        {"tag_id": t, "local_start": lo, "local_end": hi, "description": d} for t, lo, hi, d in rows]


def said(rows, tier="PG", **kw):
    busy = kw.pop("busy", None)
    tracks, moments, timeline = screen(rows, **kw)
    return told.events(tracks, moments, timeline, RATE, tier, busy=busy)


class WordedForTheLevelTests(unittest.TestCase):
    def every(self, rows, reasons):
        for raw, at13, atpg, atg in rows:
            for tier, want in (("PG-13", at13), ("PG", atpg), ("G", atg)):
                self.assertEqual(told.line(raw, reasons, tier)[0], want, (tier, raw))

    def test_violence_says_what_happened_and_less_of_it_the_lower_the_level(self):
        """What the violence is, always; toned down with the level (user-dictated 2026-12-27)."""
        self.every((
            ("A man drowns another man.", "A man drowns another man.", "A man drowns another man.",
             "A man hurts another man."),
            ("A man is beaten to death.", "A man is beaten to death.", "A man is beaten.", "A man is hurt."),
            ("A man shoots another man in the chest with a gun.",
             "A man shoots another man in the chest with a gun.", "A man shoots another man with a gun.",
             "A man hurts another man."),
            ("A man slaps a woman.", "A man slaps a woman.", "A man slaps a woman.", "A man hurts a woman."),
            ("Two men fight.", "Two men fight.", "Two men fight.", "Two men fight."),
            ("Only their shadows are visible.", None, None, None),
            ("A bloody dead man is lying there.", "A man lies dead.", "A man lies dead.", "A man lies still."),
        ), ["graphic violence"])

    def test_who_does_it_to_whom_stays_at_every_level(self):
        for tier in ("PG-13", "PG", "G"):
            line, _why = told.line("A man slashes another man's chest with a sword.", ["graphic violence"], tier)
            self.assertTrue(line.startswith("A man ") and "another man" in line, line)

    def test_love_goes_down_its_ladder(self):
        """At G they kissed (user-dictated 2026-12-27)."""
        self.every((("A man and a woman have sex.", "A man and a woman have sex.",
                     "A man and a woman make love.", "A man and a woman kiss."),
                    ("A man and a woman kiss in bed.", "A man and a woman kiss in bed.",
                     "A man and a woman kiss in bed.", "A man and a woman kiss.")), ["a sex scene"])

    def test_an_assault_is_never_told_as_love(self):
        for tier, word in (("PG", "assault"), ("G", "hurt")):
            line, _why = told.line("Two men rape another man.", ["a sexual assault"], tier)
            self.assertEqual(line, "Two men %s another man." % word)

    def test_what_can_only_be_seen_is_not_said(self):
        """The reason above has said "Nudity". What somebody has on, or hasn't, is not what happens."""
        for raw in ("A woman's midriff is visible.", "Two women are seen in low cut shirts.",
                    "A naked man's buttocks are visible."):
            for tier in ("PG-13", "PG", "G"):
                self.assertIsNone(told.line(raw, ["nudity"], tier)[0], (tier, raw))
        self.assertEqual(told.line("Two naked men are shown from the waist up as they shave.", ["nudity"], "PG")[0],
                         "Two men shave.")

    def test_a_child_is_never_told_of_in_a_scene_about_a_body(self):
        for raw in ("A boy sits in a bathtub.", "Two naked children run through a yard.",
                    "A girl kisses a boy."):
            for tier in ("PG-13", "PG", "G"):
                self.assertEqual(told.line(raw, ["nudity"], tier), (None, "names a child"), raw)
        # Whatever the scene is filtered for, where the sentence itself is about a body.
        self.assertEqual(told.line("A naked boy lies on the ground.", ["graphic violence"], "PG-13"),
                         (None, "names a child"))

    def test_at_g_no_drug_is_named(self):
        self.every((("A woman overdoses on heroin.", "A woman overdoses on heroin.",
                     "A woman overdoses on drugs.", "A woman gets very sick."),
                    ("A man snorts cocaine.", "A man snorts cocaine.", "A man takes drugs.", None)),
                   ["drug or alcohol use"])

    def test_nothing_gets_past_the_screen_the_models_answers_go_through(self):
        line, why = told.line("A man says darn to a woman in a car.", ["violence"], "PG", lambda w: w == "darn")
        self.assertEqual((line, why), (None, "prints a filtered word"))

    def test_two_of_a_kind_are_two_people(self):
        self.assertEqual(told.line("A man shoots a man with a gun.", ["graphic violence"], "PG")[0],
                         "A man shoots another man with a gun.")


class FilmsNobodyReadTests(unittest.TestCase):
    """The rules were read off eight films, and on two nobody had read a word came through and ten
    acts went unsaid (2026-12-29). What holds on a film nobody has read is a last check a level,
    and a way down for what a level's own words cannot say."""
    V = ["graphic violence"]

    def test_who_was_maimed_is_told_and_not_how(self):
        for raw, pg13, g in (
                ("A man chops a man's head off with an axe.", "A man kills another man with an axe.",
                 "A man hurts another man."),
                ("Three men have their heads blown off by machine gun fire.",
                 "Three men are killed by machine gun fire.", "Three men are hurt."),
                ("One man's arm is shot in half.", "One man is badly hurt.", "One man is hurt."),
                ("A cannonball takes a man's head off.", "A man is killed.", "A man is hurt."),
                ("Dismembered dead men are seen.", "Several men lie dead.", "Several men lie still.")):
            self.assertEqual([told.line(raw, self.V, t)[0] for t in ("PG-13", "PG", "G")], [pg13, pg13, g], raw)

    def test_whoever_carries_it_is_not_the_one_who_was_hurt(self):
        self.assertEqual(told.line("A man carries another man's severed head.", self.V, "PG")[0], "Someone has been killed.")
        self.assertEqual(told.line("A man's intestines spill onto the deck of a boat.", self.V, "PG-13")[0], "A man is badly hurt.")

    def test_what_was_done_to_somebody_is_not_lost_with_how_it_is_shown(self):
        """Read off what the last check had cost the learning films."""
        for raw, pg13, g in (
                ("An unconscious boy is shown from being struck with a rock.", "A boy lies unconscious.",
                 "A boy lies unconscious."),
                ("Some photos show bloody dead men and more dead men hanging from a tree.", "Photos of dead men are shown.", None),
                ("A severed foot is seen lying on a beach.", "Someone is badly hurt.", "Someone is badly hurt."),
                ("Blood is seen across her face.", "A woman has blood on her face.", None),
                ("A man is writing on a mirror with blood from a cut on his palm.", "A man is hurt.", "A man is hurt."),
                ("Blood is seen on the stairs.", None, None)):
            self.assertEqual([told.line(raw, self.V, t)[0] for t in ("PG-13", "G")], [pg13, g], raw)

    def test_behind_a_door_is_a_place(self):
        self.assertEqual(told.line("A man is heard beating a woman behind a locked door.", self.V, "PG")[0],
                         "A man is beating a woman behind a locked door.")
        self.assertEqual(told.line("A man smacks a woman's behind.", ["a sex scene"], "PG")[0], "A man hurts a woman.")

    def test_what_only_looks_like_a_maiming_is_none(self):
        for raw in ("Three women are seen in two-piece bathing suits.", "Teenage girls' costumes reveal their midriffs."):
            for tier in ("PG-13", "PG", "G"):
                self.assertIsNone(told.line(raw, ["immodesty"], tier)[0], raw)
        self.assertEqual(told.line("A man sticks his tongue out at a policeman.", ["a crude gesture"], "PG")[0],
                         "A man sticks his tongue out at a policeman.")

    def test_an_act_no_level_has_words_for_is_still_somebody_hurt(self):
        self.assertEqual(told.line("Many men are impaled by spears.", self.V, "PG")[0], "Many men are hurt.")
        self.assertEqual(told.line("A man drowns.", self.V, "G")[0], "A man is hurt.")
        self.assertEqual(told.line("A man grabs a woman, binds her, undresses her, and sexually assaults her.",
                                   ["a sexual assault"], "G")[0], "A man hurts a woman.")

    def test_the_last_check_holds_whatever_a_rule_leaves(self):
        """Every sentence here is one no rule was written for."""
        words = ("A man fondles a mannequin near a corpse.", "A woman straddles a chair in lingerie.",
                 "A man reads a book about castration.", "A bottle of whiskey stands beside a pistol.",
                 "A man buys condoms.", "A crowd watches an execution.")
        for tier, grade in (("PG-13", told.LITERAL), ("PG", told.PLAIN), ("G", told.SOFT)):
            for raw in words:
                text = told.line(raw, [], tier)[0]
                self.assertFalse(text and told._NEVER_SAID[grade].search(text), (tier, text))

    def test_several_is_not_a_wound(self):
        self.assertEqual(told.line("Several men walk away from an explosion.", self.V, "PG")[0],
                         "Several men walk away from an explosion.")

    def test_no_half_sentence_is_shown(self):
        for raw in ("A woman is dressed in panties and a sweater.", "A nude man is shown from the ribs up.",
                    "They are not shown.", "Three nude men are fully shown.", "A nude woman is briefly seen from the left."):
            for tier in ("PG-13", "PG", "G"):
                self.assertIsNone(told.line(raw, ["nudity"], tier)[0], raw)

    def test_who_it_is_done_to_is_the_one_who_was_named(self):
        self.assertEqual(told.line("A guard touches another man in a sensual manner against his will.",
                                   ["a sexual assault"], "PG")[0], "A guard grabs a man against his will.")
        self.assertEqual(told.line("Rats crawl on a dead man.", self.V, "PG")[0], "A man lies dead.")
        self.assertEqual(told.line("Two nude women have sex with one another in front of a group of men.",
                                   ["a sex scene"], "PG")[0], "Two women make love.")


class WhenItIsSaidTests(unittest.TestCase):
    """VidAngel's times are the starts of six-second slots: a line must not tell what the film has
    not come to."""

    def test_a_line_waits_until_the_thing_has_certainly_begun(self):
        got = said([(1, 100.0, 120.0, "A man drowns another man.")])
        self.assertEqual(got[0]["start_frame"], int((100 + told.BEGUN_S) * FPS))

    def test_in_a_short_black_screen_it_comes_as_late_as_it_can_still_be_read(self):
        got = said([(1, 100.0, 108.0, "A man drowns another man.")], length=8.0)
        need = max(describe.LEAST_SECONDS, captions.read_seconds(len(got[0]["text"])))
        self.assertAlmostEqual(got[0]["start_frame"] / FPS, 108.0 - need, delta=0.1)
        self.assertEqual(got[0]["end_frame"], int(108 * FPS))

    def test_the_second_sentence_is_of_something_later(self):
        got = said([(1, 100.0, 130.0, "A man stabs another man with a knife. A woman shoots a man.")], length=30.0)
        self.assertEqual([e["text"] for e in got],
                         ["A man stabs another man with a knife.", "A woman shoots a man."])
        self.assertGreater(got[1]["start_frame"], got[0]["end_frame"])

    def test_every_line_can_be_read_and_none_is_up_for_more_than_five_seconds(self):
        rows = [(i, 100.0 + 6 * i, 112.0 + 6 * i, d) for i, d in enumerate((
            "A man punches another man in the face several times.", "A man pulls another man to the floor.",
            "A man stands on another man's throat.", "A man kicks another man in the side. Another man hits "
            "him in the head with a gun and knocks him unconscious."))]
        for tier in ("PG-13", "PG", "G"):
            up, last = [e for e in said(rows, tier, length=36.0) if e["text"]], 0
            self.assertTrue(up)
            for e in up:
                room = (e["end_frame"] - e["start_frame"]) / FPS
                self.assertLessEqual(captions.read_seconds(len(e["text"])), room + 0.05, e)
                self.assertLessEqual(room, describe.MAX_SECONDS + 0.05)
                self.assertGreaterEqual(e["start_frame"], last)
                self.assertLessEqual(e["end_frame"], int(136 * FPS))
                last = e["end_frame"]

    def test_the_same_thing_is_not_said_twice_running(self):
        got = said([(1, 100.0, 112.0, "Two men are bloody."), (2, 106.0, 118.0, "Two men are bloody.")])
        self.assertEqual([e["why"] for e in got][1], "says nothing new")

    def test_under_a_talk_that_is_read_it_waits_for_a_gap(self):
        """Pulp Fiction 1:19: sixty characters of captions were up where the line would have come."""
        talk = (int(100 * FPS), int(112 * FPS))
        got = said([(1, 100.0, 130.0, "A man and a woman have sex.")], length=30.0, label="Sex", category="nudity",
                   busy=lambda lo, hi: 70 if lo < talk[1] and hi > talk[0] else 0)
        self.assertGreaterEqual(got[0]["start_frame"], talk[1] - int(FPS))

    def test_a_tag_nobody_described_says_nothing(self):
        self.assertEqual(said([(1, 100.0, 120.0, "")]), [])
        self.assertEqual(told.events(*screen([(1, 100.0, 120.0, None)]), rate=RATE, tier="PG"), [])
        self.assertEqual(told.events([], [], None, RATE, "PG"), [])


def spans(*texts):
    """Spans of four seconds one after another from 103 s on, and the model's answers to them."""
    s = [{"id": "d%04d" % (i + 1), "start_frame": int((103 + 4 * i) * FPS), "end_frame": int((107 + 4 * i) * FPS),
          "frames": [i], "words": 12, "lead": 0, "stretch": int(100 * FPS), "reasons": ["graphic violence"]}
         for i in range(len(texts))]
    return s, dict((describe.answer_key(x, "PG"), t) for x, t in zip(s, texts))


class WrittenInThePictureTests(unittest.TestCase):
    def test_what_a_sign_says_is_not_told_under_the_black_that_covers_it(self):
        """2026-12-29. VidAngel's sentence about writing says what is written."""
        rows = [(1, 100.0, 120.0, "A sign at the door offers dancing girls."), (2, 100.0, 120.0, "sh*t")]
        self.assertEqual(said(rows, category="seen", label="Written word"), [])

    def test_a_scene_under_the_same_black_keeps_its_sentence(self):
        tracks, moments, timeline = screen([(1, 100.0, 120.0, "A sign at the door offers dancing girls.")],
                                           category="seen", label="Written word")
        scene = dict(moments[0], id="m2", category="violence", label="Graphic Violence", vidangel={"tags": [2]})
        timeline += [{"tag_id": 2, "local_start": 100.0, "local_end": 120.0, "description": "A man drowns another man."}]
        got = told.events(tracks + [dict(tracks[0], id="m2")], moments + [scene], timeline, RATE, "PG")
        self.assertEqual([e["text"] for e in got], ["A man drowns another man."])


class BesideTheModelTests(unittest.TestCase):
    """describe.notes with `told`: VidAngel says what happens, the model who comes, who goes, where it
    is and how it ends (2026-12-29)."""

    def both(self, sentence, *texts):
        s, answers = spans(*texts)
        ev = said([(1, 100.0, 120.0, sentence)])
        out, why = describe.notes(s, answers, None, "PG", RATE, ev)
        return [n["text"] for n in out], why

    def test_what_happens_is_vidangels_to_say(self):
        got, why = self.both("A man is stabbed in the ear with a fork.",
                             "A man uses a fork to eat meat.", "A man strikes a woman with a pole.",
                             "A headlight sits on a workbench.", "A man stands with arms crossed.")
        self.assertEqual(got, ["A man is stabbed with a fork."])
        self.assertEqual(why.get("VidAngel says it"), 1)

    def test_an_act_vidangel_did_not_mark_there_is_not_told(self):
        got, why = self.both("A man's genitals are visible.", "A man stabs another man in a car.")
        self.assertEqual(got, [])
        self.assertEqual(why, {"VidAngel marks no such thing there": 1})

    def test_the_model_says_who_comes_and_goes(self):
        got, _why = self.both("A man is shot down.", "A man exits a car and gestures.")
        self.assertEqual(got, ["A man exits a car and gestures.", "A man is shot."])

    def test_how_it_ends_may_come_after_the_line_that_says_what_happened(self):
        """Drive 1:12:39: a woman sees what was done in the elevator."""
        got, _why = self.both("A man is kicked in the head.", "A man stands in a room.",
                              "A man lies motionless while a woman observes him.")
        self.assertEqual(got, ["A man is kicked.", "A man lies motionless while a woman observes him."])

    def test_a_place_two_agree_on_goes_with_the_act(self):
        got, _why = self.both("A man is beaten to death.", "A man looks at a wall.",
                              "A man attacks another man in an elevator.")
        self.assertEqual(got[0], "A man is beaten in an elevator.")
        # Two places named as often as each other are none.
        got, _why = self.both("A man is beaten to death.", "A man attacks another man in an elevator.",
                              "A man attacks another man in a kitchen.")
        self.assertEqual(got[0], "A man is beaten.")

    def test_without_sentences_the_model_is_alone_as_it_was(self):
        s, answers = spans("A man exits a car and gestures.", "A man strikes a woman with a pole.")
        self.assertEqual(describe.notes(s, answers, None, "PG", RATE, []),
                         describe.notes(s, answers, None, "PG", RATE))

    def test_lines_never_overlap_and_each_can_be_read(self):
        s, answers = spans("A man exits a car and gestures.", "A person leaves the room.",
                           "A man walks through a hallway.", "A man drives away quickly.")
        ev = said([(1, 100.0, 112.0, "A man is shot in the chest."),
                   (2, 106.0, 120.0, "A man is hit with a hammer. A woman runs away.")])
        out, _why = describe.notes(s, answers, None, "PG", RATE, ev)
        self.assertGreater(len(out), 2)
        for a, b in zip(out, out[1:] + [None]):
            room = (a["end_frame"] - a["start_frame"]) / FPS
            self.assertLessEqual(captions.read_seconds(len(a["text"])), room + 0.05, a)
            self.assertTrue(b is None or a["end_frame"] <= b["start_frame"], (a, b))
        self.assertEqual(len(set(n["id"] for n in out)), len(out))

    def test_no_model_leaves_vidangels_lines(self):
        """A sentence needs no model: whatever stands in the model's way, it is shown."""
        tracks, moments, rows = screen([(1, 100.0, 120.0, "A man drowns another man.")])
        ev = told.events(tracks, moments, rows, RATE, "PG")
        work = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, work, True)
        out, info = describe.ensure(tracks, moments, None, RATE, None, work, tier="PG",
                                    model_dir=work + "/no model", told=ev)
        self.assertEqual([n["text"] for n in out], ["A man drowns another man."])
        self.assertTrue(info["why"])
        self.assertEqual((info["kept"], info["told"]), (1, 1))


class WhichEditionTests(unittest.TestCase):
    def test_the_sentences_of_its_black_screens_are_part_of_an_edition(self):
        _t, moments, rows = screen([(1, 100.0, 120.0, "A man drowns another man.")])
        self.assertIsNone(told.digest(moments, [dict(rows[0], description=None)]))
        self.assertIsNone(told.digest([], rows))
        one = told.digest(moments, rows)
        self.assertEqual(told.digest(moments, rows + [{"tag_id": 9, "description": "Another scene."}]), one)
        self.assertNotEqual(told.digest(moments, [dict(rows[0], description="Two men swim.")]), one)

    def test_an_unnamed_scene_has_its_sentence_like_any_other(self):
        got = said([(1, 100.0, 120.0, "A man drowns another man.")], label=vidangel.UNNAMED_LABEL)
        self.assertEqual(got[0]["reasons"], [captions.UNNAMED_WORDS])
        self.assertEqual(got[0]["text"], "A man drowns another man.")


if __name__ == "__main__":
    unittest.main()
