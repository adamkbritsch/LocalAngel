"""What each level leaves in, by the description of the moment. Every sentence here is made up: what
VidAngel's people wrote is not in this repository."""
import copy
import unittest

import levels


def tag(text, root="Non-graphic Violence", leaf=14, cat="violence", **more):
    return dict({"description": text, "root": root, "leaf_id": leaf, "mapped_to": cat, "type": "audiovisual"}, **more)


def nude(text, leaf=42):
    return tag(text, "Nudity & Immodesty", leaf, "nudity")


def sex(text, leaf=37):
    return tag(text, "Sex", leaf, "nudity")


class FloorTests(unittest.TestCase):
    """Filtered at every level, whatever anything else says."""

    def has(self, kind, *tags):
        for t in tags:
            self.assertIn(kind, levels.floor(t), t["description"])
            self.assertEqual(levels.grade(t), "R", t["description"])

    def free(self, *tags):
        for t in tags:
            self.assertEqual(levels.floor(t), (), t["description"])

    def test_nudity(self):
        self.has(levels.NUDITY, nude("A nude woman walks through a garden."), nude("A sailor's buttocks are briefly visible.", 43),
                 nude("The lifeguard's towel slips. Her breasts can be seen."), nude("A photograph shows a naked man on a horse."),
                 nude("A dancer is topless."), tag("A naked man fights a guard."), nude("Several men moon a passing train.", 43))

    def test_a_shirtless_man_a_bare_back_and_a_covered_body_are_no_nudity(self):
        self.free(nude("A shirtless man chops wood.", 45), nude("A woman's bare back is seen as she sews."),
                  nude("A cloth covers the swimmer's genitals.", 43), nude("A woman wears a red evening dress.", 46),
                  nude("A cow's behind is seen as it walks off.", 43))

    def test_sex(self):
        self.has(levels.SEX, sex("A baker and a florist have sex in a van."), sex("A man masturbates.", 38),
                 sex("Two people are heard moaning behind a wall."), sex("A stripper dances for a sailor.", 36),
                 sex("A man reaches under the table to pleasure himself."))

    def test_what_comes_before_or_after_it_is_not_the_act(self):
        self.free(sex("A couple lie in bed after having sex."), sex("A woman and a man kiss before having sex."))

    def test_sexual_touching(self):
        self.has(levels.TOUCH, sex("A clerk gropes a waitress.", 36), sex("A man squeezes a dancer's buttocks.", 36),
                 sex("A captain puts his hand on a singer's inner thigh.", 36))

    def test_a_kick_there_is_a_kick_and_from_behind_is_a_place(self):
        self.free(tag("A woman kicks a burglar in the groin."), tag("A guard grabs a thief from behind."),
                  tag("A boy kicks a robber in the crotch and runs."), tag("A man holds his groin after he is hit there."))

    def test_an_assault(self):
        self.has(levels.ASSAULT, sex("A soldier kisses a nurse against her will.", 36), sex("A man rapes a prisoner.", 40),
                 sex("A man pins a woman to a wall.", 40))
        self.free(tag("A queen forces herself to drink the soup."))

    def test_gore_and_severed_parts(self):
        self.has(levels.GORE, tag("A pirate cuts a sailor's hand off.", "Graphic Violence", 15),
                 tag("A knight is beheaded.", "Graphic Violence", 15), tag("Blood sprays across the snow.", "Graphic Violence", 15),
                 tag("A wolf bites a chunk out of a shepherd's arm."), tag("A miner has an open wound on his leg."),
                 tag("Something nameless happens to a miner.", "Gore", 16))

    def test_what_only_looks_like_gore(self):
        self.free(tag("A dancer rips open his shirt."), tag("A thief's head is smashed into a door."),
                  tag("A child bounces off a see-saw onto a man's head."), tag("A soldier cuts a robot's arm off."),
                  tag("A poster of a skull is visible.", "", 26))

    def test_torture_and_hard_drugs(self):
        self.has(levels.TORTURE, tag("A spy is tortured in a cellar."), tag("A dentist pulls out a prisoner's fingernails."))
        self.has(levels.DRUGS, tag("A driver snorts cocaine.", "Drugs & Alcohol", 12), tag("A singer injects heroin.", "Drugs & Alcohol", 12),
                 tag("A guest drinks a cocktail laced with drugs.", "Drugs & Alcohol", 12))
        self.free(tag("A nurse injects a farmer with medicine.", "Medical & Body Process", 32, "violence"),
                  tag("A farmer drinks a beer.", "Drugs & Alcohol", 11), tag("Battery acid burns a hole in a table."))

    def test_a_child_hurt_by_a_grown_one(self):
        self.has(levels.CHILD, tag("A farmer whips a boy."), tag("A woman beats her child."), tag("A young girl is slapped by her father."))
        self.free(tag("A boy hits a burglar with a paint can."), tag("A girl trips a boy."), tag("A ball hits a boy."),
                  tag("A teenage boy is shot with an arrow."), tag("A thief shoots a boy's balloon."), tag("A drowning girl is seen."))

    def test_a_child_or_a_teenager_and_a_body(self):
        self.has(levels.YOUNG, nude("A teenage girl's cleavage is seen.", 46), nude("A boy is in his underwear.", 45),
                 sex("A teenage boy and a teenage girl lie in bed together."), sex("Students dance suggestively.", 36),
                 nude("Two boys take a bath.", 41), nude("A girl wears a swimsuit.", 46),
                 tag("A teacher kisses a teenage girl.", "Kissing", 49, "nudity"))

    def test_the_next_sentence_says_her_and_he(self):
        """Asked of one sentence, a teenager's underwear in the next one stayed in at PG-13 (2026-12-29)."""
        self.has(levels.YOUNG, nude("A teenage girl climbs over a fence. Her underwear is visible.", 45),
                 nude("A boy jumps into a lake. His underwear can be seen.", 45),
                 tag("A teenage boy and a teenage girl kiss. He kisses her neck.", "Kissing", 35, "nudity"),
                 tag("A teenage boy and a teenage girl kiss. They sit down on a bed.", "Kissing", 35, "nudity"),
                 tag("A teenage girl sits in a car. A man kisses her.", "Kissing", 35, "nudity"),
                 tag("A woman wears a bikini. A boy walks by.", "Nudity & Immodesty", 46, "nudity"))
        for one in (tag("A teenage boy and a teenage girl talk. They kiss.", "Kissing", 35, "nudity"),
                    tag("A teenage girl laughs. A man kisses her on the cheek.", "Kissing", 35, "nudity"),
                    tag("A boy falls down. A man with an arrow in his chest is visible.", "Graphic Violence", 29)):
            self.assertNotIn(levels.YOUNG, levels.floor(one), one["description"])

    def test_a_teenager_is_otherwise_judged_like_anybody(self):
        self.free(tag("A teenage boy and a teenage girl kiss.", "Kissing", 48, "nudity"), tag("A teenage boy drinks beer.", "Drugs & Alcohol", 12),
                  tag("A teenage girl falls off a horse."), tag("Two boys wrestle."), tag("A boy in a swimsuit runs from a wave."),
                  tag("A mother kisses a girl on the forehead.", "Kissing", 48, "nudity"), tag("Several girls throw towels at a coach."))


