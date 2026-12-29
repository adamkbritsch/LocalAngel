"""What is said behind a silent black screen, worded for the level (lineword.py)."""
import unittest

import lineword

RATE = "24/1"
TIERS = ("PG-13", "PG", "G")


def moment(lo, hi, label="Sex", decision="blackout+mute", category="nudity", **more):
    return dict({"id": "m%d" % lo, "start_frame": lo * 24, "end_frame": hi * 24, "label": label,
                 "category": category, "decision": decision}, **more)


def row(at, text, secs=2.0, n=[0]):
    n[0] += 1
    return {"id": "say%04d" % n[0], "start_frame": int(at * 24),
            "end_frame": int((at + secs) * 24), "text": text}


SEX = [moment(0, 300)]
ASSAULT = [moment(0, 300, "Sexual assault")]
FIGHT = [moment(0, 300, "Graphic Violence", category="violence")]


def texts(rows, moments, tier):
    out, _info = lineword.fit(rows, moments, RATE, tier)
    return [r["text"].replace("\n", " / ") for r in out]


class SexualLines(unittest.TestCase):
    """A sexual line is reworded for the level where a plain replacement keeps the plot, and
    left out where none does. MEASURED 2026-12-28: Pulp Fiction at PG printed four."""

    ASKED = ((0, "Will you give me oral pleasure?"), (4, "Will you kiss it?"),
             (8, "But you first."), (10, "- Okay.\n- Okay."))

    def test_the_four_lines_of_pulp_fiction(self):
        rows = [row(a, t) for a, t in self.ASKED]
        self.assertEqual(texts(rows, SEX, "PG-13"), [
            "Will you make love to me?", "Will you kiss me?", "But you first.",
            "- Okay. / - Okay."])
        for tier in ("PG", "G"):
            self.assertEqual(texts(rows, SEX, tier), [
                "Will you kiss me?", "But you first.", "- Okay. / - Okay."])

    def test_a_reworded_line_says_so(self):
        out, info = lineword.fit([row(0, "Will you kiss it?"), row(5, "I love you.")], SEX,
                                 RATE, "PG")
        self.assertTrue(out[0]["reworded"])
        self.assertNotIn("reworded", out[1])
        self.assertEqual(info["reworded"], 1)

    def test_the_ladder(self):
        for said, literal, plain, soft in (
                ("I want to have sex with you.", "I want to have sex with you.",
                 "I want to make love to you.", "I want to kiss you."),
                ("Make love to me.", "Make love to me.", "Make love to me.", "Kiss me."),
                ("They were having sex.", "They were having sex.", "They were making love.",
                 "They were kissing."),
                ("Take off your dress.", "Take off your dress.", None, None),
                ("I'm going to come inside you.", None, None, None),
                ("Did he go down on you?", "Did he make love to you?", "Did he kiss you?",
                 "Did he kiss you?")):
            for tier, want in zip(TIERS, (literal, plain, soft)):
                self.assertEqual(texts([row(0, said)], SEX, tier), [want] if want else [],
                                 (tier, said))

    def test_a_line_that_carries_the_plot_is_reworded_not_dropped(self):
        """The user's order (2026-12-28): the sound behind a black screen "should still stick
        to the plot, that's the 2nd most important point, immediately behind censorship". A
        line that names an act keeps what it does in the story in the level's own words."""
        for said, literal, plain, soft in (
                ("He raped her.", "He raped her.", "He attacked her.", "He hurt her."),
                ("They were going to rape me!", "They were going to rape me!",
                 "They were going to attack me!", "They were going to hurt me!"),
                ("It was rape.", "It was rape.", "It was an attack.", "It was an attack."),
                ("He's a rapist.", "He's a rapist.", "He's an attacker.", "He's an attacker."),
                ("Did you get a blowjob?", "Did you get a kiss?", "Did you get a kiss?",
                 "Did you get a kiss?"),
                ("You make me so horny.", "You make me happy.", "You make me happy.",
                 "You make me happy."),
                ("I'm really horny.", "I'm in the mood.", "I'm in the mood.",
                 "I'm in the mood."),
                ("That turns me on.", "That turns me on.", "That makes me happy.",
                 "That makes me happy."),
                ("She was naked.", "She was naked.", "She was undressed.", None),
                ("Do you have a condom?", "Do you have a condom?", "Do you have protection?",
                 None)):
            for tier, want in zip(TIERS, (literal, plain, soft)):
                self.assertEqual(texts([row(0, said)], SEX, tier), [want] if want else [],
                                 (tier, said))

    def test_what_hangs_on_a_line_left_out_goes_with_it(self):
        rows = [row(0, "I'm going to come inside you."), row(3, "But not yet."),
                row(6, "I have to tell you about the money.")]
        self.assertEqual(texts(rows, SEX, "PG"), ["I have to tell you about the money."])

    def test_love_is_not_a_thing_that_hangs_on(self):
        rows = [row(0, "I'm going to come inside you."), row(3, "I love you.")]
        self.assertEqual(texts(rows, SEX, "G"), ["I love you."])

    def test_an_explicit_line_is_worded_whatever_the_scene_is_filed_under(self):
        self.assertEqual(texts([row(0, "He wanted oral sex.")], FIGHT, "PG"),
                         ["He wanted a kiss."])

    def test_words_that_only_a_sex_scene_makes_sexual_are_left_alone_elsewhere(self):
        for said in ("Touch it and you die.", "Come on, we have to go!", "Let's do it."):
            self.assertEqual(texts([row(0, said)], FIGHT, "G"), [said])

    def test_the_plain_talk_of_a_couple_is_untouched(self):
        for said in ("Would you like it if I had a pot belly?", "Did you get everything?",
                     "I want you to be with me.", "One more kiss, and I'll get up.",
                     "You'd do that?", "Satisfied?", "Say it.", "Fabienne,", "No.",
                     "We're not at the finish yet, baby.", "Do me a favor.",
                     "Do you still want me to go with you?", "Forever and ever.",
                     "I'd drop it right on your face\ntill you couldn't breathe.",
                     "You didn't listen to the--", "It's...", "That's it.", "I'm here."):
            for tier in TIERS:
                out, _i = lineword.fit([row(0, said)], SEX, RATE, tier)
                self.assertEqual([r["text"] for r in out], [said], (tier, said))
                self.assertNotIn("reworded", out[0])