class WhatStayedInTests(unittest.TestCase):
    """Read off every scene of 4,220 lists, with what each level does with it (2026-12-29): these stayed in at PG-13."""

    def each(self, kind, make, *texts):
        for text in texts:
            self.assertIn(kind, levels.floor(make(text)), text)
            self.assertEqual(levels.grade(make(text)), "R", text)

    def none(self, make, *texts):
        for text in texts:
            self.assertEqual(levels.floor(make(text)), (), text)

    def kiss(self, text):
        return tag(text, "Kissing", 48, "nudity")

    def test_somebody_young_under_a_heading_that_shows_a_body(self):
        """What is filed there is a body by definition: no list of garments is asked."""
        self.each(levels.YOUNG, nude, "A girl straightens her tights.", "Two girls show their stomachs.", "A sailor hums. A boy wears a wetsuit.",
                  "A baby is weighed by a nurse.")
        self.none(nude, "A diver wears a wetsuit.", "A kids show is on a screen behind a man in shorts.")

    def test_a_grown_one_and_a_young_one_kiss(self):
        self.each(levels.YOUNG, self.kiss, "A man and a teenage girl hold each other as they kiss.", "A woman touches a teenage boy's face while they kiss.",
                  "A teenage girl tells a man to kiss her.", "Two men and two teenage girls sit on a bench kissing.")
        self.none(self.kiss, "A man kisses a boy on the head.", "A woman kisses a girl's cheek.", "A father kisses a girl goodnight.", "A woman kisses a baby.",
                  "A man and a woman kiss.")

    def test_two_teenagers_may_kiss_and_no_more(self):
        self.each(levels.YOUNG, self.kiss, "Two teenagers kiss passionately.", "Two teenagers kiss at length.", "Two teenagers kiss in the back seat of a car.",
                  "A teenage boy licks a teenage girl's ear.", "Two teenagers kiss. He lays her down.")
        self.none(self.kiss, "A teenage boy and a teenage girl kiss.", "Two teenagers kiss at a bus stop.", "A teenage girl kisses a teenage boy on the lips.")

    def test_during_and_after_sex(self):
        self.each(levels.SEX, tag, "A pilot slaps a singer during sex.", "A clerk hits a man with a belt in a sexual manner.")
        self.each(levels.SEX, self.kiss, "A baker and a florist kiss after sex.")
        self.each(levels.SEX, nude, "A singer wears a robe before sex.")

    def test_somebody_nude_who_is_hurt_is_nude(self):
        self.each(levels.NUDITY, tag, "A guard hits a naked man in the groin.")
        self.none(tag, "A guard kicks a man in the groin.", "A naked horse kicks another horse in the groin.")

    def test_torture_and_gore_filed_as_mild(self):
        self.each(levels.TORTURE, tag, "A nurse drills into a man's skull.", "A guard burns a man with a branding iron.", "A sailor nails a man's hand to a mast.",
                  "A thief presses his thumb into a cook's wound.", "A man staples his own wound.", "A sailor holds a brain.", "Dogs eat a corpse.",
                  "Bloody bodies lie in a field.", "A man is on fire.", "A woman catches fire.", "A man's shirt catches on fire.", "Two men are seen on fire.",
                  "A cook helps a man whose clothes are on fire.", "A guard whips a bound man.")
        self.none(tag, "A barn is on fire.", "A truck hits a pole and catches fire.", "A carpenter drills a hole in a wall.", "A brainy clerk trips.",
                  "A man nails a sign to a door.", "A guard pistol-whips a thief.", "A nurse talks about a brain scan.")

    def test_more_than_immodest(self):
        self.each(levels.NUDITY, nude, "A singer without pants stands behind a chair.", "A dancer's genitals are blurred out.", "A towel barely covers a singer's buttocks.",
                  "A woman's buttocks are visible through her dress.", "A poster shows a naked woman.", "The camera focuses on a woman's buttocks.",
                  "A woman takes off her bra.")
        self.each(levels.ASSAULT, nude, "Two women are forced to undress.", "A woman in lingerie is handcuffed to a chair.", "A man in his underwear is bound and gagged.")
        self.none(nude, "A woman wears a low-cut dress.", "A statue of a naked man stands in a square.", "A drawing shows a naked woman.")

    def test_a_child_that_a_grown_one_hurts_wherever_it_stands_in_the_sentence(self):
        self.each(levels.CHILD, tag, "Two men shoot a woman and a boy.", "A woman chases a girl and hits her.", "A man holds a boy under water.",
                  "A man grabs a girl by the throat.", "A man throws a boy off a roof.", "A woman runs over a girl.", "A woman tries to drown a boy.",
                  "A woman gives poison to a girl.", "A man cuts a girl's hand.", "A man slams a boy's head into a door.", "A creature eats a girl.",
                  "A man drops a child into a fire.", "A man shoots an arrow at a boy.", "A man trips a boy and kicks two girls.")
        self.none(tag, "A man grabs a boy.", "A woman pushes a girl.", "A man carries a child to a car.", "A boy hits a boy and a girl.", "A man throws snowballs at a boy.",
                  "A man watches as a boy kicks a girl.", "A man eats a boy's lunch.", "A man shoots a woman beside a door.")