class UrgingAndShouts(unittest.TestCase):
    def test_urging_is_the_sound_of_the_scene_and_is_left_out(self):
        for said in ("Yeah! Yeah, baby!", "Come on!", "Don't stop!", "Oh, God, yes!",
                     "Right there.", "Harder!", "Come on, \u2014!"):
            for tier in TIERS:
                self.assertEqual(texts([row(0, said)], SEX, tier), [], (tier, said))

    def test_a_yes_that_answers_a_question_stays(self):
        rows = [row(0, "Do you love me?"), row(2.5, "Yes.")]
        self.assertEqual(texts(rows, SEX, "PG"), ["Do you love me?", "Yes."])
        self.assertEqual(texts([row(0, "Yes.")], SEX, "PG"), [])

    def test_only_the_urging_goes_from_a_line_that_says_more(self):
        self.assertEqual(texts([row(0, "Yes, baby! I have to call Paul.")], SEX, "PG"),
                         ["I have to call Paul."])

    def test_a_shout_in_an_assault_is_left_out_at_every_level(self):
        for said in ("Yeah, go!", "Now, \u2014!", "Shut the \u2014 up!", "Yeah! Yeah, baby!",
                     "Help me!", "Get off me!"):
            for tier in TIERS:
                self.assertEqual(texts([row(0, said)], ASSAULT, tier), [], (tier, said))

    def test_a_calm_line_of_an_assault_stays_and_g_does_not_say_who_is_held(self):
        self.assertEqual(texts([row(0, "\u2014 it, hold his arm.")], ASSAULT, "PG-13"),
                         ["Hold his arm."])
        self.assertEqual(texts([row(0, "\u2014 it, hold his arm.")], ASSAULT, "PG"),
                         ["Hold his arm."])
        self.assertEqual(texts([row(0, "\u2014 it, hold his arm.")], ASSAULT, "G"), [])
        self.assertEqual(texts([row(0, "Somebody is coming down the stairs!")], ASSAULT, "G"),
                         ["Somebody is coming down the stairs!"])

    def test_a_shout_in_a_fight_is_not_an_assaults(self):
        self.assertEqual(texts([row(0, "Get off me!")], FIGHT, "PG"), ["Get off me!"])


class WhatVidAngelMutesForWhatIsSaid(unittest.TestCase):
    """A sound-only tag under a scene heading is a LINE VidAngel takes, not a noise. MEASURED
    2026-12-28 on Pulp Fiction: 1:40:36 and 1:41:30 were muted and printed."""

    MARKED = [moment(0, 300, "Sexual content", "blackout"),
              moment(0, 8, "Sex", "mute", "language",
                     vidangel={"sound_only": True, "slot": True})]

    def test_it_is_reworded_or_left_out_at_every_level(self):
        for tier in TIERS:
            self.assertEqual(texts([row(1, "Which one of 'em you want to do first?")],
                                   self.MARKED, tier), ["Which one of 'em you want first?"])
            self.assertEqual(texts([row(1, "You want to do it in here?"),
                                    row(4, "No. Let's do it back there\nin Russell's old room.")],
                                   self.MARKED, tier),
                             ["You want to do this in here?",
                              "No. Let's do this back / there in Russell's old room."])
            self.assertEqual(texts([row(1, "I bet he squeals.")], self.MARKED, tier), [])

    def test_a_line_after_it_is_the_films_own(self):
        self.assertEqual(texts([row(20, "I bet he squeals.")], self.MARKED, "PG"),
                         ["I bet he squeals."])

    def test_a_sound_only_tag_under_violence_takes_a_noise_and_the_lines_stay(self):
        """The user's rule for a black screen with its sound off is that its lines are shown;
        only under Sex is the line itself what VidAngel marks."""
        shot = [dict(self.MARKED[1], label="Graphic Violence")]
        self.assertEqual(texts([row(1, "Read here.")], shot, "PG"), ["Read here."])

    def test_a_sound_only_tag_that_is_switched_off_takes_nothing(self):
        off = [dict(self.MARKED[1], decision="doesnt_count")]
        self.assertEqual(texts([row(1, "I bet he squeals.")], off, "PG"), ["I bet he squeals."])