class HeardTests(unittest.TestCase):
    """What only the sound of is taken: no picture to judge, so two lists of their own."""

    def test_violence(self):
        for text in ("A cook says he will kill a clerk.", "A clerk speaks of a man who was tortured.", "A sailor talks about eating a man.", "A man is heard being whipped.",
                     "A thief says he will cut out a cook's tongue.", "A clerk mentions a suicide.", "A sailor says that a village was burned.",
                     "A baker jokes about splitting a man's head."):
            self.assertEqual(levels.heard(text, True), "PG", text)
        for text in ("A clerk threatens several boys.", "Several shouts are heard.", "A sailor falls down the stairs off screen.", "A cook says he will punch a clerk.",
                     "A cook talks about eating with a woman."):
            self.assertEqual(levels.heard(text, True), "G", text)

    def test_other_talk(self):
        for text in ("A clerk mentions condoms.", "A cook jokes about a thing in his behind.", "A nurse speaks of an enema.", "A sailor tells how a man hanged himself.",
                     "A thief tells a cook to kill himself."):
            self.assertEqual(levels.heard(text, False), "PG-13", text)
        for text in ("A sailor says that a man killed himself.", "Two cooks speak of an abortion.", "A clerk mentions his divorce.", "A nurse asks for a urine sample."):
            self.assertEqual(levels.heard(text, False), "PG", text)

    def test_nothing_written(self):
        for text in ("", None, "  "):
            self.assertIsNone(levels.heard(text, True))
            self.assertIsNone(levels.heard(text, False))