class Dashes(unittest.TestCase):
    """A muted word is a dash. Where grammar alone closes the gap it is closed: no clean word
    is chosen here (which word stands for which is Adam's)."""

    def test_the_gap_is_closed_where_grammar_does_it(self):
        for said, want in (
                ("Shut the \u2014 up!", "Shut up!"),
                ("Come on, \u2014!", "Come on!"),
                ("I don't give a \u2014\nwhat men find attractive.",
                 "I don't care what men find attractive."),
                ("He doesn't give a \u2014 about you.", "He doesn't care about you."),
                ("normal hips, normal \u2014,", "normal hips,"),
                ("What the \u2014 is going on?", "What is going on?"),
                ("What the \u2014?", "What?"),
                ("\u2014 it, hold his arm.", "Hold his arm."),
                ("\u2014, that hurt.", "That hurt.")):
            for tier in TIERS:
                out, _i = lineword.fit([row(0, said)], FIGHT, RATE, tier)
                self.assertEqual([r["text"].replace("\n", " ") for r in out], [want], said)
                self.assertTrue(out[0]["reworded"])
                self.assertNotIn("masked", out[0])

    def test_a_dash_that_stays_is_said_to_be_there(self):
        out, info = lineword.fit([row(0, "But on a woman, a pot belly is very \u2014.")], SEX,
                                 RATE, "PG")
        self.assertEqual(out[0]["text"], "But on a woman, a pot belly is very \u2014.")
        self.assertTrue(out[0]["masked"])
        self.assertNotIn("reworded", out[0])
        self.assertEqual(info["masked"], 1)

    def test_our_own_lists_word_for_it_is_read_from_the_scene(self):
        """The list hides "sex" before a line gets here. In a sexual scene, "have (dash) with
        somebody" is that word and no other, so it is worded like the word itself."""
        for said, want in (
                ("Will you have \u2014 with me?",
                 ("Will you make love to me?", "Will you make love to me?", "Will you kiss me?")),
                ("You're having \u2014 with him?",
                 ("You're making love to him?", "You're making love to him?",
                  "You're kissing him?")),
                ("I had \u2014 with her.",
                 ("I made love to her.", "I made love to her.", "I kissed her."))):
            for tier, line in zip(TIERS, want):
                self.assertEqual(texts([row(0, said)], SEX, tier), [line])
        self.assertEqual(texts([row(0, "I have \u2014 with me.")], FIGHT, "PG"),
                         ["I have \u2014 with me."], "anywhere else it may be any word")

    def test_nothing_left_is_nothing_shown(self):
        self.assertEqual(texts([row(0, "\u2014 it!")], FIGHT, "PG"), [])


class Rows(unittest.TestCase):
    def test_two_speakers_one_left(self):
        self.assertEqual(texts([row(0, "- I'm going to come inside you.\n- Paul is waiting for us.")],
                               SEX, "PG"), ["Paul is waiting for us."])

    def test_a_reworded_line_is_still_two_lines_at_most(self):
        said = "I have never in my life wanted to\nhave sex with anybody as much as you, Paul."
        for tier in TIERS:
            for r in lineword.fit([row(0, said)], SEX, RATE, tier)[0]:
                self.assertLessEqual(len(r["text"].split("\n")), 2)

    def test_the_times_never_move_and_the_rows_handed_in_are_not_changed(self):
        rows = [row(3, "Will you kiss it?")]
        before = dict(rows[0])
        out, _i = lineword.fit(rows, SEX, RATE, "G")
        self.assertEqual(rows[0], before)
        self.assertEqual((out[0]["id"], out[0]["start_frame"], out[0]["end_frame"]),
                         (before["id"], before["start_frame"], before["end_frame"]))

    def test_nothing_in_nothing_out(self):
        self.assertEqual(lineword.fit([], SEX, RATE, "G")[0], [])
        self.assertEqual(lineword.fit(None, None, RATE, None)[0], [])


if __name__ == "__main__":
    unittest.main()