class TurnedRoundTests(unittest.TestCase):
    """The words that turn a sentence round."""

    def test_what_is_not_there(self):
        for text in ("A man takes a shower. No nudity is seen.", "A diver undresses. His buttocks are not visible.",
                     "A couple swim without any nudity shown.", "A woman bathes, but nothing is visible."):
            self.assertEqual(levels.floor(nude(text, 41)), (), text)
        self.assertEqual(levels.floor(tag("A cook is stabbed. No blood or gore is visible.")), ())
        self.assertIn(levels.GORE, levels.floor(tag("A cook's hand is cut off, but no blood is visible.")))
        self.assertIn(levels.NUDITY, levels.floor(nude("A nude woman is seen. Her buttocks are not visible.")))

    def test_what_is_only_said(self):
        for text in ("A plumber talks about having sex.", "A barber makes a joke about masturbation.", "A cook mentions rape.",
                     "A pilot says that a sailor was decapitated.", "Two clerks discuss a nude painting."):
            self.assertEqual(levels.floor(sex(text, 36)), (), text)

    def test_what_is_seen_while_somebody_talks_still_counts(self):
        for text in ("A nude man talks about the weather.", "A cook talks about lunch as her breasts are visible."):
            self.assertIn(levels.NUDITY, levels.floor(nude(text)), text)

    def test_what_is_only_acted_out(self):
        for text in ("A clown imitates having sex.", "A boy pretends to stab a man and cut his hand off."):
            self.assertEqual(levels.floor(tag(text)), (), text)

    def test_a_statue_is_not_a_person(self):
        for text in ("A statue of a nude man stands in a square.", "A painting shows a woman's bare breasts.", "A mannequin is naked."):
            self.assertEqual(levels.floor(nude(text, 151)), (), text)
        self.assertIn(levels.SEX, levels.floor(sex("A statue shows a man and a woman having sex.", 37)))

    def test_typing_mistakes(self):
        self.assertIn(levels.NUDITY, levels.floor(nude("A diver's buttocks are visble.")))


class GradeTests(unittest.TestCase):

    def test_nothing_to_go_by_is_none(self):
        for t in (tag(""), tag(None), {}, None, "x", tag("A cook is shot.", "Profanity", 60, "language"), tag("Credits", "Credits", 33, "unmapped")):
            self.assertIsNone(levels.grade(t), t)

    def test_the_same_every_time_and_nothing_is_changed(self):
        t = nude("A nude woman walks by.")
        was = copy.deepcopy(t)
        self.assertEqual({levels.grade(t) for _ in range(5)}, {"R"})
        self.assertEqual(t, was)

    def test_junk(self):
        for t in (tag(5), tag(["a"]), tag("x" * 5000), tag("A man.", None, None), tag("...")):
            self.assertIn(levels.grade(t), (None,) + levels.LEVELS)


class FamilyTests(unittest.TestCase):
    """A child by its family's word (found by another chat on 2026-12-30)."""

    def floor(self, said):
        return levels.floor({"mapped_to": "violence", "description": said})

    def test_a_son_or_a_daughter_is_a_child(self):
        for said in ("A man beats his young son.", "A father beats his daughter.", "A woman slaps her son.", "A man whips his nephew with a belt.",
                     "A man slaps his little daughter in the face.", "A man chokes his stepson."):
            self.assertIn(levels.CHILD, self.floor(said), said)

    def test_a_grown_one_is_not(self):
        for said in ("A man punches his grown son.", "A man punches his adult son.", "A woman hugs her daughter.", "A man carries his son.", "A son beats a man."):
            self.assertNotIn(levels.CHILD, self.floor(said), said)


if __name__ == "__main__":
    unittest.main()
